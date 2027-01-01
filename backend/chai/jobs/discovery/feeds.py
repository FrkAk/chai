"""Reading postings from a source: HTML text, Lever, Ashby, RSS, HN and adapters."""

from __future__ import annotations

import hashlib
import json
import re
from functools import partial
from urllib.parse import quote, urljoin, urlsplit

from ...addresses import clean_address
from ...dates import deadline_day, publication
from ...errors import DomainError
from ..collectors import (
    arbeitnow as arbeitnow_collector,
    company as company_collectors,
    hnhiring as hnhiring_collector,
    sites as sites_collector,
)
from ..collectors.catalog import COMPANY_ADAPTERS
from ..posting import circle_match, count_places, matches_filters, shorten_types, stated_countries
from .network import HTTP_BUDGET, MAX_LISTING_BYTES, fetch_bytes
from .resolution import source_circles
from .visible import html_text, plain_text

# Map company board employment types to the values the job_type filter accepts.
JOB_TYPES = (
    ("internship", r"intern(?!ation)|trainee|apprentic|praktik"),
    ("parttime", r"parttime|workingstudent|werkstudent|teilzeit|(salaried|hourly)pt"),
    ("fulltime", r"fulltime|vollzeit|(salaried|hourly)ft"),
    ("contract", r"contract|freelance"),
    ("temporary", r"temporary|fixedterm|seasonal"),
)


def _json(url: str, kind: str, board: str, kept: dict):
    """Read a board's list. ``kept`` holds the answers of a Test, which asks several times."""
    try:
        if url not in kept:
            kept[url] = fetch_bytes(url, maximum=MAX_LISTING_BYTES, home_is_missing=True)
        return json.loads(kept[url])
    except DomainError as error:
        raise company_collectors.board_error(error, kind, board) from error
    except (ValueError, UnicodeError) as error:
        # Often an error or maintenance page during an outage: tried again later.
        kept.pop(url, None)
        raise DomainError(
            503,
            "source_unavailable",
            f"Chai could not read the reply from {kind.title()}. Try again later.",
        ) from error


def job_types(values) -> list[str]:
    """fulltime, parttime, contract, internship or temporary, in the board's order."""
    found = []
    for value in values:
        word = re.sub(r"[^a-z]", "", str(value).casefold())
        if word in ("fullorparttime", "fullparttime"):
            found.append("fulltime")
        found.extend(name for name, pattern in JOB_TYPES if re.search(pattern, word))
    return list(dict.fromkeys(found))


def normalize_posting(item: dict) -> dict:
    """All collectors emit the archive's canonical filter metadata, and an address without
    white space or backslashes, which some boards leave in a path."""
    metadata = shorten_types(item.get("metadata") or {})
    if "remote" in metadata:
        metadata["is_remote"] = metadata.pop("remote")
    if "is_remote" not in metadata:
        workplace = str(metadata.get("workplace_type") or "").casefold()
        metadata["is_remote"] = (
            True if workplace == "remote" else False if workplace in ("onsite", "on-site") else None
        )
    # date_posted is the day the source names; published_at is the UTC moment, kept
    # only when the source gave a time with its zone.
    given = metadata.pop("published_at", None) or metadata.get("date_posted")
    day, moment = publication(given)
    source_day, source_moment = publication(metadata.get("published_raw"))
    if given and given == (source_moment or source_day):
        day = source_day  # Replaying the archive's canonical value keeps the written day.
    elif given and (isinstance(given, str) or day):
        metadata["published_raw"] = given
    metadata["date_posted"] = day
    if moment:
        metadata["published_at"] = moment
    if day:
        metadata["published_precision"] = "time" if moment else "date"
    else:
        metadata.pop("published_precision", None)
    if deadline := deadline_day(metadata.pop("application_deadline", None)):
        metadata["application_deadline"] = deadline
    raw = metadata.get("job_types") or metadata.get("job_type") or metadata.get("employment_type")
    values = raw.split(",") if isinstance(raw, str) else raw if isinstance(raw, list) else []
    types = job_types(values)
    if raw and [str(value) for value in values] != types:
        metadata["job_type_raw"] = raw  # the board's own value; normalized values keep it
    metadata["job_type"] = types[0] if types else None
    if len(types) > 1:
        metadata["job_types"] = types
    else:
        metadata.pop("job_types", None)
    if "salary" not in metadata:
        metadata["salary"] = metadata.get("salary_range") or metadata.get("compensation") or None
    url = clean_address(str(item.get("url") or "")).replace("\\", "%5C")
    return {**item, "url": url, "metadata": metadata}


def remote_countries(workplace, places):
    """The metadata with the countries of a remote ad, from its places and the country of each.

    It is empty if a remote place gives no country.
    """
    remote = str(workplace or "").casefold() == "remote"
    countries = stated_countries(
        [country for name, country in places if remote or "remote" in str(name).casefold()]
    )
    return {"eligible_countries": countries} if countries else {}


def _ashby_country(place):
    """The country in the address of an Ashby job, or of a further place of it."""
    address = place.get("address")
    if isinstance(address, dict):
        address = address.get("postalAddress") or address
    return address.get("addressCountry") if isinstance(address, dict) else None


def ashby_places(row):
    """Each place of an Ashby job with its country."""
    return [
        (item.get("location"), _ashby_country(item)) if isinstance(item, dict) else (item, "")
        for item in (row, *(row.get("secondaryLocations") or []))
    ]


def _board_places(places, reviewed):
    """Filter reviewed boards by country without changing the original job location."""
    original = company_collectors.places(*(place for place, _ in places))
    if not reviewed:
        return {"location": original}
    qualified = company_collectors.places(
        *(
            company_collectors.without_repeated_country(f"{place}, {country.strip()}")
            if place and isinstance(country, str) and country.strip()
            else place
            for place, country in places
        )
    )
    return {"location": qualified, "job_location": original}


def inline_url(kind, config):
    """The public list used by the reader and reviewed destination guard."""
    slug = quote(config["board"], safe="")
    if kind == "lever":
        host = "api.eu.lever.co" if config.get("region") == "eu" else "api.lever.co"
        return f"https://{host}/v0/postings/{slug}?mode=json"
    return f"https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true"


def fetch_postings(source: dict) -> list[dict]:
    config, kind = source["config"], source["kind"]
    # Scheduled feeds already have all the text. Keep matches up to the archive batch limit.
    if source.get("scheduled") and kind in ("rss", "hnhiring"):
        config = {**config, "max_results": 2000}
    name = source.get("name") or config.get("board") or "RSS source"
    board = config.get("board", "")
    kept = source.get("preview_responses", {})
    filters = config.get("filters") or {}
    source_circles(filters)
    by_city = "cities" in filters or "any_of" in filters
    reviewed = by_city or source.get("reviewed") or filters.get("circles")
    items = []
    identified = True
    if kind == "sites":
        budget = HTTP_BUDGET.get()
        if budget is None:
            raise DomainError(
                500, "provider_gate", "The shared HTTP gate is required for portal collection."
            )
        items, diagnostic = sites_collector.collect(
            {key: val for key, val in config.items() if key not in ("url", "filters")},
            source["provider"],
            budget,
            html_text=html_text,
            preview=source.get("preview", False),
            source=source,
        )
        source["streamed"] = source.get("on_item") is not None
        source["diagnostic"] = diagnostic
    elif kind == "hnhiring":
        items = hnhiring_collector.collect(
            partial(fetch_bytes, maximum=MAX_LISTING_BYTES), html_text, config, source
        )
    elif kind == "arbeitnow":
        items = arbeitnow_collector.collect(
            partial(fetch_bytes, maximum=MAX_LISTING_BYTES), html_text, config, source
        )
    elif kind not in ("lever", "ashby", "rss"):
        source["streamed"] = source.get("on_item") is not None
        items = company_collectors.collect(
            source,
            partial(fetch_bytes, maximum=MAX_LISTING_BYTES, home_is_missing=True),
            html_text,
            known=source.get("known"),
            preview=source.get("preview", False),
            on_item=source.get("on_item"),
        )
    elif kind == "lever":
        raw = company_collectors.records(_json(inline_url(kind, config), kind, board, kept))
        source["listing_empty"] = not raw
        for row in raw:
            if not company_collectors.valid_identity(row.get("id")):
                identified = False
                continue
            lists = [
                f"{item.get('text', '')}\n\n{html_text(item.get('content', ''))}".strip()
                for item in row.get("lists", [])
            ]
            posting = "\n\n".join(
                part
                for part in [
                    plain_text(row.get("descriptionPlain"))
                    or html_text(row.get("description", "")),
                    *lists,
                    plain_text(row.get("additionalPlain")) or html_text(row.get("additional", "")),
                ]
                if part
            )
            categories = row.get("categories") or {}
            place = categories.get("location")
            others = categories.get("allLocations") or []
            places = [(place, row.get("country")), *((other, None) for other in others)]
            items.append(
                {
                    "source_key": f"lever:{board}:{row['id']}",
                    "title": row.get("text", "Untitled role"),
                    "company": name,
                    **_board_places(places, reviewed),
                    "url": row.get("hostedUrl", ""),
                    "posting": posting,
                    "metadata": {
                        "ats": kind,
                        "board": board,
                        "external_id": row["id"],
                        "categories": row.get("categories", {}),
                        "workplace_type": row.get("workplaceType"),
                        "salary_range": row.get("salaryRange"),
                        "published_at": row.get("createdAt"),
                        **remote_countries(row.get("workplaceType"), [(place, row.get("country"))]),
                    },
                    "raw": row,
                }
            )
    elif kind == "ashby":
        raw = company_collectors.records(
            _json(inline_url(kind, config), kind, board, kept),
            "jobs",
        )
        source["listing_empty"] = not raw
        for row in raw:
            if row.get("isListed") is False:
                continue
            url = row.get("jobUrl", "")
            identity = row.get("id") or urlsplit(url).path.rstrip("/").split("/")[-1]
            if not company_collectors.valid_identity(identity):
                identified = False
                continue
            identity = str(identity)
            places = ashby_places(row)
            items.append(
                {
                    "source_key": f"ashby:{board}:{identity}",
                    "title": row.get("title", "Untitled role"),
                    "company": name,
                    **_board_places(places, reviewed),
                    "url": url,
                    "posting": plain_text(row.get("descriptionPlain"))
                    or html_text(row.get("descriptionHtml", "")),
                    "metadata": {
                        "ats": kind,
                        "board": board,
                        "external_id": identity,
                        "department": row.get("department"),
                        "remote": row.get("isRemote"),
                        "workplace_type": row.get("workplaceType"),
                        "employment_type": row.get("employmentType"),
                        "compensation": row.get("compensation"),
                        "published_at": row.get("publishedAt"),
                        **remote_countries(row.get("workplaceType"), places),
                    },
                    "raw": row,
                }
            )
    elif kind == "rss":
        body = fetch_bytes(config["url"], maximum=2 * 1024 * 1024)
        root = company_collectors.xml(
            body, "Chai could not read an RSS or Atom feed at this address. Check the feed address."
        )
        if root.tag not in (
            "rss",
            "{http://www.w3.org/2005/Atom}feed",
            "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}RDF",
        ):
            raise DomainError(
                502,
                "source_format",
                "Chai could not read an RSS or Atom feed at this address. Check the feed address.",
            )
        for row in list(root.findall(".//item")) + list(
            root.findall("{http://www.w3.org/2005/Atom}entry")
        ):

            def text(tag, row=row):
                element = row.find(tag)
                if element is None:
                    element = row.find("{http://www.w3.org/2005/Atom}" + tag)
                return (element.text or "").strip() if element is not None else ""

            link = text("link")
            if not link:
                link = next(
                    (
                        item.get("href", "")
                        for item in row.findall("{http://www.w3.org/2005/Atom}link")
                        if item.get("rel", "alternate") == "alternate"
                    ),
                    "",
                )
            identity = text("guid") or text("id") or link
            if not identity:
                continue
            description = text("description") or text("content") or text("summary")
            items.append(
                {
                    "source_key": "rss:"
                    + hashlib.sha256((config["url"] + "\0" + identity).encode()).hexdigest(),
                    "title": text("title") or "Untitled role",
                    "company": name,
                    "location": "",
                    "url": urljoin(config["url"], link),
                    "posting": html_text(description),
                    "metadata": {
                        "feed": config["url"],
                        "external_id": identity,
                        "published_at": text("pubDate") or text("published"),
                    },
                    "raw": {"guid": identity, "description": description},
                }
            )
    else:
        raise DomainError(422, "unsupported_source", "This source type is not supported.")
    # Normalized first: the filters read the remote flag of a workplace type.
    items = [normalize_posting(item) for item in items]
    # Of a company, max_results limits the postings opened for their text, not those kept.
    maximum = min(
        2000 if kind in COMPANY_ADAPTERS else config.get("max_results", 2000),
        20 if source.get("preview") else 2000,
    )
    if source.get("preview") and (
        kind in ("lever", "ashby") or (filters.get("circles") and "place_counts" not in source)
    ):
        source["on_list"] = len(items)
        source["whole_list"] = len(items) <= 2000 and not source.get("candidate_capped")
        items = items[:2000]
        source["read"] = len(items)
        source["place_counts"] = count_places(items, filters, source.get("previous_filters"))
    if member := source.get("member"):
        return [item for item in items if item["source_key"] == member]
    matching = [item for item in items if matches_filters(item, filters)]
    if circles := filters.get("circles"):
        matching.sort(key=lambda item: circle_match(item, circles) == "unclear")
        if kind not in COMPANY_ADAPTERS:
            source["listed"] = len(matching)
    if kind in ("lever", "ashby") and not source.get("preview"):
        if by_city and not source.get("scheduled"):
            maximum = min(maximum, config["max_results"])
        keys = {item["source_key"] for item in items}
        source["listed_keys"] = keys if identified and len(keys) == len(items) else None
        if len(matching) > maximum:
            source["result_capped"] = True
        else:
            source.pop("result_capped", None)
    elif kind in ("lever", "ashby"):
        source["listed"] = len(matching)
    return matching[:maximum]
