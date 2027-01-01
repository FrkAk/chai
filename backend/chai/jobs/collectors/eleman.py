"""One page of Eleman.net ads for an explicit city and search."""

import json
import re
import time
from urllib.parse import urlencode

from bs4 import BeautifulSoup

from ...common import encode, posting_complete
from ...errors import DomainError
from ..discovery.network import PublicResponse, fetch_public_get
from ..discovery.resolution import _CareersPage
from ..discovery.robots import MAX_ROBOTS_BYTES, parse_robots
from ..discovery.visible import html_text
from ..duplicate_signals import _fold
from ..fetching import _bounded_posting, _job_metadata, structured_posting
from .details import collect_details

ROOT = "https://www.eleman.net"
AD = re.compile(r"https://www\.eleman\.net/is-ilani/([a-z0-9-]{1,250}-i([0-9]{1,15}))")
MAX_PAGE = 2 * 1024 * 1024


def _broken():
    """Never turn a partial answer into an empty collection."""
    return DomainError(
        422, "provider_response", "Chai could not read the full page on Eleman.net and stopped."
    )


def _get(path, budget, maximum):
    """Refuse redirects and stop all searches when the site refuses access."""
    reply = fetch_public_get(ROOT + path, budget=budget, maximum=maximum)
    if 300 <= reply.status < 400 or reply.status in (401, 403):
        budget.stop_access("Eleman.net did not return the public page. Chai stopped.")
    page = _CareersPage()
    page.feed(reply.content.decode(errors="replace"))
    if page.access_check or page.login_title:
        budget.stop_access("Eleman.net asked for a sign-in or a robot check. Chai stopped.")
    return reply


def _rules(budget):
    """Keep the last readable robots.txt privately at the gate for one day."""
    db = budget.store.db
    cached = db.one(
        "SELECT json_extract(runtime,'$.robots') AS rules FROM providers WHERE id='eleman'"
    )["rules"]
    if cached:
        stamp, text = json.loads(cached)
        if stamp <= time.time() < stamp + 86400:
            return parse_robots(PublicResponse(200, "text/plain", text.encode()))
    reply = _get("/robots.txt", budget, MAX_ROBOTS_BYTES)
    rules = parse_robots(reply)
    if rules is None:
        raise DomainError(422, "robots_unavailable", "Eleman.net did not provide its robots.txt.")
    with db.transaction() as conn:
        conn.execute(
            "UPDATE providers SET runtime=json_set(runtime,'$.robots',?) WHERE id='eleman'",
            (encode([time.time(), reply.content.decode()]),),
        )
    return rules


def read_page(url, budget, maximum=MAX_PAGE):
    """Check the exact path, including query parameters, before opening it."""
    path = url.removeprefix(ROOT)
    if not _rules(budget).allows(path):
        raise DomainError(
            422, "robots_denied", "Eleman.net does not allow programs to read this page."
        )
    reply = _get(path, budget, min(maximum, MAX_PAGE))
    if reply.status in (404, 410):
        raise DomainError(
            422,
            "source_http",
            "Eleman.net could not find this page.",
            {"http_status": reply.status},
        )
    if reply.status != 200:
        raise _broken()
    try:
        body = reply.content.decode()
    except UnicodeDecodeError:
        raise _broken() from None
    if not re.search(r"</body>\s*</html>\s*$", body, re.IGNORECASE):
        raise _broken()
    return body


def _resolve(ref):
    """Derive a stable numeric identity even if the title in the link changes."""
    url = ROOT + "/is-ilani/" + ref
    if not (match := AD.fullmatch(url)):
        raise _broken()
    return match[2], url


def _listing(body, query, city):
    """Check both selected filters and every card before accepting the list."""
    page = BeautifulSoup(body, "html.parser")
    chosen = [tag.get_text(strip=True) for tag in page.select(".ysecim")]
    # The same tag appears twice for desktop and phone. Check the two fields separately.
    words = page.select_one("input#aranan-kelime")
    place = page.select_one("input#sehir2_page")
    if (
        len(chosen) < 2
        or not words
        or words.get("value") != chosen[0]
        or not place
        or place.get("value", "").partition(" - ")[0] != chosen[1]
        or chosen[0].casefold() != query.casefold()
        or _fold(chosen[1]).replace("ı", "i") != city
    ):
        raise DomainError(
            422,
            "provider_response",
            "Eleman.net did not show the words and city you chose. Check the search on the site.",
        )
    refs = {}
    for card in page.select('[id^="ilan_id_"]'):
        link = card.select_one("a[href]")
        if (
            not link
            or not (match := AD.fullmatch(link["href"]))
            or card["id"] != "ilan_id_" + match[2]
        ):
            raise _broken()
        refs.setdefault(match[2], match[1])
    if not refs:
        raise DomainError(
            422,
            "provider_response",
            "Chai found no ads it could read. Check the search on Eleman.net.",
        )
    return list(refs.values())


def _detail(body, url):
    """Fall back to the visible ad when the embedded description breaks JSON."""
    page = BeautifulSoup(body, "html.parser")
    canonical = page.select_one('link[rel="canonical"]')
    if not canonical or canonical.get("href") != url:
        raise _broken()
    item = structured_posting(body)
    if item and item["title"] and posting_complete(item["posting"], item["metadata"], {}):
        return item
    fields = {}
    for field, selector in (
        ("title", "h1 .u-text-ilan-baslik"),
        ("company", "h1 .u-text-ilan-altbaslik"),
        ("location", ".c-box__header .u-font-size-sm.u-gap-right-medium .notranslate"),
        ("posting", ".d-information .u-font-size-sm"),
    ):
        node = page.select_one(selector)
        fields[field] = html_text(str(node)) if node else ""
        if not fields[field]:
            raise _broken()
    # Raw line breaks in a description need not cost the ad its publication date.
    metadata = {"date_posted": None}
    for script in page.select('script[type="application/ld+json"]'):
        try:
            data = json.loads(script.string or "", strict=False)
        except ValueError, RecursionError:
            continue
        if isinstance(data, dict) and data.get("@type") == "JobPosting":
            metadata = _job_metadata({"datePosted": data.get("datePosted")})
            break
    metadata["extraction"] = "html"
    item = _bounded_posting({**fields, "metadata": metadata})
    if not posting_complete(item["posting"], metadata, {}):
        raise _broken()
    return item


def collect(config, source, budget, limit):
    """Resume by ad reference, checking robots even on a restart."""

    def listing():
        """Use the city search route, never the site's autocomplete."""
        city = _fold(config.location.split(",")[0].strip()).replace("ı", "i")
        slug = re.sub(r"\s+", "-", city)
        if not re.fullmatch("[a-z0-9-]+", slug):
            raise DomainError(422, "source_provider", "Enter a city in Türkiye for Eleman.net.")
        query = urlencode({"aranan": config.query, "arandi": "e"})
        return _listing(read_page(f"{ROOT}/is-ilanlari/{slug}?{query}", budget), config.query, city)

    def read(url):
        """Read a single ad under the same gate as the list."""
        return _detail(read_page(url, budget), url)

    return collect_details(config, source, "eleman", min(limit, 30), listing, _resolve, read)
