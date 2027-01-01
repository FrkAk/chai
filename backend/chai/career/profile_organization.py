"""One owner decision covering several entries."""

import json
from collections import defaultdict
from typing import Annotated, Literal

from pydantic import Field, StrictBool, ValidationError

from ..common import get_row, new_id, now
from ..errors import conflict, invalid
from ..models import Input
from ..store.idempotency import fingerprint
from .employers import one_line
from .models import (
    CareerDates,
    Employment,
    EntryKind,
    HighlightCreate,
    HighlightUpdate,
    Level,
    recency,
)
from .outgoing import chat_line
from .profile_changes import Quote
from .profile_chat import Target, resolve
from .profile_decisions import (
    _create,
    _edit,
    _list,
    _pending,
    _place,
    _record,
    _refuse,
    _review,
    _state,
)

Position = Annotated[int, Field(ge=0, le=1_000_000, strict=True)]


class EntryEdit(Input):
    """Omitted values stay as they are. A new label can receive facts and skills in this press."""

    ref: str = Field(max_length=64, pattern=r"^([ELS][1-9][0-9]*|new:[a-zA-Z0-9_-]+)$")
    kind: EntryKind | None = None
    title: str | None = Field(default=None, min_length=1, max_length=300)
    organization: str | None = Field(default=None, max_length=300)
    place: str | None = None
    dates: CareerDates | None = None
    narrative: str | None = Field(default=None, max_length=100_000)
    employment_kind: Employment | None = None
    job_level: Level | Literal["none"] | None = None
    separate: StrictBool | None = None
    job_id: str | None = None
    verified: StrictBool | None = None
    visibility: Literal["visible", "ask"] | None = None


class FactEdit(Input):
    """An existing fact moves in place, keeping its evidence and star."""

    source: str | None = None
    to: str
    text: str | None = Field(default=None, min_length=1, max_length=5000)
    position: Position | None = None
    proof: Quote | None = None
    always_include: StrictBool | None = None
    approved: StrictBool | None = None


class SkillEdit(Input):
    """A transfer names the exact source word, never an index supplied by the model."""

    source: str | None = None
    to: str
    text: str | None = Field(default=None, min_length=1, max_length=200)
    keep_source: StrictBool = False


class Proposal(Input):
    """One comparison, save and Undo, including any entries hidden by a join."""

    quotes: list[Quote]
    entries: list[EntryEdit] = Field(max_length=50)
    facts: list[FactEdit] = Field(max_length=200)
    skills: list[SkillEdit] = Field(max_length=200)
    hide: list[str] = Field(max_length=200)


def checked(raw, preview, private):
    """Bind the proposed changes only to labels in this exact preview."""
    periods = getattr(preview, "periods", None) or {}
    if isinstance(raw, dict) and isinstance(raw.get("entries"), list):
        entries = []
        for edit in raw["entries"]:
            if isinstance(edit, dict) and isinstance(edit.get("dates"), dict):
                saved = periods.get(edit.get("ref")) if isinstance(edit.get("ref"), str) else None
                if saved and saved["kind"] == edit["dates"].get("kind", saved["kind"]):
                    edit = edit | {"dates": saved | edit["dates"]}
            entries.append(edit)
        raw = raw | {"entries": entries}
    proposal = Proposal.model_validate(raw)
    for quote in proposal.quotes:
        if not quote.text.strip() or quote.text not in preview.messages.get(quote.message, ""):
            raise ValueError("Unknown quotation.")
    fresh, targets, changed = set(), {}, set()

    def bind(label, *kinds, write=False):
        """Refuse repeated writes and references to other kinds of record."""
        if label in fresh and "entry" in kinds:
            return
        target = preview.targets.get(label)
        if not target or target.kind not in kinds or (write and label in changed):
            raise ValueError("Invalid change label.")
        if target.kind == "skill" and (target.index is None) != ("entry" in kinds):
            raise ValueError("Choose a skill or an entry.")
        targets[label] = target._asdict()
        if write:
            changed.add(label)

    def words(value):
        """Apply the contact check used by the existing answer form."""
        if value is not None and chat_line(value, private) != one_line(value):
            raise ValueError("Check the words for contact details.")

    for entry in proposal.entries:
        if entry.ref.startswith("new:"):
            if not entry.kind or not entry.title or entry.ref in fresh:
                raise ValueError("Each new entry needs a unique label, kind and title.")
            fresh.add(entry.ref)
        else:
            bind(entry.ref, "entry", "language", "skill", write=True)
        for value in (entry.title, entry.organization, entry.place, entry.narrative):
            words(value)
    for entry in proposal.entries:
        if entry.job_id is not None:
            bind(entry.job_id, "entry")
            if entry.job_id in proposal.hide or entry.job_id == entry.ref:
                raise ValueError("Choose a visible job.")
    for item in [*proposal.facts, *proposal.skills]:
        bind(item.to, "entry")
        if item.source is not None:
            bind(item.source, "fact" if isinstance(item, FactEdit) else "skill", write=True)
        if not (item.source or item.text) or (item.text is not None and not item.text.strip()):
            raise ValueError("A new fact or skill needs words.")
        words(item.text)
    for label in proposal.hide:
        if label in fresh:
            raise ValueError("Do not hide a new entry.")
        bind(label, "entry", "language", "skill", "fact", write=True)
    if not (targets or fresh):
        raise ValueError("Empty proposal.")
    return {
        "kind": "organization",
        "proposal": proposal.model_dump(exclude_unset=True),
        "targets": targets,
    }


def _snapshot(conn, change, created=(), before=()):
    """Include both ends of each affected link locally, even after a project moves."""
    keys = {t["parent_id"] or t["id"] for t in change["targets"].values()}
    keys.update(created)
    related = set(before)
    for project, job in conn.execute("SELECT id,job_id FROM knowledge WHERE job_id IS NOT NULL"):
        if project in keys or job in keys:
            related.update((project, job))
    entries = _state(conn, keys | related, [])["entries"]
    for key, entry in entries.items():
        row = dict(get_row(conn, "knowledge", key, "Entry"))
        metadata = json.loads(row["metadata"])
        entry.update({k: row[k] for k in ("separate", "job_id")})
        entry["work"] = {k: metadata[k] for k in ("employment_kind", "job_level") if k in metadata}
        entry["facts"] = {
            fact: entry["facts"][fact] | {"position": position}
            for fact, position in conn.execute(
                "SELECT id,position FROM claims WHERE knowledge_id=? ORDER BY position,created_at,id",
                (key,),
            )
        }
    return entries


def _write_entries(career, conn, edits, ids, before):
    """Create destinations before linking projects. Leave unrelated metadata alone."""
    created = []
    # A job can change kind only after its projects have moved.
    leaving = {ids[e.ref] for e in edits if e.ref in ids and e.kind and e.kind != "experience"}
    for edit in edits:
        key = ids.get(edit.ref)
        if (
            key
            and before[key].get("job_id") in leaving
            and ("job_id" in edit.model_fields_set or (edit.kind and edit.kind != "project"))
        ):
            _edit(conn, key, {"job_id": None})
    for edit in sorted(edits, key=lambda item: item.kind == "project" or bool(item.job_id)):
        key = ids.get(edit.ref)
        row = before[key] if key else {}
        review = edit.model_dump(include={"visibility", "verified"}, exclude_none=True)
        fields = edit.model_dump(exclude_unset=True, exclude={"ref", "visibility", "verified"})
        # Null clears only fields that can be absent on the saved entry.
        for field in ("kind", "title", "organization", "narrative", "separate"):
            if field in fields and fields[field] is None:
                del fields[field]
        kind = fields.get("kind", row.get("kind"))
        metadata = json.loads(get_row(conn, "knowledge", key, "Entry")["metadata"]) if key else {}
        if kind != "experience":
            if edit.employment_kind or edit.job_level or edit.separate:
                _refuse("Only a job can have a work type, level or separate title.")
            if row.get("kind") == "experience":
                metadata.pop("employment_kind", None)
                metadata.pop("job_level", None)
        for field in ("place", "employment_kind", "job_level"):
            if field in fields:
                name = "location" if field == "place" else field
                value = fields.pop(field)
                if value is None:
                    metadata.pop(name, None)
                else:
                    metadata[name] = value
        if edit.job_id is not None:
            job = ids.get(edit.job_id)
            if (
                kind != "project"
                or not job
                or get_row(conn, "knowledge", job, "Entry")["kind"] != "experience"
            ):
                _refuse("Choose a job for this project.")
            fields["job_id"] = job
        if key:
            _edit(conn, key, fields | {"metadata": metadata})
        else:
            ids[edit.ref] = _create(career, conn, metadata=metadata, **fields)
            created.append(ids[edit.ref])
        if review:
            _review(career, conn, "entry", ids[edit.ref], **review)
    return created


def _copies(skill, source_kind, destination_kind):
    """Grouping a word from work or studies keeps its original evidence."""
    return skill.keep_source or (source_kind != "skill" and destination_kind == "skill")


def _apply(career, conn, proposal, targets, before, ids):
    """Move each source once. Indices always refer to the unmodified skill lists."""
    created = _write_entries(career, conn, proposal.entries, ids, before)
    for item in proposal.facts:
        parent = ids[item.to]
        row = get_row(conn, "knowledge", parent, "Entry")
        if row["kind"] in ("language", "skill") or item.to in proposal.hide:
            _refuse("Choose a visible entry for the fact.")
        fields = item.model_dump(exclude_none=True, exclude={"source", "to", "proof"})
        if item.source:
            source = targets[item.source]
            career._edit_highlight(
                conn,
                source.id,
                HighlightUpdate(expected_version=source.version, career_id=parent, **fields),
            )
        else:
            fields.setdefault("approved", True)
            career._insert_highlight(
                conn, HighlightCreate(career_id=parent, **fields), new_id(), now()
            )
    removed, added = defaultdict(set), defaultdict(list)
    for skill in proposal.skills:
        dest = ids[skill.to]
        if skill.to in proposal.hide:
            _refuse("Choose a visible entry for the skill.")
        text = skill.text
        if skill.source:
            source = targets[skill.source]
            text = text or before[source.id]["skills"][source.index]
            kind = get_row(conn, "knowledge", dest, "Entry")["kind"]
            if not _copies(skill, before[source.id]["kind"], kind):
                removed[source.id].add(source.index)
        added[dest].append(text)
    hidden = {ids[label] for label in proposal.hide}
    for key in removed.keys() | added.keys():
        old = before.get(key, {}).get("skills", [])
        kept = [word for i, word in enumerate(old) if i not in removed[key]]
        # Emptying a list would make its heading a standalone skill.
        if (
            not kept
            and not added[key]
            and get_row(conn, "knowledge", key, "Entry")["kind"] == "skill"
        ):
            if key in hidden:
                continue
            group = get_row(conn, "knowledge", key, "Entry")
            if (
                before[key]["files"]
                or group["narrative"]
                or group["organization"]
                or group["dates"]
                or json.loads(group["metadata"])
                or conn.execute("SELECT 1 FROM claims WHERE knowledge_id=?", (key,)).fetchone()
            ):
                _refuse("Choose what to do with the rest of the skill group.")
            _review(career, conn, "entry", key, visibility="hidden")
        else:
            _list(conn, "skill", key, kept + added[key])
    for label in proposal.hide:
        source = targets[label]
        _review(
            career,
            conn,
            "highlight" if source.kind == "fact" else "entry",
            source.id,
            visibility="hidden",
        )
    return created


def _selection(proposal, targets, before, omit):
    """Keep both ends of a move together. Independent edits can be left out."""

    def key(ref):
        """Group fact and tag operations under their entry."""
        target = targets.get(ref)
        return (target.parent_id or target.id) if target else ref

    changed = {key(e.ref) for e in proposal.entries} | {key(ref) for ref in proposal.hide}
    links = []
    kinds = {key(e.ref): e.kind for e in proposal.entries if e.kind}
    for item in [*proposal.facts, *proposal.skills]:
        dest = key(item.to)
        changed.add(dest)
        if item.source:
            source = key(item.source)
            kind = kinds.get(dest, before.get(dest, {}).get("kind"))
            if isinstance(item, SkillEdit) and _copies(item, before[source]["kind"], kind):
                continue
            changed.add(source)
            links.append((source, dest))
    for edit in proposal.entries:
        project = key(edit.ref)
        previous = before.get(project, {}).get("job_id")
        if "job_id" not in edit.model_fields_set and edit.kind in (None, "project"):
            continue
        for job in (key(edit.job_id), previous):
            if job in changed:
                links.append((project, job))
    # A proposal can have several independent chains. Only a whole chain
    # has a selectable key, never one end of a move.
    graph = defaultdict(set)
    for a, b in links:
        if a != b:
            graph[a].add(b)
            graph[b].add(a)
    linked = {}
    while graph:
        pending = [next(iter(graph))]
        members = set()
        while pending:
            member = pending.pop()
            members.add(member)
            pending.extend(graph.pop(member, ()))
        group = "group:" + fingerprint({"entries": sorted(members)})
        linked.update(dict.fromkeys(members, group))
    if omit:
        choices = {k: linked.get(k, k) for k in changed}
        if not omit < set(choices.values()):
            _refuse("Keep linked entries together and choose at least one change.")
        omit = {k for k, choice in choices.items() if choice in omit}
        proposal.entries = [e for e in proposal.entries if key(e.ref) not in omit]
        proposal.hide = [ref for ref in proposal.hide if key(ref) not in omit]
        proposal.facts = [f for f in proposal.facts if key(f.to) not in omit]
        proposal.skills = [s for s in proposal.skills if key(s.to) not in omit]
    return linked, omit


def _rows(conn, before, after, ids, linked):
    """Expose changed entries in date order without internal versions or local metadata."""
    fresh = {value: ref for ref, value in ids.items() if ref.startswith("new:")}

    def recent(row):
        """Match Profile’s recency ordering within each section."""
        dates = row["dates"]
        return recency(CareerDates.model_validate(dates) if dates else None)

    def identity(row):
        """The fields already printed in the heading."""
        dates = row["dates"] or {}
        return (
            row["kind"],
            row["title"],
            row["organization"],
            dates.get("start"),
            dates.get("end"),
            dates.get("current", False),
        )

    # Unchanged namesakes help identify a job but are not part of the decision.
    names = defaultdict(dict)
    for record in conn.execute(
        "SELECT id,kind,title,organization,dates,metadata,narrative,skills "
        "FROM knowledge ORDER BY position,created_at,id"
    ):
        row = dict(record)
        row["dates"] = json.loads(row["dates"] or "null")
        row["location"] = json.loads(row.pop("metadata"))
        row["skills"] = json.loads(row["skills"])
        names[identity(row)][row["id"]] = row
    for key, row in before.items():
        names[identity(row)][key] = row

    def place(row):
        """Use the same rendering for structured and plain locations."""
        return _place(row["location"].get("location")) or None

    def detail(row, key):
        """Use the first recognizable difference between otherwise identical headings."""
        same = names[identity(row)]
        if len(same) == 1:
            return ""
        others = [other for k, other in same.items() if k != key]
        if all(place(row) != place(other) for other in others):
            return place(row) or "No place given"
        for field in ("skills", "narrative"):
            value = row[field]
            if value and all(value != other[field] for other in others):
                return ", ".join(value) if field == "skills" else value
        facts = row.get("facts", {})
        for fact in facts.values():
            if (
                fact["visibility"] == "visible"
                and not conn.execute(
                    "SELECT 1 FROM claims WHERE knowledge_id IN (SELECT value FROM json_each(?)) "
                    "AND knowledge_id!=? AND text=? LIMIT 1",
                    (json.dumps(list(same)), key, fact["text"]),
                ).fetchone()
            ):
                return fact["text"]
        return f"{list(same).index(key) + 1} of {len(same)}"

    def shown(entries, key):
        """Identify a project parent even if the job is unchanged."""
        if key not in entries:
            return None
        row = entries[key]
        job = entries.get(row["job_id"])
        return {
            **row,
            "place": place(row),
            "detail": detail(row, key),
            "job": {k: job[k] for k in ("title", "organization", "dates")}
            | {"id": fresh.get(row["job_id"], row["job_id"]), "detail": detail(job, row["job_id"])}
            if job
            else None,
        }

    return [
        {
            "key": fresh.get(k, k),
            "linked": fresh.get(k, k) in linked,
            "group": linked.get(fresh.get(k, k)),
            "before": shown(before, k),
            "after": shown(after, k),
        }
        for k in sorted(after, key=lambda k: recent(after[k]), reverse=True)
        if before.get(k) != after[k]
    ]


def decide(ws, request, message_id, digest=None, omit=()):
    """Without a digest, roll back a trial and return both sides. A matching press saves all."""
    with ws.db.transaction() as conn:
        parts, change = _pending(ws, conn, request, message_id, 0, kind="organization")
        targets = resolve(
            conn, {k: Target(**v) for k, v in change["targets"].items()}, refresh=True
        )
        before = _snapshot(conn, change)
        proposal = Proposal.model_validate(change["proposal"])
        expected = fingerprint({"message": message_id, "change": change, "before": before})
        if digest is not None and digest != expected:
            conflict()
        linked, omit = _selection(proposal, targets, before, set(omit))
        ids = {ref: t.id for ref, t in targets.items()}
        original = before
        if omit:
            # An unrelated edit left out of the save must not block Undo.
            change["targets"] = {
                ref: t._asdict() for ref, t in targets.items() if (t.parent_id or t.id) not in omit
            }
            before = _snapshot(conn, change)
        if digest is None:
            conn.execute("SAVEPOINT proposal")
        try:
            created = _apply(ws.career, conn, proposal, targets, original, ids)
        except ValidationError as error:
            raise invalid(error) from None
        after = _snapshot(conn, change, created, before)
        if before == after:
            _refuse("Choose something to change.")
        if digest is None:
            rows = _rows(conn, before, after, ids, linked)
            conn.execute("ROLLBACK TO proposal")
            return {
                "before": before,
                "after": after,
                "digest": expected,
                "rows": rows,
            }
        change.update(status="saved", before=before, created=created, after=fingerprint(after))
        _record(conn, message_id, 0, parts, "saved")
    return {"saved": True}


def undo(ws, request, message_id):
    """Restore the whole decision only while all entries, files and facts still match."""
    with ws.db.transaction() as conn:
        parts, change = _pending(ws, conn, request, message_id, 0, undo=True, kind="organization")
        before, created = change["before"], change["created"]
        after = _snapshot(conn, change, created, before)
        if fingerprint(after) != change["after"]:
            conflict()
        original = {fact for entry in before.values() for fact in entry["facts"]}
        # Hidden new projects would still pin their jobs, even after Undo.
        for key, row in after.items():
            if row.get("job_id") and row["job_id"] != before.get(key, {}).get("job_id"):
                _edit(conn, key, {"job_id": None})
        for key, row in sorted(before.items(), key=lambda item: bool(item[1].get("job_id"))):
            current = after[key]
            fields = {
                k: row[k]
                for k in (
                    "kind",
                    "title",
                    "organization",
                    "dates",
                    "narrative",
                    "skills",
                    "job_id",
                    "separate",
                )
                if row.get(k) != current.get(k)
            }
            if row["location"] != current["location"] or row["work"] != current["work"]:
                metadata = json.loads(get_row(conn, "knowledge", key, "Entry")["metadata"])
                for name in ("location", "employment_kind", "job_level"):
                    metadata.pop(name, None)
                fields["metadata"] = metadata | row["location"] | row["work"]
            if fields:
                _edit(conn, key, fields)
            review = {k: row[k] for k in ("verified", "visibility") if row[k] != current[k]}
            if review:
                _review(ws.career, conn, "entry", key, **review)
            for fact, previous in row["facts"].items():
                saved = get_row(conn, "claims", fact, "Fact")
                if saved["version"] == previous["version"]:
                    continue
                ws.career._edit_highlight(
                    conn,
                    fact,
                    HighlightUpdate(
                        expected_version=saved["version"],
                        career_id=key,
                        text=previous["text"],
                        position=previous["position"],
                        always_include=bool(previous["always_include"]),
                        approved=bool(previous["approved"]),
                    ),
                )
                if saved["visibility"] != previous["visibility"]:
                    _review(ws.career, conn, "highlight", fact, visibility=previous["visibility"])
        for entry in after.values():
            for fact in entry["facts"].keys() - original:
                _review(ws.career, conn, "highlight", fact, visibility="hidden")
        for key in created:
            _review(ws.career, conn, "entry", key, visibility="hidden")
        change["status"] = "undone"
        _record(conn, message_id, 0, parts, "undone")
    return {"undone": True}


def skip(ws, request, message_id):
    """Close the whole proposal without touching Profile."""
    with ws.db.transaction() as conn:
        parts, change = _pending(ws, conn, request, message_id, 0, kind="organization")
        change["status"] = "skipped"
        _record(conn, message_id, 0, parts, "skipped")
    return {"skipped": True}
