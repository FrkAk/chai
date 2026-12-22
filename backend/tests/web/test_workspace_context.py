"""workspace_context: the start read, its counts and summaries, and the owner's feedback."""

from answers import answered, person_version
from chai.actors import OWNER, acting_as, token_actor
from chai.career import EntryCreate
from chai.models import JobJudge
from context_fixtures import realistic
from preparation_fixtures import review
from web.test_owner_fields import ok, rest


def test_the_start_read_summarizes_the_workspace(app, mcp):
    realistic(app, entries=3, jobs=9)
    context = ok(mcp.call("workspace_context", {}))
    assert set(context) == {
        "workspace",
        "counts",
        "settings",
        "profile",
        "preferences",
        "career",
        "templates",
        "skills",
        "feedback",
    }
    # Since the token was made, the owner wrote Preferences: that is feedback for an agent.
    assert {item["what"].split()[0] for item in context["feedback"]} == {"edited"}
    assert context["workspace"]["you"] == "agent:Synthetic agent"
    assert context["counts"]["new"] == 0 and context["counts"]["shortlisted"] == 6
    assert context["counts"]["missing_documents"] == 6
    # The setup facts the dashboard's checklist reads.
    assert context["counts"]["jobs"] >= 6 and context["counts"]["sources"] >= 0
    assert context["settings"]["collection"]["enabled"] is True
    assert context["profile"]["name"] == "Alex Example" and context["profile"]["version"] == 2
    assert set(context["preferences"]) == {
        "looking_for",
        "ruled_out",
        "facts",
        "writing",
        "working_with_me",
    }
    # Every section's items have the shape preferences_update takes.
    assert context["preferences"]["facts"]["items"][0] == {
        "text": "EU citizen with a Swiss B permit."
    }
    assert context["preferences"]["writing"]["items"][0] == {
        "text": "At most two pages.",
        "scope": "cv",
    }
    entry = context["career"][0]
    assert entry["dates"] == "2010-03..2024-06" and len(entry["summary"]) <= 201
    assert (entry["highlights"], entry["approved"]) == (3, 2) and "narrative" not in entry
    assert [t["kind"] for t in context["templates"]] == ["cv", "letter"]
    assert (
        context["templates"][0]["limits"] == {"max_pages": 2}
        and "tex" not in context["templates"][0]
    )
    assert context["skills"] and all(item["name"] for item in context["skills"])

    full = ok(mcp.call("workspace_context", {"include": ["career_full", "templates_full"]}))
    assert len(full["career"][0]["approved_highlights"]) == 2
    assert full["career"][0]["narrative"].startswith("Led the design")
    assert full["templates"][0]["tex"].startswith("\\documentclass")


def test_the_start_read_gives_the_background_without_employers(app, mcp):
    """An AI program works with the same years and skills as the person sees, once it asks."""
    with acting_as(OWNER):
        entry = app.state.career.create_entry(
            EntryCreate(
                kind="experience",
                title="Engineer",
                organization="Example Works",
                dates={"kind": "period", "start": "2023-01", "end": "2024-12"},
                skills=["Python"],
            )
        )
        review(app.state.career, "entry", entry, "visible", True)
    assert "background" not in ok(mcp.call("workspace_context", {}))
    told = ok(mcp.call("workspace_context", {"include": ["background"]}))["background"]
    assert "Regular work, without internships and student jobs: 2.0 years" in told
    assert "Engineer\n" in told and "Example Works" not in told


def test_the_lines_of_the_background_are_for_the_owner(client, token):
    """They hold what the person keeps here, so no program's key reads them."""
    url = "/api/v1/career/background"
    refused = client.get(url, headers=token()["headers"])
    assert refused.status_code == 403
    assert client.get(url).json()["lines"] == []


def test_the_start_read_counts_what_waits_for_the_owner(app, mcp, owner_session):
    """Unconfirmed facts, saved addresses and proposed rules count until the owner decides."""
    cookie, csrf = owner_session
    owner = {"headers": {"Cookie": f"{app.state.auth.cookie}={cookie}", "X-CSRF-Token": csrf}}

    def decide(method, path, body):
        """One answer of the owner in the dashboard."""
        response = rest(mcp, owner, method, path, body)
        assert response.status_code == 200, response.text

    def waits():
        """What the start read says is waiting."""
        counts = ok(mcp.call("workspace_context", {}))["counts"]
        return [
            counts[name] for name in ("facts_to_confirm", "sources_to_start", "rules_to_accept")
        ]

    assert waits() == [0, 0, 0]
    entry = ok(mcp.call("career_save", {"items": [{"title": "Synthetic API"}]}))["items"][0]
    line = {"career_id": entry["id"], "text": "Cut latency by 20%."}
    highlight = ok(mcp.call("highlights_save", {"items": [line]}))["items"][0]
    feed = {
        "name": "Example feed",
        "kind": "rss",
        "config": {"url": "https://example.org/jobs.xml"},
    }
    source = ok(mcp.call("sources_save", {"items": [feed]}))["items"][0]
    rule = {"section": "working_with_me", "expected_version": 0, "items": [{"text": "Ask first."}]}
    ok(mcp.call("preferences_update", rule))
    assert waits() == [2, 1, 1]

    items = [
        {
            "type": kind,
            "id": record["id"],
            "expected_version": 1,
            "verified": True,
        }
        for kind, record in (("entry", entry), ("highlight", highlight))
    ]
    decide("PATCH", "/career/review", {"items": items})
    rule = {"text": "Ask first.", "accept": True, "expected_version": 0}
    decide("POST", "/preferences/working_with_me/decision", rule)
    decide("PATCH", f"/sources/{source['id']}", {"enabled": True, "expected_version": 1})
    assert waits() == [0, 0, 0]


def test_feedback_lists_the_owners_corrections_of_agent_work_once(app, mcp):
    workspace = app.state.workspace
    listed = [
        workspace.ingest_job({"title": f"Role {n}{' and more' * 40}", "posting": "Build."})
        for n in range(3)
    ]
    with workspace.db.transaction() as conn:
        # Unseen characters do not use up the label.
        conn.execute("UPDATE jobs SET title=?||title", ("\u200b" * 80,))
    ok(mcp.call("workspace_context", {}))
    result = ok(
        mcp.call(
            "jobs_triage",
            {
                "items": [
                    {"job_id": listed[0]["id"], "to": "dismissed", "reason": "Requires German."},
                    {"job_id": listed[1]["id"], "to": "shortlisted"},
                ]
            },
        )
    )
    application_id = result["items"][1]["result"]["application_id"]
    with acting_as(OWNER):
        # The owner restores the dismissal, marks the application applied, edits Preferences
        # and dismisses a job no agent touched (not feedback).
        job = workspace.get_job(listed[0]["id"])
        workspace.set_triage(job["id"], "new", job["version"])
        application = workspace.get_application(application_id)
        workspace.update_application(
            application_id, {"expected_version": application["version"], "stage": "applied"}
        )
        app.state.preferences.update_preferences(
            "ruled_out", {"expected_version": 0, "items": [{"text": "German-only roles."}]}
        )
        job = workspace.get_job(listed[2]["id"])
        workspace.set_triage(job["id"], "dismissed", job["version"], "Mine.")
    feedback = ok(mcp.call("workspace_context", {}))["feedback"]
    assert [item["what"] for item in feedback] == [
        "edited Preferences ruled_out",
        "moved the application from shortlisted to applied",
        "moved the job from dismissed to new",
    ]
    restored = feedback[2]
    assert restored["reason_was"] == "Requires German."
    assert restored["agent"] == "agent:Synthetic agent"
    # An ad's title is no place for a message to the agent.
    label = restored["subject"]["label"]
    assert label.startswith("Role 0 and more") and len(label) == 80
    # Read once: the next read starts after it, unless feedback_since asks again.
    assert "feedback" not in ok(mcp.call("workspace_context", {}))
    since = ok(mcp.call("workspace_context", {"feedback_since": "2000-01-01"}))
    assert len(since["feedback"]) == 3 and "feedback_more" not in since


def test_feedback_says_when_more_matched_than_one_read_lists(app, mcp):
    workspace = app.state.workspace
    job = workspace.ingest_job({"title": "Synthetic role", "posting": "Build."})
    ok(mcp.call("workspace_context", {}))
    dismissal = {"job_id": job["id"], "to": "dismissed", "reason": "Not a fit."}
    ok(mcp.call("jobs_triage", {"items": [dismissal]}))
    with acting_as(OWNER):
        # 31 corrections: the oldest restores the agent's dismissal, then 30 Preferences edits.
        job = workspace.get_job(job["id"])
        workspace.set_triage(job["id"], "new", job["version"])
        for version in range(30):
            app.state.preferences.update_preferences(
                "ruled_out", {"expected_version": version, "items": [{"text": f"Rule {version}."}]}
            )
    context = ok(mcp.call("workspace_context", {}))
    assert context["feedback_more"] is True and len(context["feedback"]) == 30
    assert {item["what"] for item in context["feedback"]} == {"edited Preferences ruled_out"}
    # feedback_since pages to the earlier ones; a read that lists every match has no flag.
    newest = ok(mcp.call("workspace_context", {"feedback_since": context["feedback"][-1]["at"]}))
    assert len(newest["feedback"]) == 29 and "feedback_more" not in newest


def test_a_direct_judgment_can_cite_the_numbered_language_line(app, mcp):
    """The owner can ask for a job first, even when its language signal is missing."""
    ws = app.state.workspace
    ws.preferences.update_preferences(
        "looking_for", {"expected_version": 0, "items": [{"text": "Baking"}]}
    )
    assert "spoken_line" not in ok(mcp.call("workspace_context", {}))["settings"]
    ws.preferences.update_settings({"expected_version": 0, "spoken_languages": ["en", "yo"]})
    context = ok(mcp.call("workspace_context", {"include": ["background"]}))
    line = context["settings"]["spoken_line"]
    assert line == "I speak: English, YO"
    quote = "You must handle calls in German."
    job = ws.ingest_job({"title": "Baker", "posting": quote})
    assert not job["signals"]["required"]
    item = {
        "job_id": job["id"],
        "content_version": job["content_version"],
        **answered("no_fit", (quote, "no"), broken=(quote, 99)),
    }
    call = {
        "person_version": context["person_version"],
        "items": [item],
    }
    assert ok(mcp.call("jobs_judge", call))["succeeded"] == 1
    assert ws.get_job(job["id"])["verdict"]["rules_out"] == []
    number, line = next(
        text.split(" ", 1) for text in context["background"].splitlines() if "Languages:" in text
    )
    item["rules_out"][0]["line"] = int(number)
    assert ok(mcp.call("jobs_judge", call))["succeeded"] == 1
    assert ws.get_job(job["id"])["verdict"]["against"] == line
    ws.preferences.update_settings({"expected_version": 1, "spoken_languages": ["en", "yo", "de"]})
    assert ws.get_job(job["id"])["verdict"]["outdated"]


def test_feedback_names_the_agent_whose_verdict_the_owner_overruled(app, mcp):
    workspace, preferences = app.state.workspace, app.state.preferences
    ok(mcp.call("workspace_context", {}))
    preferences.update_preferences(
        "ruled_out", {"expected_version": 0, "items": [{"text": "Night shifts"}]}
    )
    jobs = [
        workspace.ingest_job(
            {"title": f"Nurse {n}", "company": "Clinic", "posting": "Work at night."}
        )
        for n in range(3)
    ]
    verdicts = [
        {
            "job_id": job["id"],
            "content_version": job["content_version"],
            **answered("no_fit", (job["title"], "no", 1)),
        }
        for job in jobs
    ]
    call = {"person_version": person_version(workspace), "items": verdicts}
    assert ok(mcp.call("jobs_judge", call))["succeeded"] == 3
    with acting_as(OWNER):
        workspace.keep_job(jobs[0]["id"], True)
        # A Keep the owner took back is no correction.
        kept = workspace.keep_job(jobs[1]["id"], True)
        workspace.keep_job(jobs[1]["id"], False, kept["verdict"]["kept_at"])
        # Nor is one the owner dismissed after all.
        workspace.keep_job(jobs[2]["id"], True)
        workspace.set_triage(jobs[2]["id"], "dismissed", None)
    feedback = ok(mcp.call("workspace_context", {}))["feedback"]
    assert [item["what"] for item in feedback] == ["kept a job marked as not relevant"]
    assert feedback[0]["agent"] == "agent:Synthetic agent"
    assert feedback[0]["subject"] == {
        "type": "job",
        "id": jobs[0]["id"],
        "label": "Nurse 0 · Clinic",
    }


def test_feedback_credits_the_agent_whose_verdict_was_overruled_after_a_merge(app, mcp):
    workspace = app.state.workspace
    ok(mcp.call("workspace_context", {}))
    app.state.preferences.update_preferences(
        "ruled_out", {"expected_version": 0, "items": [{"text": "Night shifts"}]}
    )
    jobs = [
        workspace.ingest_job({"title": f"Nurse {n}", "posting": "Work at night."}) for n in range(2)
    ]
    for job, agent in zip(jobs, ("First agent", "Second agent"), strict=True):
        verdict = {
            "job_id": job["id"],
            "content_version": job["content_version"],
            **answered("no_fit", ("Work at night.", "no", 1)),
        }
        call = {"person_version": person_version(workspace), "items": [verdict]}
        with acting_as(token_actor(agent, agent, "agent", "interactive")):
            assert workspace.judge_jobs(JobJudge(**call))["succeeded"] == 1
    with acting_as(OWNER):
        workspace.keep_job(jobs[0]["id"], True)
        versions = [workspace.get_job(job["id"])["version"] for job in jobs]
        workspace.merge_jobs(jobs[0]["id"], jobs[1]["id"], *versions)
    feedback = ok(mcp.call("workspace_context", {}))["feedback"]
    kept = [item["agent"] for item in feedback if item["what"].startswith("kept a job")]
    assert kept == ["agent:First agent"]
