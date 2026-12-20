"""The shortlist starts the application: one verb for "I want this job".

Triage to ``shortlisted`` starts an application in stage Shortlisted when the job
has no open one (``from_shortlist``), in the triage's transaction; the partial
unique index ``applications_active_job`` keeps one open application per job under
concurrent calls. Undoing the shortlist (back to ``new`` or ``dismissed``) deletes
that application only while it is still empty; otherwise it is refused with
``application_has_work`` naming what exists. Closing an application never changes
its job's triage.
"""

import json

from ..common import encode
from ..dates import deadline_day
from ..errors import DomainError
from ..store.readiness import DEFAULT_REQUIRED
from .outcomes import today

# Whether somebody changed the field {field} of the application row aliased app.
_EDITED = (
    "EXISTS(SELECT 1 FROM events e, json_each(e.payload,'$.fields') field "
    "WHERE e.application_id=app.id AND e.kind='application_updated' AND field.value='{field}')"
)

# The names in application_has_work and their tests for an application row aliased app.
WORK = {
    "started_separately": "NOT app.from_shortlist",
    "stage": "app.status<>'shortlisted'",
    "applied_at": "app.status='shortlisted' AND app.applied_at IS NOT NULL",
    "documents": "EXISTS(SELECT 1 FROM documents WHERE application_id=app.id)",
    "chat": "EXISTS(SELECT 1 FROM chat_messages WHERE application_id=app.id)",
    "notes": "EXISTS(SELECT 1 FROM notes WHERE application_id=app.id)",
    "replies": "EXISTS(SELECT 1 FROM replies WHERE application_id=app.id)",
    "requirements": "json_array_length(app.requirements)>0",
    "questions": "json_array_length(app.questions)>0",
    "answers": "EXISTS(SELECT 1 FROM json_each(app.answers))",
    "priority": "app.priority IS NOT NULL",
    "salary": "app.salary IS NOT NULL",
    # An application that started with another default has no edit.
    "required_documents": (
        f"app.required_documents<>'{encode(DEFAULT_REQUIRED)}' AND "
        + _EDITED.format(field="required_documents")
    ),
    # A deadline copied at shortlist time has no edit, even if the ad later changes.
    "deadline": _EDITED.format(field="deadline"),
}
EMPTY_SQL = "NOT (" + " OR ".join(WORK.values()) + ")"


class Shortlist:
    """Starting and undoing the application of a shortlisted job."""

    def start_from_shortlist(self, conn, job):
        """Start a Shortlisted application unless the job has an open one."""
        if conn.execute(
            "SELECT 1 FROM applications WHERE job_id=? AND status<>'closed'", (job["id"],)
        ).fetchone():
            return None
        deadline = deadline_day(json.loads(job["metadata"]).get("application_deadline"))
        if deadline and deadline < today():
            deadline = None
        return self.insert_application(conn, job["id"], from_shortlist=True, deadline=deadline)

    @staticmethod
    def application_work(conn, application):
        """What an application holds beyond its start: names of the records it has."""
        flags = conn.execute(
            f"SELECT {','.join(WORK.values())} FROM applications app WHERE app.id=?",
            (application["id"],),
        ).fetchone()
        return [name for name, present in zip(WORK, flags, strict=True) if present]

    def leave_shortlist(self, conn, job_id):
        """Undo a shortlist: delete the open application it started while it is empty."""
        application = conn.execute(
            "SELECT * FROM applications WHERE job_id=? AND status<>'closed'", (job_id,)
        ).fetchone()
        if application is None:
            return
        work = self.application_work(conn, application)
        if work:
            raise DomainError(
                409,
                "application_has_work",
                "This job's application has work in it, so the shortlist cannot be undone. "
                "Close the application first, or the owner deletes it in the dashboard.",
                {
                    "application_id": application["id"],
                    "stage": application["status"],
                    "work": work,
                },
            )
        self.remove_application(conn, application)
