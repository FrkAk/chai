"""One scope-confirmed public Kariyer.net search and its ads."""

import json
import re

from bs4 import BeautifulSoup

from ...common import posting_complete
from ...errors import DomainError
from ..discovery.visible import html_text, visible_html
from ..duplicate_signals import _fold
from ..fetching import _bounded_posting, _job_metadata
from .details import collect_details
from .turkish import MAX_PAGE, read_public_page

ROOT = "https://www.kariyer.net"
AD = re.compile(r"https://www\.kariyer\.net/is-ilani/([a-z0-9-]{1,250}-([0-9]{1,15}))")


def read_page(url, budget, maximum=MAX_PAGE, *, search=False):
    """Read a Kariyer page through the shared Turkish portal gate."""
    return read_public_page(url, ROOT, budget, maximum, search=search)


def _broken():
    """Reject unreadable ad structure or an unexpected address."""
    return DomainError(
        422, "provider_response", "Chai could not read the full page on Kariyer.net and stopped."
    )


def _resolve(ref):
    """Recover the provider ID without using the ad title as identity."""
    url = ROOT + "/is-ilani/" + ref
    if len(ref) > 266 or not (match := AD.fullmatch(url)):
        raise _broken()
    return match[2], url


def _words(text):
    """Compare Turkish labels with the ASCII spellings used in the public route."""
    return " ".join(_fold(text).replace("ı", "i").split())


def _listing(body, url, words, city):
    """Require the canonical URL and visible heading to retain both search fields."""
    page = BeautifulSoup(body, "html.parser")
    canonical = page.select_one('link[rel="canonical"]')
    headings = BeautifulSoup(visible_html(body), "html.parser").select("h1.search-result")
    if (
        not canonical
        or canonical.get("href") != url
        or len(headings) != 1
        or _words(html_text(str(headings[0]))[:650]) != f"{city} {words} is ilanlari"
    ):
        raise DomainError(
            422,
            "provider_response",
            "Kariyer.net did not show the words and city you chose. Check the search on the site.",
        )
    refs = {}
    for card in page.select("a.k-ad-card:not(.sponsored)[href]"):
        if card.select_one(".sponsored-title"):
            continue
        path = card["href"]
        if not path.startswith("/is-ilani/") or len(path) > 276:
            raise _broken()
        ref = path.removeprefix("/is-ilani/")
        identity, _ = _resolve(ref)
        refs.setdefault(identity, ref)
    if not refs:
        raise DomainError(
            422,
            "provider_response",
            "Chai found no ads it could read. Check the search on Kariyer.net.",
        )
    return list(refs.values())


def _date_record(page, url):
    """Choose one structured record that identifies the ad, or the sole anonymous record."""
    identity = AD.fullmatch(url)[2]
    pending = []
    for script in page.select('script[type="application/ld+json"]'):
        try:
            pending.append(json.loads(script.string or ""))
        except ValueError, RecursionError:
            continue

    records = []
    matching = []
    while pending:
        node = pending.pop()
        if isinstance(node, list):
            pending.extend(node)
        if not isinstance(node, dict):
            continue
        pending.extend(
            node[key] for key in ("@graph", "mainEntity", "itemListElement", "item") if key in node
        )
        if node.get("@type") != "JobPosting":
            continue
        address_fields = ("url", "@id", "mainEntityOfPage")
        addresses = [node[key] for key in address_fields if key in node]
        named = bool(addresses) or "identifier" in node
        records.append((node, named))
        number = node.get("identifier")
        if isinstance(number, dict):
            number = number.get("value")
        if (
            all(
                (value.get("@id") if isinstance(value, dict) else value)
                in (url, url.removeprefix(ROOT))
                for value in addresses
            )
            and (
                "identifier" not in node
                or (isinstance(number, (str, int)) and str(number) == identity)
            )
            and named
        ):
            matching.append(node)
    if len(matching) == 1:
        return matching[0]
    if len(records) == 1 and not records[0][1]:
        return records[0][0]
    return {}


def detail(body, url):
    """Read full public text and a date only when explicitly marked as publication."""
    page = BeautifulSoup(body, "html.parser")
    canonical = page.select_one('link[rel="canonical"]')
    if not canonical or canonical.get("href") != url:
        raise _broken()
    fields = {}
    for field, selector in (
        ("title", "h1 .job-title"),
        ("company", ".company-name-hover, h1.title .vue-clamp:not(.job-title)"),
        ("location", ".company-location"),
        ("posting", ".job-detail-container-description"),
    ):
        node = page.select_one(selector)
        fields[field] = html_text(str(node)) if node else ""
        if not fields[field]:
            raise _broken()
    metadata = {"extraction": "html"}
    if posted := _date_record(page, url).get("datePosted"):
        metadata.update(_job_metadata({"datePosted": posted}))
    item = _bounded_posting({**fields, "metadata": metadata})
    if not posting_complete(item["posting"], item["metadata"], {}):
        raise _broken()
    return item


def collect(config, source, budget, limit):
    """Read the scoped first page and resume details by public ad reference."""
    city = _words(config.location.split(",")[0])
    words = _words(config.query)

    def listing():
        """Send the public word and city route without a fallback to generic ads."""
        if not re.fullmatch(r"[a-z0-9]+(?: [a-z0-9]+)*", city) or not re.fullmatch(
            r"[a-z0-9]+(?: [a-z0-9]+)*", words
        ):
            raise DomainError(
                422, "source_provider", "Enter words and a city in Türkiye for Kariyer.net."
            )
        url = f"{ROOT}/is-ilanlari/{city.replace(' ', '-')}-{words.replace(' ', '+')}"
        return _listing(read_page(url, budget, search=True), url, words, city)

    def read(url):
        """Open one ad through the same gate as the list."""
        return detail(read_page(url, budget, search=True), url)

    return collect_details(config, source, "kariyer", min(limit, 30), listing, _resolve, read)
