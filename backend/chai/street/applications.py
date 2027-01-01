"""Application reads: computed Ready, preparation summaries, lists and history."""

from contextlib import nullcontext

from ..common import decode_record, encode
from ..errors import DomainError, missing
from ..jobs.reads import JOB_SOURCE_SQL
from ..jobs.search import search_sql
from ..models import OUTCOMES
from ..store.readiness import (
    ACCEPTED_SQL,
    CURRENT_SQL,
    MISSING_DOCUMENTS_SQL,
    NEWER_CV_SQL,
    READY_SQL,
    readiness,
    waiting_cvs,
)
from .outcomes import (
    APPLICATIONS_WITH_REMINDERS,
    APPOINTMENT_SQL,
    no_reply_cutoff,
    reminder_parameters,
    replies_of,
    reply_summaries,
    today,
)
from .shortlist import EMPTY_SQL

STAGES = ("shortlisted", "applied", "interview", "offer", "closed")

# The words that name a stage in a search: "interview" finds the interviews.
APPLICATION_STATES = {
    **{stage: f"app.status='{stage}'" for stage in STAGES},
    "ready": READY_SQL,
}

REQUIREMENT_COUNTS_SQL = (
    "(SELECT count(*) FROM json_each(app.requirements) r WHERE NOT coalesce(json_extract(r.value,'$.resolved'),0)) AS open_requirements,"
    "(SELECT count(*) FROM json_each(app.requirements) r WHERE NOT coalesce(json_extract(r.value,'$.resolved'),0) AND json_extract(r.value,'$.blocking')) AS blocking_requirements"
)

# Applied, without a reply, sent before the cutoff of the no-reply period.
REPLY_OVERDUE_SQL = (
    "(app.status='applied' AND app.applied_at IS NOT NULL AND app.applied_at<? "
    "AND NOT EXISTS(SELECT 1 FROM replies r WHERE r.application_id=app.id))"
)


def on_street(row):
    """Keep accepted and undated records visible, otherwise show seven days of closures."""
    return (
        row["status"] != "closed"
        or row["outcome"] == "accepted"
        or not row["closed_on"]
        or row["closed_on"] > today(days_ago=7)
    )


class ApplicationReads:
    """Reading applications and their recorded events."""

    def get_application(self, application_id, compact_job=False, *, conn=None):
        """Read one application with the same reminders and readiness as the list."""
        with nullcontext(conn) if conn else self.db.connect() as connection:
            if conn is None:
                connection.execute("BEGIN")
            params, _ = reminder_parameters(connection)
            raw = connection.execute(
                f"SELECT app.*,{REQUIREMENT_COUNTS_SQL},{EMPTY_SQL} AS empty FROM {APPLICATIONS_WITH_REMINDERS} WHERE app.id=?",
                (*params, application_id),
            ).fetchone()
            if not raw:
                missing("Application")
            row = dict(raw)
            row.update(readiness(connection, [row])[application_id])
            row["replies"] = replies_of(connection, [application_id])[application_id]
            row.update(reply_summaries(connection, [application_id])[application_id])
            row["job"] = (
                self.job_summary(row["job_id"], connection)
                if compact_job
                else self.get_job(row["job_id"])
            )
            row["documents_count"] = connection.execute(
                f"SELECT count(*) FROM documents d WHERE application_id=? AND {ACCEPTED_SQL.format(doc='d')}",
                (application_id,),
            ).fetchone()[0]
            row["cv_writing"] = self._writing(connection, [application_id]).get(application_id)
            row["preparation"] = self._application_preparation(connection, [application_id])[
                application_id
            ]
            pinned = self.pinned_application_notes(connection, [application_id])[application_id]
        row = decode_record(row, ("questions", "answers", "requirements", "required_documents"))
        row["from_shortlist"] = bool(row["from_shortlist"])
        row["empty"] = bool(row["empty"])
        row["pinned_note"] = pinned
        row["on_street"] = on_street(row)
        row["stage"] = row.pop("status")
        return row

    def _writing(self, conn, ids):
        """What became of the last press per application, or the CV that still waits after it.

        A run that chai cut off by closing did not work either. A later CV settles both.
        """
        active = getattr(getattr(self, "helper", None), "writing", None)
        rows = conn.execute(
            f"""
            SELECT id,application_id,CASE WHEN code='restarted' THEN 'failed' ELSE state END,
              {NEWER_CV_SQL}
            FROM preparation_runs run
            WHERE application_id IN (SELECT value FROM json_each(?))
            ORDER BY started_at DESC,rowid DESC
        """,
            (encode(ids),),
        )
        waiting = waiting_cvs(conn, ids)
        result = {}
        for run, app, state, settled in rows:
            if state == "running" and (not active or run != active[0]):
                state = "failed"
            if state != "running" and app in waiting:
                state = "review"
            shown = state in ("running", "review") or (state == "failed" and not settled)
            result.setdefault(app, state if shown else None)
        return result

    @staticmethod
    def _application_preparation(connection, application_ids):
        """Current revisions by kind: how many, and how many are complete (PDF stored)."""
        result = {identifier: [] for identifier in application_ids}
        if not application_ids:
            return result
        placeholders = ",".join("?" for _ in application_ids)
        rows = connection.execute(
            "SELECT d.application_id,d.kind,COUNT(*) AS revisions,"
            "SUM(EXISTS(SELECT 1 FROM files f WHERE f.document_id=d.id AND f.media_type='application/pdf')) AS complete "
            f"FROM documents d WHERE d.application_id IN ({placeholders}) "
            f"AND {CURRENT_SQL} "
            "GROUP BY d.application_id,d.kind ORDER BY d.kind",
            application_ids,
        )
        for row in rows:
            item = dict(row)
            result[item.pop("application_id")].append(item)
        return result

    def list_applications(
        self,
        stage=None,
        limit=100,
        offset=0,
        q="",
        outcome=None,
        company=None,
        sort="relevance",
        job_id=None,
        needs=None,
        applied_since=None,
        applied_until=None,
        ready=None,
        source=None,
        priority=None,
        has_deadline=None,
        deadline_since=None,
        deadline_until=None,
    ):
        """List applications with filtered stage counts and workspace reminder totals."""
        conditions, args = [], []
        if needs == "reply_overdue":
            conditions.append(REPLY_OVERDUE_SQL)
        elif needs in ("ask_again", "close"):
            conditions.append("app.reminder=?")
            args.append(needs)
        elif needs == "documents":
            conditions.append(f"app.status='shortlisted' AND {MISSING_DOCUMENTS_SQL}")
        elif needs is not None:
            raise DomainError(
                422, "application_needs", "Choose documents, reply_overdue, ask_again or close."
            )
        for column, value, operator in (
            ("applied_at", applied_since, ">="),
            ("applied_at", applied_until, "<="),
            ("deadline", deadline_since, ">="),
            ("deadline", deadline_until, "<="),
        ):
            if value:
                conditions.append("app." + column + operator + "?")
                args.append(value)
        if job_id is not None:
            conditions.append("app.job_id=?")
            args.append(job_id)
        if outcome:
            if outcome not in OUTCOMES:
                raise DomainError(422, "application_outcome", "Choose a valid application outcome.")
            conditions.append("app.outcome=?")
            args.append(outcome)
        if company:
            conditions.append("j.company=?")
            args.append(company)
        if source:
            conditions.append(JOB_SOURCE_SQL + "=?")
            args.append(source)
        if priority is not None:
            conditions.append("app.priority=?")
            args.append(priority)
        if has_deadline is not None:
            conditions.append("app.deadline IS " + ("NOT NULL" if has_deadline else "NULL"))
        # As jobs are searched, plus the application's stage and its pinned note.
        found = search_sql(q, APPLICATION_STATES, notes=True)
        if found:
            conditions.append(found[0])
            args.extend(found[1])
        # Stage counts follow every filter but the stage itself.
        counted = " WHERE " + " AND ".join(conditions) if conditions else ""
        counted_args = list(args)
        if ready is not None:
            conditions.append(("" if ready else "NOT ") + READY_SQL)
        if stage:
            if stage == "ready":
                conditions.append(READY_SQL)
            elif stage in STAGES:
                conditions.append("app.status=?")
                args.append(stage)
            else:
                raise DomainError(422, "application_stage", "Choose a valid application stage.")
        where = " WHERE " + " AND ".join(conditions) if conditions else ""
        base = f" FROM {APPLICATIONS_WITH_REMINDERS} JOIN jobs j ON j.id=app.job_id"
        order = {
            "newest": "app.created_at DESC",
            "oldest": "app.created_at ASC",
            # Papers and notes have their own history and leave app.updated_at alone.
            "activity": "coalesce((SELECT max(e.created_at) FROM events e "
            "WHERE e.application_id=app.id AND e.actor<>'system' AND "
            "(e.kind IN ('application_created','application_updated','cv_started','cv_stopped') "
            "OR e.subject_type IN ('note','reply','document','file'))),app.created_at) DESC",
            "company": "j.company,j.title",
            "stage": "app.status,app.updated_at DESC",
            "applied": "app.applied_at DESC",
            # Undated or unprioritized attempts follow the planned ones.
            "deadline": "app.deadline IS NULL,app.deadline,app.priority IS NULL,app.priority,app.created_at",
            "priority": "app.priority IS NULL,app.priority,app.deadline IS NULL,app.deadline,app.updated_at DESC",
            # Interviews and offers with their day, Ready, Shortlisted with a deadline, due
            # reminders (longest quiet first), the rest.
            "needs": f"CASE WHEN {APPOINTMENT_SQL} IS NOT NULL THEN 0 WHEN {READY_SQL} THEN 1 "
            "WHEN app.status='shortlisted' AND app.deadline IS NOT NULL THEN 2 "
            "WHEN app.reminder IS NOT NULL THEN 3 ELSE 4 END,"
            f"{APPOINTMENT_SQL},"
            "CASE WHEN app.reminder IS NOT NULL THEN app.quiet_since END,"
            "app.deadline IS NULL,app.deadline,app.priority IS NULL,app.priority,"
            "CASE WHEN app.status='shortlisted' THEN app.created_at END,app.created_at DESC",
        }.get(sort, "app.updated_at DESC")
        order_args = []
        # relevance: with words to search, the best matches first, then the latest updated.
        if found and sort == "relevance":
            order, order_args = found[2] + "," + order, found[3]
        with self.db.connect() as connection:
            connection.execute("BEGIN")
            params, no_reply = reminder_parameters(connection)
            cutoff = no_reply_cutoff(no_reply["days"])
            prefix = (*params, cutoff) if needs == "reply_overdue" else params
            args = [*prefix, *args]
            counted_args = [*prefix, *counted_args]
            projection = "app.id,app.job_id,app.status,app.outcome,app.version,app.applied_at,app.created_at,app.updated_at,app.concluded_on,app.closed_on,"
            projection += "app.priority,app.deadline,app.salary,app.required_documents,"
            projection += f"app.building,{EMPTY_SQL} AS empty,"
            projection += "app.requirements,app.asked_again_on,app.snoozed_until,app.quiet_since,"
            projection += "app.news_on,app.news_due,app.quiet_days,app.ask_again_on,app.close_on,app.reminder,"
            projection += f"{REQUIREMENT_COUNTS_SQL},"
            projection += f"(SELECT count(*) FROM documents d WHERE application_id=app.id AND {ACCEPTED_SQL.format(doc='d')}) AS documents_count,"
            projection += self._job_columns()
            rows = connection.execute(
                "SELECT "
                + projection
                + base
                + where
                + " ORDER BY "
                + order
                + ",app.id LIMIT ? OFFSET ?",
                (*args, *order_args, min(max(int(limit), 1), 200), max(int(offset), 0)),
            ).fetchall()
            total = connection.execute("SELECT count(*)" + base + where, args).fetchone()[0]
            counts = dict.fromkeys(STAGES, 0)
            for row in connection.execute(
                "SELECT app.status,count(*) n" + base + counted + " GROUP BY app.status",
                counted_args,
            ):
                counts[row["status"]] = row["n"]
            counts["ready"] = connection.execute(
                "SELECT count(*)"
                + base
                + (counted + " AND " if counted else " WHERE ")
                + READY_SQL,
                counted_args,
            ).fetchone()[0]
            sources = [
                row[0]
                for row in connection.execute(
                    f"SELECT DISTINCT {JOB_SOURCE_SQL}{base}{counted} ORDER BY 1", counted_args
                )
            ]
            identifiers = [row["id"] for row in rows]
            ready = readiness(connection, rows)
            writing = self._writing(connection, identifiers)
            preparation = self._application_preparation(connection, identifiers)
            answers = reply_summaries(connection, identifiers)
            ask_due, close_due = connection.execute(
                "SELECT count(*) FILTER (WHERE reminder='ask_again'),"
                f"count(*) FILTER (WHERE reminder='close') FROM {APPLICATIONS_WITH_REMINDERS}",
                params,
            ).fetchone()
            no_reply["overdue"] = connection.execute(
                "SELECT count(*) FROM applications app WHERE " + REPLY_OVERDUE_SQL, (cutoff,)
            ).fetchone()[0]
        items, now_told = [], self._told_now()
        for raw in rows:
            item = decode_record(
                {key: value for key, value in dict(raw).items() if not key.startswith("j_")},
                ("required_documents",),
            )
            item.pop("requirements")
            item["empty"] = bool(item["empty"])
            item.update(ready[item["id"]])
            item["job"] = self._compact_job(raw, now_told)
            item["cv_writing"] = writing.get(item["id"])
            item["preparation"] = preparation[item["id"]]
            item.update(answers[item["id"]])
            item["on_street"] = on_street(item)
            item["stage"] = item.pop("status")
            items.append(item)
        return {
            "items": items,
            "total": total,
            "limit": limit,
            "offset": offset,
            "stage_counts": counts,
            "ask_again_due": ask_due,
            "close_due": close_due,
            "no_reply": no_reply,
            "sources": sources,
        }
