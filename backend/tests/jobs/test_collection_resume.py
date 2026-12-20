"""Acquisition resumes after bounded batches without refetching listing pages."""

import json

import httpx
import pytest

from chai.errors import DomainError
from chai.jobs import job_changes
from chai.jobs.collectors import company, policy, sites
from chai.jobs.collectors.policy import (
    ProviderBudget,
    ProviderDeferred,
    ProviderPatch,
    ProviderStore,
)
from chai.jobs.discovery import SourceCreate, SourcePatch, network
from chai.jobs.discovery.feeds import html_text
from chai.store.operations import restore_database
from chai.workspace import Workspace
from discovery_fixtures import mock_http, open_gate, patch_discovery
from jobs.test_collection_runs import make_source, pending_observations, run_next
from jobs.test_company_boards import greenhouse_board, greenhouse_jobs
from jobs.test_managed_sources import confirm, confirmed_board, proposal
from test_worker import posting


@pytest.mark.parametrize(
    ("failure", "state"),
    [("expired", "running"), ("invalid", "succeeded"), ("detail", "queued"), ("counts", "failed")],
)
def test_rejected_posting_keeps_only_committed_progress(
    collection, discovery_clock, monkeypatch, failure, state
):
    """Fail after an insert and check both the archive and the attempt's failure history."""
    workspace, service = collection
    task = service.queue_collection(make_source(service)["id"])
    signals = job_changes.store_text_signals
    duplicate = workspace.signals.after_ingest
    checked = []
    first, second = posting(1), posting(2)

    def write_signals(conn, job_id, job, stamp):
        """Break the second write after the job and its text signals exist."""
        signals(conn, job_id, job, stamp)
        if job["source_key"] == second["source_key"]:
            if failure == "expired":
                discovery_clock.advance(91)
            if failure == "invalid":
                raise DomainError(422, "invalid", "Invalid posting.")

    def after_ingest(job_id):
        """Check duplicates only for committed jobs, with their counts already visible."""
        checked.append(service.get_task(task["id"])["result"].get("received"))
        duplicate(job_id)

    def feed(source):
        """The second job needs a detail stamp in the same transaction."""
        source["detail_checks"] = {second["source_key"]: discovery_clock.stamp()}
        return [first, second]

    if failure == "detail":
        workspace.db.execute(
            "CREATE TRIGGER reject_detail BEFORE INSERT ON posting_details "
            "BEGIN SELECT RAISE(ABORT,'detail'); END"
        )
    if failure == "counts":
        workspace.db.execute(
            "CREATE TRIGGER reject_count BEFORE UPDATE OF result ON tasks "
            "WHEN NEW.state='running' AND json_extract(NEW.result,'$.received')=2 "
            "BEGIN SELECT RAISE(IGNORE); END"
        )
    monkeypatch.setattr(job_changes, "store_text_signals", write_signals)
    monkeypatch.setattr(workspace.signals, "after_ingest", after_ingest)
    patch_discovery(monkeypatch, "fetch_postings", feed)
    run_next(service)
    saved = service.get_task(task["id"], include_checkpoint=True)
    assert saved["state"] == state
    assert saved["result"]["created"] == 1
    keys = [first["source_key"]]
    if failure == "invalid":
        keys.append(second["source_key"])
    assert saved["result"]["invalid"] == int(failure == "invalid")
    assert saved["result"]["received"] == len(keys)
    assert saved["payload"]["observed_identities"] == keys
    assert checked == [1]
    assert workspace.list_jobs()["total"] == 1
    assert workspace.db.all("SELECT * FROM posting_details") == []
    assert workspace.db.one("SELECT count(*) n FROM events WHERE kind='job_added'")["n"] == 1
    assert workspace.db.all("SELECT duplicate_checked FROM job_signals") == [
        {"duplicate_checked": 1}
    ]


def test_rejected_conflict_update_cannot_extend_failure_history(collection, monkeypatch):
    """The failure handler must not see the rolled-back append to the conflict list."""
    workspace, service = collection
    task = service.queue_collection(make_source(service)["id"])
    workspace.ingest_job(posting(1))
    other = workspace.ingest_job(posting(2))
    workspace.db.execute(
        "INSERT INTO job_identities VALUES(?,?)", (posting(1)["source_key"], other["id"])
    )
    workspace.db.execute(
        "CREATE TRIGGER reject_conflict BEFORE UPDATE OF result ON tasks "
        "WHEN NEW.state='running' AND json_extract(NEW.result,'$.conflict_count')=2 "
        "BEGIN SELECT RAISE(ABORT,'conflict'); END"
    )
    patch_discovery(monkeypatch, "fetch_postings", lambda source: [posting(1), posting(1)])
    saved = run_next(service)
    assert saved["id"] == task["id"] and saved["state"] == "queued"
    result = saved["result"]
    assert result["invalid"] == result["received"] == result["conflict_count"] == 1
    assert [entry["source_key"] for entry in result["identity_conflicts"]] == [
        posting(1)["source_key"]
    ]


def test_restore_preserves_pending_observations(collection, monkeypatch, tmp_path):
    """Continue a checkpoint after backup, recovery and an explicit retry."""
    workspace, service = collection
    task = service.queue_collection(make_source(service)["id"])
    first, second = posting(1), posting(2)

    def feed(source):
        """Checkpoint both posts and leave more work for a later attempt."""
        source["on_item"](first)
        source["on_item"](second)
        source["on_checkpoint"]({"page": 2, "complete": False, "pending_details": ["3"]})
        return []

    patch_discovery(monkeypatch, "fetch_postings", feed)
    assert run_next(service)["state"] == "queued"
    assert len(pending_observations(workspace, task["id"])) == 2
    backup = tmp_path / "checkpoint.sqlite"
    workspace.db.backup(backup)
    restore_database(workspace, backup)
    assert service.get_task(task["id"])["state"] == "cancelled"
    with pytest.raises(DomainError) as held:
        service.retry_task(task["id"])
    assert held.value.code == "recovery_required"
    service.complete_recovery()
    service.retry_task(task["id"])
    claimed = service.claim_task("owner")
    keys = [first["source_key"], second["source_key"]]
    assert claimed["payload"]["observed_identities"] == keys
    assert claimed["payload"]["checkpoint"]["page"] == 2
    assert claimed["result"]["pending_descriptions"] == 1
    stored = workspace.db.one("SELECT payload FROM tasks WHERE id=?", (task["id"],))
    assert "observed_identities" not in json.loads(stored["payload"])

    def finish(source):
        """Replay both identities and complete a pending post."""
        source["on_checkpoint"]({"complete": True})
        return [first, second, posting(3)]

    patch_discovery(monkeypatch, "fetch_postings", finish)
    service.run_task(claimed, "owner")
    done = service.get_task(task["id"], include_checkpoint=True)
    assert done["state"] == "succeeded"
    assert done["result"]["received"] == done["result"]["created"] == 3
    assert done["result"]["existing"] == done["result"]["pending_descriptions"] == 0
    assert done["payload"]["observed_identities"] == keys + [posting(3)["source_key"]]
    assert not pending_observations(workspace, task["id"])


def test_company_details_continue_without_relisting_or_refetching_completed_bodies():
    checkpoint, requests = {}, []
    remaining = [1]
    source = {
        "name": "Example",
        "kind": "greenhouse",
        "config": {"board": "example"},
        "checkpoint": checkpoint,
    }

    def request(url, **kwargs):
        if not url.endswith(("/jobs?content=true", "/offices")):
            if not remaining[0]:
                raise ProviderDeferred("greenhouse", "collection_batch")
            remaining[0] -= 1
        requests.append(url)
        if url.endswith("/jobs?content=true"):
            return json.dumps(
                {
                    "jobs": [
                        {"id": i, "title": "Engineer", "absolute_url": f"https://example.com/{i}"}
                        for i in range(1, 4)
                    ]
                }
            ).encode()
        return json.dumps({"content": "<p>Build reliable applications.</p>"}).encode()

    first = company.collect(source, request, html_text)
    assert sum(bool(row["posting"]) for row in first) == 1
    assert checkpoint["pending_details"] == 2 and not checkpoint["complete"]
    remaining[0] = 1
    second = company.collect(source, request, html_text)
    assert sum(bool(row["posting"]) for row in second) == 2
    remaining[0] = 1
    final = company.collect(source, request, html_text)
    assert all(row["posting"] for row in final) and checkpoint["complete"]
    assert len(requests) == 5 and len(set(requests)) == 5
    assert "responses" not in checkpoint


def test_empty_description_retries_are_finite_and_keep_a_partial_result():
    checkpoint, calls = {}, []

    def request(url, **kwargs):
        calls.append(url)
        return (
            b'{"jobs":[{"id":1,"title":"Engineer"}]}'
            if url.endswith("/jobs?content=true")
            else b"{}"
        )

    source = {
        "name": "Example",
        "kind": "greenhouse",
        "config": {"board": "example"},
        "checkpoint": checkpoint,
    }
    for _ in range(3):
        rows = company.collect(source, request, html_text)
    assert checkpoint["complete"] and checkpoint["unavailable_descriptions"] == 1
    assert len(calls) == 5 and rows[0]["metadata"]["description_status"] == "unavailable"


def test_linkedin_description_budget_resumes_metadata_checkpoint(tmp_path, monkeypatch):
    import chai._vendor.sites.linkedin as provider

    monkeypatch.setattr(policy, "REQUEST_BATCH_SIZE", 3)
    store = ProviderStore(Workspace(tmp_path / "resume.sqlite").db)
    store.update(
        "linkedin",
        ProviderPatch(expected_version=1, min_interval_seconds=0),
    )
    calls = []
    cards = "".join(
        f'<div class="base-search-card" data-entity-urn="urn:li:jobPosting:{i}"><h3 class="base-search-card__title">Engineer</h3><h4 class="base-search-card__subtitle">Example</h4><span class="job-search-card__location">New York, NY</span></div>'
        for i in range(15)
    )

    class Response:
        status_code = 200

        def __init__(self, url, text):
            self.url, self.text = url, text

    class Session:
        def __init__(self, budget):
            self.budget = budget

        def get(self, url, **kwargs):
            self.budget.before("GET", url)
            calls.append(url)
            return Response(
                url,
                "".join(
                    cards.split("</div>")[
                        int(kwargs.get("params", {}).get("start", 0)) : int(
                            kwargs.get("params", {}).get("start", 0)
                        )
                        + 10
                    ]
                )
                if "seeMore" in url
                else '<div class="show-more-less-html__markup">Build reliable software and APIs.</div>',
            )

        def close(self):
            pass

    monkeypatch.setattr(
        provider, "create_session", lambda *args, transport=None, **kwargs: Session(transport)
    )
    source = {"checkpoint": {}}
    config = {"query": "engineer", "providers": ["linkedin"], "results_wanted": 15}
    for batch in range(6):
        rows, _ = sites.collect(
            config,
            "linkedin",
            ProviderBudget(store, "linkedin"),
            html_text=html_text,
            source=source,
        )
    assert source["checkpoint"]["complete"]
    assert len(rows) == 15 and all(row["posting"] for row in rows)
    assert sum("seeMore" in url for url in calls) == 2 and len(calls) == 17


def test_workday_page_resume_reuses_prior_pages_after_provider_deferral():
    from chai.jobs.collectors.policy import ProviderDeferred

    calls, checkpoint = [], {}
    blocked = True

    def request(url, *, body=None, **kwargs):
        nonlocal blocked
        if body is None:
            return b'{"jobPostingInfo":{"jobDescription":"Build APIs"}}'
        offset = body["offset"]
        calls.append(offset)
        if offset == 20 and blocked:
            blocked = False
            raise ProviderDeferred("workday", "provider_cooldown")
        rows = [
            {"title": "Engineer", "externalPath": f"/job/{i}", "locationsText": "Canada"}
            for i in range(offset, min(offset + 20, 21))
        ]
        return json.dumps({"jobPostings": rows}).encode()

    source = {
        "name": "Example",
        "kind": "workday",
        "config": {
            "board": "example.wd1.myworkdayjobs.com/careers",
            "max_candidates": 40,
        },
        "checkpoint": checkpoint,
    }
    first = company.collect(source, request, html_text)
    assert len(first) == 20 and not checkpoint["complete"]
    final = company.collect(source, request, html_text)
    assert len(final) == 21 and checkpoint["complete"]
    assert calls == [0, 20, 20]


def test_managed_collection_is_held_without_blocking_a_manual_check(collection, monkeypatch):
    """The switch holds the scheduled slot until resumed. It leaves manual work alone."""
    _, service = collection
    service.set_collection_switch(0, False)
    source_id = confirmed_board(service, monkeypatch)
    (scheduled,) = service.list_tasks()["items"]
    manual = service.queue_collection(make_source(service)["id"])
    assert service.claim_task("owner")["id"] == manual["id"]
    assert service.claim_task("owner") is None
    assert service.get_task(scheduled["id"]) == scheduled
    service.set_collection_switch(1, True)
    service.update_provider("greenhouse", ProviderPatch(expected_version=2, enabled=False))
    assert service.claim_task("owner") is None
    assert service.get_task(scheduled["id"]) == scheduled
    service.update_provider("greenhouse", ProviderPatch(expected_version=3, enabled=True))
    assert service.claim_task("owner")["source_id"] == source_id
    service.schedule_due()
    assert service.list_runs(source_id=source_id)["total"] == 1


@pytest.mark.parametrize(
    "damage",
    [
        "UPDATE tasks SET payload=json_set(payload,'$.manual',json('true'))",
        "UPDATE tasks SET payload=json_set(payload,'$.provider','manual')",
        "UPDATE tasks SET payload=json_set(payload,'$.source_version',json('true'))",
        "UPDATE tasks SET payload=json_remove(payload,'$.run_id')",
        "UPDATE tasks SET source_id=NULL",
        "UPDATE collection_runs SET source_id=NULL",
        "UPDATE collection_runs SET source_snapshot=json_set(source_snapshot,'$.config.board','other')",
        "UPDATE collection_runs SET overrides='{\"max_results\":42}'",
        "UPDATE sources SET enabled=0",
        "UPDATE sources SET config=json_set(config,'$.board','other')",
    ],
)
def test_corrupt_managed_checks_cannot_be_claimed(collection, monkeypatch, damage):
    """A managed invocation is never trusted solely on the evidence of its payload."""
    workspace, service = collection
    confirmed_board(service, monkeypatch)
    workspace.db.execute(damage)
    assert service.claim_task("worker") is None
    assert workspace.db.one("SELECT state FROM tasks")["state"] == "cancelled"


@pytest.mark.parametrize(
    "stage", ["claim", "before_charge", "lookup", "checkpoint", "observation", "finish"]
)
def test_managed_hold_stops_progress_at_every_boundary(collection, monkeypatch, stage):
    """A hold after a lease prevents further writes, including validator completion."""
    workspace, service = collection
    confirmed_board(service, monkeypatch)
    claimed = service.claim_task("worker")
    sent = []
    calls = []
    budget = policy.ProviderBudget.before

    def stop():
        """Freeze only scheduled work."""
        service.set_collection_switch(0, False)

    def before(self, method, url):
        """Close the switch between the preflight and the reservation transaction."""
        if stage == "before_charge":
            original = self.store.db.transaction

            def intercept():
                """Have the owner's transaction win the lock."""
                monkeypatch.setattr(self.store.db, "transaction", original)
                stop()
                return original()

            monkeypatch.setattr(self.store.db, "transaction", intercept)
        return budget(self, method, url)

    def lookup(url):
        """Simulate a pause while resolving the permitted URL before a pooled send."""
        calls.append(url)
        if stage == "lookup":
            stop()
        return url

    def collect(source):
        """Cover both intermediate callbacks and a returned complete listing."""
        if stage in ("claim", "before_charge", "lookup"):
            network.fetch_bytes(
                "https://boards-api.greenhouse.io/v1/boards/example-care/jobs?content=true"
            )
        else:
            stop()
            if stage == "checkpoint":
                source["on_checkpoint"]({"page": 2})
            if stage == "observation":
                source["on_item"](posting(1))
            source["listed_keys"] = []
            source["checkpoint"] = {"validators": {"url": {"etag": "unchecked"}}}
        return []

    if stage == "claim":
        stop()
    monkeypatch.setattr(policy.ProviderBudget, "before", before)
    monkeypatch.setattr(network, "public_url", lookup)
    mock_http(monkeypatch, lambda request: sent.append(request) or httpx.Response(200))
    patch_discovery(monkeypatch, "fetch_postings", collect)
    service.run_task(claimed, "worker")
    saved = service.get_task(claimed["id"], include_checkpoint=True)
    assert not sent and len(calls) == int(stage == "lookup")
    assert service.providers.get("greenhouse")["runtime"]["total_requests"] == int(
        stage == "lookup"
    )
    assert saved["state"] == "queued" and not saved["lease_owner"]
    assert saved["result"] == {} and "checkpoint" not in saved["payload"]
    assert workspace.list_jobs()["total"] == 0


@pytest.mark.parametrize(
    ("method", "url"),
    [
        ("POST", "https://www.arbeitnow.com/api/job-board-api?page=1"),
        ("GET", "https://www.arbeitnow.com/api/job-board-api?page=3"),
        ("GET", "https://www.arbeitnow.com/api/job-board-api?page=1&proxy=true"),
        ("GET", "https://www.arbeitnow.com/api/job-board-api?other=1"),
        ("GET", "http://www.arbeitnow.com/api/job-board-api?page=1"),
        ("GET", "https://www.arbeitnow.com:8080/api/job-board-api?page=1"),
        ("GET", "https://www.arbeitnow.com/other?page=1"),
        ("GET", "https://example.org/api/job-board-api?page=1"),
    ],
)
def test_managed_requests_require_the_released_method_and_exact_url(
    collection, monkeypatch, method, url
):
    """Reject an unintended target before even the first DNS check or reservation."""
    _, service = collection
    confirm(service, proposal(service, kinds=["arbeitnow"]))

    def wrong_request(source):
        """Exercise the actual HTTPX path through the worker's context budget."""
        network.fetch_bytes(url, method=method)
        return []

    monkeypatch.setattr(network, "public_url", lambda *_: pytest.fail("Unexpected lookup"))
    mock_http(monkeypatch, lambda *_: pytest.fail("Unexpected send"))
    patch_discovery(monkeypatch, "fetch_postings", wrong_request)
    done = run_next(service)
    assert done["state"] == "failed"
    assert done["result"]["attempt_history"][0]["reason"] == "managed_destination"
    assert service.providers.get("arbeitnow")["runtime"]["total_requests"] == 0


def test_managed_collection_persists_only_authorized_sightings(
    collection, monkeypatch, discovery_clock
):
    """A successful two-page read keeps unknown facts, and a paste cannot renew an observation."""
    workspace, service = collection
    open_gate(service, "arbeitnow")
    service.set_automation(True)
    confirm(service, proposal(service, kinds=["arbeitnow"]))
    assert service.claim_task("owner") is None
    discovery_clock.advance(3 * 86400)
    service.set_automation(False)
    seen = []

    def respond(request):
        """Offer a role per page and an unrelated pagination link."""
        seen.append(str(request.url))
        title = "Pflegefachkraft" if len(seen) == 1 else "Baker"
        row = {
            "slug": str(len(seen)),
            "title": title,
            "description": "Join our team.",
            "company_name": "Example",
            "url": f"https://example.org/jobs/{len(seen)}",
        }
        return httpx.Response(
            200, json={"data": [row], "links": {"next": "https://other.example.org"}}
        )

    mock_http(monkeypatch, respond)
    done = run_next(service)
    assert done["state"] == "succeeded" and done["result"]["created"] == 2
    assert seen == [f"https://www.arbeitnow.com/api/job-board-api?page={page}" for page in [1, 2]]
    jobs = workspace.db.all("SELECT title,metadata FROM jobs")
    assert {row["title"] for row in jobs} == {"Baker", "Pflegefachkraft"}
    assert all(json.loads(row["metadata"])["salary"] is None for row in jobs)
    assert workspace.db.all("SELECT DISTINCT source_id FROM postings") == [
        {"source_id": done["source_id"]}
    ]
    before = workspace.db.all("SELECT * FROM postings ORDER BY id")
    workspace.ingest_job({"posting": "My own note.", "source_key": "arbeitnow:1"})
    assert workspace.db.all("SELECT * FROM postings ORDER BY id") == before
    service.schedule_due()
    assert service.list_runs()["total"] == 1
    discovery_clock.advance(3600)
    service.schedule_due()
    assert service.list_tasks(state="queued")["total"] == 1


def test_a_manual_claim_cannot_substitute_a_managed_run(collection, monkeypatch):
    """Reject a changed in-memory invocation before resolving the substituted provider."""
    _, service = collection
    confirmed_board(service, monkeypatch)
    (scheduled,) = service.list_tasks()["items"]
    service.set_collection_switch(0, False)
    service.queue_collection(make_source(service)["id"])
    manual = service.claim_task("owner")
    manual["run_id"] = scheduled["run_id"]
    patch_discovery(monkeypatch, "fetch_postings", lambda *_: pytest.fail("Borrowed another run"))
    service.run_task(manual, "owner")
    assert service.get_task(manual["id"])["state"] == "cancelled"
    assert service.get_task(scheduled["id"])["state"] == "queued"


def test_managed_and_manual_watches_renew_the_same_board_postings(collection, monkeypatch):
    """A confirmed board and its manual replacement share sightings in both directions."""
    workspace, service = collection
    managed_id = confirmed_board(service, monkeypatch)
    first, second = greenhouse_jobs(2)["jobs"]
    for row in (first, second):
        row["absolute_url"] = row["absolute_url"].replace("/example/", "/example-care/")
    board = {"jobs": {"jobs": [first]}, "etag": None}
    greenhouse_board(monkeypatch, board)

    history = "SELECT job_id,identity,last_seen_at,unlisted_at FROM postings ORDER BY identity"

    def sightings():
        """Read the board's sightings after a successful collector check."""
        assert run_next(service)["state"] == "succeeded"
        return workspace.db.all(history)

    (original,) = sightings()
    manual = service.create_source(
        SourceCreate(
            name="Example", kind="greenhouse", config={"board": "example-care"}, enabled=True
        )
    )
    assert not service.get_source(managed_id)["enabled"]
    board["jobs"]["jobs"] = [second]
    missing, other = sightings()
    assert missing["unlisted_at"] and not other["unlisted_at"]
    workspace.ingest_job(
        {
            "posting": "Personal notes.",
            "source_key": original["identity"],
            "source_id": manual["id"],
        },
        metadata_origin="provider",
    )
    assert workspace.db.all(history) == [missing, other]
    board["jobs"]["jobs"] = [first, second]
    service.queue_collection(manual["id"])
    renewed, seen = sightings()
    assert (
        renewed["job_id"] == original["job_id"]
        and renewed["last_seen_at"] > original["last_seen_at"]
    )
    assert seen["job_id"] == other["job_id"] and not (renewed["unlisted_at"] or seen["unlisted_at"])

    service.update_source(
        manual["id"],
        SourcePatch(expected_version=manual["version"], enabled=False, config={"board": "other"}),
    )
    confirm(service, proposal(service, kinds=["greenhouse"]))
    again, restored = sightings()
    assert again["last_seen_at"] > renewed["last_seen_at"]
    assert restored["job_id"] == other["job_id"] and restored["last_seen_at"] > seen["last_seen_at"]
    assert not (again["unlisted_at"] or restored["unlisted_at"])
