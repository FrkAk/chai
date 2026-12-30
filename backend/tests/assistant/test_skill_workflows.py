"""The skills' calls, followed step by step over MCP with an agent token.

Each test walks one skill's method on a small synthetic workspace and checks that
the calls it names succeed, with no 409 or 422 the skill does not expect, and that
the critical actions undo as the core skill's table says.
"""

import hashlib
import sqlite3
from contextlib import closing

from answers import answered
from chai.career.models import CareerReview, EntryCreate, ProfileUpdate
from document_fixtures import text_pdf


def ok(result):
    value, error = result
    assert error is None, error
    return value


def items(result):
    value = ok(result)
    for item in value["items"]:
        assert item["ok"], item
    return value["items"]


def put(mcp, grant, data):
    response = mcp.client.put(grant["url"], headers=grant["headers"], content=data)
    assert response.status_code == 200, response.text


def revision(mcp, application_id, kind, data, **extra):
    """documents_create, then the PDF at once with the grant it returns."""
    spec = {"name": f"{kind}.pdf", "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    created = ok(
        mcp.call(
            "documents_create",
            {"application_id": application_id, "kind": kind, "pdf": spec, **extra},
        )
    )
    put(mcp, created["uploads"]["pdf"], data)
    return created


def test_triage_completes_and_judges_postings_and_reports_duplicates(app, mcp):
    workspace = app.state.workspace
    partial = workspace.ingest_job(
        {
            "url": "https://jobs.example.org/partial",
            "title": "Platform engineer",
            "posting": "Apply",
            "metadata": {"description_complete": False},
        }
    )
    earlier = workspace.ingest_job(
        {
            "url": "https://jobs.example.org/1",
            "title": "Data Engineer",
            "company": "Northstar Labs",
            "location": "Zurich, Switzerland",
            "posting": "Build data pipelines in Python and SQL for a synthetic team. " * 12,
        }
    )
    copy = workspace.ingest_job(
        {
            "url": "https://jobs.example.org/2",
            "title": "Data Engineer",
            "company": "Northstar Labs AG",
            "location": "Zurich, Switzerland",
            "posting": "Build data pipelines in Python and SQL for a synthetic team. " * 12,
        }
    )
    worked = workspace.ingest_job({"title": "Backend engineer", "posting": "Build APIs."})
    application = workspace.create_application({"job_id": worked["id"]})
    ok(mcp.call("notes_create", {"job_id": worked["id"], "body": "Fit: strong."}))

    # Section 3 of triage-jobs, ads that were cut off: the page's text with the job's version.
    waiting = ok(mcp.call("jobs_list", {"triage": "new", "complete": False}))["items"]
    assert [job["id"] for job in waiting] == [partial["id"]]
    ok(
        mcp.call(
            "jobs_update",
            {
                "job_id": partial["id"],
                "expected_version": partial["version"],
                "posting": "Run Kubernetes clusters for a synthetic product. " * 10,
            },
        )
    )
    assert ok(mcp.call("jobs_list", {"triage": "new", "complete": False}))["total"] == 0

    # Sections 1, 4 and 5 of triage-jobs cover the owner's preferences and their versions,
    # unchecked jobs and verdicts supported by quotes.
    app.state.preferences.update_preferences(
        "ruled_out", {"expected_version": 0, "items": [{"text": "Kubernetes operations"}]}
    )
    context = ok(mcp.call("workspace_context", {"include": ["background"]}))
    versions = {"person_version": context["person_version"]}
    unchecked = ok(mcp.call("jobs_list", {"verdict": "unchecked", "include_counts": True}))
    assert {job["id"] for job in unchecked["items"]} == {partial["id"], earlier["id"], copy["id"]}
    read = ok(mcp.call("jobs_get", {"ids": [job["id"] for job in unchecked["items"]]}))["items"]
    verdicts = [
        {
            "job_id": job["id"],
            "content_version": job["content_version"],
            **answered(
                "no_fit",
                ("Run Kubernetes clusters", "no", 1),
                broken=("Kubernetes clusters", 1),
                reason="Runs clusters; you rule out Kubernetes operations.",
            ),
        }
        if job["id"] == partial["id"]
        else {
            "job_id": job["id"],
            "content_version": job["content_version"],
            **answered(
                "maybe",
                ("Build data pipelines", "unknown"),
                reason="Pipelines; the contract is not stated.",
            ),
        }
        for job in read
    ]
    items(mcp.call("jobs_judge", {**versions, "items": verdicts}))
    # Section 8: every new job has its verdict.
    counts = ok(mcp.call("jobs_list", {"include_counts": True}))["counts"]["verdicts"]
    assert (counts["relevant"], counts["hidden"]) == (2, 1)
    assert counts["unchecked"] == counts["unlisted"] == 0

    # Section 6, a shortlist whose application has work: back to new is refused, so close it.
    refused = ok(mcp.call("jobs_triage", {"items": [{"job_id": worked["id"], "to": "new"}]}))
    assert refused["items"][0]["error"]["code"] == "application_has_work"
    closed = items(
        mcp.call(
            "applications_update",
            {
                "items": [
                    {
                        "application_id": application["id"],
                        "stage": "closed",
                        "outcome": "not_pursued",
                    }
                ]
            },
        )
    )
    assert closed[0]["result"]["stage"] == "closed"
    # The core table's undo: any other stage reopens it.
    reopened = items(
        mcp.call(
            "applications_update",
            {"items": [{"application_id": application["id"], "stage": "shortlisted"}]},
        )
    )
    assert reopened[0]["result"]["stage"] == "shortlisted"

    # Section 7, duplicates: the newer job and the one its signal names, a pair for the
    # owner to merge (the server refuses an agent's merge).
    flagged = ok(mcp.call("jobs_list", {"signal": "likely_duplicate"}))["items"]
    assert [job["id"] for job in flagged] == [copy["id"]]
    current = ok(mcp.call("jobs_get", {"ids": [copy["id"]]}))["items"][0]
    signal = current["signals"]["duplicate"]
    assert signal["job_id"] == earlier["id"]
    _, refused = mcp.call(
        "jobs_link",
        {
            "job_id": copy["id"],
            "other_id": signal["job_id"],
            "decision": "same",
            "expected_version": current["version"],
        },
    )
    assert refused["code"] == "forbidden"

    # Shortlist with a priority through applications_create, no version read; dismiss
    # with a reason, and undo the dismissal.
    started = items(
        mcp.call(
            "applications_create",
            {"items": [{"job_id": earlier["id"], "priority": 2, "deadline": "2099-01-31"}]},
        )
    )
    started = ok(mcp.call("applications_get", {"ids": [started[0]["id"]]}))["items"][0]
    assert (started["priority"], started["deadline"]) == (2, "2099-01-31")
    dismissed = items(
        mcp.call(
            "jobs_triage",
            {"items": [{"job_id": partial["id"], "to": "dismissed", "reason": "On call 24/7."}]},
        )
    )
    assert dismissed[0]["result"]["triage"] == "dismissed"
    items(mcp.call("jobs_triage", {"items": [{"job_id": partial["id"], "to": "new"}]}))
    assert workspace.get_job(partial["id"])["triage"] == "new"


def test_triage_judges_a_hidden_job_again_when_its_full_text_arrives(app, mcp):
    """An outdated no_fit is work left, though every job has a verdict (sections 2 and 8)."""
    workspace = app.state.workspace
    app.state.preferences.update_preferences(
        "ruled_out", {"expected_version": 0, "items": [{"text": "Night shifts"}]}
    )
    context = ok(mcp.call("workspace_context", {"include": ["background"]}))
    versions = {"person_version": context["person_version"]}
    posting = {
        "url": "https://jobs.example.org/nurse",
        "title": "Nurse",
        "company": "Example Clinic",
        "posting": "Night shifts and day shifts",
        "metadata": {"description_complete": False},
    }
    job = workspace.ingest_job(posting)

    def judge(verdict, *points, broken=None):
        """Read the job and store a verdict on what it says now."""
        read = ok(mcp.call("jobs_get", {"ids": [job["id"]]}))["items"][0]
        entry = {"job_id": job["id"], "content_version": read["content_version"]}
        entry |= answered(verdict, *points, broken=broken)
        items(mcp.call("jobs_judge", {**versions, "items": [entry]}))

    def verdicts():
        """The counts the skill's last step reads."""
        return ok(mcp.call("jobs_list", {"include_counts": True}))["counts"]["verdicts"]

    night = "Night shifts and day shifts"
    judge("no_fit", (night, "no", 1), broken=(night, 1))
    assert (verdicts()["hidden"], verdicts()["hidden_outdated"]) == (1, 0)

    text = "Night shifts and day shifts are shared by choice. You may work days only. " * 5
    collected = workspace.ingest_job(
        posting | {"posting": text, "metadata": {"description_complete": True}}
    )
    assert collected["id"] == job["id"] and collected["complete"]
    counts = verdicts()
    assert counts["unchecked"] == counts["unlisted"] == 0 and counts["hidden_outdated"] == 1
    hidden = ok(mcp.call("jobs_list", {"verdict": "hidden"}))["items"]
    assert [entry["id"] for entry in hidden if entry["verdict"]["outdated"]] == [job["id"]]

    judge("fits", ("You may work days only.", "yes"))
    counts = verdicts()
    assert (counts["relevant"], counts["hidden"], counts["hidden_outdated"]) == (1, 0, 0)
    shown = ok(mcp.call("jobs_list", {"verdict": "relevant"}))["items"]
    assert [entry["id"] for entry in shown] == [job["id"]]

    # A relevant job whose recheck fails is left too, and only the list says so.
    edited = {"expected_version": collected["version"], "posting": text + "Apply by post."}
    workspace.update_job(job["id"], edited)
    stale = {"job_id": job["id"], "content_version": collected["content_version"]}
    stale |= answered("maybe", ("You may work days only.", "yes"))
    refused = ok(mcp.call("jobs_judge", {**versions, "items": [stale]}))["items"][0]
    assert refused["error"]["code"] == "conflict"
    counts = verdicts()
    assert counts["unchecked"] == counts["unlisted"] == counts["hidden_outdated"] == 0
    left = ok(mcp.call("jobs_list", {"verdict": "relevant"}))["items"][0]["verdict"]
    assert left["outdated"] and "kept_at" not in left


def test_a_reply_on_an_unsent_application_waits_for_the_owner_to_mark_it_applied(app, mcp):
    workspace = app.state.workspace
    job = workspace.ingest_job({"title": "Data engineer", "posting": "Build pipelines."})
    application = workspace.create_application({"job_id": job["id"]})
    # "They invited me": the reply waits until the owner marks it applied with its day.
    reply = {
        "application_id": application["id"],
        "reply": {"kind": "interview", "date": "2026-01-12", "note": "Monday."},
    }
    unsent = ok(mcp.call("applications_update", {"items": [reply]}))["items"][0]
    assert unsent["error"]["code"] == "application_not_sent"
    sent = workspace.update_application(
        application["id"],
        {
            "expected_version": application["version"],
            "stage": "applied",
            "applied_at": "2026-01-05",
        },
    )
    recorded = items(mcp.call("applications_update", {"items": [reply]}))
    assert recorded[0]["result"]["stage"] == "interview"
    read = ok(mcp.call("applications_get", {"ids": [application["id"]]}))["items"][0]
    assert len(read["replies"]) == 1 and read["applied_at"] == sent["applied_at"]
    # Undo: the agent removes the reply by reply_fix; the owner undoes Applied.
    fix = {"reply_id": read["replies"][0]["id"], "delete": True}
    change = {
        "application_id": application["id"],
        "expected_version": read["version"],
        "reply_fix": fix,
    }
    items(mcp.call("applications_update", {"items": [change]}))
    current = workspace.get_application(application["id"])
    workspace.update_application(
        application["id"], {"expected_version": current["version"], "stage": "shortlisted"}
    )
    undone = ok(mcp.call("applications_get", {"ids": [application["id"]]}))["items"][0]
    assert undone["stage"] == "shortlisted" and undone.get("applied_at") is None


def test_a_policy_resolves_an_ai_clause_and_a_redo_keeps_the_application_ready(app, mcp):
    workspace = app.state.workspace
    job = workspace.ingest_job(
        {"title": "Analyst", "posting": "Applications written with AI tools are not accepted."}
    )
    application = items(
        mcp.call(
            "applications_create",
            {"items": [{"job_id": job["id"], "priority": 3, "idempotency_key": "start-1"}]},
        )
    )[0]["result"]
    questions = [{"id": "notice", "label": "Notice period", "type": "text"}]
    read = ok(mcp.call("applications_get", {"ids": [application["id"]]}))["items"][0]
    # Rules for agents states the owner's policy: resolved, not blocking, with a note.
    items(
        mcp.call(
            "applications_update",
            {
                "items": [
                    {
                        "application_id": application["id"],
                        "expected_version": read["version"],
                        "requirements": [
                            {
                                "kind": "authorship",
                                "text": "Applications written with AI tools are not accepted.",
                                "resolved": True,
                                "note": "Rules for agents: prepare even when an employer bans AI.",
                            }
                        ],
                        "questions": questions,
                        "answers": {"notice": "One month."},
                    }
                ]
            },
        )
    )
    cv = revision(mcp, application["id"], "cv", text_pdf("Alex Example", "CV one"))
    revision(mcp, application["id"], "letter", text_pdf("Dear team,", "Letter one"))
    before = ok(mcp.call("applications_get", {"ids": [application["id"]]}))["items"][0]
    assert before["ready"] is True

    # Redo after a template change: a new revision replacing the current one.
    key = f"cv-{application['id']}-2-{cv['id']}"
    redone = revision(
        mcp,
        application["id"],
        "cv",
        text_pdf("Alex Example", "CV two"),
        previous_id=cv["id"],
        idempotency_key=key,
        note="Template Main CV, version 2.",
    )
    after = ok(mcp.call("applications_get", {"ids": [application["id"]]}))["items"][0]
    assert after["ready"] is True
    assert redone["revision_number"] == cv["revision_number"] + 1
    for field in ("requirements", "answers", "questions", "priority", "deadline"):
        assert after.get(field) == before.get(field), field
    # A second run with the same key creates nothing new.
    again = ok(
        mcp.call(
            "documents_create",
            {
                "application_id": application["id"],
                "kind": "cv",
                "pdf": {
                    "name": "cv.pdf",
                    "size": len(text_pdf("Alex Example", "CV two")),
                    "sha256": hashlib.sha256(text_pdf("Alex Example", "CV two")).hexdigest(),
                },
                "previous_id": cv["id"],
                "idempotency_key": key,
                "note": "Template Main CV, version 2.",
            },
        )
    )
    assert again["id"] == redone["id"]


def test_a_run_repeated_on_the_same_state_changes_nothing(app, mcp):
    workspace = app.state.workspace
    for number in range(3):
        workspace.ingest_job(
            {"title": f"Engineer {number}", "posting": f"Build services {number}. " * 5}
        )

    def run():
        """The run's cohorts come from the current state; keys come from the records."""
        new = ok(mcp.call("jobs_list", {"triage": "new"})).get("items", [])
        if new:
            items(
                mcp.call(
                    "applications_create",
                    {"items": [{"job_id": job["id"], "priority": 2} for job in new]},
                )
            )
        waiting = ok(mcp.call("applications_list", {"needs": "documents", "sort": "priority"}))
        for application in waiting.get("items", []):
            ok(
                mcp.call(
                    "notes_create",
                    {
                        "job_id": application["job_id"],
                        "application_id": application["id"],
                        "body": "Not prepared: the posting asks for a work sample.",
                        "idempotency_key": f"fit-{application['id']}",
                    },
                )
            )
        return ok(mcp.call("changes_list", {"actor": "agent", "limit": 200}))["total"]

    first = run()
    assert first > 0
    assert run() == first


def test_a_backup_is_checked_and_an_agent_run_is_undone(app, mcp, owner_token, tmp_path):
    workspace = app.state.workspace
    jobs = [
        workspace.ingest_job({"title": f"Role {number}", "posting": "Sell things."})
        for number in range(3)
    ]
    run = ok(
        mcp.call(
            "jobs_triage",
            {
                "items": [
                    {"job_id": job["id"], "to": "dismissed", "reason": "A sales role."}
                    for job in jobs
                ]
            },
        )
    )
    grant = mcp.client.post("/api/v1/backup/grant", headers=owner_token["headers"]).json()
    assert grant["curl"].startswith("curl ")
    copy = tmp_path / "chai-backup.sqlite"
    copy.write_bytes(mcp.client.get(grant["url"], headers=grant["headers"]).content)
    with closing(sqlite3.connect(copy)) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"

    # Undo the run: the jobs its batch dismissed go back to new.
    found = ok(mcp.call("jobs_list", {"triage": "dismissed", "batch_id": run["batch_id"]}))
    assert found["total"] == 3
    items(
        mcp.call(
            "jobs_triage",
            {"items": [{"job_id": job["id"], "to": "new"} for job in found["items"]]},
        )
    )
    assert {workspace.get_job(job["id"])["triage"] for job in jobs} == {"new"}


def test_an_ad_from_the_owner_is_added_once_and_a_cut_one_counts_as_partial(app, mcp):
    """One ad by hand: look for its link, send its text, and say when the text is cut off."""
    url = "https://clinic.example.org/jobs/nurse"
    assert ok(mcp.call("jobs_list", {"url": url}))["total"] == 0
    ad = {
        "url": url,
        "title": "Nurse, intensive care",
        "company": "Example Clinic",
        "location": "Kassel",
        "posting": "Care for patients on a ward with 18 beds. Day and late shifts. " * 5,
        "metadata": {"application_deadline": "2099-01-31", "description_complete": False},
    }
    added = ok(mcp.call("jobs_create", ad))
    assert added["created"] is True and added["complete"] is False
    known = ok(mcp.call("jobs_list", {"url": url}))["items"]
    assert [job["id"] for job in known] == [added["id"]]
    whole = {
        "job_id": added["id"],
        "expected_version": added["version"],
        "posting": ad["posting"] + "Part time is possible.",
    }
    assert ok(mcp.call("jobs_update", whole))["complete"] is True
    # Circled with jobs_triage, the application takes the ad's last day and can be undone.
    items(mcp.call("jobs_triage", {"items": [{"job_id": added["id"], "to": "shortlisted"}]}))
    started = ok(mcp.call("applications_list", {"q": "Example Clinic"}))["items"][0]
    assert started["deadline"] == "2099-01-31" and started["empty"] is True
    items(mcp.call("jobs_triage", {"items": [{"job_id": added["id"], "to": "new"}]}))
    assert ok(mcp.call("applications_list"))["total"] == 0


def test_answers_carry_their_day_and_a_wrong_one_is_taken_back(app, mcp):
    """An interview with its time, an offer with its last day, a wrong refusal, a closing note."""
    workspace = app.state.workspace
    job = workspace.ingest_job({"title": "Electrician", "posting": "Maintain switchgear."})
    application = workspace.create_application({"job_id": job["id"]})
    workspace.update_application(
        application["id"],
        {
            "expected_version": application["version"],
            "stage": "applied",
            "applied_at": "2026-01-05",
        },
    )

    def update(**fields):
        """Send one change and read the application after it."""
        items(
            mcp.call(
                "applications_update",
                {"items": [{"application_id": application["id"], **fields}]},
            )
        )
        return ok(mcp.call("applications_get", {"ids": [application["id"]]}))["items"][0]

    refused = update(reply={"kind": "rejection", "date": "2026-01-10"})
    assert (refused["stage"], refused["outcome"]) == ("closed", "rejected")
    # Deleting the reply moves no stage, so the skill sets the right one.
    fixed = update(
        expected_version=refused["version"],
        reply_fix={"reply_id": refused["replies"][0]["id"], "delete": True},
    )
    assert fixed["stage"] == "closed"
    assert update(stage="applied")["applied_at"].startswith("2026-01-05")
    interview = {"day": "2099-02-02", "time": "10:00", "timezone": "Europe/Berlin"}
    invited = update(reply={"kind": "interview", "date": "2026-01-12", "interview": interview})
    assert invited["stage"] == "interview" and invited["next_interview"]["time"] == "10:00"
    offered = update(reply={"kind": "offer", "date": "2026-01-20", "answer_by": "2099-02-10"})
    assert (offered["stage"], offered["answer_by"]) == ("offer", "2099-02-10")
    closed = update(
        expected_version=offered["version"],
        stage="closed",
        outcome="not_pursued",
        closing_note="Too far to travel every day.",
    )
    assert closed["closing_note"] == "Too far to travel every day."


def test_a_cv_for_a_job_comes_from_confirmed_facts_and_waits_for_what_the_owner_adds(app, mcp):
    """prepare-applications: the owner's facts, one missing copy, a CV alone, its check, a correction."""
    career = app.state.career
    career.update_profile(ProfileUpdate(expected_version=1, email="alex@example.test"))
    entry = career.create_entry(
        EntryCreate(
            title="Nurse",
            organization="Example Clinic",
            dates={"kind": "period", "start": "2020-04", "current": True},
            skills=["Wound care"],
            narrative="Care for patients on a ward with 32 beds.",
        )
    )
    fact = {"type": "entry", "id": entry["id"], "expected_version": entry["version"]}
    yes = fact | {"verified": True}
    career.review_facts(CareerReview(items=[yes]))
    job = app.state.workspace.ingest_job(
        {
            "title": "Ward nurse",
            "company": "Lindenhof Clinic",
            "posting": "Send only a CV and a copy of your registration. Wound care on a ward.",
        }
    )
    started = {"items": [{"job_id": job["id"], "deadline": "2099-01-31"}]}
    application = items(mcp.call("applications_create", started))[0]["result"]

    def read():
        """The application as it is now."""
        return ok(mcp.call("applications_get", {"ids": [application["id"]]}))["items"][0]

    def circled():
        """The applications to go through, also those with a finished CV."""
        listed = mcp.call("applications_list", {"stage": "shortlisted", "sort": "deadline"})
        return [each["id"] for each in ok(listed)["items"]]

    assert circled() == [application["id"]]

    # The full career says what is confirmed; an entry's skills come only with career_get.
    known = ok(mcp.call("workspace_context", {"include": ["career_full"]}))["career"][0]
    assert known["verified"] is True and "skills" not in known
    full = ok(mcp.call("career_get", {"ids": [entry["id"]]}))["items"][0]
    assert full["skills"] == ["Wound care"]

    def require(**fields):
        """Store the one thing the owner has to add, and that a CV is enough."""
        change = {"application_id": application["id"], "expected_version": read()["version"]}
        item = {"kind": "attachment", "text": "a copy of your registration", "blocking": True}
        change |= {"required_documents": ["cv"], "requirements": [item | fields]}
        items(mcp.call("applications_update", {"items": [change]}))
        return read()["requirements"][0]

    requirement = require()
    page = text_pdf("Alex Example", "Nurse, Example Clinic", "04/2020 to now", "Care on 32 beds")
    cv = revision(mcp, application["id"], "cv", page, career_ids=[entry["id"]])
    assert read()["missing"] == [f"requirement:{requirement['id']}"]
    require(id=requirement["id"], resolved=True)
    assert read()["ready"] is True and circled() == [application["id"]]

    def checks(document):
        """Read the checks for this revision through MCP."""
        return ok(mcp.call("documents_get", {"document_id": document["id"]})).get("checks", [])

    assert [item["code"] for item in checks(cv)] == ["email_missing"]
    page = text_pdf(
        "Alex Example",
        "alex@example.test",
        "Nurse, Example Clinic",
        "04/2020 to now",
        "Care on 32 beds",
    )
    corrected = revision(
        mcp, application["id"], "cv", page, career_ids=[entry["id"]], previous_id=cv["id"]
    )
    assert checks(corrected) == [] and read()["ready"] is True


def test_a_letter_with_its_tex_is_uploaded_again_after_a_failure(app, mcp, owner_token):
    """prepare-applications: kind, the TeX as compiled, the same create after a failed upload."""
    career = app.state.career
    career.create_entry(EntryCreate(title="Confirmed by nobody", narrative="Ran infusion pumps."))
    # A fact that waits for the owner's yes is there to ask about, without verified.
    waiting = ok(mcp.call("workspace_context", {"include": ["career_full"]}))["career"][0]
    assert waiting["narrative"] == "Ran infusion pumps." and "verified" not in waiting

    job = app.state.workspace.ingest_job({"title": "Nurse", "posting": "Send a letter."})
    started = {"items": [{"job_id": job["id"], "required_documents": ["letter"]}]}
    application = items(mcp.call("applications_create", started))[0]["result"]

    def read():
        """The application as it is now."""
        return ok(mcp.call("applications_get", {"ids": [application["id"]]}))["items"][0]

    page = text_pdf("Dear team,", "I care for patients on a ward.")
    source = "\\documentclass{letter}\\begin{document}Dear team,\\end{document}"
    paper = {
        "application_id": application["id"],
        "kind": "letter",
        "source": source,
        "pdf": {"name": "Alex-Example-Letter.pdf", "size": len(page)},
        "idempotency_key": f"letter-{application['id']}-1",
    }
    first = ok(mcp.call("documents_create", paper))
    grant = first["uploads"]["pdf"]
    cut = mcp.client.put(grant["url"], headers=grant["headers"], content=page[:-1])
    assert cut.status_code == 422 and read()["missing"] == ["letter"]

    again = ok(mcp.call("documents_create", paper))
    assert again["id"] == first["id"]
    put(mcp, again["uploads"]["pdf"], page)
    assert read()["ready"] is True
    stored = ok(mcp.call("documents_get", {"document_id": first["id"]}))
    assert "I care for patients" in stored["pdf_text"]["text"]

    # A later run that has only the record reserves the upload with the hash of the source.
    late = ok(
        mcp.call(
            "documents_create", paper | {"idempotency_key": "late", "previous_id": first["id"]}
        )
    )
    upload = {"owner_type": "document", "owner_id": late["id"], "media_type": "application/pdf"}
    upload |= paper["pdf"]
    _, refused = mcp.call("files_upload", upload)
    assert refused["code"] == "source_sha256_required"
    put(mcp, ok(mcp.call("files_upload", upload | {"source_sha256": late["source_sha256"]})), page)
    assert read()["ready"] is True

    # Who made a paper stands in the log: the owner's own is told from an agent's.
    made = {"application_id": application["id"], "kind": "document_created"}
    assert ok(mcp.call("changes_list", made | {"actor": "agent"}))["total"] == 2
    own = {"application_id": application["id"], "kind": "cv", "pdf": {"name": "own.pdf", "size": 9}}
    own = mcp.client.post("/api/v1/documents", headers=owner_token["headers"], json=own).json()
    added = ok(mcp.call("changes_list", made | {"actor": "owner"}))["items"]
    assert [each["subject"]["id"] for each in added] == [own["id"]]
