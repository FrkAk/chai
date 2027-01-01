"""Owner authority for watches drawn from the reviewed local directory."""

import json
import re
from operator import not_
from urllib.parse import unquote

from pydantic import Field

from ...actors import require_owner
from ...career.preferences import Circle, looking_for_lines, settings_record
from ...common import decode_record, encode, new_id, now
from ...errors import DomainError, conflict
from ...store import events
from ...store.idempotency import fingerprint
from ...store.operations import (
    COLLECTING,
    CONFIRMATION,
    REVIEW_EPOCH,
    SET_SETTING,
    WATCH,
    write_confirmation,
)
from .. import places, search_proposal
from ..collectors.arbeitnow import API
from ..collectors.company import PERSONIO_ENGLISH_PATH, workable_url, workday_api
from ..collectors.map import MapSearch, pending_card
from ..collectors.policy import MAP_URL, ProviderDeferred
from ..job_signals import lost_places, refresh_place_matches
from ..judging.close_titles import wished_places
from ..posting import names_city, place_names
from . import selection
from .directory import (
    BoardName,
    DirectoryKey,
    DirectoryKind,
    board_identity,
    destination_board,
)
from .feeds import inline_url
from .models import Input
from .robots import LISTINGS
from .selection import MANAGED_PREFIX

MANUAL_HOLD = "source_manual_hold:"


class Destination(Input):
    """A provider and its canonical tenant, independent of the current release key."""

    kind: DirectoryKind
    board: BoardName | None


class StartList(Input):
    """The reviewed sources and outgoing words on the last sheet of First steps."""

    names: list[str]
    searches: list[str]
    digest: str


class ConfirmedScope(selection.Geography):
    """The remaining grant, narrowed by later saves. Manual overlaps hold a board separately."""

    revision: int = Field(ge=1)
    selection_version: int = Field(ge=1)
    place_revision: str | None = Field(default=None, exclude_if=lambda value: value is None)
    kinds: list[DirectoryKind]
    map_search: MapSearch | None = Field(default=None, exclude_if=not_)
    omitted: list[DirectoryKind] = Field(default_factory=list)
    added: int = Field(default_factory=int, exclude_if=not_)
    # Confirmations before country selection only covered Germany.
    country: str = Field(default_factory=lambda: "DE", exclude_if=lambda code: code == "DE")
    excluded_keys: list[DirectoryKey]

    def covers(self, item):
        """Check the released board's provider and geography."""
        if item.kind == "career_ops" and not (self.map_search and self.map_search.searches):
            return False
        return item.kind in self.kinds and bool(item.selected(self.places))


class ConfirmedSelection(selection.SelectionState):
    """The saved choice and the current scope for scheduled checks."""

    confirmed: ConfirmedScope | None = Field(
        description="null before a choice takes effect and after a restore."
    )
    confirmation_version: int
    suggested: selection.Geography | None = None
    yours: list[str] | None = Field(
        description="Reviewed cities near the city chosen in First steps or named after 'Where:', null for none."
    )


def is_managed(source_id):
    """Reserve this namespace even when a private association has gone missing."""
    return isinstance(source_id, str) and source_id.startswith(MANAGED_PREFIX)


def require_manual(source_id):
    """Reject explicit operations on directory-owned watches before any resolution."""
    if is_managed(source_id):
        raise DomainError(409, "managed_source", "Change this source in Reviewed sources.")


def invalid_watch():
    """Report a broken private association without disclosing any saved values."""
    return DomainError(
        409, "managed_history", "Chai cannot verify one of the reviewed sources. Check your backup."
    )


def confirmation(conn):
    """Read the remaining authority and its independent optimistic version."""
    row = conn.execute("SELECT data,version FROM settings WHERE key=?", (CONFIRMATION,)).fetchone()
    if not row:
        return None, 0
    try:
        data = json.loads(row["data"], object_pairs_hook=selection.unique_fields)
        if data is None:
            return None, row["version"]
        if isinstance(data, dict) and "omitted" not in data:
            # Earlier releases recorded offers instead of the kinds left unticked.
            offered = set()
            for kind, field, since in (
                ("career_ops", "map_added", 13),
                ("workday", "workday_added", 16),
                ("avature", "avature_added", 18),
                ("phenom", "phenom_added", 19),
            ):
                if data.pop(field, False) is True or (
                    type(data.get("revision")) is int and data["revision"] < since
                ):
                    offered.add(kind)
            data.pop("pending", None)
            old = ConfirmedScope.model_validate(data)
            if old.revision < 21:
                offered.update(("radancy", "suxess", "typo3"))
            old.omitted = sorted(set(DirectoryKind.__args__) - set(old.kinds) - offered)
            return old, row["version"]
        return ConfirmedScope.model_validate(data), row["version"]
    except ValueError, RecursionError:
        raise invalid_watch() from None


def _agent_wishes(conn):
    """A token can edit wishes, but cannot supply places or words for automatic collection."""
    return (
        conn.execute(
            "SELECT 1 FROM preference_sections WHERE section='looking_for' AND updated_by GLOB 'agent:*'"
        ).fetchone()
        is not None
    )


def _area(conn, directory):
    """Use the owner's chosen centre or unambiguous cities in the structured place line."""
    picked = settings_record(conn)["city"]
    if picked:
        return selection.nearby(directory, [Circle(id=picked["id"], km=picked["km"])])
    if _agent_wishes(conn):
        return None
    wished = wished_places(looking_for_lines(conn))
    if not wished:
        return None
    matches = {}
    for code, cities in directory.cities().items():
        for city in cities:
            if names_city(wished, city):
                matches.setdefault(place_names(city), []).append((code, city))
    groups = {}
    for names in matches.values():
        if len(names) == 1:
            code, city = names[0]
            groups.setdefault(code, []).append(city)
    if not groups or sum(map(len, groups.values())) > 20:
        return None
    for cities in groups.values():
        cities.sort()
    primary = min(groups)
    return selection.Geography(country=primary, cities=groups.pop(primary), other_countries=groups)


def state(conn, directory):
    """Read the saved choice together with the authority that remains."""
    scope, version = confirmation(conn)
    area = _area(conn, directory)
    yours = sorted(city for names in area.places.values() for city in names or []) if area else []
    return selection.read(conn, directory) | {
        "confirmed": scope.model_dump() if scope else None,
        "confirmation_version": version,
        "yours": yours or None,
        **({"suggested": area.model_dump()} if area and area.circles else {}),
    }


def _hold_key(identity):
    """Key a manual hold by its canonical provider and board, independent of the release."""
    kind, board = identity
    return MANUAL_HOLD + kind + ":" + (board or "")


def _hold_boards(conn, identities):
    """Remember manual overlaps until the owner reviews each destination without one."""
    stamp = now()
    return conn.executemany(
        "INSERT INTO settings(key,data,updated_at) VALUES(?,'true',?) ON CONFLICT(key) DO NOTHING",
        ((_hold_key(identity), stamp) for identity in identities),
    ).rowcount


def bindings(conn, key=None):
    """Check all bindings for a review, or only one directory key during collection.

    The settings primary key owns the full source ID. Each directory key has a
    disjoint ID prefix because the directory alphabet excludes underscores.
    """
    prefix = MANAGED_PREFIX + (key + "_" if key else "")
    reservations, _ = selection.saved_destinations(conn, key)
    rows = conn.execute(
        "SELECT b.data,b.version AS bound,s.* FROM settings b "
        "LEFT JOIN sources s ON s.id=substr(b.key,?) WHERE b.key GLOB ?",
        (len(WATCH) + 1, WATCH + (prefix if key else "") + "*"),
    )
    watches = {}
    try:
        for row in rows:
            source_id = row["id"]
            if not is_managed(source_id):
                raise invalid_watch()
            name, _, suffix = source_id.removeprefix(MANAGED_PREFIX).partition("_")
            binding = Destination.model_validate(
                json.loads(row["data"], object_pairs_hook=selection.unique_fields)
            )
            config = json.loads(row["config"], object_pairs_hook=selection.unique_fields)
            if (
                name in watches
                or not re.fullmatch("[0-9a-f]{32}", suffix)
                or row["version"] != row["bound"]
                or row["kind"] != binding.kind
                or not isinstance(config, dict)
                or destination_board(binding.kind, config.get("board"), config.get("region"))
                != binding.board
                or board_identity(binding.kind, binding.board) != reservations.get(name)
            ):
                raise invalid_watch()
            watches[name] = row
    except ValueError, RecursionError:
        raise invalid_watch() from None
    count = conn.execute(
        "SELECT count(*) FROM sources WHERE id GLOB ?", (prefix + "*",)
    ).fetchone()[0]
    if count != len(watches):
        raise invalid_watch()
    return watches


def _watch(row):
    """Describe a directory watch as the owner sees it."""
    return {"id": row["id"], "name": row["name"], "enabled": bool(row["enabled"])}


def _map_search(conn, item, scope, *, review):
    """Use the chosen centres for both automatic additions and explicit reviews."""
    selected = item.selected(scope.places)
    if scope.circles:
        # The Map gets the chosen centres, never the nearby offices.
        selected = {code: [] for code in selected}
        for circle in scope.circles:
            code = places.country_code(circle.id)
            if code in selected:
                selected[code].append(places.place(circle.id, distinguish=False)["name"])
    searches = search_proposal.map_searches(conn, selected, review=review)
    return item.config.model_copy(update={"searches": searches})


def _city_searches(kind, config):
    """The city names this board receives, for both Review and the individual row."""
    if kind == "phenom":
        from ..collectors.phenom import cities

        return cities(json.loads(config))
    if kind == "radancy":
        from ..collectors.radancy import cities

        return cities(json.loads(config))
    if kind == "avature":
        from ..collectors.avature import cities_to_search

        return cities_to_search(json.loads(config)["filters"])
    return []


def review(conn, directory, body):
    """Decide each watch's effect and bind the review to every row it depends on."""
    current, choice, items, versions, additions = selection.review(conn, directory, body)
    if not set(choice["kinds"]) <= set(DirectoryKind.__args__):
        raise DomainError(
            409,
            "directory_conflict",
            "This release no longer supports a saved provider. Remove it and review again.",
        )
    watches = bindings(conn)
    previous, version = confirmation(conn)
    statuses = {row["key"]: row["status"] for row in items}
    targets = {
        _hold_key(item.identity): statuses[item.key]
        for item in directory.items
        if item.key in statuses
    }
    scope = ConfirmedScope(
        revision=directory.revision,
        selection_version=current["version"] + (choice != current["selection"]),
        kinds=choice["kinds"],
        circles=choice.get("circles", []),
        place_revision=places.REVISION if choice.get("circles") else None,
        country=choice["country"],
        other_countries=choice.get("other_countries", {}),
        cities=choice["cities"],
        excluded_keys=choice["excluded_keys"],
    )
    for item in directory.items:
        if item.kind == "career_ops" and statuses.get(item.key) == "proposed":
            scope.map_search = _map_search(conn, item, scope, review=True)
    available = {item.kind for item in directory.items if item.selected(scope.places)}
    if previous:
        available.update(previous.omitted)
    scope.omitted = sorted(available - set(scope.kinds))
    # Confirming releases proposed destinations from any hold and leaves all others off.
    held = {target for target, status in targets.items() if status != "proposed"}
    effects = _effects(directory, scope, held, watches)
    entries = {item.key: item for item in directory.items}
    for row in items:
        watch = watches.get(row["key"])
        effect, fields = effects.get(row["key"], ("none", {}))
        row["effect"] = effect
        row["watch"] = _watch(watch) if watch else None
        if effect not in ("start", "change"):
            continue
        if cities := _city_searches(entries[row["key"]].kind, fields["config"]):
            row["city_searches"] = cities
    stopping = [
        _watch(watches[key])
        for key, (effect, _) in effects.items()
        if effect == "stop" and key not in statuses
    ]
    reviewed = current | {"selection": choice, "items": items, "stopping": stopping}
    if scope.circles and effects:
        filters = {
            watches[key]["id"]: entries[key].collection_filters(
                json.loads(fields["config"])["filters"]
            )
            if effect == "change"
            else None
            for key, (effect, fields) in effects.items()
            if effect != "start"
        }
        if filters:
            reviewed["lost"] = lost_places(conn, filters)
    if scope.map_search:
        reviewed["map_search"] = scope.map_search.model_dump()
    holds = conn.execute(
        "SELECT key,version FROM settings WHERE key IN (SELECT value FROM json_each(?))",
        (encode(list(targets)),),
    )
    epoch = conn.execute("SELECT data FROM settings WHERE key=?", (REVIEW_EPOCH,)).fetchone()
    proof = {
        "expected_confirmation_version": version,
        "review_digest": fingerprint(
            {
                "review": reviewed,
                "place_revision": scope.place_revision,
                "versions": versions,
                "holds": dict(holds),
                "confirmation": version,
                "epoch": epoch[0] if epoch else None,
            }
        ),
    }
    return reviewed, proof, current, additions, watches, scope, effects


def confirm(service, conn, directory, body, expected_confirmation_version, review_digest):
    """Revalidate the reviewed choices and commit the first checks with the grant."""
    recovery = conn.execute("SELECT data FROM settings WHERE key='recovery'").fetchone()
    if recovery and json.loads(recovery[0])["cause"] not in COLLECTING:
        raise DomainError(
            409,
            "recovery_required",
            "The owner must check the data and choose to go on with it before confirming these sources.",
        )
    reviewed, proof, current, additions, watches, scope, effects = review(conn, directory, body)
    if (
        type(expected_confirmation_version) is not int
        or expected_confirmation_version != proof["expected_confirmation_version"]
        or review_digest != proof["review_digest"]
        # An older dashboard cannot show these words and must not approve them.
        or (
            scope.map_search
            and scope.map_search.searches
            and getattr(body, "map_search", None) != scope.map_search
        )
    ):
        conflict("The reviewed sources changed. Look over your choice again.")
    selection.reserve(conn, additions)
    selection.save(conn, current, reviewed["selection"])
    previous, version = confirmation(conn)
    _, entries = service._directory
    manual, proposed = [], []
    for row in reviewed["items"]:
        identity = entries[row["key"]].identity
        if row["manual_sources"]:
            manual.append(identity)
        elif row["status"] == "proposed":
            proposed.append(_hold_key(identity))
    held = _hold_boards(conn, manual)
    # Omitted destinations keep their holds, including across a restore.
    released = conn.execute(
        "DELETE FROM settings WHERE key IN (SELECT value FROM json_each(?))",
        (encode(proposed),),
    ).rowcount
    if previous != scope or held or released:
        write_confirmation(conn, scope, version)
    _apply(service, conn, effects, watches)
    return state(conn, directory)


def _change(conn, row, **fields):
    """Replace a watch's settings and cancel its superseded checks atomically."""
    changed = [name for name, value in fields.items() if row[name] != value]
    if not changed:
        return False
    source_id, stamp = row["id"], now()
    conn.execute(
        "UPDATE tasks SET state='cancelled',error=NULL,lease_owner=NULL,lease_until=NULL,"
        "updated_at=? WHERE run_id IN (SELECT id FROM collection_runs WHERE source_id=?) "
        "AND state IN ('queued','running')",
        (stamp, source_id),
    )
    conn.execute(
        "UPDATE sources SET "
        + ",".join(name + "=?" for name in changed)
        + ",version=version+1,updated_at=? WHERE id=?",
        (*(fields[name] for name in changed), stamp, source_id),
    )
    conn.execute(
        "UPDATE settings SET version=version+1,updated_at=? WHERE key=?", (stamp, WATCH + source_id)
    )
    if "config" in changed:
        before = json.loads(row["config"]).get("filters", {})
        after = json.loads(fields["config"]).get("filters", {})
        if before.get("circles") != after.get("circles"):
            refresh_place_matches(conn, source_id=source_id)
    events.record(
        conn,
        "source_updated",
        ("source", source_id),
        {"version": row["version"] + 1, "fields": changed},
    )
    return True


def _held(conn):
    """List the destinations that a manual watch still suppresses."""
    rows = conn.execute("SELECT key FROM settings WHERE key GLOB ?", (MANUAL_HOLD + "*",))
    return {row[0] for row in rows}


def _settings(item, scope):
    """Build the source columns that a confirmed watch takes from the release."""
    resolved = item.resolve(scope.places, scope.circles)
    if item.kind == "workday" and not resolved["config"]["facets"]:
        return {"enabled": 0}
    if item.kind == "career_ops" and scope.map_search:
        resolved["config"]["map_search"] = scope.map_search.model_dump()
    return {
        "enabled": 1,
        "name": item.name,
        "config": encode(resolved["config"]),
        "schedule": encode(item.schedule.model_dump()),
    }


def _wanted(directory, scope, held):
    """The sources by key that the owner confirmed and does not follow by hand."""
    excluded = set(scope.excluded_keys)
    return {
        item.key: item
        for item in directory.items
        if scope.covers(item) and item.key not in excluded and _hold_key(item.identity) not in held
    }


def _effects(directory, scope, held, watches):
    """Map each directory key whose watch must change to its effect and new settings.

    The review shows these effects and the confirmation carries out the same ones.
    """
    wanted = _wanted(directory, scope, held)
    effects = {
        key: ("stop", {"enabled": 0})
        for key, row in watches.items()
        if key not in wanted and row["enabled"]
    }
    for key, item in wanted.items():
        row, settings = watches.get(key), _settings(item, scope)
        if not settings["enabled"]:
            if row and row["enabled"]:
                effects[key] = "stop", settings
        elif row is None or not row["enabled"]:
            effects[key] = "start", settings
        elif any(row[name] != value for name, value in settings.items()):
            effects[key] = "change", settings
    return effects


def _apply(service, conn, effects, watches):
    """Carry out the decided effects, queueing a check for each watch that starts or changes."""
    _, entries = service._directory
    for key, (effect, settings) in effects.items():
        row, stamp = watches.get(key), now()
        if row is None:
            item = entries[key]
            resolved = {"kind": item.kind, "config": json.loads(settings["config"])}
            schedule = item.schedule.model_dump()
            source_id = MANAGED_PREFIX + key + "_" + new_id()
            service._insert_source(conn, source_id, item.name, resolved, True, schedule, stamp)
            binding = Destination(kind=item.kind, board=item.identity[1])
            conn.execute(
                "INSERT INTO settings(key,data,updated_at) VALUES(?,?,?)",
                (WATCH + source_id, binding.model_dump_json(), stamp),
            )
        else:
            source_id = row["id"]
            _change(conn, row, **settings)
            if effect == "stop":
                continue
        source = conn.execute("SELECT * FROM sources WHERE id=?", (source_id,)).fetchone()
        service._queue_run(conn, decode_record(source, ("config", "schedule")), {}, False, stamp)


def narrow(service, conn, directory, saved):
    """Intersect every saved edit with remaining authority, never undoing a withdrawal."""
    scope, version = confirmation(conn)
    if scope is None:
        return
    choice = saved["selection"]
    scope.selection_version = saved["version"]
    scope.omitted = sorted(set(scope.omitted) | (set(scope.kinds) - set(choice["kinds"])))
    scope.kinds = sorted(set(scope.kinds).intersection(choice["kinds"]))
    scope.excluded_keys = sorted(set(scope.excluded_keys).union(choice["excluded_keys"]))
    proposed = selection.SourceSelection.model_validate(choice)
    if scope.circles != proposed.circles:
        # A different centre, or any wider radius, needs a fresh review.
        allowed = {c.id: c.km for c in scope.circles}
        if not proposed.circles or any(c.km > allowed.get(c.id, -1) for c in proposed.circles):
            scope.kinds = []
        else:
            if allowed.keys() != {c.id for c in proposed.circles}:
                scope.map_search = None
            scope.circles = proposed.circles
    requested = proposed.places
    remaining = {}
    for code, cities in scope.places.items():
        if code in requested:
            wanted = requested[code]
            if cities is None:
                remaining[code] = wanted
            elif wanted is None:
                remaining[code] = cities
            else:
                remaining[code] = sorted(set(cities).intersection(wanted))
    if (
        (not scope.circles and remaining != scope.places)
        or "career_ops" not in scope.kinds
        or "career-ops" in scope.excluded_keys
    ):
        scope.map_search = None
    if remaining:
        scope.country = next(iter(remaining))
        scope.cities = remaining.pop(scope.country)
        scope.other_countries = remaining
    else:
        scope.kinds = []
    watches = bindings(conn)
    write_confirmation(conn, scope, version)
    effects = _effects(directory, scope, _held(conn), watches)
    _apply(
        service, conn, {key: pair for key, pair in effects.items() if pair[0] != "start"}, watches
    )


def manual_overlap(conn, directory, kind, current=None, previous=None):
    """Suppress both ends of a manual move, even before a new release's first tick."""
    if kind not in DirectoryKind.__args__:
        return

    def identity(config):
        """Match every filter on the same board, including case variants."""
        if config is None:
            return None
        if kind == "arbeitnow":
            return kind, None
        board = config.get("board")
        if not isinstance(board, str):
            return None
        try:
            if kind in ("personio", "greenhouse", "successfactors"):
                board = board.lower()
            destination = Destination(
                kind=kind, board=destination_board(kind, board, config.get("region"))
            )
            return board_identity(kind, destination.board)
        except ValueError:
            # Manual watches allow labels that cannot occur in a reviewed directory.
            return None

    old = identity(previous)
    pending = {old, identity(current)} - {None}
    if old and conn.execute("SELECT 1 FROM settings WHERE key=?", (_hold_key(old),)).fetchone():
        pending.discard(old)
    if not pending:
        return
    # Even before approval or release, a new manual watch invalidates earlier
    # reviews of this destination. Its hold outlives removal and revocation.
    stamp = now()
    conn.executemany(SET_SETTING, ((_hold_key(item), "true", stamp) for item in pending))
    scope, version = confirmation(conn)
    if scope is None or kind not in scope.kinds:
        return
    by_key, destinations = selection.saved_destinations(conn)
    entries = {
        item.identity: item
        for item in directory.items
        if item.identity in pending and scope.covers(item)
    }
    additions = {}
    disabled = False
    for destination in pending:
        key = destinations.get(destination)
        if key is not None:
            row = bindings(conn, key).get(key)
            if row and _change(conn, row, enabled=0):
                disabled = True
            continue
        # A reused key still belongs to the original board. Keep the new
        # destination suppressed until it has a key that can be reserved.
        item = entries.get(destination)
        if item and item.key not in by_key:
            additions[item.key] = selection.Reservation(
                kind=kind, board=destination[1], revision=directory.revision
            )
    selection.reserve(conn, additions)
    if disabled:
        write_confirmation(conn, scope, version)


def _initial(conn, directory, current, *, starting):
    """Prepare a first selection only for known places, never after a restore."""
    if conn.execute("SELECT 1 FROM settings WHERE key=?", (REVIEW_EPOCH,)).fetchone():
        return None
    saved = current["selection"]
    area = selection.SourceSelection.model_validate(saved) if saved else _area(conn, directory)
    if not area:
        return None
    if saved and area.circles:
        area = selection.nearby(directory, area.circles, saved)
    available = {item.kind for item in directory.items if item.selected(area.places)}
    if not available:
        return None
    kinds = set(saved["kinds"]) if saved else available
    scope = ConfirmedScope(
        **area.model_dump(exclude={"kinds", "excluded_keys"}),
        revision=directory.revision,
        selection_version=current["version"] or 1,
        place_revision=places.REVISION if area.circles else None,
        kinds=sorted(kinds & available),
        omitted=sorted(available - kinds),
        excluded_keys=saved["excluded_keys"] if saved else [],
    )
    if "career_ops" in scope.kinds and not _agent_wishes(conn):
        for item in directory.items:
            if item.kind == "career_ops" and item.key not in scope.excluded_keys:
                scope.map_search = _map_search(conn, item, scope, review=starting)
    return scope


def _start_searches(sources):
    """Read the outgoing words from the same configurations that collection will use."""
    searches = []
    for kind, config in sources:
        if kind == "career_ops":
            plan = json.loads(config)["map_search"]
            searches.extend(word["query"] for word in plan["searches"])
        else:
            searches.extend(_city_searches(kind, config))
    return list(dict.fromkeys(searches))


def first_list(conn, directory):
    """Bind Start to the outgoing words and any boards it will add."""
    if conn.execute("SELECT 1 FROM settings WHERE key=?", (CONFIRMATION,)).fetchone():
        # Confirmed boards already appear by name with their schedules.
        rows = conn.execute(
            "SELECT kind,config FROM sources WHERE enabled=1 AND id GLOB ? ORDER BY rowid",
            (MANAGED_PREFIX + "*",),
        )
        searches = _start_searches(rows)
        if not searches:
            return None
        return StartList(names=[], searches=searches, digest=fingerprint({"searches": searches}))
    scope = _initial(conn, directory, selection.read(conn, directory), starting=True)
    if not scope:
        return None
    manual = selection.manual_sources(conn, scope.kinds)
    held = _held(conn) | {_hold_key(identity) for identity in manual}
    effects = _effects(directory, scope, held, {})
    if not effects:
        return None
    return StartList(
        names=[fields["name"] for _, fields in effects.values()],
        searches=_start_searches(
            (item.kind, effects[item.key][1]["config"])
            for item in directory.items
            if item.key in effects
        ),
        digest=fingerprint(effects),
    )


def reconcile(service, conn, directory, *, starting=False):
    """Apply new releases in the owner's places without lifting any pause."""
    from .runs import BEFORE_START

    if service.workspace.demo:
        return
    try:
        scope, version = confirmation(conn)
        if scope is None:
            if version or not starting and conn.execute(BEFORE_START).fetchone():
                return
            if not conn.execute("SELECT 1 FROM settings WHERE key='auth'").fetchone():
                return
            current = selection.read(conn, directory)
            scope = _initial(conn, directory, current, starting=starting)
            if scope is None:
                return
        else:
            if starting or (
                scope.revision == directory.revision
                and (not scope.circles or scope.place_revision == places.REVISION)
            ):
                return
            current = selection.read(conn, directory)
            if scope.selection_version != current["version"]:
                return
        watches = bindings(conn)
    except DomainError:
        # Managed claims check their own evidence. Leave unrelated manual work available.
        if starting:
            raise
        return
    choice = current["selection"]
    if version and scope.circles:
        try:
            area = selection.nearby(directory, scope.circles, choice)
        except DomainError:
            return
        scope.cities, scope.other_countries = area.cities, area.other_countries
        scope.country = area.country
        if scope.place_revision != places.REVISION:
            scope.place_revision = places.REVISION
            for row in watches.values():
                refresh_place_matches(conn, source_id=row["id"])
    if version and scope.kinds:
        for item in directory.items:
            if (
                item.kind in scope.kinds
                or item.kind in scope.omitted
                or not item.selected(scope.places)
            ):
                continue
            scope.kinds.append(item.kind)
            if item.kind == "career_ops" and item.key not in scope.excluded_keys:
                scope.map_search = _map_search(conn, item, scope, review=False)
    scope.kinds.sort()
    chosen = [item for item in directory.items if scope.covers(item)]
    scope.revision = directory.revision
    if not version:
        choice = selection.SourceSelection.model_validate(scope, from_attributes=True).model_dump()
    else:
        choice = choice | {"kinds": sorted(set(choice["kinds"]) | set(scope.kinds))}
        if scope.circles and choice.get("circles") == area.model_dump()["circles"]:
            choice = area.model_dump() | {
                "kinds": choice["kinds"],
                "excluded_keys": choice["excluded_keys"],
            }
    try:
        additions = selection.new_reservations(
            conn, directory, current["selection"], choice, chosen
        )
    except DomainError:
        if starting:
            raise
        for row in watches.values():
            _change(conn, row, enabled=0)
        if version:
            write_confirmation(conn, scope, version)
        return
    scope.selection_version = selection.save(conn, current, choice)["version"]
    overlaps = selection.manual_sources(conn, scope.kinds)
    _hold_boards(conn, (item.identity for item in chosen if item.identity in overlaps))
    selection.reserve(conn, additions)
    effects = _effects(directory, scope, _held(conn), watches)
    scope.added = 0 if starting else sum(effect == "start" for effect, _ in effects.values())
    write_confirmation(conn, scope, version)
    _apply(service, conn, effects, watches)


def authorized_source(service, conn, source_id):
    """Match the current release, scope, reservation, binding and canonical source."""
    directory, entries = service._directory
    key = source_id.removeprefix(MANAGED_PREFIX).partition("_")[0]
    item = entries.get(key)
    scope, _ = confirmation(conn)
    if (
        item is None
        or scope is None
        or (scope.circles and scope.place_revision != places.REVISION)
        or scope.revision != directory.revision
        or not scope.covers(item)
        or key in scope.excluded_keys
        or not conn.execute(
            "SELECT 1 FROM settings WHERE key=? AND version=? "
            "AND NOT EXISTS (SELECT 1 FROM settings WHERE key=?)",
            (selection.KEY, scope.selection_version, _hold_key(item.identity)),
        ).fetchone()
    ):
        raise invalid_watch()
    row = bindings(conn, key).get(key)
    if (
        not row
        or not row["enabled"]
        or row["id"] != source_id
        or row["kind"] != item.kind
        or any(row[name] != value for name, value in _settings(item, scope).items())
    ):
        raise invalid_watch()
    return row


def verify_task(service, conn, task, lease=None, *, card=None):
    """Verify the persisted task and frozen run at claim and each later boundary."""
    from .runs import BEFORE_START
    from .tasks import live_lease

    row = conn.execute(
        "SELECT t.id,t.kind,t.source_id,t.job_id,t.payload,t.run_id,t.dedupe_key,"
        "json_type(t.result) AS result_type,r.source_id AS run_source,"
        "r.source_version,r.source_snapshot,json_extract(r.source_snapshot,'$.id') AS frozen_source,"
        "r.overrides,r.planned_at,r.source_name FROM tasks t LEFT JOIN collection_runs r ON r.id=t.run_id "
        "WHERE t.id=?",
        (task["id"],),
    ).fetchone()
    if not row:
        raise invalid_watch()
    source_id = row["source_id"]
    if lease is not None and (task["run_id"] != row["run_id"] or task["source_id"] != source_id):
        raise invalid_watch()
    if not (
        is_managed(source_id)
        or is_managed(row["run_source"])
        or is_managed(row["frozen_source"])
        or (row["dedupe_key"] or "").startswith("collect:" + MANAGED_PREFIX)
    ):
        return None
    if not is_managed(source_id):
        raise invalid_watch()
    source = authorized_source(service, conn, source_id)
    provider = source["kind"]
    frozen = decode_record(source, ("config", "schedule"))
    expected = service._run_snapshot(frozen)
    latest = conn.execute(
        "SELECT id FROM collection_runs WHERE source_id=? ORDER BY created_at DESC,rowid DESC LIMIT 1",
        (source_id,),
    ).fetchone()
    try:
        payload = json.loads(row["payload"], object_pairs_hook=selection.unique_fields)
    except ValueError, RecursionError:
        raise invalid_watch() from None
    required = {
        "provider": provider,
        "run_id": row["run_id"],
        "manual": False,
        "source_version": source["version"],
    }
    if (
        row["kind"] != "collect"
        or row["job_id"] is not None
        or row["result_type"] != "object"
        or row["run_source"] != source_id
        or row["source_name"] != source["name"]
        or row["source_version"] != source["version"]
        or row["source_snapshot"] != encode(expected)
        or row["overrides"] != "{}"
        or not row["planned_at"]
        or latest is None
        or latest[0] != row["run_id"]
        or row["dedupe_key"] != f"collect:{source_id}:{provider}:{row['id']}"
        or not isinstance(payload, dict)
        or not isinstance(payload.get("checkpoint", {}), dict)
        or not isinstance(payload.get("observed_identities", []), list)
        or any(not isinstance(value, str) for value in payload.get("observed_identities", []))
        or set(payload) - required.keys() - {"checkpoint", "observed_identities"}
        or encode({key: payload.get(key) for key in required}) != encode(required)
    ):
        raise invalid_watch()
    if lease is not None and (
        row["id"] != lease[0]
        or not live_lease(conn, lease, source_id)
        or task["kind"] != row["kind"]
        or not isinstance(task["payload"], dict)
        or encode({key: task["payload"].get(key) for key in required}) != encode(required)
    ):
        raise invalid_watch()
    if provider == "career_ops" and conn.execute(BEFORE_START).fetchone():
        raise ProviderDeferred(provider, "collection_paused")
    if card is not None:
        require_owner("read employers from the career-ops Map")
        saved = payload.get("checkpoint", {})
        if (
            provider != "career_ops"
            or pending_card(saved) != card
            or saved.get("cards") != task["payload"]["checkpoint"]["cards"]
            or saved.get("pending_details") != task["payload"]["checkpoint"]["pending_details"]
        ):
            raise invalid_watch()
        site = card["source"]["ats"]
        if not conn.execute(
            "SELECT 1 FROM providers WHERE id=? AND json_extract(policy,'$.enabled')=1", (site,)
        ).fetchone():
            raise ProviderDeferred(site, "provider_paused")
    reason = service.providers.hold(collection=True, connection=conn)
    if (
        not reason
        and conn.execute(
            "SELECT 1 FROM settings WHERE key='collection' AND json_extract(data,'$.enabled')=0"
        ).fetchone()
    ):
        reason = "collection_paused"
    if (
        not reason
        and not conn.execute(
            "SELECT 1 FROM providers WHERE id=? AND json_extract(policy,'$.enabled')=1", (provider,)
        ).fetchone()
    ):
        reason = "provider_paused"
    if reason:
        raise ProviderDeferred(provider, reason)
    return expected


def require_destination(source, method, url, *, card=None, body=None):
    """Allow only the released adapter requests for this exact destination."""
    kind, config = source["kind"], source["config"]
    board = config.get("board")
    if kind == "workday":
        api = workday_api(board)
        if method == "POST" and url == api + "/jobs" and isinstance(body, dict):
            offset = body.get("offset")
            facets = config.get("facets")
            if (
                facets
                and type(offset) is int
                and type(body.get("limit")) is int
                and 0 <= offset < config.get("max_candidates", 2000)
                and offset % 20 == 0
                and body
                == {"appliedFacets": facets, "limit": 20, "offset": offset, "searchText": ""}
            ):
                return
        allowed = url == f"https://{board.partition('/')[0]}/robots.txt"
        detail = url.removeprefix(api)
        if url.startswith(api) and re.fullmatch(r"/job/(?:[^/?#\\\s]+/)*[^/?#\\\s]+", detail):
            try:
                parts = (unquote(part, errors="strict") for part in detail.split("/")[2:])
                allowed = all(
                    part not in (".", "..") and not re.search(r"[/%?#\\\x00-\x1f\x7f]", part)
                    for part in parts
                )
            except UnicodeDecodeError:
                allowed = False
    elif kind == "career_ops":
        if card is None:
            if method == "POST" and url == MAP_URL:
                return
            allowed = False
        else:
            from ..fetching import map_target

            target = map_target(card)
            allowed = target and (
                url == target
                or (
                    card["source"]["ats"] == "softgarden"
                    and url == f"https://{card['source']['board']}.softgarden.io/robots.txt"
                )
            )
    elif kind == "arbeitnow":
        suffix = "&visa_sponsorship=true" if config["visa_sponsorship"] else ""
        allowed = any(
            url == f"{API}?page={page}{suffix}" for page in range(1, config["max_pages"] + 1)
        )
    elif kind in ("lever", "ashby"):
        allowed = url == inline_url(kind, config)
    elif kind == "workable":
        allowed = url == workable_url(board)
    elif kind == "avature":
        from ..collectors import avature

        allowed = (
            url == f"https://{board.partition('/')[0]}/robots.txt"
            or avature.job_number(board, url)
            or any(
                avature.page_offset(board, city, url) is not None
                for city in avature.cities_to_search(config.get("filters") or {})
            )
        )
    elif kind in ("suxess", "typo3"):
        from ..collectors.career_sitemap import allowed as sitemap_request

        allowed = sitemap_request(config, url)
    elif kind == "radancy":
        from ..collectors.radancy import allowed as radancy_request

        allowed = radancy_request(config, url)
    elif kind == "phenom":
        from ..collectors.phenom import allowed as phenom_request

        allowed = phenom_request(config, url)
    elif kind in LISTINGS:
        allowed = url in (
            f"https://{board.partition('/')[0]}/robots.txt",
            f"https://{board}{LISTINGS[kind]}",
        )
    elif kind == "softgarden" and board.endswith(".career.softgarden.de"):
        allowed = url in (f"https://{board}/robots.txt", f"https://{board}/jobs.feed.json")
    elif kind == "softgarden":
        from ..collectors.softgarden import job_number

        base = f"https://{board}.softgarden.io"
        allowed = url in (base + "/robots.txt", base + "/de/vacancies") or job_number(base, url)
    elif kind == "personio":
        base = f"https://{board}.jobs.personio.de"
        allowed = url in (base + "/xml", base + "/robots.txt", base + PERSONIO_ENGLISH_PATH)
    else:
        base = f"https://boards-api.greenhouse.io/v1/boards/{board}/"
        allowed = kind == "greenhouse" and (
            url in (base + "jobs?content=true", base + "jobs", base + "offices")
            or re.fullmatch(re.escape(base) + r"jobs/[0-9]+", url)
        )
    if method != "GET" or body is not None or not allowed:
        raise DomainError(
            409, "managed_destination", "This request does not belong to the reviewed source."
        )
