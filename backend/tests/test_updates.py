"""Release checks use a fake transport and clock, including through the worker."""

import fcntl
import json
import socket
import subprocess
import sys
import threading
from email.utils import format_datetime

import httpx
import pytest

from chai import updates
from chai.store.operations import enter_recovery, restore_database
from chai.worker import Worker
from chai.workspace import Workspace
from doubles import Clock, StopAfterWaits

URL = "/api/v1/updates"
SEND = httpx.HTTPTransport.handle_request


@pytest.fixture
def clock(monkeypatch):
    """Keep the running version and dates independent of releases and wall time."""
    clock = Clock()
    monkeypatch.setattr(updates, "time", clock)
    monkeypatch.setattr(updates, "__version__", "1.9.0")
    return clock


@pytest.fixture(autouse=True)
def github(monkeypatch, clock):
    """Capture each outgoing request and fail on an unexpected one."""
    requests, answers = [], []

    def send(self, request):
        """Return the next response before a socket can open."""
        requests.append(request)
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", send)
    return requests, answers


def release(tag="v1.10.0", headers=None, **fields):
    """Include remote text and links that must stay out of the workspace."""
    data = {
        "tag_name": tag,
        "prerelease": False,
        "draft": False,
        "body": "untrusted",
        "html_url": "https://example.org/untrusted",
        **fields,
    }
    return httpx.Response(200, stream=httpx.ByteStream(json.dumps(data).encode()), headers=headers)


def test_daily_checks_start_at_once_and_survive_restarts(app, client, github, clock):
    """Only a due worker asks, and an old tab cannot turn checks back on."""
    ws = app.state.workspace
    requests, answers = github
    assert client.get(URL).json()["daily"] is True
    assert not requests
    answers.extend(
        [release(headers={"ETag": 'W/"abc"', "Set-Cookie": "secret=1"}), httpx.Response(304)]
    )
    Worker(ws)._update_loop(StopAfterWaits(2))
    restarted = Workspace(ws.db.path)
    clock.advance(updates.DAY - 1)
    updates.look(restarted)
    assert len(requests) == 1
    clock.advance(1)
    updates.look(restarted)
    first, second = requests
    assert first.method == "GET"
    assert str(first.url) == "https://api.github.com/repos/FrkAk/chai/releases/latest"
    assert dict(first.headers) == {
        "accept": "*/*",
        "connection": "keep-alive",
        "host": "api.github.com",
        "user-agent": "chai",
        "accept-encoding": "identity",
    }
    assert dict(second.headers) == {**first.headers, "if-none-match": 'W/"abc"'}
    assert not first.content and not second.content
    assert not updates.read(ws)["failed"]
    assert client.patch(URL, json={"daily": False, "expected_version": 0}).json()["daily"] is False
    assert client.patch(URL, json={"daily": True, "expected_version": 0}).status_code == 409
    clock.advance(updates.DAY)
    updates.look(restarted)
    assert len(requests) == 2
    assert client.patch(URL, json={"daily": True, "expected_version": 1}).json()["daily"]
    answers.append(release())
    updates.look(restarted)
    assert len(requests) == 3


def test_recovery_holds_automatic_checks_until_the_owner_goes_on(app, github):
    """A copied workspace cannot send its cached validator during recovery."""
    ws = app.state.workspace
    requests, answers = github
    with ws.db.transaction() as conn:
        enter_recovery(conn, "marker_mismatch")
    ws.set_settings("update_check", {"latest": "1.9.0", "etag": '"old"'})
    answers.append(httpx.Response(304))
    updates.look(ws)
    assert not requests
    ws.discovery.complete_recovery()
    assert updates.look(ws)["current"]


def test_success_starts_a_day_on_receipt_and_a_future_check_does_not_count(
    workspace, github, clock, monkeypatch
):
    """A clock correction during or after a look survives the next tick and restart."""
    requests, answers = github
    answers.extend([release("v1.9.0"), release()])
    fetch = updates._fetch

    def delayed(check):
        """Move the wall clock while waiting for the first answer."""
        clock.advance(2 * updates.DAY)
        return fetch(check)

    with monkeypatch.context() as patch:
        patch.setattr(updates, "_fetch", delayed)
        assert updates.look(workspace)["current"]
    clock.advance(15)
    updates.look(workspace)
    restarted = Workspace(workspace.db.path)
    updates.look(restarted)
    assert len(requests) == 1
    clock.advance(-2 * updates.DAY)
    assert updates.read(restarted)["checked_at"] is None
    assert updates.look(Workspace(workspace.db.path))["notice"]
    assert len(requests) == 2


def test_github_cannot_hold_checks_longer_than_a_week(workspace, github, clock):
    """Even a restarted service can check again after a week."""
    requests, answers = github
    answers.extend([httpx.Response(429, headers={"Retry-After": "999999999999"}), release()])
    updates.look(workspace)
    clock.advance(7 * updates.DAY - 1)
    updates.look(workspace)
    assert len(requests) == 1
    clock.advance(1)
    assert updates.look(Workspace(workspace.db.path))["notice"]


def test_slow_dns_does_not_hold_the_scheduler_or_dismissal(app, github, clock, monkeypatch):
    """Block resolution before any connection and dismiss the last known release."""
    ws = app.state.workspace
    github[1].append(release())
    updates.look(ws)
    clock.advance(updates.DAY)
    started, release_dns, hidden = threading.Event(), threading.Event(), threading.Event()

    def resolve(*args, **kwargs):
        """Hold DNS until the owner has hidden the notice."""
        started.set()
        release_dns.wait(15)
        raise socket.gaierror(socket.EAI_AGAIN, "offline")

    def dismiss():
        """Hide the known version while the worker is looking."""
        updates.dismiss(ws, "1.10.0")
        hidden.set()

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", SEND)
    worker = Worker(ws)
    owner = threading.Thread(target=dismiss)
    worker.start()
    try:
        assert started.wait(3)
        owner.start()
        assert hidden.wait(2)
        worker.stop(timeout=1)
        assert not any(thread.is_alive() for thread in worker.threads)
    finally:
        release_dns.set()
        worker.stop()
        if owner.ident:
            owner.join(timeout=3)
    assert not updates.read(ws)["notice"]


def test_shutdown_does_not_join_a_blocked_resolver(tmp_path):
    """Run the real one-second lifespan stop while DNS is still blocked at process exit."""
    child = """
import socket, sys, threading
from fastapi.testclient import TestClient
from chai.web.app import create_app

entered = threading.Event()
def blocked(*args, **kwargs):
    '''Never connect, even if the caller waits too long.'''
    entered.set()
    threading.Event().wait(30)
    raise socket.gaierror('offline')

socket.getaddrinfo = blocked
app = create_app(sys.argv[1])
with TestClient(app):
    assert entered.wait(5)
assert app.state.workspace.db.closed
assert not any(t.is_alive() for t in app.state.workspace.worker.threads)
"""
    result = subprocess.run(
        [sys.executable, "-c", child, str(tmp_path / "shutdown.sqlite")],
        capture_output=True,
        text=True,
        timeout=12,
        check=True,
    )
    assert "stopped using this workspace" not in result.stderr


def test_turning_off_during_a_check_stops_the_next_one(workspace, clock, monkeypatch):
    """Finishing a request cannot undo the switch or report failure while waiting."""
    calls = []
    workspace.set_settings("update_check", {"latest": "1.10.0"})

    def in_flight(check):
        """Turn the switch off after sending and before the answer."""
        calls.append(check["attempt"])
        status = updates.choose(workspace, False, 0)
        assert not status["failed"] and not status["current"]
        updates.dismiss(workspace, "1.10.0")
        updates.dismiss(workspace, "1.9.0")
        return False

    monkeypatch.setattr(updates, "_fetch", in_flight)
    assert updates.look(workspace)["failed"]
    assert not updates.read(workspace)["notice"]
    assert not updates.read(workspace)["updated"]
    clock.advance(updates.DAY)
    updates.look(workspace)
    assert len(calls) == 1


def test_one_look_and_not_now_apply_only_once(client, app, github):
    """A later version gets its own notice, with links built from the number."""
    requests, answers = github
    answers.extend([release(), release(), release("v2.0.0")])
    found = client.post(URL + "/look").json()
    assert found["daily"] and found["notice"] and not found["current"]
    assert found["available"] == "1.10.0"
    assert found["release_url"] == "https://github.com/FrkAk/chai/releases/tag/v1.10.0"
    assert found["guide_url"].endswith("/stable/docs/your-data.md#get-a-new-version")
    assert "untrusted" not in str(app.state.workspace.get_settings("update_check"))
    assert not client.post(URL + "/dismiss", json={"version": "1.10.0"}).json()["notice"]
    client.patch(URL, json={"daily": False, "expected_version": 0})
    assert not client.post(URL + "/look").json()["notice"]
    newer = client.post(URL + "/look").json()
    assert newer["notice"] and newer["daily"] is False
    updates.look(app.state.workspace)
    assert client.post(URL + "/dismiss", json={"version": "1.10.0"}).status_code == 409
    assert len(requests) == 3


@pytest.mark.parametrize("tag", ["v1.9.0", "v1.8.9"])
def test_current_needs_a_good_answer_today(workspace, github, clock, tag):
    """A stale answer or failed request cannot confirm the installed version."""
    github[1].extend([release(tag), httpx.ConnectError("offline"), release(tag)])
    assert updates.look(workspace, manual=True)["current"]
    failed = updates.look(workspace, manual=True)
    assert failed["failed"] and not failed["current"] and failed["checked_at"]
    assert updates.look(workspace, manual=True)["current"]
    clock.advance(updates.DAY)
    assert not updates.read(workspace)["current"]


@pytest.mark.parametrize(
    "answer",
    [
        release(draft=True),
        release(prerelease=True),
        release("v2.0.0-rc.1"),
        release("v2.0.0/path"),
        release("2.0.0"),
        release("v02.0.0"),
        release(body="x" * 262144),
        httpx.Response(302, headers={"Location": "https://example.org"}),
        httpx.Response(403),
        httpx.Response(429),
        httpx.Response(503, headers={"Retry-After": "7200"}),
        httpx.Response(200, stream=httpx.ByteStream(b"{")),
    ],
)
def test_bad_answers_keep_the_last_release_until_the_next_due_check(
    workspace, github, clock, answer
):
    """Do not follow a redirect or retry on the next worker tick."""
    requests, answers = github
    answers.extend([release(), answer, release("v2.0.0")])
    found = updates.look(workspace)
    clock.advance(updates.DAY)
    failed = updates.look(workspace)
    assert failed["failed"] and failed["available"] == found["available"]
    assert failed["checked_at"] == found["checked_at"]
    updates.look(workspace)
    assert len(requests) == 2
    clock.advance(updates.DAY - 1)
    updates.look(workspace)
    assert len(requests) == 2
    clock.advance(1)
    assert updates.look(workspace)["available"] == "2.0.0"


@pytest.mark.parametrize(
    "error", [httpx.ConnectError("offline"), httpx.ReadTimeout("slow"), TimeoutError()]
)
def test_offline_checks_retry_quietly_in_an_hour_even_after_restart(
    workspace, github, clock, error
):
    """Keep the last answer and start a fresh day only after the network comes back."""
    requests, answers = github
    answers.extend([release(), error, release("v2.0.0")])
    first = updates.look(workspace)
    clock.advance(updates.DAY)
    updates.look(workspace)
    restarted = Workspace(workspace.db.path)
    status = updates.read(restarted)
    assert not status["failed"] and not status["current"]
    assert status["available"] == first["available"] and status["checked_at"] == first["checked_at"]
    clock.advance(3599)
    updates.look(restarted)
    assert len(requests) == 2
    clock.advance(1)
    assert updates.look(restarted)["available"] == "2.0.0"
    clock.advance(updates.DAY - 1)
    updates.look(restarted)
    assert len(requests) == 3


@pytest.mark.parametrize("answer", [release("v1.9.0"), httpx.Response(500)])
def test_manual_offline_check_does_not_shorten_a_daily_wait(workspace, github, clock, answer):
    """Only the person who pressed Look now sees the connection failure."""
    requests, answers = github
    answers.extend([answer, httpx.ConnectError("offline"), release()])
    updates.look(workspace)
    clock.advance(60)
    assert updates.look(workspace, manual=True)["failed"]
    assert not updates.read(workspace)["failed"] and not updates.read(workspace)["current"]
    clock.advance(updates.DAY - 61)
    updates.look(workspace)
    assert len(requests) == 2
    clock.advance(1)
    assert updates.look(workspace)["notice"]


@pytest.mark.parametrize("kind", ["seconds", "date", "quota"])
def test_server_wait_applies_to_manual_and_daily_checks(app, client, github, clock, kind):
    """A shared address can run out of requests even after a successful check."""
    requests, answers = github
    clock.advance(2 * updates.DAY)
    reset = str(int(clock()))
    date = format_datetime(clock.moment, usegmt=True)
    clock.advance(-2 * updates.DAY)
    if kind == "quota":
        answers.append(release(headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": reset}))
    else:
        answers.append(
            httpx.Response(429, headers={"Retry-After": date if kind == "date" else "172800"})
        )
    first = client.post(URL + "/look")
    if kind == "quota":
        assert first.status_code == 200
    else:
        assert first.status_code == 429 and first.headers["Retry-After"] == "172800"
    clock.advance(updates.DAY)
    limited = client.post(URL + "/look")
    assert limited.status_code == 429 and limited.headers["Retry-After"] == "86400"
    updates.look(app.state.workspace)
    assert len(requests) == 1
    clock.advance(updates.DAY)
    answers.append(release())
    assert updates.look(app.state.workspace)["notice"]


def test_an_owner_key_can_manage_updates(client, owner_token, github):
    """The same owner operations work with a session and an Everything key."""
    headers = owner_token["headers"]
    github[1].append(release())
    assert client.get(URL, headers=headers).json()["daily"]
    choice = client.patch(URL, headers=headers, json={"daily": False, "expected_version": 0})
    assert choice.json()["daily"] is False
    assert client.post(URL + "/look", headers=headers).json()["notice"]
    hidden = client.post(URL + "/dismiss", headers=headers, json={"version": "1.10.0"})
    assert hidden.json()["notice"] is False


def test_demo_cannot_ask_or_look(app, client, github):
    """Even a previously enabled workspace stays silent as a demo."""
    ws = app.state.workspace
    ws.demo = True
    updates.look(ws)
    assert client.get(URL).status_code == 409
    assert client.post(URL + "/look").status_code == 409
    assert client.patch(URL, json={"daily": True, "expected_version": 0}).status_code == 409
    assert not github[0]


@pytest.mark.parametrize("daily", [None, False, True])
def test_restore_keeps_only_the_local_choice(workspace, tmp_path, daily):
    """A backup cannot reverse a local choice or replace the default."""
    backup = tmp_path / "backup.sqlite"
    updates.choose(workspace, daily is False, 0)
    workspace.db.backup(backup)
    if daily is None:
        workspace.db.execute("DELETE FROM settings WHERE key='updates'")
    else:
        updates.choose(workspace, daily, 1)
    restore_database(workspace, backup)
    assert updates.read(workspace)["daily"] is (daily is not False)


def test_installation_refuses_keys_grants_other_sites_and_nonlocal_sessions(
    app, owner_session, token, monkeypatch
):
    """Even a valid browser cookie alongside a key must not turn it into a button press."""
    from fastapi.testclient import TestClient

    from chai.web import installation

    ws = app.state.workspace
    ws.set_settings("update_check", {"latest": "1.10.0"})
    cookie, csrf = owner_session
    origin = "http://localhost:8080"
    headers = {"origin": origin, "x-csrf-token": csrf}
    body = {"version": "1.10.0"}
    with TestClient(app, base_url=origin, client=("127.0.0.1", 45000)) as browser:

        def post(**extra):
            """Send a session request, optionally with another credential."""
            return browser.post(URL + "/now", headers=headers | extra, json=body)

        assert post().status_code == 401
        key = token(kind="owner")["headers"]
        grant = browser.post("/api/v1/backup/grant", headers=key).json()["headers"]
        assert post(**key).status_code == 403
        assert post(**grant).status_code == 401
        browser.cookies.set(ws.auth.cookie, cookie)
        assert post().status_code == 409
        assert (
            browser.post(URL + "/now", headers=headers, json={**body, "command": "no"}).status_code
            == 422
        )
        monkeypatch.setattr(installation, "available", lambda ws: True)
        monkeypatch.setattr(installation, "busy", lambda ws: True)
        assert post().json()["error"]["message"] == installation.BUSY
        assert (
            browser.post(URL + "/now", headers={"x-csrf-token": csrf}, json=body).status_code == 403
        )
        for extra in (
            {"origin": "http://localhost:8081"},
            {"x-csrf-token": "wrong"},
            grant,
            {"x-transfer-token": "transfer"},
            {"via": "proxy"},
            {"forwarded": "for=127.0.0.1"},
            {"x-forwarded-host": "localhost"},
            {"authorization": "Bearer invalid"},
            key,
            *(token(scope=s)["headers"] for s in ("interactive", "discovery", "matching")),
        ):
            assert post(**extra).status_code == 403
        ws.demo = True
        assert post().status_code == 403
        ws.demo = False
        remote = TestClient(app, base_url=origin, client=("192.0.2.1", 45000))
        remote.cookies.set(ws.auth.cookie, cookie)
        assert remote.post(URL + "/now", headers=headers, json=body).status_code == 403
        remote.close()
        ws.auth.logout()
        assert post().status_code == 401


def test_installation_is_not_an_mcp_tool(mcp):
    """No update can be started over MCP."""
    _, error = mcp.call("updates_now", {"version": "1.10.0"})
    assert error["code"] == "owner_only"


def test_a_newer_offer_waits_until_the_running_installation_finishes(app, owner_session, tmp_path):
    """A second tab must follow the locked version across a new release check."""
    from fastapi.testclient import TestClient

    ws = app.state.workspace
    ws.update_control = tmp_path / "server.sock"
    ws.set_settings("update_check", {"latest": "1.11.0"})
    with TestClient(app, base_url="http://localhost:8080", client=("127.0.0.1", 45000)) as browser:
        browser.cookies.set(ws.auth.cookie, owner_session[0])
        with ws.update_control.with_suffix(".update").open("wb") as marker:
            fcntl.flock(marker, fcntl.LOCK_EX | fcntl.LOCK_NB)
            marker.write(b"P1.10.0")
            marker.flush()
            active = browser.get(URL).json()
            assert active["installation"] == "preparing"
            assert active["available"] == "1.10.0"
            assert active["release_url"].endswith("/v1.10.0")
        assert browser.get(URL).json()["available"] == "1.11.0"


def test_release_notes_start_with_the_first_update(tmp_path, monkeypatch, github):
    """A fresh workspace skips its starting version, even after a restart."""
    from chai import __version__

    monkeypatch.setattr(updates, "__version__", __version__)
    ws = Workspace(tmp_path / "new.sqlite")
    assert not updates.read(Workspace(ws.db.path))["updated"]
    monkeypatch.setattr(updates, "__version__", "2.0.0")
    assert updates.read(ws)["updated"]
    assert not updates.dismiss(ws, "2.0.0")["updated"]
    assert not github[0]


def test_release_notes_from_an_unmarked_workspace_survive_restore(app, client, github, tmp_path):
    """An old workspace can skip versions and keep checks off throughout."""
    ws = app.state.workspace
    ws.db.execute("DELETE FROM settings WHERE key='update_check'")
    updates.choose(ws, False, 0)
    backup = tmp_path / "older.sqlite"
    ws.db.backup(backup)
    assert client.get(URL).json()["updated"]
    assert not client.post(URL + "/dismiss", json={"version": "1.9.0"}).json()["updated"]
    restore_database(ws, backup)
    assert not updates.read(Workspace(ws.db.path))["updated"]
    assert not github[0]
