"""Build and check a new workspace before replacing the old one.

A step lists new tables and SQL expressions for columns that need a value. All
other columns keep their value or, for new columns, their default. Every copied
row is compared with the original. Startup and backup restore share the same copy.
"""

import json
import logging
import math
import os
import shutil
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from . import MIGRATIONS, OLDEST_SUPPORTED

LOG = logging.getLogger(__name__)
APPLICATION_ID = 0x63686169  # "chai"
SCHEMA_VERSION = 3
ROOM_FACTOR = 2.2
MIB = 1024**2
SCHEMA_SQL = Path(__file__).resolve().parents[1] / "schema.sql"
# SQLite's own files beside a database.
SIDECARS = ("-wal", "-shm", "-journal")


class UpgradeError(Exception):
    """The workspace format or an upgrade check prevented the operation."""

    def __init__(self, code, message, details=None):
        """Keep the reason and any measurements for the caller."""
        super().__init__(message)
        self.code, self.message, self.details = code, message, details or {}


def startup_version(path):
    """Read the committed schema, or return None if the workspace needs creating."""
    if not path.exists() or path.stat().st_size == 0:
        return None
    try:
        with closing(readonly(path)) as conn:
            return version(conn)
    except sqlite3.OperationalError as error:
        if error.sqlite_errorcode != sqlite3.SQLITE_READONLY_ROLLBACK:
            raise
    # Only SQLite may write before identification, to restore the last committed state.
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as conn:
        conn.execute("PRAGMA schema_version")
        if path.stat().st_size == 0:
            return None
        return version(conn)


def version(conn):
    """Read the schema number only for a chai file this installation can open."""
    if conn.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID:
        raise UpgradeError(
            "schema_version",
            "This file is not a chai workspace, or it is damaged. Choose a database made by chai.",
        )
    number = conn.execute("PRAGMA user_version").fetchone()[0]
    if number == SCHEMA_VERSION or number in MIGRATIONS:
        return number
    if number > SCHEMA_VERSION:
        message = f"This workspace uses schema {number}. Open it with a newer version of chai."
    else:
        message = (
            f"This workspace is too old for this version of chai. It uses schema {number}. "
            f"The oldest supported schema is {OLDEST_SUPPORTED}."
        )
    raise UpgradeError("schema_version", message, {"schema_version": number})


@dataclass(frozen=True)
class Files:
    """The three paths involved in an upgrade and its recovery."""

    database: Path
    next: Path
    pre_upgrade: Path


def files(path):
    """The files of an upgrade of the database at ``path``."""
    path = Path(path)
    return Files(
        database=path,
        next=path.with_name(path.name + ".next"),
        pre_upgrade=path.with_name(f"{path.stem}.pre-schema-{SCHEMA_VERSION}.sqlite"),
    )


def at_start(path, number):
    """Upgrade at startup, keeping the original beside the new file."""
    paths = files(path)
    if any(os.path.lexists(f"{paths.pre_upgrade}{suffix}") for suffix in ("", *SIDECARS)):
        raise UpgradeError(
            "upgrade_state",
            f"Move the existing copy {paths.pre_upgrade.name} and its related files to a "
            "safe place before upgrading again.",
        )
    # A stop before the first rename leaves the original and a disposable copy.
    if any(
        os.path.lexists(f"{paths.next}{suffix}") for suffix in ("", *SIDECARS)
    ) and not _disposable(paths.next):
        raise UpgradeError(
            "upgrade_state",
            f"Chai needs the name {paths.next.name} for its upgrade, and the file with that name "
            "is not from chai's upgrade. Move it and its related files to another folder and "
            "start chai again. Nothing was changed.",
        )
    _remove(paths.next)
    check_room(path, paths.next)
    with closing(sqlite3.connect(path)) as conn:
        if version(conn) != number:
            raise UpgradeError("upgrade_source", "The workspace changed. Start chai again.")
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        # This connection stays open during the copy. No other can then remove the WAL,
        # and its data_version changes when any other commits.
        before = conn.execute("PRAGMA data_version").fetchone()
        paths.next.touch(mode=0o600, exist_ok=False)
        try:
            convert(path, paths.next, number)
        finally:
            # A change saved meanwhile is also why the two files can differ.
            if conn.execute("PRAGMA data_version").fetchone() != before:
                raise _in_use(paths)
    _swap(paths)
    LOG.warning(
        "Upgraded the workspace to schema %d. The schema %d file is kept as %s.",
        SCHEMA_VERSION,
        number,
        paths.pre_upgrade,
    )


def recover(path):
    """Finish an interrupted swap only when both checked files are present."""
    paths = files(path)
    if (
        _disposable(paths.next)
        and paths.pre_upgrade.exists()
        and startup_version(paths.next) == SCHEMA_VERSION
        and startup_version(paths.pre_upgrade) in MIGRATIONS
    ):
        _replace(paths.next, paths.database)
        _fsync_directory(paths.database.parent)
        LOG.warning("Finished the interrupted upgrade of %s.", paths.database)
        return
    if paths.next.exists() or paths.pre_upgrade.exists():
        raise UpgradeError(
            "upgrade_state",
            f"{path.name} is missing. Keep the files in {path.parent} and restore "
            "the original workspace before starting chai again.",
        )


def convert(source, target, number):
    """Copy the source read-only and discard the new file if any check fails."""
    step = MIGRATIONS[number]
    try:
        report = _build(source, target, step)
        _verify(source, target, report, step)
        LOG.info("Upgrade report: %s", json.dumps(report, sort_keys=True))
    except (UpgradeError, sqlite3.Error, OSError) as error:
        _remove(target)
        if isinstance(error, UpgradeError):
            raise
        raise UpgradeError(
            "upgrade_failed",
            f"The upgrade to schema {SCHEMA_VERSION} stopped ({error}). The workspace file was not "
            "changed.",
        ) from error


def _tables(conn, schema):
    """Ordinary tables of ``schema`` in creation order: name -> without rowid."""
    order = {
        name: index
        for index, (name,) in enumerate(
            conn.execute(f"SELECT name FROM {schema}.sqlite_master WHERE type='table'")
        )
    }
    tables = {
        row[1]: bool(row[4])
        for row in conn.execute(f"PRAGMA {schema}.table_list")
        if row[2] == "table" and not row[1].startswith("sqlite_")
    }
    return dict(sorted(tables.items(), key=lambda item: order.get(item[0], len(order))))


def _columns(conn, schema, table):
    """Columns of a table: name -> (declared type, primary key position)."""
    return {
        row[1]: (row[2], row[5])
        for row in conn.execute(f'PRAGMA {schema}.table_xinfo("{table}")')
        if row[6] == 0
    }


def _rowid(columns, without_rowid):
    """Whether rows have a rowid of their own (not an INTEGER PRIMARY KEY)."""
    key = [name for name, (_, pk) in columns.items() if pk]
    return not without_rowid and not (len(key) == 1 and columns[key[0]][0].upper() == "INTEGER")


def _quoted(names):
    """Quote the destination column names for INSERT."""
    return ",".join(f'"{name}"' for name in names)


def _plan(conn, step):
    """How to copy and check each table: (name, INSERT, count of rows, count of changed rows)."""
    new = {
        name: without_rowid
        for name, without_rowid in _tables(conn, "main").items()
        if name not in step.NEW_TABLES
    }
    old = _tables(conn, "old")
    missing = sorted(set(new) - set(old))
    if missing:
        raise UpgradeError(
            "upgrade_source",
            f"The workspace has no {', '.join(missing)} table. Choose a complete workspace.",
        )
    dropped = sorted(set(old) - set(new))
    copies = []
    for name, without_rowid in new.items():
        target, origin = _columns(conn, "main", name), _columns(conn, "old", name)
        dropped += [f"{name}.{column}" for column in origin if column not in target]
        names = [column for column in target if column in origin or (name, column) in step.FILLS]
        values = [step.FILLS.get((name, column), f'o."{column}"') for column in names]
        if _rowid(target, without_rowid) and _rowid(origin, old[name]):
            # Rows keep their rowid: the search index and rowid order depend on it.
            names.insert(0, "rowid")
            values.insert(0, "o.rowid")
        columns, source = _quoted(names), f'FROM old."{name}" AS o'
        select = f"SELECT {','.join(values)} {source}"
        copies.append(
            (
                name,
                f'INSERT INTO main."{name}"({columns}) {select}',
                f"SELECT count(*) {source}",
                # With its rowid or key no row is there twice, so none can hide another. Ordered
                # by it, an older SQLite compares row by row too. Else it copies the old rows,
                # files included, into a temporary table.
                (
                    f'SELECT count(*) FROM ({select} EXCEPT SELECT {columns} FROM main."{name}" '
                    "ORDER BY 1)"
                ),
            )
        )
    if dropped:
        # Refuse a copy that would silently discard a table or column.
        raise UpgradeError(
            "upgrade_failed",
            f"The schema-{SCHEMA_VERSION} file has no place for {', '.join(dropped)}.",
        )
    return copies


def _read_uri(path):
    """Read a standalone file without creating empty WAL and shared memory files."""
    path = Path(path).resolve()
    # Startup owns the workspace and uploads are private. A pending journal still
    # requires SQLite's normal locks and recovery rules, including changes in the WAL.
    if any(Path(f"{path}{suffix}").exists() for suffix in ("-wal", "-journal")):
        return path.as_uri() + "?mode=ro"
    return path.as_uri() + "?mode=ro&immutable=1"


def readonly(path):
    """Open an existing file without writing or creating it."""
    return sqlite3.connect(_read_uri(path), uri=True)


def _attach(conn, source):
    """Read the original through the new database connection."""
    conn.execute("ATTACH DATABASE ? AS old", (_read_uri(source),))


def file_bytes(path):
    """Bytes of the main file and its write-ahead log."""
    total = 0
    for name in (Path(path), Path(str(path) + "-wal")):
        try:
            total += name.stat().st_size
        except FileNotFoundError:
            pass
    return total


def check_room(path, target):
    """Refuse before writing when the target volume is too small."""
    size = file_bytes(path)
    needed = math.ceil(ROOM_FACTOR * size)
    directory = Path(target).parent
    free = shutil.disk_usage(directory).free
    if free < needed:
        raise UpgradeError(
            "upgrade_room",
            f"Upgrading this workspace to schema {SCHEMA_VERSION} needs {math.ceil(needed / MIB)} MiB "
            f"of free space on the data volume ({directory}). Only {free // MIB} MiB are free. "
            "Free some space and start again. The workspace file was not changed.",
            {"needed_bytes": needed, "free_bytes": free, "database_bytes": size},
        )


def _build(source, target, step):
    """Build the new file and copy all tables in one transaction."""
    with closing(sqlite3.connect(target, uri=True, isolation_level=None)) as conn:
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute("PRAGMA journal_mode=MEMORY")
        conn.execute("PRAGMA synchronous=OFF")
        conn.executescript(SCHEMA_SQL.read_text())
        _attach(conn, source)
        report = {"copied": {}, "expected": {}}
        conn.execute("BEGIN IMMEDIATE")
        for name, insert, count, _ in _plan(conn, step):
            # Rows schema.sql seeds are replaced by the workspace's own.
            conn.execute(f'DELETE FROM main."{name}"')
            report["expected"][name] = conn.execute(count).fetchone()[0]
            report["copied"][name] = conn.execute(insert).rowcount
        conn.execute("INSERT INTO main.jobs_fts(jobs_fts) VALUES('rebuild')")
        conn.execute("COMMIT")
    with open(target, "rb") as file:
        os.fsync(file.fileno())
    return report


def _verify(source, target, report, step):
    """Require a valid target and compare it with the original."""
    # SQLite can skip CHECK constraints in integrity_check on a read-only connection.
    with closing(sqlite3.connect(target, uri=True)) as conn:
        _attach(conn, source)
        failures = []
        if conn.execute("PRAGMA main.integrity_check").fetchone()[0] != "ok":
            failures.append("the new file failed its integrity check")
        if version(conn) != SCHEMA_VERSION:
            failures.append(f"the new file is not at schema {SCHEMA_VERSION}")
        before = {tuple(row[:3]) for row in conn.execute("PRAGMA old.foreign_key_check")}
        broken = {tuple(row[:3]) for row in conn.execute("PRAGMA main.foreign_key_check")}
        if broken - before:
            failures.append(f"{len(broken - before)} references between records would break")
        for name, expected in report["expected"].items():
            actual = conn.execute(f'SELECT count(*) FROM main."{name}"').fetchone()[0]
            if actual != expected:
                failures.append(f"{name} has {actual} rows instead of {expected}")
        for name, _, _, changed in _plan(conn, step):
            if rows := conn.execute(changed).fetchone()[0]:
                failures.append(f"{name} has other values in {rows} rows")
    if failures:
        raise UpgradeError(
            "upgrade_failed",
            f"The upgrade to schema {SCHEMA_VERSION} did not pass its checks: "
            + "; ".join(failures)
            + ". The workspace file was not changed.",
            {"failures": failures},
        )


def _in_use(paths):
    """Discard the copy and refuse, since the original may hold newer changes."""
    _remove(paths.next)
    return UpgradeError(
        "upgrade_failed",
        f"Another program is using {paths.database.name}. Stop it and start chai again. "
        "The upgrade changed nothing.",
    )


def _swap(paths):
    """Keep the original and give the new file its name."""
    _replace(paths.database, paths.pre_upgrade)
    _fsync_directory(paths.database.parent)
    # The last connection to close removes the WAL. One that is left belongs to another
    # program and SQLite would read it as part of the new file.
    if os.path.lexists(f"{paths.database}-wal"):
        _replace(paths.pre_upgrade, paths.database)
        _fsync_directory(paths.database.parent)
        raise _in_use(paths)
    _replace(paths.next, paths.database)
    _fsync_directory(paths.database.parent)


# File helpers; _replace is separate so a test can stop the swap between its renames.


def _disposable(path):
    """Whether an interrupted upgrade can have left ``path``.

    Such a file is empty or has chai's mark with no schema number yet or the current one. No
    connection has set it to WAL as it does every workspace, and no journal lies beside it.
    """
    if not path.is_file() or path.is_symlink():
        return False
    if any(os.path.lexists(f"{path}{suffix}") for suffix in SIDECARS):
        return False
    # Read as bytes: SQLite would write to a file that needs recovery.
    with open(path, "rb") as file:
        header = file.read(100)
    return not header or (
        header.startswith(b"SQLite format 3\0")
        and header[18:20] == b"\x01\x01"
        and int.from_bytes(header[60:64]) in (0, SCHEMA_VERSION)
        and int.from_bytes(header[68:72]) == APPLICATION_ID
    )


def _replace(source, target):
    """Rename one file of the swap."""
    os.replace(source, target)


def _remove(path):
    """Discard the temporary copy and its SQLite sidecars."""
    for suffix in ("", *SIDECARS):
        Path(str(path) + suffix).unlink(missing_ok=True)


def _fsync_directory(directory):
    """Persist the rename where directory sync is supported."""
    try:
        handle = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(handle)
    except OSError:
        pass
    finally:
        os.close(handle)
