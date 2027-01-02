"""chai's helper: the service starts, wakes, watches and stops its own ``chai match``.

The service runs over real HTTP on a free port and the helper is a real process. PATH holds
only fake CLIs, whose folders lie in a temporary CHAI_HOME.
"""

import asyncio
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import uvicorn

from chai import __main__ as entrypoint
from chai.access import HELPER
from chai.assistant import helper as module, search_run
from chai.assistant.helper import Helper
from chai.desk import writing
from chai.home import chai_home
from chai.jobs.judging import queue
from cli import test_chai_start
from cli.test_match import (  # noqa: F401 - clis is a fixture
    FITS,
    PRIVATE,
    USED,
    Search,
    claude,
    clis,
    codex,
    counted,
    gone,
    running,
)

MATCHING = "/api/v1/matching"


def until(true, seconds=20):
    """Wait until ``true()`` is, and return it."""
    deadline = time.monotonic() + seconds
    while not (value := true()):
        assert time.monotonic() < deadline, "it did not happen in time"
        time.sleep(0.02)
    return value


@contextmanager
def native(app, setting="on"):
    """``app`` served as a native start serves it, on a free port taken before."""
    sock = socket.create_server(("127.0.0.1", 0))
    server = entrypoint.Server(uvicorn.Config(app, log_level="error"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("CHAI_AI_HELPER", setting)
        thread.start()
        until(lambda: server.started and (setting == "off" or app.state.workspace.helper))
    url = f"http://127.0.0.1:{sock.getsockname()[1]}"
    try:
        # ``started`` is set before the old runs are removed; no request is answered until then.
        httpx.get(url + "/health", trust_env=False, timeout=20).raise_for_status()
        yield url
    finally:
        server.should_exit = True
        thread.join(timeout=15)
        assert not thread.is_alive()


def test_a_writer_does_not_hold_up_cv_or_search_reads(workspace):
    """Both reads can finish while another thread holds a write transaction."""
    job = workspace.ingest_job({"title": "Dispatcher"})
    application = workspace.create_application({"job_id": job["id"]})
    with ThreadPoolExecutor(2) as pool, workspace.db.transaction():
        cv = pool.submit(writing.latest, workspace, application["id"])
        proposal = pool.submit(search_run.latest, workspace)
        assert cv.result(timeout=5) is None
        assert proposal.result(timeout=5) is None


def read_at_start(monkeypatch, service, http, path, body):
    """Read the committed run before the request hands it to the background task."""
    reserved, resume = threading.Event(), threading.Event()
    reserve = service._reserve

    def hold(*args):
        """Keep the request in its worker thread after the transaction commits."""
        result = reserve(*args)
        reserved.set()
        assert resume.wait(10)
        return result

    monkeypatch.setattr(service, "_reserve", hold)
    with ThreadPoolExecutor(1) as pool:
        request = pool.submit(http.post, path, json=body)
        try:
            assert reserved.wait(10)
            run = http.get(path).raise_for_status().json()
        finally:
            resume.set()
        assert request.result(timeout=10).raise_for_status().json()["id"] == run["id"]
    assert (run["state"], run["code"]) == ("running", None)


def finish_during_read(monkeypatch, service, http, path, body, code):
    """Finish after the reader got a running row but before it checks for a restart."""
    reading, done = threading.Event(), threading.Event()
    run, owned = service._run, service.owned_runs

    async def wait(*args):
        """Keep the run alive until the read begins."""
        assert await asyncio.to_thread(reading.wait, 10)
        try:
            await run(*args)
        finally:
            done.set()

    def fail(*args):
        """Report a known failure without starting a program."""
        raise service._error(code)

    def hold(helper):
        """Let the task finish between reading the row and copying the owned IDs."""
        reading.set()
        assert done.wait(10)
        return owned(helper)

    monkeypatch.setattr(service, "_run", wait)
    monkeypatch.setattr(service, "run_child", fail)
    http.post(path, json=body).raise_for_status()
    monkeypatch.setattr(service, "owned_runs", hold)
    snapshot = http.get(path).raise_for_status().json()
    assert (snapshot["state"], snapshot["code"]) == ("running", None)
    last = http.get(path).raise_for_status().json()
    assert (last["state"], last["code"]) == ("failed", code)


class Served(Search):
    """A served workspace with its helper and what the owner sees of it."""

    @property
    def helper(self):
        """The helper of this service."""
        return self.ws.helper

    def view(self):
        """``GET /matching`` as the owner."""
        return httpx.get(self.url + MATCHING, headers=self.owner, timeout=10).json()

    def sees(self, state, runner=None):
        """Wait until the owner reads this state and runner."""
        until(lambda: (now := self.view()) and (now["state"], now["runner"]) == (state, runner))

    def tokens(self):
        """The matching tokens in the workspace."""
        return self.ws.db.all("SELECT id,expires_at FROM api_tokens WHERE scope='matching'")


@pytest.fixture
def served(app, owner_token, clis, monkeypatch):  # noqa: F811
    """The service as a native start runs it, waiting only moments; nothing is allowed yet."""
    monkeypatch.setattr(module, "POLL", 0.05)
    monkeypatch.setattr(module, "PAUSE", 0.05)
    # The helper takes the loopback address, whatever browsers use.
    monkeypatch.setenv("CHAI_PUBLIC_URL", "https://chai.example.org")
    clis("claude", claude(FITS))
    with native(app) as url:
        yield Served(app, url, owner_token["headers"])


def hanging(clis, agents=1):  # noqa: F811
    """Wait until so many runs of the fake CLI hang."""
    path = clis.folder / "claude.pids"
    until(lambda: path.exists() and len(path.read_text().split()) == 2 * agents)


def test_a_new_job_is_judged_without_a_second_command(served, clis, caplog):  # noqa: F811
    """Allowing checks is all it takes, and the token appears nowhere."""
    caplog.set_level("INFO", logger="chai")
    assert (served.view()["state"], served.helper.process) == ("off", None)
    served.allow()
    served.sees("nothing_waiting", "chai")
    [token] = served.tokens()
    assert token["id"] == HELPER
    listed = httpx.get(served.url + "/api/v1/tokens", headers=served.owner).json()
    assert HELPER not in [item["id"] for item in listed["items"]]
    process = Path("/proc", str(served.helper.process.pid))
    for name in ("cmdline", "environ"):
        assert b"chai_" not in (process / name).read_bytes()
    started = time.monotonic()
    job = served.add("Ahorn")
    until(lambda: served.verdict(job))
    assert time.monotonic() - started < 15  # a wake, not the next minute's look
    assert served.verdict(job)["verdict"] == "fits"
    until(lambda: "Checked 1 job: 1 fit, 0 maybe, 0 not relevant." in caplog.text)
    assert not [text for text in (*PRIVATE, "chai_", "Ctrl+C") if text in caplog.text]


def test_changed_login_stops_native_checks_until_a_new_grant(served, clis):  # noqa: F811
    """No posting goes to the replacement login before the owner explicitly allows it."""
    served.allow()
    clis(
        "claude",
        claude(FITS),
        login={"stdout": ['{"authMethod":"claude.ai","email":"other@example.org"}']},
    )
    job = served.add("Birke")
    served.sees("account_changed", "chai")
    assert served.view()["used_today"] == 0 and not clis.runs("claude")
    served.permit("claude")
    until(lambda: served.verdict(job))
    assert len(clis.runs("claude")) == 1


@pytest.mark.parametrize("revoke", [False, True], ids=["off", "revoked"])
def test_turning_it_off_ends_a_run_and_stores_nothing(served, clis, revoke):  # noqa: F811
    """The CLI, the helper and its token are gone."""
    clis("claude", {"hang": True})
    served.allow()
    job = served.add("Ahorn")
    hanging(clis)
    assert served.view()["checking"] is True
    pid = served.helper.process.pid
    served.permit("claude", allowed=False) if revoke else served.change(enabled=False)
    gone(clis)
    until(lambda: not running(pid) and not served.tokens())
    view = served.view()
    assert (view["runner"], view["checking"]) == (None, False)
    assert served.verdict(job) is None


@pytest.mark.parametrize("change", ["off", "pause", "taken back"])
def test_the_owner_ends_what_three_agents_read(served, clis, change):  # noqa: F811
    """All three are shown, and none of their programs goes on or has its answer stored."""
    clis("claude", claude(FITS) | {"after": 1})
    jobs = [served.add(name) for name in ("Ahorn", "Birke", "Ulme", "Eiche", "Linde")]
    served.allow()
    hanging(clis, 3)
    view = served.view()
    reading = {job["job_id"] for job in view["progress"]["reading"]}
    assert len(reading) == 3 and {run["subject"] for run in view["runs"]} == reading
    if change == "off":
        served.change(enabled=False)
    elif change == "pause":
        served.ws.discovery.set_automation(True)
    else:
        served.permit("claude", allowed=False)
    gone(clis)
    until(lambda: served.helper.process is None)
    assert not list((chai_home() / "runs").iterdir()) and not served.view()["checking"]
    assert sum(served.verdict(job) is not None for job in jobs) == 1


def test_a_yes_for_another_account_ends_what_three_agents_read(served, clis):  # noqa: F811
    """Their jobs go to the new account, in new runs."""
    clis("claude", claude(FITS) | {"after": 1})
    jobs = [served.add(name) for name in ("Ahorn", "Birke", "Ulme", "Eiche")]
    served.allow()
    hanging(clis, 3)
    login = {"stdout": ['{"authMethod":"claude.ai","email":"other@example.org"}']}
    clis("claude", claude(FITS), login=login)
    served.permit("claude")
    gone(clis)
    until(lambda: all(served.verdict(job) for job in jobs))
    assert len(clis.runs("claude")) == 7 and served.view()["account"] == "other@example.org"


def test_one_asked_job_starts_the_helper_and_ends_it_again(served, clis):  # noqa: F811
    """Checks stay off: only this ad is sent, its tokens are counted, and the token is gone."""
    served.allow()
    served.sees("nothing_waiting", "chai")
    served.change(enabled=False)
    until(lambda: not served.tokens())
    job, other = served.add("Ahorn"), served.add("Birke")
    assert served.ask(job)["asked"] == [{"job_id": job, "state": "waiting"}]
    until(lambda: served.verdict(job))
    served.sees("off")
    until(lambda: not served.tokens() and served.helper.process is None)
    assert served.verdict(other) is None and served.view()["asked"] == []
    assert (len(clis.runs("claude")), counted(served.ws, "check_job")) == (1, {"claude": USED})


def test_a_crash_while_it_reads_an_asked_job_is_no_second_run(served, clis):  # noqa: F811
    """The person sees that it did not work and presses again, or not."""
    clis("claude", {"hang": True})
    served.allow()
    served.change(enabled=False)
    job = served.add("Ahorn")
    served.ask(job)
    hanging(clis)
    os.kill(served.helper.process.pid, signal.SIGKILL)
    gone(clis)
    served.sees("off")
    assert served.view()["asked"] == [{"job_id": job, "state": "failed"}]
    assert len(clis.runs("claude")) == 1
    clis("claude", claude(FITS))
    served.ask(job)
    until(lambda: served.verdict(job))


def test_a_killed_helper_starts_again_and_leaves_no_cli(served, clis):  # noqa: F811
    """The CLI that no longer has a runner is killed, though it ignores every signal."""
    clis("claude", {"stubborn": True})
    served.allow()
    served.add("Ahorn")
    hanging(clis)
    killed = served.helper.process.pid
    clis("claude", claude(FITS))
    os.kill(killed, signal.SIGKILL)
    gone(clis)
    until(lambda: (new := served.helper.process) and new.pid != killed)
    served.sees("retry_later", "chai")
    assert served.view()["checking"] is False  # what the killed one read, nobody reads now
    job = served.add("Birke")
    until(lambda: served.verdict(job))
    assert len(served.tokens()) == 1


@pytest.mark.parametrize(
    ("command", "silence"),
    [("raise SystemExit(1)", 600), ("import time; time.sleep(600)", 0.1)],
    ids=["crashes", "hangs"],
)
def test_five_crashes_are_shown_and_try_again_starts_it(served, monkeypatch, command, silence):
    """The owner reads that it failed, not that it starts forever; Stop and Turn on helps too."""
    works = module.COMMAND
    monkeypatch.setattr(module, "COMMAND", command)
    monkeypatch.setattr(module, "SILENCE", silence)
    monkeypatch.setattr(module, "GRACE", 0.1)
    served.allow()
    served.sees("helper_failed")
    assert len(served.helper.crashes) == 5
    assert served.helper.process is None and served.tokens() == []
    monkeypatch.setattr(module, "COMMAND", works)
    monkeypatch.setattr(module, "SILENCE", 600)
    if silence == 600:
        retried = httpx.post(served.url + MATCHING + "/retry", headers=served.owner, timeout=10)
        assert retried.json()["state"] == "starting"
    else:
        served.change(enabled=False)
        served.switch("claude")
    served.sees("nothing_waiting", "chai")


def test_the_waits_after_crashes_grow(app):
    """Five crashes take over a minute, so a short problem ends before the tries do."""
    helper = Helper(app.state.workspace)
    waits = []
    for _ in range(module.CRASHES):
        helper._crashed()
        waits.append(round(helper.start_at - time.monotonic()))
    assert waits == [5, 10, 20, 40, 80] and helper.state == "helper_failed"


def test_starts_that_never_ask_end_the_tries_however_slow_they_are(app, monkeypatch):
    """Each hangs for 10 minutes, so no five of them fall into 15 minutes."""
    moment = [0.0]
    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: moment[0]))
    helper = Helper(app.state.workspace)

    def hang(times):
        """The states after as many starts that asked for nothing."""
        states = []
        for _ in range(times):
            moment[0] += module.SILENCE + module.PAUSE
            helper._crashed()
            states.append(helper.state)
        return states

    assert hang(4) == ["starting"] * 4
    helper.asked()
    assert hang(5) == ["starting"] * 4 + ["helper_failed"]


def test_a_helper_that_cannot_be_started_leaves_no_token(served, monkeypatch):
    """No process, no token, also after the last try."""
    monkeypatch.setattr(sys, "executable", "/nonexistent/python")
    served.allow()
    served.sees("helper_failed")
    assert served.tokens() == []


@pytest.mark.parametrize("change", ["cli", "pause"])
def test_a_change_during_a_run_ends_it_and_the_next_job_gets_a_new_one(
    served,
    clis,  # noqa: F811
    monkeypatch,
    change,
):
    """The helper goes on under the new settings, though it never saw checks held."""
    monkeypatch.setattr(module, "POLL", 1)
    clis("claude", {"hang": True})
    clis("codex", codex(FITS))
    served.allow()
    job = served.add("Ahorn")
    hanging(clis)
    if change == "cli":
        served.switch("codex")
    else:
        clis("claude", claude(FITS))
        served.ws.discovery.set_automation(True)
        served.ws.discovery.set_automation(False)
    gone(clis)
    later = served.add("Birke")
    until(lambda: served.verdict(later))
    model = {"cli": "codex gpt-6.1-terra", "pause": "claude sonnet"}[change]
    assert served.ws.get_job(later)["verdict"]["model"] == model
    assert served.verdict(job) is None


def test_a_pause_that_already_ended_still_ends_the_run_it_hit(served, clis, monkeypatch):  # noqa: F811
    """The reply with the job arrives after both, so the CLI may start but not go on."""
    monkeypatch.setattr(module, "POLL", 1)
    clis("claude", {"hang": True}, Birke=claude(FITS))
    next_job, held = queue.next_job, []

    def pause_first(workspace, ready):
        """Pause and go on once a job was handed out, before the runner learns of it."""
        answer = next_job(workspace, ready)
        if "job" in answer and not held:
            held.append(answer["job"]["id"])
            workspace.discovery.set_automation(True)
            workspace.discovery.set_automation(False)
        return answer

    monkeypatch.setattr(queue, "next_job", pause_first)
    served.allow()
    job = served.add("Ahorn")
    until(lambda: held)
    later = served.add("Birke")
    until(lambda: served.verdict(later))
    assert held == [job] and served.verdict(job) is None


def test_another_runner_on_this_computer_is_named(served, tmp_path):
    """A second chai says why it waits, and a `chai match` for this one counts as checking."""
    lock = "import sys; from chai.cli import match\nwith match.only_runner():\n"
    code = lock + "    print(flush=True); sys.stdin.read()"
    command = [sys.executable, "-c", code]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as other:
        other.stdout.readline()
        served.allow()
        served.sees("helper_busy")
        assert served.helper.crashes == []
        token = served.ws.auth.create_token("Terminal", scope="matching")["token"]
        httpx.post(
            served.url + MATCHING + "/next",
            headers={"Authorization": f"Bearer {token}"},
            json={},
        ).raise_for_status()
        served.sees("nothing_waiting", "command")
        other.stdin.close()
        assert other.wait(10) == 0
    served.helper.retry()
    served.sees("nothing_waiting", "chai")


def test_a_restore_ends_the_helper_and_its_token(served, tmp_path):
    """The restored workspace waits for its owner; nothing checks jobs meanwhile."""
    served.allow()
    served.sees("nothing_waiting", "chai")
    pid = served.helper.process.pid
    backup = tmp_path / "earlier.sqlite"
    served.ws.db.backup(backup)
    httpx.post(
        served.url + "/api/v1/backup/restore",
        headers=served.owner,
        content=backup.read_bytes(),
        timeout=30,
    ).raise_for_status()
    until(lambda: not running(pid) and served.tokens() == [])
    assert served.helper.process is None


def test_start_removes_only_abandoned_run_folders(monkeypatch, tmp_path):
    """No new AI permission or work is needed to clean up after power loss."""
    import fcntl

    monkeypatch.setenv("CHAI_HOME", str(tmp_path))
    runs = tmp_path / "runs"
    for name in ("write", "cv", "match", "match-3"):
        (runs / name).mkdir(parents=True)
        (runs / name / "text").write_text("Example")
    with (tmp_path / "match.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        module.clean_runs()
        assert {item.name for item in runs.iterdir()} == {"match", "match-3"}
    module.clean_runs()
    assert not list(runs.iterdir())


def test_a_long_sleep_does_not_count_as_a_helper_crash(app, monkeypatch):
    """The runner can discover its token expired before its parent gets a turn."""
    helper = Helper(app.state.workspace)
    wall = [time.time()]
    monkeypatch.setattr(module, "time", SimpleNamespace(time=lambda: wall[0], monotonic=lambda: 1))
    helper.renew_at = wall[0] + 3600
    child = SimpleNamespace(poll=lambda: None)
    helper.process = child
    helper.task = (0,)
    helper._step((0,))
    child.poll = lambda: 4
    wall[0] += 26 * 3600
    monkeypatch.setattr(helper, "_end", lambda: setattr(helper, "process", None))
    monkeypatch.setattr(helper, "_begin", lambda: setattr(helper, "process", "replacement"))
    helper._step((0,))
    assert helper.process == "replacement" and not helper.crashes


def test_the_token_is_renewed_while_the_helper_runs(served):
    """A service that runs for weeks neither loses it nor makes a long-lived one."""
    served.allow()
    served.sees("nothing_waiting", "chai")
    pid = served.helper.process.pid
    served.ws.db.execute("UPDATE api_tokens SET expires_at='2020-01-01' WHERE id=?", (HELPER,))
    served.helper.renew_at = 0
    until(lambda: served.tokens()[0]["expires_at"] > "2021")
    assert served.helper.process.pid == pid


@pytest.mark.parametrize(
    ("host", "url"),
    [
        ("0.0.0.0", "http://127.0.0.1:8123"),
        ("::", "http://[::1]:8123"),
        ("::1", "http://[::1]:8123"),
        ("192.0.2.7", None),
    ],
)
def test_the_token_goes_to_a_loopback_address_only(app, host, url):
    """A service that listens on one network address alone has no helper and says so."""
    helper = app.state.workspace.helper = Helper(app.state.workspace)
    helper.start(host, 8123)
    helper.stop()
    helper.join()
    assert helper.url == url
    assert (app.state.workspace.helper is None) is (url is None)


def test_a_server_can_run_without_an_ai_helper(app):
    """Only a native start can create the helper, and it can be turned off."""
    assert app.state.workspace.helper is None
    with native(app, "off"):
        assert app.state.workspace.helper is None


def test_a_demo_has_no_helper(tmp_path, monkeypatch):
    """Its workspace may check no jobs anyway."""
    monkeypatch.setenv("CHAI_AI_HELPER", "on")
    app, _ = entrypoint.demo_app(tmp_path, 8123)
    assert app.state.workspace.helper is None


def children(pid):
    """The child processes of ``pid``."""
    found = []
    for path in Path("/proc").glob("[0-9]*/stat"):
        try:
            if path.read_text().rsplit(")", 1)[1].split()[1] == str(pid):
                found.append(int(path.parent.name))
        except FileNotFoundError, ProcessLookupError:
            continue
    return found


@pytest.fixture
def ready(app, owner_token, clis):  # noqa: F811
    """A workspace that is on, allowed and has one job waiting, not served yet."""
    ws = app.state.workspace
    grant = {
        "provider": "claude",
        "account": "reader@example.org",
        "id": "a" * 32,
        "generation": 0,
        "at": "2026-01-01T00:00:00+00:00",
    }
    ws.set_settings("matching", {"enabled": True, "allowed": grant})
    ws.set_settings("updates", {"daily": False})
    lines = {"expected_version": 0, "items": [{"text": "Quiet days"}]}
    ws.preferences.update_preferences("looking_for", lines)
    ws.ingest_job({"title": "Fictional role", "posting": "Schichten nur am Tag."})
    clis("claude", {"stubborn": True})
    return ws


def start(ws, port, log=subprocess.DEVNULL):
    """``python -m chai`` on this workspace in its own process, detached from any terminal."""
    code = "import sys; from chai.__main__ import main; main()"
    return subprocess.Popen(
        [sys.executable, "-c", code, "--database", str(ws.db.path), "--port", str(port)],
        env=os.environ | {"CHAI_AI_HELPER": "on"},
        stdin=subprocess.DEVNULL,
        stdout=log,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )


@pytest.mark.parametrize(
    ("number", "status"), [(signal.SIGKILL, -9), (signal.SIGTERM, -15), (signal.SIGINT, 0)]
)
def test_no_end_of_the_service_leaves_a_helper_or_a_cli(
    app,
    ready,
    clis,  # noqa: F811
    owner_token,
    number,
    status,
):
    """Killed or stopped, within the 10 seconds a stop may take, by a CLI that ignores signals."""
    process = start(ready, 0)
    try:
        hanging(clis)
        [helper] = children(process.pid)
        started = time.monotonic()
        process.send_signal(number)
        assert process.wait(20) == status
        assert time.monotonic() - started < 10
    finally:
        process.kill()
        process.wait()
    until(lambda: not running(helper), 30)
    gone(clis)
    clean = not ready.get_settings("continuity")["data"].get("running")
    assert clean is (number != signal.SIGKILL)
    left = ready.db.all("SELECT 1 FROM api_tokens WHERE id=?", (HELPER,))
    assert bool(left) is (number == signal.SIGKILL)
    # The next start waits before it checks that job again, and the ended check counts.
    clis("claude", claude(FITS))
    [job] = ready.db.all("SELECT id FROM jobs")
    with native(app) as url:
        served = Served(app, url, owner_token["headers"])
        served.sees("retry_later", "chai")
        assert served.view()["used_today"] == len(clis.runs("claude")) == 1
        assert not (chai_home() / "runs/match").exists() and served.verdict(job["id"]) is None
        history = ready.get_settings("matching_runtime")["data"]
        history["started"][0][0] = "2026-01-01T00:00:00+00:00"
        ready.set_settings("matching_runtime", history)
        served.helper.retry()
        until(lambda: served.verdict(job["id"]))
    assert len(clis.runs("claude")) == 2


@pytest.mark.parametrize("number", [signal.SIGKILL, signal.SIGTERM])
def test_the_end_of_the_service_ends_three_agents(ready, clis, number):  # noqa: F811
    """None of their programs goes on without a service that can store the answer."""
    for name in ("Ahorn", "Birke", "Ulme"):
        ready.ingest_job({"title": f"Fictional role {name}", "posting": "Schichten am Tag."})
    clis("claude", claude(FITS) | {"after": 1})
    process = start(ready, 0)
    try:
        hanging(clis, 3)
        process.send_signal(number)
        process.wait(20)
    finally:
        process.kill()
        process.wait()
    gone(clis)
    until(lambda: not list((chai_home() / "runs").iterdir()))


launcher = test_chai_start.local


def test_a_background_start_has_the_helper_and_a_stop_ends_it(ready, clis, launcher):  # noqa: F811
    """``chai start`` checks jobs too, and ``chai stop`` ends a CLI that ignores signals."""
    run, _ = launcher
    run("start", "--database", str(ready.db.path), CHAI_AI_HELPER="on")
    hanging(clis)
    assert "Chai stopped." in run("stop")
    gone(clis)
    assert ready.get_settings("continuity")["data"]["digest"] is not None
    assert ready.db.all("SELECT 1 FROM api_tokens WHERE id=?", (HELPER,)) == []


def test_a_port_in_use_never_sees_the_token(ready):
    """Another program holds the port: chai ends without having started a helper."""
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        process = start(ready, other.getsockname()[1])
        assert process.wait(30) == 3
        other.settimeout(0.5)
        with pytest.raises(TimeoutError):
            other.accept()
    assert ready.db.all("SELECT 1 FROM api_tokens WHERE id=?", (HELPER,)) == []


async def test_shutdown_waits_for_a_web_child_already_stopping(tmp_path, monkeypatch):
    """Stop can close stdin just before shutdown cancels the watcher."""
    monkeypatch.setenv("CHAI_HOME", str(tmp_path))
    monkeypatch.setitem(module.RUNS, "web", "import sys; sys.stdin.read()")
    closing = asyncio.Event()
    children = []

    async def watch():
        """Signal shutdown when the service releases the child."""
        async with module.run_child("codex", b"{}", "web") as child:
            children.append(child)
            closing.set()

    task = asyncio.create_task(watch())
    await asyncio.wait_for(closing.wait(), timeout=5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    [child] = children
    try:
        assert child.returncode == 0
    finally:
        await asyncio.wait_for(child.wait(), timeout=5)
