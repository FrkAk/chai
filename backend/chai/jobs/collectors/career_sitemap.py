"""Reviewed careers sitemaps and their structured ad pages."""

import json
import re
from urllib.parse import unquote

from ...errors import DomainError
from ..posting import names_city

SUXESS_BOARD = r"[a-z0-9-]+(?:\.[a-z0-9-]+)+/[a-z]{2}"
TYPO3_BOARD = r"[a-z0-9-]+(?:\.[a-z0-9-]+)+/(?:[A-Za-z0-9_-]+/){0,2}[A-Za-z0-9_-]+"


def listing_url(config):
    """Use only the exact reviewed sitemap, including any required query."""
    return "https://" + config["board"].partition("/")[0] + config.get("sitemap", "/sitemap.xml")


def allowed(config, url):
    """Limit each reviewed board to its own policy, sitemap and localized job routes."""
    board = config["board"]
    origin = "https://" + board.partition("/")[0]
    if url in (origin + "/robots.txt", listing_url(config)):
        return True
    prefix = f"https://{board}/job/"
    if not url.startswith(prefix) or len(url) > 2000:
        return False
    route = url[len(prefix) :]
    if "sitemap" in config:
        return bool(re.fullmatch(r"[a-zA-Z0-9-]+-[0-9]{1,20}", route))
    slug, _, number = route.partition("/")
    try:
        decoded = unquote(slug, errors="strict")
    except UnicodeDecodeError:
        return False
    return bool(
        re.fullmatch(r"[A-Za-z0-9_-]{1,80}", number)
        and decoded not in ("", ".", "..")
        and decoded.isprintable()
        and not re.search(r"[/\\%?#\s]", decoded)
    )


def reader(config, cache, save):
    """Keep only job addresses and usable structured ads in the checkpoint."""
    from ..discovery.network import HTTP_BUDGET, fetch_public_get
    from ..discovery.resolution import _CareersPage
    from ..discovery.robots import cached_policy
    from ..discovery.sitemap import MAX_SITEMAP_BYTES, parse_sitemap, sitemap_scope
    from ..fetching import structured_posting

    host, _, portal = config["board"].partition("/")
    origin = "https://" + host
    scope = sitemap_scope(listing_url(config).partition("?")[0], f"/{portal}/job")
    budget = HTTP_BUDGET.get()
    rules = cached_policy(origin, cache, save, budget)

    def read(url):
        """Refuse redirects and access checks before interpreting the response."""
        path = url.removeprefix(origin)
        if not allowed(config, url) or (rules and not rules.allows(path)):
            raise DomainError(
                422, "robots_denied", "This site does not allow programs to read this page."
            )
        listing = url == listing_url(config)
        try:
            reply = fetch_public_get(
                url, budget=budget, maximum=MAX_SITEMAP_BYTES if listing else 2_000_000
            )
        except DomainError as error:
            # Old links are common, but a long streak suggests the board moved.
            if not listing and error.code == "source_redirect":
                if not cache.get("ad_read"):
                    cache["redirects"] = cache.get("redirects", 0) + 1
                return b"{}"
            raise
        if not listing:
            cache.pop("redirects", None)
            if reply.status == 200:
                cache["ad_read"] = True
        if reply.status in (401, 403, 407, 451):
            budget.stop_access("The job site refused access. Chai stopped.")
        if reply.status != 200:
            raise DomainError(
                422, "source_http", "Chai could not open this page.", {"http_status": reply.status}
            )
        if listing and "xml" in reply.content_type.lower():
            result = parse_sitemap(reply, scope)
            urls = [link for link in result.urls if allowed(config, link)]
            if not urls:
                raise DomainError(422, "source_partial", "Chai found no job links in the sitemap.")
            return json.dumps(urls).encode()
        body = reply.content.decode("utf-8-sig", errors="replace")
        guard = _CareersPage()
        guard.feed(body)
        if guard.login_title or guard.access_check:
            budget.stop_access("The job site refused access. Chai stopped.")
        if listing:
            raise DomainError(422, "source_partial", "Chai could not read the sitemap.")
        job = structured_posting(body, sections=config.get("sections"))
        if (
            not job
            or not all(job[key] for key in ("title", "company", "location"))
            or job["metadata"].get("description_complete") is False
        ):
            return b"{}"
        return json.dumps(job).encode()

    return read


def candidates(urls, config):
    """A city in a slug sets reading order only. Other offices may be on the page."""
    cities = config["filters"]["only_cities"]
    near, other = [], []
    seen = set()
    for url in urls:
        route = url.removeprefix(f"https://{config['board']}/job/")
        slug, _, number = route.rpartition("-" if "sitemap" in config else "/")
        if number in seen:
            continue
        seen.add(number)
        label = unquote(slug).replace("_", " ")
        group = near if any(names_city(label, city) for city in cities) else other
        group.append({"url": url, "id": number})
    return near + other
