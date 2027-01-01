"""One-way parity from the declarations: every API route is one operation or a listed
transport route; every operation is an MCP tool, owner-only, or REST-only naming the MCP
tool that does its work. An agent token is refused on every owner operation, and every
dashboard operation answers a minimal REST call."""

import re

from fastapi.testclient import TestClient

from chai.desk.documents import UploadReservation
from chai.jobs.discovery.directory import DIRECTORY
from chai.web.interfaces import OPERATIONS, TRANSPORT_ONLY
from chai.web.interfaces.operation import without_empty
from discovery_fixtures import patch_discovery


def key(method, path):
    return method.upper(), re.sub(r"\{[^}]+\}", "{}", path.replace(":path", "")).rstrip("/")


async def test_routes_and_tools_follow_the_operations(app):
    served = {key(m, path) for path, methods in app.openapi()["paths"].items() for m in methods}
    operations = [key(method, "/api/v1" + path) for op in OPERATIONS for method, path in op.routes]
    transport = [
        key(method, path if path in ("/health", "/mcp/") else "/api/v1" + path)
        for method, path, _ in TRANSPORT_ONLY
    ]
    api = {route for route in served if route[1].startswith(("/api/v1", "/health"))}
    assert len(operations + transport) == len(set(operations + transport)), "Declared twice"
    assert api == set(operations) | set(transport) - {key("POST", "/mcp/")}
    assert all(reason.strip() and "\n" not in reason for *_, reason in TRANSPORT_ONLY)

    tools = {tool.name for tool in await app.state.mcp.list_tools()}
    assert tools == {op.name for op in OPERATIONS if op.on_mcp}
    for op in OPERATIONS:
        if op.covered_by:
            # A REST-only route's work is an MCP tool's; owner-only and destructive work
            # is never one, so no scope reaches it through a cover.
            assert op.access not in ("owner", "destructive"), op.name
            assert set(op.covered_by) <= tools, op.name
    assert len({op.name for op in OPERATIONS}) == len(OPERATIONS)
    assert all(re.fullmatch(r"[a-z]+(_[a-z]+)*", op.name) for op in OPERATIONS)


def test_a_read_and_a_write_answer_alike_over_rest_and_mcp(owner_token, mcp):
    """The same services serve both; MCP leaves out empty fields."""
    client = mcp.client
    client.headers.update(owner_token["headers"])
    job = client.post("/api/v1/jobs", json={"title": "Engineer", "posting": "Synthetic."}).json()
    over_mcp, error = mcp.call(
        "notes_create", {"job_id": job["id"], "body": "First.", "pinned": True}
    )
    over_rest = client.post(f"/api/v1/jobs/{job['id']}/notes", json={"body": "Second."}).json()
    assert error is None and set(over_mcp) - {"pinned_at"} == set(without_empty(over_rest))
    read, _ = mcp.call("jobs_get", {"ids": [job["id"]]})
    notes = client.get("/api/v1/jobs/batch", params={"ids": job["id"]}).json()["items"][0]["notes"]
    assert read["items"][0]["notes"] == without_empty(notes)
    listed, _ = mcp.call("jobs_list", {"q": "Engineer", "include_counts": True})
    rest = client.get("/api/v1/jobs?q=Engineer&include_counts=true").json()
    assert listed == without_empty(rest)


SELECTION_UPDATE = {
    "expected_version": 0,
    "expected_generation": 0,
    "expected_directory_revision": DIRECTORY.revision,
    "selection": {"country": "DE", "cities": None, "kinds": [], "excluded_keys": []},
}

# One representative REST request per owner-only operation or transport route. An
# operation declared access=owner without an entry fails the test.
OWNER_ONLY_CALLS = {
    "company_offer": {},
    "company_decide": {"json": {"job_id": "job", "digest": "a" * 64, "follow": True}},
    "photo_get": {},
    "photo_save": {"json": {"expected_version": 0, "png": "invalid"}},
    "chat_read": {},
    "chat_search": {"json": {"expected_version": 0, "search": False}},
    "chat_preview": {"json": {"expected_version": 0, "provider": "claude", "text": "Why?"}},
    "chat_send": {
        "json": {
            "expected_version": 0,
            "provider": "claude",
            "text": "Why?",
            "account": "lea@example.org",
            "digest": "a" * 64,
        }
    },
    "chat_answer": {},
    "chat_recheck": {
        "json": {
            "expected_version": 1,
            "provider": "claude",
            "account": "lea@example.org",
            "digest": "a" * 64,
            "message_id": "missing",
            "part": 0,
        }
    },
    "chat_stop": {"params": {"expected_version": 1}},
    "chat_keep": {
        "json": {"message_id": "missing", "part": 0, "label": "Why?", "expected_version": 1}
    },
    "chat_clear": {"params": {"expected_version": 1}},
    "career_join": {
        "json": {
            "items": [{"career_id": "missing", "expected_version": 1, "title": "Depot plan"}] * 2
        }
    },
    "career_join_undo": {},
    "profile_organization_compare": {},
    "profile_organization_save": {"json": {"digest": "a" * 64}},
    "profile_organization_skip": {},
    "profile_organization_undo": {},
    "profile_chat_read": {},
    "profile_chat_preview": {"json": {"expected_version": 0, "provider": "claude", "text": "Why?"}},
    "profile_chat_send": {
        "json": {
            "expected_version": 0,
            "provider": "claude",
            "text": "Why?",
            "account": "lea@example.org",
            "digest": "a" * 64,
        }
    },
    "profile_chat_answer": {},
    "profile_chat_stop": {"params": {"expected_version": 1}},
    "profile_chat_clear": {"params": {"expected_version": 1}},
    "profile_chat_compare": {"json": {"index": 0}},
    "profile_chat_save": {"json": {"index": 0, "digest": "a" * 64}},
    "profile_chat_skip": {"json": {"index": 0}},
    "profile_chat_undo": {"json": {"index": 0}},
    "career_background": {},
    "profiles_get": {},
    "profiles_change": {"json": {"action": "stop", "digest": "a" * 64 + "." + "b" * 64}},
    "cv_preview": {"params": {"language": "en"}},
    "cv_preview_wish": {"json": {"language": "en", "wish": "Show projects."}},
    "cv_start": {
        "json": {
            "login_version": "a" * 64,
            "account": "lea@example.org",
            "provider": "codex",
            "language": "de",
            "digest": "a" * 64,
            "model": None,
            "effort": None,
            "allow_once": True,
        }
    },
    "cv_latest": {},
    "cv_reopen": {"json": {"document_id": "missing", "expected_version": 1}},
    "cv_edit": {
        "json": {"run_id": "missing", "line_id": "missing", "words": None, "expected_version": 1}
    },
    "cv_stop": {"json": {"run_id": "missing"}},
    "cv_change": {"json": {"run_id": "missing"}},
    "documents_use": {"json": {"expected_version": 1}},
    "owner_password_update": {"json": {"password": "another-synthetic-password"}},
    "devices_list": {},
    "devices_code": {},
    "devices_revoke": {},
    "tokens_list": {},
    "tokens_create": {"json": {"name": "Escalation"}},
    "tokens_revoke": {},
    "backups_list": {},
    "at_login_get": {},
    "at_login_choose": {"json": {"on": True}},
    "updates_get": {},
    "updates_choose": {"json": {"daily": True, "expected_version": 0}},
    "updates_look": {},
    "updates_now": {"json": {"version": "0.1.1"}},
    "updates_dismiss": {"json": {"version": "0.1.1"}},
    "backups_delete": {},
    "career_prepare_import": {"json": {"text": "CV"}},
    "career_read_import": {
        "json": {
            "login_version": "a" * 64,
            "text": "CV",
            "sent": "CV",
            "account": "lea@example.org",
            "provider": "claude",
            "model": None,
            "effort": None,
            "allow_once": True,
        }
    },
    "career_preview_import": {"json": {"text": "Synthetic notes."}},
    "career_import": {"json": {"entries": []}},
    "career_review": {
        "json": {"items": [{"type": "entry", "id": "missing", "expected_version": 1}]}
    },
    "jobs_merge": {"json": {"target_id": "missing", "expected_version": 1, "target_version": 1}},
    "jobs_keep": {"json": {"kept": True}},
    "sources_directory": {},
    "source_selection_places": {"json": {"circles": [{"id": 2944388, "km": 10}]}},
    "source_selection_get": {},
    "source_selection_update": {"json": SELECTION_UPDATE},
    "source_selection_review": {"json": SELECTION_UPDATE},
    "source_selection_confirm": {
        "json": SELECTION_UPDATE | {"expected_confirmation_version": 0, "review_digest": "unread"}
    },
    "search_proposal_preview": {},
    "search_proposal_start": {
        "json": {
            "login_version": "a" * 64,
            "account": "lea@example.org",
            "provider": "claude",
            "digest": "a" * 64,
            "model": None,
            "effort": None,
            "allow_once": True,
        }
    },
    "search_proposal_get": {},
    "search_proposal_stop": {"json": {"proposal_id": "missing"}},
    "search_proposal_close": {"json": {"proposal_id": "missing"}},
    "sources_sitemap_preview": {
        "json": {"url": "https://example.org/map.xml", "job_path": "/jobs"}
    },
    "providers_update": {"json": {"expected_version": 1}},
    "preferences_decide": {"json": {"expected_version": 0, "text": "A rule", "accept": True}},
    "automation_get": {},
    "automation_update": {"json": {"paused": True}},
    "recovery_complete": {},
    "matching_get": {},
    "matching_daily_more": {"json": {"expected_version": "shown"}},
    "matching_update": {
        "json": {
            "expected_version": 0,
            "provider": "claude",
            "allowed": True,
            "daily_limit": 150,
            "account": "reader@example.org",
            "enabled": True,
        }
    },
    "matching_retry": {},
    "ai_get": {},
    "ai_update": {"json": {"provider": "claude", "allowed": False}},
    "ai_plan_get": {"params": {"program": "claude"}},
    "ai_usage": {},
    "preparation_get": {},
    "preparation_update": {"json": {"harness": "claude"}},
    "workspace_backup": {},
    "GET /backup": {},
    "GET /export": {},
    "POST /backup/restore": {"content": b"SQLite format 3\x00"},
    "POST /career/import/file": {"content": b"%PDF-"},
    "GET /backups/{name}": {},
}


def test_owner_only_operations_refuse_an_agent_token(app, agent_token, owner_token):
    owner_ops = {op.name: op for op in OPERATIONS if op.access == "owner"}
    routes = {
        **{name: (op.method, op.path) for name, op in owner_ops.items()},
        **{
            f"{method} {path}": (method, path)
            for method, path, reason in TRANSPORT_ONLY
            if reason.startswith("Owner only")
        },
    }
    assert set(routes) == set(OWNER_ONLY_CALLS)
    with TestClient(app, base_url="http://localhost:8080") as client:
        capabilities = client.get("/api/v1/capabilities", headers=agent_token["headers"]).json()
        assert capabilities["token_kind"] == "agent"
        # An agent token's scope lists no owner operation.
        assert {item["access"] for item in capabilities["operations"]} == {"read", "write"}
        owner_view = client.get("/api/v1/capabilities", headers=owner_token["headers"])
        assert owner_view.json()["token_kind"] == "owner"
        operations = owner_view.json()["operations"]
        access = {item["name"]: item["access"] for item in operations}
        assert {name for name, kind in access.items() if kind == "owner"} == set(owner_ops)
        # Keep the whole answer short while leaving room for new operations.
        assert len(owner_view.content) <= 100 * len(operations)
        for name, (method, path) in routes.items():
            response = client.request(
                method,
                "/api/v1" + re.sub(r"\{[^}]+\}", "missing", path),
                headers=agent_token["headers"],
                **OWNER_ONLY_CALLS[name],
            )
            assert response.status_code == 403, (name, response.text)
            assert response.json()["error"]["code"] == "forbidden", name
        # The owner's token is not refused for want of authority.
        for name in ("tokens_list", "backups_list", "ai_usage"):
            method, path = routes[name]
            assert client.request(
                method, "/api/v1" + path, headers=owner_token["headers"]
            ).is_success


# Operations the dashboard calls that no other backend test reaches over REST.
WALKED = {
    "stats_get", "timeline_get", "jobs_distinct", "jobs_merge", "notes_delete",
    "templates_list", "templates_create", "templates_update", "templates_delete",
    "career_delete", "highlights_delete", "sources_preview", "sources_update", "sources_bulk",
    "sources_delete", "tasks_retry", "documents_get", "documents_delete", "files_list",
    "files_delete", "preferences_update", "GET /examples/{name}",
}  # fmt: skip


def test_every_dashboard_operation_answers_one_minimal_call(app, client, monkeypatch):
    """One call each, on the route the operation declares: its binding reaches the service."""
    monkeypatch.setattr("chai.assistant.detection.find_cli", lambda name: None)
    workspace, documents, discovery = app.state.workspace, app.state.documents, app.state.discovery
    patch_discovery(monkeypatch, "public_url", lambda url: url)
    patch_discovery(monkeypatch, "fetch_postings", lambda source, *args, **kwargs: [])
    routes = {op.name: op.routes for op in OPERATIONS}
    routes |= {f"{method} {path}": [(method, path)] for method, path, _ in TRANSPORT_ONLY}
    called = set()

    def call(name, method, path, **request):
        response = client.request(method, "/api/v1" + path, **request)
        assert response.is_success, (name, response.text)
        declared = [(m, re.sub(r"\{[^}]+\}", "[^/]+", route)) for m, route in routes[name]]
        assert any(m == method and re.fullmatch(route, path) for m, route in declared), name
        called.add(name)
        return response.json() if response.headers["content-type"] == "application/json" else None

    def version(record):
        return {"params": {"expected_version": record["version"]}}

    first, second, third = (
        workspace.ingest_job({"title": f"Synthetic role {n}", "posting": f"Build APIs {n}."})
        for n in range(3)
    )
    call("stats_get", "GET", "/stats", params={"period": "all"})
    call("timeline_get", "GET", f"/jobs/{first['id']}/timeline")
    call("jobs_distinct", "POST", f"/jobs/{first['id']}/distinct", json={"other_id": second["id"]})
    second = workspace.get_job(second["id"])
    merge = {"target_id": third["id"], "expected_version": second["version"], "target_version": 1}
    call("jobs_merge", "POST", f"/jobs/{second['id']}/merge", json=merge)
    note = workspace.add_note(first["id"], {"body": "Synthetic note."})
    call("notes_delete", "DELETE", f"/notes/{note['id']}", **version(note))

    call("templates_list", "GET", "/templates")
    template = call("templates_create", "POST", "/templates", json={"name": "Synthetic CV"})
    patch = {"expected_version": template["version"], "name": "Renamed CV"}
    template = call("templates_update", "PATCH", f"/templates/{template['id']}", json=patch)
    call("templates_delete", "DELETE", f"/templates/{template['id']}", **version(template))
    entry = call("career_create", "POST", "/career/entries", json={"title": "Synthetic entry"})
    highlight = {"career_id": entry["id"], "text": "Built APIs."}
    highlight = call("highlights_create", "POST", "/career/highlights", json=highlight)
    path = f"/career/highlights/{highlight['id']}"
    call("highlights_delete", "DELETE", path, **version(highlight))
    entry = call("career_get", "GET", "/career/batch", params={"ids": entry["id"]})["items"][0]
    call("career_delete", "DELETE", f"/career/entries/{entry['id']}", **version(entry))

    board = {"name": "Synthetic board", "kind": "greenhouse", "config": {"board": "example"}}
    call("sources_preview", "POST", "/sources/preview", json=board)
    source = call("sources_create", "POST", "/sources", json=board)
    patch = {"expected_version": source["version"], "name": "Renamed board"}
    source = call("sources_update", "PATCH", f"/sources/{source['id']}", json=patch)
    task = discovery.queue_collection(source["id"])
    discovery.cancel_task(task["id"])
    call("tasks_retry", "POST", f"/tasks/{task['id']}/retry")
    source = discovery.get_source(source["id"])
    items = [{"id": source["id"], "expected_version": source["version"]}]
    call("sources_bulk", "POST", "/sources/bulk", json={"action": "pause", "items": items})
    source = discovery.get_source(source["id"])
    call("sources_delete", "DELETE", f"/sources/{source['id']}", **version(source))

    application = workspace.create_application({"job_id": first["id"]})
    document = documents.create_document(
        {"application_id": application["id"], "kind": "answers", "content": {"a": 1}}
    )
    call("documents_get", "GET", f"/documents/{document['id']}")
    call("documents_delete", "DELETE", f"/documents/{document['id']}", **version(document))
    grant = documents.reserve_upload(
        UploadReservation(owner_type="job", owner_id=first["id"], name="notes.txt", size=3)
    )
    file = client.put(grant["url"], headers=grant["headers"], content=b"abc").json()
    call("files_list", "GET", "/files", params={"owner_type": "job", "owner_id": first["id"]})
    call("files_delete", "DELETE", f"/files/{file['id']}", **version(file))
    section = {"expected_version": 0, "items": [{"text": "Remote work."}]}
    call("preferences_update", "PUT", "/preferences/looking_for", json=section)
    call("GET /examples/{name}", "GET", "/examples/cv.tex")
    assert WALKED <= called


def test_distance_splits_unclear_jobs_before_paging_on_both_interfaces(owner_token, mcp):
    """The city filter and the link to unclear places use the same search and counts."""
    client = mcp.client
    client.headers.update(owner_token["headers"])
    jobs = []
    for index, location in enumerate(("Munich", "Berlin", "", "Unknown place", "Munich")):
        jobs.append(
            client.post(
                "/api/v1/jobs",
                json={
                    "title": f"Worker {index}",
                    "location": location,
                    "posting": f"Build tools {index}.",
                },
            ).json()["id"]
        )
    query = {
        "city_id": 2867714,
        "km": 0,
        "q": "Worker",
        "include_counts": True,
        "limit": 1,
        "offset": 1,
        "sort": "title",
    }
    for unclear, expected in [(False, jobs[4]), (True, jobs[3])]:
        params = dict(query, unclear=unclear)
        rest = client.get("/api/v1/jobs", params=params).json()
        listed, error = mcp.call("jobs_list", params)
        assert error is None and listed == without_empty(rest)
        assert rest["total"] == rest["counts"]["new"] == rest["unclear_count"] == 2
        assert rest["items"][0]["id"] == expected
        assert rest["city"]["name"] == "Munich"
    assert client.get("/api/v1/jobs?location=Ber").json()["total"] == 1
    assert client.get("/api/v1/jobs?city_id=2147483647").status_code == 422
