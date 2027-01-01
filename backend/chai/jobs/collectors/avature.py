"""Public Avature search pages and job details."""

import re
import time
from datetime import datetime
from urllib.parse import parse_qs, unquote, urlencode, urljoin, urlsplit

from bs4 import BeautifulSoup

from ...errors import DomainError
from ..discovery.network import HTTP_BUDGET, PublicResponse, fetch_public_get
from ..discovery.robots import MAX_ROBOTS_BYTES, parse_robots
from ..places import named_points, place

PAGE_LIMIT = 15
_NUMBER = r"(?:[0-9]{1,9}|[0-9]{1,3}(?:,[0-9]{3}){1,2})"
_RESULTS = re.compile(
    rf"(?<![\w,])({_NUMBER})\s*-\s*({_NUMBER})\s+of\s+({_NUMBER})(\+)?\s+results?\b",
    re.IGNORECASE,
)


def partial():
    """A broken search or ad cannot establish what this portal offers."""
    return DomainError(422, "source_partial", "Chai could not read the full Avature page.")


def cities_to_search(filters):
    """The selected office names that the portal receives as search words."""
    cities = filters.get("locations") or [
        place(circle["id"], distinguish=False)["name"] for circle in filters.get("circles") or ()
    ]
    return list(dict.fromkeys(cities))


def office_filters(filters):
    """Keep chosen centres. Resolve names only for a watch saved without place IDs."""
    if filters.get("circles") or not filters.get("locations"):
        return filters
    points = filters.get("office_ids")
    if points is None:
        points = {
            identifier
            for name in filters["locations"]
            for identifier in named_points(name, filters.get("countries", ()))
        }
    return {**filters, "circles": [{"id": point, "km": 0} for point in sorted(points)]}


def search_url(board, city):
    """Use the public search field and keep it separate from the endpoint."""
    return f"https://{board}SearchJobs/" + ("?" + urlencode({"search": city}) if city else "")


def _path(board, url):
    """Require the exact HTTPS host before interpreting a public link."""
    if len(url) > 2000:
        return None
    page = urlsplit(url)
    host, _, portal = board.partition("/")
    path = unquote(page.path)
    if (
        page.scheme != "https"
        or page.netloc != host
        or page.fragment
        or "\\" in path
        or {".", ".."}.intersection(path.split("/"))
    ):
        return None
    return page, "/" + portal


def job_number(board, url):
    """Accept only job routes below this portal, without credentials or arbitrary parameters."""
    if not (target := _path(board, url)):
        return None
    page, portal = target
    route = page.path.removeprefix(portal)
    if route == page.path:
        return None
    if not page.query:
        match = re.fullmatch(r"(?:Job|Folder)Detail/(?:(?P<slug>[^/]+)/)?(?P<id>[0-9]+)/?", route)
        if match:
            slug = unquote(match["slug"] or "")
            if "/" not in slug:
                return match["id"]
        return None
    if route.rstrip("/") in {"JobDetail", "FolderDetail"}:
        query = parse_qs(page.query, keep_blank_values=True)
        if set(query) == {"jobId"} and len(query["jobId"]) == 1:
            (key,) = query["jobId"]
            if re.fullmatch(r"[0-9]+", key):
                return key
    return None


def page_offset(board, city, url):
    """Authorize a same-search continuation and read its numeric position."""
    if not (target := _path(board, url)):
        return None
    page, portal = target
    query = parse_qs(page.query, keep_blank_values=True)
    path = unquote(page.path).rstrip("/")
    if path == portal + "SearchJobs":
        if query.pop("search", [""]) != [city]:
            return None
    elif path != portal + "SearchJobs/" + city or not city:
        return None
    offsets = []
    for key, values in query.items():
        if len(values) != 1 or not re.fullmatch(r"[0-9]{1,6}", values[0]):
            return None
        if key in {"offset", "jobOffset", "folderOffset"}:
            offsets.append(int(values[0]))
        elif key not in {"jobRecordsPerPage", "folderRecordsPerPage"}:
            return None
    return (offsets or [0])[0] if len(offsets) <= 1 else None


def reader(board, cache, save):
    """Check robots for each request and keep its recent policy with the task."""
    from ..discovery.resolution import _CareersPage

    budget = HTTP_BUDGET.get()
    host = board.partition("/")[0]
    if time.time() >= cache.get("avature_robots_until", 0):
        response = fetch_public_get(
            f"https://{host}/robots.txt", budget=budget, maximum=MAX_ROBOTS_BYTES
        )
        if response.status in (401, 403):
            raise DomainError(422, "provider_access", "This Avature site refused access.")
        rules = parse_robots(response)
        cache["avature_robots"] = response.content.decode("utf-8-sig") if rules else None
        cache["avature_robots_until"] = time.time() + 3600
        save()
    else:
        raw = cache["avature_robots"]
        rules = (
            parse_robots(PublicResponse(200, "text/plain", raw.encode()))
            if raw is not None
            else None
        )

    def read(url):
        """Stop on access checks or incomplete responses and follow no redirect."""
        target = _path(board, url)
        if target is None:
            raise partial()
        page, _ = target
        path = page.path + ("?" + page.query if page.query else "")
        if rules and not rules.allows(path):
            raise DomainError(
                422, "robots_denied", "This Avature site does not allow this page to be read."
            )
        data = bytearray()
        response = fetch_public_get(
            url, budget=budget, maximum=4 * 1024 * 1024, consume=data.extend
        )
        if response.status in (401, 403):
            raise DomainError(422, "provider_access", "This Avature site refused access.")
        if response.status != 200:
            raise DomainError(
                422,
                "source_http",
                f"Avature returned HTTP {response.status}. Check the address.",
                {"http_status": response.status},
            )
        try:
            html = data.decode()
        except UnicodeDecodeError as error:
            raise partial() from error
        parser = _CareersPage()
        parser.feed(html)
        if parser.login_title or parser.access_check:
            raise DomainError(
                422, "provider_access", "This Avature site asked for a sign-in or robot check."
            )
        if not html.rstrip().lower().endswith("</html>"):
            raise partial()
        return bytes(data)

    return read


def listing(board, body, url, city):
    """Read distinct posting links, their listed offices, and the next page link."""
    page = BeautifulSoup(body, "html.parser")
    language = page.html.get("lang", "") if page.html else ""
    language = language.casefold().replace("_", "-").partition("-")[0]
    if language and language != "en":
        raise DomainError(422, "source_partial", "Avature returned the page in another language.")
    search = page.select_one("input[name=search]")
    if city and (search is None or search.get("value") != city):
        raise partial()
    controls = page.select_one(".list-controls")
    if controls is None:
        raise partial()
    counter = controls.get_text(" ", strip=True)
    if len(counter) > 2048:
        raise partial()
    count = _RESULTS.search(counter)
    rows = {}
    for card in page.select(".article--result, .article--jobs"):
        for link in card.select("a[href]"):
            address = urljoin(url, link["href"])
            if key := job_number(board, address):
                break
        else:
            if card.select_one("a[href]"):
                raise partial()
            continue
        if key in rows or not (title := link.get_text(" ", strip=True)):
            raise partial()
        offices = card.select(".list-item-jobCity, .list-item-jobState, .list-item-jobCountry")
        location = ", ".join(filter(None, (node.get_text(" ", strip=True) for node in offices)))
        if len(location) > 2000:
            raise partial()
        rows[key] = {"id": key, "title": title, "location": location, "url": address}
    reported = (0, False)
    if count:
        first, last, stated = (int(value.replace(",", "")) for value in count.group(1, 2, 3))
        offset = page_offset(board, city, url)
        if offset is None or first != offset + 1 or last - first + 1 != len(rows) or last > stated:
            raise partial()
        reported = stated, bool(count[4])
    elif rows or not re.fullmatch(r"(?:0 results|no jobs found)", counter, re.IGNORECASE):
        raise partial()
    next_link = page.select_one(
        ".list-controls__pagination a[aria-label*='Next Page'][href], a[rel~=next][href]"
    )
    has_more = bool(count and (last < stated or count[4]))
    if has_more != bool(next_link):
        raise partial()
    return list(rows.values()), reported, urljoin(url, next_link["href"]) if next_link else None


def posting(body, identity):
    """Read each individual office, the description and fields on a public job page."""
    page = BeautifulSoup(body, "html.parser")
    fields = {}
    for field in page.select("article.article--details .article__content__view__field"):
        label = field.select_one(".article__content__view__field__label")
        value = field.select_one(".article__content__view__field__value")
        if label and value:
            fields[label.get_text(" ", strip=True).casefold()] = value.get_text(" ", strip=True)
    description = page.select_one(
        ".tf_replaceFieldVideoTokens .article__content__view__field__value"
    )
    if (
        not description
        or not description.get_text(strip=True)
        or fields.get("job id", identity) != identity
    ):
        raise partial()
    offices = (
        ", ".join(
            part.strip() for part in item.get_text(" ", strip=True).split(" - ") if part.strip()
        )
        for item in page.select("article.article--details .list--locations li")
    )
    location = " · ".join(dict.fromkeys(filter(None, offices)))
    if len(location) > 2000:
        raise partial()
    date = fields.get("posted since")
    try:
        posted = datetime.strptime(date, "%d-%b-%Y").date().isoformat() if date else None
    except ValueError:
        posted = None
    mode = fields.get("work mode", "").partition(" (")[0].casefold()
    return {
        "location": location,
        "posting": str(description),
        "company": fields.get("company"),
        "published_at": posted,
        "job_type": [fields[key] for key in ("employment type", "job type") if fields.get(key)],
        "workplace_type": {"hybrid": "hybrid", "remote": "remote", "office": "onsite"}.get(mode),
    }
