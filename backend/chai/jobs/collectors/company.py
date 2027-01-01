"""Bounded clients for public company ATS boards.

These adapters read public JSON/XML or embedded page data. They do not execute
JavaScript, traverse arbitrary pages or import user-provided Python code.
"""

from __future__ import annotations

import json
import re
import time
import xml.etree.ElementTree as ET
from collections import defaultdict, deque
from copy import deepcopy
from datetime import datetime, timedelta
from functools import cache
from typing import Annotated
from urllib.parse import parse_qsl, quote, urlencode, urlsplit
from xml.parsers import expat

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, create_model

from ...common import now
from ...dates import publication_day
from ...errors import DomainError
from ..duplicate_signals import COUNTRY_CODES, location_parts, place_name
from ..judging import MAX_AD_AGE_DAYS
from ..places import judge
from ..posting import circle_match, count_places, matches_filters, names_city
from .catalog import COMPANY_ADAPTERS
from .policy import ProviderDeferred, epoch


class BoardConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    board: str = Field(min_length=1, max_length=250)
    region: str = "global"
    max_results: int = Field(
        default=100,
        ge=1,
        le=2000,
        description="Ad pages per turn.",
    )
    max_candidates: int = Field(default=2000, ge=20, le=10000)
    # Workday search facets, such as {"locationHierarchy1": ["<id>"]}: one region of a
    # large board, read past the listing's cap of about 2,000 roles.
    facets: dict[
        Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_]{1,80}$")],
        Annotated[
            list[Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,120}$")]],
            Field(min_length=1, max_length=20),
        ],
    ] = Field(default_factory=dict, max_length=5)


@cache
def config_model(kind):
    adapter = COMPANY_ADAPTERS[kind]
    return create_model(
        kind.title() + "Config",
        __config__=BoardConfig.model_config,
        **{
            name: (
                BoardConfig.model_fields[name].annotation,
                deepcopy(BoardConfig.model_fields[name]),
            )
            for name in adapter.fields
        },
    )


INLINE_IMAGE = re.compile(rb"data:image/[\w.+-]+;base64,(?:[A-Za-z0-9+/=]|\\/)+")


INVALID_XML = "Chai could not read the list of jobs. Try again later."
PERSONIO_ENGLISH_PATH = "/xml?language=en"


def xml_parser(namespace_separator=None):
    """Stop document types and entities at their declaration, in any encoding."""

    def refuse(*args):
        """Refuse the document before expanding any references."""
        raise DomainError(
            422, "source_xml_declarations", "XML document types and entities are refused."
        )

    guard = expat.ParserCreate(namespace_separator=namespace_separator)
    guard.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    guard.StartDoctypeDeclHandler = guard.EntityDeclHandler = refuse
    guard.ExternalEntityRefHandler = refuse
    return guard


def xml(body, invalid=INVALID_XML):
    """Parse a complete feed after checking for unsafe declarations."""
    try:
        xml_parser().Parse(body, True)
        return ET.fromstring(body)
    except (expat.ExpatError, ET.ParseError) as error:
        raise DomainError(502, "source_format", invalid) from error


def personio_positions(body):
    """Read positions from either version of the Personio feed."""
    message = "Chai could not read the list of jobs from Personio."
    root = xml(body, message)
    if root.tag != "workzag-jobs":
        raise DomainError(502, "source_format", message)
    return root.findall("position")


def personio_english(base, cache, save):
    """Read the exact English URL once, after checking the board's rules."""
    from ..discovery.network import HTTP_BUDGET, MAX_LISTING_BYTES, fetch_public_get
    from ..discovery.robots import MAX_ROBOTS_BYTES, parse_robots

    url = base + PERSONIO_ENGLISH_PATH
    budget = HTTP_BUDGET.get()
    rules_url = base + "/robots.txt"
    allowed_until = cache.pop(rules_url, 0)
    if time.time() > allowed_until:
        allowed_until = 0
        response = fetch_public_get(rules_url, budget=budget, maximum=MAX_ROBOTS_BYTES)
        rules = parse_robots(response)
        if rules is not None and not rules.allows(PERSONIO_ENGLISH_PATH):
            return None
    requested = budget.requests
    try:
        response = fetch_public_get(url, budget=budget, maximum=MAX_LISTING_BYTES)
    except ProviderDeferred as error:
        if budget.requests > requested:
            cache[url] = None
        elif error.code == "provider_interval":
            # Resume the same check after pacing without opening robots.txt again.
            cache[rules_url] = allowed_until or epoch(error.next_run_at) + 60
        save()
        raise
    if response.status in (401, 403):
        raise DomainError(
            422,
            "source_http",
            "Personio refused access to the English job list.",
            {"http_status": response.status},
        )
    return INLINE_IMAGE.sub(b"", response.content) if response.status == 200 else None


def location(value):
    if isinstance(value, str):
        return value
    value = value or {}
    if value.get("name"):
        return value["name"]
    parts = [value.get("city"), value.get("state") or value.get("region"), value.get("country")]
    return ", ".join(
        str(item.get("name") if isinstance(item, dict) else item) for item in parts if item
    )


# Names boards give a posting or office that has no place.
PLACEHOLDERS = frozenset(
    {"no office", "no location", "none", "n/a", "na", "tbd", "unassigned", "unknown", "-"}
)


def without_repeated_country(place):
    """Remove a supplied country already present in the office label, including its code."""
    label, _, country = place.rpartition(", ")
    if not label:
        return place
    code = COUNTRY_CODES.get(place_name(country), country.upper())
    if code in location_parts(label)[1] or any(
        part.strip().upper() == code for part in label.split(",")
    ):
        return label
    return place


def places(*values):
    """Every location of a posting once, the primary first: "Paris · Zurich".

    Placeholders ("No Office") go, and so does a place an earlier one already
    names: "Poland" after "Remote, Poland".
    """
    named = {}
    for place in values:
        place = " ".join(str(place or "").split())
        parts = {part.strip().casefold() for part in place.split(",")}
        if place.casefold() not in PLACEHOLDERS | {""} and not any(
            parts <= seen for seen in named.values()
        ):
            named[place] = parts
    return " · ".join(named)


def posting_places(listed, detail):
    """A detail may qualify a city more precisely but omit other listed offices."""
    if not listed or not detail or listed == detail:
        return detail or listed
    return places(*str(detail).split(" · "), *str(listed).split(" · "))


def workday_api(board):
    """Address the public listing and detail routes for this exact tenant and site."""
    host, site = board.split("/", 1)
    return f"https://{host}/wday/cxs/{host.split('.')[0]}/{site}"


def board_error(error, kind, board):
    """A board's listing that is missing or too large, named for its owner."""
    status = (error.details or {}).get("http_status")
    name = board.removesuffix("/")  # the slash only marks a company's own domain
    if error.code == "source_http" and status in (404, 410):
        return DomainError(
            422,
            "board_unavailable",
            f"Chai found no open job list for “{name}” at {kind.title()}. Check the address of their careers page.",
            {"http_status": status, "board": board},
        )
    if error.code == "source_too_large":
        limit = (error.details or {}).get("maximum_bytes", 0) // (1024 * 1024)
        return DomainError(
            422,
            "source_too_large",
            f"The job list of “{name}” at {kind.title()} is larger than {limit} MB, too large for chai. Add single jobs by their address.",
            {"board": board, "maximum_bytes": (error.details or {}).get("maximum_bytes")},
        )
    return error


def records(payload, key=None):
    rows = payload.get(key) if isinstance(payload, dict) and key else payload
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise DomainError(
            502,
            "source_format",
            "Chai could not read the list of jobs. Check the source address.",
        )
    return rows


def valid_identity(value):
    """Only nonblank strings and integer IDs distinguish a board's posts."""
    return type(value) is int or (isinstance(value, str) and bool(value.strip()))


def _work_flags(row):
    """Keep the boolean work flags that Recruitee and SmartRecruiters list."""
    remote, hybrid = row.get("remote"), row.get("hybrid")
    return {
        "remote": remote if isinstance(remote, bool) else None,
        "hybrid": hybrid if isinstance(hybrid, bool) else None,
        "workplace_type": "hybrid" if hybrid is True else None,
    }


def join_state(body):
    """Read the embedded job data from a JOIN page."""
    page = body.decode("utf-8", errors="replace")
    match = re.search(r'id="__NEXT_DATA__"[^>]*>(.*?)</script>', page, re.DOTALL)
    if not match:
        raise DomainError(
            502,
            "source_format",
            "Chai could not read the jobs on join.com. The site may have changed.",
        )
    try:
        page_props = json.loads(match.group(1))["props"]["pageProps"]
        result = (
            page_props["initialState"] if "initialState" in page_props else page_props["pageData"]
        )
        if not isinstance(result, dict):
            raise TypeError()
        return result
    except (ValueError, KeyError, TypeError) as error:
        raise DomainError(
            502,
            "source_format",
            "Chai could not read the jobs on join.com. The site may have changed.",
        ) from error


def workable_url(board):
    """Return the public job listing for one Workable account."""
    return f"https://apply.workable.com/api/v1/widget/accounts/{quote(board, safe='')}?details=true"


def collect(source, request, text, *, known=None, preview=False, on_item=None):
    """Read a company board and return every matching posting whose text is known.

    Scheduled checks give other boards a turn after ``max_results`` detail pages.
    ``source["opened"]`` remembers when a posting that was not kept was last opened.
    """
    from ..job_signals import board_prefix

    kind, config, name = source["kind"], source["config"], source["name"]
    board = config.get("board", "")
    kept_at_most = 3 if preview else 2000
    page_limit = config.get("max_results", 100)
    close_title = source.get("close_title") or (lambda title: False)
    items = []
    # A Test reuses the board's answers from its earlier calls (preview_responses).
    checkpoint = (
        source.get("checkpoint", {})
        if not preview
        else {"responses": source.get("preview_responses", {})}
    )
    cache = checkpoint.setdefault("responses", {})
    cached_validators = checkpoint.pop("validators", {})
    attempts = checkpoint.setdefault("detail_attempts", {})
    detail_requests = checkpoint.setdefault("detail_requests", {})
    pending = set()
    unavailable = set()
    left = set()
    remaining = set(checkpoint.get("remaining_details", []))
    scheduled = source.get("scheduled", False)
    looked_at = (
        page_limit
        if not scheduled
        and kind in ("dvinci", "successfactors")
        and "only_cities" in (config.get("filters") or {})
        else config.get("max_candidates", 2000)
    )
    max_candidates = min(looked_at, 3 if preview else 10000)
    # A Test's first answer: the listing alone, without one request per posting.
    listing_only = preview and not source.get("details", True)
    # Its later calls fetch one posting's text each, so it can count "Fetched N of M".
    only = (
        {str(key).split(":", 2)[-1] for key in source["only"]}
        if preview and source.get("only") is not None
        else None
    )

    def save():
        checkpoint["complete"] = False
        checkpoint["pending_details"] = len(pending)
        if source.get("on_checkpoint") and not preview:
            source["on_checkpoint"](checkpoint)

    def answer_key(url, body=None):
        """What the answer to a request is kept under."""
        return json.dumps([url, body], sort_keys=True)

    def response(url, *, body=None, conditional=False):
        """Reuse only the validator of the listing actually read, including on resume."""
        key = answer_key(url, body)
        if key in cache:
            if conditional and cached_validators.keys() == {url}:
                checkpoint["validators"] = cached_validators
        else:
            # A listing is downloaded only when it changed since the last check that read it.
            validators = dict(source.get("validators", {}).get(url, {})) if conditional else {}
            try:
                if conditional:
                    answer = request(url, validators=validators)
                elif body is None:
                    answer = request(url)
                else:
                    answer = request(url, method="POST", body=body)
            except DomainError as error:
                raise board_error(error, kind, board) from error
            if validators:
                checkpoint["validators"] = {url: validators}
            if answer is None:
                # The board is as that check read it, offices and texts included.
                source["unchanged"] = checkpoint["complete"] = True
                return None
            # Inline images (40 MB at some Recruitee boards) are not posting text.
            cache[key] = INLINE_IMAGE.sub(b"", answer).decode("utf-8")
            save()
        return cache[key].encode("utf-8")

    known = known or {}
    started = now()
    # A time in the future is from a clock that was wrong. It must not hold up an ad.
    checked = {key: at for key, at in (source.get("detail_checked") or {}).items() if at <= started}
    opened = source.get("opened", {})
    waiting = source.get("waiting_details", {})
    source["new_first"] = checkpoint.get("new_first", source.get("new_first", False))
    for key in [key for key, at in opened.items() if at > started]:
        del opened[key]
    start = datetime.fromisoformat(started)
    cutoff = (start - timedelta(hours=24)).isoformat(timespec="microseconds")
    source.pop("collection_error", None)
    source.pop("candidate_capped", None)
    source.pop("result_capped", None)
    filters = config.get("filters") or {}
    circles = filters.get("circles")
    detail_checks = source["detail_checks"] = {}

    def listed_item(title, place, flags):
        """A posting as the filters read it."""
        # flags: the board's remote flag and workplace type, which a Remote filter reads.
        return {"title": str(title or ""), "location": str(place or ""), "metadata": flags or {}}

    def matches(title, place, flags=None):
        return matches_filters(listed_item(title, place, flags), filters)

    prefix = board_prefix(source)
    consistent = True

    def last_opened(key):
        """When the page of a posting was last opened, or "" for never."""
        return max(checked.get(key, ""), opened.get(key, ""))

    def leave(key):
        """Leave an unread page for a later check."""
        if key not in known:
            left.add(key)
        return {}

    def read_count(payload, field, previous=None):
        """A missing counter is optional. Invalid or changing counts rule out absence."""
        nonlocal consistent
        if field not in payload:
            return previous
        value = payload[field]
        if type(value) is not int or value < 0:
            consistent = False
            return previous
        if previous is not None and value != previous:
            consistent = False
        return value

    def select(
        rows,
        title,
        place,
        flags=lambda row: {},
        *,
        identity=lambda row: row.get("id"),
        date_field=None,
        unknown_place="",
        total=None,
        filter_place=True,
    ):
        """Keep posting identities before either the listing or the detail filters run."""
        if preview:
            whole = (total or 0) <= len(rows) and not source.get("candidate_capped")
            source["on_list"] = len(rows) if whole else total
            source["whole_list"] = whole and len(rows) <= looked_at
            rows = rows[:looked_at]  # A check opens no others.
            source["read"] = len(rows)
            source["place_counts"] = count_places(
                (listed_item(title(row), place(row), flags(row)) for row in rows),
                filters,
                source.get("previous_filters"),
            )
        source["listing_empty"] = consistent and not rows and not total
        if len(rows) > max_candidates:
            source["candidate_capped"] = True
        keys = set()
        matching = []
        listed = 0
        for index, row in enumerate(rows):
            matches_row = kind in ("suxess", "typo3") or matches(
                title(row), (place(row) or unknown_place) if filter_place else "", flags(row)
            )
            listed += matches_row
            # A Test shows the first that fit, wherever they stand on the list.
            if index >= max_candidates and not preview:
                continue
            post = identity(row)
            if not valid_identity(post):
                continue
            key = f"{prefix}{post}"
            if source.get("member") and key != source["member"]:
                continue
            keys.add(key)
            if remaining and key not in remaining:
                continue
            if matches_row and (filter_place or only is None or post in only):
                matching.append((row, post))
        # A missing identity, repeated page or short read leaves absence uncertain.
        if not preview:
            complete = consistent and len(keys) == len(rows) and total in (None, len(keys))
            source["listed_keys"] = keys if complete else None
        source["listed"] = checkpoint["listed"] = listed
        if not source.get("collection_error"):  # A list read in part does not name them all.
            for key in opened.keys() - keys:
                del opened[key]

        if source.get("listed_keys") is not None and not source.get("candidate_capped"):
            for key in waiting.keys() - keys:
                del waiting[key]

        def unclear(pair):
            """Prefer a known nearby office in a preview or a full feed."""
            row, _ = pair
            item = listed_item(title(row), place(row), flags(row))
            return circle_match(item, circles) == "unclear"

        def turn(pair):
            """Keep title priority within each visit, then revisit oldest reads."""
            row, post = pair
            key = f"{prefix}{post}"
            seen = key in known or key in opened
            return (
                last_opened(key) if seen else "",
                kind not in ("phenom", "suxess", "typo3")
                and not close_title(str(title(row) or "")[:400]),
            )

        if preview or COMPANY_ADAPTERS[kind].description_mode != "separate":
            if circles and filter_place:
                matching.sort(key=unclear)
        else:
            visits = defaultdict(deque)
            repeats = []
            for pair in sorted(matching, key=turn):
                key = f"{prefix}{pair[1]}"
                if key in known or key in opened:
                    repeats.append(pair)
                else:
                    visits[waiting.setdefault(key, started)].append(pair)
            groups = deque(visits[date] for date in sorted(visits))
            matching = []
            newest = source["new_first"]
            while groups:
                end = -1 if newest else 0
                matching.append(groups[end].popleft())
                if not groups[end]:
                    del groups[end]
                newest = not newest
            last_day = (start - timedelta(days=6)).isoformat(timespec="microseconds")
            oldest = (start.date() - timedelta(days=MAX_AD_AGE_DAYS)).isoformat()
            cities = {
                city
                for choice in filters.get("any_of", [filters])
                for city in choice.get("only_cities")
                or choice.get("cities")
                or choice.get("locations")
                or []
            }

            def priority(pair):
                """Across visits, protect the seventh day, then chosen places and expiring ads."""
                row, post = pair
                since = waiting[f"{prefix}{post}"]
                if since <= last_day:
                    return (0, since)
                location = place(row)
                if circles:
                    nearby = (
                        circle_match(listed_item(title(row), location, flags(row)), circles)
                        == "near"
                    )
                else:
                    nearby = not cities or any(
                        names_city(str(location or ""), city) for city in cities
                    )
                day = publication_day(row.get(date_field)) if date_field else None
                if not day or day > started[:10]:
                    day = started[:10]
                return (1 if nearby else 2, day < oldest, day)

            if kind == "greenhouse":
                # The first full post of a job supplies its fields. Only reorder missing texts.
                missing = [i for i, (row, _) in enumerate(matching) if not row.get("content")]
                ordered = sorted((matching[i] for i in missing), key=priority)
                for i, pair in zip(missing, ordered, strict=True):
                    matching[i] = pair
            else:
                matching.sort(key=priority)
            matching.extend(repeats)
            for _, post in matching[kept_at_most:]:
                leave(f"{prefix}{post}")
        if len(matching) > kept_at_most:
            source["result_capped"] = True
        return matching[:kept_at_most]

    def unreadable():
        """The error for a reply that holds no data."""
        return DomainError(
            503,
            "source_unavailable",
            f"Chai could not read the reply from {kind.title()}. Try again later.",
        )

    def get(url, *, body=None, conditional=False):
        try:
            answer = response(url, body=body, conditional=conditional)
            return json.loads(answer) if answer is not None else None
        except (ValueError, UnicodeError) as error:
            cache.pop(answer_key(url, body), None)
            save()
            # Often an error or maintenance page during an outage: tried again later.
            raise unreadable() from error

    def opened_detail(key):
        """Spend a turn only for a real read, never a cached or deferred request."""
        waiting.pop(key, None)
        source["new_first"] = checkpoint["new_first"] = not source["new_first"]

    def detail(key, url, *, body=None, decode=None):
        if listing_only:
            return {}
        # One without a text is asked again in the same check, see add().
        if last_opened(key) > cutoff and (key in known or key not in attempts):
            return leave(key)
        request_key = answer_key(url, body)
        load = (lambda: decode(url)) if decode else (lambda: get(url, body=body))
        if request_key in cache:
            return load()
        if only is not None and key.split(":", 2)[-1] not in only:
            return {}
        if attempts.get(key, 0) >= 3:
            unavailable.add(key)
            return {}
        if source.get("collection_error"):
            pending.add(key)
            return {}
        if not preview and key not in attempts and len(attempts) >= page_limit:
            # An unchanged listing would keep the next check from opening the rest.
            checkpoint.pop("validators", None)
            return leave(key)
        detail_requests[key] = request_key
        try:
            result = load()
            if not isinstance(result, dict):
                raise unreadable()
        except DomainError as error:
            # A page that cannot be read is loaded again at the next try.
            cache.pop(request_key, None)
            status = (error.details or {}).get("http_status")
            if kind in {
                "softgarden",
                "avature",
                "phenom",
                "radancy",
                "suxess",
                "typo3",
            } and error.code in {
                "provider_access",
                "robots_denied",
            }:
                raise
            if kind in ("suxess", "typo3") and error.code == "provider_redirect":
                # Persist the turn before the task reports the refusal.
                opened_detail(key)
                opened[key] = now()
                source["collection_error"] = error
                save()
                return {}
            if kind == "softgarden" and error.status == 422 and status not in (401, 403, 404, 410):
                error = unreadable()
            if isinstance(error, ProviderDeferred):
                source["collection_error"] = error
                pending.add(key)
            else:
                opened_detail(key)
                attempts[key] = 3 if status in (404, 410) else attempts.get(key, 0) + 1
                # Due again at once, but after the others that are due.
                opened[key] = cutoff
                # A site that asks for a login is not an ad without a text: the person is told.
                if attempts[key] < 3 or status in (401, 403):
                    source["collection_error"] = error
                    pending.add(key)
                else:
                    unavailable.add(key)
            save()
            return {}
        attempts[key] = attempts.get(key, 0) + 1
        opened[key] = detail_checks[key] = now()
        opened_detail(key)
        save()
        return result

    def add(row, identity, title, url, place="", posting="", job_key=None, **metadata):
        """Combine the current listing with retained details of this posting."""
        key = f"{prefix}{identity}"
        if key in left or not identity or not matches(title, place, metadata):
            return
        previous = known.get(key, {}).copy() if isinstance(known, dict) else {}
        if "application_deadline" in metadata:
            previous.pop("application_deadline", None)
        if metadata.get("job_type"):
            # The board's current type replaces the types normalized from an earlier one.
            previous.pop("job_types", None)
            previous.pop("job_type_raw", None)
        if "hybrid" in metadata or "remote_status" in metadata:
            # These flags come from the listing, even when the detail read is skipped.
            for field in ("is_remote", "workplace_type", "hybrid", "remote_status"):
                previous.pop(field, None)
        if kind not in ("successfactors", "softgarden", "google_careers", "radancy"):
            posting = text(str(posting or ""))
        if not any(character.isalnum() for character in posting):
            posting = ""
        if not posting and key in known:
            posting = source["known_posting"](key) if source.get("known_posting") else ""
        if not posting and key in attempts and key not in pending:
            if attempts[key] < 3:
                pending.add(key)
                # An empty detail response is retried in a later bounded batch.
                cache.pop(detail_requests.get(key), None)
            else:
                unavailable.add(key)
        metadata = {
            **previous,
            **{key: value for key, value in metadata.items() if value is not None and value != ""},
        }
        if not posting and key in known:
            unavailable.discard(key)
            metadata["description_complete"] = previous.get("description_complete", True)
        elif not posting:
            if key not in pending:
                unavailable.add(key)
            metadata["description_complete"] = False
            metadata["description_status"] = "pending" if key in pending else "unavailable"
        elif len(posting) > 200000:
            unavailable.add(key)
            metadata["description_complete"] = False
            metadata["description_status"] = "truncated"
        elif posting:
            unavailable.discard(key)
            metadata["description_complete"] = True
            metadata["description_status"] = "complete"
        if posting:
            waiting.pop(key, None)  # Some listings already include the full description.
        items.append(
            {
                "source_key": key,
                "title": str(title or "Untitled role")[:400],
                "company": str(metadata.pop("company", name) or name)[:300],
                "location": str(place or ""),
                "url": str(url or ""),
                "posting": posting[:200000],
                "metadata": {
                    **({"source": kind} if kind != "greenhouse" else {}),
                    "ats": kind,
                    "board": board,
                    **metadata,
                    # ``previous`` is the job's metadata, which may name another post.
                    "external_id": str(identity),
                },
                "raw": row,
                **({"job_key": job_key} if job_key else {}),
            }
        )
        if on_item is not None:
            on_item(items[-1])

    slug = quote(board, safe="")
    if kind == "greenhouse":
        base = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs"
        # One listing carries every description. A board too large for it falls back to
        # the plain listing and one detail request a job.
        try:
            compact = remaining and answer_key(base) in cache
            listing = get(base if compact else base + "?content=true", conditional=True)
        except DomainError as error:
            if error.code != "source_too_large":
                raise
            listing = get(base, conditional=True)
        if listing is None:
            return []
        rows = records(listing, "jobs")
        # A posting for another city can have a new id for a job already listed.
        source["listed_jobs"] = {
            f"{prefix}job:{row['internal_job_id']}" for row in rows if row.get("internal_job_id")
        }
        # A listing's location is often a work mode ("Hybrid"); its cities are its offices.
        url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/offices"
        offices = {} if listing_only and answer_key(url) not in cache else get(url)
        cities = {}
        for office in (offices.get("offices") if isinstance(offices, dict) else None) or []:
            for department in office.get("departments") or []:
                for job in department.get("jobs") or []:
                    cities.setdefault(job.get("id"), []).append(office)

        def place(row):
            # A region office ("EMEA") says less than its listed child office ("London").
            mine = cities.get(row.get("id"), [])
            parents = {office.get("parent_id") for office in mine}
            return places(
                location(row.get("location")),
                *(
                    location(office.get("location")) or office.get("name")
                    for office in mine
                    if office.get("id") not in parents
                ),
            )

        meta = listing.get("meta") if isinstance(listing, dict) else None
        total = read_count(meta, "total") if isinstance(meta, dict) else None
        for row, identity in select(
            rows, lambda row: row.get("title"), place, total=total, date_field="first_published"
        ):
            # Posts of one job (a city or a language each) share its internal id;
            # a prospect post has none.
            internal = row.get("internal_job_id")
            full = row
            if not any(character.isalnum() for character in text(str(row.get("content") or ""))):
                # Only a row the listing gave no text costs a detail request.
                full = detail(f"{prefix}{identity}", base + "/" + quote(str(identity), safe=""))
            post = {**row, **full}
            add(
                post,
                identity,
                row.get("title"),
                row.get("absolute_url"),
                posting_places(place(row), place(post))
                if circles and full.get("location")
                else place(row),
                full.get("content", ""),
                departments=[
                    item.get("name") for item in full.get("departments") or [] if item.get("name")
                ],
                published_at=row.get("first_published"),
                # A plain listing may omit a date we learned only from the detail.
                **(
                    {"application_deadline": post.get("application_deadline")}
                    if full or "application_deadline" in row
                    else {}
                ),
                internal_job_id=internal,
                requisition_id=row.get("requisition_id"),
                job_key=f"{kind}:{board}:job:{internal}" if internal else None,
            )
    elif kind == "dvinci":
        from .dvinci import read_board

        items = read_board(source, min(looked_at, kept_at_most), text, cache if preview else None)
        checkpoint["listed"] = source["listed"]
        if on_item is not None:
            for item in items:
                on_item(item)
    elif kind == "successfactors":
        from ..discovery.successfactors import read_feed

        feed, selected = read_feed(
            source, min(looked_at, kept_at_most), text, cache if preview else None
        )
        checkpoint["listed"] = source["listed"]
        if not preview:
            source["listing_empty"] = not feed.entries
            source["listed_keys"] = (
                None if feed.unidentified else {prefix + key for key in feed.ids}
            )
            if source["listed"] > len(selected):
                source["result_capped"] = True
        for identity, row in selected.items():
            add(
                row,
                identity,
                row["title"],
                row["url"],
                row["location"],
                row["posting"],
                company=row["company"],
            )
    elif kind == "recruitee":
        # A name that ends in a slash is the company's own domain (policy.address_kind).
        root = board if board.endswith("/") else f"{board}.recruitee.com/"
        payload = get(f"https://{root}api/offers/")

        def place(row):
            return places(
                row.get("location")
                or ", ".join(str(row[key]) for key in ("city", "country") if row.get(key)),
                *(
                    location({key: item.get(key) for key in ("city", "state", "country")})
                    for item in row.get("locations") or []
                    if isinstance(item, dict)
                ),
            )

        for row, identity in select(
            records(payload, "offers"), lambda row: row.get("title"), place, _work_flags
        ):
            add(
                row,
                identity,
                row.get("title"),
                row.get("careers_url") or row.get("careers_apply_url"),
                place(row),
                "\n\n".join(filter(None, (row.get("description"), row.get("requirements")))),
                **_work_flags(row),
                job_type=row.get("employment_type_code"),
                published_at=row.get("published_at"),
                application_deadline=row.get("close_at"),
            )
    elif kind == "google_careers":
        from . import google_careers

        request = google_careers.read
        url = google_careers.search_url(config["url"])
        rows, total, skipped = google_careers.listing(response(url), text, places)
        if skipped:
            source["skipped_ads"] = skipped
        if total > google_careers.PAGE_SIZE:
            source["candidate_capped"] = True
        for row, identity in select(
            rows,
            lambda r: r["title"],
            lambda r: r["location"],
            total=total,
            flags=lambda r: {"is_remote": r["remote"]},
        ):
            add(
                row,
                identity,
                row["title"],
                google_careers.ORIGIN + google_careers.RESULTS + identity,
                row["location"],
                row["posting"],
                company=row["company"],
                published_at=row["published_at"],
                is_remote=row["remote"],
            )
        # A filtered search cannot establish absence from Google's whole board.
        if any(key != "sort_by" for key, _ in parse_qsl(urlsplit(url).query)):
            source["listed_keys"] = None
    elif kind == "softgarden" and board.endswith(".career.softgarden.de"):
        from ..discovery.network import MAX_LISTING_BYTES
        from . import softgarden

        base = f"https://{board}"
        url = base + "/jobs.feed.json"
        request = softgarden.reader(base, cache, save, maximum=MAX_LISTING_BYTES)
        try:
            rows, entries, count = softgarden.feed(response(url), base, text)
        except DomainError:
            cache.pop(answer_key(url), None)
            raise
        if entries > len(rows):
            source["skipped_ads"] = entries - len(rows)
        if count != entries:
            source["candidate_capped"] = True
        for row, identity in select(
            rows,
            lambda r: r["title"],
            lambda r: r["location"],
            lambda r: r["metadata"],
            total=max(entries, count or 0),
        ):
            add(
                row,
                identity,
                row["title"],
                row["url"],
                row["location"],
                row["posting"],
                company=row["company"],
                **row["metadata"],
            )
    elif kind == "avature":
        from . import avature

        cities = avature.cities_to_search(filters)
        if not cities and not preview:
            raise DomainError(422, "source_config", "Choose a city for this Avature board.")
        filters = avature.office_filters(filters)
        circles = filters.get("circles") or []
        request = avature.reader(board, cache, save)
        rows = {}
        total = None
        for city in cities or [""]:
            url = avature.search_url(board, city)
            offset = 0
            seen = set()
            reported = None
            for _ in range(1 if preview else avature.PAGE_LIMIT):
                try:
                    listed, count, next_url = avature.listing(board, response(url), url, city)
                    keys = {row["id"] for row in listed}
                    if seen & keys or (reported is not None and count != reported):
                        raise avature.partial()
                    if next_url:
                        following = avature.page_offset(board, city, next_url)
                        if not listed or following != offset + len(listed):
                            raise avature.partial()
                except DomainError:
                    cache.pop(answer_key(url), None)
                    save()
                    raise
                rows.update((row["id"], row) for row in listed)
                seen.update(keys)
                reported = count
                total = count[0] if len(cities) <= 1 and not count[1] else None
                if preview and next_url:
                    source["candidate_capped"] = True
                if not next_url:
                    break
                url, offset = next_url, following
            else:
                source["candidate_capped"] = True
        for row, identity in select(
            list(rows.values()),
            lambda row: row["title"],
            lambda row: row["location"],
            total=total,
            filter_place=listing_only,
        ):

            def read_posting(url, identity=identity):
                """Decode the exact job advertised by the search card."""
                return avature.posting(response(url), identity)

            key = prefix + identity
            full = detail(key, row["url"], decode=read_posting)
            if not full and not listing_only:
                continue
            offices = full.pop("location", "") or row["location"]
            if not offices and not listing_only:
                source["skipped_ads"] = source.get("skipped_ads", 0) + 1
                # The next check still needs to see whether the missing office was added.
                opened[key] = cutoff
                continue
            if cities and not any(
                judge(offices, circle["id"], circle["km"]) == "near" for circle in circles
            ):
                continue
            add(row, identity, row["title"], row["url"], offices, full.pop("posting", ""), **full)
        # A city search can never prove that an earlier posting is gone.
        source["listed_keys"] = None
    elif kind == "softgarden":
        from ..fetching import structured_posting
        from . import softgarden

        base = f"https://{board}.softgarden.io"
        path = softgarden.listing_path(config.get("url") or "")
        request = softgarden.reader(base, cache, save)
        try:
            rows = softgarden.vacancies(response(base + path), base, path[1:3])
        except DomainError:
            cache.pop(answer_key(base + path), None)
            raise

        def posting(url):
            """Read the same structured ad as a single URL import."""
            item = structured_posting(response(url))
            if item.get("metadata", {}).get("description_complete") is False:
                raise unreadable()
            return item

        for row, identity in select(rows, lambda r: r["title"], lambda r: r["location"]):
            full = detail(prefix + identity, row["url"], decode=posting)
            add(
                row,
                identity,
                row["title"],
                row["url"],
                posting_places(row["location"], full.get("location"))
                if circles
                else row["location"] or full.get("location"),
                full.get("posting", ""),
                company=full.get("company"),
                **full.get("metadata", {}),
            )
    elif kind in ("suxess", "typo3"):
        from . import career_sitemap

        sitemap_policy = checkpoint.setdefault(f"{kind}_policy", {})
        request = career_sitemap.reader(config, sitemap_policy, save)
        urls = get(career_sitemap.listing_url(config))
        rows = career_sitemap.candidates(urls, config)
        selected = select(rows, lambda r: "", lambda r: r["city"], filter_place=False)
        # Sitemaps can omit live jobs. Absence here cannot establish a closure.
        source["listed_keys"] = None
        earlier_unavailable = checkpoint.get("earlier_unavailable", 0)
        source["skipped_ads"] = earlier_unavailable
        for row, identity in selected:
            key = prefix + identity
            # Keep counting earlier failures after the cutoff, without opening new links.
            stopped = sitemap_policy.get("redirects") == 20
            full = {} if stopped else detail(key, row["url"])
            if not full and key in attempts and key not in pending:
                # A resumed batch skips saved ads. Only a usable reply from this visit counts.
                cached = cache.get(detail_requests[key])
                if cached and json.loads(cached):
                    continue
                unavailable.add(key)
                source["skipped_ads"] = earlier_unavailable + len(unavailable)
            if full:
                add(
                    row,
                    identity,
                    full["title"],
                    row["url"],
                    full["location"],
                    full["posting"],
                    company=full["company"],
                    **full["metadata"],
                )
    elif kind == "radancy":
        from . import radancy

        request = radancy.reader(config, checkpoint.setdefault("radancy_policy", {}), save)
        rows = radancy.listing(config, get)
        max_candidates = len(rows)
        origin = "https://" + board.removesuffix("/en")
        for row, identity in select(rows, lambda r: r["title"], lambda r: places(*r["cities"])):
            url = origin + row["path"]
            full = detail(prefix + identity, url)
            if not full and prefix + identity in known:
                # The location facet alone cannot replace the ad's offices or employer.
                continue
            add(
                row,
                identity,
                full.get("title") or row["title"],
                url,
                full.get("location") or places(*row["cities"]),
                full.get("posting", ""),
                copyright=config.get("copyright"),
                company=full.get("company"),
                **full.get("metadata", {}),
            )
        source["listed_keys"] = None
    elif kind == "phenom":
        from . import phenom

        request = phenom.reader(config, checkpoint.setdefault("phenom_policy", {}), save)
        rows = phenom.listing(config, get)
        max_candidates = len(rows)
        labels = phenom.cities(config)

        def office_labels(row):
            """Keep all stated offices for a job admitted by an explicit selected office."""
            return places(*(office.get("location") for office in phenom.offices(row)))

        for row, identity in select(
            rows,
            lambda r: r.get("title"),
            office_labels,
            identity=lambda r: r["jobId"],
            date_field="postedDate",
        ):
            url = f"https://{board}/job/{identity}"
            full = detail(prefix + identity, url)
            if full and not phenom.selected_office(full, labels, config["country"]):
                continue
            current = full or row
            add(
                row,
                identity,
                current.get("title"),
                url,
                office_labels(current),
                text(current.get("description") or ""),
                company=current.get("employingEntity"),
                published_at=current.get("postedDate"),
                job_type=[current[key] for key in ("type", "employmentType") if current.get(key)],
            )
        # A filtered search cannot establish that a job disappeared from the board.
        source["listed_keys"] = None
    elif kind == "personio":
        base = f"https://{board}.jobs.personio.de"
        # The default feed determines which jobs exist and supplies their metadata.
        listing = response(base + "/xml", conditional=True)
        if listing is None:
            return []

        def place(row):
            """Keep the main office and every additional office on the default listing."""
            return places(
                row.findtext("office"),
                *(office.text for office in row.findall("additionalOffices/office")),
            )

        def value(row, tag):
            """Read a field from a Personio position."""
            return (row.findtext(tag) or "").strip()

        def identity(row):
            """Use the same position ID in both feeds."""
            return value(row, "id")

        def description(row):
            """A heading without visible description text leaves the job incomplete."""
            sections = [
                (part.findtext("name"), part.findtext("value"))
                for part in row.findall("jobDescriptions/jobDescription")
            ]
            if not any(value and any(c.isalnum() for c in text(value)) for _, value in sections):
                return ""
            return "\n\n".join("\n\n".join(filter(None, section)) for section in sections)

        selected = select(
            personio_positions(listing),
            lambda row: row.findtext("name"),
            place,
            identity=identity,
        )
        positions = [(row, post, description(row)) for row, post in selected]
        missing = {post for _, post, body in positions if not body}
        wanted = missing if only is None else missing & only
        english = {}
        if wanted and not listing_only:
            # The default feed's validator cannot tell whether the English text changed.
            checkpoint.pop("validators", None)
            url = base + PERSONIO_ENGLISH_PATH
            cached = cache.get(url, {})
            english = cached.copy() if isinstance(cached, dict) else {}
            if cached is not None and not missing.issubset(english):
                try:
                    answer = personio_english(base, cache, save)
                    for row in personio_positions(answer) if answer else ():
                        post = identity(row)
                        if post in missing and not english.get(post):
                            english[post] = description(row)
                    for post in missing:
                        english.setdefault(post, "")
                except ProviderDeferred as error:
                    source["collection_error"] = error
                    pending.update(prefix + post for post in wanted)
                except DomainError as error:
                    if (error.details or {}).get("http_status") in (401, 403):
                        source["collection_error"] = error
                else:
                    cache[url] = english
                    save()

        for row, post, body in positions:
            add(
                {child.tag: child.text for child in row},
                post,
                value(row, "name"),
                base + "/job/" + post,
                place(row),
                body or english.get(post, ""),
                # employmentType first: "intern" says more than its "full-time" schedule.
                job_type=[
                    part for tag in ("employmentType", "schedule") if (part := value(row, tag))
                ],
                published_at=value(row, "createdAt"),
            )
    elif kind == "teamtailor":
        base = f"https://{board}.teamtailor.com/jobs.rss"
        namespace = "{https://teamtailor.com/locations}"
        listed = []
        try:
            for offset in range(0, 100 if preview else max_candidates, 100):
                root = xml(response(base + "?" + urlencode({"per_page": 100, "offset": offset})))
                if root.tag != "rss" or root.find("channel") is None:
                    raise DomainError(
                        502,
                        "source_format",
                        "Chai could not read the list of jobs from Teamtailor.",
                    )
                rows = root.findall("channel/item")
                listed.extend(rows)
                if len(rows) < 100:
                    break
            else:
                source["candidate_capped"] = True
        except DomainError as error:
            if not listed:
                raise
            source["collection_error"] = error

        def place(row):
            return places(
                *(
                    location({key: office.findtext(namespace + key) for key in ("city", "country")})
                    or office.findtext(namespace + "name")
                    for office in row.findall(namespace + "locations/" + namespace + "location")
                )
            )

        def flags(row):
            """Keep the original status alongside the broader labels used for filtering."""
            status = row.findtext("remoteStatus")
            mode = {
                "none": "onsite",
                "onsite": "onsite",
                "hybrid": "hybrid",
                "temporary": "hybrid",
                "fully": "remote",
            }.get(status)
            return {
                "remote_status": status,
                "remote": {"remote": True, "onsite": False}.get(mode),
                "workplace_type": mode,
            }

        for row, identity in select(
            listed,
            lambda row: row.findtext("title"),
            place,
            flags,
            identity=lambda row: row.findtext("guid") or row.findtext("link"),
        ):
            add(
                {child.tag: child.text for child in row},
                identity,
                row.findtext("title"),
                row.findtext("link"),
                place(row),
                row.findtext("description"),
                **flags(row),
                published_at=row.findtext("pubDate"),
            )
    elif kind == "workable":
        payload = get(workable_url(board))
        for row, identity in select(
            records(payload, "jobs"),
            lambda row: row.get("title"),
            location,
            lambda row: {"remote": row.get("telecommuting")},
            identity=lambda row: row.get("shortcode"),
        ):
            add(
                row,
                identity,
                row.get("title"),
                row.get("url") or row.get("shortlink"),
                location(row),
                row.get("description"),
                remote=row.get("telecommuting"),
                job_type=row.get("employment_type"),
                published_at=row.get("published_on"),
            )
    elif kind == "breezy":
        payload = get(f"https://{board}.breezy.hr/json?full=true")
        for row, identity in select(
            records(payload), lambda row: row.get("name"), lambda row: location(row.get("location"))
        ):
            place = row.get("location") or {}
            add(
                row,
                identity,
                row.get("name"),
                row.get("url"),
                location(place),
                remote=place.get("is_remote"),
                job_type=(row.get("type") or {}).get("name"),
                published_at=row.get("published_date"),
                description_available=False,
            )
    elif kind == "bamboohr":
        base = f"https://{board}.bamboohr.com"

        def address(row):
            # Both are dicts, often one of null values; the detail's names the country.
            for value in (row.get("location"), row.get("atsLocation")):
                value = {key: item for key, item in (value or {}).items() if item}
                if value:
                    return {**value, "country": value.get("country") or value.get("addressCountry")}
            return {}

        def flags(row):
            # locationType: "0" on site, "1" remote, "2" hybrid.
            mode = {"0": "onsite", "1": "remote", "2": "hybrid"}.get(str(row.get("locationType")))
            return {
                "remote": row.get("isRemote") or mode == "remote" or None,
                "workplace_type": mode,
            }

        for row, identity in select(
            records(get(base + "/careers/list"), "result"),
            lambda row: row.get("jobOpeningName"),
            # A city can guide a circle even before the country arrives with the detail.
            lambda row: location(address(row)) if circles or address(row).get("country") else "",
            flags,
            date_field="datePosted",
        ):
            key = f"{prefix}{identity}"
            full = (detail(key, f"{base}/careers/{identity}/detail").get("result") or {}).get(
                "jobOpening"
            ) or {}
            country = address(full).get("country") or (
                (known.get(key) or {}).get("country") if isinstance(known, dict) else None
            )
            located = location({**address(row), **address(full), "country": country})
            add(
                {**row, **full},
                identity,
                row.get("jobOpeningName"),
                full.get("jobOpeningShareUrl") or f"{base}/careers/{identity}",
                posting_places(location(address(row)), located) if circles else located,
                full.get("description"),
                **flags({**row, **full}),
                country=country,
                job_type=row.get("employmentStatusLabel"),
                published_at=full.get("datePosted"),
            )
    elif kind == "rippling":
        base = f"https://api.rippling.com/platform/api/ats/v1/board/{slug}/jobs"
        # The board lists a role once per location: one row per role, every location.
        roles = {}
        for row in records(get(base)):
            label = (row.get("workLocation") or {}).get("label")
            role = roles.setdefault(row.get("uuid"), {**row, "workLocations": []})
            role["workLocations"].append(label)
        for row, identity in select(
            list(roles.values()),
            lambda row: row.get("name"),
            lambda row: places(*row["workLocations"]),
            identity=lambda row: row.get("uuid"),
            date_field="createdOn",
        ):
            full = detail(f"{prefix}{identity}", base + "/" + quote(str(identity), safe=""))
            description = full.get("description") or ""
            if isinstance(description, dict):
                description = "\n\n".join(str(part) for part in description.values() if part)
            add(
                {**row, **full},
                identity,
                row.get("name"),
                row.get("url"),
                places(*row["workLocations"]),
                description,
                job_type=(full.get("employmentType") or {}).get("label"),
                published_at=full.get("createdOn"),
            )
    elif kind == "smartrecruiters":
        base = f"https://api.smartrecruiters.com/v1/companies/{slug}/postings"
        listed, total = [], None
        try:
            for offset in range(0, 100 if preview else max_candidates, 100):
                payload = get(base + "?" + urlencode({"limit": 100, "offset": offset}))
                rows = records(payload, "content")
                total = read_count(payload, "totalFound", total)
                listed.extend(rows)
                if len(rows) < 100 or (total is not None and offset + 100 >= total):
                    break
            else:
                source["candidate_capped"] = True
        except DomainError as error:
            if not listed:
                raise
            source["collection_error"] = error

        def place(row):
            # fullLocation names the country; location's country is an ISO code ("de").
            value = row.get("location") or {}
            return value.get("fullLocation") or location(value)

        def flags(row):
            """Read the work flags from the listing's location."""
            return _work_flags(row.get("location") or {})

        for row, identity in select(
            listed,
            lambda row: row.get("name"),
            place,
            flags,
            total=total,
            date_field="releasedDate",
        ):
            # Construct the vendor endpoint rather than following arbitrary ref URLs.
            full = detail(f"{prefix}{identity}", base + "/" + quote(str(identity), safe=""))
            sections = (full.get("jobAd") or {}).get("sections") or {}
            posting = "\n\n".join(
                str((sections.get(key) or {}).get("text") or "")
                for key in (
                    "companyDescription",
                    "jobDescription",
                    "qualifications",
                    "additionalInformation",
                )
            )
            add(
                {**row, **full},
                identity,
                row.get("name"),
                f"https://jobs.smartrecruiters.com/{slug}/{identity}",
                posting_places(place(row), place(full)) if circles else place(row),
                posting,
                **flags(full if circles and full.get("location") else row),
                job_type=(row.get("typeOfEmployment") or {}).get("label"),
                published_at=row.get("releasedDate"),
            )
    elif kind == "workday":
        from ..discovery.network import HTTP_BUDGET
        from ..discovery.robots import cached_policy

        host, site = board.split("/", 1)
        origin = f"https://{host}"
        api, public = workday_api(board), f"{origin}/{site}"
        budget = HTTP_BUDGET.get()
        if budget is not None and budget.authorize is not None:
            rules = cached_policy(origin, checkpoint.setdefault("workday_robots", {}), save, budget)
            send = request

            def request(url, **kwargs):
                """Apply the tenant's policy to each listing or detail request."""
                if rules is not None and not rules.allows(url.removeprefix(origin)):
                    raise DomainError(
                        422, "robots_denied", "This site does not allow programs to read this page."
                    )
                return send(url, **kwargs)

        listed, paths, total = [], set(), None
        facets = config.get("facets") or {}
        approved = source.get("workday_offices")
        office_facet = next(iter(facets), None)
        offices = {}
        try:
            for offset in range(0, 20 if preview else max_candidates, 20):
                payload = get(
                    api + "/jobs",
                    body={
                        "appliedFacets": facets,
                        "limit": 20,
                        "offset": offset,
                        "searchText": "",
                    },
                )
                rows = records(payload, "jobPostings")
                if approved and isinstance(payload.get("facets"), list):
                    for facet in payload["facets"]:
                        if (
                            isinstance(facet, dict)
                            and facet.get("facetParameter") == office_facet
                            and isinstance(values := facet.get("values"), list)
                            and all(
                                isinstance(value, dict)
                                and isinstance(value.get("id"), str)
                                and value["id"]
                                for value in values
                            )
                        ):
                            offices.update(
                                (value["id"], value.get("descriptor")) for value in values
                            )
                # Often only page one states the total. Past the end it can repeat.
                reported = read_count(payload, "total", total)
                if total is None:
                    total = reported
                fresh = [row for row in rows if row.get("externalPath") not in paths]
                if len(fresh) != len(rows):
                    consistent = False
                paths.update(row.get("externalPath") for row in fresh)
                listed.extend(fresh)
                if len(rows) < 20 or not fresh or (total is not None and offset + 20 >= total):
                    break
            else:
                source["candidate_capped"] = True
        except DomainError as error:
            if not listed:
                raise
            source["collection_error"] = error

        def listed_place(row):
            # "2 Locations" names none of them: the detail's locations are matched instead.
            place = str(row.get("locationsText") or "")
            return "" if re.fullmatch(r"\d+ Locations", place) else place

        def listed_path(row):
            """Only a usable detail path identifies a Workday posting."""
            path = row.get("externalPath")
            if isinstance(path, str) and path.startswith("/job/") and ".." not in path:
                return path
            return None

        cities = filters.get("only_cities") or []
        confirmed_places = places(*cities)
        for row, path in select(
            listed,
            lambda row: row.get("title"),
            listed_place,
            unknown_place=confirmed_places,
            identity=listed_path,
            date_field="postedOn",
            total=total,
        ):
            key = f"{prefix}{path}"
            full = detail(key, api + path).get("jobPostingInfo") or {}
            located = places(full.get("location"), *(full.get("additionalLocations") or []))
            # A detail read in the last day is skipped: its locations come from the archive.
            previous = known.get(key, {}) if isinstance(known, dict) else {}
            located = located or previous.get("locations") or ""
            add(
                {"listing": row, "detail": full},
                path,
                row.get("title"),
                full.get("externalUrl") or public + path,
                posting_places(listed_place(row), located)
                if circles
                else located or listed_place(row),
                full.get("jobDescription"),
                job_type=full.get("timeType"),
                published_at=full.get("startDate"),
                locations=located,
            )
        if confirmed_places:
            # Even a complete office search says nothing about the rest of the board.
            source["listing_empty"] = False
        if approved and offices:
            # Workday can omit an office with no openings. Only a new ID for the city is evidence.
            changed = [
                city
                for city in cities
                if approved[city] not in offices
                and any(
                    isinstance(label, str) and names_city(label, city) for label in offices.values()
                )
            ]
            if changed:
                office = (
                    changed[0] + " office"
                    if len(changed) == 1
                    else (", ".join(changed[:-1]) + " and " + changed[-1] + " offices")
                )
                source["office_notice"] = f"The {office} may have changed on Workday."
    elif kind == "oracle":
        host, site = board.split("/", 1)
        base = f"https://{host}/hcmRestApi/resources/latest"
        # An unknown site answers with the default site's jobs: check that it exists.
        get(base + "/recruitingCESites/" + quote(site, safe="") + "?onlyData=true")
        listed, total = [], None
        try:
            for offset in range(0, 50 if preview else max_candidates, 50):
                payload = get(
                    base
                    + "/recruitingCEJobRequisitions?"
                    + urlencode(
                        {
                            "onlyData": "true",
                            "expand": "requisitionList.secondaryLocations,flexFieldsFacet.values",
                            "finder": f"findReqs;siteNumber={site},limit=50,offset={offset}",
                        }
                    )
                )
                envelopes = records(payload, "items")
                rows = records(envelopes[0], "requisitionList") if envelopes else []
                if envelopes:
                    total = read_count(envelopes[0], "TotalJobsCount", total)
                listed.extend(rows)
                if len(rows) < 50 or (total is not None and offset + 50 >= total):
                    break
            else:
                source["candidate_capped"] = True
        except DomainError as error:
            if not listed:
                raise
            source["collection_error"] = error

        def place(row):
            return places(
                row.get("PrimaryLocation"),
                *(
                    item.get("Name")
                    for item in row.get("secondaryLocations") or []
                    if isinstance(item, dict)
                ),
            )

        for row, identity in select(
            listed,
            lambda row: row.get("Title"),
            place,
            identity=lambda row: row.get("Id"),
            date_field="PostedDate",
            total=total,
        ):
            full = detail(
                f"{prefix}{identity}",
                base
                + "/recruitingCEJobRequisitionDetails?"
                + urlencode(
                    {
                        "onlyData": "true",
                        "expand": "all",
                        "finder": f'ById;Id="{identity}",siteNumber={site}',
                    }
                ),
            )
            full = (full.get("items") or [{}])[0]
            add(
                {**row, **full},
                identity,
                row.get("Title"),
                f"https://{host}/hcmUI/CandidateExperience/en/sites/{site}/job/{identity}",
                posting_places(place(row), place(full)) if circles else place(row),
                "\n\n".join(
                    str(full.get(key) or "")
                    for key in (
                        "ExternalDescriptionStr",
                        "ExternalResponsibilitiesStr",
                        "ExternalQualificationsStr",
                    )
                ),
                job_type=full.get("JobSchedule"),
                published_at=row.get("PostedDate"),
            )
    elif kind == "joincom":
        base = f"https://join.com/companies/{slug}"

        def state(url):
            """Read the shared embedded format through this collection's request."""
            return join_state(response(url))

        # Five jobs a page; pages can overlap, so a job is kept once.
        listed, seen, total = [], set(), None
        try:
            page, pages = 1, None
            while page <= max_candidates and len(listed) < max_candidates:
                jobs = state(base + (f"?page={page}" if page > 1 else "")).get("jobs") or {}
                rows = records(jobs, "items")
                for row in rows:
                    if row.get("id") in seen:
                        consistent = False
                        continue
                    seen.add(row.get("id"))
                    listed.append(row)
                pagination = jobs.get("pagination") or {}
                total = read_count(pagination, "total", total)
                pages = read_count(pagination, "pageCount", pages)
                if (pages == 0 and listed) or (pages and pages > 1 and not rows):
                    consistent = False
                if preview or pages is None or page >= pages:
                    break
                page += 1
            else:
                source["candidate_capped"] = True
        except DomainError as error:
            if not listed:
                raise
            source["collection_error"] = error

        def place(row):
            # The listing's English names: the detail's are localized ("Deutschland").
            city = row.get("city") or {}
            return ", ".join(
                str(city[key]) for key in ("cityName", "regionName", "countryName") if city.get(key)
            )

        for row, identity in select(
            listed,
            lambda row: row.get("title"),
            place,
            lambda row: (
                {"workplace_type": str(row.get("workplaceType") or "").casefold()}
                if circles
                else {}
            ),
            date_field="createdAt",
            total=total,
        ):
            path = row.get("idParam")
            url = base + "/" + quote(path, safe="-") if path else ""
            full = {}
            key = f"{prefix}{identity}"
            if url:
                full = detail(key, url, decode=state).get("job") or {}
            merged = {**row, **full}
            employment = merged.get("employmentType") or {}
            add(
                merged,
                identity,
                merged.get("title"),
                url,
                posting_places(place(row), place(merged)) if circles else place(row),
                "\n\n".join(
                    str(merged.get(key) or "")
                    for key in ("intro", "tasks", "requirements", "benefits", "description")
                ),
                remote=merged.get("workplaceType") == "REMOTE",
                workplace_type=str(merged.get("workplaceType") or "").casefold() or None,
                job_type=employment.get("googleType") or employment.get("name"),
                published_at=merged.get("createdAt"),
            )
    else:
        raise DomainError(422, "unsupported_source", "This company source type is unsupported.")
    checkpoint["pending_details"] = len(pending)
    checkpoint["unavailable_descriptions"] = checkpoint.get("earlier_unavailable", 0) + len(
        unavailable
    )
    unread = left - opened.keys()
    checkpoint["postponed_descriptions"] = len(unread)
    checkpoint["complete"] = not pending and not source.get("collection_error")
    if scheduled and unread and checkpoint["complete"] and attempts:
        # Reuse the listing but release finished pages. The next turn can only open
        # unread ads, even when a night passes and earlier reads become due again.
        checkpoint["remaining_details"] = sorted(unread)
        checkpoint["earlier_unavailable"] = checkpoint["unavailable_descriptions"]
        for request_key in detail_requests.values():
            cache.pop(request_key, None)
        attempts.clear()
        detail_requests.clear()
        checkpoint["complete"] = False
    elif unread and not scheduled:
        source["result_capped"] = True
    if checkpoint["complete"]:
        checkpoint.pop("remaining_details", None)
        checkpoint.pop("earlier_unavailable", None)
        checkpoint.pop("responses", None)
        checkpoint.pop("detail_attempts", None)
        checkpoint.pop("detail_requests", None)
    if source.get("on_checkpoint") and not preview:
        source["on_checkpoint"](checkpoint)
    return items
