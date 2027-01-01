"""Public Phenom career search pages and full jobs on the reviewed board."""

import json
import re
from urllib.parse import parse_qs, urlencode, urlsplit

from ...errors import DomainError
from ..posting import COUNTRY_CODES

BOARD = r"[a-z0-9-]+(?:\.[a-z0-9-]+)+/(?:[a-z]{2}|global)/[a-z]{2}"
PAGE = 10
MAX_OFFSET = 1990
_ID = r"[A-Za-z0-9_-]{1,80}"


def search_url(board, city, offset):
    """Build the public search URL without the pagination flag that drops filters."""
    return f"https://{board}/search-results?" + urlencode(
        {"qcity": city, "sortBy": "Most recent", "from": offset}
        if offset
        else {"qcity": city, "sortBy": "Most recent"}
    )


def cities(config):
    """The vendor's city labels currently authorized by the owner."""
    return sorted(
        {alias for city in config["filters"]["only_cities"] for alias in config["offices"][city]}
    )


def allowed(config, url):
    """Constrain public reads to this board's locale and approved city searches."""
    board = config["board"]
    base = f"https://{board}"
    if url == f"https://{board.partition('/')[0]}/robots.txt":
        return True
    if not url.startswith(base + "/") or len(url) > 900:
        return False
    route = url[len(base) :]
    if re.fullmatch(r"/job/" + _ID, route):
        return True
    path, _, query = route.partition("?")
    if path != "/search-results":
        return False
    values = parse_qs(query, keep_blank_values=True)
    city = values.get("qcity", [""])[0]
    offset = values.get("from", ["0"])[0]
    if city not in cities(config) or not re.fullmatch(r"[0-9]{1,4}", offset):
        return False
    start = int(offset)
    return start <= MAX_OFFSET and start % PAGE == 0 and url == search_url(board, city, start)


def incomplete():
    """Report a page that cannot establish the remaining jobs or the full ad."""
    return DomainError(422, "source_partial", "Chai could not read the full Phenom page.")


def page_data(body):
    """Decode bounded embedded page data without executing the site's scripts."""
    try:
        encoded = body.decode("utf-8").partition("phApp.ddo = ")[2]
        result, _ = json.JSONDecoder().raw_decode(encoded.lstrip())
    except ValueError, RecursionError:
        raise incomplete() from None
    if not isinstance(result, dict):
        raise incomplete()
    return result


def offices(row):
    """Keep the original labels and explicit country of each independent office."""
    supplied = row.get("multi_location_array") or row.get("multi_location")
    if isinstance(supplied, list):
        entries = [entry for entry in supplied if isinstance(entry, dict)]
        if entries:
            return entries
    return [row]


def selected_office(row, labels, country):
    """Require the city and country to be stated by the same office."""
    for office in offices(row):
        city, name = office.get("city"), office.get("country")
        if (
            isinstance(city, str)
            and city in labels
            and isinstance(name, str)
            and (name.upper() == country or COUNTRY_CODES.get(name.casefold()) == country)
        ):
            return True
    return False


def reader(config, cache, save):
    """Read only robots-permitted pages, and cache data rather than whole HTML."""
    from ..discovery.network import HTTP_BUDGET, MAX_FEED_BYTES, fetch_public_get
    from ..discovery.resolution import _CareersPage
    from ..discovery.robots import cached_policy

    class Page(_CareersPage):
        """Check the document language and closing markup outside embedded scripts."""

        language = ""
        closed = False

        def handle_starttag(self, tag, attrs):
            """Read the language from the HTML root, alongside access checks."""
            if tag == "html":
                self.language = (dict(attrs).get("lang") or "").lower()
            super().handle_starttag(tag, attrs)

        def handle_endtag(self, tag):
            """Detect the end of the document without trusting script text."""
            if tag == "html":
                self.closed = True
            super().handle_endtag(tag)

    language = config["board"].rsplit("/", 1)[-1]
    budget = HTTP_BUDGET.get()
    origin = "https://" + config["board"].partition("/")[0]
    rules = cached_policy(origin, cache, save, budget)

    def read(url):
        """Apply policy before every GET and stop at an access check."""
        if not allowed(config, url):
            raise incomplete()
        if rules and not rules.allows(url.removeprefix(origin)):
            raise DomainError(
                422, "robots_denied", "This site does not allow programs to read this page."
            )
        reply = fetch_public_get(url, budget=budget, maximum=MAX_FEED_BYTES)
        if reply.status in (401, 403, 407, 451) or 300 <= reply.status < 400:
            budget.stop_access("Phenom refused public access. Chai stopped.")
        if reply.status != 200:
            raise DomainError(
                422,
                "source_http",
                "Phenom could not return this page.",
                {"http_status": reply.status},
            )
        guard = Page()
        guard.feed(reply.content.decode("utf-8", errors="replace"))
        if guard.login_title or guard.access_check:
            budget.stop_access("Phenom refused public access. Chai stopped.")
        if not guard.closed or guard.language.replace("_", "-").partition("-")[0] != language:
            raise incomplete()
        data = page_data(reply.content)
        listing = urlsplit(url).path.endswith("/search-results")
        block = data.get("eagerLoadRefineSearch" if listing else "jobDetail")
        if not isinstance(block, dict) or block.get("status") != 200:
            raise incomplete()
        payload = block.get("data")
        if not isinstance(payload, dict):
            raise incomplete()
        if listing:
            selection = payload.get("ui_selections")
            jobs = payload.get("jobs")
            total = block.get("totalHits")
            city = parse_qs(urlsplit(url).query)["qcity"][0]
            if (
                not isinstance(selection, dict)
                or selection.get("city") != [city]
                or not isinstance(jobs, list)
                or type(total) is not int
                or total < 0
            ):
                raise incomplete()
            return json.dumps({"total": total, "jobs": [summary(row) for row in jobs]}).encode()
        row = summary(payload.get("job"), description=True)
        if row["jobId"] != url.rsplit("/", 1)[-1]:
            raise incomplete()
        return json.dumps(row).encode()

    return read


def summary(row, *, description=False):
    """Keep only the fields needed to identify, scope and acquire an ad."""
    if not isinstance(row, dict):
        raise incomplete()
    identity = row.get("jobId")
    if not isinstance(identity, str) or len(identity) > 80 or not re.fullmatch(_ID, identity):
        raise incomplete()
    names = ("title", "postedDate", "type", "employmentType", "employingEntity")
    data = {field: row[field][:400] for field in names if isinstance(row.get(field), str)}
    data["jobId"] = identity
    data["multi_location_array"] = [
        {
            key: office[key][:400]
            for key in ("city", "country", "location")
            if isinstance(office.get(key), str)
        }
        for office in offices(row)
    ]
    if description and isinstance(row.get("description"), str):
        data["description"] = row["description"]
    return data


def listing(config, read):
    """Verify each city's count, paging and uniqueness before accepting it."""
    all_rows = {}
    labels = cities(config)
    for city in labels:
        known = set()
        total = None
        for offset in range(0, MAX_OFFSET + 1, PAGE):
            page = read(search_url(config["board"], city, offset))
            rows, count = page["jobs"], page["total"]
            if total is None:
                total = count
            ids = {row["jobId"] for row in rows}
            if (
                count != total
                or count > MAX_OFFSET + PAGE
                or len(rows) != min(PAGE, total - offset)
                or len(ids) != len(rows)
                or ids & known
            ):
                raise incomplete()
            known.update(ids)
            for row in rows:
                if selected_office(row, labels, config["country"]):
                    if previous := all_rows.get(row["jobId"]):
                        previous["multi_location_array"].extend(offices(row))
                    else:
                        all_rows[row["jobId"]] = row
            if len(known) == total:
                break
    return sorted(all_rows.values(), key=lambda row: row.get("postedDate", ""), reverse=True)
