"""Worker loops on a fake clock: leases, retries, cancellation, cooldowns and schedules.

Providers are synthetic and nothing sleeps: the worker's idle waits advance the clock.
"""

import errno
import json
import logging
import socket
import subprocess
import sys
import threading
from contextlib import contextmanager
from datetime import timedelta

import httpcore
import httpx
import pytest

from chai.errors import DomainError
from chai.jobs.collectors import policy
from chai.jobs.collectors.policy import ProviderDeferred, ProviderPatch
from chai.jobs.discovery import (
    CollectionWrite,
    DiscoveryService,
    SourceCreate,
    SourcePatch,
    network,
)
from chai.store import retention
from chai.worker import Worker
from chai.workspace import Workspace
from discovery_fixtures import mock_http, open_gate, patch_discovery, synthetic_resolver
from doubles import START, Clock, StopAfterWaits

BOARD_URL = "https://boards-api.greenhouse.io/v1/boards/example/jobs"


@pytest.fixture
def clock(discovery_clock: Clock, monkeypatch):
    """Run worker retention on the discovery clock and reject real sleeps."""
    monkeypatch.setattr(retention, "now", discovery_clock.stamp)
    monkeypatch.setattr(
        policy.time, "sleep", lambda seconds: pytest.fail("The collection loop slept.")
    )
    return discovery_clock


def open_workspace(path):
    workspace = Workspace(path)
    service = DiscoveryService(workspace)
    workspace.discovery = service
    return workspace, service, Worker(workspace)


@pytest.fixture
def worker_setup(tmp_path, clock):
    """Open a workspace, collection service and worker on the test clock."""
    return open_workspace(tmp_path / "worker.sqlite")


def make_source(service, kind="greenhouse", board="example", **changes):
    return service.create_source(
        SourceCreate(name=f"{kind} {board}", kind=kind, config={"board": board}, **changes)
    )


def posting(key, board="example"):
    return {
        "title": f"Engineer {key}",
        "company": "Example",
        "posting": "Build reliable APIs.",
        "url": f"https://boards.greenhouse.io/{board}/jobs/{key}",
        "source_key": f"greenhouse:{board}:{key}",
    }


def emit(source, *keys):
    source["streamed"] = True
    for key in keys:
        source["on_item"](posting(key))


def collect(worker, clock, idle=1, owner="worker-a"):
    stopping = StopAfterWaits(idle, clock)
    worker._loop(owner, stopping, "collect")
    return stopping


def collect_hours(worker, clock, hours):
    """Let the queue look for due work once a minute."""
    for _ in range(hours * 60):
        collect(worker, clock)
        clock.advance(59)


def row(service, task_id):
    return service.db.one("SELECT * FROM tasks WHERE id=?", (task_id,))


def titles(workspace):
    return sorted(job["title"] for job in workspace.list_jobs()["items"])


@pytest.mark.parametrize("reason", ["dns", "route", "answer"])
def test_waking_without_a_network_does_not_spend_retries(worker_setup, clock, monkeypatch, reason):
    """Retry the same due check after the network comes back, still through the gate."""
    _, service, worker = worker_setup
    source = make_source(service, kind="lever", enabled=True)
    [task] = service.list_tasks()["items"]

    def resolve(*args, **kwargs):
        """Temporary resolver failure is different from a nonexistent name."""
        if reason == "dns" and clock.elapsed < 180:
            raise socket.gaierror(socket.EAI_AGAIN, "temporary failure")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))]

    def broken_off():
        """Lose the network after the first bytes of the answer."""
        yield b"["
        raise httpx.ReadError("offline") from OSError(errno.ENETDOWN, "network is down")

    def respond(request):
        """Exercise the connection failure path without making an external request."""
        if clock.elapsed >= 180:
            return httpx.Response(200, json=[])
        if reason == "answer":
            return httpx.Response(200, content=broken_off())
        raise httpx.ConnectError("offline") from OSError(errno.ENETUNREACH, "no route")

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    mock_http(monkeypatch, respond)
    for _ in range(3):
        collect(worker, clock)
        current = service.get_task(task["id"])
        assert current["state"] == "queued" and current["result"]["failure_attempts"] == 0
        assert service.get_source(source["id"])["last_error"] is None
        clock.advance(59)
    collect(worker, clock)
    assert service.get_task(task["id"])["state"] == "succeeded"
    assert service.providers.get("lever")["runtime"]["total_requests"] == 4


@pytest.mark.parametrize("reason", ["dns", "ipv6"])
def test_a_broken_source_is_not_a_missing_network(worker_setup, clock, monkeypatch, reason):
    """A failing name server ends the tries each minute, and a site that refuses IPv4 fails
    although this computer has no IPv6."""
    _, service, worker = worker_setup
    source = make_source(service, kind="lever", enabled=True)
    [task] = service.list_tasks()["items"]

    def resolve(*args, **kwargs):
        """Answer like a name server that is broken, or like one for a site with both versions."""
        if reason == "dns":
            raise socket.gaierror(socket.EAI_AGAIN, "temporary failure")
        return [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443)),
            (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2001:4860:4860::8888", 443, 0, 0)),
        ]

    def refuse(self, host, *args, **kwargs):
        """Refuse over IPv4 and find no route over IPv6."""
        number = errno.ENETUNREACH if ":" in host else errno.ECONNREFUSED
        raise httpcore.ConnectError from OSError(number, "synthetic")

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    monkeypatch.setattr(httpcore.SyncBackend, "connect_tcp", refuse)
    collect_hours(worker, clock, 12)
    current, error = service.get_task(task["id"]), service.get_source(source["id"])["last_error"]
    if reason == "ipv6":
        assert current["state"] == "failed" and current["attempts"] == 3
        assert error == "The site could not be reached. Try again later."
    else:
        # Ten tries in ten minutes, five with growing waits, then one an hour.
        assert current["state"] == "queued" and 20 < current["attempts"] < 28
        assert error == current["error"] and "could not reach this source" in error


def test_a_night_without_a_network_ends_by_itself(worker_setup, clock, monkeypatch):
    """The check goes on within an hour of the network's return, or at once when asked."""
    _, service, worker = worker_setup
    source = make_source(service, kind="lever", enabled=True)
    [task] = service.list_tasks()["items"]
    online = 0

    def respond(request):
        """Find no route until the network returns."""
        if not online:
            raise httpx.ConnectError("offline") from OSError(errno.ENETUNREACH, "no route")
        return httpx.Response(200, json=[])

    synthetic_resolver(monkeypatch, {"api.lever.co": ["8.8.8.8"] * 100})
    mock_http(monkeypatch, respond)
    collect_hours(worker, clock, 9)
    assert service.get_task(task["id"])["result"]["failure_attempts"] == 0
    online = 1
    collect_hours(worker, clock, 1)
    assert service.get_task(task["id"])["state"] == "succeeded"
    assert service.get_source(source["id"])["last_error"] is None

    online = 0
    task = service.queue_collection(source["id"])
    collect_hours(worker, clock, 1)
    online = 1
    promoted = service.queue_collection(source["id"])
    assert promoted["id"] == task["id"]
    queued = service.get_task(task["id"])
    assert promoted["next_run_at"] == queued["next_run_at"] == clock.stamp()
    assert promoted["updated_at"] == queued["updated_at"]
    collect(worker, clock, idle=2)
    assert service.get_task(task["id"])["state"] == "succeeded"


@pytest.mark.parametrize("wait", ["provider_interval", "provider_cooldown"])
def test_waiting_without_a_request_keeps_the_source_error(worker_setup, clock, monkeypatch, wait):
    """Checking now must wait for the provider and keep the last connection error until success."""
    _, service, worker = worker_setup
    service.update_provider("lever", ProviderPatch(expected_version=1, min_interval_seconds=30))
    source = make_source(service, kind="lever", enabled=True)
    [task] = service.list_tasks()["items"]
    sent = []

    def respond(request):
        """Fail eleven times, then return an empty board."""
        sent.append(clock.elapsed)
        if len(sent) <= 11:
            raise httpx.ConnectError("offline") from OSError(errno.ENETUNREACH, "no route")
        return httpx.Response(200, json=[])

    synthetic_resolver(monkeypatch, {"api.lever.co": ["8.8.8.8"] * 30})
    mock_http(monkeypatch, respond)
    for _ in range(10):
        collect(worker, clock)
        clock.advance(59)
    collect(worker, clock)
    error = service.get_source(source["id"])["last_error"]
    assert error and len(sent) == 11
    if wait == "provider_cooldown":
        clock.advance(30)
        budget = service.http_budget("lever")
        budget.before("GET", "https://api.lever.co/v0/postings/other")
        budget.after(429, {"Retry-After": "600"})
    service.queue_collection(source["id"])
    collect(worker, clock)
    current = service.get_task(task["id"])
    assert current["result"]["attempt_history"][-1]["reason"] == wait
    assert current["result"]["offline_tries"] == len(sent) == 11
    assert service.get_source(source["id"])["last_error"] == error
    clock.advance(600)
    collect(worker, clock)
    assert service.get_task(task["id"])["state"] == "succeeded"
    assert service.get_source(source["id"])["last_error"] is None


def test_transient_failures_back_off_then_fail_and_invalid_configuration_fails_once(
    worker_setup, clock, monkeypatch
):
    _, service, worker = worker_setup
    source = make_source(service)
    task = service.queue_collection(source["id"])
    invalid = service.queue_collection(make_source(service, board="invalid")["id"])
    attempts = {"example": [], "invalid": []}

    def feed(source):
        board = source["config"]["board"]
        attempts[board].append(clock.elapsed)
        if board == "invalid":
            raise DomainError(422, "invalid_board", "This board does not exist.")
        raise DomainError(
            502,
            "source_http",
            "Chai could not get the page from the site (HTTP 503). Check the address or try again later.",
        )

    patch_discovery(monkeypatch, "fetch_postings", feed)
    stopping = collect(worker, clock, idle=200)
    # The first retry waits 15 seconds, the second 60; the third failure is final.
    assert attempts["example"] == [0, 15, 75]
    assert set(stopping.waits) == {1}
    failed = service.get_task(task["id"])
    assert failed["state"] == "failed" and failed["attempts"] == 3
    assert (
        failed["error"]
        == "Chai could not get the page from the site (HTTP 503). Check the address or try again later."
    )
    assert failed["result"]["failure_attempts"] == 3
    assert [entry["state"] for entry in failed["result"]["attempt_history"]] == [
        "queued",
        "queued",
        "failed",
    ]
    assert (
        service.get_source(source["id"])["last_error"]
        == "Chai could not get the page from the site (HTTP 503). Check the address or try again later."
    )
    # An invalid configuration fails at once, without a retry.
    assert len(attempts["invalid"]) == 1
    refused = service.get_task(invalid["id"])
    assert refused["state"] == "failed" and refused["result"]["failure_attempts"] == 1


def test_counts_accumulate_across_a_provider_wait_and_a_retry(worker_setup, clock, monkeypatch):
    workspace, service, worker = worker_setup
    source = make_source(service)
    task = service.queue_collection(source["id"])
    attempts, seen = [], []

    def feed(source):
        attempts.append(clock.elapsed)
        seen.append(dict(row(service, task["id"])))
        if len(attempts) == 1:
            emit(source, "1")
            raise ProviderDeferred("greenhouse", "provider_cooldown", clock.stamp(300))
        if len(attempts) == 2:
            emit(source, "1", "2")
            raise DomainError(
                502,
                "source_http",
                "Chai could not get the page from the site (HTTP 502). Check the address or try again later.",
            )
        emit(source, "1", "2", "3")
        return []

    patch_discovery(monkeypatch, "fetch_postings", feed)
    collect(worker, clock, idle=400)
    assert attempts == [0, 300, 315]
    done = service.get_task(task["id"])
    assert done["state"] == "succeeded" and done["attempts"] == 3 and done["error"] is None
    # Each posting counts once, although later attempts observed it again.
    assert done["result"]["received"] == done["result"]["created"] == 3
    assert done["result"]["existing"] == done["result"]["invalid"] == 0
    # The provider wait did not spend the transient-error allowance.
    assert done["result"]["failure_attempts"] == 1
    assert [entry["reason"] for entry in done["result"]["attempt_history"]] == [
        "provider_cooldown",
        "source_http",
        None,
    ]
    assert [entry["attempt"] for entry in done["result"]["attempt_history"]] == [1, 2, 3]
    assert json.loads(seen[1]["result"])["received"] == 1
    assert json.loads(seen[2]["result"])["received"] == 2
    assert service.get_run(task["run_id"])["counts"]["created"] == 3
    assert titles(workspace) == ["Engineer 1", "Engineer 2", "Engineer 3"]


def test_long_provider_wait_releases_the_worker_for_other_work(worker_setup, clock, monkeypatch):
    _, service, worker = worker_setup
    for provider in ("greenhouse", "lever"):
        service.update_provider(provider, ProviderPatch(expected_version=1, min_interval_seconds=0))
    # A real 503 with Retry-After leaves a durable ten-minute cooldown on one provider.
    probe = service.http_budget("greenhouse")
    probe.before("GET", BOARD_URL)
    probe.after(503, {"Retry-After": "600"})
    waiting = service.queue_collection(make_source(service)["id"])
    clock.advance(1)
    other = service.queue_collection(make_source(service, "lever", "other")["id"])
    attempts = []

    urls = {"greenhouse": BOARD_URL, "lever": "https://api.lever.co/v0/postings/other"}

    def feed(source):
        attempts.append((source["kind"], clock.elapsed))
        budget = network.HTTP_BUDGET.get()
        budget.before("GET", urls[source["kind"]])
        budget.after(200)
        return [posting("1", source["kind"])]

    patch_discovery(monkeypatch, "fetch_postings", feed)
    collect(worker, clock, idle=5)
    # The blocked task yielded at once; the other provider ran without waiting for it.
    assert attempts == [("greenhouse", 1), ("lever", 1)]
    assert service.get_task(other["id"])["state"] == "succeeded"
    parked = row(service, waiting["id"])
    assert parked["state"] == "queued" and parked["lease_owner"] is None
    assert parked["lease_until"] is None
    assert parked["next_run_at"] == (START + timedelta(seconds=600)).isoformat(
        timespec="microseconds"
    )
    assert service.providers.get("greenhouse")["runtime"]["total_requests"] == 1

    collect(worker, clock, idle=600)
    assert attempts[2] == ("greenhouse", 600) and len(attempts) == 3
    resumed = service.get_task(waiting["id"])
    assert resumed["state"] == "succeeded" and resumed["result"]["failure_attempts"] == 0
    assert resumed["result"]["http_requests"] == 1


def hold_collection(service, hold):
    """Pause automation or put the workspace into recovery after a restore."""
    if hold == "automation_paused":
        service.set_automation(True)
    else:
        service.db.execute(
            "INSERT INTO settings(key,data,updated_at) VALUES('recovery',?,?)",
            (json.dumps({"cause": "restore"}), "2026-01-01T00:00:00+00:00"),
        )


@pytest.mark.parametrize("hold", ["automation_paused", "recovery_required"])
@pytest.mark.parametrize(
    ("stage", "prior_failures"), [("request", 0), ("redirect", 0), ("redirect", 2)]
)
def test_a_hold_mid_run_waits_for_a_site_search_too(
    worker_setup, clock, monkeypatch, hold, stage, prior_failures
):
    """Keep the hold reason and retry allowance when a scraper catches a gate refusal."""
    import chai._vendor.sites.linkedin as provider

    _, service, worker = worker_setup
    open_gate(service, "linkedin")
    source = service.create_source(
        SourceCreate(
            name="Example search",
            kind="sites",
            config={"query": "nurse", "providers": ["linkedin"]},
        )
    )
    task = service.queue_collection(source["id"])
    lookups = synthetic_resolver(monkeypatch, {"www.linkedin.com": ["93.184.216.34"] * 2})
    calls, sent = [], []

    def send(method, url, **kwargs):
        """Close the gate as the first response redirects the scraper."""
        sent.append(url)
        hold_collection(service, hold)
        return httpx.Response(302, headers={"location": "/next"})

    def get(session, url, **kwargs):
        """Exercise the scraper's own transport after any transient failures."""
        calls.append(url)
        if len(calls) <= prior_failures:
            raise OSError("Temporary failure")
        if stage == "request":
            hold_collection(service, hold)
        return session.transport.request(send, "GET", url, **kwargs)

    monkeypatch.setattr(provider.RequestsRotating, "get", get)
    for _ in range(prior_failures):
        collect(worker, clock)
        clock.advance(60)  # Covers both the 15- and 60-second retry delays.
    collect(worker, clock, idle=5)
    held = service.get_task(task["id"])
    assert len(calls) == prior_failures + 1
    assert len(lookups) == len(sent) == (1 if stage == "redirect" else 0)
    assert service.providers.get("linkedin")["runtime"]["total_requests"] == len(sent)
    assert held["state"] == "queued" and held["result"]["failure_attempts"] == prior_failures
    assert held["result"]["attempt_history"][-1]["reason"] == hold


@pytest.mark.parametrize("client", ["httpx", "requests"])
def test_a_redirect_checks_the_explicit_budget_before_dns(worker_setup, monkeypatch, client):
    """Outside a worker, even the second lookup must honor the supplied budget."""
    _, service, _ = worker_setup
    budget = service.http_budget("greenhouse")
    lookups = synthetic_resolver(monkeypatch, {"boards-api.greenhouse.io": ["93.184.216.34"] * 2})

    def redirect(*args, **kwargs):
        """Close the gate as the first response arrives."""
        service.providers.closed = True
        return httpx.Response(302, headers={"location": "/next"})

    with pytest.raises(DomainError) as refused:
        if client == "httpx":
            mock_http(monkeypatch, redirect)
            network.fetch_bytes(BOARD_URL, budget=budget)
        else:
            budget.request(redirect, "GET", BOARD_URL)
    assert refused.value.code == "providers_closed" and budget.blocked is refused.value
    assert len(lookups) == budget.requests == 1


@pytest.mark.parametrize("hold", ["automation_paused", "recovery_required"])
def test_a_hold_during_the_provider_interval_stops_the_request(
    worker_setup, clock, monkeypatch, hold
):
    """A hold during the last sleep must stop the next request before it is charged."""
    _, service, _ = worker_setup
    service.update_provider(
        "greenhouse", ProviderPatch(expected_version=1, min_interval_seconds=0.5)
    )
    budget = service.http_budget("greenhouse")
    budget.before("GET", BOARD_URL)
    budget.after(200)
    synthetic_resolver(monkeypatch, {"boards-api.greenhouse.io": ["93.184.216.34"]})

    def sleep(seconds):
        """Advance both clocks and put collection on hold just as the interval ends."""
        clock.advance(seconds)
        if clock.elapsed == 0.5:
            hold_collection(service, hold)

    monkeypatch.setattr(policy.time, "monotonic", lambda: clock.elapsed)
    monkeypatch.setattr(policy.time, "sleep", sleep)
    with pytest.raises(DomainError) as refused:
        budget.request(lambda *_args, **_kwargs: pytest.fail("Sent while held."), "GET", BOARD_URL)
    assert refused.value.code == hold and budget.blocked is refused.value
    assert service.providers.get("greenhouse")["runtime"]["total_requests"] == budget.requests == 1


def test_a_recovery_hold_mid_run_requeues_the_task(worker_setup, clock, monkeypatch):
    """A recovery hold requeues a running task at its next request without a failure."""
    _, service, worker = worker_setup
    open_gate(service, "greenhouse")
    task = service.queue_collection(make_source(service)["id"])

    def feed(source):
        """Hold recovery before the request, as a restore starting mid-run does."""
        hold_collection(service, "recovery_required")
        network.HTTP_BUDGET.get().before("GET", BOARD_URL)
        return [posting("1")]

    patch_discovery(monkeypatch, "fetch_postings", feed)
    collect(worker, clock, idle=5)
    held = service.get_task(task["id"])
    assert held["state"] == "queued" and held["result"]["failure_attempts"] == 0
    assert held["result"]["attempt_history"][-1]["reason"] == "recovery_required"


def test_a_pause_mid_run_requeues_the_task_until_resumed(worker_setup, clock, monkeypatch):
    """A pause stops a running task at its next request; it waits without spending a retry."""
    _, service, worker = worker_setup
    service.update_provider("greenhouse", ProviderPatch(expected_version=1, min_interval_seconds=0))
    task = service.queue_collection(make_source(service)["id"])
    attempts = []

    def feed(source):
        """Return one posting; the first attempt pauses automation before its request."""
        attempts.append(clock.elapsed)
        if len(attempts) == 1:
            service.set_automation(True)
        budget = network.HTTP_BUDGET.get()
        budget.before("GET", BOARD_URL)
        budget.after(200)
        return [posting("1")]

    patch_discovery(monkeypatch, "fetch_postings", feed)
    collect(worker, clock, idle=5)
    held = service.get_task(task["id"])
    assert len(attempts) == 1
    assert held["state"] == "queued" and held["result"]["failure_attempts"] == 0
    assert held["result"]["attempt_history"][-1]["reason"] == "automation_paused"
    assert service.providers.get("greenhouse")["runtime"]["total_requests"] == 0

    service.set_automation(False)
    collect(worker, clock, idle=2)
    done = service.get_task(task["id"])
    assert len(attempts) == 2
    assert done["state"] == "succeeded" and done["result"]["failure_attempts"] == 0
    assert done["result"]["created"] == 1


def test_server_cooldown_survives_a_restart_and_holds_every_task(worker_setup, clock, monkeypatch):
    workspace, service, worker = worker_setup
    service.update_provider("greenhouse", ProviderPatch(expected_version=1, min_interval_seconds=0))
    first = service.queue_collection(make_source(service)["id"])
    clock.advance(1)
    second = service.queue_collection(make_source(service, board="second")["id"])
    sent = []

    def feed(source):
        budget = network.HTTP_BUDGET.get()
        budget.before("GET", BOARD_URL)
        sent.append(clock.elapsed)
        if len(sent) == 1:
            budget.after(429, {"Retry-After": "120"})
            return []
        budget.after(200)
        return [posting(source["config"]["board"], source["config"]["board"])]

    patch_discovery(monkeypatch, "fetch_postings", feed)
    collect(worker, clock, idle=3)
    until = (START + timedelta(seconds=121)).isoformat(timespec="microseconds")
    # One throttled response; the second task was held by the gate before any request.
    assert sent == [1]
    for task in (first, second):
        held = service.get_task(task["id"])
        assert held["state"] == "queued" and held["next_run_at"] == until
        assert held["result"]["attempt_history"][-1]["reason"] == "provider_cooldown"
        assert held["result"]["failure_attempts"] == 0

    restarted_workspace, restarted, restarted_worker = open_workspace(workspace.db.path)
    assert restarted.providers.get("greenhouse")["runtime"]["cooldown_until"] == until
    with pytest.raises(ProviderDeferred) as deferred:
        restarted.http_budget("greenhouse").before("GET", BOARD_URL)
    assert deferred.value.next_run_at == until
    collect(restarted_worker, clock, idle=100, owner="worker-b")
    assert sent == [1] and clock.elapsed < 121
    collect(restarted_worker, clock, idle=30, owner="worker-b")
    assert sent == [1, 121, 121]
    assert [restarted.get_task(task["id"])["state"] for task in (first, second)] == [
        "succeeded",
        "succeeded",
    ]
    assert restarted.providers.get("greenhouse")["runtime"]["total_requests"] == 3
    assert titles(restarted_workspace) == ["Engineer example", "Engineer second"]


def test_expired_lease_is_reclaimed_and_stale_work_cannot_overwrite_it(
    worker_setup, clock, monkeypatch
):
    workspace, service, worker = worker_setup
    rival = Worker(workspace)
    source = make_source(service)
    task = service.queue_collection(source["id"])
    attempts = []

    def feed(source):
        attempts.append(clock.elapsed)
        if len(attempts) == 1:
            # The first owner stalls past its 90-second lease without a renewal;
            # a second worker takes the task over and finishes it meanwhile.
            clock.advance(91)
            collect(rival, clock, owner="worker-b")
            assert service.get_task(task["id"])["state"] == "succeeded"
            return [posting("stale")]
        return [posting("current")]

    patch_discovery(monkeypatch, "fetch_postings", feed)
    collect(worker, clock)
    done = service.get_task(task["id"])
    assert attempts == [0, 91]
    assert done["state"] == "succeeded" and done["attempts"] == 2 and done["error"] is None
    assert done["result"]["created"] == 1 and done["result"]["received"] == 1
    # Only the current owner's attempt is recorded and archived.
    assert [entry["attempt"] for entry in done["result"]["attempt_history"]] == [2]
    assert titles(workspace) == ["Engineer current"]
    assert service.get_source(source["id"])["last_error"] is None


def test_exit_at_the_first_posting_commit_keeps_its_count(collection, monkeypatch):
    """Exit before control returns to the collector, bypassing all cleanup."""
    workspace, service = collection
    task = service.queue_collection(make_source(service)["id"])
    script = """
import json, os, sys
from contextlib import contextmanager
from chai.jobs.discovery import DiscoveryService, tasks
from chai.workspace import Workspace

service = DiscoveryService(Workspace(sys.argv[1]))
transaction = service.db.transaction

@contextmanager
def interrupt():
    '''Stop immediately after the transaction inserting the job commits.'''
    with transaction() as conn:
        yield conn
        stored = conn.execute("SELECT 1 FROM jobs").fetchone()
    if stored:
        os._exit(9)

service.db.transaction = interrupt
tasks.fetch_postings = lambda source: [json.loads(sys.argv[2])]
service.run_task(service.claim_task("worker"), "worker")
"""
    child = subprocess.run(
        [sys.executable, "-c", script, workspace.db.path, json.dumps(posting(1))],
        timeout=30,
        check=False,
    )
    assert child.returncode == 9
    service.db.execute("UPDATE tasks SET lease_until=created_at WHERE id=?", (task["id"],))
    claimed = service.claim_task("replacement")
    patch_discovery(monkeypatch, "fetch_postings", lambda source: [posting(1), posting(2)])
    resumed = claimed["payload"].get("observed_identities")
    service.run_task(claimed, "replacement")
    done = service.get_task(task["id"])
    assert done["state"] == "succeeded"
    assert done["result"]["received"] == done["result"]["created"] == 2
    assert done["result"]["existing"] == 0
    assert resumed == [posting(1)["source_key"]]


@pytest.mark.parametrize("count", [1, 24, 25, 26])
def test_streamed_postings_survive_a_lease_loss(worker_setup, clock, monkeypatch, count):
    """Reclaim from another connection before the first collector returns."""
    workspace, service, _ = worker_setup
    task = service.queue_collection(make_source(service)["id"])
    resumed = []

    def feed(source):
        """Replay a changed post and a new one, omitting all other previous posts."""
        if resumed:
            return [{**posting(count), "title": "Baker"}, posting(count + 1)]
        emit(source, *range(1, count + 1))
        clock.advance(91)
        _, replacement, _ = open_workspace(workspace.db.path)
        claimed = replacement.claim_task("worker")
        resumed.append(claimed["payload"].get("observed_identities", []))
        replacement.run_task(claimed, "worker")
        return []

    patch_discovery(monkeypatch, "fetch_postings", feed)
    service.run_task(service.claim_task("worker"), "worker")
    done = service.get_task(task["id"], include_checkpoint=True)
    assert done["state"] == "succeeded" and done["attempts"] == 2
    assert done["result"]["received"] == done["result"]["created"] == count + 1
    assert done["result"]["existing"] == 0
    assert resumed == [sorted(posting(i)["source_key"] for i in range(1, count + 1))]
    assert len(done["payload"]["observed_identities"]) == count + 1
    assert "Baker" in titles(workspace)


def test_stalled_claim_does_not_take_a_newer_attempt_with_the_same_owner(
    worker_setup, clock, monkeypatch
):
    """Reclaim between committing the first lease and reading its private progress."""
    workspace, service, _ = worker_setup
    service.queue_collection(make_source(service)["id"])
    read = service.get_task
    _, rival, _ = open_workspace(workspace.db.path)

    def delayed(task_id, **kwargs):
        """Only the replacement has the right to publish results for attempt two."""
        clock.advance(91)
        assert rival.claim_task("worker")["attempts"] == 2
        return read(task_id, **kwargs)

    monkeypatch.setattr(service, "get_task", delayed)
    assert service.claim_task("worker") is None


@pytest.mark.parametrize("reclaim", [False, True])
def test_expired_attempt_cannot_write_even_under_same_owner(
    worker_setup, clock, monkeypatch, reclaim
):
    """An old callback cannot write another attempt's progress, jobs or final result."""
    workspace, service, _ = worker_setup
    source = make_source(service)
    service.queue_collection(source["id"])
    task = service.claim_task("worker")
    before = []

    def feed(snapshot):
        """Lose the lease after one accepted observation."""
        emit(snapshot, "current")
        clock.advance(91)
        if reclaim:
            service.claim_task("worker")
        before.append(row(service, task["id"]))
        emit(snapshot, "late")
        return []

    patch_discovery(monkeypatch, "fetch_postings", feed)
    service.run_task(task, "worker")
    assert before == [row(service, task["id"])]
    assert titles(workspace) == ["Engineer current"]


def test_retry_cannot_replace_a_newer_success_at_the_same_time(worker_setup, clock, monkeypatch):
    """Retry keeps the original run order even on a frozen clock."""
    _, service, _ = worker_setup
    source = make_source(service)
    old = service.queue_collection(source["id"])

    def interrupt(snapshot):
        """Cancel with one observation still needed by any retry."""
        emit(snapshot, 1)
        service.cancel_task(old["id"])
        return []

    patch_discovery(monkeypatch, "fetch_postings", interrupt)
    service.run_task(service.claim_task("worker"), "worker")
    new = service.queue_collection(source["id"])
    patch_discovery(monkeypatch, "fetch_postings", lambda source: [])
    service.run_task(service.claim_task("worker"), "worker")
    assert service.get_task(new["id"])["state"] == "succeeded"
    service.db.execute("UPDATE sources SET last_error='New error'")
    clock.advance(10)
    service.retry_task(old["id"])
    patch_discovery(monkeypatch, "fetch_postings", lambda source: pytest.fail("Superseded retry"))
    service.run_task(service.claim_task("worker"), "worker")
    discarded = service.get_task(old["id"], include_checkpoint=True)
    assert discarded["state"] == "cancelled" and discarded["result"]["discarded"]
    assert discarded["payload"]["observed_identities"] == [posting(1)["source_key"]]
    assert "observed_identities" not in json.loads(row(service, old["id"])["payload"])
    current = service.get_source(source["id"])
    assert current["last_error"] == "New error" and current["last_run_at"] == clock.stamp(-10)


def test_checkpoint_lease_can_expire_while_waiting_for_a_write(worker_setup, clock, monkeypatch):
    """The worker stores only the checkpoint written before the lease expired."""
    _, service, _ = worker_setup
    service.queue_collection(make_source(service)["id"])
    task = service.claim_task("worker")
    transaction = service.db.transaction

    @contextmanager
    def delayed():
        """Simulate waiting for another writer."""
        with transaction() as connection:
            clock.advance(10)
            yield connection

    def feed(source):
        """Begin the second checkpoint with five seconds left on the lease."""
        source["on_checkpoint"]({"page": 1})
        clock.advance(85)
        with monkeypatch.context() as patch:
            patch.setattr(service.db, "transaction", delayed)
            source["on_checkpoint"]({"page": 2})
        return []

    patch_discovery(monkeypatch, "fetch_postings", feed)
    service.run_task(task, "worker")
    saved = service.get_task(task["id"], include_checkpoint=True)
    assert saved["state"] == "running" and saved["payload"]["checkpoint"] == {"page": 1}


def test_a_late_heartbeat_cannot_revive_or_extend_a_reclaimed_task(worker_setup, clock):
    """Only the live attempt may renew, even when both claims use the same owner."""
    _, service, _ = worker_setup
    service.queue_collection(make_source(service)["id"])
    task = service.claim_task("worker")
    clock.advance(91)
    assert not service.heartbeat(task["id"], "worker", task["attempts"])
    current = service.claim_task("worker")
    clock.advance(1)
    assert not service.heartbeat(task["id"], "worker", task["attempts"])
    assert row(service, task["id"])["lease_until"] == current["lease_until"]


def test_heartbeat_keeps_a_long_task_leased(worker_setup, clock, monkeypatch):
    workspace, service, worker = worker_setup
    rival = Worker(workspace)
    worker.heartbeat_seconds = 0.001
    task = service.queue_collection(make_source(service)["id"])
    beat = threading.Event()
    heartbeat = service.heartbeat

    def observed(task_id, owner, attempt):
        """Wake the test clock after the worker renews its claim."""
        kept = heartbeat(task_id, owner, attempt)
        beat.set()
        return kept

    def renewed(offset):
        expected = (START + timedelta(seconds=offset + 90)).isoformat(timespec="microseconds")
        for _ in range(2000):
            if row(service, task["id"])["lease_until"] == expected:
                return True
            beat.clear()
            if not beat.wait(5):
                break  # no renewal arrived at all
        return False

    def feed(source):
        clock.advance(60)
        assert renewed(60)
        clock.advance(60)
        assert renewed(120)
        # Two minutes in, the original lease would have expired; the renewed one holds.
        assert rival.discovery.claim_task("worker-b", "collect") is None
        return [posting("1")]

    monkeypatch.setattr(service, "heartbeat", observed)
    patch_discovery(monkeypatch, "fetch_postings", feed)
    collect(worker, clock)
    done = service.get_task(task["id"])
    assert done["state"] == "succeeded" and done["attempts"] == 1
    assert row(service, task["id"])["lease_until"] is None
    assert not [thread for thread in threading.enumerate() if thread.name == "chai-lease"]


class Stub:
    """A discovery double for worker loops that need no database."""

    def __init__(self, claims=(), failures=0):
        self.claims, self.failures = list(claims), failures
        self.beats, self.ran, self.cycles = [], [], 0
        self.lost = threading.Event()

    def heartbeat(self, task_id, owner, attempt):
        """Record the exact claim before simulating a failed renewal."""
        self.beats.append((task_id, owner, attempt))
        if len(self.beats) == 1:
            raise RuntimeError("database is locked")
        self.lost.set()
        return False

    def run_task(self, task, owner):
        self.ran.append((task["id"], owner))

    def claim_task(self, owner, kind):
        self.cycles += 1
        if self.cycles <= self.failures:
            raise RuntimeError("database is locked")
        return self.claims.pop(0) if self.claims else None

    def schedule_due(self, stopping):
        self.cycles += 1
        if self.cycles <= self.failures:
            raise RuntimeError("database is locked")


def test_heartbeat_survives_an_error_ends_with_the_lease_and_never_starts_stopped_work(caplog):
    stub = Stub()
    stub.run_task = lambda task, owner: stub.ran.append(stub.lost.wait(5))
    worker = Worker(None, stub)
    worker.heartbeat_seconds = 0.001
    with caplog.at_level(logging.WARNING, logger="chai.worker"):
        worker._run({"id": "task", "attempts": 2}, "owner", threading.Event())
    # One failed renewal is tolerated; a lost lease ends the renewals.
    assert stub.ran == [True]
    assert stub.beats == [("task", "owner", 2)] * 2
    assert "Task heartbeat failed" in caplog.text

    # A stopping worker does not start claimed work.
    idle = Stub()
    stopping = threading.Event()
    stopping.set()
    Worker(None, idle)._run({"id": "task"}, "owner", stopping)
    assert idle.ran == [] and idle.beats == []


def test_worker_loops_survive_a_failed_cycle(clock, caplog):
    stub = Stub(claims=[{"id": "first"}, {"id": "second"}], failures=1)
    worker = Worker(None, stub)
    with caplog.at_level(logging.ERROR, logger="chai.worker"):
        stopping = collect(worker, clock, idle=2)
    # The failed cycle and the empty queue each idle one second; ready work runs back to back.
    assert stub.ran == [("first", "worker-a"), ("second", "worker-a")]
    assert stopping.waits == [1, 1]
    assert "background worker could not complete this cycle" in caplog.text

    scheduler = Stub(failures=1)
    stopping = StopAfterWaits(3, clock)
    with caplog.at_level(logging.ERROR, logger="chai.worker"):
        Worker(None, scheduler)._schedule_loop(stopping)
    assert scheduler.cycles == 3 and stopping.waits == [15, 15, 15]
    assert "scheduler could not complete this cycle" in caplog.text


def test_cancelling_the_run_stops_active_work_for_good(worker_setup, clock, monkeypatch):
    workspace, service, worker = worker_setup
    source = make_source(service)
    task = service.queue_collection(source["id"])
    attempts = []

    def feed(source):
        attempts.append(clock.elapsed)
        emit(source, "1")
        service.cancel_run(task["run_id"])
        with pytest.raises(DomainError) as refused:
            network.HTTP_BUDGET.get().before("GET", BOARD_URL)
        assert refused.value.code == "task_cancelled"
        emit(source, "2")
        pytest.fail("A cancelled run kept collecting.")

    patch_discovery(monkeypatch, "fetch_postings", feed)
    collect(worker, clock, idle=200)
    cancelled = service.get_task(task["id"])
    # The interrupted attempt is neither recorded as a failure nor retried.
    assert attempts == [0]
    assert cancelled["state"] == "cancelled" and cancelled["error"] is None
    assert cancelled["result"]["received"] == 1
    assert "failure_attempts" not in cancelled["result"]
    assert service.get_run(task["run_id"])["state"] == "cancelled"
    assert titles(workspace) == ["Engineer 1"]
    assert service.providers.get("greenhouse")["runtime"]["total_requests"] == 0
    assert service.get_source(source["id"])["last_error"] is None


def test_missed_daily_slots_coalesce_into_one_run(worker_setup, clock, monkeypatch):
    _, service, worker = worker_setup
    schedule = {"kind": "daily", "times": ["06:00", "12:00", "18:00"], "timezone": "UTC"}
    source = make_source(service, enabled=True, schedule=schedule)
    patch_discovery(monkeypatch, "fetch_postings", lambda source: [posting("1")])

    def runs():
        return service.list_runs(source_id=source["id"])["items"]

    # The first check runs at once; the next waits for the following slot.
    collect(worker, clock)
    assert [run["state"] for run in runs()] == ["succeeded"]
    worker._schedule_loop(StopAfterWaits(2, clock))
    assert len(runs()) == 1

    # Two days without a scheduler leave seven elapsed slots.
    clock.advance(2 * 86400 + 5 * 3600 - 30)
    stopping = StopAfterWaits(3, clock)
    worker._schedule_loop(stopping)
    assert stopping.waits == [15, 15, 15]
    assert len(runs()) == 2
    planned = service.get_run(runs()[0]["id"])
    assert planned["planned_at"] == "2026-03-04T12:00:00.000000+00:00"
    assert len(planned["task_ids"]) == 1 and planned["state"] == "queued"

    # A slot that elapses while the run is still active is absorbed by it.
    clock.advance(6 * 3600)
    worker._schedule_loop(StopAfterWaits(1, clock))
    assert len(runs()) == 2
    collect(worker, clock)
    assert service.get_run(planned["id"])["state"] == "succeeded"
    worker._schedule_loop(StopAfterWaits(1, clock))
    assert len(runs()) == 2

    clock.advance(12 * 3600)
    worker._schedule_loop(StopAfterWaits(1, clock))
    assert sorted(service.get_run(run["id"])["planned_at"] for run in runs()) == [
        "2026-03-02T08:00:00.000000+00:00",  # the first check, when the source was created
        "2026-03-04T12:00:00.000000+00:00",
        "2026-03-05T06:00:00.000000+00:00",
    ]


def test_paused_automation_schedules_nothing_until_resumed(worker_setup, clock):
    _, service, worker = worker_setup
    service.update_collection(CollectionWrite(enabled=False, expected_version=0))
    # Default schedule: one run a day. With collection off, a new source queues no first check.
    source = make_source(service, enabled=True)
    paused = make_source(service, board="paused")
    assert service.list_runs()["total"] == 0
    clock.advance(3 * 86400)
    worker._schedule_loop(StopAfterWaits(2, clock))
    assert service.list_runs()["total"] == 0

    service.update_collection(CollectionWrite(enabled=True, expected_version=1))
    worker._schedule_loop(StopAfterWaits(2, clock))
    # One run for the enabled source, however many intervals passed; none for the paused one.
    assert [run["source_id"] for run in service.list_runs()["items"]] == [source["id"]]
    assert service.list_runs(source_id=paused["id"])["total"] == 0

    current = service.get_source(source["id"])
    service.update_source(
        source["id"], SourcePatch(expected_version=current["version"], enabled=False)
    )
    service.cancel_run(service.list_runs()["items"][0]["id"])
    clock.advance(3 * 86400)
    worker._schedule_loop(StopAfterWaits(2, clock))
    assert service.list_runs()["total"] == 1


def test_stop_releases_the_lease_and_a_restart_uses_a_new_owner(tmp_path, monkeypatch):
    workspace, service, worker = open_workspace(tmp_path / "threads.sqlite")
    worker.stop()  # stopping a worker that never started is harmless
    task = service.queue_collection(make_source(service)["id"])
    entered, release, finished = threading.Event(), threading.Event(), threading.Event()
    attempts = []

    def feed(source):
        attempts.append(threading.current_thread().name)
        if len(attempts) == 1:
            entered.set()
            assert release.wait(10)
            return [posting("stale")]
        return [posting("current")]

    run_task = service.run_task

    def observed(claimed, owner):
        run_task(claimed, owner)
        if service.get_task(task["id"])["state"] == "succeeded":
            finished.set()

    patch_discovery(monkeypatch, "fetch_postings", feed)
    monkeypatch.setattr(service, "run_task", observed)
    try:
        worker.start()
        first_owner, first_threads = worker.owner, list(worker.threads)
        worker.start()  # already running: the same threads continue
        assert worker.owner == first_owner and worker.threads == first_threads
        assert [thread.name for thread in first_threads] == [
            "chai-scheduler",
            "chai-collect",
            "chai-updates",
        ]
        assert entered.wait(10)
        assert row(service, task["id"])["lease_owner"] == first_owner

        worker.stop(timeout=0)
        released = row(service, task["id"])
        assert released["state"] == "queued" and released["lease_owner"] is None

        worker.start()
        assert worker.owner != first_owner
        assert finished.wait(10)
        # The interrupted attempt now finishes late; it must not replace the result.
        release.set()
        for thread in first_threads:
            thread.join(timeout=10)
    finally:
        release.set()
        worker.stop()
    assert not any(thread.is_alive() for thread in first_threads + worker.threads)
    done = service.get_task(task["id"])
    assert done["state"] == "succeeded" and done["attempts"] == 2
    assert done["result"]["created"] == 1
    assert [entry["attempt"] for entry in done["result"]["attempt_history"]] == [2]
    assert titles(workspace) == ["Engineer current"]


def test_finished_or_failed_task_returns_freed_memory(monkeypatch):
    from chai import memory

    released = []
    monkeypatch.setattr(memory, "release", lambda: released.append(True))
    stub = Stub()
    stub.run_task = lambda task, owner: stub.ran.append(task["id"])
    Worker(None, stub)._run({"id": "task"}, "owner", threading.Event())

    def fail(task, owner):
        raise RuntimeError("provider failed")

    stub.run_task = fail
    with pytest.raises(RuntimeError):
        Worker(None, stub)._run({"id": "other"}, "owner", threading.Event())
    assert stub.ran == ["task"] and released == [True, True]


def test_scheduler_retries_a_busy_checkpoint(worker_setup, clock):
    """A scheduled cycle clears old file bytes once a reader releases its snapshot."""
    workspace, _, worker = worker_setup
    db = workspace.db
    paper = b"Old paper left in the database"
    db.execute("INSERT INTO blobs VALUES('paper',?,?)", (paper, len(paper)))
    with db.connect() as reader:
        reader.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        reader.execute("BEGIN")
        reader.execute("SELECT * FROM blobs").fetchall()
        db.collect_blobs()
        worker._schedule_loop(StopAfterWaits(1, clock))
        assert paper in db.path.read_bytes()
        reader.rollback()
        worker._schedule_loop(StopAfterWaits(1, clock))
        assert paper not in db.path.read_bytes()
        assert not db.cleanup_pending
