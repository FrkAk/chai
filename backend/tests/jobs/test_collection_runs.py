"""Collection runs: saved settings, schedules, resumable tasks, refreshes and failures."""

import socket
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from pydantic import ValidationError

from chai.common import encode, new_id, now
from chai.errors import DomainError
from chai.jobs.collectors.policy import ProviderDeferred
from chai.jobs.discovery import (
    CollectionWrite,
    DiscoveryService,
    SourceBulk,
    SourceCreate,
    SourcePatch,
    network,
    runs,
)
from chai.jobs.discovery.models import SourcesSave
from chai.jobs.scheduling import next_due, schedule_adapter
from chai.store.retention import observation_range
from discovery_fixtures import mock_http, open_gate, patch_discovery


def make_source(service, **changes):
    return service.create_source(
        SourceCreate(
            name="Example board", kind="greenhouse", config={"board": "example"}, **changes
        )
    )


def run_next(service):
    task = service.claim_task("worker", "collect")
    assert task
    service.run_task(task, "worker")
    return service.get_task(task["id"])


def queued(service, source_id=None):
    return service.list_tasks(state="queued", source_id=source_id)["items"]


def pending_observations(workspace, task_id):
    """Read only the temporary identity rows owned by this task."""
    return workspace.db.all(
        "SELECT key,data FROM settings WHERE key>=? AND key<?", observation_range(task_id)
    )


@pytest.mark.parametrize(
    ("fields", "minutes"),
    [
        ({"url": "https://jobs.lever.co/example"}, 60),
        ({"kind": "rss", "url": "https://example.org/jobs.xml"}, 60),
        ({"kind": "arbeitnow"}, 60),
        ({"kind": "hnhiring"}, 60),
        ({"kind": "sites", "config": {"query": "plumber", "country": "germany"}}, 180),
    ],
)
def test_new_sources_follow_their_kind_when_no_schedule_is_given(collection, fields, minutes):
    """A batch preserves an omitted schedule until the kind is known."""
    _, service = collection
    result = service.save_sources(SourcesSave(items=[{"name": "Example", **fields}]))
    assert result["failed"] == 0
    [source] = service.list_sources()["items"]
    assert source["schedule"] == {"kind": "interval", "minutes": minutes}


def test_a_bad_kind_reports_only_the_kind():
    """The omitted schedule is not an error of its own."""
    with pytest.raises(ValidationError) as error:
        SourceCreate(name="Example", kind="unknown")
    assert [item["loc"] for item in error.value.errors()] == [("kind",)]


def test_a_bad_schedule_is_reported_once_at_its_field():
    """The optional default adds no second error or union branch to the path."""
    with pytest.raises(ValidationError) as error:
        SourceCreate(name="Example", schedule={"kind": "interval", "minutes": 5})
    assert [item["loc"] for item in error.value.errors()] == [("schedule", "interval", "minutes")]


@pytest.mark.parametrize(
    "schedule",
    [
        {"kind": "interval", "minutes": 1440},
        {"kind": "daily", "times": ["08:30"], "timezone": "Europe/Berlin"},
    ],
)
def test_an_explicit_schedule_survives_creation_and_edits(collection, schedule):
    """Changing the name leaves the owner's schedule alone."""
    _, service = collection
    source = make_source(service, schedule=schedule)
    assert source["schedule"] == schedule
    patch = SourcePatch(expected_version=source["version"], name="Renamed")
    assert service.update_source(source["id"], patch)["schedule"] == schedule


def test_a_new_or_enabled_source_checks_at_once_and_a_paused_one_waits(collection):
    _, service = collection
    paused = make_source(service)
    assert queued(service) == [] and service.list_runs()["total"] == 0
    enabled = make_source(service, enabled=True)
    assert enabled["schedule"] == {"kind": "interval", "minutes": 60}
    [task] = queued(service)
    assert task["source_id"] == enabled["id"] and not task["payload"]["manual"]
    soon = datetime.fromisoformat(enabled["next_run_at"]) - datetime.now(UTC)
    assert soon.total_seconds() < 60
    # Its next scheduled check is one interval after this first one.
    assert enabled["last_scheduled_at"] == service.list_runs()["items"][0]["planned_at"]

    resumed = service.update_source(
        paused["id"], SourcePatch(expected_version=paused["version"], enabled=True)
    )
    assert [task["source_id"] for task in queued(service, paused["id"])] == [paused["id"]]
    assert datetime.fromisoformat(resumed["next_run_at"]) - datetime.now(UTC) < timedelta(minutes=1)
    # Saving an enabled source again queues nothing more.
    service.update_source(
        resumed["id"], SourcePatch(expected_version=resumed["version"], name="Renamed")
    )
    assert len(queued(service)) == 2


def test_a_batch_of_new_sources_queues_one_gated_check_each(collection, monkeypatch):
    _, service = collection
    items = [
        {"name": f"Board {n}", "kind": "greenhouse", "config": {"board": f"b{n}"}, "enabled": True}
        for n in range(50)
    ]
    assert service.save_sources(SourcesSave.model_validate({"items": items}))["failed"] == 0
    tasks = queued(service)
    assert len(tasks) == 50 and {task["payload"]["provider"] for task in tasks} == {"greenhouse"}
    # Each runs through the provider's persisted gate, as any scheduled check.
    gates = []
    real = service.http_budget
    monkeypatch.setattr(
        service,
        "http_budget",
        lambda provider, **kw: gates.append(provider) or real(provider, **kw),
    )
    patch_discovery(monkeypatch, "fetch_postings", lambda source: [])
    task = service.claim_task("worker", "collect")
    service.run_task(task, "worker")
    assert gates == ["greenhouse"]


def test_daily_slots_coalesce_and_handle_clock_changes():
    paris = {"kind": "daily", "times": ["05:00", "13:00", "21:00"], "timezone": "Europe/Paris"}
    spring = {"kind": "daily", "times": ["02:30"], "timezone": "Europe/Paris"}
    autumn = {"kind": "daily", "times": ["02:30"], "timezone": "Europe/Zurich"}
    for schedule, previous, current, due in (
        # Missed slots coalesce into the latest one; the next is the following slot.
        (paris, "2026-10-29T04:00:00+00:00", (2026, 10, 30, 20, 10), "2026-10-30T20:00:00"),
        (paris, "2026-10-30T20:00:00+00:00", (2026, 10, 30, 20, 10), "2026-10-31T04:00:00"),
        # A slot inside the skipped spring hour runs at the shifted time.
        (spring, "2026-03-28T01:30:00+00:00", (2026, 3, 29, 2, 0), "2026-03-29T01:30:00"),
        # The repeated autumn hour does not run the slot twice.
        (autumn, "2026-10-25T00:30:00+00:00", (2026, 10, 25, 1, 45), "2026-10-26T01:30:00"),
    ):
        expected = due + "+00:00"
        assert next_due(schedule, previous, datetime(*current, tzinfo=UTC)).isoformat() == expected
    with pytest.raises(ValidationError):
        schedule_adapter.validate_python({"kind": "interval", "minutes": 60, "timezone": "UTC"})


def test_frozen_options_resume_with_cumulative_unique_observations(collection, monkeypatch):
    """Keep the original scope's observations through deferral and a later source edit."""
    workspace, service = collection
    source = make_source(service)
    queued = service.queue_collection(source["id"], overrides={"max_results": 50})
    service.update_source(
        source["id"], SourcePatch(expected_version=source["version"], config={"max_results": 10})
    )
    posting = {
        "title": "Backend engineer",
        "company": "Example",
        "url": "https://example.org/jobs/1",
        "source_key": "greenhouse:example:1",
        "posting": "Build reliable APIs.",
    }
    calls = []

    def collect(source):
        calls.append((source["config"]["max_results"], source["checkpoint"].get("page", 0)))
        source["on_item"](posting)
        source["streamed"] = True
        if not source["checkpoint"]:
            source["on_checkpoint"]({"page": 1, "complete": False, "pending_details": 1})
            raise ProviderDeferred("greenhouse", "collection_batch")
        source["on_checkpoint"]({"page": 2, "complete": True, "pending_details": 0})
        return []

    patch_discovery(monkeypatch, "fetch_postings", collect)
    first = run_next(service)
    assert first["state"] == "queued"
    assert first["result"]["created"] == 1
    assert (
        service.get_task(first["id"], include_checkpoint=True)["payload"]["checkpoint"]["page"] == 1
    )
    workspace.db.execute("UPDATE tasks SET next_run_at=? WHERE id=?", (now(), queued["id"]))
    second = run_next(service)
    assert second["state"] == "succeeded"
    assert second["result"]["received"] == second["result"]["created"] == 1
    assert second["result"]["existing"] == 0
    assert len(second["result"]["attempt_history"]) == 2
    assert calls == [(50, 0), (50, 1)]
    run = service.get_run(queued["run_id"])
    assert run["counts"]["pending_descriptions"] == 0
    assert run["counts"]["created"] == 1 and run["state"] == "succeeded"
    assert service.get_source(source["id"])["config"]["max_results"] == 10
    assert service.get_source(source["id"])["last_run"]["id"] == run["id"]
    assert service.list_runs(state="succeeded")["total"] == 1
    assert not pending_observations(workspace, first["id"])
    stored = service.get_task(first["id"], include_checkpoint=True)
    assert stored["payload"]["observed_identities"] == [posting["source_key"]]


def test_a_long_collection_writes_each_identity_once_before_success(collection, monkeypatch):
    """Even a checkpoint per item must not rewrite a growing identity list."""
    workspace, service = collection
    source = make_source(service, enabled=True)
    [task] = queued(service)
    seen = {}
    workspace.db.execute("CREATE TABLE flushes (observations INTEGER)")
    workspace.db.execute(
        "CREATE TRIGGER record_flush AFTER UPDATE OF payload ON tasks BEGIN "
        "INSERT INTO flushes VALUES (json_array_length(NEW.payload,'$.observed_identities')); END"
    )

    def collect(source):
        """Promote this automatic check to manual while the worker still has its old payload."""
        source["streamed"] = True
        if source["known"]:
            seen.update(
                known="known_postings" in source,
                text=source["known_posting"]("greenhouse:example:7"),
                missing=source["known_posting"]("greenhouse:example:999"),
            )
            return []
        service.queue_collection(source["id"])
        for number in range(60):
            source["on_item"](
                {
                    "title": f"Engineer {number}",
                    "company": "Example",
                    "url": f"https://example.org/jobs/{number}",
                    "source_key": f"greenhouse:example:{number}",
                    "posting": f"Build reliable APIs, number {number}.",
                }
            )
            source["on_checkpoint"]({"page": number})
        seen["rows"] = pending_observations(workspace, task["id"])
        return []

    patch_discovery(monkeypatch, "fetch_postings", collect)
    first = run_next(service)
    assert first["result"]["received"] == first["result"]["created"] == 60
    assert first["payload"]["manual"] and not task["payload"]["manual"]
    keys = sorted(f"greenhouse:example:{number}" for number in range(60))
    assert sorted(row["data"] for row in seen["rows"]) == [encode(key) for key in keys]
    assert all("greenhouse" not in row["key"] for row in seen["rows"])
    assert not pending_observations(workspace, task["id"])
    writes = workspace.db.all("SELECT observations FROM flushes WHERE observations IS NOT NULL")
    assert writes == [{"observations": 60}]
    stored = service.get_task(task["id"], include_checkpoint=True)
    assert stored["payload"]["observed_identities"] == keys
    assert stored["payload"]["checkpoint"] == {"page": 59}
    for public in (first, service.list_tasks(), service.list_runs(summary=False)):
        assert "greenhouse:example:" not in encode(public)
        assert "checkpoint" not in encode(public)
    # A later run reads the archived text of a known posting only when asked.
    service.queue_collection(source["id"])
    run_next(service)
    assert not seen["known"] and seen["text"] == "Build reliable APIs, number 7."
    assert seen["missing"] == ""


def test_bulk_configuration_and_filter_patches_preserve_untouched_fields(collection):
    _, service = collection
    source = make_source(service)
    result = service.bulk_sources(
        SourceBulk.model_validate(
            {
                "action": "configure",
                "items": [
                    {"id": source["id"], "expected_version": 1},
                    {"id": "missing", "expected_version": 1},
                ],
                "patch": {
                    "config": {"max_results": 50},
                    "schedule": {"kind": "daily", "times": ["08:00", "17:00"], "timezone": "UTC"},
                },
            }
        )
    )
    assert result["succeeded"] == result["failed"] == 1
    current = service.get_source(source["id"])
    assert current["config"]["board"] == "example"
    assert "max_details" not in current["config"]
    assert current["config"]["max_results"] == 50
    with pytest.raises(DomainError, match="add a new source"):
        service.update_source(
            source["id"], SourcePatch(expected_version=current["version"], kind="lever")
        )

    # A partial filter patch keeps the other terms; an explicit empty list clears one.
    source = service.create_source(
        SourceCreate(
            name="Example",
            kind="greenhouse",
            config={"board": "example"},
            filters={"titles": ["engineer"], "locations": ["Canada"], "exclude_titles": ["sales"]},
        )
    )
    changed = service.bulk_sources(
        SourceBulk.model_validate(
            {
                "action": "configure",
                "items": [{"id": source["id"], "expected_version": source["version"]}],
                "patch": {"filters": {"titles": ["developer"]}},
            }
        )
    )["items"][0]["result"]
    assert changed["filters"] == {
        "titles": ["developer"],
        "locations": ["Canada"],
        "exclude_titles": ["sales"],
        "exclude_companies": [],
    }
    cleared = service.update_source(
        source["id"],
        SourcePatch.model_validate(
            {"expected_version": changed["version"], "filters": {"locations": []}}
        ),
    )
    assert cleared["filters"] == {
        "titles": ["developer"],
        "locations": [],
        "exclude_titles": ["sales"],
        "exclude_companies": [],
    }


def test_a_stored_search_without_its_query_is_refused_not_a_server_error(collection):
    workspace, service = collection
    source = service.create_source(
        SourceCreate(
            name="Example search",
            kind="sites",
            config={"query": "data", "providers": ["linkedin"]},
        )
    )
    # Simulate a damaged source record.
    with workspace.db.transaction() as connection:
        connection.execute(
            "UPDATE sources SET config=? WHERE id=?",
            (encode({"providers": ["linkedin"]}), source["id"]),
        )
    item = {"id": source["id"], "expected_version": source["version"]}
    result = service.bulk_sources(SourceBulk.model_validate({"action": "run", "items": [item]}))
    assert result["failed"] == 1
    error = result["items"][0]["error"]
    assert (error["status"], error["code"]) == (422, "source_config")
    assert list(error["details"][0]["loc"]) == ["query"]
    with pytest.raises(DomainError, match="Check the search settings"):
        service.queue_collection(source["id"], expected_version=source["version"])
    assert service.list_runs()["total"] == 0


@pytest.fixture
def overdue_board(collection, discovery_clock):
    """Leave a board due for one catch-up with no first check in flight."""
    _, service = collection
    service.set_automation(True)
    source = make_source(service, enabled=True)
    service.set_automation(False)
    discovery_clock.advance(2 * 86400)
    return service, source


def schedule_after(service, monkeypatch, change):
    """Commit a competing write between the due scan and its first write lock."""
    transaction = service.db.transaction

    def change_then_write():
        """Restore normal transactions so the competing writer can commit first."""
        monkeypatch.setattr(service.db, "transaction", transaction)
        change()
        return transaction()

    monkeypatch.setattr(service.db, "transaction", change_then_write)
    service.schedule_due()


@pytest.mark.parametrize(
    "edit", [{"name": "Renamed"}, {"schedule": {"kind": "interval", "minutes": 60}}]
)
def test_an_edit_invalidates_a_due_scan(overdue_board, discovery_clock, monkeypatch, edit):
    """A changed version alone suffices, even if the previous slot is unchanged."""
    service, source = overdue_board

    def update():
        """Edit after the old scan's planned time."""
        discovery_clock.advance(1)
        service.update_source(source["id"], SourcePatch(expected_version=source["version"], **edit))

    schedule_after(service, monkeypatch, update)
    current = service.get_source(source["id"])
    assert current["last_scheduled_at"] == (
        discovery_clock.stamp() if "schedule" in edit else source["last_scheduled_at"]
    )
    assert current["last_error"] is None and service.list_runs()["total"] == 0
    service.schedule_due()
    assert len(queued(service)) == (0 if "schedule" in edit else 1)


def test_a_rename_preserves_a_check_completed_before_its_write(
    overdue_board, discovery_clock, monkeypatch
):
    """A rename cannot make a slot due again after the scheduler consumed it."""
    service, source = overdue_board
    patch_discovery(monkeypatch, "fetch_postings", lambda source: [])
    transaction = service.db.transaction

    def check_then_rename():
        """Complete the overdue check after the rename has read the source."""
        monkeypatch.setattr(service.db, "transaction", transaction)
        discovery_clock.advance(1)
        service.schedule_due()
        assert run_next(service)["state"] == "succeeded"
        return transaction()

    monkeypatch.setattr(service.db, "transaction", check_then_rename)
    renamed = service.update_source(
        source["id"], SourcePatch(expected_version=source["version"], name="Renamed")
    )
    service.schedule_due()
    assert service.list_runs()["total"] == 1
    assert renamed["last_scheduled_at"] == discovery_clock.stamp()


@pytest.mark.parametrize("completed", [False, True])
def test_a_competing_tick_consumes_the_slot_once(
    overdue_board, discovery_clock, monkeypatch, completed
):
    """Neither active coalescing nor a new run may rewind the winning tick."""
    service, source = overdue_board
    patch_discovery(monkeypatch, "fetch_postings", lambda source: [])

    def tick():
        """Let the later tick win, optionally finishing before the older one resumes."""
        discovery_clock.advance(1)
        service.schedule_due()
        if completed:
            assert run_next(service)["state"] == "succeeded"

    schedule_after(service, monkeypatch, tick)
    assert service.list_runs()["total"] == 1
    assert service.get_source(source["id"])["last_scheduled_at"] == discovery_clock.stamp()


def test_a_late_pause_preserves_the_due_check(overdue_board, monkeypatch):
    """A hold at write time leaves the slot available immediately on resume."""
    service, source = overdue_board
    schedule_after(service, monkeypatch, lambda: service.set_automation(True))
    current = service.get_source(source["id"])
    assert current["last_error"] is None
    assert current["last_scheduled_at"] == source["last_scheduled_at"]
    assert service.list_runs()["total"] == 0
    service.set_automation(False)
    service.schedule_due()
    assert len(queued(service)) == 1


@pytest.mark.parametrize("recovery", [None, "unclean_stop", "marker_missing"])
def test_a_source_that_no_longer_validates_is_reported_and_the_others_still_run(
    collection, recovery
):
    """Public collection reports invalid searches even after an unproven stop."""
    workspace, service = collection
    broken = service.create_source(
        SourceCreate(
            name="Example search",
            kind="sites",
            config={"query": "data", "providers": ["linkedin"]},
        )
    )
    feed = make_source(service)
    old = "2000-01-01T00:00:00+00:00"
    with workspace.db.transaction() as connection:
        connection.execute(
            "UPDATE sources SET config=? WHERE id=?",
            (encode({"providers": ["linkedin"]}), broken["id"]),
        )
        connection.execute("UPDATE sources SET enabled=1,last_scheduled_at=?", (old,))
    if recovery:
        workspace.db.execute(
            "INSERT INTO settings(key,data,updated_at) VALUES('recovery',?,?)",
            (encode({"cause": recovery}), now()),
        )
    service.schedule_due()
    assert [run["source_id"] for run in service.list_runs()["items"]] == [feed["id"]]
    reported = service.get_source(broken["id"])
    assert "Check the search settings" in reported["last_error"]
    # It waits for its next slot instead of failing every scheduler cycle.
    assert reported["last_scheduled_at"] > old


def test_a_stored_empty_schedule_is_the_default_interval(collection):
    workspace, service = collection
    source = make_source(service)
    workspace.db.execute("UPDATE sources SET schedule='{}' WHERE id=?", (source["id"],))
    stored = service.get_source(source["id"])
    renamed = service.update_source(
        source["id"], SourcePatch(name="Renamed board", expected_version=stored["version"])
    )
    assert renamed["schedule"] == {"kind": "interval", "minutes": 1440}


def test_pause_and_delete_preserve_run_history(collection, monkeypatch):
    workspace, service = collection
    source = make_source(service, enabled=True)
    queued = service.queue_collection(source["id"], manual=False)
    service.update_collection(CollectionWrite(expected_version=0, enabled=False))
    assert service.get_task(queued["id"])["state"] == "queued"
    patch_discovery(monkeypatch, "fetch_postings", lambda source: [])
    assert run_next(service)["state"] == "succeeded"
    service.delete_source(source["id"], source["version"])
    run = service.get_run(queued["run_id"])
    assert run["source_id"] is None and run["source_name"] == "Example board"
    assert run["state"] == "succeeded" and workspace.list_jobs()["total"] == 0


def test_rest_versions_overrides_and_schema_discovery(app, client):
    source = client.post(
        "/api/v1/sources",
        json={
            "name": "Backend",
            "kind": "sites",
            "config": {"query": "backend", "providers": ["linkedin"]},
        },
    ).json()
    assert client.post(f"/api/v1/sources/{source['id']}/run").status_code == 422
    assert client.delete(f"/api/v1/sources/{source['id']}").status_code == 422
    assert (
        client.post(
            f"/api/v1/sources/{source['id']}/run", json={"expected_version": 99}
        ).status_code
        == 409
    )
    response = client.post(
        f"/api/v1/sources/{source['id']}/run",
        json={"expected_version": 1, "overrides": {"hours_old": 168, "results_wanted": 50}},
    )
    assert response.status_code == 200
    run_id = response.json()["run_id"]
    run = app.state.workspace.discovery.get_run(run_id)
    assert run["source_snapshot"]["config"]["hours_old"] == 168
    assert client.get(f"/api/v1/sources/{source['id']}").json()["config"]["hours_old"] == 72
    schemas = client.get("/api/v1/sources/schemas").json()
    assert schemas["items"][0]["config_schema"]["properties"]["results_wanted"]["default"] == 20
    assert not {"jobcloud", "adzuna"}.intersection(item["kind"] for item in schemas["items"])
    assert client.post(f"/api/v1/collection/runs/{run_id}/cancel").json()["state"] == "cancelled"


def test_explicit_retry_preserves_progress_and_renews_error_allowance(collection, monkeypatch):
    workspace, service = collection
    source = make_source(service)
    queued = service.queue_collection(source["id"])
    workspace.db.execute(
        "UPDATE tasks SET state='failed',attempts=3,result=?,payload=json_set(payload,'$.checkpoint',json(?),'$.observed_identities',json(?)) WHERE id=?",
        (
            encode({"created": 2, "failure_attempts": 3}),
            encode({"page": 2}),
            encode(["known"]),
            queued["id"],
        ),
    )
    public = service.get_task(queued["id"])
    assert "checkpoint" not in public["payload"] and "observed_identities" not in public["payload"]
    service.retry_task(queued["id"])
    claimed = service.claim_task("worker", "collect")
    assert claimed["attempts"] == 4 and claimed["payload"]["checkpoint"] == {"page": 2}
    assert claimed["result"]["created"] == 2 and claimed["result"]["failure_attempts"] == 0
    patch_discovery(
        monkeypatch,
        "fetch_postings",
        lambda source: (_ for _ in ()).throw(DomainError(502, "temporary", "Try later.")),
    )
    service.run_task(claimed, "worker")
    assert service.get_task(queued["id"])["state"] == "queued"
    assert service.get_task(queued["id"])["result"]["failure_attempts"] == 1


def test_a_partial_refresh_keeps_a_complete_body_and_records_the_observation(collection):
    workspace, _ = collection
    source = {"title": "Engineer", "company": "Example"}
    for number, preview in enumerate(["", "Python and SQL preview"]):
        posting = {**source, "url": f"https://example.org/job/{number}"}
        original = workspace.ingest_job(
            {
                **posting,
                "posting": "Build APIs and maintain production data systems.",
                "metadata": {"description_complete": True, "description_status": "complete"},
            }
        )
        first = workspace.db.one("SELECT * FROM postings WHERE job_id=?", (original["id"],))
        refreshed = workspace.ingest_job(
            {
                **posting,
                "posting": preview,
                "metadata": {"description_complete": False, "description_status": "pending"},
            }
        )
        assert refreshed["complete"] and refreshed["posting"] == original["posting"]
        assert refreshed["content_version"] == original["content_version"]
        # The same observation records the sighting and that its content differed; the
        # provider's response itself is not stored.
        observation = workspace.db.one("SELECT * FROM postings WHERE job_id=?", (original["id"],))
        assert observation["id"] == first["id"] and observation["payload"] == "{}"
        assert observation["content_hash"] != first["content_hash"]
        assert observation["last_seen_at"] > first["last_seen_at"]
    assert workspace.db.one("SELECT count(*) n FROM events WHERE kind='job_refreshed'")["n"] == 0

    # A preview the owner completed by hand stays complete when the source sends it again.
    preview = {**source, "url": "https://example.test/jobs/preview", "posting": "Python, SQL"}
    preview = workspace.ingest_job({**preview, "metadata": {"description_complete": False}})
    assert not preview["complete"]
    completed = workspace.update_job(
        preview["id"], {"expected_version": preview["version"], "posting": "Build SQL services."}
    )
    refreshed = workspace.ingest_job(
        {
            **source,
            "url": "https://example.test/jobs/preview",
            "posting": "New source preview",
            "metadata": {"description_complete": False},
        }
    )
    assert completed["complete"] and refreshed["complete"]
    assert refreshed["posting"] == "Build SQL services."
    assert refreshed["metadata"]["description_complete"] is False
    assert workspace.list_jobs(complete=False)["total"] == 0


def test_a_failing_source_leaves_the_others_running(collection, monkeypatch):
    workspace, service = collection
    first = service.create_source(
        SourceCreate(name="Failing", kind="ashby", config={"board": "bad"}, enabled=True)
    )
    second = service.create_source(
        SourceCreate(name="Working", kind="ashby", config={"board": "good"})
    )

    def feed(source):
        if source["id"] == first["id"]:
            raise DomainError(
                502,
                "source_http",
                "Chai could not get the page from the site (HTTP 503). Check the address or try again later.",
            )
        return [
            {
                "title": "API Engineer",
                "company": "Working",
                "posting": "Build reliable APIs.",
                "url": "https://jobs.ashbyhq.com/good/example",
                "source_key": "ashby:good:example",
            }
        ]

    patch_discovery(monkeypatch, "fetch_postings", feed)
    service.queue_collection(second["id"])
    run_next(service)
    run_next(service)
    assert service.get_source(first["id"])["last_run"]["tasks"][0]["error"]
    assert service.get_source(second["id"])["last_error"] is None
    assert workspace.list_jobs()["total"] == 1
    # A failure that will be retried is not a failed check yet.
    assert service.read_collection()["sources_failing"] == 0
    # One site of a check failed, another succeeded at the same moment: the check failed.
    with workspace.db.transaction() as connection:
        task = connection.execute(
            "SELECT * FROM tasks WHERE source_id=?", (first["id"],)
        ).fetchone()
        connection.execute("UPDATE tasks SET state='failed' WHERE id=?", (task["id"],))
        connection.execute(
            "INSERT INTO tasks(id,kind,source_id,run_id,state,next_run_at,created_at,updated_at)"
            " VALUES('zzz','collect',?,?,'succeeded',?,?,?)",
            (first["id"], task["run_id"], *[task["created_at"]] * 3),
        )
    assert service.read_collection()["sources_failing"] == 1


BOARD = {"kind": "ashby", "config": {"board": "example"}}
FEED = {"kind": "rss", "url": "https://example.org/feed"}


def fail_check(service, clock):
    """Run the queued check until it stops retrying; return the code it stored."""
    while (task := run_next(service))["state"] == "queued":
        clock.advance(3600)
    assert task["state"] == "failed"
    return task["result"]["attempt_history"][-1]["reason"]


@pytest.mark.parametrize(
    ("source", "answer", "code", "reason"),
    [
        (BOARD, httpx.Response(403), "source_http", "blocked"),
        (FEED, httpx.Response(404), "source_http", "not_found"),
        (FEED, httpx.Response(503), "source_http", "no_response"),
        (BOARD, httpx.Response(500), "source_http", "other"),
        (BOARD, httpx.Response(404), "board_unavailable", "not_found"),
        (BOARD, httpx.Response(302, headers={"Location": "/"}), "board_unavailable", "not_found"),
        (BOARD, httpx.ConnectError("refused"), "source_unavailable", "no_response"),
        (
            BOARD,
            httpx.Response(200, text="Down for maintenance"),
            "source_unavailable",
            "no_response",
        ),
        (BOARD, httpx.Response(200, json={"jobs": None}), "source_format", "other"),
        (
            FEED,
            httpx.Response(302, headers={"Location": "https://www.stepstone.de/feed"}),
            "blocked_site",
            "blocked",
        ),
        (
            FEED,
            httpx.Response(302, headers={"Location": "https://boards.greenhouse.io/example"}),
            "provider_redirect",
            "invalid_config",
        ),
        ({**FEED, "url": "https://example.org./feed"}, None, "invalid_url", "invalid_config"),
    ],
)
def test_a_failed_check_gives_its_reason(
    collection, discovery_clock, monkeypatch, source, answer, code, reason
):
    """The site's answer decides, and only the name and the reason are returned."""
    _, service = collection
    open_gate(service, "ashby", "manual")

    def send(request):
        if isinstance(answer, Exception):
            raise answer
        return answer

    mock_http(monkeypatch, send)
    service.create_source(SourceCreate(name="Example", enabled=True, **source))
    assert fail_check(service, discovery_clock) == code
    assert service.read_collection()["source_failures"] == [{"name": "Example", "reason": reason}]


@pytest.mark.parametrize(
    ("address", "code", "reason"),
    [
        (None, "unreachable_url", "no_response"),
        ("127.0.0.1", "private_url", "invalid_config"),
    ],
)
def test_a_check_that_finds_no_public_address_gives_its_reason(
    workspace, discovery_clock, monkeypatch, address, code, reason
):
    service = DiscoveryService(workspace)

    def resolve(host, port, *args, **kwargs):
        if address is None:
            raise socket.gaierror(socket.EAI_NONAME, "Name not known")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port))]

    monkeypatch.setattr(network.socket, "getaddrinfo", resolve)
    service.create_source(SourceCreate(name="Example", enabled=True, **BOARD))
    assert fail_check(service, discovery_clock) == code
    assert service.read_collection()["source_failures"] == [{"name": "Example", "reason": reason}]


def test_a_check_of_an_unknown_kind_of_source_has_wrong_settings(collection, discovery_clock):
    workspace, service = collection
    make_source(service, enabled=True)
    workspace.db.execute(
        "UPDATE collection_runs SET source_snapshot=json_set(source_snapshot,'$.kind','retired')"
    )
    assert fail_check(service, discovery_clock) == "unsupported_source"
    [failure] = service.read_collection()["source_failures"]
    assert failure["reason"] == "invalid_config"


def test_a_throttled_or_switched_off_source_is_not_failing(
    collection, discovery_clock, monkeypatch
):
    """Too many requests only delay a check, and a switched-off source is not checked."""
    _, service = collection
    open_gate(service, "ashby")
    answers = iter([429, 403, 403, 403])
    mock_http(monkeypatch, lambda request: httpx.Response(next(answers)))
    source = service.create_source(SourceCreate(name="Example", enabled=True, **BOARD))
    assert run_next(service)["state"] == "queued"
    assert service.read_collection()["sources_failing"] == 0
    discovery_clock.advance(3600)
    assert fail_check(service, discovery_clock) == "source_http"
    assert service.read_collection()["sources_failing"] == 1
    service.update_source(
        source["id"], SourcePatch(expected_version=source["version"], enabled=False)
    )
    status = service.read_collection()
    assert status["sources_failing"] == 0 and status["source_failures"] == []


def add_check(workspace, source, day, *states):
    """Record a finished check of ``source`` with one task per state."""
    run_id, stamp = new_id(), f"2026-01-{day:02d}T00:00:00.000000+00:00"
    workspace.db.execute(
        "INSERT INTO collection_runs(id,source_id,source_name,source_version,source_snapshot,"
        "created_at) VALUES(?,?,?,1,'{}',?)",
        (run_id, source["id"], source["name"], stamp),
    )
    for state in states:
        workspace.db.execute(
            "INSERT INTO tasks(id,kind,source_id,run_id,state,next_run_at,created_at,updated_at) "
            "VALUES(?,'collect',?,?,?,?,?,?)",
            (new_id(), source["id"], run_id, state, stamp, stamp, stamp),
        )


def failing_names(service):
    return [failure["name"] for failure in service.read_collection()["source_failures"]]


@pytest.mark.parametrize(
    ("states", "ends"),
    [
        (("succeeded",), True),
        (("succeeded", "succeeded"), True),
        (("cancelled",), False),
        (("succeeded", "cancelled"), False),
        (("succeeded", "failed"), False),
    ],
)
def test_only_a_successful_check_ends_the_failures(collection, states, ends):
    """The first source failed first; its check in between may start its failures anew."""
    workspace, service = collection
    first, second = (make_source(service, enabled=True) for _ in range(2))
    workspace.db.execute("DELETE FROM collection_runs")
    workspace.db.execute("UPDATE sources SET name='First' WHERE id=?", (first["id"],))
    workspace.db.execute("UPDATE sources SET name='Second' WHERE id=?", (second["id"],))
    add_check(workspace, first, 1, "failed")
    add_check(workspace, second, 2, "failed")
    add_check(workspace, first, 3, *states)
    add_check(workspace, first, 4, "failed")
    assert failing_names(service) == (["Second", "First"] if ends else ["First", "Second"])


def test_collection_names_the_three_longest_failures_and_counts_all(collection, monkeypatch):
    workspace, service = collection
    names = ("One", "Two", "Three", "Four")
    sources = [
        service.create_source(SourceCreate(name=name, kind="ashby", config={"board": name}))
        for name in names
    ]
    workspace.db.execute("UPDATE sources SET enabled=1")
    # A cancelled check before the first failure does not date it.
    add_check(workspace, sources[3], 1, "cancelled")
    for day, source in enumerate(sources, 2):
        add_check(workspace, source, day, "failed")
    for day in (10, 11):
        add_check(workspace, sources[0], day, "failed")
    assert service.read_collection()["sources_failing"] == 4
    assert failing_names(service) == ["One", "Two", "Three"]
    # Beyond the checks it reads, a source counts as failing since the oldest of them.
    monkeypatch.setattr(runs, "FAILURE_LOOKBACK", 2)
    assert failing_names(service) == ["Two", "Three", "Four"]


def test_cancel_between_claim_and_collection_does_not_touch_source(collection, monkeypatch):
    _, service = collection
    source = make_source(service)
    service.queue_collection(source["id"])
    task = service.claim_task("worker")
    service.cancel_task(task["id"])
    patch_discovery(monkeypatch, "fetch_postings", lambda source: pytest.fail("Cancelled fetch"))
    service.run_task(task, "worker")
    assert service.get_source(source["id"])["last_run_at"] is None


def published(**delta):
    """A publication time ``delta`` before now (after it, for a negative delta)."""
    return (datetime.now(UTC) - timedelta(**delta)).isoformat(timespec="seconds")


def board_posting(key, published_at):
    """A complete synthetic posting of ``key``, published at ``published_at``."""
    return {
        "title": f"Engineer {key}",
        "company": "Example",
        "url": f"https://example.org/jobs/{key.rsplit(':', 1)[-1]}",
        "source_key": key,
        "posting": f"Build reliable APIs for {key}.",
        "metadata": {"published_at": published_at},
    }


def added_an_hour_ago(workspace, source):
    """Date the source's creation an hour back, as if it had been added then."""
    workspace.db.execute(
        "UPDATE sources SET created_at=? WHERE id=?", (published(hours=1), source["id"])
    )


def test_a_check_reports_how_soon_it_found_its_new_jobs(collection, monkeypatch):
    """A check reports the time from publication to detection of the jobs new to it."""
    workspace, service = collection
    source = make_source(service)
    added_an_hour_ago(workspace, source)
    listing = [
        board_posting("greenhouse:example:1", published(days=2)),
        board_posting("greenhouse:example:2", published(hours=3)),
    ]

    def collect(source):
        """Stream the board's current listing."""
        source["streamed"] = True
        for posting in listing:
            source["on_item"](posting)
        return []

    patch_discovery(monkeypatch, "fetch_postings", collect)
    service.queue_collection(source["id"])
    # The first check finds what the board listed before the source was added: no news.
    assert run_next(service)["result"]["detect"] == {
        "count": 0,
        "p50_s": None,
        "p90_s": None,
        "max_s": None,
        "no_time": 0,
        "excluded": 2,
    }
    listing += [
        board_posting("greenhouse:example:3", published(minutes=10)),
        board_posting("greenhouse:example:4", published(minutes=30)),
        board_posting("greenhouse:example:5", "2026-12-01"),  # a date only
        board_posting("greenhouse:example:6", published(days=45)),  # a repost
        board_posting("greenhouse:example:7", published(hours=-2)),  # a clock ahead
    ]
    service.queue_collection(source["id"])
    detect = run_next(service)["result"]["detect"]
    assert (detect["count"], detect["no_time"], detect["excluded"]) == (2, 1, 2)
    assert 1200 <= detect["p50_s"] < 1260 and 1680 <= detect["p90_s"] < 1740
    assert 1800 <= detect["max_s"] < 1860
    # The source keeps the last seven days.
    week = service.get_source(source["id"])["detect"]
    assert (week["count"], week["no_time"], week["excluded"]) == (2, 1, 4)
    assert week["p50_s"] == detect["p50_s"]
    # A time written over REST or MCP that is not one counts as no time.
    row = workspace.db.one("SELECT job_id FROM postings WHERE identity='greenhouse:example:3'")
    job = workspace.get_job(row["job_id"])
    workspace.update_job(
        job["id"], {"expected_version": job["version"], "metadata": {"published_at": "yesterday"}}
    )
    week = service.get_source(source["id"])["detect"]
    assert (week["count"], week["no_time"], week["excluded"]) == (1, 2, 4)


def test_a_success_on_one_site_does_not_supersede_another_site(collection, monkeypatch):
    """Retry the other provider without replacing the later run's source status."""
    _, service = collection
    source = service.create_source(
        SourceCreate(
            name="Example search",
            kind="sites",
            config={"query": "nurse", "providers": ["linkedin", "indeed"], "country": "germany"},
        )
    )
    old = service.queue_collection(source["id"])
    service.cancel_run(old["run_id"])
    new = service.queue_collection(source["id"])
    patch_discovery(monkeypatch, "fetch_postings", lambda source: [])
    done = run_next(service)
    service.cancel_run(new["run_id"])
    service.db.execute("UPDATE sources SET last_error='New error'")
    for task in service.get_run(old["run_id"])["tasks"]:
        if task["payload"]["provider"] != done["payload"]["provider"]:
            service.retry_task(task["id"])
    assert run_next(service)["state"] == "succeeded"
    assert service.get_source(source["id"])["last_error"] == "New error"


def test_each_site_reports_its_own_jobs_and_a_changed_search_starts_again(collection, monkeypatch):
    """Each site of a search reports alone, and new settings start the count again."""
    workspace, service = collection
    source = service.create_source(
        SourceCreate(
            name="Example search",
            kind="sites",
            config={"query": "engineer", "providers": ["linkedin", "indeed"], "country": "germany"},
        )
    )
    added_an_hour_ago(workspace, source)
    found = {
        "linkedin": [board_posting("linkedin:1", published(minutes=10))],
        "indeed": [
            board_posting("indeed:2", published(minutes=20)),
            board_posting("indeed:3", "2026-12-01"),
        ],
    }

    def collect(source):
        """Stream what the task's site lists."""
        source["streamed"] = True
        for posting in found.get(source["provider"], []):
            source["on_item"](posting)
        return []

    patch_discovery(monkeypatch, "fetch_postings", collect)
    service.queue_collection(source["id"])
    results = {}
    for _ in range(2):
        task = run_next(service)
        results[task["payload"]["provider"]] = task["result"]["detect"]
    assert (results["linkedin"]["count"], results["linkedin"]["no_time"]) == (1, 0)
    assert (results["indeed"]["count"], results["indeed"]["no_time"]) == (1, 1)
    assert 600 <= results["linkedin"]["p50_s"] < 660
    # A new site lists what it had before the search changed: no news.
    changed = service.update_source(
        source["id"],
        SourcePatch(
            expected_version=source["version"],
            config={"providers": ["linkedin", "indeed", "glassdoor"]},
        ),
    )
    found = {"glassdoor": [board_posting("glassdoor:4", published(minutes=5))]}
    service.queue_collection(source["id"], expected_version=changed["version"])
    results = {}
    for _ in range(3):
        task = run_next(service)
        results[task["payload"]["provider"]] = task["result"]["detect"]
    assert (results["glassdoor"]["count"], results["glassdoor"]["excluded"]) == (0, 1)
    # What it found before the change still counts.
    week = service.get_source(source["id"])["detect"]
    assert (week["count"], week["no_time"], week["excluded"]) == (2, 1, 1)


def test_saving_a_source_unchanged_but_its_name_keeps_its_detection(collection, monkeypatch):
    """A rename saved with the editor's unchanged settings does not start the count again."""
    workspace, service = collection
    source = make_source(service)
    added_an_hour_ago(workspace, source)
    listing = []

    def collect(source):
        """Stream the board's current listing."""
        source["streamed"] = True
        for posting in listing:
            source["on_item"](posting)
        return []

    patch_discovery(monkeypatch, "fetch_postings", collect)
    service.queue_collection(source["id"])
    run_next(service)
    renamed = service.update_source(
        source["id"],
        SourcePatch(
            expected_version=service.get_source(source["id"])["version"],
            name="Renamed board",
            url=source["url"],
            kind=source["kind"],
            config=source["config"],
            filters=source["filters"],
            enabled=source["enabled"],
        ),
    )
    listing.append(board_posting("greenhouse:example:1", published(minutes=10)))
    service.queue_collection(source["id"], expected_version=renamed["version"])
    detect = run_next(service)["result"]["detect"]
    assert (detect["count"], detect["excluded"]) == (1, 0)
