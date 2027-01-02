"""A phone signed in with a code from Settings: how it gets in, what it may do and how it ends."""

import json
import re
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from answers import say_yes
from chai.common import now
from chai.jobs.discovery import SourceCreate
from chai.store.operations import restore_database
from chai.web.interfaces import OPERATIONS
from chai.web.interfaces.scopes import DEVICE, DEVICE_ACTIONS
from conftest import BASE_URL, MCP_HEADERS, PASSWORD

PHONE = (
    "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 Chrome/143.0.0.0 Mobile Safari/537.36"
)

# What stays at the computer. A new operation belongs here or in DEVICE.
AT_COMPUTER = frozenset(
    {
        # Nobody can take it back.
        *("jobs_delete", "jobs_merge", "notes_delete", "applications_delete", "career_delete"),
        *("templates_delete", "documents_delete", "files_delete"),
        *("photo_save", "photo_delete", "sources_delete", "chat_clear", "profile_chat_clear"),
        # Keys, devices, password, backups, updates and the start at login.
        *("tokens_list", "tokens_create", "tokens_revoke"),
        *("devices_list", "devices_code", "devices_revoke", "owner_password_update"),
        *("workspace_backup", "backups_list", "backups_delete", "recovery_complete"),
        *("backup_download", "backup_restore", "backups_download", "export_download"),
        *("updates_get", "updates_choose", "updates_look", "updates_dismiss", "updates_now"),
        *("at_login_get", "at_login_choose", "phone_get", "phone_choose"),
        *("awake_get", "awake_choose"),
        # Allowing a harness or choosing its model.
        *("ai_update", "preparation_update"),
        # Made for agents and scripts: the dashboard does not call them.
        *("changes_list", "skills_get", "skills_file", "capabilities_get"),
        *("examples_get", "jobs_get", "jobs_triage", "jobs_judge", "jobs_link"),
        *("matching_next", "matching_report", "automation_update", "sources_run"),
        *("applications_get", "applications_create", "applications_update"),
        *("career_get", "career_save", "career_preview_import", "templates_save"),
        "files_download",
    }
)


@pytest.fixture
def pair(app, client):
    """Sign a new device in with a code of the owner's browser."""
    clients = []

    def signed_in(agent=PHONE):
        code = client.post("/api/v1/devices/code").json()["code"]
        device = TestClient(app, base_url=BASE_URL, headers={"User-Agent": agent})
        clients.append(device)
        assert device.post("/api/v1/auth/device", json={"code": code}).status_code == 200
        device.headers["X-CSRF-Token"] = device.get("/api/v1/auth/session").json()["csrf_token"]
        return device

    yield signed_in
    for device in clients:
        device.close()


def enter(app, code):
    """The status and error code of one try from a browser without a sign-in."""
    answer = TestClient(app, base_url=BASE_URL).post("/api/v1/auth/device", json={"code": code})
    return answer.status_code, answer.json().get("error", {}).get("code")


def signed_in(browser):
    """Whether this browser can still read the jobs."""
    status = browser.get("/api/v1/jobs").status_code
    assert status in (200, 401)
    return status == 200


def test_a_code_signs_one_device_in_and_a_new_code_ends_the_old_one(app, client):
    first = client.post("/api/v1/devices/code").json()
    assert re.fullmatch(r"[A-Z2-9]{4}-[A-Z2-9]{4}", first["code"]) and first["expires_in"] == 120
    second = client.post("/api/v1/devices/code").json()["code"]
    assert enter(app, first["code"]) == (403, "device_code")
    # Typed in lower case and without the dash, it is the same code.
    assert enter(app, second.replace("-", " ").lower()) == (200, None)
    assert enter(app, second) == (403, "device_code")
    assert client.get("/api/v1/devices").json()["total"] == 1


def test_a_code_ends_after_two_minutes(app, client, monkeypatch):
    clock = SimpleNamespace(monotonic=lambda: 1000)
    monkeypatch.setattr("chai.web.auth.time", clock)
    code = client.post("/api/v1/devices/code").json()["code"]
    clock.monotonic = lambda: 1000 + 120
    assert enter(app, code) == (403, "device_code")
    code = client.post("/api/v1/devices/code").json()["code"]
    clock.monotonic = lambda: 1120 + 119
    assert enter(app, code) == (200, None)


def test_a_code_ends_with_the_password_and_with_signing_out(app, client):
    code = client.post("/api/v1/devices/code").json()["code"]
    change = {"current_password": PASSWORD, "password": "another synthetic password"}
    assert client.post("/api/v1/auth/password", json=change).status_code == 200
    assert enter(app, code) == (403, "device_code")

    browser = TestClient(app, base_url=BASE_URL)
    browser.post("/api/v1/auth/login", json={"password": change["password"]})
    browser.headers["X-CSRF-Token"] = browser.get("/api/v1/auth/session").json()["csrf_token"]
    code = browser.post("/api/v1/devices/code").json()["code"]
    assert browser.post("/api/v1/auth/logout").status_code == 200
    assert enter(app, code) == (403, "device_code")


def test_a_page_of_another_site_cannot_use_a_code(app, client):
    code = client.post("/api/v1/devices/code").json()["code"]
    browser = TestClient(app, base_url=BASE_URL, headers={"Origin": "https://example.org"})
    refused = browser.post("/api/v1/auth/device", json={"code": code})
    assert (refused.status_code, refused.json()["error"]["code"]) == (403, "csrf")
    assert enter(app, code) == (200, None)


def test_only_a_browser_with_the_password_makes_a_code(app, pair, owner_token, agent_token):
    device = pair()
    bare = TestClient(app, base_url=BASE_URL)
    for headers, status in (
        ({}, 401),
        (owner_token["headers"], 403),
        (agent_token["headers"], 403),
    ):
        assert bare.post("/api/v1/devices/code", headers=headers).status_code == status
    assert device.post("/api/v1/devices/code").json()["error"]["code"] == "at_computer"
    assert app.state.auth.device_code is None


def test_guessing_a_code_does_not_slow_down_the_password(app, client):
    client.post("/api/v1/devices/code")
    tries = [enter(app, f"WRNG-{index:04d}") for index in range(11)]
    assert tries[:10] == [(403, "device_code")] * 10 and tries[10] == (429, "login_rate")
    assert len(app.state.device_guard.failures) == 10 and not app.state.login_guard.failures
    browser = TestClient(app, base_url=BASE_URL)
    assert browser.post("/api/v1/auth/login", json={"password": PASSWORD}).status_code == 200


def routes(app):
    """Every route behind a sign-in, by the name of its operation."""
    return {
        re.sub(r"_\d+$", "", route.operation_id): route
        for route in app.routes
        if getattr(route, "operation_id", None)
        and (route.openapi_extra or {}).get("security") != []
    }


def test_each_operation_is_allowed_to_a_device_or_stays_at_the_computer(app, pair):
    known = routes(app)
    assert {op.name for op in OPERATIONS} <= known.keys()
    listed = [*DEVICE, *DEVICE_ACTIONS, *AT_COMPUTER]
    assert sorted(listed) == sorted(known), "Decide whether a device may do this"
    device = pair()
    for name, route in known.items():
        if name == "auth_logout":
            continue
        (method,) = route.methods
        answer = device.request(method, re.sub(r"\{[^}]+\}", "missing", route.path), json={})
        error = answer.json().get("error", {}) if answer.status_code >= 400 else {}
        assert (error.get("code") == "at_computer") is (name not in DEVICE), name
        if name not in DEVICE:
            assert answer.status_code == 403, name
            assert error["message"] == "This works only on the computer chai runs on."


@pytest.mark.parametrize(
    ("path", "final"), [("jobs", "forget"), ("applications", "delete"), ("sources", "delete")]
)
def test_a_device_sends_no_action_that_deletes(pair, client, path, final):
    device = pair()
    record = [{"id": "missing", "expected_version": 1}]
    for body in ({"action": final, "items": record}, {"action": [final]}, [], "x", {}):
        refused = device.post(f"/api/v1/{path}/bulk", json=body)
        assert refused.json()["error"]["code"] == "at_computer"
    bare = device.post(f"/api/v1/{path}/bulk")
    assert bare.status_code in (403, 422)
    for action in DEVICE_ACTIONS[f"{path}_bulk"]:
        answer = device.post(f"/api/v1/{path}/bulk", json={"action": action, "items": record})
        assert answer.status_code in (200, 422), answer.text
    # The browser with the password still can.
    allowed = client.post(f"/api/v1/{path}/bulk", json={"action": final, "items": record})
    assert allowed.status_code == 200


def test_a_device_puts_a_job_aside_and_changes_count_as_the_owners(app, pair):
    device, workspace = pair(), app.state.workspace
    assert device.get("/api/v1/auth/session").json()["device"] is True
    job = workspace.ingest_job({"title": "Synthetic analyst", "posting": "Model data."})
    body = {"action": "dismissed", "items": [{"id": job["id"], "expected_version": job["version"]}]}
    answer = device.post("/api/v1/jobs/bulk", json=body).json()
    assert answer["succeeded"] == 1, answer
    last = workspace.db.one(
        "SELECT actor,payload FROM events WHERE job_id=? ORDER BY rowid DESC", (job["id"],)
    )
    (known,) = workspace.get_settings("auth")["data"]["devices"]
    assert last["actor"] == "owner" and json.loads(last["payload"])["device"] == known["id"]


def test_a_device_pauses_the_checks_and_changes_none_of_their_settings(app, client, pair):
    """It answers about the plan, starts to look, and turns on again what the computer chose."""
    device, workspace, path = pair(), app.state.workspace, "/api/v1/matching"

    def send(http, **fields):
        """Change the version that the page shows."""
        return http.patch(
            path, json=fields | {"expected_version": http.get(path).json()["version"]}
        )

    board = {"kind": "greenhouse", "config": {"board": "example"}}
    workspace.discovery.create_source(SourceCreate(name="Example", enabled=True, **board))
    workspace.set_settings("matching", {"before_start": True})
    began = send(device, start=device.get(path).json()["before_start"]).json()
    assert began["before_start"] is None and not began["enabled"]
    # Until the computer chose a harness there is nothing to go on with.
    assert send(device, enabled=True).json()["error"]["code"] == "permission"
    say_yes(workspace)
    chosen = send(client, enabled=True, provider="claude", daily_limit=20).json()
    assert send(device, enabled=False).json()["state"] == "off"
    again = send(device, enabled=True).json()
    for key in ("harness", "account", "daily_limit", "models"):
        assert again[key] == chosen[key]
    for fields in (
        {"enabled": True, "provider": "codex"},
        {"enabled": True, "daily_limit": 500},
        {"daily_limit": 500},
        {"provider": "claude", "model": "opus"},
        {"lines": {"facts": []}},
        {"recheck": "seen"},
        {"start": "seen", "enabled": True, "provider": "claude"},
    ):
        assert send(device, **fields).json()["error"]["code"] == "at_computer", fields
    assert device.get(path).json()["version"] == again["version"]
    limit = {"program": "claude", "limit": "long", "until": now(), "step": 30}
    limit |= {"expected_version": 9, "answer": "go_on"}
    old = device.patch(path, json={"limit": limit})
    assert old.status_code == 409 and old.json() == client.patch(path, json={"limit": limit}).json()
    mixed = device.patch(path, json={"limit": limit, "daily_limit": 500})
    assert mixed.json()["error"]["code"] == "at_computer"
    client.patch("/api/v1/ai", json={"provider": "claude", "allowed": False}).raise_for_status()
    assert send(device, enabled=True).json()["error"]["code"] == "permission"


@pytest.mark.parametrize("action", ["on", "off", "delete"])
def test_a_device_turns_no_company_look_up_on_or_off(pair, action):
    device = pair()
    refused = device.post("/api/v1/profiles", json={"action": action})
    assert refused.json()["error"]["code"] == "at_computer"


def test_a_device_reaches_no_mcp_and_writes_only_with_its_session_value(pair):
    device = pair()
    message = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    assert device.post("/mcp/", json=message, headers=MCP_HEADERS).status_code == 401
    wish = {"title": "Synthetic analyst", "posting": "Model data."}
    other = {"Origin": "https://example.org"}
    assert device.post("/api/v1/jobs", json=wish, headers=other).status_code == 403
    del device.headers["X-CSRF-Token"]
    assert device.post("/api/v1/jobs", json=wish).json()["error"]["code"] == "csrf"


def test_signing_out_ends_the_browsers_or_one_device(client, pair):
    phone, tablet = pair(), pair("Mozilla/5.0 (iPad; CPU OS 18_0 like Mac OS X)")
    listed = client.get("/api/v1/devices").json()["items"]
    assert [one["name"] for one in listed] == ["iPad", "Android phone"]
    assert set(listed[0]) == {"id", "name", "created_at", "last_used_at"}

    # A device ends only its own sign-in.
    assert tablet.post("/api/v1/auth/logout").status_code == 200
    assert not signed_in(tablet) and signed_in(phone) and signed_in(client)
    # The browsers end together, and the phone stays.
    assert client.post("/api/v1/auth/logout").status_code == 200
    assert not signed_in(client) and signed_in(phone)


def test_a_device_signed_out_in_settings_leaves_no_transfer_behind(app, client, pair):
    phone, other = pair(), pair()
    app.state.workspace.db.execute(
        "INSERT INTO transfer_grants(token_hash,payload,method,expires_at) VALUES(?,?,?,?)",
        ("synthetic", '{"issuer": null}', "PUT", "2999-01-01"),
    )
    last = client.get("/api/v1/devices").json()["items"][1]["id"]
    assert client.delete(f"/api/v1/devices/{last}").json() == {"deleted": True, "id": last}
    assert not signed_in(phone) and signed_in(other)
    assert not app.state.workspace.db.all("SELECT * FROM transfer_grants")
    assert client.delete(f"/api/v1/devices/{last}").status_code == 404


def test_a_changed_password_ends_every_device(client, pair):
    phone = pair()
    change = {"current_password": PASSWORD, "password": "another synthetic password"}
    assert client.post("/api/v1/auth/password", json=change).status_code == 200
    assert not signed_in(phone)


def test_a_restore_ends_every_device_and_a_backup_names_none(app, client, pair, tmp_path):
    phone, workspace = pair(), app.state.workspace
    backup = tmp_path / "backup.sqlite"
    backup.write_bytes(client.get("/api/v1/backup").content)
    (device,) = workspace.get_settings("auth")["data"]["devices"]
    assert device["hash"].encode() not in backup.read_bytes()
    later = pair()
    restore_database(workspace, backup)
    assert not signed_in(phone) and not signed_in(later)
    assert "devices" not in workspace.get_settings("auth")["data"]


def test_a_device_stays_until_90_days_after_its_last_use(app, pair):
    phone, workspace = pair(), app.state.workspace

    def used(days):
        """Move the last use of the device into the past."""
        data = workspace.get_settings("auth")["data"]
        stamp = (datetime.now(UTC) - timedelta(days=days)).isoformat(timespec="microseconds")
        data["devices"][0]["last_used_at"] = stamp
        workspace.set_settings("auth", data)

    used(89)
    assert signed_in(phone)
    # That was a use, and a second one on the same day writes nothing.
    version = workspace.get_settings("auth")["version"]
    assert signed_in(phone) and workspace.get_settings("auth")["version"] == version
    used(89)
    session = phone.get("/api/v1/auth/session")
    assert "Max-Age=7776000" in session.headers["set-cookie"]
    used(91)
    assert not signed_in(phone) and app.state.auth.list_devices()["total"] == 0


def test_nothing_a_browser_sends_and_no_secret_is_stored(app, pair):
    phone = pair("<b>Synthetic</b> Windows browser")
    stored = str(app.state.workspace.get_settings("auth")["data"])
    assert "Synthetic" not in stored and "Windows computer" in stored
    assert phone.cookies[app.state.auth.cookie] not in stored
