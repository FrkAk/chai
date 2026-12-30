"""The installed chai command, an isolated workspace and a browser that records links."""

import os
import re
import signal
import socket
import sqlite3
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from fastapi.testclient import TestClient

from chai.cli import main, start
from chai.cli.client import Client, Failure
from chai.errors import DomainError
from chai.store.db import LOCK_NAME, Database
from chai.store.operations import locked_workspace
from chai.web import build
from chai.web.app import create_app
from chai.web.background import SetupLink


def address():
    """Choose a free loopback port for this test alone."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return f"http://127.0.0.1:{sock.getsockname()[1]}"


@pytest.fixture
def local(tmp_path, offline_python):
    """Run each command in its own session, with no inherited chai settings."""
    folder = tmp_path / "space here"
    folder.mkdir()
    (folder / "index.html").write_text("dashboard")
    browser = tmp_path / "browser"
    browser.write_text('#!/bin/sh\nprintf "%s\\n" "$@" >> links\n')
    browser.chmod(0o700)
    env = {
        "PYTHONPATH": offline_python,
        "PATH": os.environ["PATH"],
        "HOME": str(tmp_path),
        "CHAI_HOME": str(folder / "chai"),
        "CHAI_DATABASE": str(folder / "workspace.sqlite"),
        "CHAI_URL": address(),
        "CHAI_FRONTEND": str(folder),
        "BROWSER": str(browser),
        "CHAI_AI_HELPER": "off",
    }

    def run(*args, expected=0, **options):
        """Check the exit status and return the terminal output."""
        result = subprocess.run(
            [Path(sys.executable).with_name("chai"), *args],
            env=env | options,
            cwd=tmp_path,
            capture_output=True,
            check=False,
            text=True,
            timeout=45,
            start_new_session=True,
        )
        output = result.stdout + result.stderr
        assert result.returncode == expected, output
        return output

    try:
        yield run, env
    finally:
        if any(Path(env["CHAI_HOME"]).glob("*.sock")):
            run("stop")


def test_a_chai_at_another_address_is_named_with_the_way_to_stop_it(local):
    """After an update or without the usual CHAI_URL nobody has to guess the port."""
    run, env = local
    run()
    elsewhere, old = address(), env["CHAI_URL"]
    way_out = f"Another chai runs at {old}. Stop it with:\nCHAI_URL={old} uv run chai stop\n"
    assert way_out in run("status", CHAI_URL=elsewhere, expected=3)
    assert way_out in run("status", CHAI_URL=elsewhere, CHAI_TOKEN="chai_synthetic", expected=3)
    failure = run(CHAI_URL=elsewhere, expected=1)
    assert "Another chai is using" in failure and way_out in failure
    assert way_out in run("stop", CHAI_URL=elsewhere)
    assert "Chai stopped" in run("stop", CHAI_URL=old)
    assert "Another chai" not in run("stop", CHAI_URL=elsewhere)
    assert "Chai is running" in run(CHAI_URL=elsewhere)
    run("stop", CHAI_URL=elsewhere)


def test_default_workspace_is_private(local):
    """The first start creates a private folder for the database."""
    run, env = local
    del env["CHAI_DATABASE"]
    run()
    home = Path(env["CHAI_HOME"])
    assert home.stat().st_mode & 0o777 == 0o700
    assert (home / "chai.sqlite").is_file()


@pytest.mark.parametrize(
    ("fault", "reason"),
    [
        ("read_only", "Check its owner and permissions"),
        ("header", "not a chai workspace, or it is damaged"),
        ("layout", "is damaged. Move it"),
        ("settings", "is damaged. Move it"),
        ("folder", "Check its owner and permissions"),
        ("file", "Check its owner and permissions"),
    ],
)
def test_a_workspace_that_cannot_open_names_the_cause(
    local, tmp_path, owned_database, fault, reason
):
    """Both starts end with one plain sentence and leave the file as it was."""
    if os.geteuid() == 0:
        pytest.skip("root may open every file")
    run, env = local
    folder = tmp_path / "workspace"
    folder.mkdir()
    path = folder / "chai.sqlite"
    data = bytearray(owned_database.read_bytes())
    with closing(sqlite3.connect(owned_database)) as conn:
        [settings] = conn.execute(
            "SELECT rootpage FROM sqlite_master WHERE name='settings'"
        ).fetchone()
    page = 4096
    start, end = {
        "header": (0, 100),
        "layout": (100, page),
        "settings": ((settings - 1) * page, settings * page),
    }.get(fault, (0, 0))
    data[start:end] = bytes(end - start)
    path.write_bytes(data)
    if fault == "folder":
        folder.chmod(0o500)
    elif fault == "file":
        path.chmod(0)
    elif fault == "read_only":
        path.chmod(0o400)
    try:
        background = run("start", "--database", str(path), expected=1)
        foreground = subprocess.run(
            [sys.executable, "-P", "-m", "chai", "--port", "0", "--database", str(path)],
            env=env,
            capture_output=True,
            check=False,
            text=True,
            timeout=45,
        )
        if fault == "read_only":
            assert path.stat().st_mode & 0o777 == 0o400
            assert list(folder.iterdir()) == [path]
    finally:
        folder.chmod(0o700)
        path.chmod(0o600)
    assert foreground.returncode == 1
    for output in (background, foreground.stderr):
        assert reason in output
        assert "Traceback" not in output
    assert path.read_bytes() == data


def test_a_module_in_the_current_folder_is_not_loaded(local, tmp_path):
    """Where the command is typed decides nothing about the code that runs."""
    run, _ = local
    for name in ("asyncio", "json"):
        (tmp_path / f"{name}.py").write_text("open('planted', 'w').close()")
    run("start")
    run("stop")
    assert not (tmp_path / "planted").exists()


def test_explicit_database_wins(local, tmp_path):
    """Both spellings take the named workspace before CHAI_DATABASE."""
    run, _ = local
    old = tmp_path / "other.sqlite"
    old.write_text("unrelated synthetic file")
    for args in ([], ["start"]):
        chosen = tmp_path / f"chosen {len(args)}.sqlite"
        run(*args, "--database", str(chosen), CHAI_DATABASE=str(old))
        assert chosen.is_file() and old.read_text() == "unrelated synthetic file"
        run("stop")


def test_start_reopen_and_stop(local, tmp_path):
    """First-owner setup uses this start's code once. A restart needs only the password."""
    run, env = local
    url = env["CHAI_URL"]
    state = Path(env["CHAI_HOME"])
    first = run()
    assert build.served(env["CHAI_FRONTEND"])
    assert url in first and "uv run chai stop" in first
    assert state.stat().st_mode & 0o777 == 0o700
    status = run("status")
    assert "running since" in status and str(state) in status
    log = next(state.glob("*.log"))
    assert str(log) in status
    reopened = run("start")
    links = tmp_path / "links"
    opened, again = links.read_text().splitlines()
    assert opened != again
    assert url in reopened
    assert url + "/start/" not in first + reopened
    for link in (opened, again):
        assert re.fullmatch(r"[\w-]{22,}", link.removeprefix(url + "/start/"))
    with httpx.Client(base_url=url, trust_env=False, timeout=5) as client:
        assert client.get("/").text == "dashboard"
        assert client.get(again, headers={"Host": "other.example.org"}).status_code == 421
        for reply in (
            client.get(opened),
            client.get("/start/unknown"),
            client.head(again),
            client.get(again, headers={"Purpose": "prefetch"}),
            client.get(again, headers={"Sec-Purpose": "prefetch;prerender"}),
        ):
            assert reply.status_code == 303 and reply.headers["location"] == "/"
        redirect = client.get(again)
        assert redirect.status_code == 303
        assert redirect.headers["cache-control"] == "no-store"
        assert redirect.headers["referrer-policy"] == "no-referrer"
        code = redirect.headers["location"].removeprefix("/#setup?code=")
        assert re.fullmatch(r"[A-Z2-9]{4}-[A-Z2-9]{4}", code)
        assert client.get(again).headers["location"] == "/"
        run()
        unused = links.read_text().splitlines()[-1]
        body = {"password": "synthetic-password", "setup_code": code}
        assert client.post("/api/v1/auth/setup", json=body).status_code == 200
        assert client.get(unused).headers["location"] == "/"
        signed_in = run()
        assert links.read_text().splitlines()[-1] == url
        assert url + "/start/" not in signed_in
    assert "stopped" in run("stop")
    assert not list(state.glob("*.sock"))
    stopped = run("status", expected=3)
    assert "not running" in stopped and str(log) in stopped
    assert "Application shutdown complete" in log.read_text()
    run()
    assert links.read_text().splitlines()[-1] == url
    assert code not in first + status + links.read_text()
    assert code not in log.read_text() and body["password"] not in log.read_text()
    for link in (opened, again, unused):
        assert link.split("/")[-1] not in log.read_text()


def test_a_move_before_startup_leaves_the_folder_unlocked(tmp_path, monkeypatch):
    """The detached server must not recreate its home to take the lock."""
    folder = tmp_path / "home"
    folder.mkdir()
    monkeypatch.setattr("chai.home.background_home", (folder, folder.stat()))
    folder.rename(tmp_path / "moved")
    with (
        pytest.raises(DomainError, match="cannot find its folder"),
        locked_workspace(folder / "chai.sqlite"),
    ):
        pytest.fail("Locked a new folder")
    assert not folder.exists()


def test_a_move_after_locking_does_not_create_a_database(tmp_path, monkeypatch):
    """The lock follows the moved folder, so opening the database checks again."""
    folder = tmp_path / "home"
    folder.mkdir()
    monkeypatch.setattr("chai.home.background_home", (folder, folder.stat()))
    path = folder / "chai.sqlite"
    with locked_workspace(path):
        folder.rename(tmp_path / "moved")
        with pytest.raises(DomainError, match="cannot find its folder"):
            Database(path)
        assert not folder.exists()


@pytest.mark.parametrize("separate_database", [False, True])
def test_moved_home_keeps_the_server_until_the_owner_stops_it(local, tmp_path, separate_database):
    """Neither the CLI nor the service replaces a missing folder or writes to its old log."""
    run, env = local
    if not separate_database:
        del env["CHAI_DATABASE"]
    home = Path(env["CHAI_HOME"])
    moved = tmp_path / "moved"
    run()
    (home / "chai.pid").write_text(str(os.getpid()))
    url = env["CHAI_URL"] + "/health"
    assert "pid" not in httpx.get(url, trust_env=False, timeout=5).json()
    home.rename(moved)
    try:
        log = next(moved.glob("*.log"))
        before = log.read_bytes()
        pid = int(re.search(rb"Started server process \[(\d+)\]", before)[1])
        reply = httpx.get(url, trust_env=False, timeout=5)
        assert reply.status_code == 503
        assert reply.json()["status"] == "home_missing"
        assert reply.json()["pid"] == pid
        with patch.dict(os.environ, env):
            assert not start.is_background_chai(httpx.URL(address()), pid)
        assert reply.headers["cache-control"] == "no-store"
        assert str(home) not in reply.text
        forwarded = httpx.get(
            url, headers={"X-Forwarded-For": "192.0.2.1"}, trust_env=False, timeout=5
        )
        assert "pid" not in forwarded.json()
        for action in ("stop", "status", "start", "dashboard"):
            message = run(action, expected=3)
            assert "Chai is still running" in message and "moved or deleted" in message
            assert "uv run chai stop" in message
            assert message.endswith(f"If you cannot put it back, end chai with:\nkill {pid}\n")
            assert not home.exists()
        home.mkdir(mode=0o700)
        assert "Chai is still running" in run("status", expected=3)
        assert not list(home.iterdir())
        assert log.read_bytes() == before
    finally:
        if home.exists():
            home.rename(tmp_path / "replacement")
        moved.rename(home)
    recovered = httpx.get(url, trust_env=False, timeout=5)
    assert recovered.is_success and "pid" not in recovered.json()
    assert recovered.headers["cache-control"] == "no-cache"
    assert "running since" in run("status")
    assert "Chai stopped" in run("stop")


@pytest.mark.parametrize(
    ("peer", "settings"),
    [
        ("192.0.2.1", {}),
        ("127.0.0.1", {"CHAI_PUBLIC_URL": "https://chai.example.org"}),
        ("::1", {"CHAI_TRUSTED_PROXIES": "::1"}),
    ],
)
def test_missing_home_keeps_the_process_number_off_the_network(
    database_path, monkeypatch, peer, settings
):
    """A local Host header alone cannot identify a direct local request."""
    for key, value in settings.items():
        monkeypatch.setenv(key, value)
    app = create_app(database_path, start_worker=False)
    with (
        TestClient(app, base_url="http://127.0.0.1", client=(peer, 38500)) as client,
        monkeypatch.context() as patch_home,
    ):
        folder = database_path.parent
        patch_home.setattr("chai.home.background_home", (folder / "missing", folder.stat()))
        reply = client.get("/health")
        assert reply.status_code == 503 and reply.json()["status"] == "home_missing"
        assert "pid" not in reply.json()


@pytest.mark.parametrize("pid", [None, True, 0, 1, -1, 2**40, "1234", "self"])
def test_a_health_reply_cannot_suggest_stopping_an_unrelated_process(local, capsys, pid):
    """Even a chai-shaped reply must name this port's live background process."""
    _, env = local
    body = {
        "status": "home_missing",
        "version": "0.1.0",
        "worker": None,
        "backup": None,
        "demo": False,
        "pid": os.getpid() if pid == "self" else pid,
    }
    with (
        patch.dict(os.environ, env),
        patch.object(httpx.Client, "get", return_value=httpx.Response(503, json=body)),
    ):
        assert main(["stop"]) == 3
    message = capsys.readouterr().err
    assert "moved or deleted" in message and "kill" not in message


def test_suspended_setup_link_expires(monkeypatch):
    """Two minutes include time asleep, even when the monotonic clock stood still."""
    link = SetupLink()
    key = link.issue()
    later = time.time() + 3600
    monkeypatch.setattr(time, "time", lambda: later)
    assert not link.consume(key)


def test_setup_link_expiry_and_scope(database_path):
    """Only the background app redirects, and its route stays out of OpenAPI."""
    link = SetupLink()
    app = create_app(database_path, start_worker=False, setup_link=link)
    assert "/start/{key}" not in app.openapi()["paths"]
    before = time.monotonic()
    key = link.issue()
    assert before + 120 <= link.expires <= time.monotonic() + 120
    link.expires = before
    with TestClient(app, follow_redirects=False, base_url="http://127.0.0.1") as client:
        response = client.get(f"/start/{key}")
        assert response.status_code == 303 and response.headers["location"] == "/"
    foreground = create_app(database_path, start_worker=False)
    with TestClient(foreground, follow_redirects=False, base_url="http://127.0.0.1") as client:
        assert client.get(f"/start/{key}").status_code == 200


def test_terminal_hangup(local, tmp_path):
    """Hang up only the throwaway shell's process group once its prompt returns."""
    run, env = local
    shell = subprocess.run(
        ["/bin/sh", "-c", '"$1" && kill -HUP 0', "sh", Path(sys.executable).with_name("chai")],
        env=env,
        cwd=tmp_path,
        timeout=45,
        start_new_session=True,
        check=False,
    )
    assert shell.returncode == -signal.SIGHUP
    assert "running since" in run("status")
    assert httpx.get(env["CHAI_URL"] + "/health", trust_env=False, timeout=5).is_success


@pytest.mark.parametrize("explicit", [False, True])
def test_foreground_is_only_opened(local, tmp_path, explicit):
    """Stop has no authority over an independent foreground server on this port."""
    run, env = local
    del env["CHAI_DATABASE"]
    home = Path(env["CHAI_HOME"])
    database = home / "nested" / "workspace.sqlite" if explicit else home / "chai.sqlite"
    options = ["--database", database] if explicit else []
    with subprocess.Popen(
        [Path(sys.executable).with_name("chai"), "dashboard", *options],
        env=env,
        cwd=tmp_path,
        umask=0o022,
    ) as foreground:
        try:
            deadline = time.monotonic() + 30
            while True:
                assert foreground.poll() is None and time.monotonic() < deadline
                try:
                    if httpx.get(
                        env["CHAI_URL"] + "/health", trust_env=False, timeout=2
                    ).is_success:
                        break
                except httpx.TransportError:
                    time.sleep(0.1)
            assert database.is_file()
            assert home.stat().st_mode & 0o777 == 0o700
            assert "chai stop" not in run()
            assert (tmp_path / "links").read_text().strip() == env["CHAI_URL"]
            assert "Ctrl+C" in run("stop")
            assert foreground.poll() is None
        finally:
            foreground.terminate()
            foreground.wait(timeout=15)


def test_killed_and_stale_pid(local):
    """A dead service leaves no authority to signal an unrelated living process."""
    run, env = local
    run()
    state = Path(env["CHAI_HOME"])
    log = next(state.glob("*.log"))
    pid = int(re.search(r"Started server process \[(\d+)\]", log.read_text())[1])
    os.kill(pid, signal.SIGKILL)
    deadline = time.monotonic() + 5
    while True:
        try:
            with socket.create_connection(
                ("127.0.0.1", int(env["CHAI_URL"].split(":")[-1])), timeout=1
            ):
                assert time.monotonic() < deadline
                time.sleep(0.05)
        except ConnectionRefusedError:
            break
    with subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)"]) as other:
        try:
            (state / "chai.pid").write_text(str(other.pid))
            assert "not running" in run("stop")
            assert other.poll() is None
        finally:
            other.terminate()
            other.wait(timeout=5)
    run()


def test_unavailable_dashboard_or_remote(local, tmp_path):
    """Reject unavailable builds and off-machine addresses before opening a workspace."""
    run, env = local
    assert "npm --prefix frontend run build" in run(expected=2, CHAI_FRONTEND=str(tmp_path))
    for command in ("start", "stop"):
        assert "this machine" in run(command, expected=2, CHAI_URL="https://chai.example.org")
    assert not Path(env["CHAI_DATABASE"]).exists()


def test_port_in_use(local, local_server, tmp_path):
    """A generic JSON health check is insufficient to identify chai."""
    run, env = local
    local_server.bodies["/health"] = b'{"status":"ok"}'
    url = f"http://127.0.0.1:{local_server.server_port}"
    assert "port" in run(CHAI_URL=url, expected=3)
    assert "port" in run("stop", CHAI_URL=url, expected=3)
    assert not (tmp_path / "links").exists()
    assert not Path(env["CHAI_DATABASE"]).exists()


def test_busy_start(local):
    """A second start cannot tell who reserved the port until health answers."""
    run, env = local
    port = int(env["CHAI_URL"].split(":")[-1])
    with socket.create_server(("127.0.0.1", port)):
        output = run(expected=3)
    assert "Chai may still be starting" in output and "try again in a moment" in output


def test_a_start_that_waited_for_another_opens_it(local, tmp_path, monkeypatch, capsys):
    """Of two starts at once, the second finds chai running when the dashboard is built."""
    run, env = local
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(start, "prepare", lambda: bool(run()))
    assert main([]) == 0
    assert "Chai is running" in capsys.readouterr().out


def test_stop_during_database_open(local, capsys):
    """The port is reserved before the workspace can open and accept a stop request."""
    run, env = local
    assert "not running" in run("stop")
    database = env["CHAI_DATABASE"]
    with ThreadPoolExecutor(max_workers=1) as pool:
        with closing(sqlite3.connect(database)) as connection:
            connection.execute("BEGIN EXCLUSIVE")
            launching = pool.submit(run)
            deadline = time.monotonic() + 30
            while not Path(database).with_name(LOCK_NAME).exists():
                assert not launching.done() and time.monotonic() < deadline
                time.sleep(0.05)
            with patch.dict(os.environ, env):
                assert main(["stop"]) == 3
        assert "may still be starting" in capsys.readouterr().err
        assert "running" in launching.result(timeout=30)
    assert "stopped" in run("stop")


def test_slow_upgrade_keeps_running(local, monkeypatch):
    """Reach the launcher's deadline while the child is still starting."""
    _, env = local
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    with (
        Client() as client,
        patch.object(start, "time") as clock,
        patch.object(start.subprocess, "Popen") as spawn,
    ):
        clock.monotonic.side_effect = [0, 31]
        spawn.return_value.poll.return_value = None
        with pytest.raises(Failure) as failure:
            start.launch(client, start.control_path(client.address), env["CHAI_DATABASE"])
    spawn.return_value.terminate.assert_not_called()
    assert "uv run chai status" in str(failure.value) and ".log" in str(failure.value)


def test_status_skips_shared_folder(local, tmp_path):
    """An unusable socket directory does not hide a healthy server."""
    run, _ = local
    run()
    shared = tmp_path / "shared"
    shared.mkdir()
    shared.chmod(0o755)
    assert "running" in run("status", CHAI_HOME=str(shared))


def test_start_names_a_version_mismatch(local, local_server):
    """An update needs a restart even when chai answers."""
    run, _ = local
    local_server.bodies["/health"] = (
        b'{"version":"0.2.0","status":"ok","worker":{},"backup":{},"demo":false}'
    )
    output = run(CHAI_URL=f"http://127.0.0.1:{local_server.server_port}")
    assert "0.2.0" in output and "uv run chai stop" in output and "uv run chai start" in output


def test_locked_workspace(local):
    """A second address cannot serve this workspace or another in the same folder."""
    run, env = local
    run()
    failure = run(CHAI_URL=address(), CHAI_PASSWORD="synthetic-password", expected=1)
    assert "Another chai is using" in failure
    other = Path(env["CHAI_DATABASE"]).with_suffix(".db")
    failure = run("start", "--database", str(other), CHAI_URL=address(), expected=1)
    assert "own folder" in failure and not other.exists()
    session = httpx.get(env["CHAI_URL"] + "/api/v1/auth/session", trust_env=False, timeout=5)
    assert not session.json()["configured"]


# Runs a server whose collector waits two seconds before it commits an invented job.
SLOW_SAVE = """
import contextlib, pathlib, runpy, sys, threading, time
from chai.jobs.discovery import DiscoveryService
from chai.store.db import Database

begin = Database.transaction

@contextlib.contextmanager
def transaction(db):
    with begin(db) as conn:
        yield conn
        saving = pathlib.Path("saving")
        if threading.current_thread().name == "chai-collect" and not saving.exists():
            saving.touch()
            time.sleep(2)

def claim_task(service, owner, kind):
    if not pathlib.Path("saving").exists():
        service.workspace.ingest_job({"title": "Synthetic role", "posting": "Example."})

Database.transaction, DiscoveryService.claim_task = transaction, claim_task
runpy.run_module(sys.argv.pop(1), run_name="__main__")
"""


@pytest.mark.parametrize(
    ("module", "interrupts"),
    [("chai.web.background", 1), ("chai.web.background", 2), ("chai", 2), ("chai", 4)],
)
def test_the_folder_stays_locked_until_the_last_write_ends(
    tmp_path, module, interrupts, offline_python
):
    """However often a person interrupts it, chai keeps the folder while a job is saved."""
    database, port = tmp_path / "chai.sqlite", address().split(":")[-1]
    env = {"PATH": os.environ["PATH"], "CHAI_HOME": str(tmp_path), "CHAI_AI_HELPER": "off"}
    env["PYTHONPATH"] = offline_python

    def saved():
        """Count what is committed."""
        with closing(sqlite3.connect(database)) as conn:
            return conn.execute("SELECT count(*) FROM jobs").fetchone()[0]

    with socket.create_server(("127.0.0.1", 0)) as listener:
        fd = str(listener.fileno())
        options = {
            "chai": ["--port", port, "--database", str(database)],
            "chai.web.background": [str(tmp_path / "chai.sock"), fd, str(database)],
        }[module]
        server = subprocess.Popen(
            [sys.executable, "-c", SLOW_SAVE, module, *options],
            cwd=tmp_path,
            env=env,
            pass_fds=(int(fd),),
            stderr=subprocess.DEVNULL,
        )
    with server:
        deadline = time.monotonic() + 30
        while not (tmp_path / "saving").exists():
            assert server.poll() is None and time.monotonic() < deadline
            time.sleep(0.01)
        for _ in range(interrupts):
            server.send_signal(signal.SIGINT)
            time.sleep(0.05)
        assert saved() == 0
        while time.monotonic() < deadline:
            try:
                with locked_workspace(database):
                    found = saved()
                    server.wait(timeout=20)
                    assert saved() == found
                    break
            except DomainError:
                time.sleep(0.01)
        # Only a person who keeps interrupting can end the process before it saves.
        assert found or interrupts > 2


def test_start_failure(local):
    """The last log lines explain a failed workspace open or startup."""
    run, env = local
    Path(env["CHAI_DATABASE"]).mkdir()
    failure = run(expected=1)
    assert "workspace" in failure and ".log" in failure and "ERROR" in failure


def test_shared_folder_is_refused(local):
    """A shared folder is never repurposed as a private control directory."""
    run, env = local
    folder = Path(env["CHAI_HOME"])
    folder.mkdir()
    folder.chmod(0o755)
    assert "0700" in run(expected=2)
    assert not list(folder.iterdir()) and folder.stat().st_mode & 0o777 == 0o755
    # A person hears it before the build, which can take minutes.
    with patch.dict(os.environ, env), patch.object(start, "prepare") as prepare:
        assert main([]) == 2
    prepare.assert_not_called()


def test_crash_and_log_rotation(local):
    """An early failure shows the reason even when this start rotates the log."""
    run, env = local
    state = Path(env["CHAI_HOME"])
    state.mkdir(mode=0o700)
    log = state / f"v4-{env['CHAI_URL'].split(':')[-1]}.log"
    log.write_text("x" * 999_999)
    failure = run(expected=1, CHAI_PUBLIC_URL="http://[")
    assert "Invalid IPv6 URL" in failure and log.read_text().strip() in failure
    assert log.stat().st_size < 1_000_000 and log.with_suffix(".log.1").exists()


@pytest.mark.skipif(sys.platform != "linux", reason="Linux desktop display detection")
def test_no_display(local):
    """Without a display, offer the link directly instead of starting a desktop opener."""
    run, env = local
    output = run(BROWSER="")
    assert "No display" in output and env["CHAI_URL"] + "/start/" in output
    assert "uv run chai" in output and "two minutes" in output


def test_no_browser(local):
    """A failed browser still leaves chai available and a usable first-owner link."""
    run, env = local
    output = run(BROWSER="/missing/browser")
    assert "browser" in output and "uv run chai again" in output and "two minutes" in output
    link = next(line for line in output.splitlines() if line.startswith(env["CHAI_URL"]))
    assert link.startswith(env["CHAI_URL"] + "/start/")
    redirect = httpx.get(link, trust_env=False, timeout=5)
    assert redirect.status_code == 303 and redirect.headers["location"].startswith("/#setup?code=")
    assert "running since" in run("status")


@pytest.mark.parametrize("open_link", [True, False])
def test_start_displays_the_ticket_only_when_opening_the_browser(
    local, tmp_path, monkeypatch, capsys, open_link
):
    """A terminal gets the same ticket as the browser, if it is opened."""
    run, env = local
    run("start", "--no-browser")
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    assert main(["start"] if open_link else ["start", "--no-browser"]) == 0
    output = capsys.readouterr().out
    links = tmp_path / "links"
    assert env["CHAI_URL"] in output
    if open_link:
        link = links.read_text().strip()
        assert link.startswith(env["CHAI_URL"] + "/start/")
        assert link in output.splitlines()
        assert "two minutes" in output
    else:
        assert "/start/" not in output
        assert not links.exists()
