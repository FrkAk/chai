"""Small connection-per-operation SQLite store; no connections cross worker threads."""

import json
import os
import re
import sqlite3
import tempfile
import threading
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path

from .. import __version__
from ..common import encode, now, posting_complete, search_fold
from ..dates import day_start, interview_ahead, local_day, publication_day
from ..errors import DomainError
from ..home import home_missing
from . import compaction
from .migrations import upgrade

SCHEMA_VERSION = upgrade.SCHEMA_VERSION
# Stopping a second look leaves the completed answer and its local marks alone.
STOP_CHAT = """UPDATE chat_messages SET checking=NULL,
 state=CASE WHEN state='writing' THEN 'stopped' ELSE state END
 WHERE (state='writing' OR checking IS NOT NULL)"""
file_bytes = upgrade.file_bytes
LOCK_NAME = ".chai.lock"
BACKUP_FULL = "Not enough free space for a backup."
TEMP_PREFIX = ".chai-temp-"
TEMP_BACKUP = re.compile(r"\.chai-temp-backup-[0-9]+-[0-9]+\.sqlite")
TEMP_COPY = re.compile(
    r"\.chai-temp-(?:backup|compact|restore|restoring|rollback|upgrade)-[a-z0-9_]+\.sqlite"
    + "|"
    + TEMP_BACKUP.pattern
)
SIDECARS = upgrade.SIDECARS


def utc_stamp():
    """A UTC timestamp for file names: ``20260302T080000Z``."""
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")


@contextmanager
def _backup_space():
    """Report a full volume even when only the final cleanup ran out of pages."""
    try:
        yield
    except sqlite3.OperationalError as error:
        if getattr(error, "sqlite_errorcode", None) != sqlite3.SQLITE_FULL:
            raise
        raise DomainError(507, "backup_room", BACKUP_FULL) from error


@_backup_space()
def write_backup(conn, temp):
    """Leave the sign-in secret, the devices and the networks for phones out of backups, and
    mark the copies for recovery on startup."""
    # VACUUM omits old free pages. Erase the current value without journaling it to disk.
    conn.execute("VACUUM INTO ?", (str(temp),))
    with closing(_connect(temp)) as copy, copy:
        copy.setconfig(sqlite3.SQLITE_DBCONFIG_ENABLE_TRIGGER, False)
        copy.execute("PRAGMA journal_mode=MEMORY")
        collect_unused(copy, forgot_jobs=True)
        auth = copy.execute("SELECT data FROM settings WHERE key='auth'").fetchone()
        if auth:
            data = json.loads(auth[0])
            data.pop("secret", None)
            data.pop("devices", None)
            copy.execute("UPDATE settings SET data=? WHERE key='auth'", (encode(data),))
        copy.execute("DELETE FROM settings WHERE key='phone'")
        copy.execute(
            "INSERT OR REPLACE INTO settings(key,data,version,updated_at) VALUES('continuity',?,1,?)",
            (encode({"backup": True}), now()),
        )


def write_verified_copy(conn, temp, target, check=None):
    """``VACUUM INTO`` a temporary name, stamp it as a backup, check it, make it private
    and rename it into place.

    ``temp`` must not exist. The copy must pass ``quick_check`` (and ``check`` on
    its connection, when given) before it takes its final name; the rename and the
    file are flushed to disk. On failure the temporary copy is removed and the
    error is raised.
    """
    Path(temp).touch(mode=0o600, exist_ok=False)
    try:
        write_backup(conn, temp)
        with closing(sqlite3.connect(temp)) as copy:
            if copy.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise sqlite3.DatabaseError("The copy failed its integrity check.")
            if check:
                check(copy)
        os.chmod(temp, 0o600)
        handle = os.open(temp, os.O_RDONLY)
        try:
            os.fsync(handle)
        finally:
            os.close(handle)
        os.replace(temp, target)
        compaction.fsync_directory(Path(target).parent)
    except BaseException:
        Database.remove_temp(temp)
        raise


@contextmanager
def opening(path):
    """Name what keeps chai from opening the workspace and what the person can do."""
    try:
        if home_missing():
            raise DomainError(500, "workspace_open", "Chai cannot find its folder.")
        if path.name == LOCK_NAME:
            raise DomainError(
                400, "workspace_open", f"Choose a database name other than {LOCK_NAME}."
            )
        if path.is_file() and (path.stat().st_mode & 0o222 == 0 or not os.access(path, os.W_OK)):
            raise DomainError(
                500,
                "workspace_open",
                f"{path} is read-only. Check its owner and permissions, then start chai again.",
            )
        yield
    except (sqlite3.DatabaseError, OSError) as error:
        result = getattr(error, "sqlite_errorcode", 0) & 0xFF
        folder = next(item for item in path.parents if item.exists())
        files = [Path(f"{path}{suffix}") for suffix in ("", *SIDECARS)]
        files.append(path.parent / LOCK_NAME)
        closed = [] if os.access(folder, os.R_OK | os.W_OK | os.X_OK) else [folder]
        closed += [
            item for item in files if item.exists() and not os.access(item, os.R_OK | os.W_OK)
        ]
        status, code = 500, "workspace_open"
        if result == sqlite3.SQLITE_NOTADB:
            status, code = 400, "schema_version"
            message = (
                f"{path.name} is not a chai workspace, or it is damaged. Choose a database made "
                "by chai. If this was your workspace, move it to another folder, start chai and "
                "restore a backup under Settings › Your data."
            )
        elif result == sqlite3.SQLITE_CORRUPT:
            message = (
                f"{path.name} is damaged. Move it and any {path.name}-wal, {path.name}-shm and "
                f"{path.name}-journal files together to another folder and keep them. Then start "
                "chai and restore a backup under Settings › Your data."
            )
        elif path.is_dir():
            message = f"{path} is a folder. Choose a database file."
        elif closed:
            message = (
                f"Chai cannot read and write {closed[0]}. Check its owner and permissions, "
                "then start chai again."
            )
        else:
            message = (
                f"Chai could not open {path}: {error}. Keep the database and its journal files "
                "together and start chai again once this is solved."
            )
        raise DomainError(status, code, message) from error


def clean_copies(database, directory, pattern):
    """Remove only matching temporary files, excluding the workspace and its sidecars."""
    protected = {Path(f"{database}{suffix}") for suffix in ("", *SIDECARS)}
    for item in directory.glob(TEMP_PREFIX + "*"):
        if item in protected or item.is_symlink() or not item.is_file():
            continue
        name = item.name
        if name.endswith(SIDECARS):
            name = name.rsplit("-", 1)[0]
        if pattern.fullmatch(name) and not os.path.lexists(directory / f"{name}.keep"):
            item.unlink(missing_ok=True)


def prepare(path):
    """Create an empty workspace, open a marked file or upgrade a supported schema."""
    wal = Path(f"{path}-wal")
    if not (path.exists() and path.stat().st_size) and wal.exists() and wal.stat().st_size:
        # SQLite would delete this file with the changes in it.
        raise DomainError(
            409,
            "workspace_open",
            f"{path.name} is missing or empty, but {wal.name} still holds changes that belong "
            "to it. Put the database back beside that file. To start with a new workspace, move "
            f"{wal.name} to another folder.",
        )
    try:
        if not path.exists():
            upgrade.recover(path)
        number = upgrade.startup_version(path)
        if number is None:
            with closing(sqlite3.connect(path)) as conn:
                conn.executescript("BEGIN;\n" + upgrade.SCHEMA_SQL.read_text())
                # Only a new workspace starts with the running release already seen.
                conn.execute(
                    "INSERT INTO settings(key,data,updated_at) VALUES('update_check',?,?)",
                    (encode({"seen": __version__}), now()),
                )
                conn.commit()
        # A workspace deliberately opened under a temporary name must survive
        # cleanup when a different workspace starts in this folder later.
        if TEMP_COPY.fullmatch(path.name):
            keep = path.with_name(path.name + ".keep")
            if not os.path.lexists(keep):
                keep.touch(mode=0o600, exist_ok=False)
        # No backup or restore survives a restart. Remove copies left by a crash before an
        # upgrade needs their room.
        clean_copies(path, path.parent, TEMP_COPY)
        if number not in (None, upgrade.SCHEMA_VERSION):
            upgrade.at_start(path, number)
    except upgrade.UpgradeError as error:
        status = {
            "upgrade_room": 507,
            "upgrade_state": 409,
            "upgrade_source": 400,
            "schema_version": 400,
        }.get(error.code, 500)
        raise DomainError(status, error.code, error.message, error.details) from error


class _Connection(sqlite3.Connection):
    """Flush erased pages to the workspace before reporting a successful removal."""

    erased = False
    cleanup_pending = False

    def erase(self, sql, params):
        """Delete a record for good and request a checkpoint after commit."""
        self.execute(sql, params)
        self.erased = True

    def clear_log(self):
        """Do not wait for an export or backup that still needs old pages."""
        self.execute("PRAGMA busy_timeout=0")
        return bool(self.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0])


def _connect(path):
    """Overwrite deleted rows in the workspace and in copies made during a deletion."""
    conn = sqlite3.connect(path, timeout=10, factory=_Connection)
    conn.execute("PRAGMA secure_delete=ON")
    return conn


class Database:
    def __init__(self, path):
        self.path = Path(path).resolve()
        self.lock = threading.RLock()
        self.closed = False
        with opening(self.path):
            self.path.parent.mkdir(parents=True, exist_ok=True)
            prepare(self.path)
            with self.connect() as conn:
                conn.execute("PRAGMA journal_mode=WAL")
            self.path.chmod(0o600)
            # A batch may have stopped after deleting its first record.
            self.sweep_pending = True
            self.cleanup_pending = False
            self.retry_cleanup()
        from .compaction import compact

        compact(self)  # large deletions may have left most of the file free

    def close(self):
        """Wait for a write under way and refuse whatever a thread left behind tries later."""
        with self.lock:
            self.closed = True

    @contextmanager
    def connect(self):
        if self.closed:
            raise sqlite3.OperationalError("Chai has stopped using this workspace.")
        if home_missing():
            raise sqlite3.OperationalError("Chai cannot find its folder.")
        conn = _connect(self.path)
        conn.row_factory = sqlite3.Row
        conn.create_function("posting_complete", 3, posting_complete, deterministic=True)
        conn.create_function("search_fold", 1, search_fold, deterministic=True)
        conn.create_function("publication_day", 1, publication_day, deterministic=True)
        conn.create_function("local_day", 1, local_day)
        conn.create_function("day_start", 1, day_start)
        conn.create_function("interview_ahead", 1, interview_ahead)
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=10000")
        conn.execute("PRAGMA synchronous=FULL")
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def transaction(self):
        with self.lock, self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
                conn.commit()
            except BaseException:
                conn.rollback()
                raise

            if conn.erased:
                try:
                    self.cleanup_pending = conn.clear_log()
                except sqlite3.Error:
                    # The deletion committed. Only the checkpoint needs another try.
                    self.cleanup_pending = True
                conn.cleanup_pending = self.cleanup_pending

    def retry_cleanup(self):
        """A later checkpoint cannot finish a sweep that ran out of space."""
        if self.sweep_pending:
            try:
                self.collect_blobs(forgot_jobs=True)
            except sqlite3.OperationalError as error:
                if getattr(error, "sqlite_errorcode", None) != sqlite3.SQLITE_FULL:
                    raise
            else:
                self.sweep_pending = False
        elif self.cleanup_pending:
            with self.lock, self.connect() as conn:
                self.cleanup_pending = conn.clear_log()

    def one(self, sql, params=()):
        with self.connect() as conn:
            row = conn.execute(sql, params).fetchone()
            return dict(row) if row else None

    def all(self, sql, params=()):
        with self.connect() as conn:
            return [dict(row) for row in conn.execute(sql, params).fetchall()]

    def execute(self, sql, params=()):
        with self.transaction() as conn:
            return conn.execute(sql, params).rowcount

    def temp_file(self, purpose):
        """Reserve a private file beside the database, on the same data volume."""
        handle, name = tempfile.mkstemp(
            prefix=TEMP_PREFIX + purpose + "-", suffix=".sqlite", dir=self.path.parent
        )
        os.close(handle)
        return name

    @staticmethod
    def remove_temp(name):
        """Remove a temporary copy and the WAL sidecars SQLite created beside it."""
        for suffix in ("", *SIDECARS):
            Path(str(name) + suffix).unlink(missing_ok=True)

    @_backup_space()
    def backup(self, destination):
        """Keep local credentials for rollback, but finish pending deletions in the copy."""
        with self.lock, self.connect() as source, closing(_connect(destination)) as target:
            source.backup(target)
            with target:
                collect_unused(target, forgot_jobs=True)

    def collect_blobs(self, *, forgot_jobs=False):
        """Remove file bytes that no file references any more."""
        with self.transaction() as conn:
            collect_unused(conn, forgot_jobs=forgot_jobs)


def collect_unused(conn, *, forgot_jobs=False):
    """Finish a deletion, including one that had no files."""
    if forgot_jobs:
        # FTS5 keeps deleted words until its index segments merge.
        conn.execute("INSERT INTO jobs_fts(jobs_fts) VALUES('optimize')")
    # A downloaded pre-upgrade backup can still have the layout before photos.
    if conn.execute("PRAGMA user_version").fetchone()[0] >= 5:
        collect_photos(conn)
    conn.execute("DELETE FROM blobs WHERE sha256 NOT IN (SELECT sha256 FROM files)")
    conn.erased = True


def collect_photos(conn):
    """Keep the current photo and the versions a run or an editable CV still needs."""
    removed = conn.execute("""
        DELETE FROM cv_photos
        WHERE version IS NOT (SELECT version FROM settings WHERE key='cv_photo' AND data='true')
          AND NOT EXISTS (
            SELECT 1 FROM preparation_runs r
            WHERE r.state!='thrown_away' AND (r.state='running' OR r.proposal IS NOT NULL)
              AND json_extract(r.snapshot,'$.photo_version')=cv_photos.version
          )
    """)
    if removed.rowcount:
        conn.erased = True


def stop_interrupted_cvs(conn):
    """Retire the previous writer when no live run owns the workspace."""
    restarted = conn.execute(
        "UPDATE preparation_runs SET state='stopped',step=NULL,code='restarted',ended_at=? WHERE state='running'",
        (now(),),
    )
    if restarted.rowcount:
        collect_photos(conn)
