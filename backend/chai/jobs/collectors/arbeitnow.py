"""Arbeitnow: the newest jobs of its free public job board API, the German ones kept.

``GET /api/job-board-api?page=N`` lists the jobs of several country sites, newest
first; the host of each job's ``url`` names its site. Pages are composed and cached
per site, so neither a page's size nor ``meta.from``/``meta.to`` tells how much of
the board a check read: each check reads the first ``max_pages`` pages, built here
rather than taken from ``links.next``, and never marks a job no longer listed.
Terms (https://www.arbeitnow.com/terms): personal, non-commercial use with a link
back to Arbeitnow.
"""

from __future__ import annotations

import json
import re
from itertools import pairwise
from urllib.parse import urlsplit

from bs4 import BeautifulSoup
from pydantic import BaseModel, ConfigDict, Field

from ...career.preferences import countries
from ...errors import DomainError
from ..duplicate_signals import location_parts, words
from ..posting import CITIES, matches_filters, remote_place

API = "https://www.arbeitnow.com/api/job-board-api"


class ArbeitnowConfig(BaseModel):
    """How many of the newest pages a check reads, and whether only visa sponsors count."""

    model_config = ConfigDict(extra="forbid", strict=True)
    max_pages: int = Field(default=2, ge=1, le=3)
    visa_sponsorship: bool = False


def _site(row: dict) -> str:
    """The country site that lists a job, such as "arbeitnow.nl". The German one ends in ".com"."""
    return str(urlsplit(str(row.get("url") or "")).hostname or "").removeprefix("www.")


def in_germany(row: dict) -> bool:
    """Whether a job may be in Germany.

    The place filter decides remote jobs. For other jobs a named country decides first,
    then the country site that lists the job.
    """
    location = str(row.get("location") or "").strip()
    if row.get("remote") is True or remote_place(location, {}) is not None:
        return matches_filters(
            {"location": location, "metadata": {"remote": row.get("remote")}},
            {"locations": ["Germany", *CITIES, "Remote"]},
        )
    # Each word and each pair of words read as a place too; "us" is skipped, as in
    # duplicate_signals' _COUNTRY_SUFFIX: it is a word as often as the country.
    tokens = [token for token in words(location) if token != "us"]
    pairs = [f"{first} {second}" for first, second in pairwise(tokens)]
    countries = location_parts(location)[1] | location_parts(",".join(tokens + pairs))[1]
    if countries:
        return "DE" in countries
    if location.upper() == "DE":
        return True
    if not location:
        return not re.fullmatch(r"arbeitnow\.(?:co\.)?[a-z]{2}", _site(row))
    return _site(row) == "arbeitnow.com"


def _location(row: dict) -> str:
    """The place of a kept job. Without one, a job that is not remote is in the site's country."""
    place = row.get("location") or ""
    if str(place).strip() or row.get("remote") is True or _site(row) != "arbeitnow.com":
        return place
    return "Germany"


def _ad_text(row, text):
    """Leave off only the last site link, such as “Find Jobs in France on Arbeitnow”."""
    description = row.get("description") or ""
    posting = text(description)
    if not posting.endswith(" on Arbeitnow"):
        return posting
    links = BeautifulSoup(description, "html.parser").find_all("a")
    if not links:
        return posting
    link = links[-1]
    # The home page and the English jobs list have different introductions and labels.
    route = re.fullmatch(
        r"https://(?:www\.)?arbeitnow\.com(/english-speaking-jobs)?/?", link.get("href", "")
    )
    if not route:
        return posting
    intro, start = (
        ("Find more ", "English Speaking Jobs in ") if route[1] else ("Find ", "Jobs in ")
    )
    label = " ".join(link.get_text().split())
    place = label.removeprefix(start)
    # A longer label can be the employer's own sentence, even on the home page.
    if (
        not place
        or place == label
        or (place != row.get("location") and place not in countries().values())
    ):
        return posting
    tail = " ".join("".join(link.find_all_next(string=True)).split())
    if tail != label + " on Arbeitnow":
        return posting
    # Keep “Find” inside an employer's sentence. The site can also put it
    # right after the last word of the ad, without a space.
    ad = posting.removesuffix(intro + tail)
    if ad.endswith(" ") and not ad.rstrip().endswith((".", "!", "?")):
        return posting
    return ad.rstrip()


def collect(fetch, text, config: dict, source: dict) -> list[dict]:
    """One posting per slug of the German jobs on the first pages (a Test reads one)."""
    rows, pages = [], 1 if source.get("preview") else config.get("max_pages", 2)
    for number in range(1, pages + 1):
        url = f"{API}?page={number}"
        if config.get("visa_sponsorship"):
            # Documented as a filter for sponsors only; false is not known to filter.
            url += "&visa_sponsorship=true"
        try:
            page = json.loads(fetch(url))
        except ValueError, UnicodeError:
            page = None
        data = page.get("data") if isinstance(page, dict) else None
        if not isinstance(data, list):
            # An answer without the list is an error, never an empty board.
            raise DomainError(
                503,
                "source_unavailable",
                "Chai could not read the list of jobs from Arbeitnow. Try again later.",
            )
        found = [row for row in data if isinstance(row, dict)]
        rows.extend(found)
        if not found or not (page.get("links") or {}).get("next"):
            break
    kept = {}
    for row in rows:
        slug = str(row.get("slug") or "")
        if slug and slug not in kept and in_germany(row):
            kept[slug] = row
    source["listed"] = len(kept)
    # Older pages stay unread: the run is partial, and nothing it missed is unlisted.
    source["candidate_capped"] = True
    return [
        {
            "source_key": f"arbeitnow:{slug}",
            "title": row.get("title") or "Untitled role",
            "company": row.get("company_name") or "",
            "location": _location(row),
            "url": row.get("url") or "",
            "posting": _ad_text(row, text),
            "metadata": {
                "source": "arbeitnow",
                "via": "arbeitnow",
                "attribution_url": row.get("url") or "https://www.arbeitnow.com",
                "external_id": slug,
                "remote": row.get("remote"),
                "tags": row.get("tags") or [],
                "job_types": row.get("job_types") or [],
                "published_at": row.get("created_at"),
            },
            "raw": row,
        }
        for slug, row in kept.items()
    ]
