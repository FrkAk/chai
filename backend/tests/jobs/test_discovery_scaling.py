"""Collection pages and scheduler work remain bounded with populated sources."""

from threading import Event

import pytest

from chai.common import encode
from chai.errors import DomainError
from chai.jobs import scheduling
from chai.jobs.discovery import CollectionWrite, DiscoveryService, runs
from chai.workspace import Workspace
from discovery_fixtures import patch_discovery


def add_boards(service, stamp, indices):
    """Insert many enabled boards with the same creation time and no pending work."""
    with service.db.transaction() as connection:
        for index in indices:
            connection.execute(
                "INSERT INTO sources(id,name,kind,config,enabled,schedule,created_at,updated_at) "
                "VALUES(?,?,'greenhouse',?,1,?,?,?)",
                (
                    f"source-{index:04}",
                    f"Example {index:04}",
                    encode({"board": f"example-{index}"}),
                    encode({"kind": "interval", "minutes": 1440}),
                    stamp,
                    stamp,
                ),
            )


@pytest.fixture
def populated(tmp_path):
    """Seed each watch with one active run."""
    workspace = Workspace(tmp_path / "workspace.sqlite")
    service = DiscoveryService(workspace)
    stamp = "2026-01-01T00:00:00.000000+00:00"
    add_boards(service, stamp, range(350))
    with workspace.db.transaction() as connection:
        for index in range(350):
            source_id = f"source-{index:04}"
            connection.execute(
                "INSERT INTO collection_runs(id,source_id,source_name,source_version,source_snapshot,created_at) VALUES(?,?,?,1,'{}',?)",
                (f"run-{index:04}", source_id, f"Example {index:04}", stamp),
            )
            connection.execute(
                "INSERT INTO tasks(id,kind,source_id,run_id,payload,dedupe_key,next_run_at,created_at,updated_at) VALUES(?,'collect',?,?,?,?,?,?,?)",
                (
                    f"task-{index:04}",
                    source_id,
                    f"run-{index:04}",
                    encode({"manual": False, "source_version": 1, "provider": "greenhouse"}),
                    f"collect:{source_id}",
                    stamp,
                    stamp,
                    stamp,
                ),
            )
    return workspace, service, stamp


def test_source_page_batches_reads_and_preserves_provider_summaries(populated, monkeypatch):
    workspace, service, stamp = populated
    with workspace.db.transaction() as connection:
        connection.execute(
            "UPDATE sources SET kind='sites',config=? WHERE id='source-0000'",
            (encode({"providers": ["indeed", "linkedin"]}),),
        )
        connection.execute(
            "INSERT INTO collection_runs(id,source_id,source_name,source_version,source_snapshot,created_at) VALUES('new-run','source-0000','Example',1,'{}',?)",
            ("2026-01-03T00:00:00+00:00",),
        )
        for task_id, provider, state, result, error in [
            ("indeed-new", "indeed", "failed", {"created": 3}, "Blocked"),
            (
                "linkedin-new",
                "linkedin",
                "running",
                {"received": 2, "diagnostics": [{"provider": "linkedin"}]},
                None,
            ),
        ]:
            connection.execute(
                "INSERT INTO tasks(id,kind,source_id,run_id,state,payload,result,next_run_at,error,created_at,updated_at) VALUES(?,'collect','source-0000','new-run',?,?,?,?,?,?,?)",
                (
                    task_id,
                    state,
                    encode({"provider": provider}),
                    encode(result),
                    stamp,
                    error,
                    "2026-01-03T00:00:00+00:00",
                    stamp,
                ),
            )
    reads = []
    for name in ("one", "all"):
        original = getattr(workspace.db, name)

        def read(sql, params=(), original=original):
            reads.append(sql)
            return original(sql, params)

        monkeypatch.setattr(workspace.db, name, read)
    page = service.list_sources(limit=500, summary=False)
    assert page["total"] == len(page["items"]) == 350
    # Sources, latest runs, their tasks, the per-source counts and detection times, the
    # setting and the total.
    assert len(reads) <= 7
    first = page["items"][0]
    assert first["last_outcome"] == "running"
    assert first["last_task_id"] in {"indeed-new", "linkedin-new"}
    assert first["last_counts"]["created"] == 3 and first["last_counts"]["received"] == 2
    assert first["last_error"] == "Blocked"
    assert first["last_diagnostics"] == [{"provider": "linkedin"}]
    assert first["next_run_at"] is None
    assert first["last_counts"] == service.get_source(first["id"])["last_counts"]
    assert page["items"][1]["last_outcome"] == "queued"
    assert [item["id"] for item in service.list_sources(limit=2, offset=348)["items"]] == [
        item["id"] for item in page["items"][348:]
    ]


@pytest.fixture
def schedule_calls(monkeypatch):
    """Count schedule evaluations without changing the due decision."""
    calls = []

    def due(*args, **kwargs):
        """Record one evaluation."""
        calls.append(args)
        return scheduling.next_due(*args, **kwargs)

    patch_discovery(monkeypatch, "next_due", due)
    return calls


def test_scheduler_does_not_rebuild_collection_or_source_summaries(
    populated, monkeypatch, schedule_calls
):
    workspace, service, _ = populated

    def summary(*args, **kwargs):
        """Refuse per-source display work during scheduling."""
        pytest.fail("Scheduling must not build display summaries for each source")

    monkeypatch.setattr(service, "get_collection", summary)
    monkeypatch.setattr(service, "_source", summary)
    service.schedule_due()
    assert len(schedule_calls) == 350
    assert workspace.db.one("SELECT COUNT(*) AS n FROM tasks")["n"] == 350
    assert workspace.db.one("SELECT COUNT(*) AS n FROM tasks WHERE state='queued'")["n"] == 350


def test_scheduler_reaches_a_due_board_after_a_full_page(
    collection, discovery_clock, schedule_calls
):
    """A page with no due work still advances to the tied timestamp on the next page."""
    _, service = collection
    add_boards(service, discovery_clock.stamp(), range(2001))
    service.db.execute(
        "UPDATE sources SET last_scheduled_at=? WHERE id='source-2000'",
        (discovery_clock.stamp(-86400),),
    )
    service.schedule_due()
    assert len(schedule_calls) == 2000
    assert service.db.one("SELECT 1 FROM tasks") is None
    service.schedule_due()
    assert service.db.all("SELECT source_id FROM tasks") == [{"source_id": "source-2000"}]
    assert len(schedule_calls) == 2001


def test_scheduler_wraps_after_two_full_pages_despite_appends(collection, discovery_clock):
    """Newer boards cannot keep an earlier board waiting beyond the current sweep."""
    _, service = collection
    add_boards(service, discovery_clock.stamp(), reversed(range(4000)))
    service.schedule_due()
    service.db.execute(
        "UPDATE sources SET last_scheduled_at=? WHERE id='source-0000'",
        (discovery_clock.stamp(-86400),),
    )
    add_boards(service, discovery_clock.stamp(), [4000])
    service.schedule_due()
    assert service.db.one("SELECT 1 FROM tasks") is None
    service.schedule_due()
    assert service.db.all("SELECT source_id FROM tasks") == [{"source_id": "source-0000"}]


@pytest.mark.parametrize("interrupt", ["pause", "disable", "stop"])
def test_scheduler_retries_an_interrupted_page_on_resume(
    collection, discovery_clock, monkeypatch, interrupt
):
    """A late interruption must not postpone the only due board for an entire sweep."""
    _, service = collection
    add_boards(service, discovery_clock.stamp(), range(2001))
    source_id = "source-1999" if interrupt == "stop" else "source-0000"
    previous = discovery_clock.stamp(-86400)
    service.db.execute("UPDATE sources SET last_scheduled_at=? WHERE id=?", (previous, source_id))
    stopping = Event()
    queue = service.queue_collection

    def interrupt_queue(*args, **kwargs):
        """Close the gate after the due decision and before the queue transaction."""
        monkeypatch.setattr(service, "queue_collection", queue)
        if interrupt == "pause":
            service.set_automation(True)
        elif interrupt == "disable":
            service.set_collection_switch(0, False)
        else:
            stopping.set()
        result = queue(*args, **kwargs)
        if interrupt == "pause":
            # The owner may resume before the scheduler sees the refusal.
            service.set_automation(False)
        return result

    monkeypatch.setattr(service, "queue_collection", interrupt_queue)
    service.schedule_due(stopping)
    assert service.db.one("SELECT 1 FROM tasks") is None
    assert service.db.one("SELECT last_scheduled_at FROM sources WHERE id=?", (source_id,)) == {
        "last_scheduled_at": previous
    }
    if interrupt == "disable":
        service.set_collection_switch(1, True)
    service.schedule_due()
    assert service.db.all("SELECT source_id FROM tasks") == [{"source_id": source_id}]
    service.schedule_due()
    assert service.db.one("SELECT count(*) AS n FROM collection_runs")["n"] == 1


def test_future_daily_cursor_does_not_block_the_sweep(collection, discovery_clock, monkeypatch):
    """After a clock rollback the daily board waits while both neighbors are scheduled."""
    _, service = collection
    # Display reads let next_due read the clock itself.
    monkeypatch.setattr(scheduling, "datetime", runs.datetime)
    rollback = 4 * 86400
    future = discovery_clock.stamp(rollback)
    add_boards(service, future, range(2002))
    service.db.execute(
        "UPDATE sources SET schedule=?,last_scheduled_at=? WHERE id='source-2000'",
        (encode({"kind": "daily", "times": ["09:00"]}), future),
    )
    expected = discovery_clock.stamp(rollback + 3600)
    assert service.get_collection()["next_run_at"] == expected
    assert service.get_source("source-2000")["next_run_at"] == expected
    service.schedule_due()
    service.db.execute(
        "UPDATE sources SET last_scheduled_at=? WHERE id IN ('source-0000','source-2001')",
        (discovery_clock.stamp(-86400),),
    )
    service.schedule_due()
    assert service.db.all("SELECT source_id FROM tasks") == [{"source_id": "source-2001"}]
    service.schedule_due()
    assert service.db.all("SELECT source_id FROM tasks ORDER BY source_id") == [
        {"source_id": "source-0000"},
        {"source_id": "source-2001"},
    ]
    assert service.db.one("SELECT last_scheduled_at FROM sources WHERE id='source-2000'") == {
        "last_scheduled_at": future
    }
    discovery_clock.advance(rollback + 3600)
    service.schedule_due()
    run = service.db.one("SELECT id,planned_at FROM collection_runs WHERE source_id='source-2000'")
    assert run["planned_at"] == expected
    # End the run so active work cannot hide a duplicate on the next sweep.
    service.cancel_run(run["id"])
    service.schedule_due()
    service.schedule_due()
    assert service.db.all("SELECT id FROM collection_runs WHERE source_id='source-2000'") == [
        {"id": run["id"]}
    ]


def test_scheduler_handles_removed_boundaries_and_newly_enabled_boards(collection, discovery_clock):
    """Resume after a deleted row, then wrap even if the last board was disabled."""
    _, service = collection
    add_boards(service, discovery_clock.stamp(), range(2004))
    service.db.execute(
        "UPDATE sources SET enabled=0,last_scheduled_at=? WHERE id IN ('source-0000','source-2002')",
        (discovery_clock.stamp(-86400),),
    )
    service.schedule_due()
    service.db.execute("DELETE FROM sources WHERE id='source-2000'")
    service.db.execute("UPDATE sources SET enabled=1 WHERE id IN ('source-0000','source-2002')")
    service.db.execute("UPDATE sources SET enabled=0 WHERE id='source-2003'")
    service.schedule_due()
    assert service.db.all("SELECT source_id FROM tasks") == [{"source_id": "source-2002"}]
    service.schedule_due()
    assert service.db.all("SELECT source_id FROM tasks ORDER BY source_id") == [
        {"source_id": "source-0000"},
        {"source_id": "source-2002"},
    ]


def test_collection_queue_preserves_pause_version_and_manual_controls(populated):
    workspace, service, _ = populated
    source_id = "source-0000"
    service.update_collection(CollectionWrite(enabled=False, expected_version=0))
    assert service.queue_collection(source_id, manual=False) is None
    assert service.queue_collection(source_id, expected_version=1)["payload"]["manual"]
    with pytest.raises(DomainError) as error:
        service.queue_collection(source_id, expected_version=0)
    assert error.value.status == 409
    workspace.db.execute("UPDATE sources SET enabled=0 WHERE id=?", (source_id,))
    service.update_collection(CollectionWrite(enabled=True, expected_version=1))
    assert service.queue_collection(source_id, manual=False) is None
    assert service.queue_collection(source_id, expected_version=1)["payload"]["manual"]
