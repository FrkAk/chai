"""One owner decision covering several entries."""

import json
from collections import defaultdict
from typing import Annotated, Literal

from pydantic import Field, StrictBool, ValidationError

from ..common import check_version, encode, get_row, new_id, now
from ..errors import DomainError, conflict, invalid
from ..models import Input
from ..store.idempotency import fingerprint
from ..store.operations import SET_SETTING
from .employers import one_line
from .entries import JOINED, job_blocks, remove_entry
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
from .profile_chat import Target, resolve, shared_replies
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
from .records import _setting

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
    if getattr(preview, "sources", {}).get("skills") and (
        proposal.facts
        or proposal.quotes
        or any(
            edit.kind not in (None, "skill") or edit.model_fields_set - {"ref", "kind", "title"}
            for edit in proposal.entries
        )
    ):
        raise ValueError("Only skill groups can change.")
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
        if value is not None and chat_line(value, private, organization=True) != one_line(value):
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
        if isinstance(item, SkillEdit):
            bind(item.to, "entry", "language")
        else:
            bind(item.to, "entry")
        if item.source is not None:
            bind(item.source, "fact" if isinstance(item, FactEdit) else "skill", write=True)
        if not (item.source or item.text) or (item.text is not None and not item.text.strip()):
            raise ValueError("A new fact or skill needs words.")
        words(item.text)
    # A repeated word must not survive as a second, invisible choice.
    seen = set()
    skills = []
    for skill in proposal.skills:
        if not skill.source:
            skill.text = skill.text.strip()
            pair = (skill.to, skill.text.casefold())
            if pair in seen:
                continue
            seen.add(pair)
        skills.append(skill)
    proposal.skills = skills
    for label in proposal.hide:
        if label in fresh:
            raise ValueError("Do not hide a new entry.")
        bind(label, "entry", "language", "skill", "fact", write=True)
    if not (targets or fresh):
        raise ValueError("Empty proposal.")
    return {
        "kind": "organization",
        "comparison": getattr(preview, "sources", {}).get("kind") == "comparison",
        "web": bool(getattr(preview, "sources", {}).get("web"))
        and any(not fact.source and not fact.proof for fact in proposal.facts),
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


def _occupied(conn, key, before):
    """A heading can go only if the other material has somewhere to stay."""
    row = get_row(conn, "knowledge", key, "Entry")
    return (
        before[key]["files"]
        or row["narrative"]
        or row["organization"]
        or row["dates"]
        or json.loads(row["metadata"])
        or conn.execute("SELECT 1 FROM claims WHERE knowledge_id=?", (key,)).fetchone()
    )


def _apply(career, conn, proposal, targets, before, ids, comparison):
    """Move each source once. Indices always refer to the unmodified skill lists."""
    created = _write_entries(career, conn, proposal.entries, ids, before)
    inserted = {}
    for i, item in enumerate(proposal.facts):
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
            inserted[i] = new_id()
            career._insert_highlight(
                conn, HighlightCreate(career_id=parent, **fields), inserted[i], now()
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
    emptied = set()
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
                emptied.add(key)
                continue
            if _occupied(conn, key, before):
                if comparison:
                    continue
                _refuse("Choose what to do with the rest of the skill group.")
            _review(career, conn, "entry", key, visibility="hidden")
        else:
            words = {word.strip().casefold() for word in kept}
            for word in added[key]:
                if (name := word.strip().casefold()) not in words:
                    words.add(name)
                    kept.append(word)
            if kept != old:
                _list(conn, "skill", key, kept)
    for label in proposal.hide:
        source = targets[label]
        if comparison and source.kind != "fact":
            row = get_row(conn, "knowledge", source.id, "Entry")
            if _occupied(conn, source.id, before) or (
                source.id not in emptied and json.loads(row["skills"])
            ):
                continue
            if source.kind == "skill" and not any(
                not edit.source
                and one_line(edit.text).casefold() == one_line(row["title"]).casefold()
                for edit in proposal.skills
            ):
                continue
        _review(
            career,
            conn,
            "highlight" if source.kind == "fact" else "entry",
            source.id,
            visibility="hidden",
        )
    return created, inserted


def _warnings(conn, proposal):
    """Check withheld facts locally. They never enter the outgoing profile."""
    if not any(not fact.source for fact in proposal.facts):
        return {}
    warnings = {}
    for text, hidden in conn.execute(
        "SELECT c.text, c.visibility='hidden' OR k.visibility='hidden' "
        "FROM claims c JOIN knowledge k ON k.id=c.knowledge_id "
        "WHERE NOT c.approved OR NOT k.verified OR c.visibility='hidden' OR k.visibility='hidden'"
    ):
        key = one_line(text).casefold()
        if hidden:
            warnings[key] = "You hid this fact before"
        else:
            warnings.setdefault(key, "This fact hasn’t been checked yet")
    return {
        str(i): warnings.get(one_line(item.text).casefold())
        for i, item in enumerate(proposal.facts)
        if not item.source
    }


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
        if item.source or dest not in before:
            changed.add(dest)
        if item.source:
            source = key(item.source)
            kind = kinds.get(dest, before.get(dest, {}).get("kind"))
            if isinstance(item, SkillEdit) and _copies(item, before[source]["kind"], kind):
                continue
            changed.add(source)
            links.append((source, dest))
    transfers = set()
    for label in proposal.hide:
        source = targets[label]
        if source.kind == "skill" and source.index is None:
            word = one_line(before[source.id]["title"]).casefold()
            for i, skill in enumerate(proposal.skills):
                if not skill.source and one_line(skill.text).casefold() == word:
                    transfers.add(f"skill:{i}")
                    dest = key(skill.to)
                    changed.add(dest)
                    links.append((source.id, dest))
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
    separate = {}
    for kind, edits in (("fact", proposal.facts), ("skill", proposal.skills)):
        for i, item in enumerate(edits):
            dest = key(item.to)
            choice = f"{kind}:{i}"
            if item.source or dest not in before or choice in transfers:
                continue
            # A fact on a former skill group depends on changing its kind first.
            if kind == "fact" and before[dest]["kind"] in ("skill", "language"):
                continue
            separate[choice] = dest
    if omit:
        choices = {k: linked.get(k, k) for k in changed}
        if not omit < (set(choices.values()) | separate.keys()):
            _refuse("Keep linked entries together and choose at least one change.")
        excluded = {k for k, choice in choices.items() if choice in omit}
        proposal.entries = [e for e in proposal.entries if key(e.ref) not in excluded]
        proposal.hide = [ref for ref in proposal.hide if key(ref) not in excluded]
        for kind, edits in (("fact", proposal.facts), ("skill", proposal.skills)):
            kept = []
            for i, item in enumerate(edits):
                choice = f"{kind}:{i}"
                if choice not in separate:
                    choice = choices[key(item.to)]
                if choice not in omit:
                    kept.append(item)
            edits[:] = kept
        # A parent left out as an edit may still receive a fact or a skill.
        retained = {key(e.to) for e in [*proposal.facts, *proposal.skills]}
        omit = (excluded | (set(separate.values()) - changed)) - retained
    return linked, omit, separate


def _rows(conn, before, after, ids, linked, separate, proposal, inserted, warnings, web):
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

    rows = []
    for k in sorted(after, key=lambda k: recent(after[k]), reverse=True):
        if before.get(k) == after[k]:
            continue
        ref = fresh.get(k, k)
        old, new = shown(before, k), shown(after, k)
        new["facts"] = dict(new["facts"])
        new["skills"] = list(new["skills"])
        for i, fact_id in inserted.items():
            if fact_id in new["facts"]:
                edit = proposal.facts[i]
                new["facts"][fact_id] = new["facts"][fact_id] | {
                    "proof": edit.proof.model_dump() if edit.proof else None,
                    "warning": warnings[str(i)],
                    "web": web and edit.proof is None,
                }
        for choice, dest in separate.items():
            if k != dest:
                continue
            kind, index = choice.split(":")
            i = int(index)
            if kind == "fact":
                fact_id = inserted[i]
                addition = {"facts": {fact_id: new["facts"].pop(fact_id)}}
            else:
                word = proposal.skills[i].text
                if word in old["skills"] or word not in new["skills"]:
                    continue
                new["skills"].remove(word)
                addition = {"skills": [word]}
            parent = old | {"facts": {}, "skills": [], "files": {}, "narrative": ""}
            rows.append(
                {"key": choice, "linked": False, "before": parent, "after": parent | addition}
            )
        if old is None or old | {"version": new["version"], "detail": new["detail"]} != new:
            rows.append(
                {
                    "key": ref,
                    "linked": ref in linked,
                    "group": linked.get(ref),
                    "before": old,
                    "after": new,
                }
            )
    return rows


def has_changes(career, conn, change):
    """Rehearse in the answer transaction so an unchanged proposal never gets a button."""
    before = _snapshot(conn, change)
    targets = {ref: Target(**value) for ref, value in change["targets"].items()}
    ids = {ref: t.id for ref, t in targets.items()}
    proposal = Proposal.model_validate(change["proposal"])
    conn.execute("SAVEPOINT answer")
    try:
        created, _ = _apply(career, conn, proposal, targets, before, ids, change.get("comparison"))
        after = _snapshot(conn, change, created, before)
        return bool(created) or any(
            old | {"version": after[k]["version"]} != after[k] for k, old in before.items()
        )
    except (DomainError, ValidationError) as error:
        raise ValueError from error
    finally:
        conn.execute("ROLLBACK TO answer")
        conn.execute("RELEASE answer")


def decide(ws, request, message_id, digest=None, omit=()):
    """Without a digest, roll back a trial and return both sides. A matching press saves all."""
    with ws.db.transaction() as conn:
        parts, change = _pending(ws, conn, request, message_id, 0, kind="organization")
        targets = resolve(
            conn, {k: Target(**v) for k, v in change["targets"].items()}, refresh=True
        )
        before = _snapshot(conn, change)
        proposal = Proposal.model_validate(change["proposal"])
        warnings = _warnings(conn, proposal)
        expected = fingerprint(
            {"message": message_id, "change": change, "before": before, "warnings": warnings}
        )
        if digest is not None and digest != expected:
            conflict()
        linked, omit, separate = _selection(proposal, targets, before, set(omit))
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
        else:
            replies = shared_replies(ws, conn)
        try:
            created, inserted = _apply(
                ws.career, conn, proposal, targets, original, ids, change.get("comparison")
            )
        except ValidationError as error:
            raise invalid(error) from None
        after = _snapshot(conn, change, created, before)
        if before == after:
            _refuse("Choose something to change.")
        if digest is None:
            rows = _rows(
                conn,
                before,
                after,
                ids,
                linked,
                separate,
                proposal,
                inserted,
                warnings,
                change.get("web", False),
            )
            conn.execute("ROLLBACK TO proposal")
            return {
                "before": before,
                "after": after,
                "digest": expected,
                "rows": rows,
                "cv": parts[0]["kind"] == "comparison" and not parts[0].get("skills"),
                "pages": change.get("pages", []),
            }
        change.update(status="saved", before=before, created=created, after=fingerprint(after))
        _record(conn, message_id, 0, parts, "saved", replies)
    return {"saved": True}


def _restore(career, conn, before, after):
    """Put every entry and fact of ``before`` back, in place."""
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
            _review(career, conn, "entry", key, **review)
        for fact, previous in row["facts"].items():
            saved = get_row(conn, "claims", fact, "Fact")
            if saved["version"] == previous["version"]:
                continue
            career._edit_highlight(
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
                _review(career, conn, "highlight", fact, visibility=previous["visibility"])


def undo(ws, request, message_id):
    """Restore the whole decision only while all entries, files and facts still match."""
    with ws.db.transaction() as conn:
        parts, change = _pending(ws, conn, request, message_id, 0, undo=True, kind="organization")
        before, created = change["before"], change["created"]
        after = _snapshot(conn, change, created, before)
        if fingerprint(after) != change["after"]:
            conflict()
        replies = shared_replies(ws, conn)
        original = {fact for entry in before.values() for fact in entry["facts"]}
        _restore(ws.career, conn, before, after)
        for entry in after.values():
            for fact in entry["facts"].keys() - original:
                _review(ws.career, conn, "highlight", fact, visibility="hidden")
        for key in created:
            _review(ws.career, conn, "entry", key, visibility="hidden")
        change["status"] = "undone"
        _record(conn, message_id, 0, parts, "undone", replies)
    return {"undone": True}


def skip(ws, request, message_id):
    """Close the whole proposal without touching Profile."""
    with ws.db.transaction() as conn:
        parts, change = _pending(ws, conn, request, message_id, 0, kind="organization")
        change["status"] = "skipped"
        _record(conn, message_id, 0, parts, "skipped")
    return {"skipped": True}


def _one_job(rows, period):
    """The job that ``rows``, newest first, are parts of. Where they disagree, it says nothing."""

    def agreed(values):
        """What is said, if nobody says something else."""
        said = {value for value in values if value}
        return said.pop() if len(said) == 1 else None

    return EntryEdit(
        ref="new:job",
        kind="experience",
        title=rows[0]["title"],
        organization=rows[0]["organization"],
        dates=period,
        place=agreed(_place(row["location"].get("location")) for row in rows),
        employment_kind=agreed(row["work"].get("employment_kind") for row in rows),
        job_level=agreed(row["work"].get("job_level") for row in rows),
        verified=all(row["verified"] for row in rows),
        visibility=rows[0]["visibility"],
    )


def join(ws, value):
    """Make one job of equal titles in a row, with each of them as a project under it."""
    names = {item.career_id: item.title for item in value.items}
    with ws.db.transaction() as conn:
        for item in value.items:
            row = get_row(conn, "knowledge", item.career_id, "Career entry")
            check_version(row, item.expected_version)
        _, same = job_blocks(conn)
        newest, period = same.get(value.items[0].career_id, (None, None))
        if names.keys() != {key for key, (first, _) in same.items() if first == newest}:
            conflict()
        before = _snapshot(conn, {"targets": {}}, names)
        job = _one_job([before[newest], *(before[key] for key in names if key != newest)], period)
        ids = {f"E{number}": key for number, key in enumerate(before, 1)}
        edits = [job]
        for ref, key in ids.items():
            edit = {"ref": ref, "job_id": job.ref}
            if key in names:
                edit |= {"kind": "project", "title": names[key]}
                # What the job says now. Another spelling or place stays with its project.
                if before[key]["organization"] == job.organization:
                    edit["organization"] = ""
                if job.place and before[key]["place"] == job.place:
                    edit["place"] = None
            edits.append(EntryEdit(**edit))
        [created] = _write_entries(ws.career, conn, edits, ids, before)
        after = _snapshot(conn, {"targets": {}}, [*before, created])
        way_back = {
            "job": created,
            "after": fingerprint(after),
            "before": {
                key: {name: said for name, said in row.items() if said != after[key][name]}
                for key, row in before.items()
            },
        }
        conn.execute(SET_SETTING, (JOINED, encode(way_back), now()))
    return ws.career.get_entry(created)


def undo_join(ws, job_id):
    """Take the last ``join`` back while its job, projects, lines and files are as it left them."""
    with ws.db.transaction() as conn:
        way_back = _setting(conn, JOINED, {})["data"]
        if way_back.get("job") != job_id:
            conflict()
        changed = way_back["before"]
        after = _snapshot(conn, {"targets": {}}, [*changed, job_id])
        if fingerprint(after) != way_back["after"]:
            conflict()
        _restore(ws.career, conn, {key: after[key] | row for key, row in changed.items()}, after)
        remove_entry(conn, job_id)
    return {"undone": True}
