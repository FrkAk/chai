"""Read Google's first public Careers results page without running its scripts."""

import json
import re
from datetime import UTC, datetime
from urllib.parse import parse_qsl, quote, urlencode, urlsplit

from ...addresses import is_web_address
from ...errors import DomainError

ORIGIN = "https://www.google.com"
APPLICATIONS = "/about/careers/applications/"
JOBS = APPLICATIONS + "jobs"
RESULTS = JOBS + "/results/"
PAGE_SIZE = 20
PAGE_NOTICE = (
    f"Chai reads the first {PAGE_SIZE} ads. Narrow the search on Google Careers by title or city."
)
FILTERS = frozenset(
    [
        "q",
        "location",
        "distance",
        "company",
        "employment_type",
        "target_level",
        "degree",
        "skills",
        "category",
        "remote",
        "remote_eligible",
        "sort_by",
    ]
)
_DATA = re.compile(rb"<script[^>]*>\s*AF_initDataCallback\(\{\s*key:\s*'ds:1'\s*,[^<]*?\bdata:\s*")


def search_url(url):
    """Keep Google search filters and drop pagination and tracking."""
    page = urlsplit(url)
    if (
        not is_web_address(url)
        or page.scheme != "https"
        or page.hostname != "www.google.com"
        or page.port not in (None, 443)
        or page.path.rstrip("/") not in (JOBS, RESULTS.rstrip("/"))
    ):
        raise DomainError(
            422, "google_careers_address", "Paste the address of a Google Careers search."
        )
    filters = [(key, value) for key, value in parse_qsl(page.query) if key in FILTERS]
    if not any(key == "sort_by" for key, _ in filters):
        filters.append(("sort_by", "date"))
    return ORIGIN + RESULTS + "?" + urlencode(filters, quote_via=quote)


def read(url):
    """Check robots.txt and make one bounded, redirect-free listing request."""
    from ..discovery.network import HTTP_BUDGET, MAX_FEED_BYTES, fetch_public_get
    from ..discovery.resolution import _CareersPage
    from ..discovery.robots import MAX_ROBOTS_BYTES, parse_robots

    budget = HTTP_BUDGET.get()
    rules = parse_robots(
        fetch_public_get(ORIGIN + "/robots.txt", budget=budget, maximum=MAX_ROBOTS_BYTES)
    )
    if rules and not rules.allows(url.removeprefix(ORIGIN)):
        raise DomainError(422, "robots_denied", "Google does not allow chai to read this search.")
    body = bytearray()
    reply = fetch_public_get(url, budget=budget, maximum=MAX_FEED_BYTES, consume=body.extend)
    if reply.status in (401, 403) or 300 <= reply.status < 400:
        raise DomainError(422, "provider_access", "Google did not give chai the public job list.")
    if reply.status != 200:
        raise DomainError(422, "source_http", f"Google Careers returned HTTP {reply.status}.")
    page = _CareersPage()
    try:
        page.feed(body.decode())
    except UnicodeDecodeError:
        raise unreadable() from None
    if (
        page.login_title
        or page.access_check
        or re.search(
            rb"<(?:title[^>]*>\s*Before you continue to Google|form\b[^>]*\baction=[\"']https://consent\.google\.com/)",
            body,
            re.IGNORECASE,
        )
    ):
        raise DomainError(
            422, "provider_access", "Google asked for consent, sign-in or a robot check."
        )
    return bytes(body)


def unreadable():
    """Report changed page data without exposing the reply."""
    return DomainError(422, "source_format", "Chai could not read the Google Careers list.")


def listing(body, text, places):
    """Decode the result block as JSON and keep ads with usable text and an ID."""
    match = _DATA.search(body)
    if not match:
        raise unreadable()
    try:
        data, _ = json.JSONDecoder().raw_decode(body[match.end() :].decode())
    except ValueError, RecursionError:
        raise unreadable() from None
    if not isinstance(data, list) or len(data) < 4:
        raise unreadable()
    entries, _, total, size = data[:4]
    if entries is None and type(total) is int and total == 0:
        entries = []
    if (
        not isinstance(entries, list)
        or type(total) is not int
        or total < 0
        or size != PAGE_SIZE
        or len(entries) != min(total, PAGE_SIZE)
    ):
        raise unreadable()
    rows = {}
    for entry in entries:
        if not isinstance(entry, list) or len(entry) < 15:
            continue
        identity, title, company, offices = (entry[index] for index in (0, 1, 7, 9))
        if (
            not re.fullmatch(r"[0-9]{1,25}", str(identity))
            or not isinstance(title, str)
            or not title.strip()
            or not isinstance(company, str)
            or not company.strip()
            or not isinstance(offices, (list, type(None)))
        ):
            continue
        posting = description(entry, text)
        if not any(char.isalnum() for char in posting):
            continue
        locations = [
            place[0]
            for place in offices or []
            if isinstance(place, list) and place and isinstance(place[0], str)
        ]
        rows[str(identity)] = {
            "id": str(identity),
            "title": title,
            "company": company,
            "location": places(*locations),
            "posting": posting,
            "published_at": published_at(entry[14]),
            "remote": any(place.partition(",")[0].casefold() == "remote" for place in locations),
        }
    if entries and not rows:
        raise unreadable()
    return list(rows.values()), total, len(entries) - len(rows)


def description(entry, text):
    """Return no text if any supplied description section has a damaged wrapper."""
    sections = []
    for index in (18, 10, 4, 3, 15, 19):
        if index >= len(entry) or entry[index] is None:
            continue
        part = entry[index]
        if not isinstance(part, list) or len(part) < 2 or not isinstance(part[1], str):
            return ""
        if part[1].strip():
            sections.append(text(part[1]))
    return "\n\n".join(sections)


def published_at(value):
    """Read Google's publication timestamp when it is a valid Unix time."""
    if isinstance(value, list) and value and type(value[0]) is int:
        try:
            return datetime.fromtimestamp(value[0], UTC).isoformat()
        except OverflowError, OSError, ValueError:
            pass
    return None
