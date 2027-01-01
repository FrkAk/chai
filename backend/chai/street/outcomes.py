"""Employer replies to sent applications, and the no-reply period.

A reply is what an employer did about an application the owner sent: an
``interview`` invitation, a ``rejection``, an ``offer`` or ``other`` (any other
answer, such as a request for more documents). It has the day it arrived, an
optional note and who recorded it. Only an application recorded as sent (with
``applied_at``, or in Applied, Interview or Offer) can have replies, so an
application closed without being sent never counts as an employer signal.

Replies are written through ``Workspace.update_application`` only (its ``reply``):
recording one moves the stage when its kind implies it (``stage_after_reply``) in
the same transaction and with one event; a correction or removal never moves it.

"No reply" is an outcome, ``no_response``, chosen by hand. Quiet reminders use
the caller's calendar days. The separate no-reply filter keeps its elapsed-time cutoff.
"""

from datetime import UTC, datetime, timedelta

from ..actors import current_actor
from ..career.preferences import waiting_periods
from ..common import decode_record, new_id, now
from ..dates import day_zone, interview_ahead
from ..errors import DomainError

APPLICATIONS_WITH_REMINDERS = """
(
    SELECT *,
        coalesce(quiet_days >= 7 AND coalesce(news_on,'') <= ?1
                 AND coalesce(snoozed_until,'') <= ?1, 0) AS news_due,
        CASE WHEN snoozed_until > ?1 THEN NULL
             WHEN close_on <= ?1 THEN 'close'
             WHEN ask_again_on <= ?1 THEN 'ask_again' END AS reminder
    FROM (
        SELECT *,
            max(0, CAST(julianday(?1) - julianday(quiet_since) AS INTEGER)) AS quiet_days,
            date(quiet_since, '+' || ?2 || ' days') AS ask_again_on,
            date(quiet_since, '+' || ?3 || ' days') AS close_on
        FROM (
            SELECT a.*, CASE WHEN a.status='applied' THEN max(
                local_day(a.applied_at), coalesce(a.asked_again_on,''),
                coalesce((SELECT max(r.date) FROM replies r WHERE r.application_id=a.id),'')
            ) END AS quiet_since
            FROM applications a
        )
    )
) app
"""

# When the owner is awaited, as UTC text that sorts by time: at the next interview, or on the last
# day to answer an offer.
APPOINTMENT_SQL = """
(CASE WHEN app.status='offer' THEN (
    SELECT day_start(r.answer_by) FROM replies r WHERE r.application_id=app.id AND r.kind='offer'
    ORDER BY r.date DESC,r.created_at DESC,r.id LIMIT 1
) WHEN app.status IN ('applied','interview') THEN (
    SELECT min(interview_ahead(r.interview)) FROM replies r
    WHERE r.application_id=app.id AND r.interview IS NOT NULL
) END)
"""

# The stage a reply moves an application to, from the stages it moves it from. A
# Closed application without an answer (no_response) is reopened by a later reply.
_REPLY_STAGES = {
    "interview": ("interview", None, {"applied"}),
    "offer": ("offer", None, {"applied", "interview"}),
    "rejection": ("closed", "rejected", {"applied", "interview", "offer"}),
}


def today(*, days_ago=0):
    """The caller's current date or the start of a calendar window ending today."""
    return (datetime.now(day_zone.get()).date() - timedelta(days=days_ago)).isoformat()


def stage_after_reply(status, outcome, kind):
    """(status, outcome) a new reply of ``kind`` moves the application to, or None."""
    if kind not in _REPLY_STAGES:
        return None
    target, result, sources = _REPLY_STAGES[kind]
    if status in sources or (status == "closed" and outcome == "no_response"):
        return target, result
    return None


def reply_record(row):
    """A reply as returned by reads; created_by and updated_by are actor labels."""
    return decode_record(row, ("interview",))


def replies_of(conn, application_ids):
    """Replies per application, newest day first."""
    result = {identifier: [] for identifier in application_ids}
    if not application_ids:
        return result
    marks = ",".join("?" for _ in application_ids)
    for row in conn.execute(
        f"SELECT r.*,a.job_id FROM replies r JOIN applications a ON a.id=r.application_id "
        f"WHERE r.application_id IN ({marks}) ORDER BY r.date DESC,r.created_at DESC,r.id",
        list(application_ids),
    ):
        result[row["application_id"]].append(reply_record(row))
    return result


def reply_summaries(conn, application_ids):
    """Read the latest answer and offer, plus the earliest interview still ahead."""
    earliest = {}
    result = {
        key: {"last_reply": None, "next_interview": None, "answer_by": None}
        for key in application_ids
    }
    if not application_ids:
        return result
    marks = ",".join("?" for _ in application_ids)
    for row in conn.execute(
        f"""
        SELECT * FROM (
            SELECT application_id,id,kind,date,interview,answer_by,
                count(*) OVER (PARTITION BY application_id) AS count,
                row_number() OVER (PARTITION BY application_id ORDER BY date DESC,created_at DESC,id) AS position,
                row_number() OVER (PARTITION BY application_id,kind ORDER BY date DESC,created_at DESC,id) AS round
            FROM replies WHERE application_id IN ({marks})
        ) WHERE position=1 OR (round=1 AND kind='offer') OR interview IS NOT NULL
        """,
        list(application_ids),
    ):
        summary = result[row["application_id"]]
        if row["position"] == 1:
            summary["last_reply"] = {key: row[key] for key in ("id", "kind", "date", "count")}
        if row["interview"] is not None:
            start = interview_ahead(row["interview"])
            key = row["application_id"]
            if start and (key not in earliest or start < earliest[key]):
                earliest[key] = start
                summary["next_interview"] = {
                    "reply_id": row["id"],
                    **decode_record(row, ("interview",))["interview"],
                }
        elif row["kind"] == "offer":
            summary["answer_by"] = row["answer_by"]
    return result


def reminder_parameters(conn):
    """Bind the local day and both periods, retaining the no-reply metadata."""
    ask, days, source = waiting_periods(conn)
    return (today(), ask, days), {"days": days, "source": source}


def no_reply_cutoff(days):
    """Applications sent before this time have waited longer than ``days``."""
    return (datetime.now(UTC) - timedelta(days=days)).isoformat(timespec="microseconds")


def not_sent():
    return DomainError(
        409,
        "application_not_sent",
        "This application is not stamped Applied. Only the owner does that, on the Desk. Then "
        "record the reply.",
    )


def duplicate_reply(conn, application_id, kind, day, excluding=None):
    """Refuse a second reply of one kind on one day (other replies may repeat)."""
    if kind == "other":
        return
    row = conn.execute(
        "SELECT id FROM replies WHERE application_id=? AND kind=? AND date=? "
        "AND (? IS NULL OR id<>?)",
        (application_id, kind, day, excluding, excluding),
    ).fetchone()
    if row:
        raise DomainError(
            409,
            "reply_exists",
            "This application already has a reply of this kind on that day.",
            {"reply_id": row[0]},
        )


def insert_reply(conn, application_id, kind, day, note, interview, answer_by):
    """Insert one reply in the caller's transaction; the caller records the event."""
    reply_id, stamp, by = new_id(), now(), current_actor().label
    conn.execute(
        "INSERT INTO replies(id,application_id,kind,date,note,created_by,updated_by,"
        "created_at,updated_at,interview,answer_by) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (
            reply_id,
            application_id,
            kind,
            day,
            note,
            by,
            by,
            stamp,
            stamp,
            interview,
            answer_by,
        ),
    )
    return reply_id
