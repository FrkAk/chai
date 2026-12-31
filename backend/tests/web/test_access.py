"""Who reaches what: each principal against REST, MCP and transport routes.

Each table row is (principal, surface, target, expected status, expected code). Test
setup ends a token's life directly: an UPDATE moves its expiry into the past, and a
later workspace generation in settings ends every earlier token.
"""

import json
import re
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from chai.actors import TOKEN_SCOPES, token_actor
from chai.store.operations import restore_database
from chai.web.interfaces import OPERATIONS
from chai.web.interfaces.operation import DESTRUCTIVE, OWNER
from chai.web.interfaces.scopes import SCOPES
from conftest import BASE_URL, MCP_HEADERS, PASSWORD
from document_fixtures import PDF, pdf_revision
from web.test_parity import OWNER_ONLY_CALLS

PAST = "2026-01-01T00:00:00.000000+00:00"


def send(client, headers, surface, target):
    """Make the request of ``target`` over ``surface``; return its (status, error code or None).

    A REST path parameter is a placeholder: refusals come before the record is read. An
    MCP tool's refusal is answered inside a 200 exchange, so its own status counts.
    """
    if surface == "mcp":
        method = "tools/list" if target == "tools/list" else "tools/call"
        params = {} if target == "tools/list" else {"name": target, "arguments": {}}
        message = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        response = client.post("/mcp/", json=message, headers={**MCP_HEADERS, **headers})
    else:
        route = next(r for r in client.app.routes if getattr(r, "operation_id", None) == target)
        path = re.sub(r"\{[^}]+\}", "missing", route.path)
        response = client.request(*route.methods, path, headers=headers)
    body = response.json()
    if "error" in body:
        return response.status_code, body["error"]["code"]
    result = body.get("result", {})
    if result.get("isError"):
        error = json.loads(result["content"][0]["text"])["error"]
        return error["status"], error["code"]
    return response.status_code, None


@pytest.fixture
def session_headers(app, owner_session):
    """The owner's browser session as request headers."""
    return {
        "Cookie": f"{app.state.auth.cookie}={owner_session[0]}",
        "X-CSRF-Token": owner_session[1],
    }


@pytest.fixture
def principals(app, token, session_headers):
    """Request headers by principal; tokens past their life are made so here."""
    auth, workspace = app.state.auth, app.state.workspace
    ended = token()
    workspace.set_settings("generation", {"value": 1})
    revoked, expired, expired_owner = token(), token(), token(kind="owner")
    auth.revoke_token(revoked["id"])
    for dead in (expired, expired_owner):
        workspace.db.execute("UPDATE api_tokens SET expires_at=? WHERE id=?", (PAST, dead["id"]))
    return {
        "none": {},
        "revoked": revoked["headers"],
        "expired": expired["headers"],
        "expired owner": expired_owner["headers"],
        "ended": ended["headers"],
        "interactive": token()["headers"],
        "discovery": token(scope="discovery")["headers"],
        "matching": token(scope="matching")["headers"],
        "owner token": token(kind="owner")["headers"],
        "owner session": session_headers,
    }


@pytest.fixture
def client(app):
    """A client without the owner's session: each request names its credential."""
    with TestClient(app, base_url=BASE_URL) as client:
        yield client


SURFACES = (
    ("rest", "jobs_list"),
    ("mcp", "tools/list"),
    ("mcp", "jobs_list"),
    ("transport", "capabilities_get"),
)
# No credential, a revoked, an expired or an ended token reaches nothing.
DEAD_TOKENS = [
    (principal, surface, target, 401, code)
    for principal, code in (
        ("none", "unauthorized"),
        ("revoked", "unauthorized"),
        ("expired", "token_expired"),
        ("ended", "token_ended"),
    )
    for surface, target in SURFACES
] + [
    ("expired owner", "rest", "tokens_list", 401, "token_expired"),
    ("interactive", "rest", "jobs_list", 200, None),
    ("interactive", "mcp", "jobs_list", 200, None),
    ("owner token", "rest", "tokens_list", 200, None),
    ("owner token", "transport", "capabilities_get", 200, None),
]


@pytest.mark.parametrize(("principal", "surface", "target", "status", "code"), DEAD_TOKENS)
def test_a_token_reaches_routes_only_while_it_lives(
    client, principals, principal, surface, target, status, code
):
    """No credential, a revoked, an expired or an ended token is refused on every surface."""
    assert send(client, principals[principal], surface, target) == (status, code)


def test_a_refused_token_records_no_use(app, client, token):
    """An expired token is refused before its last use is written."""
    expired = token()
    app.state.workspace.db.execute(
        "UPDATE api_tokens SET expires_at=? WHERE id=?", (PAST, expired["id"])
    )
    client.get("/api/v1/jobs", headers=expired["headers"])
    row = app.state.workspace.db.one(
        "SELECT last_used_at FROM api_tokens WHERE id=?", (expired["id"],)
    )
    assert row["last_used_at"] is None


def test_a_restore_moves_past_both_generations(app, client, token, tmp_path):
    """The generation after a restore is past the live one and the backup's, so a token
    made before it is ended and one made after it works; each restore moves on again."""
    workspace = app.state.workspace
    workspace.set_settings("generation", {"value": 4})
    backup = tmp_path / "backup.sqlite"
    workspace.db.backup(backup)
    workspace.set_settings("generation", {"value": 2})
    earlier = token()
    restore_database(workspace, backup)
    assert workspace.get_settings("generation")["data"] == {"value": 5}
    later = token()
    assert send(client, earlier["headers"], "rest", "jobs_list") == (401, "token_ended")
    assert send(client, later["headers"], "rest", "jobs_list") == (200, None)
    restore_database(workspace, backup)
    assert workspace.get_settings("generation")["data"] == {"value": 6}


# A restore ends every credential made before it: each kind of token on each surface,
# and the owner's browser session.
RESTORED = [
    *(
        (principal, surface, target, 401, "token_ended")
        for principal in (*TOKEN_SCOPES, "owner token")
        for surface, target in SURFACES[1:]
    ),
    ("interactive", "rest", "jobs_list", 401, "token_ended"),
    ("owner token", "rest", "tokens_list", 401, "token_ended"),
    ("owner session", "rest", "jobs_list", 401, "unauthorized"),
]


@pytest.mark.parametrize(("principal", "surface", "target", "status", "code"), RESTORED)
def test_a_restore_ends_every_earlier_credential(
    app, client, principals, tmp_path, principal, surface, target, status, code
):
    """Tokens and the session from before a restore are refused after it."""
    backup = tmp_path / "backup.sqlite"
    app.state.workspace.db.backup(backup)
    restore_database(app.state.workspace, backup)
    assert send(client, principals[principal], surface, target) == (status, code)


def test_a_token_of_another_kind_has_no_owner_authority(app, client, token):
    """Only the kind owner has owner authority: a token row of another kind (its check
    bypassed) is an agent without a scope and reaches nothing."""
    odd = token()
    with app.state.workspace.db.connect() as conn:
        conn.execute("PRAGMA ignore_check_constraints=ON")
        conn.execute("UPDATE api_tokens SET kind='Agent' WHERE id=?", (odd["id"],))
        conn.commit()
    assert send(client, odd["headers"], "rest", "tokens_list") == (403, "forbidden")
    for surface, target in (
        ("rest", "jobs_list"),
        ("mcp", "jobs_list"),
        ("transport", "capabilities_get"),
    ):
        assert send(client, odd["headers"], surface, target) == (403, "scope"), target


SCOPED = [
    *(
        ("discovery", surface, target, 403, "scope")
        for target in (
            "applications_list",
            "career_get",
            "files_download",
            "workspace_context",
            "jobs_update",
            "jobs_judge",
        )
        for surface in ("rest", "mcp")
    ),
    *(
        ("discovery", "transport", target, 403, "scope")
        for target in ("files_content", "examples_get", "skills_file")
    ),
    ("matching", "rest", "jobs_judge", 422, "validation"),
    ("matching", "rest", "matching_next", 422, "validation"),
    ("matching", "rest", "matching_report", 422, "validation"),
    *(
        (scope, "rest", target, 403, "scope")
        for scope in ("interactive", "discovery")
        for target in ("matching_next", "matching_report")
    ),
    *(
        ("interactive", "mcp", target, 404, "unknown_tool")
        for target in ("matching_next", "matching_report")
    ),
    ("matching", "transport", "capabilities_get", 403, "scope"),
    *(
        ("matching", "rest", target, 403, "scope")
        for target in (
            "jobs_list",
            "jobs_get",
            "jobs_create",
            "preferences_get",
            "workspace_context",
        )
    ),
    *(
        ("interactive", "rest", target, 403, "scope")
        for target in ("jobs_delete", "notes_delete", "jobs_bulk", "sources_bulk")
    ),
    ("interactive", "mcp", "workspace_backup", 404, "owner_only"),
    # Owner-only targets refuse every scope with forbidden, whatever the scope lists.
    *(
        (scope, "rest", target, 403, "forbidden")
        for scope in TOKEN_SCOPES
        for target in (
            "workspace_backup",
            "backup_download",
            "export_download",
            "backups_download",
            "backup_restore",
            "tokens_create",
            "jobs_keep",
            "career_review",
            "profile_chat_read",
            "profile_chat_send",
            "profile_chat_save",
            "cv_start",
        )
    ),
    ("owner token", "rest", "workspace_backup", 200, None),
    ("owner session", "rest", "workspace_backup", 200, None),
]


@pytest.mark.parametrize(("principal", "surface", "target", "status", "code"), SCOPED)
def test_a_scope_reaches_only_what_it_lists(
    client, principals, principal, surface, target, status, code
):
    """Outside its scope a token is refused with scope; owner-only targets keep forbidden."""
    assert send(client, principals[principal], surface, target) == (status, code)


def test_each_scope_does_its_work_and_the_owner_deletes(app, client, principals):
    """Discovery adds a job and runs a source, interactive creates a revision and
    interactive updates an application; the owner deletes."""
    workspace = app.state.workspace
    job = workspace.ingest_job({"title": "Synthetic role", "posting": "Build reliable services."})
    application = workspace.create_application({"job_id": job["id"]})
    board = {"name": "Synthetic board", "kind": "greenhouse", "config": {"board": "example"}}
    source = client.post("/api/v1/sources", json=board, headers=principals["owner session"])
    run = {"source_id": source.json()["id"], "expected_version": source.json()["version"]}
    revision = {"application_id": application["id"], "pdf": {"name": "cv.pdf", "size": 1}}
    change = {
        "application_id": application["id"],
        "expected_version": application["version"],
        "priority": 1,
    }
    found, ran, created, updated = (
        client.request(method, "/api/v1" + path, json=body, headers=principals[principal])
        for principal, method, path, body in (
            ("discovery", "POST", "/jobs", {"title": "Synthetic analyst", "posting": "Synthetic."}),
            ("discovery", "POST", "/sources/run", run),
            ("interactive", "POST", "/documents", revision),
            ("interactive", "PATCH", "/applications/batch", {"items": [change]}),
        )
    )
    assert [r.status_code for r in (found, ran, created, updated)] == [200, 200, 201, 200]
    assert updated.json()["items"][0]["ok"]
    for principal, record in (("owner token", found.json()), ("owner session", job)):
        deleted = client.delete(
            f"/api/v1/jobs/{record['id']}",
            params={"expected_version": workspace.get_job(record["id"])["version"]},
            headers=principals[principal],
        )
        assert deleted.status_code == 200, principal


def test_every_api_route_is_public_owner_only_or_listed(app):
    """Each listed name is a served operation or transport route, never a destructive or
    owner-only one; every other API route is public or owner-only, so a new route is
    refused to every scope until a scope lists it. The scope check steps aside for an
    owner-only route, so each is one test_parity proves refuses an agent token."""
    routes = {
        route.operation_id: route
        for route in app.routes
        if isinstance(route, APIRoute) and route.path.startswith("/api/v1")
    }
    for scope, names in SCOPES.items():
        assert names <= set(routes), scope
        for name in names:
            access = (routes[name].openapi_extra or {}).get("x-chai-access")
            assert access not in (DESTRUCTIVE, OWNER), (scope, name)
    listed = set().union(*SCOPES.values())
    for name, route in routes.items():
        extra = route.openapi_extra or {}
        if extra.get("x-chai-access") == OWNER:
            path = route.path.removeprefix("/api/v1")
            calls = {re.sub(r"_\d+$", "", name), *(f"{m} {path}" for m in route.methods)}
            assert calls & OWNER_ONLY_CALLS.keys(), name
        assert (
            re.sub(r"_\d+$", "", name) in listed
            or extra.get("security") == []
            or extra.get("x-chai-access") in (DESTRUCTIVE, OWNER)
            # Signing browsers out is the session's; the route answers a token itself.
            or name == "auth_logout"
        ), name


def test_an_interactive_token_cannot_merge_through_jobs_link(app, client, principals):
    """jobs_link is in the interactive scope, but deciding same merges, which is the
    owner's: REST and MCP refuse it and neither job changes."""
    workspace = app.state.workspace
    first, second = (
        workspace.ingest_job({"title": f"Synthetic analyst {n}", "posting": f"Model data {n}."})
        for n in range(2)
    )
    link = {"other_id": second["id"], "decision": "same", "expected_version": first["version"]}
    headers = principals["interactive"]
    rest = client.post(f"/api/v1/jobs/{first['id']}/link", json=link, headers=headers)
    call = {"name": "jobs_link", "arguments": {"job_id": first["id"], **link}}
    message = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": call}
    result = client.post("/mcp/", json=message, headers={**MCP_HEADERS, **headers}).json()
    error = json.loads(result["result"]["content"][0]["text"]).get("error", {})
    assert (rest.status_code, rest.json().get("error", {}).get("code")) == (403, "forbidden")
    assert (error.get("status"), error.get("code")) == (403, "forbidden")
    for job in (first, second):
        assert workspace.get_job(job["id"])["version"] == job["version"]


def test_no_listed_operation_hands_its_work_to_a_destructive_or_owner_tool():
    """An operation a scope lists never names a destructive or owner-only tool as the one
    doing its work (mcp=), so no scope reaches those through a cover."""
    access = {op.name: op.access for op in OPERATIONS}
    listed = set().union(*SCOPES.values())
    reached = [
        (op.name, tool)
        for op in OPERATIONS
        if op.name in listed
        for tool in op.covered_by
        if access[tool] in (DESTRUCTIVE, OWNER)
    ]
    assert not reached


def test_capabilities_list_only_the_scopes_operations(client, principals):
    """A discovery token's capabilities name its own operations and no other."""
    capabilities = client.get("/api/v1/capabilities", headers=principals["discovery"]).json()
    names = {entry["name"] for entry in capabilities["operations"]}
    assert capabilities["scope"] == "discovery"
    assert names == {op.name for op in OPERATIONS} & SCOPES["discovery"]


def test_an_agent_token_without_a_scope_reaches_nothing(client, token, monkeypatch):
    """Default deny: an agent actor whose scope is missing is refused on every surface."""
    unscoped = token()
    monkeypatch.setattr(
        client.app.state.auth,
        "bearer",
        lambda request: token_actor(unscoped["id"], unscoped["name"], "agent"),
    )
    for surface, target in (
        ("rest", "jobs_list"),
        ("mcp", "jobs_list"),
        ("transport", "capabilities_get"),
    ):
        assert send(client, unscoped["headers"], surface, target) == (403, "scope"), target


# Pausing automation and completing recovery are the owner's: every scope is refused on
# REST, and no tool has them.
PAUSE = [
    *(
        (scope, "rest", target, 403, "forbidden")
        for scope in TOKEN_SCOPES
        for target in ("automation_get", "automation_update", "recovery_complete")
    ),
    ("interactive", "mcp", "automation_update", 404, "owner_only"),
    ("interactive", "mcp", "recovery_complete", 404, "owner_only"),
    ("owner token", "rest", "automation_get", 200, None),
    ("owner session", "rest", "automation_get", 200, None),
]


@pytest.mark.parametrize(("principal", "surface", "target", "status", "code"), PAUSE)
def test_only_the_owner_pauses_automation_or_completes_recovery(
    client, principals, principal, surface, target, status, code
):
    """An agent token is refused the pause and recovery on REST and finds no tool on MCP."""
    assert send(client, principals[principal], surface, target) == (status, code)


# Preparation and automatic judging settings are the owner's.
OWNER_SETTINGS = (
    "preparation_get",
    "preparation_update",
    "matching_get",
    "matching_update",
    "matching_retry",
)
SETTINGS = [
    *(
        (scope, "rest", target, 403, "forbidden")
        for scope in TOKEN_SCOPES
        for target in OWNER_SETTINGS
    ),
    *(("interactive", "mcp", target, 404, "owner_only") for target in OWNER_SETTINGS),
    ("owner token", "rest", "preparation_get", 200, None),
    ("owner session", "rest", "preparation_get", 200, None),
]


@pytest.mark.parametrize(("principal", "surface", "target", "status", "code"), SETTINGS)
def test_only_the_owner_manages_preparation_and_judging(
    client, principals, principal, surface, target, status, code
):
    """Scoped tokens cannot read or change either setting over REST or MCP."""
    assert send(client, principals[principal], surface, target) == (status, code)


# Over MCP a scope sees and calls its own tools. Destructive and owner-only operations
# are not tools, and owner and matching tokens work over REST only.
TOOLS = {
    "interactive": {op.name for op in OPERATIONS if op.on_mcp},
    "discovery": {
        "jobs_list",
        "jobs_get",
        "jobs_create",
        "sources_list",
        "sources_get",
        "sources_run",
        "collection_get",
    },
}
ON_MCP = [
    ("owner token", "mcp", "tools/list", 403, "forbidden"),
    ("owner token", "mcp", "jobs_list", 403, "forbidden"),
    ("matching", "mcp", "tools/list", 403, "forbidden"),
    ("matching", "mcp", "jobs_judge", 403, "forbidden"),
    ("interactive", "mcp", "jobs_delete", 404, "owner_only"),
    ("interactive", "mcp", "notes_delete", 404, "owner_only"),
    ("interactive", "mcp", "career_review", 404, "owner_only"),
    ("interactive", "mcp", "jobs_keep", 404, "owner_only"),
    # In scope: an empty call is refused for its arguments, not its scope.
    ("interactive", "mcp", "jobs_judge", 422, "validation"),
    ("interactive", "rest", "jobs_judge", 422, "validation"),
    ("discovery", "mcp", "jobs_delete", 404, "owner_only"),
    ("discovery", "mcp", "applications_list", 403, "scope"),
    ("owner token", "rest", "jobs_list", 200, None),
]


@pytest.mark.parametrize(("principal", "surface", "target", "status", "code"), ON_MCP)
def test_mcp_serves_agent_tokens_only(client, principals, principal, surface, target, status, code):
    """REST-only tokens are refused on MCP. A hidden or out-of-scope tool is
    refused by name."""
    assert send(client, principals[principal], surface, target) == (status, code)


def test_each_scope_lists_its_own_tools(client, principals):
    """tools/list follows the token of each request, and nothing carries over between them."""
    message = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    for scope in [*TOOLS] * 2:
        headers = {**MCP_HEADERS, **principals[scope]}
        tools = client.post("/mcp/", json=message, headers=headers).json()["result"]["tools"]
        assert {tool["name"] for tool in tools} == TOOLS[scope], scope


async def test_a_tool_never_names_one_its_scope_hides(app):
    """A description or argument names only tools of the scopes that list it."""
    tools = await app.state.mcp.list_tools()
    names = {op.name for op in OPERATIONS}
    for scope, listed in TOOLS.items():
        for tool in tools:
            if tool.name in listed:
                text = tool.description + json.dumps(tool.input_schema)
                named = set(re.findall(r"\b[a-z]+(?:_[a-z]+)+\b", text)) & names
                assert named <= listed, (scope, tool.name, named - listed)


def test_a_rest_only_name_points_only_where_the_scope_reaches(client, principals):
    """A REST-only operation names the tools of the caller's scope that do its work, or
    else its REST route; outside the scope it is refused with scope."""

    def refusal(principal, name):
        """The error of calling ``name`` over MCP as ``principal``."""
        message = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": {}},
        }
        headers = {**MCP_HEADERS, **principals[principal]}
        result = client.post("/mcp/", json=message, headers=headers).json()["result"]
        return json.loads(result["content"][0]["text"])["error"]

    for scope in TOOLS:
        for op in OPERATIONS:
            if op.covered_by and op.name in SCOPES[scope]:
                error = refusal(scope, op.name)
                assert error["code"] == "rest_only", (scope, op.name)
                assert set(error["details"]["use"]) <= SCOPES[scope], (scope, op.name)
    discovery = refusal("discovery", "preferences_get")
    assert discovery["details"]["use"] == []
    assert "GET /api/v1/preferences" in discovery["message"]
    assert refusal("interactive", "preferences_get")["details"]["use"] == ["workspace_context"]


def test_capabilities_name_only_tools_of_the_scope(client, principals):
    """A REST-only operation's mcp hint in GET /capabilities names only tools of the
    caller's scope: discovery reads preferences_get over REST, interactive through
    workspace_context."""
    for scope in TOKEN_SCOPES:
        if "capabilities_get" not in SCOPES[scope]:
            continue
        response = client.get("/api/v1/capabilities", headers=principals[scope])
        hints = {entry["name"]: entry.get("mcp") for entry in response.json()["operations"]}
        for name, hint in hints.items():
            assert not hint or set(hint.split(", ")) <= SCOPES[scope], (scope, name, hint)
        expected = "workspace_context" if scope == "interactive" else None
        assert hints["preferences_get"] == expected, scope


# A transfer grant dies with the token that reserved it (revoked, expired, or ended by
# a later generation) or with the owner's session (a logout or a password change).
# Any grant from an earlier generation, or without its stamps, is refused too.
GRANTS = [
    ("interactive", "PUT", None, 200, None),
    ("interactive", "PUT", "revoked", 401, "transfer_token"),
    ("interactive", "PUT", "expired", 401, "transfer_token"),
    ("interactive", "PUT", "ended", 401, "transfer_token"),
    ("interactive", "GET", None, 200, None),
    ("interactive", "GET", "revoked", 401, "transfer_token"),
    ("interactive", "GET", "expired", 401, "transfer_token"),
    ("owner session", "PUT", None, 200, None),
    ("owner session", "GET", None, 200, None),
    ("owner session", "PUT", "ended", 401, "transfer_token"),
    ("owner session", "GET", "ended", 401, "transfer_token"),
    ("owner session", "PUT", "logout", 401, "transfer_token"),
    ("owner session", "GET", "logout", 401, "transfer_token"),
    ("owner session", "PUT", "password", 401, "transfer_token"),
    ("owner session", "PUT", "no generation", 401, "transfer_token"),
    ("owner session", "GET", "no session", 401, "transfer_token"),
    ("interactive", "PUT", "restored", 401, "transfer_token"),
    ("owner session", "GET", "restored", 401, "transfer_token"),
]


@pytest.mark.parametrize(("principal", "method", "end", "status", "code"), GRANTS)
def test_a_transfer_grant_lives_no_longer_than_its_issuer(
    app, client, token, session_headers, tmp_path, principal, method, end, status, code
):
    """A grant reserved by a token or the owner session, then ended as ``end`` says; a
    refused upload stores nothing."""
    workspace = app.state.workspace
    job = workspace.ingest_job({"title": "Synthetic role", "posting": "Build reliable services."})
    application = workspace.create_application({"job_id": job["id"]})
    stored = pdf_revision(app.state.documents, client.put, application["id"], kind="letter")
    issuer = token(scope=principal) if principal in TOKEN_SCOPES else None
    headers = issuer["headers"] if issuer else session_headers
    if method == "PUT":
        revision = {
            "application_id": application["id"],
            "pdf": {"name": "cv.pdf", "size": len(PDF)},
        }
        created = client.post("/api/v1/documents", json=revision, headers=headers)
        grant = created.json()["uploads"]["pdf"]
    else:
        file_id = stored["files"][0]["id"]
        grant = client.post(f"/api/v1/files/{file_id}/download", headers=headers).json()
    if end == "revoked":
        app.state.auth.revoke_token(issuer["id"])
    elif end == "expired":
        workspace.db.execute("UPDATE api_tokens SET expires_at=? WHERE id=?", (PAST, issuer["id"]))
    elif end == "ended":
        workspace.set_settings("generation", {"value": 1})
    elif end == "logout":
        app.state.auth.logout()
    elif end == "password":
        app.state.auth.change_password(PASSWORD, "another-synthetic-password")
    elif end in ("no generation", "no session"):
        path = "$." + end.removeprefix("no ")
        workspace.db.execute("UPDATE transfer_grants SET payload=json_remove(payload,?)", (path,))
    elif end == "restored":
        workspace.db.backup(tmp_path / "backup.sqlite")
        restore_database(workspace, tmp_path / "backup.sqlite")
    if method == "PUT":
        response = client.put(grant["url"], headers=grant["headers"], content=PDF)
        files = workspace.db.one("SELECT COUNT(*) AS n FROM files WHERE name='cv.pdf'")["n"]
        assert files == (status == 200)
    else:
        response = client.get(grant["url"], headers=grant["headers"])
    error = response.json()["error"]["code"] if response.status_code != 200 else None
    assert (response.status_code, error) == (status, code)


def test_a_grant_expires_with_its_token_and_goes_with_its_revocation(app, client, token):
    """A grant never outlives the token's expiry, and revoking the token deletes its grants."""
    workspace = app.state.workspace
    job = workspace.ingest_job({"title": "Synthetic role", "posting": "Build reliable services."})
    application = workspace.create_application({"job_id": job["id"]})
    issuer, other = token(scope="interactive"), token(scope="interactive")
    soon = (datetime.now(UTC) + timedelta(minutes=1)).isoformat(timespec="microseconds")
    workspace.db.execute("UPDATE api_tokens SET expires_at=? WHERE id=?", (soon, issuer["id"]))
    cv, _ = (
        client.post(
            "/api/v1/documents",
            json={
                "application_id": application["id"],
                "kind": kind,
                "pdf": {"name": f"{kind}.pdf", "size": 1},
            },
            headers=holder["headers"],
        ).json()
        for kind, holder in (("cv", issuer), ("letter", other))
    )
    assert cv["uploads"]["pdf"]["expires_at"] == soon
    app.state.auth.revoke_token(issuer["id"])
    issuers = workspace.db.all("SELECT json_extract(payload,'$.issuer') AS id FROM transfer_grants")
    assert [row["id"] for row in issuers] == [other["id"]]


@pytest.mark.parametrize(
    ("principal", "kind", "end", "status", "code"),
    [
        ("owner token", "backup", None, 200, None),
        ("owner token", "backup", "revoked", 401, "transfer_expired"),
        ("owner session", "backup", None, 200, None),
        ("owner session", "backup", "logout", 401, "transfer_expired"),
        ("owner session", "export", "logout", 401, "transfer_expired"),
        ("owner session", "backup", "restored", 401, "transfer_expired"),
    ],
)
def test_a_backup_grant_dies_with_who_requested_it(
    app, client, token, session_headers, tmp_path, principal, kind, end, status, code
):
    """A backup or export grant works while the owner token or session that requested
    it lives, and not after a revoke or a logout."""
    owner = token(kind="owner")
    headers = owner["headers"] if principal == "owner token" else session_headers
    grant = client.post("/api/v1/backup/grant", params={"kind": kind}, headers=headers).json()
    if end == "revoked":
        app.state.auth.revoke_token(owner["id"])
    elif end == "logout":
        app.state.auth.logout()
    elif end == "restored":
        app.state.workspace.db.backup(tmp_path / "backup.sqlite")
        restore_database(app.state.workspace, tmp_path / "backup.sqlite")
    response = client.get(grant["url"], headers=grant["headers"])
    error = response.json()["error"]["code"] if response.status_code != 200 else None
    assert (response.status_code, error) == (status, code)
