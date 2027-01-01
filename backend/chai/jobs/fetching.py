"""Conservative URL imports: public ATS APIs or structured JobPosting data."""

import asyncio
import html
import json
import re
from collections import deque
from copy import copy
from datetime import UTC, datetime, timedelta
from urllib.parse import quote, unquote, urljoin, urlsplit

from bs4 import BeautifulSoup

from ..actors import current_actor
from ..addresses import is_web_address
from ..common import posting_complete, unique_keys, visible_text
from ..dates import deadline_day, publication
from ..errors import DomainError
from ..web_lines import source_url
from .collectors import company, softgarden
from .collectors.policy import provider_for_url, refuse_blocked_site
from .discovery.feeds import _board_places, ashby_places, remote_countries
from .discovery.network import MAX_LISTING_BYTES, fetch_public_get
from .discovery.resolution import _CareersPage
from .discovery.visible import html_text, plain_text
from .posting import FIELD_CHARS, shorten_types, stated_countries
from .source_keys import normalize_url

JOB_POSTING_TYPES = {
    "JobPosting",
    "schema:JobPosting",
    "http://schema.org/JobPosting",
    "https://schema.org/JobPosting",
}
TRUNCATED = {"description_complete": False, "description_status": "truncated"}


def ats_endpoint(url):
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower()
    parts = [part for part in parsed.path.split("/") if part]
    if (
        host in {"boards.greenhouse.io", "job-boards.greenhouse.io"}
        and len(parts) >= 3
        and parts[1] == "jobs"
    ):
        return (
            "greenhouse",
            f"https://boards-api.greenhouse.io/v1/boards/{quote(parts[0], safe='')}/jobs/{quote(parts[2], safe='')}",
            parts[2],
        )
    if host in {"jobs.lever.co", "jobs.eu.lever.co"} and len(parts) >= 2:
        api = "api.eu.lever.co" if host == "jobs.eu.lever.co" else "api.lever.co"
        return (
            "lever",
            f"https://{api}/v0/postings/{quote(parts[0], safe='')}/{quote(parts[1], safe='')}?mode=json",
            parts[1],
        )
    if host == "jobs.ashbyhq.com" and len(parts) >= 2:
        return (
            "ashby",
            f"https://api.ashbyhq.com/posting-api/job-board/{quote(parts[0], safe='')}?includeCompensation=true",
            parts[1],
        )
    return None


def _bounded_posting(result):
    """Clean the names of a URL import, keep it within the limits of JobInput and flag any
    lost posting text."""
    for field, maximum in (
        ("title", 400),
        ("company", 300),
        ("location", 500),
        ("posting", 200_000),
    ):
        if field in result:
            text = result[field] if isinstance(result[field], str) else ""
            if field != "posting":
                text = visible_text(text)
            elif len(text) > maximum:
                result["metadata"].update(TRUNCATED)
            result[field] = text[:maximum]
    if "metadata" in result:
        result["metadata"] = shorten_types(result["metadata"])
    return result


def _job_location(locations):
    """Read plain places and postal addresses, ignoring unusable entries."""
    labels = []
    if not isinstance(locations, list):
        locations = [locations]
    for location in locations:
        address = location.get("address") if isinstance(location, dict) else location
        for entry in address if isinstance(address, list) else [address]:
            if isinstance(entry, dict):
                country = entry.get("addressCountry")
                if isinstance(country, dict):
                    country = country.get("name")
                parts = (entry.get("addressLocality"), entry.get("addressRegion"), country)
                entry = ", ".join(
                    dict.fromkeys(
                        part.strip()
                        for field in parts
                        if isinstance(field, str)
                        for part in field.split(",")
                        if part.strip()
                    )
                )
            if isinstance(entry, str) and entry.strip():
                labels.append(entry.strip())
    return "; ".join(labels)


def _applicant_countries(node):
    """The countries whose people may have a remote job, if the page states them."""
    given = node.get("applicantLocationRequirements")
    names = [
        item.get("name") if isinstance(item, dict) else item
        for item in (given if isinstance(given, list) else [given])
    ]
    countries = stated_countries(names)
    return {"eligible_countries": countries} if countries else {}


def _job_metadata(node):
    """Keep the original employment type and only the publication precision given."""
    remote = node.get("jobLocationType")
    telecommute = isinstance(remote, str) and remote.strip().upper() == "TELECOMMUTE"
    employment = node.get("employmentType")
    if not isinstance(employment, str) and not (
        isinstance(employment, list) and all(isinstance(item, str) for item in employment)
    ):
        employment = None
    metadata = {
        "extraction": "jobposting-jsonld",
        "date_posted": None,
        "job_type": employment,
        "is_remote": True if telecommute else None,
        **(_applicant_countries(node) if telecommute else {}),
    }
    deadline = deadline_day(node.get("validThrough"))
    # Some sites set validThrough years ahead as a placeholder for open-ended ads.
    if deadline and deadline <= (datetime.now(UTC).date() + timedelta(days=365)).isoformat():
        metadata["application_deadline"] = deadline
    raw = node.get("datePosted")
    if not isinstance(raw, str) or not raw:
        return metadata
    raw = metadata["published_raw"] = raw[:FIELD_CHARS]
    day, moment = publication(raw, iso_only=True)
    if not day:
        return metadata
    metadata["date_posted"] = day
    metadata["published_precision"] = "time" if moment else "date"
    if moment:
        metadata["published_at"] = moment
    return metadata


def structured_posting(body, *, employer_link=False, card=None, sections=None):
    """Return one usable JobPosting, leaving ambiguous pages for manual entry."""
    soup = BeautifulSoup(body, "html.parser")
    candidates = deque()
    for script in soup.find_all("script"):
        media_type = script.get("type", "").split(";", 1)[0].strip().lower()
        if media_type != "application/ld+json":
            continue
        try:
            candidates.append(json.loads(script.string or script.get_text()))
        except ValueError, RecursionError:
            continue
    found = None
    while candidates:
        node = candidates.popleft()
        if isinstance(node, list):
            candidates.extend(node)
        if not isinstance(node, dict):
            continue
        for key in ("@graph", "mainEntity", "itemListElement", "item"):
            if key in node:
                candidates.append(node[key])
        kinds = node.get("@type")
        if not isinstance(kinds, list):
            kinds = [kinds]
        if not any(isinstance(kind, str) and kind.strip() in JOB_POSTING_TYPES for kind in kinds):
            continue
        description = node.get("description")
        if not isinstance(description, str):
            continue
        text = html_text(description)
        if not posting_complete(text, {}, {}):
            continue
        if found is not None:
            return {}
        found = node, text
    if found is None:
        return {}
    if card:
        node = found[0]
        identifier = node.get("identifier")
        if isinstance(identifier, dict):
            identifier = identifier.get("value")
        canonical = soup.find_all("link", rel="canonical", href=True)
        job_link = None
        # A root organization reference identifies the employer. Require the job's
        # own canonical address before accepting it in place of a posting number.
        if (
            isinstance(identifier, str)
            and re.fullmatch(r"https://[a-zA-Z0-9.-]+/#organization", identifier)
            and len(canonical) == 1
            and urlsplit(canonical[0]["href"]).path
        ):
            identifier = None
            # A graph label, URN or home-page fragment does not name another job.
            if isinstance(reference := node.get("@id"), str):
                parts = urlsplit(reference)
                if (
                    parts.scheme in ("", "http", "https")
                    and "/" in parts.path
                    and parts.path.strip("/")
                ):
                    job_link = reference.partition("#")[0]
        if not _matches_card(
            card,
            identifier,
            node.get("url"),
            job_link,
            *(link["href"] for link in canonical),
        ):
            return {}
    if sections:
        # Some boards publish only an introduction in JSON-LD. Never keep it alone.
        parts = []
        heading = re.compile(r"^h[1-6]$")
        for name in sections:
            blocks = soup.find_all(class_=name, limit=2)
            if len(blocks) != 1 or heading.fullmatch(blocks[0].name):
                return {}
            section_body = copy(blocks[0])
            for title in section_body.find_all(heading):
                title.decompose()
            if not posting_complete(html_text(str(section_body)), {}, {}):
                return {}
            parts.append(html_text(str(blocks[0])))
        node = found[0]
        if isinstance(node.get("title"), str):
            node["title"] = html.unescape(node["title"])
        found = node, "\n\n".join(parts)
    return job_posting(*found, employer_link=employer_link)


def job_posting(node, text, *, employer_link=False):
    """Read the fields shared by a JobPosting on an ad page and in a feed."""
    organization = node.get("hiringOrganization")
    link = node.get("url")
    # Only a job-specific employer board URL can join the two copies of an ad.
    direct = (
        employer_link
        and isinstance(link, str)
        and len(link) <= 4000
        and is_web_address(link)
        and ats_endpoint(link)
    )
    return _bounded_posting(
        {
            **({"url": link} if direct else {}),
            "title": node.get("title"),
            "company": organization.get("name") if isinstance(organization, dict) else "",
            "location": _job_location(node.get("jobLocation")),
            "posting": text,
            "metadata": _job_metadata(node),
        }
    )


def ats_posting(kind, body, job_id):
    """Read the posting and structured fields from an ATS API response."""
    return _ats_posting(kind, json.loads(body), job_id)


def _ats_posting(kind, data, job_id):
    """Extract one description from a decoded board or individual posting."""
    if not isinstance(data, dict):
        return {}
    if kind == "greenhouse":
        metadata = {"extraction": "greenhouse-api", "source": "greenhouse"}
        if deadline := deadline_day(data.get("application_deadline")):
            metadata["application_deadline"] = deadline
        return {
            "title": data.get("title", ""),
            "location": (data.get("location") or {}).get("name", ""),
            "posting": html_text(data.get("content")),
            "metadata": metadata,
        }
    if kind == "lever":
        sections = [plain_text(data.get("descriptionPlain")) or html_text(data.get("description"))]
        sections.extend(
            f"{item.get('text', '')}\n\n{html_text(item.get('content'))}".strip()
            for item in data.get("lists", [])
            if isinstance(item, dict)
        )
        sections.append(
            plain_text(data.get("additionalPlain")) or html_text(data.get("additional"))
        )
        categories = data.get("categories") or {}
        place, workplace = categories.get("location", ""), data.get("workplaceType")
        return {
            "title": data.get("text", ""),
            "location": place,
            "posting": "\n\n".join(filter(None, sections)),
            "metadata": {
                "extraction": "lever-api",
                "source": "lever",
                "job_type": categories.get("commitment"),
                "workplace_type": workplace,
                **remote_countries(workplace, [(place, data.get("country"))]),
            },
        }
    for job in data.get("jobs", []):
        if str(job.get("id")) == job_id:
            return {
                "title": job.get("title", ""),
                "location": job.get("location", ""),
                "posting": plain_text(job.get("descriptionPlain"))
                or html_text(job.get("descriptionHtml")),
                "metadata": {
                    "extraction": "ashby-api",
                    "source": "ashby",
                    "is_remote": job.get("isRemote"),
                    "workplace_type": job.get("workplaceType"),
                    "job_type": job.get("employmentType"),
                    **remote_countries(job.get("workplaceType"), ashby_places(job)),
                },
            }
    return {}


def map_target(card):
    """Require the public host, board and posting number to agree with the Map lookup."""
    source = card.get("source")
    if not source or not source_url(card["url"]):
        return None
    kind, board, number = source["ats"], source["board"], source["posting_id"]
    if not all(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,119}", part) for part in (board, number)):
        return None
    page = urlsplit(card["url"])
    if page.scheme != "https" or page.fragment or page.netloc != page.hostname:
        return None
    host, path = page.netloc, page.path.removesuffix("/")
    if kind in ("ashby", "lever", "greenhouse"):
        if kind == "greenhouse" and not number.isdecimal():
            return None
        expected = f"/{board}/jobs/{number}" if kind == "greenhouse" else f"/{board}/{number}"
        if path != expected:
            return None
        if kind in ("lever", "greenhouse"):
            region = "eu" if ".eu." in host else "us"
            if source.get("region", region) != region:
                return None
        if kind == "greenhouse" and host == "job-boards.eu.greenhouse.io":
            return f"https://{host}{path}"
        endpoint = ats_endpoint(card["url"])
        if endpoint and endpoint[0] == kind and endpoint[2] == number:
            return endpoint[1]
    if kind == "softgarden" and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", board):
        base = f"https://{board}.softgarden.io"
        if (
            softgarden.job_number(base, card["url"]) == number
            and re.fullmatch(r"/job/[0-9]+(?:/[^/%\\?#]+)?", unquote(path))
            and unquote(path).isprintable()
            and (not page.query or re.fullmatch(r"(?:jobDbPVId=[0-9]+&)?l=[a-z]{2}", page.query))
        ):
            return card["url"]
    if (
        kind == "smartrecruiters"
        and number.isdecimal()
        and host == "jobs.smartrecruiters.com"
        and re.fullmatch(f"/{re.escape(board)}/{number}" + r"(?:-[\w-]+)?", unquote(path))
    ):
        return f"https://{host}{path}"
    if kind == "workable" and host == "apply.workable.com" and path == f"/{board}/j/{number}":
        return company.workable_url(board)
    if (
        kind == "recruitee"
        and host == f"{board}.recruitee.com"
        and re.fullmatch(r"/o/[\w-]+", unquote(path))
        and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", board)
    ):
        return f"https://{host}/api/offers/"
    return None


def _matches_card(card, identifier, *links):
    """Reject an employer's conflicting identity before assigning the card's key."""
    if identifier is not None and str(identifier) != card["source"]["posting_id"]:
        return False
    address = card["url"]
    expected = normalize_url(address)
    for link in links:
        if not link:
            continue
        if not isinstance(link, str):
            return False
        actual = urljoin(address, link)
        if normalize_url(actual) == expected:
            continue
        # Only the verified display parameters may vary on the same Softgarden path.
        if not (
            card["source"]["ats"] == "softgarden"
            and actual.partition("?")[0] == address.partition("?")[0]
            and map_target(card | {"url": actual})
        ):
            return False
    return True


def _map_api(card, data):
    """Read only the agreed ID, even when the employer returns a complete board."""
    info = card["source"]
    kind, board, number = info["ats"], info["board"], info["posting_id"]
    if not isinstance(data, dict):
        return {}
    if kind in ("recruitee", "workable"):
        field, key = ("offers", "id") if kind == "recruitee" else ("jobs", "shortcode")
        rows = [row for row in data[field] if str(row.get(key)) == number]
        if len(rows) != 1:
            return {}
        source = {"kind": kind, "name": card["employer"], "config": {"board": board}}
        items = company.collect(
            source, lambda url: json.dumps({field: rows}).encode(), html_text, preview=True
        )
        if not items or not _matches_card(card, rows[0][key], items[0]["url"]):
            return {}
        return items[0]
    row = data
    if kind == "ashby":
        rows = [job for job in data["jobs"] if job.get("id") == number]
        if len(rows) != 1 or rows[0].get("isListed", True) is not True:
            return {}
        row = rows[0]
    elif row.get("id") is None:
        return {}
    if not _matches_card(
        card,
        row["id"],
        row.get("jobUrl"),
        row.get("hostedUrl"),
        row.get("absolute_url"),
        row.get("url"),
    ):
        return {}
    result = _bounded_posting(_ats_posting(kind, data, number))
    if kind == "ashby":
        result.update(_board_places(ashby_places(row), True))
    elif kind == "lever":
        places = (row.get("categories") or {}).get("allLocations") or []
        result.update(
            _board_places(
                [(result["location"], row.get("country")), *((p, None) for p in places)], True
            )
        )
    dates = {"ashby": "publishedAt", "lever": "createdAt", "greenhouse": "first_published"}
    result["metadata"]["published_at"] = row.get(dates[kind])
    internal = row.get("internal_job_id")
    if kind == "greenhouse" and type(internal) is int and internal > 0:
        result["job_key"] = f"greenhouse:{board}:job:{internal}"
    return result


def map_postings(cards, budget, source):
    """Read one employer reply for all selected ads at the same board endpoint."""
    card = cards[0]
    kind, board = card["source"]["ats"], card["source"]["board"]
    target = map_target(card)
    if kind == "softgarden":
        state = source["checkpoint"]
        base = f"https://{board}.softgarden.io"
        if state.get("robots_for") != board:
            state.update(robots_for=board, policy={})
        read = softgarden.reader(
            base,
            state["policy"],
            lambda: source["on_checkpoint"](state),
            budget=budget,
            maximum=2_000_000,
        )
        body = read(target)
    else:
        body = bytearray()
        maximum = MAX_LISTING_BYTES if kind in ("ashby", "workable", "recruitee") else 2_000_000
        response = fetch_public_get(target, budget=budget, maximum=maximum, consume=body.extend)
        if response.status != 200:
            return
        if "html" in response.content_type.lower() or body.lstrip().startswith(b"<"):
            page = _CareersPage()
            page.feed(body.decode("utf-8", "replace"))
            if page.access_check or page.login_title:
                raise DomainError(
                    422, "provider_access", "The employer asked for a sign-in or a robot check."
                )
    html = kind in ("softgarden", "smartrecruiters") or target.startswith(
        "https://job-boards.eu.greenhouse.io/"
    )
    if not html:
        data = json.loads(body, object_pairs_hook=unique_keys)
    for card in cards:
        number = card["source"]["posting_id"]
        try:
            ad = structured_posting(bytes(body), card=card) if html else _map_api(card, data)
            if not posting_complete(ad.get("posting"), ad.get("metadata"), {}):
                continue
        except ValueError, TypeError, AttributeError, KeyError, RecursionError:
            continue
        metadata = ad["metadata"]
        metadata.update(ats=kind, board=board, external_id=number)
        if not metadata.get("published_at") and not metadata.get("date_posted"):
            metadata["date_posted"] = card.get("posted_on")
        yield ad | {
            "title": ad.get("title") or card["title"],
            "company": ad.get("company") or card["employer"],
            "url": card["url"],
            "source_key": f"{kind}:{board}:{number}",
        }


async def read_posting(url, discovery):
    """Unextractable or blocked pages stay incomplete; never archive challenge HTML as a job.

    A closed gate refuses the import with providers_closed (a demo workspace),
    recovery_required (recovery until the owner completes it) or automation_paused (the
    owner's pause), and a job site whose terms forbid automated reading, even after a
    redirect, with blocked_site.
    """
    discovery.providers.require_open()
    # Before fetch_bytes, which looks the host up in DNS before its gate check.
    refuse_blocked_site(url)
    endpoint = ats_endpoint(url)
    targets = [(endpoint[1], endpoint[0])] if endpoint else []
    targets.append((url, "manual"))
    for target, provider in targets:
        try:
            body = await asyncio.to_thread(
                discovery.fetch_bytes, target, provider_id=provider, maximum=2_000_000
            )
            if provider != "manual":
                result = _bounded_posting(ats_posting(endpoint[0], body, endpoint[2]))
            elif provider_for_url(target) == "kariyer":
                from .collectors.kariyer import detail

                result = detail(body, target)
            else:
                result = structured_posting(body)
            if result.get("posting", "").strip():
                return result
        except DomainError as error:
            if error.code in ("blocked_site", "provider_access"):
                raise
            if error.code == "provider_redirect":
                return {"metadata": {"extraction": "needs_text", "extraction_error": error.message}}
            if error.status == 429:
                return {"metadata": {"extraction": "deferred", "extraction_error": error.message}}
        except ValueError, TypeError, AttributeError:
            continue
    return {
        "metadata": {
            "extraction": "needs_text",
            "extraction_error": "No structured job description was available. Paste the posting text to complete this job.",
        }
    }


async def complete_input(value, discovery):
    """Fill missing fields from the URL while preserving detected truncation.

    An agent's URL stays unopened, also on a known job board: the owner loads it.
    """
    if not value.url or value.posting or current_actor().is_agent:
        return value
    extracted = await read_posting(value.url, discovery)
    updates = {
        key: item
        for key, item in extracted.items()
        if key != "metadata" and not getattr(value, key)
    }
    metadata = extracted["metadata"]
    updates["metadata"] = {**metadata, **value.metadata}
    if metadata.get("description_status") == "truncated":
        updates["metadata"].update(TRUNCATED)
    return value.model_copy(update=updates)
