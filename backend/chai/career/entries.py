"""Career entries: detailed evidence with dates, organizations, skills and order."""

from __future__ import annotations

import json

from ..access import readable
from ..actors import current_actor, require_owner
from ..common import check_page, check_version, encode, get_row, new_id, now
from ..errors import DomainError, missing
from ..store import chats, events
from ..store.idempotency import fingerprint, remember, replay
from ..store.operations import SET_SETTING
from .employers import employer_blocks, unbroken
from .models import (
    MAX_POSITION,
    CareerDates,
    EntryCreate,
    EntryUpdate,
    HighlightCreate,
    ImportEntry,
    recency,
)
from .outgoing import LINE_NEEDS_CHECK, NEEDS_CHECK
from .profile_chat import check_list_removal
from .records import _entry, _fact, _highlight, employment_of, values


def _checks():
    """Only the owner sees checks or links to hidden jobs."""
    if current_actor().is_agent:
        return ",(SELECT id FROM knowledge j WHERE j.id=k.job_id AND j.visibility<>'hidden') AS visible_job"
    return f",{NEEDS_CHECK} AS needs_check"


def waiting(conn) -> list[dict]:
    """What stays out of the background until the owner checks it: entries with such lines."""
    lines = {}
    for row in conn.execute(
        "SELECT c.*,1 AS needs_check FROM claims c JOIN knowledge k ON k.id=c.knowledge_id "
        f"WHERE {LINE_NEEDS_CHECK} ORDER BY c.position,c.created_at,c.id"
    ):
        line = _highlight(dict(row))
        lines.setdefault(line["career_id"], []).append(line)
    entries = conn.execute(
        f"SELECT *,{NEEDS_CHECK} AS needs_check FROM knowledge k "
        f"WHERE needs_check OR id IN ({','.join('?' * len(lines))}) "
        "ORDER BY position,created_at,id",
        tuple(lines),
    )
    return [{"entry": _entry(dict(row)), "lines": lines.get(row["id"], [])} for row in entries]


# The setting with the way back from the last jobs made into one. It holds words of their entries.
JOINED = "joined_jobs"
# What only the owner says of a job, by its key in the metadata.
_SAID = {
    "employment_kind": "say whether a job was regular work, an internship, a student job or volunteering",
    "job_level": "say at which level a job was",
}


def _check_job(conn, kind, job_id):
    """Only a project can name an existing job readable by this caller."""
    if job_id is None:
        return
    if kind != "project":
        raise DomainError(422, "validation", "Only a project can belong to a job.")
    job = _fact(conn, "knowledge", job_id, "Job")
    if job["kind"] != "experience":
        raise DomainError(422, "validation", "Choose a job in Profile.")


def edit_entry(conn, row, value: EntryUpdate):
    """Apply one validated edit in the transaction that read the entry."""
    data = values(value)
    check_version(row, data.pop("expected_version"))
    if value.dates is not None:
        data["dates"] = value.dates.model_dump()
    previous = _entry(row)
    if previous["dates"] is not None:
        # Stored dates may lack their unset keys, so both sides are compared whole.
        previous["dates"] = CareerDates.model_construct(**previous["dates"]).model_dump()
    merged = {**previous, **data}
    if merged["kind"] != "experience":
        if value.separate:
            raise DomainError(422, "validation", "Only a job can stand apart from other titles.")
        merged["separate"] = False
    if (
        previous["kind"] == "experience"
        and merged["kind"] != "experience"
        and conn.execute("SELECT 1 FROM knowledge WHERE job_id=? LIMIT 1", (row["id"],)).fetchone()
    ):
        raise DomainError(
            422, "validation", "Move the projects under this job before changing its kind."
        )
    if value.job_id == row["id"]:
        raise DomainError(422, "validation", "Choose another entry as the job.")
    if "job_id" in data:
        _check_job(conn, merged["kind"], value.job_id)
    elif merged["kind"] != "project":
        merged["job_id"] = None
    locked = ("job_id", "separate", "kind", "title", "organization", "dates", "skills", "narrative")
    if previous["verified"]:
        if any(previous[key] != merged[key] for key in locked):
            require_owner("change the kind or wording of a verified career entry")
        place = previous["metadata"].get("location")
        if place is not None and current_actor().is_agent:
            # A program that writes other metadata leaves the place as the owner checked it.
            merged["metadata"] = {"location": place} | merged["metadata"]
        if merged["metadata"].get("location") != place:
            require_owner("change the place of a verified career entry")
    old, new = previous["metadata"].copy(), merged["metadata"].copy()
    changed = [key for key in (*locked, "position") if previous[key] != merged[key]]
    for key, action in _SAID.items():
        was, said = old.pop(key, None), new.pop(key, None)
        if was and not said and current_actor().is_agent:
            # A program that writes other metadata takes nothing back that the owner said.
            merged["metadata"] = merged["metadata"] | {key: was}
        elif said != was:
            require_owner(action)
            changed.append(key)
    if old != new:
        changed.append("metadata")
    if changed:
        for key in ("dates", "skills", "metadata"):
            if merged[key] is not None:
                merged[key] = encode(merged[key])
        conn.execute(
            "UPDATE knowledge SET job_id=:job_id,separate=:separate,kind=:kind,title=:title,organization=:organization,"
            "dates=:dates,skills=:skills,position=:position,narrative=:narrative,metadata=:metadata,"
            "version=version+1,updated_at=:updated_at WHERE id=:id",
            merged | {"updated_at": now()},
        )
        payload = {"fields": changed, "version": row["version"] + 1}
        events.record(conn, "career_updated", ("career", row["id"]), payload)


def remove_entry(conn, entry_id):
    """Delete an entry with all that chai keeps of it. Its projects stay, without a job."""
    conn.execute(
        "DELETE FROM settings WHERE key IN "
        "(SELECT 'cv_source:'||id FROM claims WHERE knowledge_id=?1 "
        "UNION ALL SELECT 'cv_questions:'||id FROM claims WHERE knowledge_id=?1 "
        "UNION ALL SELECT 'cv_questions:'||?1 UNION ALL SELECT ?2)",
        (entry_id, JOINED),
    )
    projects = conn.execute("SELECT * FROM knowledge WHERE job_id=?", (entry_id,)).fetchall()
    for project in projects:
        edit_entry(
            conn,
            dict(project),
            EntryUpdate(expected_version=project["version"], job_id=None),
        )
    conn.execute("DELETE FROM knowledge WHERE id=?", (entry_id,))
    chats.keep_profile_local(conn)
    events.record(conn, "career_deleted", ("career", entry_id))


def job_blocks(conn):
    """Jobs in a row at one employer, and those of them that may be one job, as ``unbroken`` has them.

    One job has one title. Two kinds of work or two levels that the person set tell two jobs apart.
    """
    jobs = [
        dict(row)
        | {"dates": CareerDates.model_validate_json(row["dates"]) if row["dates"] else None}
        for row in conn.execute(
            "SELECT id,title,organization,dates,separate,visibility,metadata FROM knowledge "
            f"WHERE kind='experience' AND {readable('knowledge')} ORDER BY position,created_at,id"
        )
    ]
    jobs.sort(key=lambda job: recency(job["dates"]), reverse=True)
    blocks = employer_blocks(
        (job["id"], job["organization"], job["dates"], job["separate"]) for job in jobs
    )
    alike, levels = {}, {}
    for job in jobs:
        if job["id"] not in blocks or job["visibility"] == "hidden":
            continue
        metadata = json.loads(job["metadata"])
        title = job["title"].strip().casefold()
        key = blocks[job["id"]][0], title, job["visibility"], employment_of(job, metadata)
        alike.setdefault(key, []).append((job["id"], job["dates"], False))
        if level := metadata.get("job_level"):
            levels.setdefault(key, set()).add(level)
    same = unbroken(group for key, group in alike.items() if len(levels.get(key, ())) < 2)
    return blocks, same


class EntryOperations:
    """Listing, reading and writing career entries."""

    def list_entries(
        self,
        q: str = "",
        kind: str = "",
        limit: int = 100,
        offset: int = 0,
        summary: bool = True,
    ) -> dict:
        """Search career entries by q (title, organization, narrative) and kind. summary=true (the default) returns bounded previews and counts; summary=false returns full records. Read career_get for one entry's full narrative and metadata."""
        check_page(limit, offset)
        where, params = [readable("knowledge")], []
        if q:
            where.append("(title LIKE ? OR organization LIKE ? OR narrative LIKE ?)")
            params += [f"%{q}%"] * 3
        if kind:
            where.append("kind=?")
            params.append(kind)
        clause = " WHERE " + " AND ".join(where)
        highlights = f"FROM claims WHERE knowledge_id=k.id AND {readable('claims')}"
        columns = (
            "id,kind,title,organization,dates,skills,position,separate,version,created_at,updated_at,verified,visibility,substr(narrative,1,240) AS narrative_preview,"
            f"(SELECT substr(text,1,240) {highlights} ORDER BY position,created_at,id LIMIT 1) AS highlight_preview,"
            f"(SELECT COUNT(*) {highlights}) AS highlight_count,"
            "(SELECT COUNT(*) FROM files WHERE knowledge_id=k.id) AS file_count"
            if summary
            else "*"
        )
        if not summary:
            columns += _checks()
        with self.db.connect() as conn:
            conn.create_function(
                "recency",
                1,
                lambda dates: recency(CareerDates.model_validate_json(dates) if dates else None),
                deterministic=True,
            )
            rows = conn.execute(
                f"SELECT {columns} FROM knowledge k{clause} "
                "ORDER BY recency(dates) DESC,position,created_at,id LIMIT ? OFFSET ?",
                (*params, limit, offset),
            ).fetchall()
            blocks, same = {}, {}
            if not summary and not q and not kind and any(r["kind"] == "experience" for r in rows):
                blocks, same = job_blocks(conn)
        total = self.db.one(f"SELECT COUNT(*) AS n FROM knowledge{clause}", params)["n"]
        items = [
            _entry(dict(row), ["dates", "skills"] + ([] if summary else ["metadata"]))
            for row in rows
        ]
        for item in items:
            if block := blocks.get(item["id"]):
                item["employer_block"] = block[0]
                item["employer_dates"] = block[1].model_dump()
            if job := same.get(item["id"]):
                item["same_job"] = job[0]
        return {
            "items": items,
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    def get_entry(self, entry_id: str) -> dict:
        """Read one career evidence record with its full narrative and metadata."""
        row = self.db.one(
            f"SELECT *{_checks()} FROM knowledge k WHERE id=? AND {readable('knowledge')}",
            (entry_id,),
        )
        if not row:
            missing("Career entry")
        return _entry(row)

    def create_entry(self, value: EntryCreate) -> dict:
        """Add detailed career evidence. Facts should come from the user, not a job posting."""
        with self.db.transaction() as conn:
            record_id = self._insert_entry(conn, value, now())
        return self.get_entry(record_id)

    @staticmethod
    def _next_position(conn, table, entry_id=None):
        """At SQLite's last integer, creation time orders the tied entries or lines."""
        if table == "claims":
            row = conn.execute(
                "SELECT MAX(position) FROM claims WHERE knowledge_id=?", (entry_id,)
            ).fetchone()
        else:
            row = conn.execute("SELECT MAX(position) FROM knowledge").fetchone()
        return min(row[0] + 1, MAX_POSITION) if row[0] is not None else 0

    def _insert_entry(self, conn, value, timestamp, *, imported=False):
        """Add one entry and return its id, or the id an earlier request with its key created."""
        if value.separate and value.kind != "experience":
            raise DomainError(422, "validation", "Only a job can stand apart from other titles.")
        # Requests saved before grouping did not carry its default.
        request = value.model_dump(mode="json")
        if not value.separate:
            request.pop("separate")
        if not value.job_id:
            request.pop("job_id")
        digest = fingerprint(request)
        replayed = replay(conn, "knowledge", value.idempotency_key, digest)
        if replayed:
            return replayed
        for key, action in _SAID.items():
            if key in value.metadata:
                require_owner(action)
        _check_job(conn, value.kind, value.job_id)
        record_id = new_id()
        position = (
            value.position if value.position is not None else self._next_position(conn, "knowledge")
        )
        # Questions share one reading time even when tied entries need distinct times.
        reading = timestamp
        if imported and position == MAX_POSITION:
            timestamp = now()
        conn.execute(
            "INSERT INTO knowledge(id,kind,title,organization,dates,skills,position,narrative,metadata,created_at,updated_at,separate,job_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                record_id,
                value.kind,
                value.title,
                value.organization,
                encode(value.dates.model_dump()) if value.dates is not None else None,
                encode(value.skills),
                position,
                value.narrative,
                encode(value.metadata),
                timestamp,
                timestamp,
                value.separate,
                value.job_id,
            ),
        )
        payload = {"kind": value.kind}
        if imported:
            payload["cv_read" if value.cv_sources is not None else "imported"] = True
        events.record(conn, "career_created", ("career", record_id), payload)
        if isinstance(value, ImportEntry):
            targets = []
            for position, text in enumerate(value.highlights):
                line = HighlightCreate(
                    career_id=record_id,
                    text=text,
                    position=position,
                    cv_source=value.cv_sources[position] if value.cv_sources is not None else None,
                )
                targets.append(new_id())
                self._insert_highlight(conn, line, targets[-1], timestamp)
            grouped = {}
            for question in value.questions:
                target = record_id if question.highlight is None else targets[question.highlight]
                grouped.setdefault(target, []).append(question.model_dump(exclude={"highlight"}))
            for target, questions in grouped.items():
                conn.execute(SET_SETTING, ("cv_questions:" + target, encode(questions), reading))
        remember(conn, "knowledge", value.idempotency_key, digest, record_id)
        return record_id

    def update_entry(self, entry_id: str, value: EntryUpdate) -> dict:
        """Revise entry fields with version protection; dates=null clears dates; document revisions keep the ids they cite. The kind and wording of a verified entry are the owner's."""
        with self.db.transaction() as conn:
            row = _fact(conn, "knowledge", entry_id, "Career entry")
            edit_entry(conn, row, value)
            if value.skills is not None and not current_actor().is_agent:
                check_list_removal(conn, row["skills"], value.skills)
        return self.get_entry(entry_id)

    def delete_entry(self, entry_id: str, expected_version: int) -> dict:
        """Permanently delete a career entry and its highlights and files; document revisions are unchanged."""
        with self.db.transaction() as conn:
            check_version(get_row(conn, "knowledge", entry_id, "Career entry"), expected_version)
            remove_entry(conn, entry_id)
        self.db.collect_blobs()
        return {"deleted": True, "id": entry_id}
