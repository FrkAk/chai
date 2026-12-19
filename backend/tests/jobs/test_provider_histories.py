"""Reconcile a bounded feed and two complete company boards through a collection restart."""

import httpx
import pytest

from chai.jobs import job_changes
from chai.jobs.collectors import company
from chai.jobs.discovery import DiscoveryService, SourceCreate
from chai.workspace import Workspace
from discovery_fixtures import mock_http, open_gate, synthetic_resolver

FEED = "arbeitnow:illustrator"
MOVED = "personio:alder:11"
RELISTED = "personio:alder:12"
ORIGINAL = "greenhouse:kite:21"
TRANSLATION = "greenhouse:kite:22"


def position(number, title, office, text):
    """Build a Personio position with one description."""
    return (
        f"<position><id>{number}</id><name>{title}</name><office>{office}</office>"
        f"<jobDescriptions><jobDescription><value>{text}</value></jobDescription>"
        "</jobDescriptions></position>"
    )


@pytest.mark.parametrize("restart", [False, True], ids=["continuous", "reopened"])
def test_provider_histories(collection, discovery_clock, monkeypatch, restart):
    """Resume a pending translation, reconcile omissions and replay the restored boards."""
    workspace, service = collection
    clock = discovery_clock
    monkeypatch.setattr(company, "now", clock.stamp)
    monkeypatch.setattr(job_changes, "now", clock.stamp)
    synthetic_resolver(monkeypatch, {})
    open_gate(service, "arbeitnow", "personio", "greenhouse")

    illustrator = {
        "slug": "illustrator",
        "company_name": "Birch Maps",
        "title": "Illustrator",
        "location": "Bremen, Germany",
        "url": "https://example.org/illustrator",
        "description": "Draw maps for cycling guides.",
    }
    feed = [illustrator]
    trainee = position(12, "Logistics Apprentice", "Kiel", "Track incoming shipments.")
    positions = [position(11, "Planner", "Bonn", "Plan routes."), trainee]
    original = {
        "id": 21,
        "internal_job_id": 20,
        "title": "Editor",
        "language": "en",
        "absolute_url": "https://example.org/editor",
        "content": "Edit new travel guides.",
    }
    posts = [original]
    detail_reads = 0

    def send(request):
        """Serve only these synthetic snapshots and the translation detail."""
        nonlocal detail_reads
        match request.url.path:
            case "/api/job-board-api":
                return httpx.Response(200, json={"data": feed})
            case "/xml":
                if positions is None:
                    return httpx.Response(502)
                return httpx.Response(
                    200, text=f"<workzag-jobs>{''.join(positions)}</workzag-jobs>"
                )
            case "/v1/boards/kite/jobs":
                return httpx.Response(200, json={"jobs": posts})
            case "/v1/boards/kite/offices":
                return httpx.Response(200, json={"offices": []})
            case "/v1/boards/kite/jobs/22":
                detail_reads += 1
                detail = {} if detail_reads == 1 else {"content": "Redigiere neue Reiseführer."}
                return httpx.Response(200, json=detail)
        pytest.fail(f"Unexpected request to {request.url}")

    mock_http(monkeypatch, send)

    def source(name, kind, **config):
        """Create a source and keep its ID across service restarts."""
        return service.create_source(SourceCreate(name=name, kind=kind, config=config))["id"]

    arbeitnow = source("Arbeitnow", "arbeitnow", max_pages=1)
    personio = source("Alder", "personio", board="alder")
    greenhouse = source("Kite", "greenhouse", board="kite")

    def attempt(queued, *keys, created=0, state="succeeded"):
        """Run the expected task once and reconcile persisted observations with run counts."""
        claimed = service.claim_task("test", "collect")
        assert claimed and claimed["id"] == queued["id"]
        assert claimed["run_id"] == queued["run_id"]
        service.run_task(claimed, "test")
        task = service.get_task(queued["id"], include_checkpoint=True)
        run = service.get_run(queued["run_id"])
        assert task["state"] == run["state"] == state, task
        assert task["payload"].get("observed_identities", []) == sorted(keys)
        assert task["result"]["http_requests"] > 0
        for counts in (task["result"], run["counts"]):
            assert counts["received"] == len(keys)
            assert counts["created"] == created
            assert counts["existing"] == len(keys) - created
            assert counts["invalid"] == 0
        return task

    def observations():
        """Read the identity, ownership and sighting history of every archived posting."""
        rows = workspace.db.all(
            "SELECT identity,id,job_id,source_id,first_seen_at,last_seen_at,unlisted_at "
            "FROM postings"
        )
        return {row["identity"]: row for row in rows}

    attempt(service.queue_collection(arbeitnow), FEED, created=1)
    attempt(service.queue_collection(personio), MOVED, RELISTED, created=2)
    attempt(service.queue_collection(greenhouse), ORIGINAL, created=1)
    seeded = observations()
    assert {key: row["source_id"] for key, row in seeded.items()} == {
        FEED: arbeitnow,
        MOVED: personio,
        RELISTED: personio,
        ORIGINAL: greenhouse,
    }
    assert {row["first_seen_at"] for row in seeded.values()} == {clock.stamp()}
    assert len({row["job_id"] for row in seeded.values()}) == 4
    editor = seeded[ORIGINAL]["job_id"]
    planner = seeded[MOVED]["job_id"]
    assert workspace.get_job(planner)["location"] == "Bonn"

    clock.advance(60)
    posts.append(
        {
            "id": 22,
            "internal_job_id": 20,
            "title": "Redakteur",
            "language": "de",
            "absolute_url": "https://example.org/redakteur",
        }
    )
    queued = service.queue_collection(greenhouse)
    pending = attempt(queued, ORIGINAL, state="queued")
    assert detail_reads == 1 and pending["result"]["pending_descriptions"] == 1
    assert pending["payload"]["checkpoint"]["pending_details"] == 1
    assert set(observations()) == set(seeded)
    assert workspace.resolve_jobs({"source_key": TRANSLATION})["total"] == 0
    assert workspace.list_jobs()["total"] == 4

    if restart:
        workspace = Workspace(workspace.db.path)
        service = DiscoveryService(workspace)
        workspace.discovery = service
        stored = service.get_task(queued["id"], include_checkpoint=True)
        assert stored["payload"] == pending["payload"]
    # Only the checkpoint still lists the translation when its detail becomes available.
    translation = posts.pop()
    clock.advance(1)
    resumed = attempt(queued, ORIGINAL, TRANSLATION)
    assert detail_reads == 2 and resumed["result"]["pending_descriptions"] == 0
    after_translation = observations()
    assert all(row["unlisted_at"] is None for row in after_translation.values())
    translated = after_translation[TRANSLATION]
    assert translated["first_seen_at"] == clock.stamp()
    assert translated["source_id"] == greenhouse and translated["job_id"] == editor
    (job,) = workspace.resolve_jobs({"source_key": "greenhouse:kite:job:20"})["items"]
    assert job["id"] == editor and workspace.get_job(editor)["posting"] == original["content"]

    # A complete board can unlist a missing job. A bounded page cannot.
    clock.advance(60)
    feed = []
    moved = position(11, "Planner", "Hamburg", "Plan ferry routes.")
    positions = [moved]
    omitted = attempt(service.queue_collection(arbeitnow))
    assert service.get_run(omitted["run_id"])["partial"]
    updated = attempt(service.queue_collection(personio), MOVED)
    assert updated["result"]["unlisted"] == 1
    changed = workspace.get_job(planner)
    assert (changed["location"], changed["posting"]) == ("Hamburg", "Plan ferry routes.")
    after_move = observations()
    assert after_move == {
        FEED: seeded[FEED],
        MOVED: {**seeded[MOVED], "last_seen_at": clock.stamp()},
        RELISTED: {**seeded[RELISTED], "unlisted_at": clock.stamp()},
        ORIGINAL: after_translation[ORIGINAL],
        TRANSLATION: translated,
    }

    positions = None
    clock.advance(60)
    failed = service.queue_collection(personio)
    for state in ("queued", "queued", "failed"):
        attempt(failed, state=state)
        assert observations() == after_move
        clock.advance(60)
    status = service.get_source(personio)
    assert status["last_outcome"] == "failed" and "502" in status["last_error"]

    feed = [illustrator]
    positions = [moved, trainee]
    posts.insert(0, translation)
    for _ in range(2):
        clock.advance(60)
        attempt(service.queue_collection(arbeitnow), FEED)
        attempt(service.queue_collection(personio), MOVED, RELISTED)
        attempt(service.queue_collection(greenhouse), ORIGINAL, TRANSLATION)
        assert observations() == {
            key: {**row, "last_seen_at": clock.stamp(), "unlisted_at": None}
            for key, row in {**seeded, TRANSLATION: translated}.items()
        }
        assert workspace.list_jobs()["total"] == 4
        assert workspace.get_job(editor)["posting"] == original["content"]
        replayed = workspace.get_job(planner)
        assert (replayed["location"], replayed["posting"]) == ("Hamburg", "Plan ferry routes.")
        status = service.get_source(personio)
        assert status["last_outcome"] == "succeeded" and status["last_error"] is None
