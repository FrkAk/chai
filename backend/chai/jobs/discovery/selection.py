"""The owner's local directory choices and permanent destination reservations."""

import json
from operator import not_
from typing import Literal

from pydantic import Field, TypeAdapter

from ...access import GENERATION
from ...career.preferences import Circle
from ...common import encode, now
from ...errors import DomainError, conflict
from ...store import events
from ...store.operations import SET_SETTING
from .. import places as geography
from ..collectors.map import MapSearch
from .directory import (
    BoardName,
    DirectoryKey,
    DirectoryKind,
    Places,
    SourceDirectory,
    board_identity,
    destination_board,
)
from .models import Input

KEY = "source_selection"
MANAGED_PREFIX = "managed_"
RESERVATION_PREFIX = "source_directory:"
directory_key = TypeAdapter(DirectoryKey)


class Reservation(Input):
    """The first recorded destination for a directory key, retained across releases."""

    kind: DirectoryKind
    board: BoardName | None
    revision: int = Field(ge=1)


class Geography(Input):
    """Cities by country. Omitted countries are outside the search."""

    country: str
    cities: list[str] | None = Field(
        description="null for all cities, otherwise listed cities and nationwide sources. "
        "When circles are given, chai derives the countries and offices from them. "
        "SuccessFactors and d.vinci require a listed city.",
    )
    circles: list[Circle] = Field(default_factory=list, max_length=20, exclude_if=not_)
    other_countries: Places = Field(default_factory=dict, exclude_if=not_)

    @property
    def places(self) -> Places:
        """Combine the original country and any further ones."""
        return {self.country: self.cities, **self.other_countries}


def nearby(directory, circles, saved=None):
    """Expand the centres to reviewed offices without ever guessing a country by name."""
    known = directory.cities()
    groups = {}
    # Corrected coordinates change the ads a watch keeps, not the boards already approved.
    prior = SourceSelection.model_validate(saved) if saved else None
    before = prior.places if prior and prior.circles == circles else {}
    try:
        for circle in circles:
            code = geography.country_code(circle.id)
            cities = groups.setdefault(code, set(before.get(code) or ()) & known.get(code, set()))
            cities.update(
                city
                for city in known.get(code, ())
                if geography.judge(f"{city}, {code}", circle.id, circle.km) == "near"
            )
    except ValueError as error:
        raise DomainError(422, "city", "Choose the city again in Reviewed sources.") from error
    primary = next(iter(groups))
    return Geography(
        country=primary,
        cities=sorted(groups.pop(primary)),
        other_countries={code: sorted(names) for code, names in groups.items()},
        circles=circles,
    )


class SourceSelection(Geography):
    """Select provider kinds and places, except for individual sources."""

    kinds: list[str]
    excluded_keys: list[str]


class SelectionUpdate(Input):
    """Replace the entire selection using the versions returned when editing began."""

    expected_version: int = Field(ge=0)
    expected_generation: int = Field(ge=0)
    expected_directory_revision: int = Field(ge=1)
    selection: SourceSelection


class SelectionState(Input):
    """The saved choice and current versions, even before the first save."""

    version: int
    generation: int
    directory_revision: int
    selection: SourceSelection | None


class ManualSource(Input):
    """A possible overlap, even when the owner has paused or filtered the source."""

    id: str
    enabled: bool


class DirectoryWatch(Input):
    """A source that chai runs for the directory, on or off, as it is now."""

    id: str
    name: str
    enabled: bool


class ReviewedSource(Input):
    """One directory option, its possible manual overlaps and what confirming would do."""

    key: str
    status: Literal["excluded", "manual", "proposed"]
    manual_sources: list[ManualSource]
    effect: Literal["start", "change", "stop", "none"] = Field(
        description="What confirming does to the watch: start turns it on, change updates its "
        "settings, stop turns it off. A start or change queues a check."
    )
    watch: DirectoryWatch | None = Field(description="The current watch, null if none exists.")
    city_searches: list[str] = Field(default_factory=list, exclude_if=not_)


class LostPlace(Input):
    """A listed job the changed watches would no longer find."""

    title: str
    location: str


class SelectionReview(SelectionState):
    """The unsaved proposal at the current versions, in directory order."""

    selection: SourceSelection
    lost: list[LostPlace] = Field(default_factory=list, exclude_if=not_)
    map_search: MapSearch | None = Field(default=None, exclude_if=not_)
    items: list[ReviewedSource]
    stopping: list[DirectoryWatch] = Field(
        description="Active watches outside this proposal, which confirming turns off."
    )
    expected_confirmation_version: int
    review_digest: str = Field(description="Send it back unchanged to confirm this review.")


class SelectionConfirm(SelectionUpdate):
    """The reviewed choices with the proof their review returned."""

    expected_confirmation_version: int = Field(ge=0)
    review_digest: str
    map_search: MapSearch | None = Field(
        default=None, description="Send back the exact Map searches shown in the review, if any."
    )


def read(conn, directory: SourceDirectory) -> dict:
    """Read the generation and optional setting from the same SQLite snapshot."""
    row = conn.execute(
        f"SELECT generation,data,version FROM (SELECT {GENERATION} AS generation) "
        "LEFT JOIN settings ON key=?",
        (KEY,),
    ).fetchone()
    choice = json.loads(row["data"]) if row["data"] else None
    return {
        "generation": row["generation"],
        "directory_revision": directory.revision,
        "version": row["version"] or 0,
        "selection": choice,
    }


def unique_fields(pairs: list[tuple]) -> dict:
    """Reject duplicate JSON names before one value can hide another."""
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate field.")
    return fields


def saved_destinations(conn, only_key=None):
    """Read the private key and board pairs once in the caller's snapshot."""
    by_key, by_board = {}, {}
    query = "SELECT key,data,version FROM settings WHERE key"
    if only_key is None:
        rows = conn.execute(query + " GLOB ?", (RESERVATION_PREFIX + "*",))
    else:
        # Even a literal GLOB can walk every longer key with the same prefix.
        rows = conn.execute(query + "=?", (RESERVATION_PREFIX + only_key,))
    try:
        for row in rows:
            key = directory_key.validate_python(row["key"].removeprefix(RESERVATION_PREFIX))
            fields = json.loads(row["data"], object_pairs_hook=unique_fields)
            record = Reservation.model_validate(fields)
            identity = board_identity(record.kind, record.board)
            if row["version"] != 1 or identity in by_board:
                raise ValueError("Invalid directory history.")
            by_key[key] = identity
            by_board[identity] = key
    except ValueError, RecursionError:
        raise DomainError(
            409,
            "directory_history",
            "Chai cannot verify saved directory entries. Check your backup.",
        ) from None
    return by_key, by_board


def new_reservations(conn, directory, previous, selection, chosen):
    """Check both directions and return only records a changed save must insert."""
    by_key, by_board = saved_destinations(conn)
    additions = {}
    if previous:
        unknown = set(previous["excluded_keys"]) - by_key.keys()
        before = SourceSelection.model_validate(previous).places
        more_cities = previous.get("circles") != selection.get("circles") or any(
            code not in before
            or (
                before[code] is not None
                and (cities is None or not set(cities) <= set(before[code]))
            )
            for code, cities in SourceSelection.model_validate(selection).places.items()
        )
        if unknown and (
            unknown.intersection(selection["excluded_keys"])
            or set(selection["kinds"]) - set(previous["kinds"])
            or (selection["kinds"] and more_cities)
        ):
            raise DomainError(
                409,
                "unknown_exclusion",
                "Chai cannot identify an older exclusion. Remove it before expanding your search.",
            )

    # A retained exclusion can now be outside the chosen cities or provider kinds.
    relevant = {item.key for item in chosen} | set(selection["excluded_keys"])
    for item in directory.items:
        identity = item.identity
        prior_key = by_board.get(identity, item.key)
        if item.key not in relevant and prior_key not in relevant:
            continue
        if prior_key != item.key or by_key.get(item.key, identity) != identity:
            raise DomainError(
                409,
                "directory_conflict",
                "This release reuses a saved directory key or board. Wait for a corrected release.",
            )
        if item.key not in by_key:
            additions[item.key] = Reservation(
                kind=item.kind, board=identity[1], revision=directory.revision
            )
    return additions


def checked_selection(conn, directory: SourceDirectory, body: SelectionUpdate):
    """Check versions before validating the proposal and finding the sources in its cities."""
    current = read(conn, directory)
    if (
        body.expected_version != current["version"]
        or body.expected_generation != current["generation"]
        or body.expected_directory_revision != current["directory_revision"]
    ):
        conflict(details={"id": KEY, "current_version": current["version"]})

    choice = body.selection
    previous = current["selection"]
    area = nearby(directory, choice.circles, previous) if choice.circles else choice
    before = SourceSelection.model_validate(previous).places if previous else {}
    known = directory.cities()
    places = area.places
    if area.country in area.other_countries or (
        not choice.circles and places.keys() - known.keys() - before.keys()
    ):
        raise DomainError(422, "country", "Choose a country of the reviewed sources.")
    if not choice.circles and sum(len(names or []) for names in places.values()) > 20:
        raise DomainError(422, "city", "One choice can have 20 cities.")
    for code, names in places.items():
        # A saved city stays, also when a later release does not have it any more.
        if names is not None:
            if set(names) - known.get(code, set()) - set(before.get(code) or []):
                raise DomainError(422, "city", "Choose cities of the reviewed sources.")
            places[code] = sorted(set(names))
    items = [item for item in directory.items if item.selected(places)]

    kinds = {item.kind for item in items}
    keys = {item.key for item in items}
    if previous:
        keys.update(previous["excluded_keys"])
        if places == before:
            kinds.update(previous["kinds"])
    selected = set(choice.kinds)
    excluded = set(choice.excluded_keys)
    if len(selected) != len(choice.kinds) or selected - kinds:
        raise DomainError(422, "kinds", "Choose each available provider kind at most once.")
    if len(excluded) != len(choice.excluded_keys) or excluded - keys:
        raise DomainError(422, "excluded_keys", "Exclude each available source at most once.")
    cities = places.pop(area.country)
    normalized = choice.model_copy(
        update={"country": area.country, "cities": cities, "other_countries": places}
    ).model_dump() | {
        "kinds": sorted(selected),
        "excluded_keys": sorted(excluded),
    }
    chosen = [item for item in items if item.kind in selected]
    additions = new_reservations(conn, directory, previous, normalized, chosen)
    return current, normalized, chosen, additions


def manual_sources(conn, kinds):
    """Group possible overlaps, including case variants, paused watches and filtered feeds."""
    matches = {}
    rows = conn.execute(
        "SELECT id,enabled,version,kind,json_extract(config,'$.board') AS board, json_extract(config,'$.region') AS region "
        "FROM sources WHERE id NOT GLOB ? AND kind IN (SELECT value FROM json_each(?)) ORDER BY id",
        (MANAGED_PREFIX + "*", encode(kinds)),
    )
    for row in rows:
        board = None if row["kind"] == "arbeitnow" else row["board"]
        # A d.vinci portal is a case-sensitive path below a lowercase hostname.
        if row["kind"] in ("personio", "greenhouse", "successfactors") and isinstance(board, str):
            board = board.lower()
        board = destination_board(row["kind"], board, row["region"])
        matches.setdefault((row["kind"], board), []).append(row)
    return matches


def review(conn, directory: SourceDirectory, body: SelectionUpdate):
    """Compare the proposal with all manual watches and keep their versions private."""
    current, choice, items, additions = checked_selection(conn, directory, body)
    manual = manual_sources(conn, choice["kinds"]) if items else {}
    excluded = set(choice["excluded_keys"])
    rows, versions = [], {}
    for item in items:
        matches = manual.get(item.identity, [])
        versions.update((row["id"], row["version"]) for row in matches)
        rows.append(
            {
                "key": item.key,
                "status": "excluded"
                if item.key in excluded
                else "manual"
                if matches
                else "proposed",
                "manual_sources": [
                    {"id": row["id"], "enabled": bool(row["enabled"])} for row in matches
                ],
            }
        )
    return current, choice, rows, versions, additions


def reserve(conn, additions):
    """Remember new key and destination pairs without overwriting earlier ones."""
    updated = now()
    conn.executemany(
        "INSERT INTO settings(key,data,updated_at) VALUES(?,?,?)",
        (
            (RESERVATION_PREFIX + key, record.model_dump_json(), updated)
            for key, record in additions.items()
        ),
    )


def save(conn, current, choice):
    """Write a changed choice after checking the proposal in the same transaction."""
    if choice == current["selection"]:
        return current
    version = current["version"] + 1
    conn.execute(SET_SETTING, (KEY, encode(choice), now()))
    events.record(
        conn, "source_selection_updated", subject=("settings", KEY), payload={"version": version}
    )
    return current | {"version": version, "selection": choice}
