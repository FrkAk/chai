"""One page per approved career-ops Map search and one optional lookup of board details."""

import hashlib
import json
import re
from collections import defaultdict, deque
from datetime import date, timedelta
from itertools import zip_longest
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator

from ...common import encode, unique_keys, visible_text
from ...dates import publication_day
from ...errors import DomainError
from ...web_lines import source_url
from ..posting import circle_match, names_city
from .policy import MAP_URL, refuse_blocked_site

CardId = Annotated[str, Field(pattern=r"^jc_[0-9a-f]{24}$")]
MAX_SEARCHES = 120


class Words(BaseModel, strict=True, extra="forbid", frozen=True):
    """The exact search and country the owner saw."""

    query: str = Field(min_length=1, max_length=200)
    candidate_country: str = Field(pattern=r"^[A-Z]{2}$")

    @field_validator("query")
    @classmethod
    def check_query(cls, value):
        """Refuse hidden characters or a search outside the Map's word limit."""
        if not _plain(value, 200) or len(value.split()) > 10:
            raise ValueError("Check the words of the search.")
        return value


class MapSearch(BaseModel, strict=True, extra="forbid"):
    """What the owner sees in the review and confirms with the other sources."""

    destination: Literal[MAP_URL]
    days: Literal[14]
    searches: list[Words] = Field(max_length=MAX_SEARCHES)


class Search(Words):
    """The first page only, with the approved date rule applied."""

    posted_since: date
    limit: Literal[50] = 50


class Lookup(BaseModel, strict=True, extra="forbid", frozen=True):
    """Only card numbers from the day's searches go back to the Map."""

    ids: list[CardId] = Field(min_length=1, max_length=50)


class MapPaused(DomainError):
    """An explicit pause, access check or incompatible reply ends today's visits."""

    def __init__(self):
        """Keep outside text out of the reason."""
        super().__init__(409, "map_paused", "The career-ops Map is paused until tomorrow.")


def _plain(value, maximum):
    """Require one bounded visible line without changing its words."""
    return (
        isinstance(value, str)
        and 0 < len(value) <= maximum
        and value.isprintable()
        and value.strip() == value
        and visible_text(value) == value
    )


def _card(item):
    """Keep only checked card fields, never an instruction or a purported job description."""
    if not isinstance(item, dict):
        return None
    key, url, title = item.get("id"), item.get("url"), item.get("title")
    employer = item.get("employer")
    if not (
        isinstance(key, str)
        and re.fullmatch(r"jc_[0-9a-f]{24}", key)
        and _plain(title, 300)
        and isinstance(employer, dict)
        and _plain(employer.get("name"), 200)
        and source_url(url)
        and url.startswith("https://")
        and urlsplit(url).port in (None, 443)
        and urlsplit(url).hostname.isascii()
    ):
        return None
    try:
        refuse_blocked_site(url)
    except DomainError:
        return None
    return {"id": key, "title": title, "employer": employer["name"], "url": url}


def _results(content, limit):
    """Read the pinned JSON-RPC response and ignore all free-form MCP content."""
    reply = json.loads(content.decode("utf-8"), object_pairs_hook=unique_keys)
    if not isinstance(reply, dict) or "jsonrpc" not in reply:
        raise ValueError
    if reply["jsonrpc"] != "2.0":
        raise MapPaused
    result = reply.get("result")
    if (
        type(reply.get("id")) is not int
        or reply["id"] != 1
        or "error" in reply
        or not isinstance(result, dict)
    ):
        raise ValueError
    data = result.get("structuredContent")
    if isinstance(data, dict) and data.get("paused", False) is not False:
        raise MapPaused
    if result.get("isError", False) is not False or not isinstance(data, dict):
        raise ValueError
    catalog = data.get("catalog")
    if not isinstance(catalog, dict) or "contracts" not in catalog:
        raise ValueError
    if catalog.get("contracts") != {
        "index": "2.0",
        "job_card": "1.0",
    }:
        raise MapPaused
    items = data.get("results")
    if not isinstance(items, list) or len(items) > limit:
        raise ValueError
    return items


def _candidates(pages, known):
    """Alternate searches and then employers within each place group."""
    seen = set(known)
    queues = {"near": deque(), "unclear": deque(), "away": deque()}
    for place, queue in queues.items():
        groups = defaultdict(list)
        turns = [[c for c in page if c.get("place", "unclear") == place] for page in pages]
        for row in zip_longest(*turns):
            for card in row:
                if card and card["id"] not in seen and card["url"] not in seen:
                    groups[card["employer"].casefold()].append(card)
                    seen.update((card["id"], card["url"]))
        for row in zip_longest(*groups.values()):
            queue.extend(card for card in row if card)
            if len(queue) >= 50:
                break
    near, unclear, away = queues["near"], queues["unclear"], queues["away"]
    chosen = []
    for slot in range(1, 51):
        queue = unclear if slot % 5 == 0 and unclear else near or unclear or away
        if not queue:
            break
        chosen.append(queue.popleft())
    return chosen


def read_page(content, filters, close_title):
    """Keep local ordering and a retry key without storing the site's free-form locations."""
    cities = [
        city for choice in filters.get("any_of", [filters]) for city in choice.get("cities") or []
    ]
    cards = []
    for item in _results(content, 50):
        if not (card := _card(item)):
            continue
        locations = item.get("locations")
        location = ""
        if isinstance(locations, list):
            location = "; ".join(s for s in locations[:20] if _plain(s, 500))
        remote = item.get("candidate_match") == "remote"
        if not location or remote:
            place = "unclear"
        elif circles := filters.get("circles"):
            place = circle_match({"location": location}, circles)
        else:
            place = (
                "near"
                if not cities or any(names_city(location, city) for city in cities)
                else "away"
            )
        day = publication_day(item.get("posted_on")) or ""
        revision = hashlib.sha256(encode([card, day, location, remote]).encode()).hexdigest()
        cards.append(
            (
                bool(close_title and close_title(card["title"])),
                day,
                card | {"place": place, "revision": revision},
            )
        )
    cards.sort(key=lambda entry: entry[:2], reverse=True)
    return [card for _, _, card in cards]


def with_boards(content, cards):
    """Attach board identifiers as data only, without changing or opening a card's address."""
    selected = {card["id"]: card for card in cards}
    for item in _results(content, len(cards)):
        if (
            not isinstance(item, dict)
            or not isinstance(key := item.get("id"), str)
            or key not in selected
        ):
            continue
        listing = item.get("listing")
        if not isinstance(listing, dict) or listing.get("state") != "listed":
            del selected[key]
            continue
        source = item.get("source")
        if (
            "source" in selected[key]
            or not (checked := _card(item))
            or any(selected[key][field] != value for field, value in checked.items())
            or not isinstance(source, dict)
            or source.get("kind") != "employer_board"
        ):
            continue
        board = {field: source.get(field) for field in ("ats", "board", "posting_id")}
        if all(
            isinstance(v, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,119}", v)
            for v in board.values()
        ):
            if source.get("region") not in (None, "eu", "us"):
                continue
            if source.get("region"):
                board["region"] = source["region"]
            selected[key] = {**selected[key], "source": board}
            posted = item.get("posted_on")
            if isinstance(posted, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", posted):
                selected[key]["posted_on"] = posted
    return list(selected.values())


def pending_card(state):
    """Only the next card in the leased checkpoint may name an employer request."""
    pending = state.get("pending_details")
    if not pending:
        return None
    return state["cards"][pending[0]]


def next_call(state, grant, day, known):
    """Leave a spent slot before the network call so a crash cannot repeat a search."""
    pages, searches = state["pages"], grant.searches
    if len(pages) < min(6, len(searches)):
        start = day.toordinal() * 6 if len(searches) > 6 else 0
        words = searches[(start + len(pages)) % len(searches)]
        pages.append([])
        return Search(**words.model_dump(), posted_since=day - timedelta(days=grant.days))
    finish(state, known)
    if state["cards"]:
        return Lookup(ids=[card["id"] for card in state["cards"]])
    return None


def finish(state, known):
    """Close the day with the candidates saved even if the lookup fails."""
    if "pages" in state:
        state["cards"] = _candidates(state.pop("pages"), known)
    state["unavailable_descriptions"] = len(state["cards"])
    state["complete"] = True
