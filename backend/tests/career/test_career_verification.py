"""Verified career facts: verification and visibility are the owner's.

An agent token creates and edits unverified career entries. The wording of a verified
entry, the profile's name and contact details and the review itself are the owner's: the
shared services refuse an agent token with 403 forbidden on REST, MCP and in each batch
item, and leave the record unchanged. A hidden fact, and a hidden entry's files, never
reach an agent token's reads, and its revisions cannot cite one.
The upgrade's side is in test_upgrade.py, the routes' in test_access.py.
"""

import pytest

from chai.career.models import CareerReview, EntryCreate, EntryUpdate, HighlightCreate
from chai.desk.documents import UploadReservation
from document_fixtures import text_pdf
from web.test_owner_fields import forbidden, ok, rest

DATES = {"kind": "period", "start": "2021-03", "current": True}


@pytest.fixture
def session(app, owner_session):
    """The owner's browser session as headers, like a token (see test_owner_fields)."""
    cookie, csrf = owner_session
    return {"headers": {"Cookie": f"{app.state.auth.cookie}={cookie}", "X-CSRF-Token": csrf}}


def entry(career, title="Synthetic API", dates=DATES, kind="experience", **review):
    """A synthetic entry written by the system with one highlight, reviewed as ``review`` says."""
    record = career.create_entry(
        EntryCreate(
            kind=kind,
            title=title,
            organization="Example GmbH",
            dates=dates,
            skills=["Python"],
            narrative="Built APIs.",
        )
    )
    career.create_highlight(HighlightCreate(career_id=record["id"], text=f"{title}: 20% faster."))
    if review:
        item = {"type": "entry", "id": record["id"], "expected_version": 1, **review}
        career.review_facts(CareerReview(items=[item]))
    return career.get_entry(record["id"])


def test_an_agent_adds_and_edits_unverified_entries(app, mcp):
    """An agent token creates and rewords an entry, which stays unverified and visible."""
    saved = ok(mcp.call("career_save", {"items": [{"title": "Synthetic pipeline"}]}))
    created = saved["items"][0]["result"]
    change = {"career_id": created["id"], "expected_version": 1, "narrative": "Moved jobs."}
    assert ok(mcp.call("career_save", {"items": [change]}))["items"][0]["ok"]
    (read,) = ok(mcp.call("career_get", {"ids": [created["id"]]}))["items"]
    assert read["verified"] is False and "language" not in read
    assert (read["visibility"], read["narrative"]) == ("visible", "Moved jobs.")


LOCKED = {
    "kind": "project",
    "title": "Staff engineer",
    "organization": "Other GmbH",
    "dates": {"kind": "single", "start": "2020"},
    "skills": ["Go"],
    "narrative": "Led the platform team.",
    "metadata": {"location": "Graz"},
}


@pytest.mark.parametrize("field", LOCKED)
def test_only_the_owner_changes_the_kind_or_wording_of_a_verified_entry(app, mcp, session, field):
    """A verified entry's kind and wording refuse an agent token and take the owner's change."""
    career = app.state.career
    kind = "project" if field == "metadata" else "experience"
    verified, draft = entry(career, kind=kind, verified=True), entry(career, "Synthetic CLI")
    change = {field: LOCKED[field]}
    item = {"career_id": verified["id"], "expected_version": verified["version"], **change}
    other = {"career_id": draft["id"], "expected_version": draft["version"], **change}
    refused, edited = ok(mcp.call("career_save", {"items": [item, other]}))["items"]
    forbidden(refused["error"])
    assert edited["ok"], edited
    path = f"/career/entries/{verified['id']}"
    body = {"expected_version": verified["version"], **change}
    response = rest(mcp, mcp.token, "PATCH", path, body)
    assert response.status_code == 403
    forbidden(response.json()["error"])
    assert career.get_entry(verified["id"]) == verified
    # The owner rewords it, and it stays verified: the owner wrote it.
    response = rest(mcp, session, "PATCH", path, body)
    assert response.status_code == 200, response.text
    assert response.json()["verified"] is True
    assert response.json()[field] == career.get_entry(verified["id"])[field] != verified[field]


def test_an_agent_reorders_a_verified_entry(app, mcp):
    """Position and metadata of a verified entry stay open to an agent token, and its place stays."""
    career = app.state.career
    verified = entry(career, verified=True)
    verified = career.update_entry(
        verified["id"],
        EntryUpdate(expected_version=verified["version"], metadata={"location": "Linz"}),
    )
    item = {
        "career_id": verified["id"],
        "expected_version": verified["version"],
        "position": 7,
        "metadata": {"source": "CV 2026"},
    }
    assert ok(mcp.call("career_save", {"items": [item]}))["items"][0]["ok"]
    stored = career.get_entry(verified["id"])
    assert (stored["position"], stored["verified"]) == (7, True)
    assert stored["metadata"] == {"location": "Linz", "source": "CV 2026"}
    item = {"career_id": verified["id"], "expected_version": stored["version"]}
    for place in ("Graz", None):
        change = item | {"metadata": {"location": place}}
        (refused,) = ok(mcp.call("career_save", {"items": [change]}))["items"]
        forbidden(refused["error"])
        assert "change the place" in refused["error"]["message"]
    assert career.get_entry(verified["id"]) == stored


@pytest.mark.parametrize(
    "dates", [DATES, {"kind": "single", "start": "2020-05"}], ids=["current period", "single"]
)
def test_an_agent_sends_back_the_dates_it_read_of_a_verified_entry(app, mcp, dates):
    """Dates as an agent token read them, sent back with another change, change nothing."""
    verified = entry(app.state.career, dates=dates, verified=True)
    (read,) = ok(mcp.call("career_get", {"ids": [verified["id"]]}))["items"]
    body = {
        "expected_version": read["version"],
        "dates": read["dates"],
        "metadata": {"source": "CV 2026"},
    }
    response = rest(mcp, mcp.token, "PATCH", f"/career/entries/{verified['id']}", body)
    assert response.status_code == 200, response.text
    assert response.json()["dates"] == verified["dates"]
    assert response.json()["metadata"] == {"source": "CV 2026"}


def test_the_owner_reviews_entries_and_highlights_in_one_request(app, mcp, session):
    """One review sets the flags of entries and highlights, records each change, and repeats
    as a no-op."""
    career = app.state.career
    record = entry(career)
    (highlight,) = career.list_highlights(career_id=record["id"])["items"]
    items = [
        {
            "type": "entry",
            "id": record["id"],
            "expected_version": record["version"],
            "verified": True,
            "visibility": "ask",
        },
        {
            "type": "highlight",
            "id": highlight["id"],
            "expected_version": highlight["version"],
            "visibility": "hidden",
        },
    ]
    response = rest(mcp, session, "PATCH", "/career/review", {"items": items})
    assert response.status_code == 200, response.text
    assert response.json()["items"] == [
        {
            "type": "entry",
            "id": record["id"],
            "version": 2,
            "verified": True,
            "visibility": "ask",
        },
        {
            "type": "highlight",
            "id": highlight["id"],
            "version": 2,
            "verified": False,
            "visibility": "hidden",
        },
    ]
    stored = career.get_entry(record["id"])
    assert (stored["verified"], stored["visibility"]) == (True, "ask")
    changes = app.state.workspace.events.list_events({"actor": "owner"})["items"]
    assert {(item["kind"], tuple(item["payload"]["fields"])) for item in changes} == {
        ("career_updated", ("verified", "visibility")),
        ("highlight_updated", ("visibility",)),
    }
    # The same review again changes nothing.
    items = [{**item, "expected_version": 2} for item in items]
    again = rest(mcp, session, "PATCH", "/career/review", {"items": items}).json()
    assert [item["version"] for item in again["items"]] == [2, 2]


def test_the_owner_hides_a_highlight_approved_without_a_language(app, mcp, session):
    """An approved line without a language stays approved through review."""
    career = app.state.career
    record = entry(career)
    (draft,) = career.list_highlights(career_id=record["id"])["items"]
    body = {"expected_version": draft["version"], "approved": True}
    approved = rest(mcp, session, "PATCH", f"/career/highlights/{draft['id']}", body).json()
    item = {"type": "highlight", "id": draft["id"], "expected_version": approved["version"]}
    hide = {"items": [{**item, "visibility": "hidden"}]}
    response = rest(mcp, session, "PATCH", "/career/review", hide)
    assert response.status_code == 200, response.text
    assert response.json()["items"][0]["verified"] is True
    again = {"items": [{**item, "expected_version": approved["version"] + 1, "verified": True}]}
    response = rest(mcp, session, "PATCH", "/career/review", again)
    assert response.json()["items"][0]["verified"] is True


@pytest.mark.parametrize(
    ("change", "status", "code"),
    [
        ({"language": "en"}, 422, "validation"),
        ({"expected_version": 9}, 409, "conflict"),
        ({"type": "highlight", "visibility": "ask"}, 422, "validation"),
        ({"id": "missing"}, 404, "not_found"),
    ],
    ids=["obsolete label", "stale version", "highlight ask first", "unknown fact"],
)
def test_a_refused_item_refuses_the_whole_review(app, mcp, session, change, status, code):
    """A review is atomic: one refused item leaves every fact in it unchanged."""
    career = app.state.career
    first, second = entry(career), entry(career, "Synthetic CLI")
    (highlight,) = career.list_highlights(career_id=second["id"])["items"]
    target = {"type": "entry", "id": second["id"], "expected_version": second["version"]}
    if change.get("type") == "highlight":
        target["id"] = highlight["id"]
    items = [
        {
            "type": "entry",
            "id": first["id"],
            "expected_version": 1,
            "verified": True,
        },
        {**target, **change},
    ]
    response = rest(mcp, session, "PATCH", "/career/review", {"items": items})
    assert (response.status_code, response.json()["error"]["code"]) == (status, code)
    assert career.get_entry(first["id"]) == first
    assert career.get_entry(second["id"]) == second


def test_hidden_facts_never_reach_an_agent_token(app, mcp, session):
    """Hidden entries and highlights, and changes to them, are absent from every agent read."""
    career = app.state.career
    hidden, shown = entry(career, "Synthetic secret"), entry(career)
    (highlight,) = career.list_highlights(career_id=shown["id"])["items"]
    items = [
        {"type": "entry", "id": hidden["id"], "expected_version": 1, "visibility": "hidden"},
        {
            "type": "highlight",
            "id": highlight["id"],
            "expected_version": 1,
            "verified": True,
            "visibility": "hidden",
        },
        {"type": "entry", "id": shown["id"], "expected_version": 1, "verified": True},
    ]
    assert rest(mcp, session, "PATCH", "/career/review", {"items": items}).status_code == 200
    # The owner reads every fact.
    listed = rest(mcp, session, "GET", "/career/entries").json()["items"]
    assert [(item["id"], item["highlight_count"]) for item in listed] == [
        (hidden["id"], 1),
        (shown["id"], 1),
    ]
    assert rest(mcp, session, "GET", "/career/highlights").json()["total"] == 2
    context = rest(mcp, session, "GET", "/workspace/context?include=career_full").json()
    assert [len(item["approved_highlights"]) for item in context["career"]] == [0, 1]
    # An agent token reads only the shown entry, without its hidden highlight.
    listed = rest(mcp, mcp.token, "GET", "/career/entries").json()
    assert [(item["id"], item["highlight_count"]) for item in listed["items"]] == [(shown["id"], 0)]
    assert listed["total"] == 1
    assert rest(mcp, mcp.token, "GET", "/career/highlights").json()["total"] == 0
    context = ok(mcp.call("workspace_context", {"include": ["career_full"]}))
    assert [(item["id"], item["highlights"]) for item in context["career"]] == [(shown["id"], 0)]
    assert "approved_highlights" not in context["career"][0]
    read = ok(mcp.call("career_get", {"ids": [hidden["id"], shown["id"]]}))
    assert read["missing"] == [hidden["id"]]
    assert [item["id"] for item in read["items"]] == [shown["id"]]
    assert "highlights" not in read["items"][0]
    searched = ok(mcp.call("career_get", {"q": "Synthetic"}))
    assert [item["id"] for item in searched["items"]] == [shown["id"]]
    # Writes treat a hidden fact as absent, so their results never show one.
    update = {"career_id": hidden["id"], "expected_version": 2, "position": 3}
    add = {"career_id": hidden["id"], "text": "Shipped it."}
    for tool, item in (("career_save", update), ("highlights_save", add)):
        result = ok(mcp.call(tool, {"items": [item]}))["items"][0]
        assert result["error"]["code"] == "not_found", tool
    stored = career.get_entry(hidden["id"])
    assert (stored["version"], stored["position"]) == (2, hidden["position"])
    assert career.list_highlights(career_id=hidden["id"])["total"] == 1
    # The agent's change log leaves out every change to a hidden fact; the owner's has each.
    changes = rest(mcp, mcp.token, "GET", "/changes?actor=owner").json()
    assert [(item["subject"]["id"], item["subject"]["label"]) for item in changes["items"]] == [
        (shown["id"], "Synthetic API · Example GmbH")
    ]
    assert changes["total"] == 1
    changes = ok(mcp.call("changes_list", {"actor": "owner"}))["items"]
    assert [item["subject"]["id"] for item in changes] == [shown["id"]]
    changes = rest(mcp, session, "GET", "/changes?actor=owner").json()["items"]
    assert {item["subject"]["id"] for item in changes} == {
        hidden["id"],
        highlight["id"],
        shown["id"],
    }


def test_a_hidden_entrys_files_never_reach_an_agent_token(app, mcp, session, token):
    """A hidden entry's files, their grants and their changes are absent for agent tokens."""
    career, documents = app.state.career, app.state.documents
    hidden, shown = entry(career, "Synthetic secret"), entry(career)
    reservation = {
        "owner_type": "career",
        "name": "notes.txt",
        "size": 5,
        "media_type": "text/plain",
    }
    files = []
    for record in (hidden, shown):
        grant = documents.reserve_upload(UploadReservation(owner_id=record["id"], **reservation))
        response = mcp.client.put(grant["url"], headers=grant["headers"], content=b"notes")
        files.append(response.json()["id"])
    secret, public = files
    # Grants reserved while the entry is shown, redeemed after the owner hides it.
    body = {"owner_id": hidden["id"], **reservation, "name": "later.txt"}
    upload = rest(mcp, mcp.token, "POST", "/files/uploads", body).json()
    agents, owners = [
        rest(mcp, credential, "POST", f"/files/{secret}/download").json()
        for credential in (mcp.token, session)
    ]
    version = career.get_entry(hidden["id"])["version"]
    item = {
        "type": "entry",
        "id": hidden["id"],
        "expected_version": version,
        "visibility": "hidden",
    }
    assert rest(mcp, session, "PATCH", "/career/review", {"items": [item]}).status_code == 200
    # The owner reads every file.
    listed = rest(mcp, session, "GET", "/files?owner_type=career").json()
    assert [item["id"] for item in listed["items"]] == files
    assert rest(mcp, session, "POST", f"/files/{secret}/download").status_code == 200
    assert rest(mcp, session, "GET", f"/files/{secret}/content").content == b"notes"
    assert mcp.client.get(owners["url"], headers=owners["headers"]).content == b"notes"
    # An agent token lists only the shown entry's file; the hidden one's answers 404, also
    # through the grants it reserved before.
    for response in (
        mcp.client.get(agents["url"], headers=agents["headers"]),
        mcp.client.put(upload["url"], headers=upload["headers"], content=b"notes"),
    ):
        assert (response.status_code, response.json()["error"]["code"]) == (404, "not_found")
    listed = rest(mcp, mcp.token, "GET", "/files?owner_type=career").json()
    assert ([item["id"] for item in listed["items"]], listed["total"]) == ([public], 1)
    for method, path in (
        ("POST", f"/files/{secret}/download"),
        ("GET", f"/files/{secret}/content"),
    ):
        response = rest(mcp, mcp.token, method, path)
        assert (response.status_code, response.json()["error"]["code"]) == (404, "not_found")
    _, error = mcp.call("files_download", {"file_id": secret})
    assert error["code"] == "not_found"
    changes = {"include_system": True, "subject_types": ["file"]}
    listed = ok(mcp.call("changes_list", changes))["items"]
    assert {item["subject"]["id"] for item in listed} == {public}
    listed = app.state.workspace.events.list_events(changes)["items"]
    assert {item["subject"]["id"] for item in listed} == {secret, public}
    body = {"owner_id": hidden["id"], **reservation}
    response = rest(mcp, mcp.token, "POST", "/files/uploads", body)
    assert (response.status_code, response.json()["error"]["code"]) == (404, "not_found")
    body = {"owner_id": shown["id"], **reservation}
    assert rest(mcp, mcp.token, "POST", "/files/uploads", body).status_code == 201


def test_an_agent_cannot_cite_a_hidden_fact(app, mcp, session):
    """An agent's revision cannot cite a hidden entry or highlight; the owner's can."""
    career, workspace = app.state.career, app.state.workspace
    hidden = entry(career, "Synthetic secret")
    (highlight,) = career.list_highlights(career_id=hidden["id"])["items"]
    approve = {"type": "highlight", "id": highlight["id"], "expected_version": 1}
    hide = {"type": "entry", "id": hidden["id"], "expected_version": 1, "visibility": "hidden"}
    items = [{**approve, "verified": True}, hide]
    assert rest(mcp, session, "PATCH", "/career/review", {"items": items}).status_code == 200
    job = workspace.ingest_job({"title": "Synthetic engineer", "posting": "Build services."})
    application = workspace.create_application({"job_id": job["id"]})
    revision = {
        "application_id": application["id"],
        "kind": "cv",
        "pdf": {"name": "cv.pdf", "size": 10},
    }
    cited = {"career_ids": [hidden["id"]], "highlight_ids": [highlight["id"]]}
    # An agent's revision cannot cite a hidden fact; the owner's can.
    for key, code in (
        ("career_ids", "unknown_evidence"),
        ("highlight_ids", "unapproved_highlight"),
    ):
        _, error = mcp.call("documents_create", {**revision, key: cited[key]})
        assert error["code"] == code
    assert rest(mcp, session, "POST", "/documents", {**revision, **cited}).status_code == 201


@pytest.mark.parametrize("kind", ["cv", "letter", "answers"])
def test_an_agent_cites_a_fact_only_after_the_owner_confirmed_it(app, mcp, session, kind):
    """REST and MCP refuse an agent's paper with an unconfirmed fact, and take it after the yes."""
    career, workspace = app.state.career, app.state.workspace
    confirmed = entry(career, verified=True)
    waiting = entry(career, "Synthetic CLI")
    job = workspace.ingest_job({"title": "Synthetic engineer", "posting": "Build services."})
    application = workspace.create_application({"job_id": job["id"]})
    body = {"pdf": {"name": "paper.pdf", "size": 10}}
    if kind == "answers":
        body = {"content": {"start": "May"}}
    paper = {"application_id": application["id"], "kind": kind, **body}
    cited = {**paper, "career_ids": [confirmed["id"], waiting["id"]]}
    keyed = {**cited, "idempotency_key": "paper-1"}

    _, over_mcp = mcp.call("documents_create", keyed)
    response = rest(mcp, mcp.token, "POST", "/documents", cited)
    assert response.status_code == 422
    for error in (over_mcp, response.json()["error"]):
        assert error["code"] == "unconfirmed_entry"
        assert error["details"] == {"career_ids": [waiting["id"]]}
        assert "Yes, it is true" in error["message"]
    assert app.state.documents.list_documents(application["id"])["total"] == 0
    _, error = mcp.call("documents_create", {**paper, "career_ids": [waiting["id"], "unknown"]})
    assert (error["code"], error["details"]) == ("unknown_evidence", {"career_ids": ["unknown"]})
    # The owner decides what goes into their own paper.
    assert rest(mcp, session, "POST", "/documents", cited).status_code == 201

    yes = {"type": "entry", "id": waiting["id"], "expected_version": 1}
    yes |= {"verified": True}
    assert rest(mcp, session, "PATCH", "/career/review", {"items": [yes]}).status_code == 200
    # The same call goes through now, also with its key.
    assert ok(mcp.call("documents_create", keyed))["career_ids"] == cited["career_ids"]
    assert rest(mcp, mcp.token, "POST", "/documents", cited).status_code == 201


def test_a_yes_taken_back_before_the_upload_keeps_the_agents_paper_incomplete(app, mcp, session):
    """The program's PUT is refused until the owner confirms the fact again; a repeat is not."""
    career, workspace = app.state.career, app.state.workspace
    fact = entry(career, verified=True)
    job = workspace.ingest_job({"title": "Synthetic engineer", "posting": "Build services."})
    application = workspace.create_application({"job_id": job["id"], "required_documents": ["cv"]})
    data = text_pdf("Alex Example", "Built APIs.")
    paper = {"application_id": application["id"], "kind": "cv", "career_ids": [fact["id"]]}
    paper["pdf"] = {"name": "cv.pdf", "size": len(data)}
    grant = ok(mcp.call("documents_create", paper))["uploads"]["pdf"]

    def put():
        """The program's upload with the grant it got for the paper."""
        return mcp.client.put(grant["url"], content=data, headers=grant["headers"])

    def confirm(verified):
        """The owner's answer to "Is this true?"."""
        item = {"type": "entry", "id": fact["id"], "verified": verified}
        item["expected_version"] = career.get_entry(fact["id"])["version"]
        response = rest(mcp, session, "PATCH", "/career/review", {"items": [item]})
        assert response.status_code == 200, response.text

    confirm(False)
    refused = put()
    assert (refused.status_code, refused.json()["error"]["code"]) == (422, "unconfirmed_entry")
    assert workspace.get_application(application["id"])["ready"] is False
    confirm(True)
    stored = put()
    assert stored.status_code == 200, stored.text
    assert workspace.get_application(application["id"])["ready"] is True
    # The file is there: a repeat of the finished upload answers as before.
    confirm(False)
    assert put().json() == stored.json()


PROFILE = {
    "name": "Mara Grünwald",
    "email": "mara@example.org",
    "phone": "+49 30 000000",
    "location": "Leipzig",
}


@pytest.mark.parametrize("field", PROFILE)
def test_only_the_owner_changes_the_profiles_name_and_contact(app, mcp, session, field):
    """An agent token cannot change the Profile's name or contact details, only the rest."""
    career = app.state.career
    version = career.get_profile()["version"]
    _, error = mcp.call("profile_update", {"expected_version": version, field: PROFILE[field]})
    forbidden(error)
    body = {"expected_version": version, field: PROFILE[field]}
    response = rest(mcp, mcp.token, "PATCH", "/career/profile", body)
    assert response.status_code == 403
    forbidden(response.json()["error"])
    assert career.get_profile()["version"] == version
    headline = {"expected_version": version, "headline": "Backend engineer"}
    assert ok(mcp.call("profile_update", headline))["headline"] == "Backend engineer"
    body["expected_version"] = version + 1
    response = rest(mcp, session, "PATCH", "/career/profile", body)
    assert response.status_code == 200 and response.json()[field] == PROFILE[field]


@pytest.mark.parametrize("fact", [False, True])
def test_ordinary_positions_use_the_full_storage_range(app, mcp, fact):
    """A bad position cannot block the next save in the batch."""
    job = entry(app.state.career)
    if fact:
        item = {"career_id": job["id"], "text": "Measured sites."}
        key = app.state.career.list_highlights()["items"][0]["id"]
        tool, path = "highlights_save", f"/career/highlights/{key}"
    else:
        item = {"title": "Planner"}
        tool, path = "career_save", f"/career/entries/{job['id']}"
    response = rest(mcp, mcp.token, "PATCH", path, {"position": 1_000_001, "expected_version": 1})
    assert response.json()["position"] == 1_000_001
    bad = {"position": 2**63}
    response = rest(mcp, mcp.token, "PATCH", path, bad | {"expected_version": 2})
    assert response.status_code == 422
    refused, saved = ok(mcp.call(tool, {"items": [item | bad, item | {"position": 2**63 - 1}]}))[
        "items"
    ]
    assert not refused["ok"] and "position" in str(refused["error"])
    assert saved["ok"]
