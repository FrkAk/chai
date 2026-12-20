"""One owner preview of a public careers sitemap."""

import re
from typing import Literal

from bs4.exceptions import ParserRejectedMarkup

from ...errors import DomainError
from ..collectors.policy import ProviderBudget, ProviderDeferred
from .network import fetch_public_get
from .robots import MAX_ROBOTS_BYTES, parse_robots
from .sitemap import MAX_SITEMAP_BYTES, SitemapScope, parse_sitemap

_UNAVAILABLE = ("source_redirect", "source_unavailable", "unreachable_url")
_UNSUPPORTED = ("source_encoding", "source_partial", "source_too_large")


def _detail(
    url: str, budget: ProviderBudget
) -> dict | Literal["unavailable", "unsupported", "missing"]:
    """Return one structured preview or the reason this page could not contribute one."""
    from ..fetching import structured_posting

    try:
        response = fetch_public_get(url, budget=budget, maximum=2_000_000)
    except DomainError as error:
        if budget.blocked:
            raise budget.blocked
        if error.code in _UNAVAILABLE:
            return "unavailable"
        if error.code in _UNSUPPORTED:
            return "unsupported"
        raise

    if response.status not in (200, 206):
        return "unavailable"
    if response.status != 200 or not re.fullmatch(
        r'text/html(?:[ \t]*;[ \t]*charset[ \t]*=[ \t]*(?:utf-8|"utf-8"))?',
        response.content_type.strip(" \t"),
        re.ASCII | re.IGNORECASE,
    ):
        return "unsupported"
    try:
        job = structured_posting(response.content.decode("utf-8-sig"))
        if not job:
            return "missing"
        fields = {key: job[key] for key in ("title", "company", "location")}
        # Escaped unpaired surrogates in JSON cannot be serialized as UTF-8.
        for value in fields.values():
            value.encode()
    except ValueError, ParserRejectedMarkup:
        return "unsupported"
    return {
        **fields,
        "url": url,
        "description_complete": job["metadata"].get("description_complete", True),
    }


def _preview(scope: SitemapScope, budget: ProviderBudget, result: dict) -> str:
    """Check policy once, then sample allowed pages in sitemap order."""
    robots_url = scope.origin + "/robots.txt"
    if scope.url == robots_url:
        raise DomainError(422, "invalid_url", "Enter the sitemap URL instead of robots.txt.")
    robots = parse_robots(fetch_public_get(robots_url, budget=budget, maximum=MAX_ROBOTS_BYTES))
    if robots is not None and not robots.allows(scope.url.removeprefix(scope.origin)):
        return "sitemap_denied"

    listing = parse_sitemap(
        fetch_public_get(scope.url, budget=budget, maximum=MAX_SITEMAP_BYTES), scope
    )
    urls = [url for url in listing.urls if url not in (robots_url, scope.url)]
    result.update(
        eligible=len(urls),
        filtered=listing.filtered + len(listing.urls) - len(urls),
        rejected=listing.rejected,
    )
    if not urls:
        return "unsupported" if listing.rejected else "empty"

    for url in urls[:20]:
        if result["attempted"] == 3:
            break
        if robots is not None and not robots.allows(url.removeprefix(scope.origin)):
            result["denied"] += 1
            continue
        result["attempted"] += 1
        detail = _detail(url, budget)
        if isinstance(detail, str):
            result[detail] += 1
        else:
            result["items"].append(detail)

    if result["items"]:
        complete = all(item["description_complete"] for item in result["items"])
        return (
            "ok"
            if complete and len(result["items"]) == len(urls) and not listing.rejected
            else "partial"
        )
    if result["unavailable"]:
        return "unavailable"
    if result["unsupported"]:
        return "unsupported"
    return "missing" if result["missing"] else "denied"


def read_sitemap(scope: SitemapScope, budget: ProviderBudget) -> dict:
    """Keep earlier postings on a stop, but propagate workspace and permission failures."""
    result = {
        "automatic_collection": False,
        "retry_at": None,
        "eligible": 0,
        "filtered": 0,
        "rejected": 0,
        "denied": 0,
        "attempted": 0,
        "unavailable": 0,
        "unsupported": 0,
        "missing": 0,
        "items": [],
    }
    try:
        result["status"] = _preview(scope, budget, result)
    except DomainError as error:
        # A response can set a cooldown even when reading or closing its body failed.
        if isinstance(budget.blocked, ProviderDeferred):
            result["status"] = budget.blocked.code
            if budget.blocked.next_run_at:
                result["retry_at"] = budget.store.get(budget.provider)["runtime"]["next_allowed_at"]
        elif error.code in (
            "blocked_site",
            "provider_redirect",
            "private_url",
            "robots_invalid",
            "robots_pacing",
            "robots_unavailable",
            "sitemap_unsupported",
            "sitemap_unavailable",
        ):
            result["status"] = error.code
        elif error.code in _UNAVAILABLE:
            result["status"] = (
                "robots_unavailable" if budget.requests == 1 else "sitemap_unavailable"
            )
        elif error.code in _UNSUPPORTED or error.code in (
            "source_format",
            "source_xml_declarations",
        ):
            result["status"] = "robots_invalid" if budget.requests == 1 else "sitemap_unsupported"
        else:
            raise
    result["requests"] = budget.requests
    result["unchecked"] = result["eligible"] - result["denied"] - result["attempted"]
    budget.require_active()
    return result
