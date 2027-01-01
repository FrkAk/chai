"""Deleted records leave neither their text nor file bytes in new copies."""

import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing

import pytest

from chai.desk.documents import DocumentCreate
from chai.errors import DomainError
from chai.store import backups, db
from chai.store.db import _Connection, write_verified_copy
from chai.store.operations import backup_file_for
from chai.store.snapshots import export_records
from chai.web.app import create_app
from chai.workspace import Workspace
from document_fixtures import text_pdf
from jobs.test_job_identity_bulk import store_blob


@pytest.mark.parametrize("kind", ["cv", "answers", "note", "job", "bulk"])
def test_deletion_clears_the_workspace_and_new_backups_even_during_export(
    app, client, tmp_path, kind
):
    """Pin the old pages until the deletion commits, then let the scheduler retry."""
    ws = app.state.workspace
    db = ws.db
    marker = "quartzcloudworkshop"
    job = ws.ingest_job({"posting": marker if kind in ("job", "bulk") else "Build APIs"})
    if kind == "note":
        record = ws.add_note(job["id"], {"body": marker})
        route = "notes"
    elif kind in ("cv", "answers"):
        application = ws.create_application({"job_id": job["id"]})
        pdf = text_pdf(marker)
        doc = ws.documents.create_document(
            DocumentCreate(
                application_id=application["id"],
                kind=kind,
                pdf={"name": "cv.pdf", "size": len(pdf)} if kind == "cv" else None,
                content={"answers": {"why": marker}} if kind == "answers" else None,
            )
        )
        if kind == "cv":
            grant = doc["uploads"]["pdf"]
            client.put(grant["url"], headers=grant["headers"], content=pdf).raise_for_status()
        record = ws.documents.get_document(doc["id"])
        if kind == "cv":
            assert marker in record["text"]
        route = "documents"
    else:
        record = job
        route = "jobs"

    with db.connect() as idle:
        idle.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        assert marker.encode() in db.path.read_bytes()
        with closing(export_records(db)) as export:
            assert any('"jobs":[' in chunk for chunk in export)
            next(export)
            version = {"expected_version": record["version"]}
            if kind == "bulk":
                result = ws.bulk_jobs({"action": "forget", "items": [{"id": job["id"], **version}]})
                assert result["succeeded"] == 1
            else:
                client.delete(f"/api/v1/{route}/{record['id']}", params=version).raise_for_status()
            assert db.cleanup_pending
            backup = tmp_path / "copy.sqlite"
            db.backup(backup)
            assert marker.encode() not in backup.read_bytes()
        db.retry_cleanup()
        assert not db.cleanup_pending
        for suffix in ("", "-wal", "-shm"):
            assert marker.encode() not in db.path.with_name(db.path.name + suffix).read_bytes()


def test_restart_finishes_a_bulk_deletion_cut_short(workspace, tmp_path):
    """Exit after one commit, before the batch can collect files or merge the index."""
    first = workspace.ingest_job({"posting": "quartzcloudworkshop"})
    second = workspace.ingest_job({"posting": "Keep this role."})
    store_blob(workspace, first["id"], b"Discard this attachment.")
    store_blob(workspace, second["id"], b"Keep this attachment.")
    script = """
import os, sys
from chai.workspace import Workspace
ws = Workspace(sys.argv[1])
forget = ws.forget_job
def once(*args, **kwargs):
    '''Leave after committing the first item.'''
    forget(*args, **kwargs)
    os._exit(9)
ws.forget_job = once
ws.bulk_jobs({"action": "forget", "items": [{"id": key, "expected_version": 1} for key in sys.argv[2:]]})
"""
    path = workspace.db.path
    killed = subprocess.run(
        [sys.executable, "-c", script, path, first["id"], second["id"]], timeout=30, check=False
    )
    assert killed.returncode == 9
    # A backup can start before another process has finished the batch.
    during = tmp_path / "during.sqlite"
    workspace.db.backup(during)
    scheduled = tmp_path / "scheduled.sqlite"
    with workspace.db.connect() as conn:
        write_verified_copy(conn, tmp_path / "temporary.sqlite", scheduled)
    backup = tmp_path / "after.sqlite"
    with Workspace(path).db.connect() as conn:
        assert [row[0] for row in conn.execute("SELECT id FROM jobs")] == [second["id"]]
        write_verified_copy(conn, tmp_path / "copy.sqlite", backup)
    for file in (path, during, scheduled, backup):
        data = file.read_bytes()
        assert b"Keep this attachment." in data
        assert b"Discard this attachment." not in data
        assert b"quartzcloudworkshop" not in data


def test_a_failed_checkpoint_does_not_reverse_a_committed_deletion(workspace, monkeypatch):
    """Keep cleanup pending when SQLite reports an error instead of a busy result."""
    job = workspace.ingest_job({"posting": "Build APIs"})
    note = workspace.add_note(job["id"], {"body": "Discard these words."})

    def fail(conn):
        """Simulate a full disk after commit."""
        raise sqlite3.OperationalError("disk is full")

    db = workspace.db
    with db.connect() as idle:
        idle.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        with monkeypatch.context() as patch:
            patch.setattr(_Connection, "clear_log", fail)
            assert workspace.delete_note(note["id"], note["version"]) == {"deleted": True}
        assert db.cleanup_pending and db.one("SELECT 1 FROM notes") is None
        db.retry_cleanup()
        assert not db.cleanup_pending
        assert b"Discard these words." not in db.path.read_bytes()


def test_full_index_cleanup_waits_for_room_without_blocking_start(workspace, tmp_path, monkeypatch):
    """Keep distinct index segments so merging them needs more pages than startup does."""
    for start in range(0, 1500, 250):
        with workspace.db.transaction() as conn:
            conn.executemany(
                "INSERT INTO jobs(id,title,company,posting,created_at,updated_at) "
                "VALUES(?, 'Planner', 'Example', ?, '2026-01-01', '2026-01-01')",
                [
                    (str(i), " ".join(f"city{i}route{j}" for j in range(50)))
                    for i in range(start, start + 250)
                ],
            )
    store_blob(workspace, "0", b"Discard this attachment.")
    workspace.db.execute("DELETE FROM files")
    limit = workspace.db.one("PRAGMA page_count")["page_count"] + 32
    path = tmp_path / "limited.sqlite"
    shutil.copyfile(workspace.db.path, path)
    connect = db._connect

    def limited(file):
        """Bound each new connection without filling the machine's disk."""
        conn = connect(file)
        conn.execute(f"PRAGMA max_page_count={limit}")
        return conn

    with monkeypatch.context() as patch:
        patch.setattr(db, "_connect", limited)
        ws = create_app(path, start_worker=False).state.workspace
        assert ws.list_jobs()["total"] == 1500
        note = ws.add_note("0", {"body": "Discard these words."})
        ws.delete_note(note["id"], note["version"])
        ws.db.retry_cleanup()
        assert ws.db.one("SELECT 1 FROM blobs")
        with pytest.raises(DomainError, match="Not enough free space for a backup") as refused:
            backup_file_for(ws)
        assert refused.value.status == 507
        attempt = backups.run_if_due(ws.db)
        assert attempt["error"] == "Not enough free space for a backup."
        assert not backups.scheduled(backups.backup_dir(ws.db))
        assert not list(tmp_path.glob(".chai-temp-*"))
    ws.db.retry_cleanup()
    assert ws.db.one("SELECT 1 FROM blobs") is None
    assert b"Discard this attachment." not in path.read_bytes()
    assert ws.list_jobs(q="city999route49")["total"] == 1
    assert ws.db.one("PRAGMA integrity_check")["integrity_check"] == "ok"


def test_a_broken_search_index_still_stops_startup(workspace):
    """Only SQLITE_FULL can defer the sweep."""
    workspace.db.execute("DROP TABLE jobs_fts")
    with pytest.raises(DomainError, match="no such table: jobs_fts"):
        Workspace(workspace.db.path)
