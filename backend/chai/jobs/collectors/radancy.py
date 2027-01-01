"""Public Radancy location pages and their structured job ads."""

import json
import re
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from ...errors import DomainError
from .public_pages import page_reader

BOARD = r"(?:[a-z0-9-]+\.)+[a-z]+/en"
OFFICE = r"[a-z0-9-]+/[0-9]+/[0-9]+(?:-[0-9]+){1,4}/4"
# Both slugs can contain encoded non-ASCII letters. Encoded separators stay out.
_JOB = r"/en/job/(?:(?:[a-z0-9-]|%[89a-fA-F][0-9a-fA-F])+/){2}[0-9]+/([0-9]{1,30})"


def cities(config):
    """Return only the reviewed cities in the current selection."""
    return [city for city in config["filters"]["only_cities"] if city in config["offices"]]


def allowed(config, url):
    """Limit requests to this board's ads and the selected city and tenant IDs."""
    base = "https://" + config["board"]
    if url == base.removesuffix("/en") + "/robots.txt":
        return True
    if len(url) > 900 or not url.startswith(base + "/"):
        return False
    if re.fullmatch(_JOB, url.removeprefix(base.removesuffix("/en"))):
        return True
    if not url.startswith(base + "/location/"):
        return False
    route = url.removeprefix(base + "/location/")
    folder, _, number = route.rpartition("/")
    for city in cities(config):
        office = config["offices"][city]
        if route == office:
            return True
        # The next link shortens the slug, but retains all three ID fields.
        if (
            re.fullmatch(OFFICE, folder)
            and folder.partition("/")[2] == office.partition("/")[2]
            and re.fullmatch(r"[1-9][0-9]{0,2}", number)
            and 2 <= int(number) <= 100
        ):
            return True
    return False


def incomplete():
    """Report changed markup or an inconsistent result count."""
    return DomainError(422, "source_partial", "Chai could not read the full Radancy page.")


def page_data(body, url):
    """Keep only the listing rows or a single verified job for the checkpoint."""
    from ..fetching import structured_posting

    page = BeautifulSoup(body, "html.parser")
    path = urlsplit(url).path
    if job := re.fullmatch(_JOB, path):
        if not page.select_one(f'section[data-selector-name="jobdetails"][data-job-id="{job[1]}"]'):
            raise incomplete()
        ad = structured_posting(body)
        if not ad or not ad["location"] or ad["metadata"].get("description_complete") is False:
            raise incomplete()
        return ad

    section = page.select_one("section#search-results")
    if not section or section.get("data-facet-type") != "4":
        raise incomplete()
    try:
        count, size, number = (
            int(section["data-" + field])
            for field in ("total-results", "records-per-page", "current-page")
        )
    except KeyError, ValueError:
        raise incomplete() from None
    if not (0 <= count <= 2000 and 1 <= size <= 100 and 1 <= number <= 100):
        raise incomplete()
    rows = []
    for link in section.select("a[data-job-id][href]"):
        match = re.fullmatch(_JOB, link["href"])
        title = link.get_text(" ", strip=True)
        if not match or match[1] != link["data-job-id"] or not title:
            raise incomplete()
        rows.append({"id": match[1], "title": title[:400], "path": link["href"]})
    following = section.select_one("a.next:not(.disabled)[href]")
    return {
        "count": count,
        "size": size,
        "number": number,
        "rows": rows,
        "facet": section.get("data-facet-term"),
        "next": following["href"] if following else None,
    }


def reader(config, cache, save):
    """Apply the shared page checks before saving compact responses."""
    fetch = page_reader(config, cache, save, "Radancy", allowed, incomplete)

    def read(url):
        """Parse before caching so a failed read is retried."""
        return json.dumps(page_data(fetch(url), url)).encode()

    return read


def listing(config, read):
    """Check every city's page sequence and combine jobs listed in several cities."""
    origin = "https://" + config["board"].removesuffix("/en")
    rows = {}
    for city in cities(config):
        office = config["offices"][city]
        url = origin + "/en/location/" + office
        seen = set()
        for number in range(1, 101):
            page = read(url)
            if number == 1:
                count, size = page["count"], page["size"]
            if (
                page["facet"] != office.split("/")[2]
                or page["number"] != number
                or (page["count"], page["size"]) != (count, size)
                or len(page["rows"]) != min(size, count - len(seen))
            ):
                raise incomplete()
            for row in page["rows"]:
                key = row["id"]
                if key in seen:
                    raise incomplete()
                seen.add(key)
                rows.setdefault(key, row | {"cities": []})["cities"].append(city)
            if len(seen) == count:
                if page["next"]:
                    raise incomplete()
                break
            path = page["next"] or ""
            if not path.endswith("/" + office.partition("/")[2] + "/" + str(number + 1)):
                raise incomplete()
            url = origin + path
            if not allowed(config, url):
                raise incomplete()
        else:
            raise incomplete()
    return list(rows.values())
