"""workspace_context: what an agent reads before it decides or writes, in one compact result.

One read returns the workspace identity, queue counts, settings, the profile, the
five Preferences sections, a summary of each career entry, the templates, the
shipped skills and ``feedback``: the owner's own changes, since this token's
previous ``workspace_context`` read, that touched agent work (a job an agent
triaged and the owner moved, a job an agent marked as not relevant and the owner
kept, an application an agent worked on and the owner moved or answered, a
revision an agent made and the owner deleted, any Preferences edit).
``api_tokens.context_read_at`` keeps the time of the previous read;
``feedback_since`` replaces it. The dashboard reads the same operation over REST
(without a token there is no previous read, so no feedback unless asked).
"""

import json
import os
from typing import Literal

from pydantic import Field

from .. import __version__
from ..access import readable
from ..actors import current_actor
from ..career.answers import questions
from ..career.background import numbered, view
from ..career.preferences import read_sections, settings_record, waiting_rules
from ..common import now, visible_text
from ..jobs.discovery.runs import FAILING_SOURCES_SQL
from ..jobs.judging.person import person, search_lines
from ..language_signals import spoken_line
from ..models import Input, Since
from ..store.events import label
from ..store.readiness import MISSING_DOCUMENTS_SQL
from ..street.outcomes import today

SUMMARY_CHARS = 200
FEEDBACK_LIMIT = 30
UPLOAD = (
    "Files are bytes over HTTP: PUT them to a grant's url with its headers (a shell with "
    "curl), GET downloads the same way."
)


class ContextQuery(Input):
    include: list[Literal["background", "career_full", "questions", "templates_full"]] = Field(
        default_factory=list,
        description="background: Profile without its name fields, years counted; career_full: full narratives and approved highlights; questions: from an old CV; templates_full: TeX and guidance.",
    )
    feedback_since: Since | None = Field(
        default=None, description="Owner corrections since then (default: your previous read)."
    )


def _dates(value):
    """A career entry's dates as one short text: 2021-03..2024-06, 2022..present or 2020."""
    if not value:
        return None
    dates = json.loads(value)
    if dates.get("kind") == "single":
        return dates.get("start")
    end = "present" if dates.get("current") else dates.get("end")
    return f"{dates.get('start')}..{end}"


# Owner changes that answer agent work, by kind; ``{agent}`` is the agent's earlier change.
FEEDBACK_SQL = """
SELECT e.*, j.title AS job_title, j.company AS job_company,
 CASE WHEN e.kind='triage_changed' THEN (SELECT p.actor||char(31)||p.payload FROM events p
  WHERE p.job_id=e.job_id AND p.kind='triage_changed' AND p.created_at<e.created_at
  ORDER BY p.created_at DESC,p.rowid DESC LIMIT 1)
 WHEN e.kind='verdict_kept' THEN (SELECT json_extract(e.payload,'$.judged_by') FROM job_verdicts v
  WHERE v.job_id=e.job_id AND v.kept_at<=e.created_at AND j.dismissed_by IS NOT 'owner'
  AND json_extract(e.payload,'$.judged_by') LIKE 'agent:%')
 WHEN e.kind='document_deleted' THEN (SELECT p.actor FROM events p WHERE p.kind='document_created'
  AND p.subject_type='document' AND p.subject_id=e.subject_id AND p.actor LIKE 'agent:%' LIMIT 1)
 WHEN e.application_id IS NOT NULL THEN (SELECT p.actor FROM events p
  WHERE p.application_id=e.application_id AND p.actor LIKE 'agent:%' AND p.created_at<e.created_at
  ORDER BY p.created_at DESC,p.rowid DESC LIMIT 1)
 END AS earlier
FROM events e LEFT JOIN jobs j ON j.id=e.job_id
WHERE e.actor='owner' AND e.created_at>? AND e.kind IN ('triage_changed','application_updated',
 'reply_added','reply_edited','reply_removed','verdict_kept','document_deleted','preferences_updated')
ORDER BY e.created_at DESC,e.rowid DESC
"""


def _feedback_item(row):
    payload = json.loads(row["payload"] or "{}")
    kind, earlier, reason = row["kind"], row["earlier"], None
    if kind == "preferences_updated":
        section = payload.get("section")
        return {
            "at": row["created_at"],
            "what": f"edited Preferences {section}",
            "subject": {"type": "preferences", "id": section},
        }
    if kind == "triage_changed":
        actor, _, previous = (earlier or "").partition(chr(31))
        if not actor.startswith("agent:"):
            return None
        earlier = actor
        reason = json.loads(previous or "{}").get("reason")
        what = f"moved the job from {payload.get('from')} to {payload.get('to')}"
    elif not earlier:
        return None
    elif kind == "verdict_kept":
        what = "kept a job marked as not relevant"
    elif kind == "application_updated":
        moved = payload.get("from") != payload.get("to")
        what = (
            f"moved the application from {payload.get('from')} to {payload.get('to')}"
            if moved
            else "edited the application: " + ", ".join(payload.get("fields") or [])
        )
    elif kind == "reply_added":
        what = f"recorded a reply ({payload.get('kind')})"
    elif kind == "document_deleted":
        what = f"deleted a {payload.get('kind')} revision"
    else:
        what = "corrected a reply" if kind == "reply_edited" else "removed a reply"
    subject = (
        {"type": "application", "id": row["application_id"]}
        if row["application_id"]
        else {"type": "job", "id": row["job_id"]}
    )
    subject["label"] = visible_text(label(row["job_title"], row["job_company"]))[:80]
    return {
        "at": row["created_at"],
        "what": what,
        "subject": subject,
        "agent": earlier,
        "reason_was": reason,
    }


class ContextService:
    def __init__(self, workspace):
        self.workspace = workspace
        self.db = workspace.db

    def context(self, value: ContextQuery | None = None, origin=None) -> dict:
        value = value or ContextQuery()
        include = set(value.include)
        ws, actor = self.workspace, current_actor()
        token_id = actor.id if actor.kind == "token" else None
        since = value.feedback_since or self._previous_read(token_id)
        with self.db.connect() as conn:
            # A language edit also advances looking_for. Read both in one snapshot.
            conn.execute("BEGIN")
            settings = settings_record(conn)
            sections = read_sections(conn)
            career = self._career(conn, full="career_full" in include)
            result = {
                "workspace": {
                    "version": __version__,
                    "origin": os.environ.get("CHAI_PUBLIC_URL") or origin,
                    "today": today(),
                    "you": actor.label,
                    "files": UPLOAD,
                },
                "counts": self._counts(conn, career),
                "settings": {
                    "ask_again_days": settings["ask_again_days"],
                    "no_reply_days": settings["no_reply_days"],
                    "spoken_languages": settings["spoken_languages"],
                    "version": settings["version"],
                },
                "profile": ws.career.get_profile(),
                "preferences": {
                    section["section"]: {"version": section["version"], "items": section["items"]}
                    for section in sections
                },
                "career": career,
                "templates": self._templates(conn, full="templates_full" in include),
            }
            if line := spoken_line(settings["spoken_languages"]):
                result["settings"]["spoken_line"] = line
            if "background" in include:
                result["background"] = view(conn)["text"]
                told = person(conn)
                lines = search_lines(
                    numbered(result["background"]), told["looking_for"], told["ruled_out"]
                )
                result["job_lines"] = [f"{n} {line}" for n, line in lines.items()]
                result["decisions"] = told["examples"]
                result["person_version"] = told["person_version"]
            if "questions" in include:
                result["questions"] = questions(conn)
            result["feedback"] = self._feedback(conn, since) if since else []
            if len(result["feedback"]) > FEEDBACK_LIMIT:
                # More matched than one read lists: feedback_since pages to the earlier ones.
                result["feedback"] = result["feedback"][:FEEDBACK_LIMIT]
                result["feedback_more"] = True
        if getattr(ws, "demo", False):
            # Fictional data in a temporary file, and no job site is contacted.
            result["workspace"]["demo"] = True
        collection = ws.discovery.get_collection()
        result["settings"]["collection"] = {
            "enabled": collection["enabled"],
            "version": collection["version"],
        }
        result["skills"] = [
            {"name": item["name"], "use": item["description"]} for item in ws.skills.list()
        ]
        if token_id:
            self.db.execute("UPDATE api_tokens SET context_read_at=? WHERE id=?", (now(), token_id))
        return result

    @staticmethod
    def _feedback(conn, since):
        """The newest feedback items since ``since``: one more than listed, to tell if cut."""
        items = []
        for row in conn.execute(FEEDBACK_SQL, (since,)):
            if item := _feedback_item(row):
                items.append(item)
                if len(items) > FEEDBACK_LIMIT:
                    break
        return items

    def _previous_read(self, token_id):
        if not token_id:
            return None
        row = self.db.one(
            "SELECT coalesce(context_read_at,created_at) AS at FROM api_tokens WHERE id=?",
            (token_id,),
        )
        return row["at"] if row else None

    def _counts(self, conn, career):
        """The queues, what waits for the owner's yes and the setup facts."""
        jobs = conn.execute("SELECT coalesce(sum(triage='new'),0),count(*) FROM jobs").fetchone()
        sources = conn.execute("SELECT count(*) FROM sources").fetchone()[0]
        stages = self.workspace.list_applications(limit=1)
        failing = conn.execute(f"SELECT count(*) FROM ({FAILING_SOURCES_SQL})").fetchone()[0]
        # Addresses that chai opens only after the owner started them, as the dashboard tells them.
        to_start = conn.execute(
            "SELECT count(*) FROM sources s WHERE s.enabled=0 AND s.kind IN ('auto','rss') "
            "AND s.last_run_at IS NULL "
            "AND NOT EXISTS(SELECT 1 FROM collection_runs r WHERE r.source_id=s.id)"
        ).fetchone()[0]
        missing = conn.execute(
            "SELECT count(*) FROM applications app WHERE app.status='shortlisted' AND "
            + MISSING_DOCUMENTS_SQL
        ).fetchone()[0]
        counts = stages["stage_counts"]
        return {
            "new": jobs[0],
            # As the dashboard counts it: open Shortlisted applications not yet Ready.
            "shortlisted": counts["shortlisted"] - counts["ready"],
            "ready": counts["ready"],
            "missing_documents": missing,
            "applied": counts["applied"],
            "interview": counts["interview"],
            "offer": counts["offer"],
            "reply_overdue": stages["no_reply"]["overdue"],
            "ask_again_due": stages["ask_again_due"],
            "close_due": stages["close_due"],
            "sources_failing": failing,
            # Entries and highlights that only the owner can confirm.
            "facts_to_confirm": sum(
                ("verified" not in item) + item["highlights"] - item["approved"] for item in career
            ),
            "sources_to_start": to_start,
            "rules_to_accept": len(waiting_rules(conn)),
            # Setup facts: a job or a source exists.
            "jobs": jobs[1],
            "sources": sources,
        }

    @staticmethod
    def _career(conn, full):
        narrative = "narrative" if full else f"substr(narrative,1,{SUMMARY_CHARS + 1})"
        highlights = f"FROM claims c WHERE c.knowledge_id=k.id AND {readable('claims')}"
        rows = conn.execute(
            f"SELECT k.id,k.kind,k.title,k.organization,k.dates,k.version,{narrative} AS text,"
            f"k.verified,k.visibility,(SELECT count(*) {highlights}) AS highlights,"
            f"(SELECT count(*) {highlights} AND c.approved=1) AS approved "
            f"FROM knowledge k WHERE {readable('knowledge')} ORDER BY k.position,k.created_at,k.id"
        ).fetchall()
        approved = {}
        if full:
            for row in conn.execute(
                "SELECT id,knowledge_id,text,always_include FROM claims WHERE approved=1 "
                f"AND {readable('claims')} ORDER BY position,created_at,id"
            ):
                item = {"id": row["id"], "text": row["text"]}
                if row["always_include"]:
                    item["always_include"] = True
                approved.setdefault(row["knowledge_id"], []).append(item)
        items = []
        for row in rows:
            text = row["text"] or ""
            if not full and len(text) > SUMMARY_CHARS:
                text = text[:SUMMARY_CHARS].rstrip() + "…"
            item = {
                "id": row["id"],
                "version": row["version"],
                "kind": row["kind"],
                "title": row["title"],
                "organization": row["organization"],
                "dates": _dates(row["dates"]),
                "narrative" if full else "summary": text,
                "highlights": row["highlights"],
                "approved": row["approved"],
            }
            # Only flags that differ from a new entry's: workspace_context has a size budget.
            if row["verified"]:
                item["verified"] = True
            if row["visibility"] != "visible":
                item["visibility"] = row["visibility"]
            if full:
                item["approved_highlights"] = approved.get(row["id"], [])
            items.append(item)
        return items

    @staticmethod
    def _templates(conn, full):
        columns = ",tex,guidance" if full else ""
        rows = conn.execute(
            f"SELECT id,kind,name,is_default,version,rules{columns} FROM templates "
            "ORDER BY kind,is_default DESC,name,id"
        ).fetchall()
        items = []
        for row in rows:
            item = {
                "id": row["id"],
                "version": row["version"],
                "kind": row["kind"],
                "name": row["name"],
                "default": bool(row["is_default"]),
                "limits": json.loads(row["rules"] or "{}"),
            }
            if full:
                item["tex"], item["guidance"] = row["tex"], row["guidance"]
            items.append(item)
        return items
