"""Employer replies, written through the application update: record, correct, remove.

Recording a reply moves the stage when its kind implies it (``stage_after_reply``)
in the update's transaction, and the change leaves one event: the reply's, with the
stage it moved from and to. A correction or a removal never moves the stage.
"""

from ..actors import current_actor
from ..common import encode, now
from ..errors import DomainError, missing
from ..store import events
from .outcomes import duplicate_reply, insert_reply, not_sent, stage_after_reply, today

# The application fields a reply that moves the stage sets.
STAGE_FIELDS = frozenset(
    {"status", "outcome", "concluded_on", "closed_on", "closing_note", "applied_at"}
)


def _correct_rejection(conn, application_id, reply, changes):
    """Only corrections to the reply that closed this attempt change its decision."""
    event = conn.execute(
        "SELECT e.subject_id,r.kind FROM events e LEFT JOIN replies r "
        "ON e.kind='reply_added' AND r.id=e.subject_id AND r.application_id=e.application_id "
        "WHERE e.application_id=? AND e.kind IN ('application_updated','reply_added') "
        "AND json_extract(e.payload,'$.to')='closed' "
        "AND (e.kind='reply_added' OR json_extract(e.payload,'$.from')<>'closed') "
        "ORDER BY e.created_at DESC,e.rowid DESC LIMIT 1",
        (application_id,),
    ).fetchone()
    if not event or event[0] != reply.id or event[1] != "rejection":
        return
    if reply.remove or reply.kind not in (None, "rejection"):
        changes.setdefault("closing_note", None)
        return
    if reply.date:
        changes.setdefault("closed_on", reply.date)
    if "note" in reply.model_fields_set:
        changes.setdefault("closing_note", reply.note)


def _schedule(reply, kind):
    """Only store a schedule with its own reply kind."""
    if reply.interview and kind != "interview":
        raise DomainError(422, "reply_interview", "Only an invitation can have an interview time.")
    if reply.answer_by and kind != "offer":
        raise DomainError(422, "reply_offer", "Only an offer can have an answer deadline.")
    return encode(reply.interview.model_dump(exclude_none=True)) if reply.interview else None


class ReplyChanges:
    """The reply part of ``update_application``."""

    @staticmethod
    def reply_stage(conn, row, reply, changes):
        """Check a reply change and put the stage a new reply moves to into ``changes``.

        Returns the fields the reply sets, or an empty set when it moves nothing.
        """
        if reply is None:
            return frozenset()
        if reply.id is not None:
            if (
                row["outcome"] == "rejected"
                and changes.get("outcome", "rejected") == "rejected"
                and changes.get("status", "closed") == "closed"
            ):
                _correct_rejection(conn, row["id"], reply, changes)
            return frozenset()
        sent = row["applied_at"] is not None or row["status"] in {"applied", "interview", "offer"}
        if not sent:
            raise not_sent()
        if changes.keys() & (STAGE_FIELDS - {"applied_at"}):
            raise DomainError(
                422,
                "reply_stage",
                "Recording a reply sets the stage itself: omit stage, outcome and concluded_on.",
            )
        target = stage_after_reply(row["status"], row["outcome"], reply.kind)
        if target is None:
            return frozenset()
        changes["status"], changes["outcome"] = target
        if reply.kind == "rejection":
            changes.update(closed_on=reply.date or today(), closing_note=reply.note)
        return STAGE_FIELDS | {"snoozed_until"}

    def write_reply(self, conn, row, reply, moved):
        """Insert, correct or remove the reply in the update's transaction, with its event."""
        if reply.id is None:
            day = reply.date or today()
            duplicate_reply(conn, row["id"], reply.kind, day)
            reply_id = insert_reply(
                conn,
                row["id"],
                reply.kind,
                day,
                reply.note or "",
                _schedule(reply, reply.kind),
                reply.answer_by,
            )
            payload = {"kind": reply.kind, "date": day, **(moved or {})}
            events.record(
                conn,
                "reply_added",
                subject=("reply", reply_id),
                payload=payload,
                job_id=row["job_id"],
                application_id=row["id"],
            )
            return
        current = conn.execute(
            "SELECT * FROM replies WHERE id=? AND application_id=?", (reply.id, row["id"])
        ).fetchone()
        if current is None:
            missing("Reply")
        if reply.remove:
            conn.execute("DELETE FROM replies WHERE id=?", (reply.id,))
            events.record(
                conn,
                "reply_removed",
                subject=("reply", reply.id),
                payload={"kind": current["kind"], "date": current["date"]},
                job_id=row["job_id"],
                application_id=row["id"],
            )
            return
        given = reply.model_dump(include={"kind", "date", "note"}, exclude_unset=True)
        if "note" in given:
            given["note"] = reply.note or ""
        kind = given.get("kind", current["kind"])
        interview = _schedule(reply, kind)
        if "interview" in reply.model_fields_set or kind != current["kind"]:
            given["interview"] = interview
        if "answer_by" in reply.model_fields_set or kind != current["kind"]:
            given["answer_by"] = reply.answer_by
        actual = {key: value for key, value in given.items() if current[key] != value}
        if not actual:
            return
        duplicate_reply(
            conn,
            row["id"],
            actual.get("kind", current["kind"]),
            actual.get("date", current["date"]),
            excluding=reply.id,
        )
        conn.execute(
            "UPDATE replies SET "
            + "".join(key + "=?," for key in actual)
            + "updated_by=?,version=version+1,updated_at=? WHERE id=?",
            (*actual.values(), current_actor().label, now(), reply.id),
        )
        events.record(
            conn,
            "reply_edited",
            subject=("reply", reply.id),
            payload={"fields": sorted(actual), "version": current["version"] + 1},
            job_id=row["job_id"],
            application_id=row["id"],
        )
