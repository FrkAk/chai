"""Workspace identification and upgrades with a test-only step."""

import asyncio
import hashlib
import json
import os
import re
import shutil
import socket
import sqlite3
from contextlib import chdir, closing, suppress
from pathlib import Path
from types import SimpleNamespace

import pytest

from chai import __main__ as entrypoint
from chai.demo import seed_demo
from chai.errors import DomainError
from chai.store import operations
from chai.store.db import Database
from chai.store.migrations import upgrade
from chai.store.operations import lock_workspace, locked_workspace, restore_database
from chai.web import background
from chai.web.app import create_app
from chai.workspace import Workspace

# The schema of a workspace now, and the one the test-only step makes.
CURRENT = upgrade.SCHEMA_VERSION
NEXT = CURRENT + 1


class Killed(BaseException):
    """Simulate a process stop outside the normal error handlers."""


@pytest.fixture(scope="module")
def original(tmp_path_factory):
    """Seed a real workspace with jobs, applications, documents and history."""
    path = tmp_path_factory.mktemp("original") / "chai.sqlite"
    app = create_app(path, start_worker=False)
    app.state.auth.setup("synthetic-upgrade-password")
    seed_demo(app)
    return path.read_bytes()


@pytest.fixture
def path(original, tmp_path, monkeypatch):
    """Install a test step for startup, conversion and fresh workspace creation."""

    step = SimpleNamespace(
        NEW_TABLES=("extra",),
        FILLS={("jobs", "original_title"): "o.title"},
    )

    schema = tmp_path / "schema.sql"
    schema.write_text(
        upgrade.SCHEMA_SQL.read_text()
        + f"""
        ALTER TABLE jobs ADD COLUMN original_title TEXT NOT NULL;
        ALTER TABLE jobs ADD COLUMN reviewed INTEGER DEFAULT 0;
        CREATE TABLE extra(id TEXT PRIMARY KEY);
        PRAGMA user_version={NEXT};
    """
    )
    monkeypatch.setattr(upgrade, "SCHEMA_SQL", schema)
    monkeypatch.setattr(upgrade, "SCHEMA_VERSION", NEXT)
    monkeypatch.setitem(upgrade.MIGRATIONS, CURRENT, step)
    directory = tmp_path / "data"
    directory.mkdir()
    path = directory / "chai.sqlite"
    path.write_bytes(original)
    return path


def query(path, sql):
    """Read the rows from one file and release the connection."""
    with closing(sqlite3.connect(path)) as conn:
        return conn.execute(sql).fetchall()


def tables(conn):
    """List the workspace tables, including the search index."""
    return [
        row[1]
        for row in conn.execute("PRAGMA table_list")
        if row[0] == "main"
        and row[2] in ("table", "virtual", "shadow")
        and not row[1].startswith("sqlite_")
    ]


def structure(path):
    """Every object's normalized SQL, columns, references and indexes."""
    with closing(sqlite3.connect(path)) as conn:
        objects = {
            (kind, name): re.sub(r"\s+", " ", sql or "").strip()
            for kind, name, sql in conn.execute("SELECT type,name,sql FROM sqlite_master")
        }
        details = {
            name: (
                conn.execute(f'PRAGMA table_xinfo("{name}")').fetchall(),
                conn.execute(f'PRAGMA foreign_key_list("{name}")').fetchall(),
                sorted(row[1:] for row in conn.execute(f'PRAGMA index_list("{name}")')),
            )
            for name in tables(conn)
        }
        return objects, details, conn.execute("PRAGMA user_version").fetchone()[0]


def counts(path):
    """Rows per table, the search index aside."""
    with closing(sqlite3.connect(path)) as conn:
        return {
            name: conn.execute(f'SELECT count(*) FROM "{name}"').fetchone()[0]
            for name in tables(conn)
            if not name.startswith("jobs_fts")
        }


def rows(path, table):
    """Every row of a table in rowid (or key) order, with the columns of the original."""
    with closing(sqlite3.connect(path)) as conn:
        columns = [row[1] for row in conn.execute(f'PRAGMA table_xinfo("{table}")')]
        rowid = (
            ""
            if conn.execute(
                "SELECT 1 FROM pragma_table_list WHERE name=? AND wr", (table,)
            ).fetchone()
            else "rowid,"
        )
        order = "rowid" if rowid else ",".join(f'"{name}"' for name in columns)
        return columns, conn.execute(f'SELECT {rowid}* FROM "{table}" ORDER BY {order}').fetchall()


def test_schema_one_chats_survive_startup_and_restore(tmp_path, monkeypatch):
    """Use the original application-only tables with a saved draft and its messages."""
    schema = tmp_path / "schema.sql"
    schema.write_text(
        upgrade.SCHEMA_SQL.read_text().split("CREATE TABLE chats (")[0]
        + """CREATE TABLE chats (
 application_id TEXT PRIMARY KEY REFERENCES applications(id) ON DELETE CASCADE,
 version INTEGER NOT NULL DEFAULT 1, permission TEXT,
 kept TEXT NOT NULL DEFAULT '{}' CHECK(json_type(kept)='object')
);
CREATE TABLE chat_messages (
 id TEXT PRIMARY KEY, application_id TEXT NOT NULL REFERENCES chats(application_id) ON DELETE CASCADE,
 number INTEGER NOT NULL CHECK(number>0),
 by TEXT NOT NULL CHECK(by IN ('person','chai')), text TEXT NOT NULL, created_at TEXT NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('writing','complete','stopped','failed')),
 provider TEXT NOT NULL CHECK(provider IN ('claude','codex','antigravity')), model TEXT NOT NULL,
 delivered INTEGER NOT NULL DEFAULT 0 CHECK(delivered IN (0,1)),
 checking INTEGER CHECK(checking IS NULL OR (checking>=0 AND by='chai' AND state='complete')),
 question_id TEXT, as_sent TEXT NOT NULL, code TEXT, parts TEXT NOT NULL DEFAULT '[]' CHECK(json_type(parts)='array'),
 CHECK(by='chai' OR state='complete'), UNIQUE(application_id,number)
);
CREATE UNIQUE INDEX chat_writing ON chat_messages(application_id) WHERE state='writing' OR checking IS NOT NULL;
PRAGMA user_version=1;
"""
    )
    path = tmp_path / "old" / "chai.sqlite"
    backup = tmp_path / "backup.sqlite"
    with monkeypatch.context() as old:
        old.setattr(upgrade, "SCHEMA_SQL", schema)
        old.setattr(upgrade, "SCHEMA_VERSION", 1)
        app = create_app(path, start_worker=False)
        app.state.auth.setup("synthetic-upgrade-password")
        seed_demo(app)
        app.state.workspace.db.execute("ALTER TABLE applications DROP COLUMN news_on")
        app.state.workspace.db.backup(backup)

    Database(path)
    kept = upgrade.files(path).pre_upgrade
    assert counts(path) == counts(kept) | {"cv_photos": 0}
    restored = Workspace(tmp_path / "restore" / "chai.sqlite")
    assert restore_database(restored, backup)["restored"]
    assert query(backup, "PRAGMA user_version") == [(1,)]
    for target in (path, restored.db.path):
        assert query(target, "PRAGMA user_version") == [(CURRENT,)]
        assert query(target, "PRAGMA foreign_key_check") == []
        for table in ("chats", "chat_messages"):
            columns, before = rows(backup, table)
            assert before
            assert (
                query(target, f"SELECT rowid,{','.join(columns)} FROM {table} ORDER BY rowid")
                == before
            )
            assert not query(
                target, f"SELECT 1 FROM {table} WHERE chat_key IS NOT 'app:' || application_id"
            )


@pytest.mark.parametrize("version", [2, 3, 4])
def test_old_titles_papers_and_applications_survive_startup_and_restore(
    original, tmp_path, version
):
    """Keep earlier facts and papers, including any existing pause for the weekly question."""
    path = tmp_path / "old.sqlite"
    path.write_bytes(original)
    with closing(sqlite3.connect(path)) as conn:
        conn.executescript("DROP INDEX preparation_runs_photo; DROP TABLE cv_photos;")
        if version < 4:
            conn.executescript("""
            DROP INDEX knowledge_job;
            ALTER TABLE knowledge DROP COLUMN job_id;
            ALTER TABLE knowledge DROP COLUMN separate;
            """)
        else:
            conn.execute("UPDATE knowledge SET separate=1 WHERE kind='experience'")
            conn.execute(
                "UPDATE knowledge SET job_id=(SELECT id FROM knowledge WHERE kind='experience' LIMIT 1) "
                "WHERE kind='project'"
            )
        if version == 2:
            conn.execute("ALTER TABLE applications DROP COLUMN news_on")
        else:
            conn.execute("UPDATE applications SET news_on='2026-03-19'")
        conn.execute(f"PRAGMA user_version={version}")
        conn.commit()
    Database(path)
    backup = upgrade.files(path).pre_upgrade
    restored = Workspace(tmp_path / "restore" / "chai.sqlite")
    assert restore_database(restored, backup)["restored"]
    assert query(backup, "PRAGMA user_version") == [(version,)]
    download = operations.backup_file_for(restored, backup)
    assert query(download, "PRAGMA user_version") == [(version,)]
    assert rows(download, "knowledge") == rows(backup, "knowledge")
    for target in (path, restored.db.path):
        assert query(target, "PRAGMA user_version") == [(CURRENT,)]
        assert not query(target, "SELECT * FROM cv_photos")
        if version < 4:
            assert query(target, "SELECT DISTINCT separate,job_id FROM knowledge") == [(0, None)]
        else:
            assert query(target, "SELECT id FROM knowledge WHERE separate")
            assert query(target, "SELECT id FROM knowledge WHERE job_id IS NOT NULL")
        if version == 2:
            assert not query(target, "SELECT id FROM applications WHERE news_on IS NOT NULL")
        for table in ("applications", "knowledge", "claims", "documents"):
            names, before = rows(backup, table)
            assert before
            assert (
                query(target, f"SELECT rowid,{','.join(names)} FROM {table} ORDER BY rowid")
                == before
            )


def test_upgrade_preserves_the_original_and_every_row(path, original, tmp_path):
    """The result has the fresh layout, every original value and a working search index."""
    fresh = tmp_path / "fresh.sqlite"
    Database(fresh)
    Database(path)
    kept = path.with_name(f"chai.pre-schema-{NEXT}.sqlite")
    assert set(path.parent.iterdir()) == {path, kept}
    assert kept.read_bytes() == original
    assert structure(path) == structure(fresh)
    assert query(path, "PRAGMA application_id") == [(upgrade.APPLICATION_ID,)]
    assert query(path, "PRAGMA integrity_check") == [("ok",)]
    assert query(path, "PRAGMA foreign_key_check") == []
    assert counts(path) == counts(kept) | {"extra": 0}
    assert query(path, "SELECT rowid FROM jobs_fts WHERE jobs_fts MATCH 'engineer'")
    assert not query(
        path, "SELECT id FROM jobs WHERE original_title IS NOT title OR reviewed IS NOT 0"
    )
    for table in counts(kept):
        old_columns, old_rows = rows(kept, table)
        new_columns, new_rows = rows(path, table)
        assert new_columns[: len(old_columns)] == old_columns, table
        width = len(old_rows[0]) if old_rows else 0
        assert [row[:width] for row in new_rows] == old_rows, table


def test_restore_upgrades_a_copy(path, original, tmp_path):
    """Restore keeps the destination tokens, drops grants and enters recovery."""
    workspace = Workspace(tmp_path / "restore" / "chai.sqlite")
    assert restore_database(workspace, path)["restored"]
    assert path.read_bytes() == original
    target = workspace.db.path
    restored, uploaded = counts(target), counts(path)
    for name in ("api_tokens", "transfer_grants", "settings"):
        restored.pop(name), uploaded.pop(name)
    assert restored.pop("events") == uploaded.pop("events") + 1
    assert restored == uploaded | {"extra": 0}
    assert query(target, "PRAGMA application_id") == [(upgrade.APPLICATION_ID,)]
    assert query(target, "PRAGMA user_version") == [(NEXT,)]
    assert query(target, "SELECT original_title FROM jobs ORDER BY id") == query(
        path, "SELECT title FROM jobs ORDER BY id"
    )
    assert set(target.parent.iterdir()) == {target}


def test_failed_backup_upgrade_leaves_both_files_alone(path, original, tmp_path, monkeypatch):
    """An invalid step must leave neither a changed workspace nor a temporary file."""
    workspace = Workspace(tmp_path / "restore" / "chai.sqlite")
    target = workspace.db.path
    before = target.read_bytes()
    monkeypatch.setitem(upgrade.MIGRATIONS[CURRENT].FILLS, ("jobs", "original_title"), "NULL")
    with pytest.raises(DomainError) as refused:
        restore_database(workspace, path)
    assert refused.value.code == "backup_integrity"
    assert path.read_bytes() == original and target.read_bytes() == before
    assert set(target.parent.iterdir()) == {target}


@pytest.mark.parametrize(
    "stage", ["_plan", "jobs", "preparation_runs", "_verify", "_swap", "between", "after"]
)
def test_restart_finishes_an_interrupted_upgrade(path, original, monkeypatch, stage):
    """Retry a partial build, complete a checked swap or reopen the finished workspace."""
    files = upgrade.files(path)
    plan = upgrade._plan

    def copies(conn, step):
        """Stop after a table has been copied but before the transaction commits."""
        for copy in plan(conn, step):
            yield copy
            if copy[0] == stage:
                raise Killed

    def stop(*args):
        """Interrupt the build or the swap."""
        raise Killed

    def replace(source, target):
        """Stop after the selected rename."""
        os.replace(source, target)
        if target == (files.pre_upgrade if stage == "between" else path):
            raise Killed

    with monkeypatch.context() as patch:
        if stage in ("between", "after"):
            patch.setattr(upgrade, "_replace", replace)
        elif stage in ("jobs", "preparation_runs"):
            patch.setattr(upgrade, "_plan", copies)
        else:
            patch.setattr(upgrade, stage, stop)
        with pytest.raises(Killed):
            Database(path)
    assert path.exists() == (stage != "between")
    assert files.next.exists() == (stage != "after")
    assert (files.pre_upgrade if files.pre_upgrade.exists() else path).read_bytes() == original
    Database(path)
    assert counts(path) == counts(files.pre_upgrade) | {"extra": 0}
    assert files.pre_upgrade.read_bytes() == original
    assert set(path.parent.iterdir()) == {path, files.pre_upgrade}


def opened(path):
    """Start as the server does and return the sign-in secret and the recovery cause."""
    workspace = Workspace(path)
    operations.open_continuity(workspace.db)
    recovery = workspace.get_settings("recovery")["data"].get("cause")
    return workspace.get_settings("auth")["data"]["secret"], recovery


@pytest.mark.parametrize("stage", ["_verify", "between", "after", "marker", None])
def test_an_upgrade_keeps_the_sign_in_and_retires_the_original(path, monkeypatch, stage):
    """A stop during the upgrade changes neither. Going back to the original needs recovery."""
    marker, kept = path.with_suffix(".continuity"), upgrade.files(path).pre_upgrade
    marker.write_bytes(b"s" * 32)
    marker.chmod(0o600)
    record = {"digest": hashlib.sha256(b"s" * 32).hexdigest(), "running": True}
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute(
            "INSERT INTO settings VALUES ('continuity',?,1,'2026-01-01')", (json.dumps(record),)
        )
    secret = json.loads(query(path, "SELECT data FROM settings WHERE key='auth'")[0][0])["secret"]
    # The rename after which the process ends.
    last = {"between": kept, "after": path, "marker": marker}.get(stage)

    def replace(source, target, rename=os.replace):
        """Stop once the selected file has its name."""
        rename(source, target)
        if target == last:
            raise Killed

    def stop(*args):
        """Stop before the checks."""
        raise Killed

    if stage:
        with monkeypatch.context() as patch:
            patch.setattr(os, "replace", replace)
            if stage == "_verify":
                patch.setattr(upgrade, stage, stop)
            with pytest.raises(Killed):
                opened(path)
    assert opened(path) == (secret, None)
    assert query(path, "SELECT count(*) FROM jobs") == query(kept, "SELECT count(*) FROM jobs")

    kept.replace(path)
    renewed, cause = opened(path)
    assert renewed != secret and cause == "marker_mismatch"


@pytest.mark.parametrize("missing", ["pre_upgrade", "next"])
def test_incomplete_swap_does_not_create_an_empty_workspace(path, original, missing):
    """A lone copy needs the owner's attention."""
    files = upgrade.files(path)
    remaining = files.next if missing == "pre_upgrade" else files.pre_upgrade
    path.rename(remaining)
    with pytest.raises(DomainError) as refused:
        Database(path)
    assert refused.value.code == "upgrade_state"
    assert not path.exists() and remaining.read_bytes() == original


def test_repeated_upgrade_keeps_both_originals(path, original):
    """Going back must not let a repeat upgrade overwrite an earlier copy."""
    kept = upgrade.files(path).pre_upgrade
    kept.write_bytes(b"earlier copy")
    with pytest.raises(DomainError) as refused:
        Database(path)
    assert refused.value.code == "upgrade_state"
    assert kept.read_bytes() == b"earlier copy" and path.read_bytes() == original


SAVE = "INSERT OR REPLACE INTO settings VALUES ('meanwhile','1',1,'2026-01-01')"


def test_a_change_saved_during_the_copy_stops_the_upgrade(path, monkeypatch):
    """Another connection opens, saves and closes after every table was read."""
    plan = upgrade._plan

    def copies(conn, step):
        """Save once the last table is copied."""
        yield from plan(conn, step)
        with closing(sqlite3.connect(path)) as other, other:
            other.execute(SAVE)

    with monkeypatch.context() as patch:
        patch.setattr(upgrade, "_plan", copies)
        with pytest.raises(DomainError, match="Another program is using"):
            Database(path)
    assert set(path.parent.iterdir()) == {path}
    assert query(path, "PRAGMA user_version") == [(CURRENT,)]
    Database(path)
    assert query(path, "SELECT data FROM settings WHERE key='meanwhile'") == [("1",)]


def test_an_open_connection_stops_the_swap(path):
    """Its WAL must stay beside the original and never meet the new file."""
    with closing(sqlite3.connect(path)) as other:
        other.execute("SELECT count(*) FROM jobs").fetchone()
        with pytest.raises(DomainError, match="Another program is using"):
            Database(path)
        with other:
            other.execute(SAVE)
    assert set(path.parent.iterdir()) == {path}
    Database(path)
    assert query(path, "SELECT data FROM settings WHERE key='meanwhile'") == [("1",)]


def test_a_second_foreground_start_upgrades_nothing(path, original):
    """The running server may be an older version, so the lock comes first."""
    lock = lock_workspace(path)
    try:
        with pytest.raises(SystemExit, match="Another chai is using"):
            entrypoint.main(["--database", str(path)])
    finally:
        os.close(lock)
    assert path.read_bytes() == original


def test_copies_left_by_a_crash_do_not_take_the_room_of_an_upgrade(path, monkeypatch):
    """The disk has room only once chai removed its own temporary files."""
    left = path.parent / ".chai-temp-rollback-x.sqlite"
    left.write_bytes(b"left")
    usage = upgrade.shutil.disk_usage(path.parent)
    monkeypatch.setattr(
        upgrade.shutil,
        "disk_usage",
        lambda _: usage._replace(free=0 if left.exists() else usage.free),
    )
    Database(path)
    assert query(path, "PRAGMA user_version") == [(NEXT,)]


@pytest.mark.parametrize("restore", [False, True], ids=["startup", "restore"])
def test_insufficient_room_refuses_before_copying(path, original, tmp_path, monkeypatch, restore):
    """Neither startup nor restore changes a database if the upgrade would not fit."""
    if restore:
        target = tmp_path / "restore" / "chai.sqlite"
        workspace = Workspace(target)
        before = target.read_bytes()
    usage = upgrade.shutil.disk_usage(path.parent)
    monkeypatch.setattr(upgrade.shutil, "disk_usage", lambda _: usage._replace(free=1024))
    with pytest.raises(DomainError) as refused:
        if restore:
            restore_database(workspace, path)
        else:
            Database(path)
    if restore:
        assert target.read_bytes() == before and set(target.parent.iterdir()) == {target}
    assert (refused.value.status, refused.value.code) == (507, "upgrade_room")
    assert refused.value.details["needed_bytes"] >= 2.2 * len(original)
    assert path.read_bytes() == original
    assert set(path.parent.iterdir()) == {path}


@pytest.mark.parametrize(
    ("change", "code", "missing"),
    [
        ("DROP TABLE notes", "upgrade_source", ["notes"]),
        (
            """ALTER TABLE notes ADD COLUMN mood TEXT; CREATE TABLE odd(x);
            CREATE TABLE extra(id); INSERT INTO extra VALUES('r_1');""",
            "upgrade_failed",
            ["odd", "notes.mood", "extra"],
        ),
    ],
)
def test_incomplete_or_lossy_copy_is_refused(path, change, code, missing):
    """Even a table marked as new must not silently replace existing rows."""
    with closing(sqlite3.connect(path)) as conn:
        conn.executescript(change)
    before = path.read_bytes()
    with pytest.raises(DomainError) as refused:
        Database(path)
    assert refused.value.code == code
    assert all(name in refused.value.message for name in missing)
    assert path.read_bytes() == before
    assert set(path.parent.iterdir()) == {path}


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ("PRAGMA ignore_check_constraints=ON; UPDATE jobs SET triage='bad'", "integrity check"),
        ("UPDATE jobs SET version=version+1", "jobs has other values"),
        ("DELETE FROM notes", "notes has"),
        ("UPDATE applications SET job_id='missing' WHERE rowid=1", "references"),
        (f"PRAGMA user_version={CURRENT}", f"not at schema {NEXT}"),
        ("PRAGMA application_id=0", "not a chai workspace"),
    ],
)
def test_verification_rejects_a_bad_copy(path, original, monkeypatch, change, reason):
    """Change the target after commit to exercise the checks before either rename."""
    build = upgrade._build

    def damage(source, target, step):
        """Introduce the fault only in the copy."""
        report = build(source, target, step)
        with closing(sqlite3.connect(target)) as conn:
            conn.executescript(change)
        return report

    monkeypatch.setattr(upgrade, "_build", damage)
    with pytest.raises(DomainError, match=reason):
        Database(path)
    assert path.read_bytes() == original
    assert set(path.parent.iterdir()) == {path}


@pytest.mark.parametrize(
    ("mark", "version", "reason"),
    [
        *((0, version, "not a chai workspace") for version in range(1, 18)),
        (123, 1, "not a chai workspace"),
        (upgrade.APPLICATION_ID, 0, "too old"),
        (upgrade.APPLICATION_ID, NEXT, "newer version"),
    ],
)
def test_refused_files_stay_untouched_at_start_and_restore(
    workspace, tmp_path, mark, version, reason
):
    """Even matching tables and version numbers do not identify a chai file."""
    path = tmp_path / "other.sqlite"
    workspace.db.backup(path)
    with closing(sqlite3.connect(path)) as conn:
        conn.execute(f"PRAGMA application_id={mark}")
        conn.execute(f"PRAGMA user_version={version}")
    before = path.read_bytes()
    neighbors = set(tmp_path.iterdir())
    live = workspace.db.path.read_bytes()
    with pytest.raises(DomainError, match=reason) as refused:
        Database(path)
    assert refused.value.code == "schema_version"
    with pytest.raises(DomainError, match=reason) as refused:
        restore_database(workspace, path)
    assert refused.value.code == "backup_version"
    assert path.read_bytes() == before
    assert workspace.db.path.read_bytes() == live
    assert set(tmp_path.iterdir()) == neighbors


def test_unrelated_database_and_its_neighbors_stay_untouched(tmp_path):
    """Refuse before cleaning up files beside someone else's database."""
    path = tmp_path / "other.sqlite"
    with closing(sqlite3.connect(path)) as conn:
        conn.executescript("CREATE TABLE jobs (value TEXT); INSERT INTO jobs VALUES ('kept');")
    (tmp_path / "other.sqlite.next").write_bytes(b"other")
    (tmp_path / ".chai-temp-other").write_bytes(b"keep")
    before = {item: item.read_bytes() for item in tmp_path.iterdir()}
    with pytest.raises(DomainError, match="not a chai workspace"):
        Workspace(path)
    assert {item: item.read_bytes() for item in tmp_path.iterdir()} == before


def test_header_checks_read_uncheckpointed_changes(workspace):
    """The main file can still carry the previous mark while the latest one is in the WAL."""
    with workspace.db.connect() as conn:
        conn.execute("PRAGMA application_id=0")
        with pytest.raises(DomainError, match="not a chai workspace"):
            Database(workspace.db.path)


def interrupted_write(source, saved, pending):
    """Snapshot a real rollback journal after SQLite has spilled uncommitted pages."""
    target = source.with_name("crashed.sqlite")
    with closing(sqlite3.connect(source)) as conn:
        conn.execute("PRAGMA journal_mode=DELETE")
        conn.executescript(saved)
        before = source.read_bytes()
        conn.executescript("PRAGMA cache_size=1; BEGIN;\n" + pending)
        assert conn.in_transaction
        assert source.read_bytes() != before
        for suffix in ("", "-journal"):
            shutil.copyfile(f"{source}{suffix}", f"{target}{suffix}")
    return target


def test_restart_after_interrupted_first_start(tmp_path):
    """Rollback of schema creation returns to a new file."""
    path = interrupted_write(tmp_path / "source.sqlite", "", upgrade.SCHEMA_SQL.read_text())
    Database(path)
    fresh = tmp_path / "fresh.sqlite"
    Database(fresh)
    assert structure(path) == structure(fresh)
    assert query(path, "PRAGMA application_id") == [(upgrade.APPLICATION_ID,)]
    assert not path.with_suffix(".sqlite-journal").exists()


def test_restart_rolls_back_an_interrupted_workspace_write(tmp_path):
    """Keep the saved setting even after the incomplete transaction reached disk."""
    path = interrupted_write(
        tmp_path / "source.sqlite",
        upgrade.SCHEMA_SQL.read_text()
        + "INSERT INTO settings VALUES ('example','1',1,'2026-01-01');",
        """UPDATE settings SET data='2' WHERE key='example';
        INSERT INTO blobs VALUES ('partial',zeroblob(131072),131072);""",
    )
    Database(path)
    assert query(path, "SELECT data FROM settings WHERE key='example'") == [("1",)]
    assert query(path, "SELECT count(*) FROM blobs") == [(0,)]
    assert not path.with_suffix(".sqlite-journal").exists()


def test_upgrade_reads_the_committed_workspace_after_rollback(path):
    """The read-only copy starts after recovery, even when the pending mark is wrong."""
    crashed = interrupted_write(
        path,
        "",
        """PRAGMA application_id=0;
        INSERT INTO blobs VALUES ('partial',zeroblob(131072),131072);""",
    )
    Database(crashed)
    assert upgrade.files(crashed).pre_upgrade.read_bytes() == path.read_bytes()
    assert counts(crashed) == counts(path) | {"extra": 0}


def test_unmarked_database_is_refused_after_sqlite_rolls_back(tmp_path):
    """A pending mark must not turn a foreign database into a workspace."""
    path = interrupted_write(
        tmp_path / "source.sqlite",
        "CREATE TABLE example(value); INSERT INTO example VALUES ('saved');",
        f"""PRAGMA application_id={upgrade.APPLICATION_ID}; PRAGMA user_version=1;
        INSERT INTO example VALUES (zeroblob(131072));""",
    )
    with pytest.raises(DomainError, match="not a chai workspace"):
        Database(path)
    assert path.read_bytes() == (tmp_path / "source.sqlite").read_bytes()


def test_restart_with_wal_but_no_shared_memory_file(tmp_path):
    """SQLite rebuilds the WAL index and keeps the last committed change."""
    source = tmp_path / "source.sqlite"
    path = tmp_path / "chai.sqlite"
    with Database(source).connect() as conn:
        conn.execute("INSERT INTO settings VALUES ('example','1',1,'2026-01-01')")
        conn.commit()
        for suffix in ("", "-wal"):
            shutil.copyfile(f"{source}{suffix}", f"{path}{suffix}")
    assert not path.with_name("chai.sqlite-shm").exists()
    db = Database(path)
    assert db.one("SELECT data FROM settings WHERE key='example'") == {"data": "1"}


@pytest.mark.parametrize("empty", [False, True])
def test_a_wal_without_its_database_is_kept(tmp_path, empty):
    """SQLite would delete the saved changes with the first write to a new file."""
    source, path = tmp_path / "source.sqlite", tmp_path / "chai.sqlite"
    wal = tmp_path / "chai.sqlite-wal"
    with Database(source).connect() as conn, conn:
        conn.execute("INSERT INTO settings VALUES ('example','1',1,'2026-01-01')")
        conn.commit()
        shutil.copyfile(f"{source}-wal", wal)
        if empty:
            path.touch()
        before = wal.read_bytes()
        with pytest.raises(DomainError, match="chai.sqlite-wal still holds changes"):
            Database(path)
    assert before and wal.read_bytes() == before
    assert path.exists() == empty


def test_non_database_file_is_refused_without_changes(tmp_path):
    """An ordinary file produces a startup message instead of a SQLite exception."""
    path = tmp_path / "chai.sqlite"
    path.write_bytes(b"ordinary text")
    with pytest.raises(DomainError, match="not a chai workspace"):
        Database(path)
    assert path.read_bytes() == b"ordinary text"


def test_unmarked_header_without_tables_is_refused(tmp_path):
    """A complete SQLite header alone is not an interrupted first start."""
    path = tmp_path / "chai.sqlite"
    query(path, "VACUUM")
    before = path.read_bytes()
    assert before.startswith(b"SQLite format 3")
    with pytest.raises(DomainError, match="not a chai workspace"):
        Database(path)
    assert path.read_bytes() == before


def test_folder_lock_prevents_overlapping_upgrades(path, original):
    """Two database names can share the same kept-copy name."""
    other = path.with_suffix(".db")
    other.write_bytes(original)
    with closing(sqlite3.connect(other)) as conn, conn:
        conn.execute(SAVE)
    second = other.read_bytes()
    with locked_workspace(path):
        with pytest.raises(DomainError, match="own folder"), locked_workspace(other):
            Database(other)
        Database(path)
    with locked_workspace(other), pytest.raises(DomainError, match="existing copy"):
        Database(other)
    assert other.read_bytes() == second
    assert upgrade.files(path).pre_upgrade.read_bytes() == original


async def test_failed_starts_release_the_lock(tmp_path):
    """A refused file can be replaced and opened again in the same process."""
    path = tmp_path / "invalid.sqlite"
    path.write_text("ordinary text")
    with pytest.raises(SystemExit, match="not a chai workspace"):
        entrypoint.main(["--database", str(path)])
    with pytest.raises(DomainError, match="not a chai workspace"):
        await background.serve(None, None, path)
    os.close(lock_workspace(path))


async def test_the_folder_is_free_before_a_stop_is_confirmed(tmp_path, monkeypatch):
    """The answer to a stop tells the caller that the next chai can start."""
    monkeypatch.setenv("CHAI_AI_HELPER", "off")
    path, control = tmp_path / "chai.sqlite", tmp_path / "chai.sock"
    write = asyncio.StreamWriter.write

    def answer(self, data):
        """Take the folder at the moment the server answers."""
        if data != b"stop\n":
            os.close(lock_workspace(path))
        write(self, data)

    monkeypatch.setattr(asyncio.StreamWriter, "write", answer)
    async with asyncio.timeout(30):
        with socket.create_server(("127.0.0.1", 0)) as listener:
            serving = asyncio.create_task(background.serve(listener, control, path))
            while not control.exists():
                await asyncio.sleep(0.01)
            with pytest.raises(DomainError, match="Another chai is using"):
                lock_workspace(path)
            with chdir(tmp_path):
                reader, writer = await asyncio.open_unix_connection(control.name)
            writer.write(b"stop\n")
            assert await reader.readline()
            writer.close()
            await serving


def test_a_read_only_workspace_stays_read_only(path, original):
    """Refuse before creating a sidecar, cleaning the folder or changing permissions."""
    if os.geteuid() == 0:
        pytest.skip("root can write a file with mode 0400")
    stale = path.with_name(".chai-temp-rollback-crashed.sqlite")
    stale.touch()
    path.chmod(0o400)
    try:
        with pytest.raises(DomainError, match="permissions"):
            Database(path)
        assert path.stat().st_mode & 0o777 == 0o400
        assert path.read_bytes() == original
        assert set(path.parent.iterdir()) == {path, stale}
    finally:
        path.chmod(0o600)


def test_cleanup_keeps_a_prefixed_workspace_and_its_wal_and_lock(tmp_path):
    """A committed change may exist only in the WAL when the workspace reopens."""
    source = tmp_path / "source.sqlite"
    path = tmp_path / ".chai-temp-restore-abcdefgh.sqlite"
    with Database(source).connect() as conn:
        conn.execute(SAVE)
        conn.commit()
        for suffix in ("", "-wal"):
            shutil.copyfile(f"{source}{suffix}", f"{path}{suffix}")
    with locked_workspace(path):
        db = Database(path)
        assert db.one("SELECT data FROM settings WHERE key='meanwhile'") == {"data": "1"}
        with pytest.raises(DomainError, match="own folder"), locked_workspace(path):
            pass
    Database(tmp_path / "another.sqlite")
    assert path.is_file()
    assert query(path, "SELECT data FROM settings WHERE key='meanwhile'") == [("1",)]


@pytest.mark.parametrize("kind", ["original", "current", "sqlite", "text", "link", "journal"])
def test_an_upgrade_leaves_a_file_alone_that_it_did_not_make(path, tmp_path, kind):
    """The name of its copy can be taken by another workspace or by something else."""
    neighbor, other = upgrade.files(path).next, tmp_path / "other.sqlite"
    if kind == "original":
        shutil.copy(path, neighbor)
    elif kind == "current":
        Database(neighbor)
    elif kind == "sqlite":
        with closing(sqlite3.connect(neighbor)) as conn:
            conn.execute("CREATE TABLE recipes(name TEXT)")
    elif kind == "text":
        neighbor.write_text("notes")
    elif kind == "link":
        other.touch()
        neighbor.symlink_to(other)
    else:
        Path(f"{neighbor}-wal").write_bytes(b"changes")
    before = {item: item.read_bytes() for item in path.parent.iterdir()}
    with pytest.raises(DomainError, match="chai.sqlite.next") as refused:
        Database(path)
    assert (refused.value.status, refused.value.code) == (409, "upgrade_state")
    assert {item: item.read_bytes() for item in path.parent.iterdir()} == before
    assert neighbor.is_symlink() == (kind == "link")


def test_another_workspace_does_not_take_the_place_of_a_missing_one(path):
    """The copy of an earlier upgrade beside it does not make it the new file of that upgrade."""
    files = upgrade.files(path)
    Database(files.next)
    path.rename(files.pre_upgrade)
    before = {item: item.read_bytes() for item in path.parent.iterdir()}
    with pytest.raises(DomainError) as refused:
        Database(path)
    assert refused.value.code == "upgrade_state"
    assert {item: item.read_bytes() for item in path.parent.iterdir()} == before


@pytest.mark.parametrize("schema", ["", "PRAGMA application_id=0x63686169; CREATE TABLE a(b);"])
def test_an_upgrade_discards_what_its_first_moment_left(path, schema):
    """The copy is empty before its first table, and has no schema number before its last."""
    files = upgrade.files(path)
    with closing(sqlite3.connect(files.next)) as conn:
        conn.executescript(schema)
    files.next.touch()
    before = path.read_bytes()
    Database(path)
    assert set(path.parent.iterdir()) == {path, files.pre_upgrade}
    assert files.pre_upgrade.read_bytes() == before


def test_a_copy_with_one_other_value_is_refused(path, monkeypatch):
    """Whatever the table: the original stays, and the copy is gone."""
    before, build = path.read_bytes(), upgrade._build
    for table, count in counts(path).items():
        if not count:
            continue

        def damage(source, target, step, table=table):
            """Change one value in the copy, in the last column where the tables allow it."""
            report = build(source, target, step)
            with closing(sqlite3.connect(target)) as conn, conn:
                # table_info omits generated columns, which cannot be updated.
                for info in reversed(query(path, f'PRAGMA table_info("{table}")')):
                    column = info[1]
                    with suppress(sqlite3.IntegrityError):
                        conn.execute(
                            f"UPDATE {table} SET {column}=iif(typeof({column})='integer',"
                            f"{column}+1,coalesce({column},'')||' ') WHERE {column}="
                            f"(SELECT max({column}) FROM {table})"
                        )
                        if conn.execute("SELECT changes()").fetchone()[0]:
                            return report
            raise AssertionError(f"No value of {table} can be changed.")

        with monkeypatch.context() as patch:
            patch.setattr(upgrade, "_build", damage)
            with pytest.raises(DomainError, match=f"[ ;]{table} has other values in "):
                Database(path)
        assert path.read_bytes() == before and set(path.parent.iterdir()) == {path}
