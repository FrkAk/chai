"""One owner decision about one proposed Profile change, with its own comparison and Undo."""

import json
from collections import defaultdict

from pydantic import ValidationError

from ..access import GENERATION, check_owner
from ..common import encode, get_row, new_id, now
from ..errors import DomainError, conflict, invalid, missing
from ..store import chats, events
from ..store.idempotency import fingerprint
from .entries import edit_entry
from .models import CareerDates, CareerReview, EntryCreate, EntryKind, EntryUpdate, HighlightCreate
from .outgoing import private_words
from .preferences import PreferencesService, PreferencesUpdate, _section_row
from .profile_changes import Item
from .profile_chat import Target, follow_replacements, resolve, shared_replies


class Choice(Item):
    """The owner can edit the words, choose an entry kind and settle an ambiguous destination."""

    # Earlier stored proposals have no heading.
    heading: str | None = None
    entry_kind: EntryKind | None = None
    destination: str | None = None


def _refuse(message):
    """A missing choice never changes the profile."""
    raise DomainError(422, "profile_change", message)


def _pending(ws, conn, request, message_id, index, undo=False, *, kind="change"):
    """Restore cancels outstanding decisions, even if the same message id returns."""
    check_owner(ws, conn, request, "change the profile")
    row = chats.snapshot(conn, None, message_id)
    parts = json.loads(row["parts"])
    changes = [part for part in parts if part["kind"] == kind]
    if row["state"] != "complete" or not 0 <= index < len(changes):
        missing("Change")
    change = changes[index]
    generation = conn.execute(f"SELECT {GENERATION}").fetchone()[0]
    if parts[0].get("generation") != generation or change.get("status") != (
        "saved" if undo else None
    ):
        conflict()
    return parts, change


def _state(conn, entries, sections):
    """Include child facts and files. Either can change without advancing an entry's version."""
    parents, wishes = {}, {}
    rows = (get_row(conn, "knowledge", key, "Entry") for key in entries)
    for row in sorted(rows, key=lambda r: (r["position"], r["created_at"], r["id"])):
        key = row["id"]
        fields = ("kind", "title", "organization", "narrative", "visibility", "verified", "version")
        parent = {k: row[k] for k in fields}
        metadata = json.loads(row["metadata"])
        # A missing key, null and a structured location are different values for Undo.
        location = {"location": metadata["location"]} if "location" in metadata else {}
        parent.update(
            dates=json.loads(row["dates"]) if row["dates"] else None,
            location=location,
            place=location.get("location") if isinstance(location.get("location"), str) else None,
            skills=json.loads(row["skills"]),
            facts={
                r["id"]: dict(r)
                for r in conn.execute(
                    "SELECT id,version,text,visibility,approved,always_include FROM claims WHERE knowledge_id=?",
                    (key,),
                )
            },
            files={
                r["id"]: r["name"]
                for r in conn.execute("SELECT id,name FROM files WHERE knowledge_id=?", (key,))
            },
        )
        parents[key] = parent
    for name in sections:
        row = _section_row(conn, name)
        wishes[name] = {"items": json.loads(row["items"]), "version": row["version"]}
    return {"entries": parents, "sections": wishes}


def _skill_groups(conn, before, old, into):
    """Compare the lists exactly as they will be saved, including any existing members."""
    items = [item for item in into if item["kind"] == "skill"]
    sources = [t for t in old if t.kind == "skill"]
    entries = before["entries"]
    # An unheaded correction on a job or a standalone skill keeps its original place.
    if not items or (
        not any(item["heading"] for item in items)
        and (
            any(entries[t.id]["kind"] != "skill" for t in sources)
            or len(items) <= sum(t.index is None for t in sources)
        )
    ):
        return []
    titles = {}
    for key, title in conn.execute(
        "SELECT id,title FROM knowledge WHERE kind='skill' AND verified AND visibility='visible' "
        "AND json_array_length(skills)>0 ORDER BY position,created_at,id"
    ):
        titles.setdefault(title.casefold(), (key, title))
    groups = {}
    for item in items:
        heading = (item["heading"] or "Skills").strip()
        name = heading.casefold()
        if name not in groups:
            key, title = titles.get(name, (None, heading))
            if key and key not in entries:
                entries.update(_state(conn, [key], [])["entries"])
            gone = {t.index for t in sources if t.id == key}
            words = entries[key]["skills"] if key else []
            groups[name] = {
                "heading": title,
                "destination": key,
                "skills": [w for i, w in enumerate(words) if i not in gone],
            }
        group = groups[name]
        item.update(heading=group["heading"], destination=group["destination"], options=[])
        group["skills"].append(item["text"])
    for group in groups.values():
        group["skills"] = EntryCreate(
            kind="skill", title=group["heading"], skills=group["skills"]
        ).skills
    return list(groups.values())


def _place(value):
    """Compare the same words the person sees, keeping the original parts for Undo."""
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        return ", ".join(filter(None, map(_place, value)))
    return "" if value is None else str(value)


def unchanged(conn, change):
    """Keep the original evidence when a replacement repeats every saved value."""
    if not change["from"] or len(change["from"]) != len(change["into"]):
        return False
    for label, item in zip(change["from"], change["into"], strict=True):
        target = Target(**change["targets"][label])
        if target.kind != item["kind"]:
            return False
        if target.kind == "fact":
            text = get_row(conn, "claims", target.id, "Fact")["text"]
        elif target.kind == "wish":
            text = json.loads(_section_row(conn, target.id)["items"])[target.index]["text"]
        else:
            row = get_row(conn, "knowledge", target.id, "Entry")
            text = row["title"]
            if target.kind == "entry":
                dates = json.loads(row["dates"] or "{}")
                if (
                    (item["organization"] or "") != row["organization"]
                    or (item["place"] or "") != _place(json.loads(row["metadata"]).get("location"))
                    or item["start"] != dates.get("start")
                    or item["end"] != dates.get("end")
                    or bool(item["ongoing"]) != dates.get("current", False)
                ):
                    return False
            elif target.kind == "language" and row["narrative"]:
                return False
            elif target.kind == "skill":
                if item["heading"] and (
                    target.index is None or item["heading"] != text or row["kind"] != "skill"
                ):
                    return False
                if target.index is not None:
                    text = json.loads(row["skills"])[target.index]
        if text != item["text"]:
            return False
    return True


def _comparison(conn, change, message_id, index, edits):
    """Use only the original targets. Bind the press to the exact old and edited values."""
    targets = {label: Target(**value) for label, value in change["targets"].items()}
    targets = resolve(conn, targets, refresh=True)
    old = [targets[key] for key in change["from"]]
    parents = {t.parent_id or t.id for t in targets.values() if t.kind != "wish"}
    sections = {t.id for t in old if t.kind == "wish"}
    choices = [Choice.model_validate(item) for item in (change["into"] if edits is None else edits)]
    if not old and not choices:
        _refuse("Choose something to save.")
    if not sections and any(c.kind == "wish" for c in choices):
        sections.add("looking_for")
    before = _state(conn, parents, sections)
    starred = any(
        before["entries"][t.parent_id]["facts"][t.id]["always_include"]
        for t in old
        if t.kind == "fact"
    )
    existing = [t.id for t in old if t.kind == "entry"]
    languages = [t.id for t in old if t.kind == "language"]
    standalone = [t.id for t in old if t.kind == "skill" and t.index is None]
    new = []
    private = private_words(conn)
    into = []
    for i, choice in enumerate(choices):
        try:
            choice.check(private)
        except ValueError:
            _refuse("Check the words, contact details and dates.")
        item = choice.model_dump()
        if choice.kind == "fact":
            item["always_include"] = starred
        if choice.kind == "entry":
            key = existing.pop(0) if existing else f"new:{i}"
            if key in parents:
                parent = before["entries"][key]
                if parent["kind"] == "skill" and any(i.kind == "skill" for i in [*old, *choices]):
                    _refuse("Change the heading and the skills separately.")
                item["entry_kind"] = parent["kind"]
                if item["place"] and parent["location"] and parent["place"] is None:
                    parent["place"] = _place(parent["location"]["location"]) or None
            new.append(key)
            item["destination"] = key
        elif choice.kind == "language":
            item["destination"] = languages.pop(0) if languages else None
        elif choice.kind == "skill" and standalone:
            item["destination"] = standalone.pop(0)
            item["options"] = [item["destination"]]
        into.append(item)
    groups = _skill_groups(conn, before, old, into)
    places = {
        "fact": {t.parent_id for t in old if t.kind == "fact"} or set(new),
        "skill": {t.id for t in old if t.kind == "skill" and t.index is not None},
        "wish": sections,
    }
    if existing and into and not new:
        _refuse("Keep the entry or hide it.")
    if change["where"]:
        places["fact"] = {targets[change["where"]].id}
    order = dict.fromkeys([*before["entries"], *new, *sorted(sections)])
    for item in into:
        options = places.get(item["kind"])
        if options is None or "options" in item:
            continue
        if not item["destination"] and len(options) == 1:
            item["destination"] = next(iter(options))
        if item["destination"] and item["destination"] not in options:
            _refuse("Choose a destination from this change.")
        item["options"] = [key for key in order if key in options]
    # Hiding a whole list also shows its facts and files in the comparison.
    # An empty visible list would make its heading a standalone skill.
    leaving = defaultdict(list)
    for label in change["from"]:
        target = targets[label]
        if target.kind == "skill" and target.index is not None:
            leaving[target.id].append(label)
    labels = change["from"].copy()
    for key, members in leaving.items():
        entry = before["entries"][key]
        if entry["kind"] != "skill" or len(members) != len(entry["skills"]):
            continue
        if any(i["kind"] == "skill" and i["destination"] == key for i in into):
            continue
        if key not in existing:
            targets[members.pop(0)] = Target("skill", key, entry["version"])
        for label in members:
            labels.remove(label)
    plan = {
        "before": before,
        "from": labels,
        "targets": {label: t._asdict() for label, t in targets.items()},
        "into": into,
        "skill_groups": groups,
        "message_id": message_id,
        "index": index,
    }
    return plan | {"digest": fingerprint(plan)}


def compare(ws, request, message_id, index, edits=None):
    """Show old and new, including everything an entry would hide, before each press."""
    with ws.db.connect() as conn:
        conn.execute("BEGIN")
        _, change = _pending(ws, conn, request, message_id, index)
        try:
            return _comparison(conn, change, message_id, index, edits)
        except ValidationError as error:
            raise invalid(error) from None


def _review(career, conn, kind, key, **values):
    """Use the ordinary review operation inside the decision transaction."""
    table = "claims" if kind == "highlight" else "knowledge"
    version = get_row(conn, table, key, "Fact")["version"]
    item = {"type": kind, "id": key, "expected_version": version, **values}
    career.review_facts(CareerReview(items=[item]), connection=conn)


def _edit(conn, key, fields):
    """Keep the original id, files, children and unrelated metadata."""
    row = get_row(conn, "knowledge", key, "Entry")
    if "location" in fields:
        metadata = json.loads(row["metadata"])
        metadata.pop("location", None)
        fields["metadata"] = metadata | fields.pop("location")
    edit_entry(conn, row, EntryUpdate(expected_version=row["version"], **fields))


def _create(career, conn, **fields):
    """One explicit save approves the new entry."""
    key = career._insert_entry(conn, EntryCreate(**fields), now())
    _review(career, conn, "entry", key, verified=True)
    return key


def _entry_fields(item):
    """Check that the two dates together make a period the profile can keep."""
    start, end, current = item["start"], item["end"], bool(item["ongoing"])
    dates = None
    if start or end or current:
        dates = CareerDates(
            kind="period" if end or current else "single", start=start, end=end, current=current
        )
    return {
        "title": item["text"],
        "organization": item["organization"] or "",
        "dates": dates,
    }


def _list(conn, kind, key, words):
    """Save a whole skill or wish list without bypassing normal limits or history."""
    if kind == "skill":
        if len({w.strip().casefold() for w in words}) != len(words):
            _refuse("Keep each skill only once.")
        _edit(conn, key, {"skills": words})
    else:
        row = _section_row(conn, key)
        value = PreferencesUpdate(expected_version=row["version"], items=words)
        PreferencesService._save_section(conn, row, [{"text": i.text} for i in value.items])


def _apply(career, conn, plan):
    """Keep replaced evidence for earlier papers and edit surviving entries in place."""
    old = [Target(**plan["targets"][label]) for label in plan["from"]]
    before = plan["before"]
    created, destinations = [], {}
    lists = defaultdict(list)
    removed = defaultdict(set)
    groups = plan["skill_groups"]
    for group in groups:
        if key := group["destination"]:
            _list(conn, "skill", key, group["skills"])
            destinations[key] = key
        else:
            created.append(
                _create(career, conn, kind="skill", title=group["heading"], skills=group["skills"])
            )
    facts = [t for t in old if t.kind == "fact"]
    replacements = [item for item in plan["into"] if item["kind"] == "fact"]
    position, metadata = None, {}
    if facts and replacements:
        first = get_row(conn, "claims", facts[0].id, "Fact")
        position = first["position"]
        if len(facts) == len(replacements) == 1:
            metadata = json.loads(first["metadata"])
    for target in old:
        if target.index is not None:
            # Grouping copies from a job. Only skills in another list move.
            if (
                target.kind == "skill"
                and groups
                and (target.id in destinations or before["entries"][target.id]["kind"] != "skill")
            ):
                continue
            removed[target.kind, target.id].add(target.index)
    standalone = {t.id for t in old if t.kind == "skill" and t.index is None}
    for item in plan["into"]:
        key = item["destination"]
        if item["kind"] == "skill" and not groups and key in standalone:
            _edit(conn, key, {"title": item["text"]})
            destinations[key] = key
        if item["kind"] == "language" and key:
            _edit(conn, key, {"title": item["text"], "narrative": ""})
            destinations[key] = key
        if item["kind"] != "entry":
            continue
        fields = _entry_fields(item)
        location = {"location": item["place"]} if item["place"] else {}
        if key in before["entries"]:
            if (item["place"] or None) != (before["entries"][key]["place"] or None):
                fields["location"] = location
            _edit(conn, key, fields)
            destinations[key] = key
        else:
            if not item["entry_kind"]:
                _refuse("Choose the kind of entry before saving.")
            new = _create(
                career,
                conn,
                kind=item["entry_kind"],
                metadata=location,
                **fields,
            )
            destinations[key] = new
            created.append(new)
    for target in old:
        if target.index is None and target.id not in destinations:
            kind = "highlight" if target.kind == "fact" else "entry"
            _review(career, conn, kind, target.id, visibility="hidden")
    for item in plan["into"]:
        kind, text, dest = item["kind"], item["text"], item["destination"]
        if (
            kind == "entry"
            or (kind == "language" and dest)
            or (kind == "skill" and (groups or dest in standalone))
        ):
            continue
        if item.get("options") and not dest:
            _refuse("Choose where to keep this change.")
        if kind == "fact":
            parent = destinations.get(dest, dest)
            row = parent and get_row(conn, "knowledge", parent, "Entry")
            if not row or row["visibility"] != "visible" or row["kind"] in ("skill", "language"):
                _refuse("Choose an entry for the fact.")
            value = HighlightCreate(
                career_id=parent,
                text=text,
                approved=True,
                always_include=item["always_include"],
                position=position,
                metadata=metadata,
            )
            career._insert_highlight(conn, value, new_id(), now())
        elif kind == "language":
            created.append(_create(career, conn, kind=kind, title=text))
        else:
            lists[kind, dest].append(text if kind == "skill" else {"text": text})
    for kind, key in removed.keys() | lists.keys():
        words = (
            before["entries"][key]["skills"]
            if kind == "skill"
            else before["sections"][key]["items"]
        )
        gone = removed[kind, key]
        at = min(gone, default=len(words))
        _list(
            conn,
            kind,
            key,
            words[:at]
            + lists[kind, key]
            + [w for i, w in enumerate(words) if i >= at and i not in gone],
        )
    return created


def _record(conn, message_id, index, parts, status, replies=None):
    """Log the decision without logging its words."""
    conn.execute("UPDATE chat_messages SET parts=? WHERE id=?", (encode(parts), message_id))
    if replies is not None:
        follow_replacements(conn, *replies)
    chats.advance_profile(conn)
    events.record(
        conn,
        "profile_change_" + status,
        ("profile", "profile"),
        {"message_id": message_id, "index": index},
    )


def save(ws, request, message_id, index, digest, edits=None):
    """Compare again under the write lock and consume this decision exactly once."""
    with ws.db.transaction() as conn:
        parts, change = _pending(ws, conn, request, message_id, index)
        try:
            plan = _comparison(conn, change, message_id, index, edits)
            if plan["digest"] != digest:
                conflict(details={"comparison": plan})
            replies = shared_replies(ws, conn)
            created = _apply(ws.career, conn, plan)
        except ValidationError as error:
            raise invalid(error) from None
        before = plan["before"]
        after = _state(conn, [*before["entries"], *created], before["sections"])
        change.update(
            status="saved",
            before=before,
            targets=plan["targets"],
            created=created,
            after=fingerprint(after),
            into=plan["into"],
        )
        _record(conn, message_id, index, parts, "saved", replies)
    return {"saved": True}


def undo(ws, request, message_id, index):
    """Reverse only the exact saved state. New records stay linked to any papers."""
    with ws.db.transaction() as conn:
        parts, change = _pending(ws, conn, request, message_id, index, undo=True)
        before, created = change["before"], change["created"]
        after = _state(conn, [*before["entries"], *created], before["sections"])
        if fingerprint(after) != change["after"]:
            conflict()
        replies = shared_replies(ws, conn)
        for key in created:
            _review(ws.career, conn, "entry", key, visibility="hidden")
        for key, entry in before["entries"].items():
            current = after["entries"][key]
            if entry["visibility"] != current["visibility"]:
                _review(ws.career, conn, "entry", key, visibility=entry["visibility"])
            fields = {
                k: entry[k]
                for k in ("title", "organization", "dates", "location", "skills", "narrative")
                if entry[k] != current[k]
            }
            if fields:
                _edit(conn, key, fields)
            for fact, row in current["facts"].items():
                prior = entry["facts"].get(fact, {}).get("visibility", "hidden")
                if row["visibility"] != prior:
                    _review(ws.career, conn, "highlight", fact, visibility=prior)
        for key, section in before["sections"].items():
            _list(conn, "wish", key, section["items"])
        change["status"] = "undone"
        _record(conn, message_id, index, parts, "undone", replies)
    return {"undone": True}


def skip(ws, request, message_id, index):
    """Leave the profile as it is and close this one proposal."""
    with ws.db.transaction() as conn:
        parts, change = _pending(ws, conn, request, message_id, index)
        change["status"] = "skipped"
        _record(conn, message_id, index, parts, "skipped")
    return {"skipped": True}
