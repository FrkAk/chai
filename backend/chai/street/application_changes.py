"""Application changes: one open attempt per job, stages, the stamp Applied and its undo, deletion."""

import json
import math
from contextlib import nullcontext
from typing import get_args

from ..actors import current_actor, require_owner
from ..common import check_version, encode, new_id, now
from ..dates import local_day
from ..errors import DomainError, conflict, missing
from ..models import ApplicationFields, ApplicationInput, ApplicationPatch, Building
from ..store import chats, events
from ..store.db import STOP_CHAT, collect_unused
from ..store.idempotency import fingerprint, remember, replay
from ..store.readiness import DEFAULT_REQUIRED, canonical_documents
from .outcomes import today

# Columns stored as JSON text.
STRUCTURED = {"questions", "answers", "requirements", "required_documents"}


def next_building(conn):
    """Choose the least used building in order, excluding the previous start."""
    counts = dict.fromkeys(get_args(Building), 0)
    counts.update(conn.execute("SELECT building,count(*) FROM applications GROUP BY building"))
    latest = conn.execute(
        "SELECT building FROM applications ORDER BY created_at DESC,id DESC LIMIT 1"
    ).fetchone()
    if latest:
        del counts[latest["building"]]
    return min(counts, key=counts.get)


class ApplicationChanges:
    """Creating, progressing and deleting applications."""

    def delete_application(self, application_id, expected_version, collect=True):
        """Delete an application; a shortlisted job left without any returns to New."""
        with self.db.transaction() as connection:
            row = connection.execute(
                "SELECT * FROM applications WHERE id=?", (application_id,)
            ).fetchone()
            check_version(row, expected_version)
            self.remove_application(connection, row, collect=collect)
            job = connection.execute(
                "SELECT * FROM jobs WHERE id=? AND triage='shortlisted' AND NOT EXISTS("
                "SELECT 1 FROM applications WHERE job_id=jobs.id)",
                (row["job_id"],),
            ).fetchone()
            if job is not None:
                self._triage(connection, job, "new", current_actor())
        return {"deleted": True, "id": application_id}

    def remove_application(self, connection, row, collect=True):
        """Delete one application row with its owned records and grants, recording it."""
        application_id = row["id"]
        owned = "SELECT id FROM documents WHERE application_id=?"
        owned_files = "SELECT id FROM files WHERE document_id IN (SELECT id FROM documents WHERE application_id=?)"
        connection.execute(
            "DELETE FROM transfer_grants WHERE json_extract(payload,'$.owner_id') IN ("
            + owned
            + ") OR json_extract(payload,'$.file_id') IN ("
            + owned_files
            + ")",
            (application_id,) * 2,
        )
        connection.execute("DELETE FROM applications WHERE id=?", (application_id,))
        if collect:
            collect_unused(connection)
        events.record(
            connection,
            "application_deleted",
            subject=("application", application_id),
            payload={"application_id": application_id},
            job_id=row["job_id"],
        )

    def create_application(self, value):
        """Start an application in stage Shortlisted; its job becomes shortlisted."""
        value = (
            value if isinstance(value, ApplicationInput) else ApplicationInput.model_validate(value)
        )
        digest = fingerprint(value)
        with self.db.transaction() as c:
            replayed = replay(c, "applications", value.idempotency_key, digest)
            if replayed:
                return self.get_application(replayed)
            job = c.execute("SELECT * FROM jobs WHERE id=?", (value.job_id,)).fetchone()
            if not job:
                missing("Job")
            if job["triage"] == "dismissed":
                conflict("Take the job back before starting an application.")
            self._check_active_application(c, value.job_id)
            self.validate_answers([q.model_dump() for q in value.questions], {})
            record_id = self.insert_application(
                c,
                value.job_id,
                questions=[q.model_dump() for q in value.questions],
                priority=value.priority,
                deadline=value.deadline,
                requirements=self.normalize_requirements(
                    [r.model_dump() for r in value.requirements]
                ),
                required_documents=value.required_documents,
                salary=value.salary,
            )
            remember(c, "applications", value.idempotency_key, digest, record_id)
            if job["triage"] != "shortlisted":
                self._triage(c, job, "shortlisted", current_actor())
        return self.get_application(record_id)

    def insert_application(
        self,
        conn,
        job_id,
        *,
        questions=(),
        priority=None,
        deadline=None,
        requirements=(),
        required_documents=DEFAULT_REQUIRED,
        from_shortlist=False,
        salary=None,
    ):
        """Insert a Shortlisted application with its creation event; returns its id."""
        record_id, stamp = new_id(), now()
        conn.execute(
            "INSERT INTO applications(id,job_id,questions,priority,deadline,requirements,"
            "required_documents,from_shortlist,salary,created_at,updated_at,building) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                record_id,
                job_id,
                encode(list(questions)),
                priority,
                deadline,
                encode(list(requirements)),
                encode(canonical_documents(required_documents)),
                int(from_shortlist),
                salary,
                stamp,
                stamp,
                next_building(conn),
            ),
        )
        payload = {"status": "shortlisted"}
        if from_shortlist:
            payload["by"] = "shortlist"
        events.record(
            conn, "application_created", payload=payload, job_id=job_id, application_id=record_id
        )
        return record_id

    @staticmethod
    def _check_active_application(connection, job_id, excluding=None):
        active = connection.execute(
            "SELECT id,status FROM applications WHERE job_id=? AND status<>'closed' AND (? IS NULL OR id<>?) LIMIT 1",
            (job_id, excluding, excluding),
        ).fetchone()
        if active:
            raise DomainError(
                409,
                "application_in_progress",
                f"This job already has an active application ({active['id']}). Continue it or close it before starting another.",
                {"application_id": active["id"], "stage": active["status"]},
            )

    def update_application(self, application_id, value, *, connection=None):
        """Change an application. A batch can move the stage or add a reply without a version."""
        value = (
            value
            if isinstance(value, ApplicationFields)
            else ApplicationPatch.model_validate(value)
        )
        changes = value.model_dump(exclude_unset=True, exclude={"expected_version", "reply"})
        if "stage" in changes:  # stored in the column status
            changes["status"] = changes.pop("stage")
        reply = value.reply
        with nullcontext(connection) if connection else self.db.transaction() as c:
            row = c.execute("SELECT * FROM applications WHERE id=?", (application_id,)).fetchone()
            if row is None:
                missing("Application")
            check_version(row, getattr(value, "expected_version", None))
            moved = self.reply_stage(c, row, reply, changes)
            status = changes.get("status") or row["status"]
            transition = {"from": row["status"], "to": status} if moved else {}
            if row["status"] == "closed" and status != "closed":
                # Reopening starts the application again, with the rules of a start.
                job = c.execute("SELECT * FROM jobs WHERE id=?", (row["job_id"],)).fetchone()
                if job["triage"] == "dismissed":
                    conflict("Take the job back before reopening its application.")
                self._check_active_application(c, row["job_id"], excluding=application_id)
                if job["triage"] != "shortlisted":
                    self._triage(c, job, "shortlisted", current_actor())
                    if moved:
                        transition["shortlisted_version"] = job["version"] + 1
            self._check_outcome(row, status, changes)
            # An undated acceptance can be the only record of sending.
            if (
                not row["applied_at"]
                and row["outcome"] == "accepted"
                and changes["outcome"] != "accepted"
            ):
                require_owner("undo the stamp Applied")
            if status == "shortlisted" and row["status"] != "shortlisted":
                self._undo_applied(c, row, changes)
            questions = (
                changes.get("questions")
                if changes.get("questions") is not None
                else json.loads(row["questions"])
            )
            answers = (
                changes.get("answers")
                if changes.get("answers") is not None
                else json.loads(row["answers"])
            )
            self.validate_answers(questions, answers)
            if "requirements" in changes:
                # Store every requirement field, including defaults the caller omitted.
                changes["requirements"] = self.normalize_requirements(
                    [item.model_dump() for item in value.requirements]
                )
            if "required_documents" in changes:
                changes["required_documents"] = canonical_documents(changes["required_documents"])
            stamp = not row["applied_at"] and (
                (status != row["status"] and status in {"applied", "interview", "offer"})
                or (changes["outcome"] == "accepted" and row["outcome"] != "accepted")
            )
            if stamp and status != row["status"] and "applied_at" not in changes:
                # The stamp Applied: the time defaults to now and stays editable.
                changes["applied_at"] = now()
            sent = changes.get("applied_at", row["applied_at"])
            if stamp or sent != row["applied_at"]:
                require_owner("mark an application applied or change when it was sent")
                if sent:
                    c.execute(
                        STOP_CHAT + " AND application_id=?",
                        (application_id,),
                    )
                    chats.leave_talk(c, application_id)
            self._update_reminders(c, row, changes, status, sent, reply)
            if changes["outcome"] == "no_response" and not sent:
                raise DomainError(
                    409,
                    "application_not_sent",
                    "Only an application recorded as sent can be closed as no reply.",
                )
            actual = {}
            for key, val in changes.items():
                if key == "status" and val is None:
                    continue
                structured = key in STRUCTURED
                previous = json.loads(row[key]) if structured else row[key]
                if previous != val:
                    actual[key] = encode(val) if structured else val
            reply_changed = reply is not None
            if actual or reply_changed:
                c.execute(
                    "UPDATE applications SET "
                    + "".join(k + "=?," for k in actual)
                    + "version=version+1,updated_at=? WHERE id=?",
                    (*actual.values(), now(), application_id),
                )
            # A reply that moves the stage is one change: its own event names the stage.
            fields = [key for key in actual if not (moved and key in moved)]
            if fields:
                events.record(
                    c,
                    "application_updated",
                    payload={
                        "from": row["status"],
                        "to": row["status"] if moved else status,
                        "fields": fields,
                    },
                    job_id=row["job_id"],
                    application_id=application_id,
                )
            if reply_changed:
                if (
                    reply.remove
                    and row["status"] != "closed"
                    and changes["outcome"] == "no_response"
                ):
                    # Restore New only if this reply reopened the attempt and the job is unchanged.
                    job = c.execute(
                        "SELECT j.* FROM jobs j JOIN events e ON e.job_id=j.id "
                        "WHERE j.id=? AND e.application_id=? AND e.kind='reply_added' AND e.subject_id=? "
                        "AND j.version=json_extract(e.payload,'$.shortlisted_version') "
                        "AND j.triage='shortlisted'",
                        (row["job_id"], application_id, reply.id),
                    ).fetchone()
                    if job:
                        self._triage(c, job, "new", current_actor())
                self.write_reply(c, row, reply, transition)
            return self.get_application(application_id, compact_job=True, conn=c)

    @staticmethod
    def _update_reminders(conn, row, changes, status, sent, reply):
        """Validate owner actions and invalidate pauses on new activity."""
        if changes.keys() & {"asked_again_on", "snoozed_until", "news_on"}:
            require_owner("record a follow-up or pause reminders")
        if not sent:
            if (
                changes.get("asked_again_on")
                or changes.get("snoozed_until")
                or changes.get("news_on")
            ):
                raise DomainError(409, "application_not_sent", "Record sending before a follow-up.")
            changes.update(asked_again_on=None, snoozed_until=None, news_on=None)
            return
        asked = changes.get("asked_again_on")
        pause = changes.get("snoozed_until")
        # A closed no-response record can retain a pause until it is reopened.
        if status != "applied" and (
            asked or changes.get("news_on") or (pause and changes["outcome"] != "no_response")
        ):
            raise DomainError(409, "application_stage", "Reminders apply only while Applied.")
        if asked and asked < local_day(sent):
            raise DomainError(422, "asked_again_on", "Use the sending day or a later day.")
        if not row["snoozed_until"] or "snoozed_until" in changes:
            return
        if (asked and asked != row["asked_again_on"]) or (reply and reply.id is None):
            changes["snoozed_until"] = None
        elif reply and reply.date:
            latest = conn.execute(
                "SELECT max(date) FROM replies WHERE application_id=?", (row["id"],)
            ).fetchone()[0]
            if latest and reply.date > latest:
                changes["snoozed_until"] = None

    @staticmethod
    def _check_outcome(row, status, changes):
        """An outcome belongs to a Closed application; no_response has its concluded day."""
        if status == "closed":
            outcome = changes.get("outcome", row["outcome"])
            if not outcome:
                raise DomainError(
                    422, "application_outcome", "Choose an outcome when closing an application."
                )
            changes["outcome"] = outcome
        else:
            if changes.get("outcome"):
                raise DomainError(
                    422, "application_outcome", "Close the application to record an outcome."
                )
            changes["outcome"] = None
        concluded = changes.get("concluded_on")
        closed = changes.get("closed_on")
        if concluded and (
            changes["outcome"] != "no_response" or ("closed_on" in changes and closed != concluded)
        ):
            raise DomainError(
                422,
                "application_concluded_on",
                "concluded_on must match closed_on and applies only to no_response.",
            )
        if status != "closed":
            if closed or changes.get("closing_note"):
                raise DomainError(
                    422,
                    "application_closed",
                    "Close the application to date or explain its closing.",
                )
            changes.update(closed_on=None, closing_note=None)
        else:
            default_day = row["closed_on"] if row["status"] == "closed" else today()
            changes.setdefault("closed_on", concluded or default_day)
        changes["concluded_on"] = (
            changes["closed_on"] if changes["outcome"] == "no_response" else None
        )

    @staticmethod
    def _undo_applied(conn, row, changes):
        """Return to Shortlisted without replies. Only the owner can undo sending."""
        if row["status"] != "closed":
            require_owner("undo the stamp Applied")
        elif current_actor().is_agent and not row["applied_at"]:
            # A missing date says nothing about sending. Look past edits made while closed.
            move = conn.execute(
                "SELECT json_extract(payload,'$.from') AS previous, "
                "json_extract(payload,'$.to') AS stage "
                "FROM events WHERE application_id=? AND kind IN ('application_updated','reply_added') "
                "AND previous<>stage ORDER BY rowid DESC LIMIT 1",
                (row["id"],),
            ).fetchone()
            if not move or tuple(move) != ("shortlisted", "closed"):
                require_owner("undo the stamp Applied")
        replies = conn.execute(
            "SELECT count(*) FROM replies WHERE application_id=?", (row["id"],)
        ).fetchone()[0]
        if replies:
            raise DomainError(
                409,
                "application_has_replies",
                "This application has employer replies, so it cannot go back to Shortlisted. "
                "Remove a reply recorded by mistake first.",
                {"replies": replies},
            )
        if changes.get("applied_at"):
            raise DomainError(
                422,
                "application_applied_at",
                "A Shortlisted application has not been sent: omit applied_at.",
            )
        changes["applied_at"] = None

    @staticmethod
    def normalize_requirements(requirements):
        """Give each requirement a stable identifier and reject duplicate identifiers."""
        seen = set()
        for requirement in requirements:
            requirement["id"] = requirement.get("id") or new_id()[:12]
            if requirement["id"] in seen:
                raise DomainError(422, "requirement_id", "Requirement IDs must be unique.")
            seen.add(requirement["id"])
        return requirements

    @staticmethod
    def validate_answers(questions, answers):
        """Check answers against the form, counting UTF-16 units like the browser."""
        if not isinstance(questions, list) or not isinstance(answers, dict):
            raise DomainError(
                422, "answer_state", "Questions must be an array and answers an object."
            )
        by_id = {q["id"]: q for q in questions}
        if len(by_id) != len(questions):
            raise DomainError(422, "question_id", "Question IDs must be unique.")
        for key, answer in answers.items():
            if key not in by_id:
                raise DomainError(
                    422, "answer_question", "An answer references an unknown question."
                )
            question = by_id[key]
            if answer is None:
                continue
            kind = question.get("type", "text")
            if kind == "number" and (
                isinstance(answer, bool)
                or not isinstance(answer, (int, float))
                or not math.isfinite(answer)
            ):
                raise DomainError(422, "answer_number", "A numeric answer must be a finite number.")
            if kind == "text" and not isinstance(answer, str):
                raise DomainError(422, "answer_text", "A text answer must be text.")
            if question.get("type") == "choice" and answer not in question.get("options", []):
                raise DomainError(422, "answer_choice", "Select one of the listed choices.")
            if question.get("type") == "boolean" and not isinstance(answer, bool):
                raise DomainError(422, "answer_boolean", "A yes/no answer must be true or false.")
            limit = question.get("max_length")
            if limit and len(str(answer).encode("utf-16-le")) > 2 * limit:
                raise DomainError(
                    422, "answer_length", f"Answer exceeds the limit for {question['label']}."
                )
