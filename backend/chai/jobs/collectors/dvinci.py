"""Read the full d.vinci public jobPublication/list.json without fetching any links."""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from itertools import chain

from ...common import posting_complete, unique_keys
from ...errors import DomainError
from ...models import JobInput
from ..discovery.network import MAX_LISTING_BYTES, check_listing_size
from ..discovery.robots import download_listing
from ..posting import circle_match, count_places, matches_filters
from .company import places

_INVALID = "Chai could not read this company's full list of jobs."
_SECTIONS = (
    "position",
    "introduction",
    "tasks",
    "profile",
    "weOffer",
    "additionalInformation",
    "closingText",
    "contact",
)


@dataclass
class Listing:
    """Regular publications, including candidates that still lack usable text."""

    items: list[dict]
    invalid: int
    conflicts: int
    ids: set[str]
    unidentified: int


def _integer(value: str):
    """Keep oversized numbers distinct from both valid ids and nullable text."""
    if len(value) <= 1000:  # JobInput's entire source key must fit.
        try:
            return int(value)
        except ValueError:
            pass  # The interpreter may have a lower integer conversion limit.
    return object()


def _invalid_number(value: str):
    """Reject the non-JSON NaN and infinity extensions of the Python decoder."""
    raise ValueError


def _string(value) -> str:
    """Keep only text that can be stored in UTF-8."""
    if not isinstance(value, str):
        return ""
    value.encode("utf-8")
    return value.strip()


def _location(rows) -> str:
    """Keep the supplied city and country together, independent of label language."""
    if not isinstance(rows, list):
        return ""
    named = ""
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = _string(row.get("name"))
        country = row.get("country")
        code = _string(country.get("isoA2")) if isinstance(country, dict) else ""
        if re.fullmatch("[a-zA-Z]{2}", code):
            name = f"{name}, {code.upper()}" if name else code.upper()
        if name:
            # Keep the pairwise place comparisons bounded even on a malformed list.
            named = places(*named.split(" · "), name)
            if len(named) > 500:
                raise ValueError
    return named


def _start_date(value: str) -> bool:
    """Validate before normalization, which otherwise keeps even an invalid ISO prefix."""
    if not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
        r"(?:T[0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]+)?)?(?:Z|[+-][0-9]{2}:?[0-5][0-9])?)?",
        value,
    ):
        return False
    try:
        datetime.fromisoformat(value)
    except ValueError:
        return False
    return True


def _publication_url(value: str, board: str, identity: str) -> str | None:
    """Keep only the matching display path on this portal's HTTPS origin."""
    origin = board.partition("/portal/")[0]
    url = re.split(r"[?#]", value, maxsplit=1)[0]
    if len(url) > 4000 or not origin.startswith("https://") or not url.startswith(origin + "/"):
        return None
    path = url[len(origin) :]
    if board != origin:
        portal = re.escape(board.removeprefix(origin + "/portal/"))
        path = re.sub(rf"^/(?:[a-z]{{2}}/)?(?:p|portal)/{portal}(?=/)", "", path)
    path = re.fullmatch(r"/(?:[a-z]{2}/)?jobs/([0-9]+)(?:/([\w-]+))?/?", path)
    if path and path[1] == identity and (path[2] or "").lower() not in ("apply", "applyapi"):
        return url
    return None


def _sections(row):
    """Keep the public parts in display order, followed by any new sections."""
    rendered = row.get("renderedContent")
    benefits = row.get("benefits")
    if rendered is None:
        rendered = {}
    if benefits is None:
        benefits = []
    if not isinstance(rendered, dict) or not isinstance(benefits, list):
        raise TypeError
    if not all(isinstance(b, dict) for b in benefits):
        raise TypeError
    extras = {
        "weOffer": [(b.get("name"), b.get("description")) for b in benefits],
        "closingText": [(row.get("closingText"),)],
    }
    for key in _SECTIONS:
        part = rendered.get(key)
        if part is None:
            part = {}
        if not isinstance(part, dict):
            raise TypeError
        raw = None if key in ("contact", "closingText") else row.get(key)
        if key == "position":
            raw = row.get("subtitle")
        if part or raw is not None or key in extras:
            yield key, part.get("headline"), part.get("body"), raw, extras.get(key, [])
    for key, part in rendered.items():
        if key not in _SECTIONS and isinstance(part, dict) and isinstance(part.get("body"), str):
            yield key, _string(part.get("headline")), part["body"], None, []


def _lines(*blocks):
    """The lines of some text, each between two line ends, without the marks of its lists."""
    return re.sub(r"\n+(?:- )?", "\n", "\n".join(("", *blocks, "")))


def _describe(item, text):
    """Omit a benefit or closing condition only when one rendered section shows it in full."""
    parts, displayed = [], []
    valid = True
    for key, heading, body, raw, extras in item.pop("sections"):
        fields = chain((heading, body, raw), *extras)
        if any(value is not None and not isinstance(value, str) for value in fields):
            valid = False
        heading = text(_string(heading)) if heading else ""
        shown = text(_string(body)) if body else ""
        if shown:
            displayed.append(_lines(heading, shown))
        elif raw:
            shown = text(_string(raw))
        parts.append((key, heading, shown, extras))

    blocks = []
    description = False
    for key, heading, body, extras in parts:
        content = [body]
        for fields in extras:
            values = [text(_string(field)) if field else "" for field in fields]
            if not all(values) or not any(
                _lines(separator.join(values)) in section
                for separator in ("\n", ": ", ":\n")
                for section in displayed
            ):
                content.append("\n".join(filter(None, values)))
        content = "\n\n".join(filter(None, content))
        if key not in ("position", "contact"):
            description = description or posting_complete(content, {}, {})
        if content:
            blocks += filter(None, (heading, content))
    posting = "\n\n".join(blocks)
    status = "complete"
    if not description:
        posting = ""
        status = "unavailable"
    elif len(posting) > 200_000:
        status = "truncated"
    elif not valid:
        status = "unavailable"
    item["posting"] = posting[:200_000]
    item["metadata"] = {
        **item["metadata"],
        "description_complete": status == "complete",
        "description_status": status,
    }


def _publication(row: dict, board: str, company: str, text: Callable[[str], str]) -> dict:
    """Read the fields needed to identify and filter a publication."""
    opening = row["jobOpening"]
    identity = str(row["id"])
    title = text(_string(row.get("position")))
    if not title:
        raise ValueError
    metadata = {
        "source": "dvinci",
        "ats": "dvinci",
        "board": board,
        "external_id": identity,
    }
    if "id" in opening:
        metadata["opening_id"] = str(opening["id"])
    if isinstance(employer := opening.get("company"), dict):
        company = _string(employer.get("name")) or company
    if salary := _string(opening.get("salaryRange")):
        metadata["salary"] = salary
    start = _string(row.get("startDate"))
    if _start_date(start):
        metadata["published_at"] = start

    if url := _publication_url(_string(row.get("jobPublicationURL")), board, identity):
        metadata["publication_url"] = url
    item = {
        "source_key": f"dvinci:{board}:{identity}",
        "title": title,
        "company": company,
        "location": _location(opening.get("locations")),
        "url": "",
        "metadata": metadata,
    }
    JobInput.model_validate(item)
    item["sections"] = list(_sections(row))
    return item


def parse(body: bytes | bytearray, board: str, company: str, text: Callable[[str], str]) -> Listing:
    """Read one bounded portal, leaving descriptions for the selected ads.

    Raises:
        DomainError: The response is too large or is not a UTF-8 JSON array.
    """
    check_listing_size(len(body), MAX_LISTING_BYTES)
    try:
        rows = json.loads(
            body.decode(),
            object_pairs_hook=unique_keys,
            parse_int=_integer,
            parse_constant=_invalid_number,
        )
    except ValueError, RecursionError:
        rows = None
    if not isinstance(rows, list):
        raise DomainError(502, "source_format", _INVALID)

    items = {}
    conflicts = set()
    ids = set()
    invalid = unidentified = 0
    for row in rows:
        identity = row.get("id") if isinstance(row, dict) else None
        opening = row.get("jobOpening") if isinstance(row, dict) else None
        valid_id = type(identity) is int and identity > 0
        kind = opening.get("type") if isinstance(opening, dict) else None
        valid_type = isinstance(kind, str) and kind.strip()
        if isinstance(opening, dict) and "id" in opening:
            number = opening["id"]
            key = str(number) if type(number) is int and number > 0 else None
        else:
            key = f"publication-{identity}" if valid_id and valid_type else None
        if not key:
            invalid += 1
            unidentified += 1
            continue
        if kind != "UNSOLICITED":
            ids.add(key)
        if not valid_id or not valid_type:
            invalid += 1
            continue
        item = None
        if kind != "UNSOLICITED":
            try:
                item = _publication(row, board, company, text)
            except TypeError, ValueError, AssertionError:
                invalid += 1
                continue
        if items.setdefault(identity, item) != item:
            conflicts.add(identity)
    kept = [item for key, item in items.items() if item is not None and key not in conflicts]
    return Listing(kept, invalid, len(conflicts), ids, unidentified)


def read_board(source, limit, text, cache):
    """Choose one matching publication per opening across the whole portal."""
    board = source["config"]["board"]
    listing = cache.get(board) if cache is not None else None
    if listing is None:
        data = bytearray()
        download_listing(source, MAX_LISTING_BYTES, data.extend)
        listing = parse(data, "https://" + board.rstrip("/"), "", text)

    filters = source["config"].get("filters") or {}
    without_places = {**filters, "locations": [], "circles": []}
    skipped = listing.invalid + listing.conflicts
    groups, locations = {}, {}
    prefix = f"dvinci:{board}:"
    for item in listing.items:
        metadata = item["metadata"]
        # A publication without an opening number cannot share a key with a numbered opening.
        key = metadata.get("opening_id") or "publication-" + metadata["external_id"]
        versions = groups.setdefault(key, [])
        if not metadata.get("publication_url"):
            skipped += 1
            continue
        combined = places(*locations.get(key, "").split(" · "), *item["location"].split(" · "))
        if len(combined) > 500 or len(prefix + key) > 1000:
            skipped += 1
            continue
        locations[key] = combined
        versions.append(item)
    summaries, selected = [], []
    listed, read = 0, len(locations)
    keys = list(groups)
    if circles := filters.get("circles"):
        keys.sort(key=lambda key: circle_match({"location": locations.get(key)}, circles) != "near")
    for key in keys:
        versions = groups[key]
        before = skipped
        for item in versions:
            row = {**item, "company": item["company"] or source["name"], "location": locations[key]}
            if not matches_filters(row, without_places):
                continue
            matches = matches_filters(row, filters)
            if matches and len(selected) < limit:
                try:
                    _describe(row, text)
                except ValueError, AssertionError:
                    skipped += 1
                    continue
                if not row["metadata"]["description_complete"]:
                    skipped += 1
                    continue
                row["url"] = row["metadata"]["publication_url"]
                row["source_key"] = prefix + key
                row["metadata"].update(board=board, external_id=key)
                selected.append(row)
            listed += matches
            if cache is not None:
                summaries.append(row)
            break
        if versions and skipped - before == len(versions):
            read -= 1
    if not read and (listing.unidentified or not source.get("known")):
        raise DomainError(422, "source_format", _INVALID)
    source["listed"] = listed
    if skipped:
        source["skipped_ads"] = skipped
    if cache is not None:
        cache[board] = listing
        source["on_list"] = len(listing.ids) + listing.unidentified
        source["whole_list"] = not skipped
        source["read"] = read
        source["place_counts"] = count_places(summaries, filters, source.get("previous_filters"))
    else:
        source["listing_empty"] = not listing.ids
        source["listed_keys"] = (
            None if listing.unidentified else {prefix + key for key in listing.ids}
        )
        if listed > limit:
            source["result_capped"] = True
    return selected
