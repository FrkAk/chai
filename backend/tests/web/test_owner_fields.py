"""Owner-only fields: the stamp Applied, approved wording, merges and provider policy.

The shared services refuse an agent token with 403 forbidden, so REST, MCP and each
batch item refuse alike and leave the record unchanged. The owner's session and an
owner token pass. An agent still records replies, moves between sent stages, writes
draft highlights, keeps two jobs apart, stops collection, cancels and retries.
"""

import itertools

import pytest

from chai.career.models import EntryCreate, HighlightCreate
from chai.jobs.discovery.models import SourceCreate

NUMBERS = itertools.count()


def ok(result):
    """The value of an MCP call that must succeed."""
    value, error = result
    assert error is None, error
    return value


def forbidden(error):
    """An owner-only refusal: 403 forbidden, naming the authority it needs."""
    assert (error["status"], error["code"]) == (403, "forbidden")
    assert error["details"] == {"token_kind": "agent", "required": "owner"}
    assert error["message"].startswith("An agent token cannot ")


def rest(mcp, credential, method, path, body=None):
    """A REST call whose only credential is ``credential`` (a token or the session)."""
    return mcp.client.request(method, "/api/v1" + path, json=body, headers=credential["headers"])


@pytest.fixture
def session(app, owner_session):
    """The owner's browser session as headers, like a token: one client serves MCP and
    REST, because the MCP session manager of an app runs once."""
    cookie, csrf = owner_session
    return {"headers": {"Cookie": f"{app.state.auth.cookie}={cookie}", "X-CSRF-Token": csrf}}


# Applications: whether and when an application was sent.

STARTS = {
    "shortlisted": [],
    "applied": [{"stage": "applied", "applied_at": "2026-01-05"}],
    "applied without its day": [{"stage": "applied"}, {"applied_at": None}],
    "accepted without its day": [{"stage": "closed", "outcome": "accepted", "applied_at": None}],
    "closed unsent": [{"stage": "closed", "outcome": "not_pursued"}],
}


def application(workspace, start):
    """A synthetic application brought to ``start`` (a key of STARTS) by the system."""
    number = next(NUMBERS)
    job = workspace.ingest_job(
        {"title": f"Synthetic engineer {number}", "posting": f"Build APIs {number}."}
    )
    record = workspace.create_application({"job_id": job["id"]})
    for step in STARTS[start]:
        record = workspace.update_application(
            record["id"], {"expected_version": record["version"], **step}
        )
    return record


def sent_state(workspace, application_id):
    """What a refused change must leave as it was."""
    record = workspace.get_application(application_id)
    return record["version"], record["stage"], record["outcome"], record["applied_at"]


@pytest.mark.parametrize(
    ("start", "change"),
    [
        ("shortlisted", {"stage": "applied"}),
        ("shortlisted", {"stage": "applied", "applied_on": "2026-01-05"}),
        ("shortlisted", {"stage": "interview"}),
        ("shortlisted", {"stage": "closed", "outcome": "accepted"}),
        ("shortlisted", {"stage": "applied", "applied_on": None}),
        ("shortlisted", {"stage": "interview", "applied_on": None}),
        ("shortlisted", {"stage": "offer", "applied_on": None}),
        ("shortlisted", {"stage": "closed", "outcome": "accepted", "applied_on": None}),
        ("closed unsent", {"outcome": "accepted"}),
        ("applied", {"applied_on": "2026-01-06"}),
        ("applied", {"stage": "shortlisted"}),
        ("applied without its day", {"stage": "shortlisted"}),
        ("accepted without its day", {"stage": "shortlisted"}),
        ("accepted without its day", {"outcome": "not_pursued"}),
        ("applied without its day", {"reply": {"kind": "interview"}}),
    ],
    ids=[
        "stamp applied",
        "applied_on",
        "shortlisted to interview",
        "accept unsent",
        "applied without a day",
        "interview without a day",
        "offer without a day",
        "accept without a day",
        "accept a closed application",
        "another sent day",
        "undo applied",
        "undo without its day",
        "undo acceptance without its day",
        "change an undated acceptance",
        "reply fills the sent day",
    ],
)
def test_only_the_owner_changes_whether_and_when_an_application_was_sent(
    app, mcp, session, owner_token, start, change
):
    workspace = app.state.workspace
    target, other = application(workspace, start), application(workspace, "shortlisted")
    before = sent_state(workspace, target["id"])
    patch = {("applied_at" if key == "applied_on" else key): value for key, value in change.items()}
    patch["expected_version"] = target["version"]
    # One refused item and one allowed item in a batch: each has its own result.
    refused, closed = ok(
        mcp.call(
            "applications_update",
            {
                "items": [
                    {"application_id": target["id"], **change},
                    {"application_id": other["id"], "stage": "closed", "outcome": "not_pursued"},
                ]
            },
        )
    )["items"]
    forbidden(refused["error"])
    assert closed["ok"] and closed["result"]["stage"] == "closed"
    response = rest(mcp, mcp.token, "PATCH", f"/applications/{target['id']}", patch)
    assert response.status_code == 403
    forbidden(response.json()["error"])
    assert sent_state(workspace, target["id"]) == before
    # The owner's session and an owner token make the same change.
    response = rest(mcp, session, "PATCH", f"/applications/{target['id']}", patch)
    assert response.status_code == 200, response.text
    if "applied_at" in patch and patch["applied_at"] is None:
        assert response.json()["applied_at"] is None
    again = application(workspace, start)
    item = {"application_id": again["id"], **change}
    batch = rest(mcp, owner_token, "PATCH", "/applications/batch", {"items": [item]}).json()
    assert batch["items"][0]["ok"], batch


@pytest.mark.parametrize("history", ["sent", "missing", "unsent"])
def test_an_agent_can_return_only_unsent_work_to_shortlisted(app, mcp, session, history):
    """Keep the owner's undo separate from reopening an unsent application."""
    workspace = app.state.workspace
    target = application(
        workspace, "applied without its day" if history == "sent" else "shortlisted"
    )
    key = target["id"]
    path = f"/applications/{key}"
    close = {"expected_version": target["version"], "stage": "closed", "outcome": "not_pursued"}
    closed = rest(mcp, mcp.token, "PATCH", path, close)
    assert closed.status_code == 200 and closed.json()["applied_at"] is None
    if history == "missing":
        workspace.db.execute("DELETE FROM events WHERE application_id=?", (key,))
    # A later edit to a closed application keeps its stage.
    edited = workspace.update_application(
        key, {"expected_version": closed.json()["version"], "priority": 2}
    )
    patch = {"expected_version": edited["version"], "stage": "shortlisted"}
    batch = {"items": [{"application_id": key, **patch}]}
    result = ok(mcp.call("applications_update", batch))["items"][0]
    if history == "unsent":
        assert result["ok"] and result["result"]["stage"] == "shortlisted"
        return
    assert not result["ok"]
    forbidden(result["error"])
    response = rest(mcp, mcp.token, "PATCH", "/applications/batch", batch)
    forbidden(response.json()["items"][0]["error"])
    response = rest(mcp, mcp.token, "PATCH", path, patch)
    assert response.status_code == 403
    forbidden(response.json()["error"])
    assert sent_state(workspace, key) == (edited["version"], "closed", "not_pursued", None)
    assert rest(mcp, session, "PATCH", path, patch).json()["stage"] == "shortlisted"


@pytest.mark.parametrize(
    ("start", "change", "stage"),
    [
        ("applied", {"stage": "interview"}, "interview"),
        ("applied", {"reply": {"kind": "interview", "note": "Monday."}}, "interview"),
        ("shortlisted", {"stage": "closed", "outcome": "not_pursued"}, "closed"),
        ("closed unsent", {"stage": "shortlisted"}, "shortlisted"),
    ],
    ids=["applied to interview", "reply", "close unsent", "reopen unsent"],
)
def test_an_agent_records_replies_and_moves_an_application_that_keeps_its_sent_day(
    app, mcp, start, change, stage
):
    workspace = app.state.workspace
    target = application(workspace, start)
    item = {"application_id": target["id"], **change}
    result = ok(mcp.call("applications_update", {"items": [item]}))["items"][0]
    assert result["ok"] and result["result"]["stage"] == stage, result
    assert workspace.get_application(target["id"])["applied_at"] == target["applied_at"]


# Highlights: approval, ★ always include and the wording of an approved highlight.

OTHER_ENTRY = object()


@pytest.fixture
def entries(app):
    """Two synthetic career entries, and on the first a draft, an approved and a ★
    highlight by name, all written by the system."""
    career = app.state.career
    first, second = (
        career.create_entry(EntryCreate(kind="project", title=title, narrative="Built APIs."))
        for title in ("Synthetic API", "Synthetic pipeline")
    )
    highlights = {
        name: career.create_highlight(
            HighlightCreate(career_id=first["id"], text=f"Cut latency by 20% ({name}).", **flags)
        )
        for name, flags in (
            ("draft", {}),
            ("approved", {"approved": True}),
            ("starred", {"approved": True, "always_include": True}),
        )
    }
    return first, second, highlights


@pytest.mark.parametrize(
    ("start", "change"),
    [
        (None, {"text": "Cut latency by 30%.", "approved": True}),
        (None, {"text": "Cut latency by 30%.", "always_include": True}),
        ("draft", {"approved": True}),
        ("approved", {"always_include": True}),
        ("approved", {"text": "Cut latency by 30%."}),
        ("approved", {"career_id": OTHER_ENTRY}),
        ("approved", {"approved": False}),
        ("approved", {"approved": False, "text": "Cut latency by 30%."}),
    ],
    ids=[
        "create approved",
        "create starred",
        "approve",
        "star",
        "reword approved",
        "move approved",
        "withdraw approval",
        "withdraw and reword",
    ],
)
def test_only_the_owner_approves_stars_or_changes_approved_highlights(
    app, mcp, session, owner_token, entries, start, change
):
    first, second, highlights = entries
    change = {key: second["id"] if value is OTHER_ENTRY else value for key, value in change.items()}
    if start is None:
        body = item = {"career_id": first["id"], **change}
        method, path = "POST", "/career/highlights"
    else:
        version = highlights[start]["version"]
        item = {"highlight_id": highlights[start]["id"], "expected_version": version, **change}
        body = {"expected_version": version, **change}
        method, path = "PATCH", f"/career/highlights/{highlights[start]['id']}"
    draft = {"career_id": first["id"], "text": "Wrote the runbook."}
    refused, created = ok(mcp.call("highlights_save", {"items": [item, draft]}))["items"]
    forbidden(refused["error"])
    assert created["ok"] and created["result"]["approved"] is False
    response = rest(mcp, mcp.token, method, path, body)
    assert response.status_code == 403
    forbidden(response.json()["error"])
    if start is not None:
        assert app.state.career.get_highlight(highlights[start]["id"]) == highlights[start]
    # The owner's session makes the change; an owner token also creates in a batch.
    response = rest(mcp, session, method, path, body)
    assert response.status_code in (200, 201), response.text
    if start is None:
        batch = rest(mcp, owner_token, "POST", "/career/highlights/batch", {"items": [item]})
        assert batch.json()["items"][0]["ok"], batch.text


@pytest.mark.parametrize(
    ("start", "change"),
    [
        ("draft", {"text": "Cut latency by 30%."}),
        ("starred", {"always_include": False}),
        ("approved", {"position": 5}),
    ],
    ids=["reword draft", "unstar", "reorder approved"],
)
def test_an_agent_rewords_drafts_unstars_and_reorders(app, mcp, entries, start, change):
    highlight = entries[2][start]
    item = {"highlight_id": highlight["id"], "expected_version": highlight["version"], **change}
    result = ok(mcp.call("highlights_save", {"items": [item]}))["items"][0]
    assert result["ok"], result
    stored = app.state.career.get_highlight(highlight["id"])
    assert {key: stored[key] for key in change} == change


# Duplicates: merging is the owner's; telling two jobs apart is not.


def test_only_the_owner_merges_jobs(app, mcp, session, owner_token):
    workspace = app.state.workspace
    first, second, third, fourth = (
        workspace.ingest_job({"title": f"Synthetic analyst {n}", "posting": f"Model data {n}."})
        for n in range(4)
    )
    link = {"other_id": second["id"], "decision": "same", "expected_version": first["version"]}
    _, error = mcp.call("jobs_link", {"job_id": first["id"], **link})
    forbidden(error)
    merge = {
        "target_id": second["id"],
        "expected_version": first["version"],
        "target_version": second["version"],
    }
    response = rest(mcp, mcp.token, "POST", f"/jobs/{first['id']}/merge", merge)
    assert response.status_code == 403
    forbidden(response.json()["error"])
    assert workspace.get_job(first["id"])["version"] == first["version"]
    different = {"job_id": third["id"], "other_id": second["id"], "decision": "different"}
    assert ok(mcp.call("jobs_link", different))["id"] == third["id"]
    # The owner's session links the pair; an owner token merges another one.
    response = rest(mcp, session, "POST", f"/jobs/{first['id']}/link", link)
    assert response.status_code == 200 and response.json()["id"] == second["id"]
    merge = {
        "target_id": second["id"],
        "expected_version": fourth["version"],
        "target_version": workspace.get_job(second["id"])["version"],
    }
    response = rest(mcp, owner_token, "POST", f"/jobs/{fourth['id']}/merge", merge)
    assert response.status_code == 200, response.text


# Collection: provider policy and turning collection on are the owner's.


def test_only_the_owner_changes_provider_policy_or_turns_collection_on(
    app, mcp, session, owner_token
):
    discovery = app.state.workspace.discovery
    discovery.create_source(
        SourceCreate(
            name="Synthetic search",
            kind="sites",
            config={"query": "x", "providers": ["linkedin"]},
            enabled=True,
        )
    )
    (task,) = discovery.list_tasks(state="queued")["items"]
    linkedin = discovery.providers.get("linkedin")
    stricter = {"expected_version": linkedin["version"], "min_interval_seconds": 30.0}
    lifted = {"expected_version": linkedin["version"], "clear_cooldown": True}
    for body in (stricter, lifted):
        response = rest(mcp, mcp.token, "PATCH", "/providers/linkedin", body)
        assert response.status_code == 403
        forbidden(response.json()["error"])
    # The agent turns collection off and stops a fetch.
    version = discovery.get_collection()["version"]
    stopped = ok(
        mcp.call(
            "collection_update",
            {"expected_version": version, "enabled": False, "cancel": [task["id"]]},
        )
    )
    (cancel,) = stopped["results"]["items"]
    assert stopped["enabled"] is False and cancel["result"]["state"] == "cancelled"
    retried = ok(
        mcp.call("collection_update", {"expected_version": version + 1, "retry": [task["id"]]})
    )
    assert retried["results"]["items"][0]["result"]["state"] == "queued"
    _, error = mcp.call("collection_update", {"expected_version": version + 1, "enabled": True})
    forbidden(error)
    assert discovery.get_collection()["enabled"] is False
    assert discovery.providers.get("linkedin") == linkedin
    # The owner's session turns it on again; an owner token changes the provider.
    on = {"expected_version": version + 1, "enabled": True}
    response = rest(mcp, session, "PATCH", "/collection", on)
    assert response.status_code == 200 and response.json()["enabled"] is True
    for body in (stricter, {**lifted, "expected_version": linkedin["version"] + 1}):
        response = rest(mcp, owner_token, "PATCH", "/providers/linkedin", body)
        assert response.status_code == 200, response.text


async def test_collection_update_offers_an_agent_no_provider_limits(app):
    tools = {tool.name: tool for tool in await app.state.mcp.list_tools()}
    assert "providers" not in tools["collection_update"].input_schema["properties"]
