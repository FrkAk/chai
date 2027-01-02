"""The second door for a phone: where it opens, what it refuses and how it ends.

Its listeners are real and stay on 127.0.0.1: the networks are invented.
"""

import asyncio
import errno
import logging
import socket
import ssl
import sys
import time
from contextlib import ExitStack, contextmanager, nullcontext
from datetime import datetime, timedelta
from ipaddress import ip_network
from pathlib import Path
from subprocess import CompletedProcess, TimeoutExpired
from types import SimpleNamespace

import httpx
import ifaddr
import pytest
import segno
import uvicorn
from cryptography import x509
from starlette.requests import Request

from assistant.test_helper import native, until
from chai.errors import DomainError
from chai.store.operations import open_continuity, seal_continuity
from chai.web import phone
from chai.web.app import create_app
from conftest import PASSWORD

HOME = "192.168.50.0/24 02:00:5e:10:00:01"
CAFE = "192.168.50.0/24 02:00:5e:10:00:99"
LOOPBACK = "lo0" if sys.platform == "darwin" else "lo"
PHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X)"


@pytest.fixture
def here(monkeypatch):
    """The networks this computer is in, for a test to change."""
    found = [(HOME, "127.0.0.1", LOOPBACK)]
    monkeypatch.setattr(phone, "networks", lambda: list(found))
    monkeypatch.setattr(phone, "PRIVATE", [*phone.PRIVATE, ip_network("127.0.0.0/8")])
    monkeypatch.setattr(phone, "LOOK_SECONDS", 0.05)
    monkeypatch.setattr(phone, "in_container", lambda: False)
    return found


@contextmanager
def running(app, owner_session):
    """The browser at a computer whose chai runs as a native start runs it."""
    cookie, csrf = owner_session
    with (
        native(app, "off") as url,
        httpx.Client(
            base_url=url + "/api/v1",
            cookies={app.state.auth.cookie: cookie},
            headers={"X-CSRF-Token": csrf, "Origin": url},
            trust_env=False,
        ) as http,
    ):
        yield http


@pytest.fixture
def computer(app, here, owner_session):
    with running(app, owner_session) as http:
        yield http


def choose(computer, network):
    """Press the switch and return what Settings then shows."""
    return computer.patch("/phone", json={"network": network}).raise_for_status().json()


def through(url, **options):
    """A phone's browser whose person went past the warning."""
    return httpx.Client(base_url=url, verify=False, trust_env=False, **options)


@contextmanager
def sign_in(computer, url):
    """A phone signed in at ``url`` with a code of the computer."""
    code = computer.post("/devices/code").json()["code"]
    with through(url, headers={"User-Agent": PHONE, "Origin": url}) as browser:
        browser.post("/api/v1/auth/device", json={"code": code}).raise_for_status()
        session = browser.get("/api/v1/auth/session").json()
        browser.headers["X-CSRF-Token"] = session["csrf_token"]
        yield browser


@contextmanager
def line(url, buffer=None):
    """An open TLS connection. ``buffer`` keeps what it takes unread small."""
    url = httpx.URL(url)
    with socket.socket() as plain:
        plain.settimeout(5)
        if buffer:
            plain.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, buffer)
        plain.connect((url.host, url.port))
        with ssl._create_unverified_context().wrap_socket(plain) as secured:
            yield secured


def head(url, request, **headers):
    """The first lines of a request."""
    lines = [f"{request} HTTP/1.1", f"Host: {httpx.URL(url).netloc.decode()}"]
    lines += [f"{name.replace('_', '-')}: {value}" for name, value in headers.items()]
    return ("\r\n".join(lines) + "\r\n\r\n").encode()


def half_sent(url):
    """A sign-in whose body never comes."""
    return head(url, "POST /api/v1/auth/device", Content_Type="application/json", Content_Length=9)


def ended(line):
    """Whether the other side hangs up, after what was still on its way."""
    try:
        while line.recv(65536):
            pass
    except TimeoutError:
        return False
    except OSError:
        pass
    return True


def phones(app):
    """The open connections at the door, and every request that is running."""
    state = app.state.workspace.phone.server.server_state
    return [one for one in state.connections if one.scheme == "https"], state.tasks


def reserve(browser, size):
    """The address and the headers for one upload of a phone."""
    wish = {"title": "Synthetic analyst", "posting": "Model data."}
    job = browser.post("/api/v1/jobs", json=wish).raise_for_status().json()
    grant = {"owner_type": "job", "owner_id": job["id"], "name": "paper.pdf", "size": size}
    grant = browser.post("/api/v1/files/uploads", json=grant).raise_for_status().json()
    return httpx.URL(grant["url"]).path, grant["headers"]


def reached(url):
    """Whether anything answers at ``url``."""
    try:
        with through(url) as browser:
            return browser.get("/health").status_code == 200
    except httpx.TransportError:
        return False


def test_one_press_opens_chai_and_a_code_signs_the_phone_in(app, computer):
    before = computer.get("/phone").json()
    (network,) = before["networks"]
    assert before["on"] is False and network["url"] is None
    assert not app.state.workspace.phone.file.exists()

    (network,) = choose(computer, network["network"])["networks"]
    assert network["confirmed"] and network["interface"] is None and network["problem"] is None
    with sign_in(computer, network["url"]) as browser:
        (cookie,) = browser.cookies.jar
        assert cookie.secure
        assert browser.get("/api/v1/jobs").status_code == 200
        wish = {"title": "Synthetic analyst", "posting": "Model data."}
        assert browser.post("/api/v1/jobs", json=wish).status_code == 200
    assert app.state.workspace.phone.file.stat().st_mode & 0o777 == 0o600
    with pytest.raises(httpx.TransportError):
        httpx.get(network["url"].replace("https", "http") + "/health", trust_env=False)


@pytest.mark.parametrize(
    ("path", "headers", "answer"),
    [
        ("/", {}, 200),
        ("/health", {}, 200),
        ("/", {"Host": "chai.example.org"}, (421, "host")),
        ("/health", {"Host": "127.0.0.1"}, (421, "host")),
        ("/api/v1/jobs", {"Origin": "https://example.org"}, (403, "csrf")),
        ("/api/v1/jobs", {"Authorization": "KEY"}, (403, "at_computer")),
        ("/api/v1/backup", {"X-Operational-Token": "TICKET"}, (403, "at_computer")),
        ("/mcp", {}, (403, "at_computer")),
        ("/mcp/", {"Authorization": "KEY"}, (403, "at_computer")),
        ("/api/openapi.json", {}, (403, "at_computer")),
        ("/api/docs", {}, (403, "at_computer")),
        ("/redoc", {}, (403, "at_computer")),
        ("/start/synthetic", {}, (403, "at_computer")),
        ("/api/v1/auth/demo", {}, (403, "at_computer")),
        ("/api/v1/phone", {}, (403, "at_computer")),
    ],
)
def test_the_door_serves_the_page_and_nothing_else(
    app, computer, owner_token, path, headers, answer
):
    url = choose(computer, HOME)["networks"][0]["url"]
    real = {
        "KEY": owner_token["headers"]["Authorization"],
        "TICKET": app.state.auth.operation_ticket("backup"),
    }
    headers = {name: real.get(value, value) for name, value in headers.items()}
    with sign_in(computer, url) as browser:
        got = browser.get(path, headers={"Origin": url} | headers)
    if answer == 200:
        assert got.status_code == 200
    else:
        assert (got.status_code, got.json()["error"]["code"]) == answer


def test_the_password_does_not_work_at_the_door(computer):
    url = choose(computer, HOME)["networks"][0]["url"]
    assert computer.get("/auth/session").json()["code_only"] is False
    with through(url) as browser:
        assert browser.get("/api/v1/auth/session").json()["code_only"] is True
        for path in ("login", "login/", "setup"):
            refused = browser.post(f"/api/v1/auth/{path}", json={"password": PASSWORD})
            assert refused.json()["error"]["code"] == "at_computer"


def test_a_sign_in_with_the_password_counts_for_nothing_at_the_door(app, computer):
    url = choose(computer, HOME)["networks"][0]["url"]
    owner = {"Cookie": f"{app.state.auth.cookie}={computer.cookies[app.state.auth.cookie]}"}
    owner |= {"X-CSRF-Token": computer.headers["X-CSRF-Token"], "Origin": url}
    with through(url, headers=owner) as browser:
        assert browser.get("/api/v1/auth/session").json()["authenticated"] is False
        for path in ("jobs", "backup", "tokens", "devices"):
            assert browser.get(f"/api/v1/{path}").status_code == 401
        key = {"name": "Synthetic", "kind": "owner"}
        assert browser.post("/api/v1/tokens", json=key).status_code == 401
    assert computer.get("/tokens").json()["items"] == []


def test_a_second_host_line_is_refused():
    headers = [(b"host", b"192.168.50.20:24240"), (b"host", b"chai.example.org")]
    scope = {"type": "http", "path": "/", "headers": headers, "server": ("192.168.50.20", 24240)}
    with pytest.raises(DomainError) as refused:
        phone.check(Request(scope | {"client": ("192.168.50.77", 5000)}))
    assert refused.value.status == 421


def test_the_door_believes_no_forwarded_sender_and_opens_no_websocket(computer, monkeypatch):
    opened = []
    monkeypatch.setitem(uvicorn.config.WS_PROTOCOLS, "auto", lambda **_: opened.append(1))
    url = choose(computer, HOME)["networks"][0]["url"]
    upgrade = {"Connection": "Upgrade", "Upgrade": "websocket"}
    with through(url) as browser:
        for headers in ({"X-Forwarded-For": "203.0.113.9"}, upgrade):
            assert browser.get("/health", headers=headers).status_code == 200
    assert not opened


def test_a_sender_from_the_internet_is_refused(computer, monkeypatch):
    url = choose(computer, HOME)["networks"][0]["url"]
    monkeypatch.setattr(phone, "PRIVATE", [ip_network("192.168.0.0/16")])
    with through(url) as browser:
        assert browser.get("/").status_code == 403


def test_the_door_follows_the_confirmed_networks_by_itself(app, computer, here):
    url = choose(computer, HOME)["networks"][0]["url"]
    writes = "SELECT (SELECT count(*) FROM events),(SELECT max(updated_at) FROM settings)"
    before = app.state.workspace.db.one(writes)
    # The same addresses behind another router are another network.
    here[:] = [(CAFE, "127.0.0.1", LOOPBACK)]
    until(lambda: not reached(url))
    state = computer.get("/phone").json()
    assert state["on"] and not state["networks"][0]["confirmed"]
    # No network at all, then the Wi-Fi comes back.
    here.clear()
    assert computer.get("/phone").json() == {"on": True, "problem": None, "networks": []}
    here[:] = [(HOME, "127.0.0.1", LOOPBACK)]
    until(lambda: reached(url))
    assert app.state.workspace.db.one(writes) == before

    here[:] = [(CAFE, "127.0.0.1", LOOPBACK)]
    until(lambda: not reached(url))
    assert choose(computer, CAFE)["networks"][0]["url"]
    here.clear()
    until(lambda: not reached(url))
    here[:] = [(HOME, "127.0.0.1", LOOPBACK)]
    until(lambda: reached(url))


@pytest.mark.skipif(sys.platform != "linux", reason="Linux refuses the packet itself")
def test_the_door_answers_only_at_the_card_of_the_confirmed_network(app, computer, here):
    others = [name for _, name in socket.if_nameindex() if name != LOOPBACK]
    if not others:
        pytest.skip("this computer has only one card")
    here[:] = [(HOME, "127.0.0.1", others[0])]
    url = choose(computer, HOME)["networks"][0]["url"]
    # These packets come in by the loopback card.
    assert url and not reached(url)
    # Two cards in one network: a packet for either address can come in by both.
    here[:] = [(HOME, "127.0.0.1", others[0]), (HOME, "127.0.0.2", LOOPBACK)]
    until(lambda: reached(url))
    assert len(app.state.workspace.phone.listeners) == 4
    here[:] = [(HOME, "127.0.0.1", others[0]), (CAFE, "127.0.0.2", LOOPBACK)]
    until(lambda: not reached(url))


def test_a_card_that_comes_back_opens_the_door_again(app, computer, monkeypatch):
    url = choose(computer, HOME)["networks"][0]["url"]
    door = app.state.workspace.phone
    (before,) = door.listeners.values()
    with line(url) as open_line:
        # The system gives a card that comes back another number.
        monkeypatch.setattr(before[1], "number", before[1].number + 1000)
        until(lambda: list(door.listeners.values()) not in ([], [before]))
        assert ended(open_line)
    assert reached(url) and computer.get("/phone").json()["networks"][0]["url"] == url


def test_a_system_that_refuses_the_card_keeps_the_door_closed(computer, here, caplog):
    here[:] = [(HOME, "127.0.0.1", "missing0")]
    (network,) = choose(computer, HOME)["networks"]
    assert network["url"] is None and network["problem"]
    assert "Could not open chai for phones" in caplog.text and "127.0.0.1" not in caplog.text


def test_a_press_confirms_only_the_network_the_person_saw(computer, here):
    here[:] = [(CAFE, "127.0.0.1", LOOPBACK)]
    refused = computer.patch("/phone", json={"network": HOME})
    assert (refused.status_code, refused.json()["error"]["code"]) == (409, "conflict")
    assert computer.get("/phone").json()["on"] is False


def test_only_the_browser_at_the_computer_has_the_switch(app, computer, token):
    url = choose(computer, HOME)["networks"][0]["url"]
    key = token(kind="owner")["headers"]
    with httpx.Client(base_url=computer.base_url, trust_env=False) as script:
        for answer in (
            script.get("/phone", headers=key),
            script.patch("/phone", json={"network": None}, headers=key),
            computer.patch("/phone", json={"network": None}, headers=key),
            computer.patch("/phone", json={"network": None}, headers={"X-Forwarded-For": "::1"}),
        ):
            assert answer.status_code == 403
    with sign_in(computer, url) as browser:
        answer = browser.patch("/api/v1/phone", json={"network": None})
        assert answer.json()["error"]["code"] == "at_computer"
    assert reached(url)


def test_switching_off_cuts_every_connection_and_forgets_every_network(app, computer):
    url = choose(computer, HOME)["networks"][0]["url"]
    with sign_in(computer, url) as browser:
        size = 8 * 1024**2
        path, headers = reserve(browser, size)
        stored = browser.put(path, content=bytes(size), headers=headers).raise_for_status().json()
        path, headers = reserve(browser, 30)
        cookie = "; ".join(f"{one.name}={one.value}" for one in browser.cookies.jar)
    with line(url) as idle, line(url, 4096) as reader, line(url) as sender:
        idle.sendall(head(url, "GET /health"))
        assert idle.recv(9) == b"HTTP/1.1 "
        reader.sendall(head(url, f"GET /api/v1/files/{stored['id']}/content", Cookie=cookie))
        assert reader.recv(9) == b"HTTP/1.1 "
        sender.sendall(head(url, f"PUT {path}", Content_Length=30, **headers) + b"half of it")
        open_lines, running = phones(app)
        until(lambda: len(running) == 2)
        state = choose(computer, None)
        assert state["on"] is False and not state["networks"][0]["confirmed"]
        # At once: the reader still takes nothing and the sender has not hung up.
        until(lambda: not phones(app)[0] and not running, seconds=2)
        assert len(open_lines) >= 3 and ended(idle) and ended(sender)
        with pytest.raises(ConnectionResetError):
            while reader.recv(65536):
                pass
    assert not reached(url)
    assert computer.get("/auth/session").json()["authenticated"]


@pytest.mark.skipif(sys.platform != "linux", reason="a Mac has only one loopback address")
@pytest.mark.parametrize("end", ["switch", "stop"])
@pytest.mark.parametrize("fault", ["socket", "step"])
def test_a_fault_while_closing_keeps_nothing_open(app, computer, here, monkeypatch, fault, end):
    def refuse(*_):
        """What macOS says for a connection that the phone has ended."""
        raise OSError(errno.EINVAL, "Invalid argument")

    here.append((HOME, "127.0.0.2", LOOPBACK))
    urls = [one["url"] for one in choose(computer, HOME)["networks"]]
    door = app.state.workspace.phone
    with line(urls[0]) as first, line(urls[1]) as second:
        for _, entrance in door.listeners.values():
            entrance.taken.insert(0, SimpleNamespace(fileno=lambda: 1, setsockopt=refuse))
        if fault == "step":
            monkeypatch.setattr(phone.Entrance, "drop", refuse)
        if end == "switch":
            choose(computer, None)
        else:
            asyncio.run_coroutine_threadsafe(door.stop(), door.loop).result(timeout=5)
        for one in (first, second):
            # With a reset, unless that step is the one that fails.
            with pytest.raises(ConnectionResetError) if fault == "socket" else nullcontext():
                assert one.recv(1) == b""
    assert not door.listeners and not any(reached(url) for url in urls)


def test_a_restart_opens_the_same_networks_with_the_same_certificate(
    app, here, owner_session, monkeypatch
):
    left = []

    def seal(db):
        """The end of the service, which still sees what is open."""
        left.append(dict(door.listeners))
        seal_continuity(db)

    monkeypatch.setattr("chai.web.app.seal_continuity", seal)
    with running(app, owner_session) as computer:
        url = choose(computer, HOME)["networks"][0]["url"]
        door = app.state.workspace.phone
        kept = door.file.read_bytes()
    # The door closes before the workspace does.
    assert left == [{}] and not reached(url)
    again = create_app(app.state.workspace.db.path, start_worker=False)
    with running(again, owner_session) as computer:
        until(lambda: computer.get("/phone").json()["networks"][0]["url"])
        assert again.state.workspace.phone.file.read_bytes() == kept


def test_a_restore_closes_the_door_and_a_backup_names_no_network(app, computer, monkeypatch):
    monkeypatch.setattr(phone, "LOOK_SECONDS", 60)
    url = choose(computer, HOME)["networks"][0]["url"]
    with sign_in(computer, url) as browser:
        backup = computer.get("/backup").content
        assert HOME.encode() not in backup and b"PRIVATE KEY" not in backup
        computer.post("/backup/restore", content=backup).raise_for_status()
        with pytest.raises(httpx.TransportError):
            browser.get("/health")
    assert phone.confirmed(app.state.workspace) == []


def test_a_copy_without_its_marker_opens_nothing(app):
    workspace = app.state.workspace
    workspace.set_settings("phone", {"networks": [HOME]})
    workspace.set_settings("continuity", {"digest": "synthetic"})
    open_continuity(workspace.db)
    assert phone.confirmed(workspace) == []


def test_a_door_that_cannot_open_leaves_chai_alone_and_tries_again(computer, monkeypatch, caplog):
    def full(path):
        """A disk without room for the certificate."""
        raise OSError(errno.ENOSPC, "No space left on device")

    with monkeypatch.context() as patch:
        patch.setattr(phone, "certificate", full)
        (network,) = choose(computer, HOME)["networks"]
        assert network["confirmed"] and network["url"] is None
        assert network["problem"] == "Chai could not open this address. It tries again."
        computer.get("/phone").raise_for_status()
        assert caplog.text.count("No space left") == 1
        assert computer.get("/jobs").status_code == 200
    until(lambda: computer.get("/phone").json()["networks"][0]["url"])


def test_networks_that_cannot_be_read_close_the_door(computer, monkeypatch, caplog):
    url = choose(computer, HOME)["networks"][0]["url"]

    def unreadable():
        """A system that does not tell its addresses."""
        raise OSError

    with monkeypatch.context() as patch:
        patch.setattr(phone, "networks", unreadable)
        until(lambda: not reached(url))
        assert computer.get("/jobs").status_code == 200
    until(lambda: reached(url))

    def broken():
        """A fault nobody expects."""
        raise RuntimeError

    with monkeypatch.context() as patch:
        patch.setattr(phone, "networks", broken)
        until(lambda: not reached(url))
        state = computer.get("/phone").json()
        assert state["on"] and state["problem"] and state["networks"] == []
        assert caplog.text.count("(RuntimeError)") == 1
    until(lambda: reached(url))
    with monkeypatch.context() as patch:
        patch.setattr(phone, "certificate", lambda path: broken())
        choose(computer, None)
        assert choose(computer, HOME)["networks"][0]["problem"]
    until(lambda: computer.get("/phone").json()["networks"][0]["url"])


def test_a_stop_while_the_door_opens_leaves_nothing_open(app, computer, monkeypatch):
    door = app.state.workspace.phone
    opened, serve = [], asyncio.base_events.Server._start_serving

    def stop_now(listener):
        """The stop comes when the listener has just begun to answer."""
        serve(listener)
        opened.append(listener)
        door.watch.cancel()

    monkeypatch.setattr(asyncio.base_events.Server, "_start_serving", stop_now)
    with app.state.workspace.db.transaction() as conn:
        value = phone.encode({"networks": [HOME]})
        conn.execute(phone.SET_SETTING, ("phone", value, phone.now()))
    until(door.watch.done)
    assert opened and not door.listeners
    assert not any(listener.is_serving() for listener in opened)


def test_the_door_opens_nothing_after_its_end(app, computer):
    door = app.state.workspace.phone
    asyncio.run_coroutine_threadsafe(door.stop(), door.loop).result(timeout=5)
    assert choose(computer, HOME)["networks"][0]["url"] is None


def test_the_log_of_requests_goes_on_and_names_no_phone(app, here, owner_session, caplog):
    with running(app, owner_session) as computer:
        log = logging.getLogger("uvicorn.access")
        log.addHandler(caplog.handler)
        log.setLevel(logging.INFO)
        url = choose(computer, HOME)["networks"][0]["url"]
        assert reached(url)
        computer.get("/jobs").raise_for_status()
        log.removeHandler(caplog.handler)
    asked = [record.getMessage() for record in caplog.records if record.name == "uvicorn.access"]
    assert "/jobs" in asked[-1] and not any("/health" in one for one in asked)


def test_slow_strangers_do_not_take_the_computers_place(app, computer):
    url = choose(computer, HOME)["networks"][0]["url"]
    app.state.device_guard.per_client = 1000
    with ExitStack() as held:
        for _ in range(30):
            held.enter_context(line(url)).sendall(half_sent(url))
        # A stop and an update count them like every other request.
        until(lambda: len(phones(app)[1]) == 30)
        assert computer.get("/jobs", timeout=5).status_code == 200


def test_who_sends_or_takes_nearly_nothing_is_cut_off(app, computer, monkeypatch):
    url = choose(computer, HOME)["networks"][0]["url"]
    with sign_in(computer, url) as browser:
        size = 8 * 1024**2
        path, headers = reserve(browser, size)
        stored = browser.put(path, content=bytes(size), headers=headers).raise_for_status().json()
        cookie = "; ".join(f"{one.name}={one.value}" for one in browser.cookies.jar)
    monkeypatch.setattr(phone, "PATIENCE", 0.5)
    app.state.device_guard.per_client = 1000
    choose(computer, None)
    url = choose(computer, HOME)["networks"][0]["url"]
    with ExitStack() as held:
        address = (httpx.URL(url).host, httpx.URL(url).port)
        silent = held.enter_context(socket.create_connection(address, timeout=3))
        secured, begun = held.enter_context(line(url)), held.enter_context(line(url))
        begun.sendall(b"GET /health HTTP/1.1\r\n")
        reader = held.enter_context(line(url, 4096))
        reader.sendall(head(url, f"GET /api/v1/files/{stored['id']}/content", Cookie=cookie))
        for _ in range(14):
            held.enter_context(line(url)).sendall(half_sent(url))
        # Who sends nothing leaves the places long before who takes nothing.
        until(lambda: len(phones(app)[1]) <= 1, seconds=2.5)
        assert ended(silent) and ended(secured) and ended(begun)
        # They still hold their ends, and no place, no request and no connection is left.
        until(lambda: not phones(app)[0] and not phones(app)[1], seconds=5)
        assert reached(url)


def test_a_slow_upload_and_a_long_answer_are_not_cut_off(app, computer, monkeypatch):
    monkeypatch.setattr(phone, "PATIENCE", 0.3)
    url = choose(computer, HOME)["networks"][0]["url"]
    documents = app.state.workspace.documents
    files = documents.list_files

    def slowly(**query):
        """Work that takes chai longer than it waits for a phone."""
        time.sleep(1)
        return files(**query)

    def pieces():
        """A paper over a slow Wi-Fi."""
        for _ in range(6):
            yield bytes(30_000)
            time.sleep(0.2)

    with sign_in(computer, url) as browser:
        path, headers = reserve(browser, 180_000)
        headers |= {"Content-Length": "180000"}
        assert browser.put(path, content=pieces(), headers=headers).status_code < 300
        monkeypatch.setattr(documents, "list_files", slowly)
        assert browser.get("/api/v1/files").status_code == 200


def test_a_big_file_over_a_slow_wifi_comes_through_whole(app, computer, monkeypatch):
    monkeypatch.setattr(phone, "PATIENCE", 0.3)
    url = choose(computer, HOME)["networks"][0]["url"]
    size = 1_500_000
    with sign_in(computer, url) as browser:
        path, headers = reserve(browser, size)
        stored = browser.put(path, content=bytes(size), headers=headers).raise_for_status().json()
        cookie = "; ".join(f"{one.name}={one.value}" for one in browser.cookies.jar)
    for _, entrance in app.state.workspace.phone.listeners.values():
        # Otherwise the system itself takes most of the file at once.
        entrance.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
    with line(url, 4096) as reader:
        reader.sendall(head(url, f"GET /api/v1/files/{stored['id']}/content", Cookie=cookie))
        taken, began = 0, time.monotonic()
        # As 18 kB a second with the real patience.
        while taken < size and (piece := reader.recv(12_000)):
            taken += len(piece)
            time.sleep(max(0, began + taken / 600_000 - time.monotonic()))
    assert taken >= size


def test_strangers_cannot_use_up_what_chai_may_open(computer):
    url = choose(computer, HOME)["networks"][0]["url"]
    address = (httpx.URL(url).host, httpx.URL(url).port)
    with ExitStack() as held:
        # None of them begins the TLS handshake.
        first, *_ = [
            held.enter_context(socket.create_connection(address, timeout=2)) for _ in range(64)
        ]
        assert ended(held.enter_context(socket.create_connection(address, timeout=2)))
        assert computer.get("/jobs").status_code == 200
        first.close()
        until(lambda: reached(url))


@pytest.mark.skipif(sys.platform != "linux", reason="a Mac has only one loopback address")
def test_a_code_comes_with_a_picture_for_each_open_address(computer, here, monkeypatch):
    drawn, make = [], segno.make
    monkeypatch.setattr(segno, "make", lambda text, **how: drawn.append(text) or make(text, **how))
    assert computer.post("/devices/code").json()["qr_codes"] == {}

    here.append(("127.0.0.2", "127.0.0.2", LOOPBACK))
    first, second = choose(computer, HOME)["networks"]
    assert second["interface"] == LOOPBACK and second["url"] is None
    made = computer.post("/devices/code").json()
    assert drawn == [f"{first['url']}/#code={made['code']}"]
    assert made["qr_codes"][first["url"]].startswith("data:image/svg+xml")
    urls = [one["url"] for one in choose(computer, second["network"])["networks"]]
    assert sorted(computer.post("/devices/code").json()["qr_codes"]) == urls


@pytest.mark.parametrize("reason", ["container", "CHAI_PUBLIC_URL", "CHAI_TRUSTED_PROXIES"])
def test_a_chai_that_cannot_have_the_door_says_why(app, here, owner_session, monkeypatch, reason):
    app.state.workspace.set_settings("phone", {"networks": [HOME]})
    if reason == "container":
        monkeypatch.setattr(phone, "in_container", lambda: True)
    else:
        monkeypatch.setenv(reason, "127.0.0.1")
    with running(app, owner_session) as computer:
        assert app.state.workspace.phone is None
        refused = computer.get("/phone")
    assert (refused.status_code, refused.json()["error"]["code"]) == (409, "phone")


def test_a_certificate_is_renewed_in_time_and_signs_nothing_else(tmp_path, monkeypatch):
    path = tmp_path / "phone.pem"
    phone.certificate(path)
    first = path.read_bytes()
    made = x509.load_pem_x509_certificate(first)
    assert not made.extensions.get_extension_for_class(x509.BasicConstraints).value.ca
    assert made.not_valid_after_utc - made.not_valid_before_utc < timedelta(days=825)

    class Later(datetime):
        """The clock ``days`` from now."""

        days = 760

        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + timedelta(days=cls.days)

    monkeypatch.setattr(phone, "datetime", Later)
    phone.certificate(path)
    assert path.read_bytes() == first
    Later.days = 780
    phone.certificate(path)
    assert path.read_bytes() != first
    # A key that others could read is replaced.
    second = path.read_bytes()
    path.chmod(0o644)
    phone.certificate(path)
    assert path.read_bytes() != second and path.stat().st_mode & 0o777 == 0o600


# --- How a network is recognized --------------------------------------------------------------

ROUTE = (
    "Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\tMTU\tWindow\tIRTT\n"
    "tun0\t00000000\t00000000\t0001\t0\t0\t50\t00000000\t0\t0\t0\n"
    "wlan0\t00000000\t0132A8C0\t0003\t0\t0\t600\t00000000\t0\t0\t0\n"
    "eth0\t00000000\t0100000A\t0003\t0\t0\t700\t00000000\t0\t0\t0\n"
    "wlan0\t0032A8C0\t00000000\t0001\t0\t0\t600\t00FFFFFF\t0\t0\t0\n"
)
ARP = (
    "IP address       HW type     Flags       HW address            Mask     Device\n"
    "192.168.50.1     0x1         0x2         02:00:5e:10:00:01     *        wlan0\n"
    "10.0.0.1         0x1         0x0         00:00:00:00:00:00     *        eth0\n"
)
NETSTAT = """Routing tables

Internet:
Destination        Gateway            Flags               Netif Expire
default            link#20            UCSg                utun3
default            192.168.50.1       UGScIg                en0
default            10.0.0.1           UGScIg                en5
127                127.0.0.1          UCS                   lo0
"""
MAC_ARP = """? (192.168.50.1) at 2:0:5e:10:0:1 on en0 ifscope [ethernet]
? (10.0.0.1) at (incomplete) on en5 ifscope [ethernet]
"""


@pytest.mark.skipif(sys.byteorder != "little", reason="the table holds the computer's own order")
def test_linux_tells_the_router_of_each_interface(monkeypatch):
    tables = {"/proc/net/route": ROUTE, "/proc/net/arp": ARP}
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(Path, "read_text", lambda path: tables[str(path)])
    assert phone.routers() == {"wlan0": "02:00:5e:10:00:01", "eth0": None}


def test_a_mac_tells_the_router_of_each_interface(monkeypatch):
    answers = {"/usr/sbin/netstat": NETSTAT, "/usr/sbin/arp": MAC_ARP}
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(
        phone, "run", lambda command, **_: CompletedProcess(command, 0, answers[command[0]])
    )
    assert phone.routers() == {"en0": "2:0:5e:10:0:1", "en5": None}

    def slow(command, timeout, **_):
        """A program that gives no answer in time."""
        raise TimeoutExpired(command, timeout)

    monkeypatch.setattr(phone, "run", slow)
    assert phone.routers() == {}


def test_only_private_ipv4_networks_are_offered(monkeypatch):
    def adapter(name, *ips):
        """An interface with addresses, each with its prefix."""
        return SimpleNamespace(
            name=name,
            ips=[
                SimpleNamespace(ip=ip, network_prefix=size, is_IPv4=isinstance(ip, str))
                for ip, size in ips
            ],
        )

    monkeypatch.setattr(
        ifaddr,
        "get_adapters",
        lambda: [
            adapter("lo", ("127.0.0.1", 8)),
            adapter("tailscale0", ("100.101.102.103", 32)),
            adapter("wlan0", ("192.168.50.20", 24), (("fd00::1", 0, 0), 64)),
            adapter("wlan0:1", ("192.168.50.21", 24)),
            adapter("eth0", ("10.0.0.20", 24)),
            adapter("eth1", ("203.0.113.9", 24)),
            adapter("usb0", ("169.254.7.7", 16)),
            adapter("docker0", ("172.17.0.1", 16)),
        ],
    )
    monkeypatch.setattr(phone, "routers", lambda: {"wlan0": "02:00:5e:10:00:01", "eth0": None})
    monkeypatch.setattr(Path, "exists", lambda path: str(path) == "/sys/class/net/docker0/bridge")
    assert phone.networks() == [
        (HOME, "192.168.50.20", "wlan0"),
        (HOME, "192.168.50.21", "wlan0"),
        ("100.101.102.103", "100.101.102.103", "tailscale0"),
    ]
