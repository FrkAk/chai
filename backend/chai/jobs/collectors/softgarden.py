"""Public Softgarden vacancy lists and job pages."""

import json
import re
import time
from collections import defaultdict
from urllib.parse import parse_qs, unquote, urljoin, urlsplit

from bs4 import BeautifulSoup

from ...errors import DomainError
from ..discovery.network import HTTP_BUDGET, MAX_FEED_BYTES, PublicResponse, fetch_public_get
from ..discovery.resolution import _CareersPage
from ..discovery.robots import MAX_ROBOTS_BYTES, parse_robots


def incomplete_list():
    """Explain a damaged listing or ad without exposing the site's reply."""
    return DomainError(
        422, "source_partial", "Chai could not read the full Softgarden list. Check the address."
    )


def listing_path(url):
    """Keep the language of a vacancy list or a link to one ad."""
    page = urlsplit(url)
    language = parse_qs(page.query).get("l", [page.path.strip("/").split("/")[0]])[0]
    return "/" + (language if re.fullmatch("[a-z]{2}", language) else "de") + "/vacancies"


def reader(base, cache, save=None, *, budget=None, maximum=MAX_FEED_BYTES):
    """Keep the site's robots rules with this check's cached pages."""
    budget = budget or HTTP_BUDGET.get()
    if time.time() >= cache.get("robots_until", 0):
        reply = fetch_public_get(base + "/robots.txt", budget=budget, maximum=MAX_ROBOTS_BYTES)
        rules = parse_robots(reply)
        cache["robots"] = reply.content.decode("utf-8") if rules else None
        cache["robots_until"] = time.time() + 3600
        if save:
            save()
    else:
        raw = cache["robots"]
        rules = (
            parse_robots(PublicResponse(200, "text/plain", raw.encode()))
            if raw is not None
            else None
        )

    def read(url):
        """Read one allowed page without following redirects."""
        if rules and not rules.allows(url.removeprefix(base)):
            raise DomainError(
                422, "robots_denied", "This site does not allow programs to read this page."
            )
        data = bytearray()
        reply = fetch_public_get(url, budget=budget, maximum=maximum, consume=data.extend)
        if reply.status != 200:
            raise DomainError(
                422,
                "source_http",
                f"Softgarden returned HTTP {reply.status}. Check the address.",
                {"http_status": reply.status},
            )
        try:
            content = data.decode("utf-8")
        except UnicodeDecodeError as error:
            raise incomplete_list() from error
        if url == base + "/jobs.feed.json" and content.lstrip().startswith("{"):
            return bytes(data)
        page = _CareersPage()
        page.feed(content)
        if page.login_title or page.access_check:
            raise DomainError(
                422, "provider_access", "Softgarden asked for a sign-in or a robot check."
            )
        return bytes(data)

    return read


def job_number(base, url):
    """Only direct links to public ads of this employer."""
    path = unquote(url.partition("?")[0])
    route = "/jobs/" if base.endswith(".career.softgarden.de") else "/job/"
    match = re.fullmatch(re.escape(base + route) + r"([0-9]+)(?:/[^/?#]*)?/?", path)
    if path.rstrip("/").rsplit("/", 1)[-1] in (".", ".."):
        return None
    return match[1] if match else None


def vacancies(body, base, language):
    """Match the public links to the board's complete list of job numbers."""
    html = body.decode()
    order = re.search(r"complete_job_id_list\s*=\s*jobs_selected\s*=\s*\[([\d,\s]*)\]", html)
    # The visible list stops at +N. The map has a marker for each office.
    offices = defaultdict(list)
    for job, place in re.findall(r"postingId:\s*(\d+),\s*geoName:\s*'((?:\\.|[^'\\])*)'", html):
        place = re.sub(
            r"\\(?:x([a-fA-F0-9]{2})|u([a-fA-F0-9]{4}))",
            lambda m: chr(int(m[1] or m[2], 16)),
            place,
        )
        offices[job].append(place.encode("utf-8", "replace").decode())
    rows = {}
    items = BeautifulSoup(html, "html.parser").select(".matchElement")
    if order and not order[1].strip() and not items:
        return []
    for item in items:
        link = item.select_one(".title a[href]")
        if not link:
            continue
        url = urljoin(base, link["href"])
        key = job_number(base, url)
        if not key:
            continue
        if key in rows and parse_qs(urlsplit(url).query).get("l") != [language]:
            continue
        locations = [
            place.get_text(" ", strip=True).rstrip(",")
            for place in item.select(".location-view-item")
        ]
        if len(offices[key]) > len(locations):
            locations.extend(offices[key])
        rows[key] = {
            "id": key,
            "title": link.get_text(" ", strip=True),
            "location": " · ".join(dict.fromkeys(locations)),
            "url": url,
        }
    if not rows or not order or {n.strip() for n in order[1].split(",")} != rows.keys():
        raise incomplete_list()
    return list(rows.values())


def feed(body, base, text):
    """Keep usable postings and report how many entries the feed accounts for."""
    from ..fetching import job_posting

    try:
        data = json.loads(body)
    except (ValueError, RecursionError) as error:
        raise incomplete_list() from error
    if not isinstance(data, dict) or data.get("@type") != "DataFeed":
        raise incomplete_list()
    entries = data.get("dataFeedElement")
    if not isinstance(entries, list):
        raise incomplete_list()
    count = data.get("numberOfItems")
    if type(count) is not int or count < 0:
        count = None
    # Pro can publish links to the employer's classic board.
    classic = base.removesuffix(".career.softgarden.de") + ".softgarden.io"
    rows = {}
    for entry in entries:
        node = entry.get("item") if isinstance(entry, dict) else None
        if not isinstance(node, dict) or node.get("@type") != "JobPosting":
            continue
        url = node.get("url")
        if not isinstance(url, str):
            continue
        key = job_number(base, url) or job_number(classic, url)
        identifier = node.get("identifier")
        if (
            not key
            or key in rows
            or not isinstance(identifier, dict)
            or str(identifier.get("value")) != key
        ):
            continue
        description = node.get("description")
        if not isinstance(description, str):
            continue
        row = job_posting(node, text(description))
        if (
            not any(character.isalnum() for character in row["posting"])
            or not row["title"]
            or row["metadata"].get("description_complete") is False
        ):
            continue
        rows[key] = {**row, "id": key, "url": url}
    if not rows and (entries or count != 0):
        raise incomplete_list()
    return list(rows.values()), max(len(entries), count or 0), count == len(entries)
