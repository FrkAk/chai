"""Scheduled local backups, pre-upgrade copies and the owner's access to them."""

import asyncio
import errno
import hashlib
import json
import shutil
import sqlite3
import stat
import subprocess
import sys
import threading
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from chai.actors import OWNER, acting_as, token_actor
from chai.common import now
from chai.errors import DomainError
from chai.jobs.discovery import DiscoveryService, SourceCreate
from chai.store import backups, compaction, operations
from chai.store.db import SCHEMA_VERSION, Database
from chai.store.migrations.upgrade import APPLICATION_ID
from chai.store.operations import restore_database
from chai.store.snapshots import export_records
from chai.web import background
from chai.web.app import create_app
from chai.worker import Worker
from chai.workspace import Workspace
from conftest import BASE_URL, PASSWORD
from doubles import StopAfterWaits


def no_room(monkeypatch, free=0):
    monkeypatch.setattr(
        compaction.shutil, "disk_usage", lambda _: shutil._ntuple_diskusage(10, 10, free)
    )


def opened_version(path):
    """Read the version of a marked, intact workspace."""
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("PRAGMA application_id").fetchone()[0] == APPLICATION_ID
        assert conn.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        return conn.execute("PRAGMA user_version").fetchone()[0]


def mode(path):
    return stat.S_IMODE(path.stat().st_mode)


# Starting a workspace


def test_a_fresh_workspace_takes_no_copy(tmp_path):
    """The first start creates the workspace in place."""
    Database(tmp_path / "fresh.sqlite")
    assert not list(tmp_path.glob("*.pre-*"))


# Scheduled backups


@pytest.mark.parametrize("kind", ["download", "grant", "scheduled", "update", "kept"])
def test_backups_leave_out_the_sign_in_secret(app, client, owner_token, tmp_path, kind):
    """Check all bytes, including free pages, and the password and key records."""
    workspace = app.state.workspace
    db = workspace.db
    auth = workspace.get_settings("auth")["data"]
    secret = auth["secret"].encode()
    with db.transaction() as conn:
        conn.execute("PRAGMA secure_delete=OFF")
        conn.execute(
            "INSERT INTO settings VALUES('removed',?,1,?)",
            (json.dumps(auth["secret"] * 256), now()),
        )
        conn.execute("DELETE FROM settings WHERE key='removed'")
    assert db.path.read_bytes().count(secret) > 1
    if kind == "scheduled":
        directory = backups.backup_dir(db)
        path = directory / backups.run_backup(db, directory, 3)["name"]
    elif kind == "update":
        path = Path(background.update_backup(db))
    else:
        if kind == "kept":
            kept = db.path.with_name("app.pre-schema-2.sqlite")
            db.backup(kept)
            before = kept.read_bytes()
            response = client.get("/api/v1/backups/" + kept.name, headers=owner_token["headers"])
            assert kept.read_bytes() == before
        elif kind == "grant":
            grant = client.post("/api/v1/backup/grant").json()
            response = client.get(grant["url"], headers=grant["headers"])
        else:
            response = client.get("/api/v1/backup", headers=owner_token["headers"])
        assert response.status_code == 200
        assert not list(db.path.parent.glob(".chai-temp-backup-*"))
        path = tmp_path / "download.sqlite"
        path.write_bytes(response.content)
    assert secret not in path.read_bytes()
    assert not list(path.parent.glob(path.name + "-*"))
    with closing(sqlite3.connect(path)) as copy:
        data = json.loads(copy.execute("SELECT data FROM settings WHERE key='auth'").fetchone()[0])
        assert data == {key: value for key, value in auth.items() if key != "secret"}
        query = "SELECT token_hash FROM api_tokens"
        assert copy.execute(query).fetchone()[0] == db.one(query)["token_hash"]
    assert workspace.get_settings("auth")["data"] == auth
    assert client.get("/api/v1/auth/session").json()["authenticated"]


def test_a_backup_is_verified_private_and_rotated(tmp_path, monkeypatch):
    workspace = Workspace(tmp_path / "chai.sqlite")
    directory = tmp_path / "backups"
    directory.mkdir(mode=0o700)
    for day in range(1, 5):
        (directory / f"chai-2025010{day}T000000Z.sqlite").write_bytes(b"old")
    (directory / ".chai-temp-backup-1-1.sqlite").write_bytes(b"interrupted")
    result = backups.run_backup(workspace.db, directory, 3)
    names = sorted(item.name for item in directory.iterdir())
    assert names == [
        "chai-20250103T000000Z.sqlite",
        "chai-20250104T000000Z.sqlite",
        result["name"],
    ]
    copy = directory / result["name"]
    assert opened_version(copy) == SCHEMA_VERSION
    assert mode(copy) == 0o600
    # The directory is created private, here or where the setting names.
    assert backups.backup_dir(workspace.db) == tmp_path / "backups"
    monkeypatch.setenv("CHAI_BACKUP_DIR", str(tmp_path / "elsewhere" / "copies"))
    directory = backups.backup_dir(workspace.db)
    assert directory == tmp_path / "elsewhere" / "copies"
    backups.run_backup(workspace.db, directory, 3)
    assert mode(directory) == 0o700
    assert len(backups.scheduled(directory)) == 1


def test_skipped_failed_and_disabled_backups_are_recorded(tmp_path, monkeypatch, caplog):
    workspace = Workspace(tmp_path / "chai.sqlite")
    with monkeypatch.context() as patch:
        no_room(patch)
        assert backups.run_backup(workspace.db, tmp_path / "backups", 3) is None
        assert "Scheduled backup skipped" in caplog.text
        assert backups.scheduled(tmp_path / "backups") == []
        attempt = backups.run_if_due(workspace.db)
    assert attempt["outcome"] == "skipped" and attempt["name"] is None
    assert backups.last_attempt(workspace.db)["outcome"] == "skipped"
    assert backups.status(workspace.db)["ok"] is False

    def broken(*_):
        raise OSError("synthetic disk failure")

    # After a skipped or failed attempt the next one waits an hour, not one cycle.
    later = datetime.now(UTC) + timedelta(hours=backups.RETRY_HOURS, minutes=1)
    with monkeypatch.context() as patch:
        patch.setattr(backups, "run_backup", broken)
        assert backups.run_if_due(workspace.db) is None
        attempt = backups.run_if_due(workspace.db, later)
        assert backups.run_if_due(workspace.db, later + timedelta(minutes=30)) is None
    assert attempt["outcome"] == "failed"
    assert attempt["error"] == "synthetic disk failure"
    assert backups.last_attempt(workspace.db)["error"] == "synthetic disk failure"
    assert backups.status(workspace.db)["ok"] is False

    # Keeping zero disables scheduled backups.
    monkeypatch.setenv("CHAI_BACKUP_KEEP", "0")
    assert backups.due(workspace.db) is False
    assert backups.run_if_due(workspace.db) is None
    assert backups.scheduled(tmp_path / "backups") == []
    assert backups.status(workspace.db)["enabled"] is False
    monkeypatch.setenv("CHAI_BACKUP_KEEP", "not a number")
    assert backups.backup_keep() == backups.DEFAULT_KEEP


def test_a_backup_runs_when_due_and_not_before(tmp_path):
    workspace = Workspace(tmp_path / "chai.sqlite")
    attempt = backups.run_if_due(workspace.db)
    assert attempt["outcome"] == "ok"
    newest = backups.scheduled(tmp_path / "backups")[0][0]
    assert backups.run_if_due(workspace.db, newest + timedelta(hours=23)) is None
    assert len(backups.scheduled(tmp_path / "backups")) == 1
    assert backups.due(workspace.db, newest + timedelta(hours=24))
    status = backups.status(workspace.db)
    assert status["ok"] is True and status["last_at"] and status["age_hours"] < 1
    assert backups.last_attempt(workspace.db) == attempt


def test_a_backup_waits_for_a_moved_workspace(tmp_path, monkeypatch):
    """Losing the folder before or after the due check leaves the scheduler able to retry."""
    folder = tmp_path / "workspace"
    db = Database(folder / "chai.sqlite")
    monkeypatch.setattr("chai.home.background_home", (folder, folder.stat()))
    assert backups.due(db)
    moved = folder.rename(tmp_path / "moved")
    with pytest.raises(FileNotFoundError):
        backups.run_backup(db, folder / "nested" / "copies", 3)
    assert backups.run_if_due(db) is None
    assert not folder.exists()
    moved.rename(folder)
    assert backups.run_if_due(db)["outcome"] == "ok"


def test_a_backup_leaves_files_in_a_replacement_folder_alone(tmp_path, monkeypatch):
    """A temporary copy at the old address belongs to the new folder."""
    folder = tmp_path / "workspace"
    db = Database(folder / "chai.sqlite")
    monkeypatch.setattr("chai.home.background_home", (folder, folder.stat()))
    folder.rename(tmp_path / "moved")
    directory = backups.backup_dir(db)
    directory.mkdir(parents=True)
    copy = directory / ".chai-temp-backup-123-456.sqlite"
    copy.write_bytes(b"other workspace")
    with pytest.raises(FileNotFoundError):
        backups.run_backup(db, directory, 3)
    assert copy.read_bytes() == b"other workspace"


class IdleDiscovery:
    def schedule_due(self, stopping):
        return None


def test_the_worker_backs_up_on_its_cycle_and_survives_a_failure(tmp_path, monkeypatch):
    workspace = Workspace(tmp_path / "chai.sqlite")
    worker = Worker(workspace, IdleDiscovery())
    worker.prune_seconds = 10**9
    worker._schedule_loop(StopAfterWaits())
    assert len(backups.scheduled(tmp_path / "backups")) == 1
    assert worker.heartbeat_age() is not None
    # Not due again: the next cycle leaves the one backup.
    worker._schedule_loop(StopAfterWaits())
    assert len(backups.scheduled(tmp_path / "backups")) == 1

    def broken(*_):
        raise sqlite3.OperationalError("synthetic failure")

    for item in (tmp_path / "backups").iterdir():
        item.unlink()
    monkeypatch.setattr(backups, "run_backup", broken)
    worker._schedule_loop(StopAfterWaits())
    assert backups.last_attempt(workspace.db)["outcome"] == "failed"


# Owner access and /health


@pytest.fixture
def kept(app):
    """The owner's app with one scheduled backup and one pre-upgrade copy beside it."""
    db = app.state.workspace.db
    backups.run_backup(db, backups.backup_dir(db), 3)
    copy = db.path.with_name(db.path.stem + ".pre-schema13-20260101T080000Z.sqlite")
    shutil.copyfile(db.path, copy)
    return db


def test_the_owner_lists_downloads_and_deletes_kept_copies(kept, client):
    # Only the SQLite file counts as a kept copy.
    renamed = kept.path.with_name(kept.path.stem + ".pre-schema-2.sqlite")
    shutil.copyfile(kept.path, renamed)
    kept.path.with_name(kept.path.stem + ".pre-schema-2-archive.json").write_text("{}")
    listed = client.get("/api/v1/backups").json()
    assert {item["name"]: item["kind"] for item in listed["items"]}[renamed.name] == "pre_upgrade"
    assert len(listed["items"]) == 3
    renamed.unlink()
    listed = client.get("/api/v1/backups").json()
    kinds = {item["kind"]: item for item in listed["items"]}
    assert set(kinds) == {"scheduled", "pre_upgrade"}
    assert listed["schedule"]["keep"] == 3 and listed["schedule"]["ok"] is True
    daily, copy = kinds["scheduled"], kinds["pre_upgrade"]
    assert daily["size_bytes"] > 0 and daily["created_at"].endswith("Z")
    assert copy["created_at"] == "2026-01-01T08:00:00Z"

    response = client.get("/api/v1/backups/" + daily["name"])
    assert response.status_code == 200
    assert response.content[:16] == b"SQLite format 3\x00"
    assert daily["name"] in response.headers["content-disposition"]

    refused = client.delete("/api/v1/backups/" + daily["name"])
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "backup_scheduled"
    deleted = client.delete("/api/v1/backups/" + copy["name"])
    assert deleted.json() == {"deleted": True, "name": copy["name"]}
    assert not kept.path.with_name(copy["name"]).exists()
    assert [item["kind"] for item in client.get("/api/v1/backups").json()["items"]] == ["scheduled"]


def test_names_outside_the_listing_are_not_found(kept, app, owner_token):
    """Exact names of the listing only; an owner token reaches them (agents: test_parity)."""
    headers = owner_token["headers"]
    kept.path.with_name("unrelated.sqlite").write_bytes(b"synthetic")
    with TestClient(app, base_url="http://localhost:8080") as client:
        for name in (
            kept.path.name,
            "unrelated.sqlite",
            "..%2F" + kept.path.name,
            "chai-20990101T000000Z.sqlite",
        ):
            for method in ("GET", "DELETE"):
                response = client.request(method, "/api/v1/backups/" + name, headers=headers)
                # An encoded separator never reaches the handler as a name.
                expected = (404, 405) if ".." in name else (404,)
                assert response.status_code in expected, (method, name)
        assert kept.path.is_file()
        items = client.get("/api/v1/backups", headers=headers).json()["items"]
        copy = next(item["name"] for item in items if item["kind"] == "pre_upgrade")
        assert client.get("/api/v1/backups/" + items[0]["name"], headers=headers).is_success
        assert client.delete("/api/v1/backups/" + copy, headers=headers).is_success
    # The service itself matches exact names of the listing only.
    for name in ("../" + kept.path.name, "backups/../" + kept.path.name, "/etc/passwd", ""):
        with pytest.raises(DomainError) as missing:
            backups.find(kept, name)
        assert missing.value.status == 404


def test_health_reports_the_backup_and_the_worker(app, client):
    workspace = app.state.workspace
    body = client.get("/health").json()
    assert body["status"] == "ok"
    assert body["backup"] == {"last_at": None, "age_hours": None, "ok": False}
    assert body["worker"] == {"heartbeat_age_seconds": None}
    assert not (workspace.db.path.parent / "backups").exists()
    # The scheduler's first cycle writes the first backup and beats.
    workspace.worker = Worker(workspace, IdleDiscovery())
    workspace.worker.prune_seconds = 10**9
    workspace.worker._schedule_loop(StopAfterWaits())
    workspace.worker.thread = threading.current_thread()  # a live scheduler thread
    body = client.get("/health").json()
    assert body["status"] == "ok" and body["backup"]["ok"] is True
    assert body["worker"]["heartbeat_age_seconds"] is not None
    # A scheduler that stops cycling fails the healthcheck.
    workspace.worker.beat -= workspace.worker.stall_seconds + 1
    stalled = client.get("/health")
    assert stalled.status_code == 503
    assert stalled.json()["status"] == "worker_stalled"


# Restore


@pytest.mark.parametrize("legacy", [False, True])
@pytest.mark.parametrize("destination", ["same", "other", "empty"])
def test_restoring_a_backup_renews_sign_in(app, client, owner_token, tmp_path, legacy, destination):
    """Keep the local password, or the backup's on a new workspace without one."""
    workspace = app.state.workspace
    secret = workspace.get_settings("auth")["data"]["secret"]
    backup = tmp_path / "backup.sqlite"
    if legacy:
        workspace.db.backup(backup)
    else:
        backup.write_bytes(client.get("/api/v1/backup").content)
    assert (secret.encode() in backup.read_bytes()) == legacy
    password = PASSWORD
    if destination != "same":
        app = create_app(tmp_path / "new" / "chai.sqlite", start_worker=False)
        workspace = app.state.workspace
        if destination == "other":
            password = "another-synthetic-password"
            app.state.auth.setup(password)
    local = workspace.get_settings("auth")["data"].get("secret")
    restore_database(workspace, backup)
    renewed = workspace.get_settings("auth")["data"]["secret"]
    assert renewed and renewed not in (secret, local)
    assert app.state.auth.login(password)
    tokens = app.state.auth.list_tokens()["items"]
    assert [(item["id"], item["state"]) for item in tokens] == (
        [(owner_token["id"], "ended")] if destination == "same" else []
    )


def test_a_backup_keeps_exact_files_and_a_restore_keeps_provider_requests(workspace, tmp_path):
    original = workspace.ingest_job({"title": "Synthetic engineer", "posting": "Build."})
    value = b"synthetic file bytes"
    sha = hashlib.sha256(value).hexdigest()
    with workspace.db.transaction() as c:
        c.execute("INSERT INTO blobs VALUES(?,?,?)", (sha, value, len(value)))
        c.execute(
            "INSERT INTO files(id,sha256,name,size,job_id,created_at) VALUES(?,?,?,?,?,?)",
            ("f1", sha, "source.tex", len(value), original["id"], now()),
        )
    discovery = DiscoveryService(workspace)
    provider = discovery.providers.get("linkedin")
    workspace.db.backup(tmp_path / "before-requests.sqlite")
    with closing(sqlite3.connect(tmp_path / "before-requests.sqlite")) as copy:
        assert copy.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert copy.execute("SELECT content FROM blobs").fetchone()[0] == value
    deadline = (datetime.now(UTC) + timedelta(minutes=20)).isoformat(timespec="microseconds")
    workspace.db.execute(
        "UPDATE providers SET runtime=? WHERE id='linkedin'",
        (
            json.dumps(
                {
                    "events": [datetime.now(UTC).timestamp()],
                    "cooldown_until": deadline,
                    "total_requests": 1,
                }
            ),
        ),
    )
    # The installation's tokens stay as they are, with their last context read.
    token = ("t1", "Agent", "synthetic-hash", now(), now(), "agent", "2026-01-02T03:04:05Z")
    workspace.db.execute(
        "INSERT INTO api_tokens(id,name,token_hash,created_at,expires_at,kind,scope,"
        "context_read_at) VALUES(?,?,?,?,?,?,'interactive',?)",
        token,
    )
    restore_database(workspace, tmp_path / "before-requests.sqlite")
    assert workspace.db.one("SELECT * FROM api_tokens")["context_read_at"] == token[-1]
    restored = discovery.providers.get("linkedin")
    assert restored["runtime"]["cooldown_until"] == deadline
    assert restored["runtime"]["requests_day"] == 1
    assert restored["policy"] == provider["policy"]


def test_a_refused_or_failed_restore_leaves_the_workspace_as_it_was(
    workspace, tmp_path, monkeypatch
):
    kept = workspace.ingest_job({"title": "Synthetic engineer", "posting": "Build APIs."})
    # A restore that fails after the copy began is rolled back and the worker restarts.
    DiscoveryService(workspace)  # its providers' runtime is carried over the copy
    backup = tmp_path / "backup.sqlite"
    workspace.db.backup(backup)
    later = workspace.ingest_job({"title": "Later engineer", "posting": "Run services."})
    workspace.set_settings("auth", {"secret": "synthetic-secret"})
    workspace.set_settings("generation", {"value": 3})
    workspace.db.execute(
        "INSERT INTO api_tokens(id,name,token_hash,created_at,expires_at,kind,scope,generation) "
        "VALUES('t1','Agent','synthetic-hash',?,?,'agent','interactive',3)",
        (now(), now()),
    )
    credentials = "SELECT key,data FROM settings WHERE key IN ('auth','generation','recovery')"
    kept_credentials = workspace.db.all(credentials), workspace.db.all("SELECT * FROM api_tokens")
    calls = []
    workspace.worker = SimpleNamespace(
        stop=lambda: calls.append("stop"), start=lambda: calls.append("start")
    )

    def broken(*_):
        raise RuntimeError("Synthetic failure while restoring.")

    monkeypatch.setattr(operations, "preserve_provider_runtime", broken)
    with pytest.raises(RuntimeError):
        restore_database(workspace, backup)
    assert calls == ["stop", "start"]
    assert {job["id"] for job in workspace.list_jobs()["items"]} == {kept["id"], later["id"]}
    # The secret, the generation and the tokens are as they were, and no recovery began.
    assert (workspace.db.all(credentials), workspace.db.all("SELECT * FROM api_tokens")) == (
        kept_credentials
    )
    assert workspace.db.one("PRAGMA quick_check")["quick_check"] == "ok"
    assert not list(workspace.db.path.parent.glob("*rollback*"))
    assert not list(workspace.db.path.parent.glob("*.restoring"))


def test_a_restore_keeps_only_the_installations_own_triggers_and_views(workspace, tmp_path):
    """A backup is a whole database: its own triggers and views never come along."""
    schema = (
        "SELECT type,name,sql FROM sqlite_master WHERE type IN ('trigger','view') ORDER BY name"
    )
    own = workspace.db.all(schema)
    backup = tmp_path / "crafted.sqlite"
    workspace.db.backup(backup)
    with closing(sqlite3.connect(backup)) as crafted:
        crafted.executescript(
            """
            CREATE TRIGGER planted AFTER INSERT ON api_tokens BEGIN
              INSERT INTO api_tokens(id,name,token_hash,created_at,kind)
              VALUES('planted-' || NEW.id,'Planted','synthetic-hash',NEW.created_at,'owner');
            END;
            CREATE VIEW planted_view AS SELECT * FROM api_tokens;
            DROP TRIGGER jobs_ai;
            CREATE TRIGGER jobs_ai AFTER INSERT ON jobs BEGIN
              DELETE FROM notes;
            END;
            """
        )
        crafted.commit()
    workspace.db.execute(
        "INSERT INTO api_tokens(id,name,token_hash,created_at,expires_at,kind,scope) "
        "VALUES(?,?,?,?,?,?,?)",
        ("t1", "Agent", "synthetic-agent-hash", now(), now(), "agent", "interactive"),
    )
    restore_database(workspace, backup)
    assert workspace.db.all(schema) == own
    assert [row["id"] for row in workspace.db.all("SELECT id FROM api_tokens")] == ["t1"]
    job = workspace.ingest_job({"title": "Synthetic engineer", "posting": "Searchable APIs."})
    assert workspace.list_jobs(q="Searchable")["items"][0]["id"] == job["id"]


def test_restore_refuses_rows_that_violate_a_check_constraint(workspace, tmp_path):
    """The layout can match even when a row violates a constraint."""
    workspace.ingest_job({"title": "Synthetic engineer", "posting": "Build APIs."})
    backup = tmp_path / "invalid.sqlite"
    workspace.db.backup(backup)
    with closing(sqlite3.connect(backup)) as conn:
        conn.executescript("PRAGMA ignore_check_constraints=ON; UPDATE jobs SET triage='bad'")
    before = workspace.db.path.read_bytes()
    with pytest.raises(DomainError) as refused:
        restore_database(workspace, backup)
    assert refused.value.code == "backup_integrity"
    assert workspace.db.path.read_bytes() == before


def test_a_backup_with_weaker_tables_is_refused(workspace, tmp_path):
    """A backup whose tables differ from this schema, such as a token table without its
    kind check, is refused before anything changes."""
    backup = tmp_path / "weakened.sqlite"
    workspace.db.backup(backup)
    with closing(sqlite3.connect(backup)) as crafted:
        sql = crafted.execute("SELECT sql FROM sqlite_master WHERE name='api_tokens'").fetchone()
        weakened = sql[0].replace("CHECK(kind IN ('owner','agent'))", "")
        assert weakened != sql[0]
        crafted.executescript(
            f"ALTER TABLE api_tokens RENAME TO previous; {weakened};"
            "INSERT INTO api_tokens SELECT * FROM previous; DROP TABLE previous;"
        )
    before = workspace.db.all("SELECT key,data FROM settings")
    with pytest.raises(DomainError) as refused:
        restore_database(workspace, backup)
    assert refused.value.code == "backup_schema"
    assert workspace.db.all("SELECT key,data FROM settings") == before


def test_restore_and_restart_keep_the_saved_settings_and_their_version(app, tmp_path):
    """Restore the settings at backup time, with the version they had then, and the row
    chai no longer reads."""
    workspace, preferences = app.state.workspace, app.state.preferences
    workspace.db.execute(
        "INSERT INTO settings(key,data,version,updated_at) VALUES('search_criteria',?,7,?)",
        ('{"titles":["Synthetic role"]}', now()),
    )
    unread = "SELECT * FROM settings WHERE key='search_criteria'"
    before = workspace.db.all(unread)
    saved = preferences.update_settings({"expected_version": 0, "spoken_languages": ["de"]})
    backup = tmp_path / "settings.sqlite"
    workspace.db.backup(backup)
    preferences.update_settings({"expected_version": 1, "spoken_languages": []})
    workspace.db.execute("DELETE FROM settings WHERE key='search_criteria'")
    restore_database(workspace, backup)
    restarted = create_app(workspace.db.path, start_worker=False)
    assert restarted.state.preferences.get_preferences()["settings"] == saved
    assert restarted.state.workspace.db.all(unread) == before


@pytest.mark.parametrize(
    ("data", "status", "code"),
    [(b"SQLite format 3\x00", 503, "restoring"), (b"invalid", 422, "backup_format")],
)
async def test_an_upload_leaves_another_restore_in_charge(app, data, status, code):
    """An exchange starts while this request is still receiving its backup."""
    workspace = app.state.workspace

    async def stream():
        """Finish this upload during the other exchange."""
        yield data
        workspace.maintenance = True

    with pytest.raises(DomainError) as refused:
        await operations.restore_upload(workspace, SimpleNamespace(headers={}, stream=stream))
    assert (refused.value.status, refused.value.code) == (status, code)
    assert workspace.maintenance
    assert not list(workspace.db.path.parent.glob(".chai-temp-restore-*.sqlite"))


async def test_a_late_upload_cannot_replace_changes_after_a_restore(app, owner_session):
    """The dashboard stays open during an upload and a completed restore ends its session."""
    workspace = app.state.workspace
    cookie, csrf = owner_session
    path = "/api/v1/backup/restore"
    async with (
        asyncio.timeout(10),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url=BASE_URL,
            cookies={app.state.auth.cookie: cookie},
            headers={"X-CSRF-Token": csrf},
        ) as client,
    ):
        backup = (await client.get("/api/v1/backup")).content

        async def late():
            """Pause after one chunk until the other restore and a new edit finish."""
            yield backup[:20]
            assert (await client.get("/api/v1/auth/session")).status_code == 200
            assert (await client.post(path, content=backup)).status_code == 200
            workspace.ingest_job({"title": "Synthetic engineer", "posting": "Build."})
            yield backup[20:]

        response = await client.post(path, content=late())
    assert response.status_code == 401
    assert workspace.list_jobs()["total"] == 1
    assert not workspace.maintenance


@pytest.mark.parametrize("browser", [True, False])
def test_restore_rechecks_the_owner_after_validation(
    app, client, owner_token, monkeypatch, browser
):
    """A session or key that ended during validation cannot replace the workspace."""
    backup = client.get("/api/v1/backup").content
    workspace = app.state.workspace
    workspace.ingest_job({"title": "Synthetic engineer", "posting": "Build."})
    schema = operations.fresh_schema

    def validate(query):
        """End the request's credential before the exchange."""
        with acting_as(OWNER):
            if browser:
                app.state.auth.logout()
            else:
                app.state.auth.revoke_token(owner_token["id"])
        return schema(query)

    monkeypatch.setattr(operations, "fresh_schema", validate)
    response = client.post(
        "/api/v1/backup/restore", content=backup, headers={} if browser else owner_token["headers"]
    )
    assert response.status_code == 401
    assert workspace.list_jobs()["total"] == 1
    assert not workspace.maintenance


def test_a_restore_starts_in_recovery_until_the_owner_completes_it(app, client, tmp_path):
    """After a restore no job site is contacted: sources are off, collect tasks cancelled and
    nothing is claimed. The owner signs in again and reads locally; recovery outlives a
    restart and holds until the owner completes it, and the sources stay off after it."""
    workspace, discovery, auth = app.state.workspace, app.state.discovery, app.state.auth
    sources = sorted(
        discovery.create_source(
            SourceCreate(name=board, kind="greenhouse", config={"board": board}, enabled=True)
        )["id"]
        for board in ("example", "other")
    )
    # One first check runs, the other waits.
    running = discovery.claim_task("synthetic-worker")
    backup = tmp_path / "backup.sqlite"
    workspace.db.backup(backup)
    assert opened_version(backup) == SCHEMA_VERSION
    restored = client.post(
        "/api/v1/backup/restore",
        content=backup.read_bytes(),
        headers={"Content-Type": "application/vnd.sqlite3"},
    )
    assert restored.json()["sign_in_required"]
    assert opened_version(workspace.db.path) == SCHEMA_VERSION
    assert not list(workspace.db.path.parent.glob("*.restoring"))
    assert not any(discovery.get_source(source)["enabled"] for source in sources)
    states = {row["id"]: row["state"] for row in workspace.db.all("SELECT id,state FROM tasks")}
    assert set(states.values()) == {"cancelled"} and len(states) == 2 and running["id"] in states
    assert discovery.claim_task("synthetic-worker") is None
    # The browser that restored is signed out; a new sign-in reads, nothing goes out.
    assert client.get("/api/v1/jobs").status_code == 401
    cookie, session = auth.login(PASSWORD)
    client.cookies.set(auth.cookie, cookie)
    client.headers["X-CSRF-Token"] = session["csrf"]
    assert client.get("/api/v1/jobs").status_code == 200
    run = {"source_id": sources[0], "expected_version": discovery.get_source(sources[0])["version"]}
    imported = {"url": "https://jobs.example.org/1"}
    for path, body in (("/api/v1/sources/run", run), ("/api/v1/jobs", imported)):
        refused = client.post(path, json=body).json()
        assert refused["error"]["code"] == "recovery_required", path
    recovery = client.get("/api/v1/automation").json()["recovery"]
    assert recovery["cause"] == "restore" and recovery["sources"] == sources
    assert recovery["generation"] == workspace.get_settings("generation")["data"]["value"]
    # Another start on the file is still in recovery.
    again = create_app(workspace.db.path, start_worker=False)
    assert again.state.discovery.providers.hold() == "recovery_required"
    completed = client.post("/api/v1/recovery/complete").json()
    assert completed["recovery"] is None and discovery.providers.hold() is None
    assert not any(discovery.get_source(source)["enabled"] for source in sources)
    changes = workspace.db.all(
        "SELECT kind FROM events WHERE subject_type='recovery' ORDER BY created_at"
    )
    assert [row["kind"] for row in changes] == ["recovery_started", "recovery_completed"]


def kill_restore(path, backup):
    """Restore ``backup`` over ``path`` in another process, killed right after the page
    copy commits: the state a crash leaves before the fixups."""
    script = (
        "import os, sys\n"
        "from chai.store import operations\n"
        "from chai.workspace import Workspace\n"
        "operations.own_schema = lambda *args: os._exit(9)\n"
        "operations.restore_database(Workspace(sys.argv[1]), sys.argv[2])\n"
    )
    killed = subprocess.run([sys.executable, "-c", script, path, backup], check=False, timeout=120)
    assert killed.returncode == 9
    assert (path.parent / f"{path.name}.restoring").exists()


def test_a_restore_killed_after_its_page_copy_trusts_nothing_it_left(app, owner_session, tmp_path):
    """A restore killed between its page copy and its fixups leaves a crafted backup's
    trigger, tokens and password in the file. The next start replaces the triggers, ends
    every token, moves the generation past them, puts the owner's password back and
    enters recovery."""
    path, auth = app.state.workspace.db.path, app.state.auth
    token = auth.create_token("Synthetic agent", "agent", "interactive")
    backup = tmp_path / "backup.sqlite"
    app.state.workspace.db.backup(backup)
    crafted = "chai_synthetic_crafted"
    with closing(sqlite3.connect(backup)) as conn:
        conn.executescript(
            "CREATE TRIGGER keep_open AFTER INSERT ON events WHEN NEW.kind='recovery_started' "
            "BEGIN DELETE FROM settings WHERE key='recovery'; END;"
        )
        conn.execute(
            "INSERT INTO api_tokens(id,name,token_hash,created_at,expires_at,kind,scope,"
            "generation) VALUES('crafted','Crafted',?,?,'2999-01-01T00:00:00+00:00','agent',"
            "'interactive',99)",
            (hashlib.sha256(crafted.encode()).hexdigest(), now()),
        )
        conn.commit()
    # The owner changed the password after the backup was made.
    auth.change_password(PASSWORD, "synthetic-password-now")
    kill_restore(path, backup)
    cookie, csrf = owner_session
    restarted = create_app(path, start_worker=False)
    with TestClient(
        restarted, base_url=BASE_URL, cookies={restarted.state.auth.cookie: cookie}
    ) as client:
        client.headers["X-CSRF-Token"] = csrf
        workspace = restarted.state.workspace
        recovery = workspace.get_settings("recovery")["data"]
        assert recovery["cause"] == "restore_interrupted"
        assert recovery["generation"] > 99
        assert restarted.state.discovery.providers.hold() == "recovery_required"
        assert not workspace.db.one("SELECT 1 AS x FROM sqlite_master WHERE name='keep_open'")
        assert workspace.db.one("SELECT count(*) AS n FROM api_tokens")["n"] == 0
        assert client.get("/api/v1/jobs").status_code == 401
        for secret in (token["token"], crafted):
            response = client.get("/api/v1/jobs", headers={"Authorization": "Bearer " + secret})
            assert response.status_code == 401
        restarted.state.auth.login("synthetic-password-now")
        with pytest.raises(DomainError):
            restarted.state.auth.login(PASSWORD)
        assert not (path.parent / f"{path.name}.restoring").exists()


def test_a_failed_rollback_keeps_the_workspace_closed_until_a_restart(
    app, owner_session, tmp_path, monkeypatch
):
    """When a restore's fixups fail and putting the previous file back fails too, the
    restore's marker stays: requests get 503 and no work starts until a restart, which
    enters recovery."""
    workspace = app.state.workspace
    backup = tmp_path / "backup.sqlite"
    workspace.db.backup(backup)
    calls = []
    workspace.worker = SimpleNamespace(
        stop=lambda timeout=5: calls.append("stop"), start=lambda: calls.append("start")
    )
    connect, failed = sqlite3.connect, []

    def fixups(conn, cause):
        """Fail the restore's fixups after its page copy."""
        failed.append(cause)
        raise RuntimeError("Synthetic failure while restoring.")

    def rollback_fails(name, *args, **kwargs):
        """Fail opening the rollback copy once the fixups failed."""
        if failed and "rollback" in Path(name).name:
            raise sqlite3.OperationalError("Synthetic failure while rolling back.")
        return connect(name, *args, **kwargs)

    cookie, csrf = owner_session
    with TestClient(app, base_url=BASE_URL, cookies={app.state.auth.cookie: cookie}) as client:
        client.headers["X-CSRF-Token"] = csrf
        calls.clear()
        monkeypatch.setattr(operations, "enter_recovery", fixups)
        monkeypatch.setattr(operations.sqlite3, "connect", rollback_fails)
        restored = client.post(
            "/api/v1/backup/restore",
            content=backup.read_bytes(),
            headers={"Content-Type": "application/vnd.sqlite3"},
        )
        monkeypatch.undo()
        assert restored.status_code >= 400
        assert calls == ["stop"]
        assert client.get("/api/v1/jobs").status_code == 503
    assert (workspace.db.path.parent / f"{workspace.db.path.name}.restoring").exists()
    restarted = create_app(workspace.db.path, start_worker=False)
    with TestClient(restarted, base_url=BASE_URL):
        recovery = restarted.state.workspace.get_settings("recovery")["data"]
        assert recovery["cause"] == "restore_interrupted"


@pytest.mark.parametrize("paused", [True, False, None])
def test_a_restore_keeps_the_owners_pause(app, client, tmp_path, paused):
    """The pause is the owner's current intent: a restore neither lifts it nor brings a
    backup's own pause back, also to an installation that was never paused (None)."""
    workspace = app.state.workspace
    backup = tmp_path / "backup.sqlite"
    client.patch("/api/v1/automation", json={"paused": not paused})
    workspace.db.backup(backup)
    if paused is None:
        workspace.db.execute("DELETE FROM settings WHERE key='automation'")
    else:
        client.patch("/api/v1/automation", json={"paused": paused})
    restore_database(workspace, backup)
    assert workspace.get_settings("automation")["data"].get("paused", False) is bool(paused)


def test_a_restore_that_cannot_write_its_marker_changes_nothing(
    app, owner_session, tmp_path, monkeypatch
):
    """A restore whose marker write fails partway (a full disk) leaves no marker behind:
    the workspace serves on as it was, and the next start keeps every token and the
    owner's pause."""
    workspace, auth = app.state.workspace, app.state.auth
    token = auth.create_token("Synthetic agent", "agent", "interactive")
    backup = tmp_path / "backup.sqlite"
    workspace.db.backup(backup)

    def full(data, file):
        """Write the start of the marker, then fail as a full disk does."""
        file.write(json.dumps(data)[:8])
        raise OSError(errno.ENOSPC, "No space left on device")

    cookie, csrf = owner_session
    with TestClient(app, base_url=BASE_URL, cookies={auth.cookie: cookie}) as client:
        client.headers["X-CSRF-Token"] = csrf
        client.patch("/api/v1/automation", json={"paused": True})
        monkeypatch.setattr(operations.json, "dump", full)
        with pytest.raises(OSError, match="No space left"):
            client.post(
                "/api/v1/backup/restore",
                content=backup.read_bytes(),
                headers={"Content-Type": "application/vnd.sqlite3"},
            )
        monkeypatch.undo()
        assert client.get("/api/v1/jobs").status_code == 200
    assert not list(tmp_path.glob("*restoring*"))
    restarted = create_app(workspace.db.path, start_worker=False)
    with TestClient(restarted, base_url=BASE_URL) as client:
        settings = restarted.state.workspace
        assert settings.get_settings("recovery")["data"] == {}
        assert settings.get_settings("automation")["data"]["paused"]
        answer = client.get("/api/v1/jobs", headers={"Authorization": "Bearer " + token["token"]})
        assert answer.status_code == 200


@pytest.mark.parametrize("content", [b"", b"{}"])
def test_a_restore_marker_without_settings_keeps_the_owners(app, content):
    """A restore marker without the settings it should carry (empty or malformed, which
    no restore leaves) cannot tell what was copied: the start still ends every token and
    enters recovery, and the owner's password and pause stay."""
    workspace, auth = app.state.workspace, app.state.auth
    token = auth.create_token("Synthetic agent", "agent", "interactive")
    app.state.discovery.set_automation(True)
    restoring = workspace.db.path.parent / f"{workspace.db.path.name}.restoring"
    restoring.touch(mode=0o600)
    restoring.write_bytes(content)
    restarted = create_app(workspace.db.path, start_worker=False)
    with TestClient(restarted, base_url=BASE_URL) as client:
        settings = restarted.state.workspace
        assert settings.get_settings("recovery")["data"]["cause"] == "restore_interrupted"
        assert settings.get_settings("automation")["data"]["paused"]
        assert settings.get_settings("updates")["data"]["daily"] is False
        answer = client.get("/api/v1/jobs", headers={"Authorization": "Bearer " + token["token"]})
        assert answer.status_code == 401
        restarted.state.auth.login(PASSWORD)
        assert not restoring.exists()


def ai_usage(tokens):
    """What AI runs used in every hour of 9 days, with all kinds of work in each."""
    names = ("runs", "unreported", "input_tokens", "cached_input_tokens", "output_tokens")
    programs = {program: dict.fromkeys(names, tokens) for program in ("claude", "codex")}
    kinds = ("check_job", "read_cv", "propose_searches", "make_cv")
    hours = [f"2026-03-{day:02}T{hour:02}" for day in range(1, 10) for hour in range(24)]
    return {"hours": {hour: dict.fromkeys(kinds, programs) for hour in hours}}


def test_interrupted_restore_keeps_a_full_day_of_judging(app, tmp_path):
    """A full day with every answer pending fits uncompressed beside the owner's settings
    and more hours of AI usage than chai keeps."""
    workspace = app.state.workspace
    backup = tmp_path / "before.sqlite"
    workspace.set_settings("ai_usage", ai_usage(1))
    workspace.db.backup(backup)
    workspace.set_settings("ai_usage", ai_usage(10**9))
    plan = workspace.set_settings("ai_plan", {"codex": {"attempt": now()}})
    stamp = now()
    starts = [[stamp, f"{i:0100x}"] for i in range(1000)]
    history = {
        "started": starts,
        "pending": {job: ["a" * 32, "claude"] for _, job in starts},
        "seen_at": stamp,
        "reports": {
            cli: {"state": "pending_quota", "since": stamp, "at": stamp}
            for cli in ("claude", "codex")
        },
    }
    workspace.set_settings("matching", {"daily_limit": 1000})
    workspace.set_settings("matching_runtime", history)
    workspace.set_settings("automation", {"paused": True})
    kill_restore(workspace.db.path, backup)
    marker = operations.restoring_marker(workspace.db).read_bytes()
    assert 65536 < len(marker) <= 1024**2
    assert set(json.loads(marker)) == {"settings", "providers"}
    assert {row["id"] for row in json.loads(marker)["providers"]} == {
        row["id"] for row in workspace.db.all("SELECT id FROM providers")
    }
    operations.recover_interrupted_restore(workspace.db)
    assert workspace.get_settings("automation")["data"]["paused"]
    # The runners are gone with their tokens; what they started still counts.
    kept = {name: history[name] for name in ("started", "reports")}
    assert workspace.get_settings("matching_runtime")["data"] == kept
    assert workspace.get_settings("ai_usage")["data"] == ai_usage(10**9)
    assert workspace.get_settings("ai_plan") == plan


def test_a_restore_takes_no_ai_usage_from_the_backup(workspace, tmp_path):
    """What the AI used on another computer is not what it used on this one."""
    backup = tmp_path / "other.sqlite"
    workspace.set_settings("ai_usage", ai_usage(1))
    workspace.db.backup(backup)
    workspace.db.execute("DELETE FROM settings WHERE key='ai_usage'")
    restore_database(workspace, backup)
    assert workspace.get_settings("ai_usage")["data"] == {}


@pytest.mark.parametrize(
    "content",
    [
        b'{"settings": [], "unknown": true}',
        b'{"settings": [], "providers": [1]}',
        b'{"settings": [], "providers": {}}',
        b'{"settings": [1]}',
        b'{"settings": [["auth","{",1,"2026-03-02"]]}',
        b'{"settings": [["auth","null",1,"2026-03-02"]]}',
        b'{"settings":',
        b"\0\0",
        b"\xff",
        pytest.param(b"{}" + b" " * operations.MARKER_BYTES, id="oversized"),
    ],
)
def test_unreadable_restore_marker_stops_startup(workspace, content):
    """Keep the original file and explain what removing it would lose."""
    marker = operations.restoring_marker(workspace.db)
    marker.touch(mode=0o600)
    marker.write_bytes(content)
    with pytest.raises(DomainError) as refused:
        operations.recover_interrupted_restore(workspace.db)
    assert (refused.value.status, refused.value.code) == (503, "restore_marker")
    message = refused.value.message
    assert str(marker) in message and "password" in message and "judging" in message
    assert marker.read_bytes() == content
    assert workspace.get_settings("recovery")["data"] == {}


def test_restore_preserves_closing_details(workspace, tmp_path):
    """The decision survives a backup and a subsequent reopening."""
    job = workspace.ingest_job({"title": "Baker", "posting": "Bake bread."})
    app = workspace.create_application({"job_id": job["id"]})
    closed = workspace.update_application(
        app["id"],
        {
            "expected_version": app["version"],
            "stage": "closed",
            "outcome": "not_pursued",
            "closed_on": "2025-01-03",
            "closing_note": "Night shifts",
        },
    )
    backup = tmp_path / "closed.sqlite"
    workspace.db.backup(backup)
    workspace.update_application(
        app["id"], {"expected_version": closed["version"], "stage": "shortlisted"}
    )
    restore_database(workspace, backup)
    restored = workspace.get_application(app["id"])
    assert (restored["closed_on"], restored["closing_note"]) == ("2025-01-03", "Night shifts")


def test_missing_rollback_cannot_replace_the_database_with_an_empty_file(
    workspace, tmp_path, monkeypatch
):
    """Keep the recovery marker and the restored pages when rollback is impossible."""
    backup = tmp_path / "before.sqlite"
    workspace.ingest_job({"title": "Synthetic engineer", "posting": "Build APIs."})
    workspace.db.backup(backup)

    def missing_copy(*args):
        """Remove the real rollback copy after the page copy commits."""
        [copy] = workspace.db.path.parent.glob(".chai-temp-rollback-*.sqlite")
        copy.unlink()
        raise RuntimeError("Interrupted restore")

    monkeypatch.setattr(operations, "own_schema", missing_copy)
    with pytest.raises(sqlite3.OperationalError):
        restore_database(workspace, backup)
    assert operations.restoring_marker(workspace.db).exists()
    assert workspace.db.one("SELECT title FROM jobs") == {"title": "Synthetic engineer"}


def test_cleanup_only_removes_chai_copies_and_their_sidecars(tmp_path):
    """Scheduled cleanup in the data folder must leave an active restore alone."""
    kept = [
        tmp_path / name
        for name in (
            ".chai-temp-notes.txt",
            ".chai-temp-other-x.sqlite",
            ".chai-temp-restore-x.sqlite.bak",
            ".chai-temp-restore-x.pre-schema-2.sqlite",
        )
    ]
    stale = [
        tmp_path / f".chai-temp-restore-crashed.sqlite{suffix}"
        for suffix in ("", "-journal", "-wal", "-shm")
    ]
    for item in kept + stale:
        item.write_bytes(b"example")
    db = Database(tmp_path / "chai.sqlite")
    assert all(item.exists() for item in kept)
    assert not any(item.exists() for item in stale)
    active = Path(db.temp_file("rollback"))
    backups.run_backup(db, tmp_path, 1)
    assert active.exists()
    assert all(item.exists() for item in kept)


def test_an_earlier_list_survives_restore_and_stays_out_of_the_export(app, tmp_path):
    """A backup holds both lists. A portable export holds only the current one."""
    workspace, preferences = app.state.workspace, app.state.preferences
    old = [{"text": "Morning shifts in Augsburg."}]
    with acting_as(OWNER):
        preferences.update_preferences("looking_for", {"expected_version": 0, "items": old})
    with acting_as(token_actor("key", "Laptop", "agent")):
        preferences.update_preferences("looking_for", {"expected_version": 1, "items": []})
    with acting_as(OWNER):
        kept = preferences.get_preferences()["sections"][0]["before"]
        assert old[0]["text"] not in "".join(export_records(workspace.db))
        backup = tmp_path / "earlier.sqlite"
        workspace.db.backup(backup)
        preferences.update_preferences(
            "looking_for", {"expected_version": 2, "items": [], "decision": "keep"}
        )
        assert "before" not in preferences.get_preferences()["sections"][0]
        restore_database(workspace, backup)
        restored = preferences.get_preferences()["sections"][0]
        assert restored["before"] == kept and restored["items"] == []
