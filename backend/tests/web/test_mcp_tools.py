"""The agent's tools: batch reads and writes, per-item results, versions, refusals, errors
and schemas."""

import asyncio
import json
from datetime import UTC, datetime, timedelta

from chai.jobs.discovery.models import SourceCreate
from chai.street.outcomes import today
from chai.web.interfaces import OPERATIONS
from document_fixtures import source_revision


def ok(result):
    value, error = result
    assert error is None, error
    return value


def jobs(app, count, prefix="Synthetic role"):
    return [
        app.state.workspace.ingest_job(
            {"title": f"{prefix} {n}", "company": "Example", "posting": f"Build APIs {n}."}
        )
        for n in range(count)
    ]


async def test_a_name_that_is_not_a_tool_says_what_to_use(app, mcp):
    tools = {tool.name for tool in await app.state.mcp.list_tools()}
    owner = [op.name for op in OPERATIONS if op.access in ("owner", "destructive")]
    for name in owner:
        # An owner-only or destructive operation sends the owner to the dashboard.
        _, error = mcp.call(name, {})
        assert (error["code"], error["message"]) == (
            "owner_only",
            f"{name} is not an MCP tool: only the owner does this, in the dashboard.",
        )
    for op in OPERATIONS:
        if op.covered_by:
            _, error = mcp.call(op.name, {})
            assert error["code"] == "rest_only", op.name
            assert error["details"]["use"] == list(op.covered_by), op.name
            assert set(op.covered_by) <= tools, op.name
    # The refusal names the tool to use.
    _, error = mcp.call("sources_preview", {})
    assert error["message"] == "sources_preview is REST only: use sources_run."
    _, error = mcp.call("made_up_tool", {})
    assert (error["code"], error["status"]) == ("unknown_tool", 404)
    assert error["message"] == (
        "There is no tool made_up_tool; check the name against your available tools."
    )


def test_an_argument_the_tool_does_not_take_is_refused_with_the_ones_it_takes(mcp):
    """A misspelt filter is refused, never ignored, and the error lists the tool's arguments."""
    tools = {tool["name"]: tool for tool in mcp.rpc("tools/list")["tools"]}
    takes = ", ".join(tools["jobs_list"]["inputSchema"]["properties"])
    _, error = mcp.call("jobs_list", {"triage": "new", "triag": "new", "limt": 5})
    assert (error["code"], error["status"]) == ("validation", 422)
    assert error["details"] == [
        {
            "field": [field],
            "message": f"This tool takes no such argument; it takes: {takes}.",
            "type": "extra_forbidden",
        }
        for field in ("limt", "triag")
    ]


def test_jobs_get_reads_many_and_names_the_missing(app, mcp):
    first, second = jobs(app, 2)
    app.state.workspace.add_note(first["id"], {"body": "Synthetic note."})
    read = ok(mcp.call("jobs_get", {"ids": [first["id"], "missing", second["id"]]}))
    assert [item["id"] for item in read["items"]] == [first["id"], second["id"]]
    assert read["missing"] == ["missing"] and read["items"][0]["posting"] == "Build APIs 0."
    assert read["items"][0]["notes"][0]["body"] == "Synthetic note."
    listed = ok(mcp.call("jobs_list", {}))["items"]
    assert read["items"][0]["ad_age"] == first["ad_age"]
    assert next(item for item in listed if item["id"] == first["id"])["ad_age"] == first["ad_age"]
    _, error = mcp.call("jobs_get", {"ids": [str(n) for n in range(21)]})
    assert error["code"] == "validation"

    note = ok(mcp.call("notes_create", {"job_id": first["id"], "body": "First."}))
    changed = ok(
        mcp.call(
            "notes_update",
            {
                "note_id": note["id"],
                "expected_version": note["version"],
                "body": "Edited.",
                "pinned": True,
            },
        )
    )
    assert changed["body"] == "Edited." and changed["pinned"] is True
    _, error = mcp.call(
        "notes_update", {"note_id": note["id"], "expected_version": changed["version"]}
    )
    assert error["code"] == "validation"


def test_jobs_triage_applies_each_item_on_its_own_in_one_batch(app, mcp):
    listed = jobs(app, 4)
    result = ok(
        mcp.call(
            "jobs_triage",
            {
                "items": [
                    {"job_id": listed[0]["id"], "to": "dismissed", "reason": "Too junior."},
                    {"job_id": listed[1]["id"], "to": "dismissed"},
                    {"job_id": "missing", "to": "dismissed", "reason": "Gone."},
                    {"job_id": listed[2]["id"], "to": "shortlisted"},
                    {"job_id": listed[3]["id"], "to": "new", "reason": "Not a dismissal."},
                ]
            },
        )
    )
    assert (result["total"], result["succeeded"], result["failed"]) == (5, 2, 3)
    items = result["items"]
    assert items[0]["ok"] and items[0]["result"]["triage"] == "dismissed"
    assert items[1]["error"]["code"] == "triage_reason"
    assert items[2]["error"]["status"] == 404
    assert items[3]["result"]["application_id"] and items[4]["error"]["code"] == "triage_reason"
    # Every change of the call shares its batch, and the reason is the owner's to read.
    changes = ok(mcp.call("changes_list", {"batch_id": result["batch_id"]}))
    assert {item["batch_id"] for item in changes["items"]} == {result["batch_id"]}
    dismissed = ok(mcp.call("jobs_list", {"triage": "dismissed", "dismissed_by": "agent"}))
    assert dismissed["items"][0]["dismissal"]["reason"] == "Too junior."
    by_url = ok(mcp.call("jobs_list", {"url": "https://example.org/unknown"}))
    assert by_url["total"] == 0


def test_jobs_link_marks_jobs_different_and_leaves_merging_to_the_owner(app, mcp):
    first, second, third = jobs(app, 3)
    same = {"job_id": first["id"], "other_id": second["id"], "decision": "same"}
    _, error = mcp.call("jobs_link", same)
    assert error["code"] == "validation"
    _, error = mcp.call("jobs_link", {**same, "expected_version": first["version"]})
    assert (error["status"], error["code"]) == (403, "forbidden")
    assert ok(mcp.call("jobs_get", {"ids": [first["id"]]}))["items"][0]["id"] == first["id"]
    different = ok(
        mcp.call(
            "jobs_link", {"job_id": third["id"], "other_id": second["id"], "decision": "different"}
        )
    )
    assert different["id"] == third["id"]


def test_applications_create_and_update_in_batches(app, mcp):
    """Starts and updates preserve the building reserved by a shortlist."""
    first, second, dismissed = jobs(app, 3)
    workspace = app.state.workspace
    workspace.set_triage(second["id"], "shortlisted", second["version"])
    [plot] = ok(mcp.call("applications_list"))["items"]
    assert plot["empty"] is True and plot["building"] == "twintowers"
    workspace.set_triage(dismissed["id"], "dismissed", dismissed["version"], "Not for me.")
    created = ok(
        mcp.call(
            "applications_create",
            {
                "items": [
                    {"job_id": first["id"], "priority": 2, "idempotency_key": "first"},
                    {"job_id": second["id"], "required_documents": ["cv", "letter"]},
                    {"job_id": dismissed["id"]},
                ]
            },
        )
    )
    new, started, refused = created["items"]
    assert new["result"]["created"] is True and new["result"]["stage"] == "shortlisted"
    # Shortlisting started this one: it is returned with the item's fields, not doubled.
    assert started["result"]["created"] is False
    assert started["result"]["missing"] == ["cv", "letter"]
    [planned] = ok(mcp.call("applications_get", {"ids": [started["id"]]}))["items"]
    assert planned["empty"] is False and planned["building"] == plot["building"]
    assert refused["ok"] is False and refused["error"]["status"] == 409
    again = ok(
        mcp.call(
            "applications_create",
            {"items": [{"job_id": first["id"], "priority": 2, "idempotency_key": "first"}]},
        )
    )
    assert again["items"][0]["id"] == new["id"]

    # The owner marks the first one applied; the agent records its reply.
    workspace.update_application(
        new["id"],
        {"expected_version": new["version"], "stage": "applied", "applied_at": "2026-01-05"},
    )
    updated = ok(
        mcp.call(
            "applications_update",
            {
                "items": [
                    {
                        "application_id": new["id"],
                        "reply": {"kind": "interview", "note": "Monday."},
                    },
                    {"application_id": started["id"], "stage": "closed"},
                    {"application_id": "missing", "expected_version": 1, "priority": 1},
                ]
            },
        )
    )
    replied, unclosed, unknown = updated["items"]
    assert (replied["result"]["stage"], replied["result"]["last_reply"]) == (
        "interview",
        "interview",
    )
    assert replied["version"]
    assert unclosed["error"]["code"] == "application_outcome" and unknown["error"]["status"] == 404
    read = ok(mcp.call("applications_get", {"ids": [new["id"]]}))["items"][0]
    assert read["applied_at"].startswith("2026-01-05") and read["replies"][0]["note"] == "Monday."
    fixed = ok(
        mcp.call(
            "applications_update",
            {
                "items": [
                    {
                        "application_id": new["id"],
                        "expected_version": read["version"],
                        "reply_fix": {"reply_id": read["replies"][0]["id"], "delete": True},
                    }
                ]
            },
        )
    )
    assert fixed["items"][0]["ok"]
    # Ready is computed: it cannot be set.
    _, error = mcp.call(
        "applications_update", {"items": [{"application_id": new["id"], "ready": True}]}
    )
    assert error["code"] == "validation"


def test_batch_start_keeps_existing_work_and_fields_the_owner_cleared(app, mcp):
    """Only a new, empty application from a shortlist can take the start fields."""
    workspace = app.state.workspace
    first, second = jobs(app, 2)
    planned = workspace.create_application({"job_id": first["id"], "priority": 1})
    workspace.set_triage(second["id"], "shortlisted", second["version"])
    plot = workspace.list_applications(job_id=second["id"])["items"][0]
    question = {"id": "notice", "label": "Notice period"}
    edited = workspace.update_application(
        plot["id"], {"expected_version": plot["version"], "questions": [question]}
    )
    cleared = workspace.update_application(
        plot["id"], {"expected_version": edited["version"], "questions": []}
    )
    assert cleared["empty"]
    starts = [
        {"job_id": first["id"], "priority": 2},
        {"job_id": second["id"], "questions": [question]},
    ]
    results = ok(mcp.call("applications_create", {"items": starts}))["items"]
    for result, current in zip(results, (planned, cleared), strict=True):
        assert result["result"]["created"] is False
        assert (result["id"], result["version"]) == (current["id"], current["version"])
    assert workspace.get_application(planned["id"])["priority"] == 1
    assert workspace.get_application(cleared["id"])["questions"] == []


def test_reply_corrections_and_removals_need_the_current_application_version(app, mcp):
    """A later note survives a missing or stale version, even in a mixed batch."""
    workspace = app.state.workspace
    (job,) = jobs(app, 1)
    application = workspace.create_application({"job_id": job["id"]})
    key = application["id"]
    sent = workspace.update_application(
        key, {"expected_version": application["version"], "stage": "applied"}
    )
    recorded = workspace.update_application(
        key, {"expected_version": sent["version"], "reply": {"kind": "other"}}
    )
    reply_id = recorded["last_reply"]["id"]
    current = workspace.update_application(
        key, {"expected_version": recorded["version"], "reply": {"id": reply_id, "note": "Monday."}}
    )
    changes = [
        {"application_id": key, "reply_fix": {"reply_id": reply_id, **fix}, **version}
        for version in ({}, {"expected_version": recorded["version"]})
        for fix in ({"note": "Tuesday."}, {"delete": True})
    ]
    results = ok(mcp.call("applications_update", {"items": changes}))["items"]
    assert [item["error"]["status"] for item in results] == [422, 422, 409, 409]
    after = workspace.get_application(key)
    assert after["version"] == current["version"] and after["replies"][0]["note"] == "Monday."


def test_application_fields_change_only_with_the_version_read(app, mcp):
    """Requirements, questions and answers are never overwritten blind."""
    (job,) = jobs(app, 1)
    workspace = app.state.workspace
    application = workspace.create_application({"job_id": job["id"]})
    requirement = {"text": "Synthetic portfolio link.", "blocking": True}
    _, error = mcp.call(
        "applications_update",
        {"items": [{"application_id": application["id"], "requirements": [requirement]}]},
    )
    assert error["code"] == "validation" and "expected_version" in error["details"][0]["message"]
    # The owner resolves something meanwhile: the agent's stale version is refused per item.
    owner = workspace.update_application(
        application["id"], {"expected_version": application["version"], "priority": 1}
    )
    item = {"application_id": application["id"], "requirements": [requirement]}
    stale = ok(mcp.call("applications_update", {"items": [item | {"expected_version": 1}]}))
    assert stale["items"][0]["error"]["code"] == "conflict"
    assert stale["items"][0]["error"]["details"]["current_version"] == owner["version"]
    fresh = ok(
        mcp.call("applications_update", {"items": [item | {"expected_version": owner["version"]}]})
    )
    assert fresh["items"][0]["ok"] and fresh["items"][0]["result"]["missing"][-1].startswith(
        "requirement:"
    )
    # Stage changes and new replies stay version-free.
    closing = {"application_id": application["id"], "stage": "closed", "outcome": "not_pursued"}
    moved = ok(mcp.call("applications_update", {"items": [closing]}))
    assert moved["items"][0]["result"]["stage"] == "closed"


async def test_answers_and_questions_replace_the_whole_value_as_described(app, mcp):
    """The descriptions say "Replaces all answers" and "Replaces the list": the code does."""
    (job,) = jobs(app, 1)
    questions = [{"id": "notice", "label": "Notice period"}, {"id": "permit", "label": "Permit"}]
    application = app.state.workspace.create_application(
        {"job_id": job["id"], "questions": questions}
    )
    application = app.state.workspace.update_application(
        application["id"],
        {
            "expected_version": application["version"],
            "answers": {"notice": "One month.", "permit": "Yes."},
        },
    )
    item = {"application_id": application["id"], "expected_version": application["version"]}
    ok(mcp.call("applications_update", {"items": [item | {"answers": {"notice": "Two months."}}]}))
    read = ok(mcp.call("applications_get", {"ids": [application["id"]]}))["items"][0]
    assert read["answers"] == {"notice": "Two months."}
    item["expected_version"] = read["version"]
    ok(mcp.call("applications_update", {"items": [item | {"questions": questions[:1]}]}))
    read = ok(mcp.call("applications_get", {"ids": [application["id"]]}))["items"][0]
    assert [question["id"] for question in read["questions"]] == ["notice"]
    tools = {tool.name: tool for tool in await app.state.mcp.list_tools()}
    fields = tools["applications_update"].input_schema["properties"]["items"]["items"]
    assert fields["properties"]["answers"]["description"].startswith("Replaces all answers")


def test_jobs_list_tells_two_searches_on_one_site_apart(app, mcp):
    """source is the site; source_id is the saved source that found the job."""
    workspace = app.state.workspace
    first, second = (
        workspace.discovery.create_source(
            SourceCreate(name=name, kind="sites", config={"query": name, "providers": ["linkedin"]})
        )
        for name in ("Data engineer", "Platform engineer")
    )
    found = {}
    for source in (first, second):
        for n in range(2):
            job = workspace.ingest_job(
                {
                    "title": f"{source['name']} {n}",
                    "company": "Example",
                    "posting": f"Synthetic {source['name']} {n}.",
                    "url": f"https://jobs.example.com/{source['id']}/{n}",
                    "metadata": {"source": "linkedin"},
                    "source_id": source["id"],
                }
            )
            found.setdefault(source["id"], []).append(job)
    for jobs_of_source in found.values():
        job = jobs_of_source[0]
        workspace.set_triage(job["id"], "dismissed", job["version"], "Too senior.")
    site = ok(mcp.call("jobs_list", {"source": "linkedin", "triage": "dismissed"}))
    assert site["total"] == 2
    listed = ok(mcp.call("jobs_list", {"source_id": first["id"], "triage": "dismissed"}))
    assert [item["id"] for item in listed["items"]] == [found[first["id"]][0]["id"]]
    rest = mcp.client.get(
        "/api/v1/jobs", params={"source_id": first["id"]}, headers=mcp.token["headers"]
    ).json()
    assert {item["id"] for item in rest["items"]} == {job["id"] for job in found[first["id"]]}


def test_an_application_keeps_a_salary_expectation_under_its_version(app, mcp):
    first, second = jobs(app, 2)
    workspace = app.state.workspace
    workspace.set_triage(second["id"], "shortlisted", second["version"])
    created = ok(
        mcp.call(
            "applications_create",
            {
                "items": [
                    {"job_id": first["id"], "salary": " CHF 95-105k a year "},
                    # A shortlist's application takes the salary of the item.
                    {"job_id": second["id"], "salary": "EUR 4,000 a month"},
                ]
            },
        )
    )
    new, started = (item["id"] for item in created["items"])
    read = ok(mcp.call("applications_get", {"ids": [new, started]}))["items"]
    assert [item["salary"] for item in read] == ["CHF 95-105k a year", "EUR 4,000 a month"]
    # A change needs the version read; a stale one is refused (409) and changes nothing.
    item = {"application_id": new, "salary": "CHF 100k a year"}
    _, error = mcp.call("applications_update", {"items": [item]})
    assert error["code"] == "validation"
    owner = workspace.update_application(
        new, {"expected_version": read[0]["version"], "priority": 2}
    )
    stale = ok(mcp.call("applications_update", {"items": [item | {"expected_version": 1}]}))
    assert stale["items"][0]["error"]["status"] == 409
    assert workspace.get_application(new)["salary"] == "CHF 95-105k a year"
    fresh = item | {"expected_version": owner["version"]}
    ok(mcp.call("applications_update", {"items": [fresh]}))
    changed = workspace.get_application(new)
    assert changed["salary"] == "CHF 100k a year"
    assert changed["version"] == owner["version"] + 1
    # Listed beside the other fields, over REST and MCP; null clears it.
    listed = ok(mcp.call("applications_list", {"job_id": first["id"]}))["items"][0]
    assert listed["salary"] == "CHF 100k a year"
    clear = {"application_id": new, "expected_version": changed["version"], "salary": None}
    ok(mcp.call("applications_update", {"items": [clear]}))
    assert workspace.get_application(new)["salary"] is None
    _, error = mcp.call(
        "applications_update",
        {"items": [clear | {"expected_version": changed["version"] + 1, "salary": "x" * 301}]},
    )
    assert error["code"] == "validation"


async def test_documents_list_searches_revision_text_over_mcp(app, mcp):
    """A fix pass finds every letter that says something without downloading PDFs."""
    assert "documents_list" in {tool.name for tool in await app.state.mcp.list_tools()}
    first, second = jobs(app, 2)
    documents, put = app.state.documents, mcp.client.put
    workspace = app.state.workspace
    applications = [workspace.create_application({"job_id": job["id"]}) for job in (first, second)]
    replaced = source_revision(
        documents, put, applications[0]["id"], "letter", "I admire your synthetic mission."
    )
    current = source_revision(
        documents,
        put,
        applications[0]["id"],
        "letter",
        "I admire your synthetic mission and its tooling.",
        previous_id=replaced["id"],
    )
    source_revision(documents, put, applications[1]["id"], "cv", "Built synthetic services.")
    found = ok(mcp.call("documents_list", {"q": "your synthetic mission"}))
    assert {item["id"] for item in found["items"]} == {replaced["id"], current["id"]}
    found = ok(mcp.call("documents_list", {"q": "your synthetic mission", "current": True}))
    assert [(item["id"], item["complete"]) for item in found["items"]] == [(current["id"], True)]
    full = ok(mcp.call("documents_list", {"kind": "cv", "summary": False}))
    assert full["items"][0]["text"] == "Built synthetic services."
    # The REST route answers as before.
    rest = mcp.client.get(
        "/api/v1/documents",
        params={"application_id": applications[0]["id"]},
        headers=mcp.token["headers"],
    ).json()
    assert rest["total"] == 2 and "text" not in rest["items"][0]


def test_career_and_highlights_are_saved_in_batches_with_versions(app, mcp):
    saved = ok(
        mcp.call(
            "career_save",
            {
                "items": [
                    {
                        "kind": "experience",
                        "title": "Engineer",
                        "narrative": "Built APIs.",
                        "idempotency_key": "e1",
                    },
                    {"title": ""},
                ]
            },
        )
    )
    entry, invalid = saved["items"]
    # A failed create has no id; MCP leaves empty fields out.
    assert entry["ok"] and invalid["error"]["code"] == "validation" and "id" not in invalid
    highlights = ok(
        mcp.call(
            "highlights_save",
            {
                "items": [
                    {"career_id": entry["id"], "text": "Reduced latency by 20%."},
                    {"career_id": entry["id"], "text": "Wrote docs."},
                ]
            },
        )
    )
    first = highlights["items"][0]
    stale = ok(
        mcp.call(
            "highlights_save",
            {"items": [{"highlight_id": first["id"], "expected_version": 9, "approved": False}]},
        )
    )["items"][0]
    assert stale["error"]["details"] == {"current_version": first["version"], "id": first["id"]}
    read = ok(mcp.call("career_get", {"ids": [entry["id"], "missing"]}))
    assert read["missing"] == ["missing"]
    assert [item["text"] for item in read["items"][0]["highlights"]] == [
        "Reduced latency by 20%.",
        "Wrote docs.",
    ]
    updated = ok(
        mcp.call(
            "career_save",
            {
                "items": [
                    {
                        "career_id": entry["id"],
                        "expected_version": entry["version"],
                        "title": "Lead",
                    }
                ]
            },
        )
    )
    assert updated["items"][0]["result"]["title"] == "Lead"
    # An update item without its version fails alone.
    result = ok(mcp.call("career_save", {"items": [{"career_id": entry["id"], "title": "X"}]}))
    assert result["items"][0]["error"]["details"][0]["field"] == ["expected_version"]
    template = ok(
        mcp.call("templates_save", {"name": "CV", "kind": "cv", "tex": "\\documentclass{article}"})
    )
    changed = ok(
        mcp.call(
            "templates_save",
            {
                "template_id": template["id"],
                "expected_version": template["version"],
                "guidance": "Short.",
            },
        )
    )
    assert changed["guidance"] == "Short."
    assert ok(mcp.call("templates_get", {"template_id": template["id"]}))["tex"].startswith("\\doc")


def test_sources_and_collection_through_the_agent_tools(app, mcp):
    saved = ok(
        mcp.call(
            "sources_save",
            {
                "items": [
                    {
                        "name": "Engineer searches",
                        "kind": "sites",
                        "config": {"query": "engineer", "providers": ["linkedin"]},
                    },
                    {"source_id": "missing", "expected_version": 1, "enabled": False},
                ]
            },
        )
    )
    source, unknown = saved["items"]
    assert (
        source["ok"] and source["result"]["enabled"] is False and unknown["error"]["status"] == 404
    )
    detail = ok(mcp.call("sources_get", {"source_id": source["id"]}))
    assert detail["config"]["query"] == "engineer"
    _, error = mcp.call("sources_run", {"source_id": source["id"]})
    assert error["code"] == "validation"
    collection = ok(mcp.call("collection_get", {"include": ["kinds", "providers", "fetches"]}))
    assert collection["kinds"]["items"] and collection["providers"]
    changed = ok(
        mcp.call(
            "collection_update",
            {"expected_version": collection["version"], "enabled": False, "cancel": ["missing"]},
        )
    )
    assert changed["enabled"] is False and changed["results"]["items"][0]["error"]["status"] == 404
    _, stale = mcp.call("collection_update", {"expected_version": collection["version"]})
    assert stale["status"] == 409 and stale["details"]["id"] == "collection"


def test_agent_reads_and_writes_say_what_to_do_next(app, mcp, monkeypatch):
    # A URL whose posting cannot be read keeps the job and says the text is needed.
    async def unreadable(body, discovery):
        return body.model_copy(update={"metadata": {"extraction": "needs_text"}})

    monkeypatch.setattr("chai.jobs.fetching.complete_input", unreadable)
    bare = ok(mcp.call("jobs_create", {"url": "https://example.test/jobs/1"}))
    assert bare["needs_text"] is True
    full = ok(mcp.call("jobs_create", {"title": "Synthetic role 2", "posting": "Build APIs."}))
    assert full["needs_text"] is False
    # Skills are listed with the description an agent chooses by.
    context = ok(mcp.call("workspace_context"))
    skills = {item["name"]: item["use"] for item in context["skills"]}
    listed = {item["name"]: item for item in app.state.workspace.skills.list()}
    assert skills["triage-jobs"] == listed["triage-jobs"]["description"]
    # A skill's link to another skill's file resolves.
    linked = ok(
        mcp.call(
            "skills_get",
            {"name": "maintain-career", "path": "../prepare-applications/references/writing.md"},
        )
    )
    assert linked["name"] == "prepare-applications"
    _, error = mcp.call("sources_list", {"limit": 0})
    assert error["code"] == "validation"


def test_the_owner_lifts_a_provider_pause_over_rest(app, client):
    later = (datetime.now(UTC) + timedelta(hours=2)).isoformat(timespec="microseconds")
    app.state.workspace.db.execute(
        "UPDATE providers SET runtime=? WHERE id='linkedin'",
        (json.dumps({"cooldown_until": later}),),
    )
    providers = client.get("/api/v1/providers").json()["items"]
    linkedin = next(item for item in providers if item["id"] == "linkedin")
    assert linkedin["runtime"]["cooldown_until"] == later
    lifted = client.patch(
        "/api/v1/providers/linkedin",
        json={"expected_version": linkedin["version"], "clear_cooldown": True},
    ).json()
    assert lifted["runtime"]["cooldown_until"] is None


def schema_objects(value):
    """Every JSON-schema object inside ``value``."""
    if isinstance(value, dict):
        yield value
        for item in value.values():
            yield from schema_objects(item)
    elif isinstance(value, list):
        for item in value:
            yield from schema_objects(item)


async def test_tool_schemas_have_no_titles_and_idempotency_keys_have_one_length(app):
    tools = await app.state.mcp.list_tools()
    for tool in tools:
        titles = [
            s["title"] for s in schema_objects(tool.input_schema) if isinstance(s.get("title"), str)
        ]
        assert not titles, tool.name
    lengths = set()
    for name, schema in app.openapi()["components"]["schemas"].items():
        key = schema.get("properties", {}).get("idempotency_key")
        if key:
            for option in [key, *key.get("anyOf", [])]:
                if option.get("type") == "string":
                    lengths.add((name, option.get("maxLength")))
    assert lengths and {length for _, length in lengths} == {200}, sorted(lengths)


async def test_a_reply_without_a_date_is_recorded_on_today(app, client):
    workspace = app.state.workspace
    job = workspace.ingest_job({"title": "Synthetic analyst", "posting": "Model data."})
    application = workspace.create_application({"job_id": job["id"]})
    application = workspace.update_application(
        application["id"], {"expected_version": application["version"], "stage": "applied"}
    )
    tools = await app.state.mcp.list_tools()
    tool = next(item for item in tools if item.name == "applications_update")
    value = json.dumps(tool.input_schema)
    assert "today when omitted" in value
    required = [schema.get("required", []) for schema in schema_objects(tool.input_schema)]
    assert not any("date" in names for names in required)

    recorded = client.patch(
        f"/api/v1/applications/{application['id']}",
        json={
            "expected_version": application["version"],
            "reply": {"kind": "interview", "note": "Call next week."},
        },
    )
    assert recorded.status_code == 200, recorded.text
    body = recorded.json()
    assert body["stage"] == "interview" and body["replies"][0]["date"] == today()


def test_mcp_errors_keep_code_status_details_and_current_version(app, mcp):
    job = app.state.workspace.ingest_job({"title": "Synthetic engineer", "posting": "Build."})
    _, missing = mcp.call("documents_get", {"document_id": "unknown"})
    assert missing == {
        "code": "not_found",
        "status": 404,
        "message": "Document revision was not found.",
        "details": None,
    }
    _, stale = mcp.call(
        "jobs_update", {"job_id": job["id"], "expected_version": 99, "title": "Changed"}
    )
    assert stale["code"] == "conflict" and stale["status"] == 409
    assert stale["details"] == {"current_version": job["version"], "id": job["id"]}
    _, invalid = mcp.call("jobs_get", {})
    assert invalid["code"] == "validation" and invalid["status"] == 422
    assert invalid["details"][0]["field"] == ["ids"]
    # Sync tools run in worker threads, off the event loop.
    workspace = app.state.workspace
    original = workspace.get_job
    seen = []

    def record(*args, **kwargs):
        try:
            asyncio.get_running_loop()
            seen.append("event loop")
        except RuntimeError:
            seen.append("worker thread")
        return original(*args, **kwargs)

    workspace.get_job = record
    value, error = mcp.call("jobs_get", {"ids": [job["id"]]})
    assert error is None and value["items"]
    assert seen and set(seen) == {"worker thread"}, seen


def test_city_choices_are_local_and_only_the_owner_picks_one(mcp, owner_token):
    """The same names reach both callers. Picking a city keeps the owner's words."""
    client = mcp.client
    client.headers.update(owner_token["headers"])
    places = client.get("/api/v1/collection", params={"place": "Paris"}).json()["places"]
    assert places == ok(mcp.call("collection_get", {"place": "Paris"}))["places"]
    france, texas = (
        next(p for p in places if p["state"] == state) for state in ("Île-de-France", "Texas")
    )
    assert france["name"] == texas["name"] == "Paris" and france["id"] != texas["id"]
    before = client.get("/api/v1/preferences").json()
    version = before["settings"]["version"]
    body = {"expected_version": version, "city": {"id": texas["id"], "km": 35}}
    assert (
        client.patch("/api/v1/settings", json=body, headers=mcp.token["headers"]).status_code == 403
    )
    for bad in ({"id": 999999999, "km": 30}, {"id": texas["id"], "km": -1}):
        assert client.patch("/api/v1/settings", json=body | {"city": bad}).status_code == 422
    saved = client.patch("/api/v1/settings", json=body).json()
    assert saved["city"] == texas | {"km": 35}
    assert client.patch("/api/v1/settings", json=body).status_code == 409
    read = client.get("/api/v1/preferences").json()
    assert read["sections"] == before["sections"] and read["settings"] == saved
    clear = client.patch(
        "/api/v1/settings", json={"expected_version": saved["version"], "city": None}
    )
    assert clear.json()["city"] is None


def test_a_source_keeps_the_same_circle_through_mcp_and_rest(mcp, owner_token):
    """The source keeps the chosen ID and distance. Both callers see its current name."""
    tools = {tool["name"]: tool["inputSchema"] for tool in mcp.rpc("tools/list")["tools"]}
    fields = tools["sources_save"]["properties"]["items"]["items"]["properties"]
    assert fields["kind"]["type"] == "string" and "greenhouse" in fields["kind"]["enum"]
    choice = {"id": 4717560, "km": 35}
    source = {
        "name": "Example",
        "kind": "greenhouse",
        "config": {"board": "example"},
        "filters": {"circles": [choice]},
    }
    saved = ok(mcp.call("sources_save", {"items": [source]}))["items"][0]
    assert saved["ok"]
    detail = ok(mcp.call("sources_get", {"source_id": saved["id"]}))
    response = mcp.client.get(f"/api/v1/sources/{saved['id']}", headers=owner_token["headers"])
    assert response.status_code == 200
    assert response.json()["filters"]["circles"] == [choice]
    assert response.json()["circles"] == detail["circles"]
    assert detail["circles"][0]["state"] == "Texas"


def test_projects_can_name_visible_jobs_only(app, mcp):
    """Hiding a job removes its id from a linked project's agent view."""

    def save(**fields):
        """Use the ordinary batch operation with one change."""
        return ok(mcp.call("career_save", {"items": [fields]}))["items"][0]

    job = save(title="Engineer", separate=True)
    project = save(title="Map", kind="project", job_id=job["id"])
    items = ok(mcp.call("career_get", {"ids": [project["id"], job["id"]]}))["items"]
    assert items[0]["job_id"] == job["id"] and items[1]["separate"]
    with app.state.workspace.db.transaction() as conn:
        conn.execute("UPDATE knowledge SET visibility='hidden' WHERE id=?", (job["id"],))
    read = ok(mcp.call("career_get", {"ids": [project["id"]]}))
    assert job["id"] not in json.dumps(read)
    assert not save(title="Atlas", kind="project", job_id=job["id"])["ok"]
