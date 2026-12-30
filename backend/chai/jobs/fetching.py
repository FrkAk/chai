"""Conservative URL imports: public ATS APIs or structured JobPosting data."""

import asyncio
import json
from collections import deque
from datetime import UTC, datetime, timedelta
from urllib.parse import quote, urlsplit

from bs4 import BeautifulSoup

from ..actors import current_actor
from ..addresses import is_web_address
from ..common import posting_complete, visible_text
from ..dates import deadline_day, publication
from ..errors import DomainError
from .collectors.policy import refuse_blocked_site
from .discovery.feeds import ashby_places, remote_countries
from .discovery.visible import html_text, plain_text
from .posting import FIELD_CHARS, shorten_types, stated_countries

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
        if isinstance(address, dict):
            country = address.get("addressCountry")
            if isinstance(country, dict):
                country = country.get("name")
            parts = (address.get("addressLocality"), address.get("addressRegion"), country)
            address = ", ".join(
                part.strip() for part in parts if isinstance(part, str) and part.strip()
            )
        if isinstance(address, str) and address.strip():
            labels.append(address.strip())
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


def structured_posting(body, *, employer_link=False):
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
    data = json.loads(body)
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
            result = (
                _bounded_posting(ats_posting(endpoint[0], body, endpoint[2]))
                if provider != "manual"
                else structured_posting(body)
            )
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
