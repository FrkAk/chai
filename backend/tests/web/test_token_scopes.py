"""Scoped API tokens: an agent token has no owner authority; owner tokens keep full access."""

import sqlite3
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from chai.actors import OWNER, acting_as, current_actor, token_actor
from chai.errors import DomainError
from chai.web.app import create_app
from chai.web.auth import Auth
from conftest import BASE_URL, McpClient

PASSWORD = "synthetic-password"
FORBIDDEN = {"token_kind": "agent", "required": "owner"}
PAST = "2026-01-01T00:00:00.000000+00:00"


# Unlike the shared `client`, no owner session: every request names its token.
@pytest.fixture
def client(app):
    with TestClient(app, base_url="http://localhost:8080") as client:
        yield client


def bearer(token):
    return {"Authorization": "Bearer " + token["token"]}


def tool(client, token, name, arguments=None):
    return McpClient(client, {"headers": bearer(token)}).call(name, arguments)


def refused_over_rest(response):
    assert response.status_code == 403, response.text
    error = response.json()["error"]
    assert (error["code"], error["details"]) == ("forbidden", FORBIDDEN)
    assert "agent token cannot" in error["message"]
    return error


def test_an_agent_token_keeps_the_workflow_operations(app, client):
    agent = app.state.auth.create_token("Synthetic agent", "agent")
    headers = bearer(agent)
    context, error = tool(client, agent, "workspace_context")
    assert error is None and context["workspace"]["you"] == "agent:Synthetic agent"
    info = client.get("/api/v1/workspace", headers=headers).json()
    assert info["actor"] == context["workspace"]["you"] and "open_requests" not in info
    job = client.post(
        "/api/v1/jobs",
        json={"title": "Synthetic engineer", "company": "Example", "posting": "Build APIs."},
        headers=headers,
    ).json()
    note = client.post(
        f"/api/v1/jobs/{job['id']}/notes", json={"body": "Synthetic note"}, headers=headers
    ).json()
    assert note["author"] == "agent:Synthetic agent"
    history = client.get("/api/v1/changes", params={"job_id": job["id"]}, headers=headers).json()[
        "items"
    ]
    assert {item["actor"] for item in history} == {"agent:Synthetic agent"}
    # Every owner-only route refuses an agent token (test_parity.py); the refusal
    # says which authority is missing. Backups, exports and permanent deletion are
    # the owner's.
    refused_over_rest(client.get("/api/v1/tokens", headers=headers))
    _, error = tool(client, agent, "workspace_backup", {"kind": "export"})
    assert error["code"] == "owner_only"
    current = client.get(f"/api/v1/jobs/{job['id']}", headers=headers).json()
    version = {"expected_version": current["version"]}
    _, error = tool(client, agent, "jobs_delete", {"job_id": job["id"], **version})
    assert error["code"] == "owner_only"
    error = client.delete(f"/api/v1/jobs/{job['id']}", params=version, headers=headers).json()
    assert (error["error"]["code"], error["error"]["details"]) == (
        "scope",
        {"scope": "interactive", "operation": "jobs_delete"},
    )
    # The recorded label outlives the token.
    app.state.auth.revoke_token(agent["id"])
    labels = app.state.events.list_events({"kind": "note_added"})["items"]
    assert [item["actor"] for item in labels] == ["agent:Synthetic agent"]


def test_backups_and_exports_are_the_owners(app, client):
    """An agent token is refused every backup and export route; an owner token takes a
    complete backup, and an export by a grant that works once."""
    workspace, auth = app.state.workspace, app.state.auth
    agent = auth.create_token("Synthetic agent", "agent")
    owner = auth.create_token("Synthetic owner token", "owner")
    workspace.ingest_job({"title": "Exported job", "company": "Example", "posting": "Build."})
    app.state.preferences.update_settings({"expected_version": 0, "spoken_languages": ["de"]})
    # An unrecognized setting stays out of the export.
    workspace.db.execute(
        "INSERT INTO settings(key,data,updated_at) VALUES('search_criteria',?,?)",
        ('{"titles":["Synthetic role"]}', "2026-01-01T00:00:00Z"),
    )
    for method, path in (
        ("GET", "/backup"),
        ("GET", "/export"),
        ("POST", "/backup/grant"),
        ("POST", "/backup/grant?kind=export"),
    ):
        refused_over_rest(client.request(method, "/api/v1" + path, headers=bearer(agent)))
    _, error = tool(client, agent, "workspace_backup")
    assert error["code"] == "owner_only"
    secrets = workspace.get_settings("auth")["data"]
    complete = client.get("/api/v1/backup", headers=bearer(owner))
    assert secrets["password_hash"].encode() in complete.content
    grant = client.post(
        "/api/v1/backup/grant", params={"kind": "export"}, headers=bearer(owner)
    ).json()
    assert grant["curl"].endswith(f"-o chai-export.json '{grant['url']}'")
    export = client.get(grant["url"], headers=grant["headers"])
    records = export.json()
    assert [job["title"] for job in records["jobs"]] == ["Exported job"]
    # The records hold no credentials.
    assert "api_tokens" not in records
    assert set(records["settings"]) <= {"profile", "workspace", "collection"}
    assert "Synthetic role" not in export.text
    assert records["settings"]["workspace"]["spoken_languages"] == ["de"]
    secret_values = (secrets["password_hash"], secrets["secret"], owner["token"])
    assert not any(value in export.text for value in secret_values)
    assert client.get(grant["url"], headers=grant["headers"]).status_code == 401


def test_an_owner_token_keeps_full_access_and_chooses_the_kind(app, client):
    owner = app.state.auth.create_token("Synthetic owner token", "owner")
    assert owner["kind"] == "owner"
    headers = bearer(owner)
    # The kind defaults to the scoped agent, as in the dashboard.
    default = client.post("/api/v1/tokens", json={"name": "Agent on laptop"}, headers=headers)
    script = client.post(
        "/api/v1/tokens", json={"name": "Script", "kind": "owner"}, headers=headers
    )
    default, script = default.json(), script.json()
    assert (default["kind"], script["kind"]) == ("agent", "owner")
    assert default["token"].startswith("chai_")
    listed = client.get("/api/v1/tokens", headers=headers).json()
    assert {item["name"]: item["kind"] for item in listed["items"]} == {
        "Synthetic owner token": "owner",
        "Script": "owner",
        "Agent on laptop": "agent",
    }
    assert "token_hash" not in listed["items"][0] and "token" not in listed["items"][0]
    created = app.state.events.list_events({"kind": "token_created"})["items"][0]
    assert created["payload"] == {
        "name": "Script",
        "kind": "owner",
        "scope": None,
        "expires_at": script["expires_at"],
    }
    assert created["actor"] == "owner"
    for body in ({"name": "Invalid", "kind": "admin"}, {"name": "Invalid", "kind": None}):
        invalid = client.post("/api/v1/tokens", json=body, headers=headers)
        assert invalid.status_code == 422
        assert invalid.json()["error"]["code"] == "validation"
    # The owner can run everything from an external session: revoke, change the password.
    assert client.delete(f"/api/v1/tokens/{default['id']}", headers=headers).status_code == 200
    # Revoking a token that does not exist says so.
    assert client.delete(f"/api/v1/tokens/{default['id']}", headers=headers).status_code == 404
    # Changing the password needs the current one.
    wrong = {"current_password": "not-the-password", "password": "changed-password"}
    refused = client.post("/api/v1/auth/password", json=wrong, headers=headers)
    assert (refused.status_code, refused.json()["error"]["code"]) == (422, "current_password")
    changed = client.post(
        "/api/v1/auth/password",
        json={"current_password": PASSWORD, "password": "changed-password"},
        headers=headers,
    ).json()
    assert changed["api_tokens_preserved"] is True
    assert (
        client.post("/api/v1/auth/login", json={"password": "changed-password"}).status_code == 200
    )
    backup = client.get("/api/v1/backup", headers=headers)
    restored = client.post(
        "/api/v1/backup/restore",
        content=backup.content,
        headers={**headers, "Content-Type": "application/vnd.sqlite3"},
    )
    assert restored.status_code == 200, restored.text


def test_a_token_has_a_scope_a_lifetime_and_a_state(app, client):
    """Create validates scope and lifetime, retries replay them and the list shows the state."""
    workspace = app.state.workspace
    headers = bearer(app.state.auth.create_token("Synthetic owner token", "owner"))

    def create(**body):
        """POST /tokens with the owner token."""
        return client.post("/api/v1/tokens", json=body, headers=headers)

    def days_left(token):
        """Whole days until the token expires."""
        left = datetime.fromisoformat(token["expires_at"]) - datetime.now(UTC)
        return round(left.total_seconds() / 86400)

    # An agent token is interactive and lives 30 days unless the request says otherwise.
    default = create(name="Agent on laptop").json()
    run = create(name="Morning run", scope="discovery", expires_in_days=7).json()
    script = create(name="Script", kind="owner", expires_in_days=90).json()
    assert [(t["kind"], t["scope"], days_left(t)) for t in (default, run, script)] == [
        ("agent", "interactive", 30),
        ("agent", "discovery", 7),
        ("owner", None, 90),
    ]
    for body, code in (
        ({"kind": "owner", "scope": "discovery"}, "token_scope"),
        ({"scope": "controller"}, "validation"),
        ({"scope": "run"}, "validation"),
        ({"expires_in_days": 0}, "validation"),
        ({"expires_in_days": 91}, "validation"),
    ):
        refused = create(name="Invalid", **body)
        assert (refused.status_code, refused.json()["error"]["code"]) == (422, code), body
    # A retry returns the same token, scope and expiry, without the secret.
    retry = {"name": "Prepare", "scope": "matching", "idempotency_key": "synthetic-key"}
    first, again = create(**retry).json(), create(**retry).json()
    assert again == {**first, "token": None}
    assert create(**{**retry, "expires_in_days": 7}).status_code == 409

    def states():
        """Scope and state of each token by name."""
        items = app.state.auth.list_tokens()["items"]
        return {item["name"]: (item["scope"], item["state"]) for item in items}

    workspace.db.execute("UPDATE api_tokens SET expires_at=? WHERE id=?", (PAST, run["id"]))
    assert states() == {
        "Synthetic owner token": (None, "active"),
        "Agent on laptop": ("interactive", "active"),
        "Morning run": ("discovery", "expired"),
        "Script": (None, "active"),
        "Prepare": ("matching", "active"),
    }
    listed = client.get("/api/v1/tokens", headers=headers).json()["items"]
    assert {item["name"]: item["expires_at"] for item in listed}["Script"] == script["expires_at"]
    # A later workspace generation (a restore) ends every earlier token.
    workspace.set_settings("generation", {"value": 1})
    assert {state for _, state in states().values()} == {"ended"}
    fresh = app.state.auth.create_token("After the restore")
    assert states()["After the restore"] == ("interactive", "active")
    assert client.get("/api/v1/jobs", headers=bearer(fresh)).status_code == 200


@pytest.mark.parametrize(
    ("kind", "scope", "stored"),
    [
        ("owner", None, True),
        ("agent", "discovery", True),
        ("agent", None, False),
        ("agent", "run", False),
        ("agent", "preparation", False),
    ],
)
def test_the_schema_stores_a_scope_only_for_an_agent_token(workspace, kind, scope, stored):
    """Only delegated tokens have a scope, from the closed list."""
    insert = (
        "INSERT INTO api_tokens(id,name,token_hash,created_at,kind,scope,expires_at) "
        "VALUES('t_1','Synthetic','hash',?,?,?,?)"
    )
    values = (PAST, kind, scope, PAST)
    if stored:
        workspace.db.execute(insert, values)
    else:
        with pytest.raises(sqlite3.IntegrityError):
            workspace.db.execute(insert, values)


def test_the_owner_session_and_the_system_are_never_refused(workspace):
    auth = Auth(workspace)
    agent = auth.create_token("Synthetic agent", "agent")
    with acting_as(OWNER):
        assert auth.list_tokens()["total"] == 1
        assert auth.create_token("Second", "agent")["kind"] == "agent"
    assert current_actor().kind == "system" and auth.list_tokens()["total"] == 2
    with acting_as(token_actor(agent["id"], agent["name"], "agent")):
        for call in (
            auth.list_tokens,
            lambda: auth.create_token("Third"),
            lambda: auth.revoke_token(agent["id"]),
            lambda: auth.change_password(PASSWORD, "another-password"),
        ):
            with pytest.raises(DomainError) as refused:
                call()
            assert (refused.value.status, refused.value.code) == (403, "forbidden")
    with pytest.raises(DomainError) as invalid:
        auth.create_token("Invalid", "admin")
    assert invalid.value.code == "token_kind"


def test_a_session_write_needs_its_csrf_header_and_a_revoked_token_is_refused(tmp_path):
    app = create_app(tmp_path / "auth.sqlite", start_worker=False)
    with TestClient(app, base_url=BASE_URL) as client:
        assert client.get("/api/v1/jobs").status_code == 401
        setup = client.post(
            "/api/v1/auth/setup",
            json={"password": PASSWORD, "setup_code": app.state.auth.setup_code},
        )
        assert setup.status_code == 200
        assert client.post("/api/v1/jobs", json={"posting": "Text"}).status_code == 403
        client.headers["X-CSRF-Token"] = setup.json()["csrf_token"]
        token = client.post("/api/v1/tokens", json={"name": "test"}).json()
        kept = client.post("/api/v1/tokens", json={"name": "kept", "kind": "owner"}).json()
        client.delete("/api/v1/tokens/" + token["id"])
        # A new password ends the session and keeps the tokens.
        rotation = {"current_password": PASSWORD, "password": "replacement-password"}
        assert client.post("/api/v1/auth/password", json=rotation).status_code == 200
        assert client.get("/api/v1/jobs").status_code == 401
        client.cookies.clear()
        assert client.get("/api/v1/jobs", headers=bearer(token)).status_code == 401
        assert client.get("/api/v1/capabilities", headers=bearer(kept)).json()["version"]
        listed = client.get("/api/v1/tokens", headers=bearer(kept)).json()["items"]
        assert [item["name"] for item in listed] == ["kept"] and listed[0]["last_used_at"]
