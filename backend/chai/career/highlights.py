"""Highlights: reusable, approved wording tied to a career entry."""

from __future__ import annotations

from ..access import readable
from ..actors import current_actor, require_owner
from ..common import check_page, check_version, encode, get_row, new_id, now
from ..errors import missing
from ..store import chats, events
from ..store.idempotency import fingerprint, remember, replay
from .answers import for_undo
from .models import HighlightCreate, HighlightUpdate
from .outgoing import LINE_NEEDS_CHECK
from .records import _fact, _highlight, _write_setting, values, with_sources
from .review import check_withdrawal

# An answer in answers.py writes it, so that a program cannot say that a line is the owner's.
_ORIGIN = "say where a line comes from (metadata.origin)"


class HighlightOperations:
    """Listing, reading and writing highlights."""

    def list_highlights(
        self,
        career_id: str = "",
        approved: bool | None = None,
        limit: int = 100,
        offset: int = 0,
        summary: bool = True,
        q: str = "",
    ) -> dict:
        """List highlights by career entry (career_id), approval or text (q). summary=true (the default) omits metadata and bounds wording previews; summary=false returns full highlights. always_include is always returned."""
        check_page(limit, offset)
        where, params = [readable("claims")], []
        if career_id:
            where.append("knowledge_id=?")
            params.append(career_id)
        if approved is not None:
            where.append("approved=?")
            params.append(int(approved))
        if q:
            where.append(
                "(text LIKE ? OR EXISTS(SELECT 1 FROM knowledge WHERE knowledge.id=c.knowledge_id AND (title LIKE ? OR organization LIKE ?)))"
            )
            params.extend([f"%{q}%"] * 3)
        clause = " WHERE " + " AND ".join(where)
        columns = (
            "id,knowledge_id,approved,position,always_include,version,created_at,updated_at,visibility,text,"
            "(SELECT title FROM knowledge WHERE knowledge.id=c.knowledge_id) AS career_title,"
            "(SELECT organization FROM knowledge WHERE knowledge.id=c.knowledge_id) AS career_organization"
            if summary
            else "*"
        )
        if not summary and not current_actor().is_agent:
            columns += (
                ",EXISTS(SELECT 1 FROM knowledge k WHERE k.id=c.knowledge_id "
                f"AND {LINE_NEEDS_CHECK}) AS needs_check"
            )
        rows = self.db.all(
            f"SELECT {columns} FROM claims c{clause} ORDER BY position,created_at,id LIMIT ? OFFSET ?",
            (*params, limit, offset),
        )
        items = [_highlight(row, full=not summary) for row in rows]
        return {
            "items": items if summary else with_sources(self.db, items),
            "total": self.db.one(f"SELECT COUNT(*) AS n FROM claims c{clause}", params)["n"],
            "limit": limit,
            "offset": offset,
        }

    def get_highlight(self, highlight_id: str) -> dict:
        """Read a highlight and its career entry id."""
        row = self.db.one(
            f"SELECT * FROM claims WHERE id=? AND {readable('claims')}", (highlight_id,)
        )
        if not row:
            missing("Highlight")
        return with_sources(self.db, [_highlight(row)])[0]

    def create_highlight(self, value: HighlightCreate) -> dict:
        """Create a highlight tied to a career entry. Approval defaults to false. always_include marks a highlight to include in every CV unless the job gives a reason to leave it out; any other selection hints go in metadata."""
        if value.cv_source is not None or value.cv_questions:
            require_owner("restore lines from an old CV")
        if value.approved or value.always_include:
            require_owner("save a highlight approved or starred")
        if "origin" in value.metadata:
            require_owner(_ORIGIN)
        record_id, timestamp, digest = new_id(), now(), fingerprint(value)
        with self.db.transaction() as conn:
            replayed = replay(conn, "claims", value.idempotency_key, digest)
            if replayed:
                record_id = replayed
            else:
                self._insert_highlight(conn, value, record_id, timestamp)
                remember(conn, "claims", value.idempotency_key, digest, record_id)
        return self.get_highlight(record_id)

    def _insert_highlight(self, conn, value, record_id, timestamp):
        """Keep private evidence in the same transaction, outside the shared metadata."""
        _fact(conn, "knowledge", value.career_id, "Career entry")
        conn.execute(
            "INSERT INTO claims(id,knowledge_id,text,approved,position,always_include,metadata,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (
                record_id,
                value.career_id,
                value.text,
                int(value.approved),
                value.position
                if value.position is not None
                else self._next_position(conn, "claims", value.career_id),
                int(value.always_include),
                encode(value.metadata),
                timestamp,
                timestamp,
            ),
        )
        if value.cv_questions:
            _write_setting(
                conn, "cv_questions:" + record_id, [q.model_dump() for q in value.cv_questions], 1
            )
        if value.cv_source is not None:
            _write_setting(conn, "cv_source:" + record_id, value.cv_source, 1)
        events.record(
            conn,
            "highlight_created",
            ("highlight", record_id),
            {"career_id": value.career_id, "approved": value.approved},
        )

    def update_highlight(self, highlight_id: str, value: HighlightUpdate) -> dict:
        """Revise or approve a highlight with version checking; document generation does not silently approve new facts."""
        with self.db.transaction() as conn:
            before = self._edit_highlight(conn, highlight_id, value)
            if value.approved is False and before["approved"]:
                check_withdrawal(conn, before, {})
        return self.get_highlight(highlight_id)

    def _edit_highlight(self, conn, highlight_id, value):
        """Keep the id when a decision moves a fact and return the original row."""
        data = values(value)
        expected = data.pop("expected_version")
        row = _fact(conn, "claims", highlight_id, "Highlight")
        check_version(row, expected)
        previous = _highlight(row)
        merged = {**previous, **data}
        _fact(conn, "knowledge", merged["career_id"], "Career entry")
        if previous["career_id"] != merged["career_id"] and "position" not in data:
            merged["position"] = self._next_position(conn, "claims", merged["career_id"])
        if (merged["always_include"] and not previous["always_include"]) or (
            (previous["approved"] or merged["approved"])
            and any(previous[key] != merged[key] for key in ("approved", "text", "career_id"))
        ):
            require_owner("approve or star a highlight, or change or withdraw an approved one")
        was, said = (one["metadata"].get("origin") for one in (previous, merged))
        if was and not said and current_actor().is_agent:
            merged["metadata"] = merged["metadata"] | {"origin": was}
        elif said != was:
            require_owner(_ORIGIN)
        changed = [
            key
            for key in [
                "career_id",
                "text",
                "approved",
                "position",
                "always_include",
                "metadata",
            ]
            if previous[key] != merged[key]
        ]
        if changed:
            events.record(
                conn,
                "highlight_updated",
                ("highlight", highlight_id),
                {
                    "career_id": merged["career_id"],
                    "fields": changed,
                    "version": row["version"] + 1,
                },
            )
            conn.execute(
                "UPDATE claims SET knowledge_id=?,text=?,approved=?,position=?,always_include=?,metadata=?,version=version+1,updated_at=? WHERE id=?",
                (
                    merged["career_id"],
                    merged["text"],
                    int(merged["approved"]),
                    merged["position"],
                    int(merged["always_include"]),
                    encode(merged["metadata"]),
                    now(),
                    highlight_id,
                ),
            )
        return row

    def delete_highlight(self, highlight_id: str, expected_version: int) -> dict:
        """Permanently delete a highlight; document revisions keep the ids they cite."""
        with self.db.transaction() as conn:
            row = get_row(conn, "claims", highlight_id, "Highlight")
            check_version(row, expected_version)
            questions = for_undo(conn, highlight_id)
            conn.execute(
                "DELETE FROM settings WHERE key IN (?,?)",
                ("cv_source:" + highlight_id, "cv_questions:" + highlight_id),
            )
            conn.erase("DELETE FROM claims WHERE id=?", (highlight_id,))
            chats.keep_profile_local(conn)
            events.record(
                conn,
                "highlight_deleted",
                ("highlight", highlight_id),
                {"career_id": row["knowledge_id"]},
            )
        return {
            "deleted": True,
            "id": highlight_id,
            "cv_questions": questions,
        }
