"""Consistent portable snapshots, validated in-place restore and recovery."""

import asyncio
import fcntl
import hashlib
import json
import logging
import os
import secrets
import shutil
import sqlite3
import stat
import time
from contextlib import closing, contextmanager
from pathlib import Path

from ..access import GENERATION, check_owner
from ..common import encode, new_id, now
from ..errors import DomainError
from . import events
from .compaction import compact, fsync_directory
from .db import LOCK_NAME, STOP_CHAT, file_bytes, opening, stop_interrupted_cvs, write_backup
from .migrations import upgrade
from .retention import KEPT_RUNS_PER_SOURCE, retention_days

# Slack for sidecar files and for an upgraded copy slightly larger than its upload.
RESTORE_MARGIN = 64 * 1024**2
MIB = 1024**2
MARKER_BYTES = MIB
# Tables and indexes as schema.sql makes them, so a backup cannot bring weaker constraints.
# own_schema replaces triggers and views; FTS5 writes its shadow tables itself.
TABLES = (
    "SELECT type,name,tbl_name,sql FROM sqlite_master WHERE type IN ('table','index') "
    "AND name NOT GLOB 'sqlite_*' AND name NOT GLOB 'jobs_fts_*' ORDER BY type,name"
)
# This installation's triggers and views, views first, as own_schema recreates them.
OBJECTS = (
    "SELECT sql FROM sqlite_master WHERE type IN ('view','trigger') AND sql IS NOT NULL "
    "ORDER BY type='trigger'"
)
# Recovery causes that leave public collection running: a crash or kill, with no sign
# that the database was replaced or rolled back.
COLLECTING = frozenset({"unclean_stop", "marker_missing"})
# The owner's confirmation of directory sources (jobs/discovery/managed.py).
CONFIRMATION = "source_confirmation"
REVIEW_EPOCH = "source_review_epoch"
WATCH = "source_watch:"
SET_SETTING = (
    "INSERT INTO settings(key,data,version,updated_at) VALUES(?,?,1,?) ON CONFLICT(key) "
    "DO UPDATE SET data=excluded.data,version=settings.version+1,updated_at=excluded.updated_at"
)


def replace_room(source, database):
    """Free bytes that replacing the workspace with a file of ``source`` bytes needs.

    The rollback copy of the current database, the write-ahead log that receives
    every page of the restored one, and the growth of the file when it is larger.
    """
    return database + source + max(0, source - database) + RESTORE_MARGIN


def restore_room(upload, database):
    """Free bytes on the data volume that restoring an ``upload``-byte backup needs.

    The upload itself and the upgraded copy of an earlier-format backup are written
    beside the database before it is replaced (``replace_room``).
    """
    return 2 * upload + replace_room(upload, database)


def restore_limit(free, database):
    """The largest backup that fits in ``free`` bytes: the inverse of ``restore_room``."""
    room = free - RESTORE_MARGIN
    if room <= 4 * database:
        return max(0, (room - database) // 3)
    return room // 4


def configured_restore_limit():
    """``CHAI_MAX_RESTORE_MB`` as bytes: an optional upper bound, unset by default."""
    value = (os.environ.get("CHAI_MAX_RESTORE_MB") or "").strip()
    return max(0, int(value)) * MIB if value else None


def storage_status(db):
    """Database size, free space on its volume, the restore limit and retention."""
    size, free = file_bytes(db.path), shutil.disk_usage(db.path.parent).free
    configured = configured_restore_limit()
    derived = restore_limit(free, size)
    return {
        "database_bytes": size,
        "free_bytes": free,
        "restore_limit_bytes": derived if configured is None else min(derived, configured),
        "restore_limit_configured_bytes": configured,
        "retention_days": retention_days(),
        "kept_runs_per_source": KEPT_RUNS_PER_SOURCE,
    }


def backup_too_large(size, status, needed=None):
    """The structured refusal of a backup that does not fit, with every size in its details."""
    needed = restore_room(size, status["database_bytes"]) if needed is None else needed
    configured = status["restore_limit_configured_bytes"]
    if needed <= status["free_bytes"] and configured is not None:
        message = (
            f"This backup is {size // MIB} MiB, above this installation's "
            f"CHAI_MAX_RESTORE_MB limit of {configured // MIB} MiB."
        )
    else:
        message = (
            f"This backup is {size // MIB} MiB. Restoring it needs {needed // MIB} MiB of free "
            f"space on the data volume, and {status['free_bytes'] // MIB} MiB are free."
        )
    return DomainError(
        413,
        "backup_size",
        message,
        {
            "size_bytes": size,
            "limit_bytes": status["restore_limit_bytes"],
            "free_bytes": status["free_bytes"],
            "needed_bytes": needed,
            "database_bytes": status["database_bytes"],
            "configured_limit_bytes": configured,
        },
    )


def preserve_provider_runtime(restored, current):
    """Keep recent request counts and active provider cooldowns across a restore."""
    result = {**restored, **current}
    result["events"] = sorted(
        {
            value
            for state in (restored, current)
            for value in state.get("events", [])
            if value > time.time() - 86400
        }
    )
    for key in ("next_allowed_at", "cooldown_until", "last_request_at"):
        result[key] = max(restored.get(key) or "", current.get(key) or "") or None
    for key in ("total_requests", "throttle_count"):
        result[key] = max(restored.get(key, 0), current.get(key, 0))
    if (restored.get("last_request_at") or "") > (current.get("last_request_at") or ""):
        for key in ("last_status", "last_error"):
            result[key] = restored.get(key)
    return result


def keep_providers(conn, providers):
    """Keep local site limits even when the backup predates a provider."""
    for provider in providers:
        key = provider["id"]
        row = conn.execute("SELECT runtime FROM providers WHERE id=?", (key,)).fetchone()
        runtime = preserve_provider_runtime(
            json.loads(row[0]) if row else {}, json.loads(provider["runtime"])
        )
        conn.execute(
            "INSERT INTO providers(id,policy,runtime,version,updated_at) VALUES(?,?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET runtime=excluded.runtime,updated_at=excluded.updated_at",
            (key, provider["policy"], encode(runtime), provider["version"], now()),
        )


def write_confirmation(conn, scope, version):
    """Record an authority change without putting the owner's choices in the log."""
    conn.execute(SET_SETTING, (CONFIRMATION, scope.model_dump_json() if scope else "null", now()))
    events.record(
        conn,
        "source_confirmation_updated",
        ("settings", CONFIRMATION),
        {"version": version + 1, "revision": scope.revision if scope else None},
    )


def revoke_confirmation(conn):
    """Invalidate any restored approval and keep the surviving disabled bindings current."""
    # An interrupted page copy can repeat both the workspace generation and
    # confirmation version, even when the owner has never confirmed a watch.
    conn.execute(SET_SETTING, (REVIEW_EPOCH, encode(new_id()), now()))
    row = conn.execute(
        "SELECT version FROM settings WHERE key=? AND data<>'null'", (CONFIRMATION,)
    ).fetchone()
    if row:
        write_confirmation(conn, None, row[0])
    conn.execute(
        "UPDATE settings SET version=version+1,updated_at=? WHERE key GLOB ? "
        "AND EXISTS (SELECT 1 FROM sources s WHERE s.id=substr(settings.key,?) "
        "AND s.enabled=1 AND s.version=settings.version)",
        (now(), WATCH + "*", len(WATCH) + 1),
    )


def enter_recovery(conn, cause, *, backup=False):
    """Hold the workspace for its owner, inside the caller's transaction.

    A new session secret signs every browser out and voids operation tickets, the
    devices signed in with a code go, chai closes for phones and no longer keeps the
    computer awake, the next workspace generation ends every API token, and pending
    transfer grants go. Unless the cause is in ``COLLECTING`` (an unproven stop), queued
    and running collect tasks are cancelled and enabled sources turned off. The
    ``recovery`` record (cause, time, generation and the sources turned off) holds
    outbound work until the owner completes recovery; it outlives restarts. A hold already
    under way keeps its cause, unless a cause outside ``COLLECTING`` widens one that let
    collection run; a record this version does not write counts as none.
    """
    stamp = now()
    auth = conn.execute("SELECT data FROM settings WHERE key='auth'").fetchone()
    if auth:
        data = {**json.loads(auth[0]), "secret": secrets.token_hex(32)}
        data.pop("devices", None)
        conn.execute(SET_SETTING, ("auth", encode(data), stamp))
    generation = conn.execute(f"SELECT {GENERATION}").fetchone()[0] + 1
    conn.execute(SET_SETTING, ("generation", encode({"value": generation}), stamp))
    conn.execute("DELETE FROM transfer_grants")
    conn.execute("DELETE FROM settings WHERE key IN ('harnesses','phone','awake')")
    searches = conn.execute("SELECT data FROM settings WHERE key='lookups'").fetchone()
    if searches:
        data = json.loads(searches[0])
        # Only the switch stays. Before there was one, a permission stood for it.
        conn.execute(
            SET_SETTING, ("lookups", encode({"on": data.get("on", "grant" in data)}), stamp)
        )
    conn.execute("""UPDATE chats SET permission=CASE WHEN application_id IS NOT NULL AND json_valid(permission)
        AND json_extract(permission,'$.on')=0 THEN '{"on":false}' END""")
    conn.execute(STOP_CHAT)
    stop_interrupted_cvs(conn)
    # A backup can repeat "allowed" and stamp it with the new generation.
    # Decode as the reader does. SQLite's json_remove only drops the first copy.
    matching = conn.execute("SELECT data FROM settings WHERE key='matching'").fetchone()
    if matching:
        data = json.loads(matching[0])
        data.pop("allowed", None)
        data.pop("facts", None)
        if cause not in COLLECTING:
            # A restored copy has its own recovery decision. Its sites are switched off below.
            data.pop("before_start", None)
        conn.execute("UPDATE settings SET data=? WHERE key='matching'", (encode(data),))
    # The runners' tokens ended, but the checks they started still count.
    conn.execute(
        "UPDATE settings SET data=json_remove(data,'$.pending','$.handouts','$.asked','$.seen_at','$.seen_by') "
        "WHERE key='matching_runtime'"
    )
    if backup or cause in ("restore", "restore_interrupted"):
        conn.execute(
            "UPDATE settings SET data=json_remove(data,'$.daily_extra','$.daily_grant') WHERE key='matching_runtime'"
        )
    row = conn.execute("SELECT data FROM settings WHERE key='recovery'").fetchone()
    earlier = json.loads(row[0]) if row else None
    if not (
        isinstance(earlier, dict)
        and isinstance(earlier.get("cause"), str)
        and isinstance(earlier.get("sources"), list)
        and all(isinstance(source, str) for source in earlier["sources"])
    ):
        earlier = {"cause": None, "sources": []}
    if earlier["cause"] and (cause in COLLECTING or earlier["cause"] not in COLLECTING):
        cause = earlier["cause"]
    sources = earlier["sources"]
    if cause not in COLLECTING:
        revoke_confirmation(conn)
        conn.execute(
            "UPDATE tasks SET state='cancelled',lease_owner=NULL,lease_until=NULL,updated_at=? "
            "WHERE kind='collect' AND state IN ('queued','running')",
            (stamp,),
        )
        enabled = [row[0] for row in conn.execute("SELECT id FROM sources WHERE enabled=1")]
        conn.execute(
            "UPDATE sources SET enabled=0,version=version+1,updated_at=? WHERE enabled=1",
            (stamp,),
        )
        sources = sorted({*sources, *enabled})
    record = {"cause": cause, "detected_at": stamp, "generation": generation, "sources": sources}
    conn.execute(SET_SETTING, ("recovery", encode(record), stamp))
    events.record(conn, "recovery_started", ("recovery", "recovery"), record)


def restoring_marker(db):
    """The marker a restore keeps beside the database until its fixups commit or roll back."""
    return Path(f"{db.path}.restoring")


def fresh_schema(query):
    """The rows ``query`` reads from a database as this version's schema.sql creates it."""
    with closing(sqlite3.connect(":memory:")) as fresh:
        fresh.executescript(upgrade.SCHEMA_SQL.read_text())
        return fresh.execute(query).fetchall()


def read_private(path):
    """The bytes of ``path`` if it is a private regular file of this user, else None.

    Never follows a link and never blocks on a pipe; a missing file raises
    FileNotFoundError.
    """
    try:
        handle = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except FileNotFoundError:
        raise
    except OSError:
        # A link, or a file this user may not open.
        return None
    info = os.fstat(handle)
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_nlink != 1
        or info.st_uid != os.getuid()
        or info.st_mode & 0o077
    ):
        os.close(handle)
        return None
    with os.fdopen(handle, "rb") as file:
        return file.read(MARKER_BYTES + 1)


def remove_marker(path):
    """Remove a marker beside the database without following it, whatever it became.

    One that cannot be removed would be read again at every start, so the start is
    refused with the path to remove.
    """
    try:
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink(missing_ok=True)
    except OSError as error:
        raise DomainError(
            503,
            "marker_unremovable",
            f"Chai could not remove {path} ({error.strerror}). Remove it, then start chai again.",
        ) from error
    fsync_directory(path.parent)


def _restore_settings(path):
    """Read only complete installation rows before applying any part of the marker."""
    try:
        content = read_private(path)
        if not content and not path.lstat().st_size:
            return None
        if content is None or len(content) > MARKER_BYTES:
            raise ValueError
        marker = json.loads(content.decode())
        if marker == {}:
            return None
        if not isinstance(marker, dict) or marker.keys() not in (
            {"settings"},
            {"settings", "providers"},
        ):
            raise ValueError
        providers = marker.get("providers", [])
        if not isinstance(providers, list):
            raise TypeError
        for provider in providers:
            if not isinstance(provider, dict) or provider.keys() != {
                "id",
                "policy",
                "runtime",
                "version",
            }:
                raise ValueError
            version = provider["version"]
            if (
                not isinstance(provider["id"], str)
                or type(version) is not int
                or not 0 < version < 2**63
            ):
                raise ValueError
            if not all(
                isinstance(json.loads(provider[key]), dict) for key in ("policy", "runtime")
            ):
                raise ValueError
        rows = marker["settings"]
        if not isinstance(rows, list):
            raise TypeError
        keys = {
            "auth",
            "automation",
            "continuity",
            "recovery",
            "matching_runtime",
            "ai_usage",
            "ai_plan",
            "updates",
            "update_check",
        }
        for row in rows:
            match row:
                case [str() as key, str() as data, int() as version, str()] if key in keys:
                    keys.remove(key)
                case _:
                    raise ValueError
            if isinstance(version, bool) or not 0 < version < 2**63:
                raise ValueError
            value = json.loads(data)
            if key in {"auth", "automation", "continuity"} and not isinstance(value, dict):
                raise ValueError
        return rows, providers
    except FileNotFoundError:
        return None
    except (OSError, ValueError, TypeError, RecursionError) as error:
        raise DomainError(
            503,
            "restore_marker",
            "Cannot read the restore marker. Start with the version that began the restore. "
            f"Removing {path} can skip recovery and lose the local owner password, "
            "automation pause and judging history.",
        ) from error


def recover_interrupted_restore(db):
    """Enter recovery when a restore stopped between its page copy and its fixups.

    Nothing such a file holds is trusted: this version's triggers and views replace its
    own, every API token and transfer grant goes (the owner creates new tokens) and the
    generation moves past any left in it. The marker restores the local password,
    pause, site limits, continuity, recovery, judging history, AI usage and update checks.
    An empty marker leaves other settings in place but stops update checks. An unreadable
    marker stops startup.
    The marker goes once recovery is committed.
    """
    restoring = restoring_marker(db)
    if not os.path.lexists(restoring):
        return
    kept = _restore_settings(restoring)
    with db.transaction() as conn:
        own_schema(conn, [row[0] for row in fresh_schema(OBJECTS)])
        if kept is not None:
            settings, providers = kept
            keep_settings(conn, settings)
            keep_providers(conn, providers)
        else:
            conn.execute("DELETE FROM settings WHERE key='update_check'")
            conn.execute(SET_SETTING, ("updates", encode({"daily": False}), now()))
        left = conn.execute(
            f"SELECT max(CAST({GENERATION} AS INTEGER), "
            "coalesce((SELECT max(CAST(generation AS INTEGER)) FROM api_tokens), 0))"
        ).fetchone()[0]
        conn.execute(SET_SETTING, ("generation", encode({"value": left}), now()))
        conn.execute("DELETE FROM api_tokens")
        conn.execute("DELETE FROM transfer_grants")
        enter_recovery(conn, "restore_interrupted")
    remove_marker(restoring)


def keep_settings(conn, kept):
    """Put the installation's own settings rows back over a restored file's.

    ``kept`` holds (key, data, version, updated_at) rows. The pause, continuity record,
    recovery, judging history, AI usage, plan readings and update checks belong to this installation,
    even when absent.
    A backup's password stays only where the installation has none.
    """
    conn.execute(
        "DELETE FROM settings WHERE key IN "
        "('automation','continuity','recovery','matching_runtime','ai_usage','ai_plan','updates','update_check')"
    )
    conn.executemany(
        "INSERT OR REPLACE INTO settings(key,data,version,updated_at) VALUES(?,?,?,?)", kept
    )


def lock_workspace(path):
    """Lock the workspace folder until the caller closes the returned descriptor."""
    with opening(path):
        path.parent.mkdir(parents=True, exist_ok=True)
        handle = os.open(
            path.parent / LOCK_NAME, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600
        )
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            os.close(handle)
            if not isinstance(error, BlockingIOError):
                raise
            raise DomainError(
                409,
                "workspace_in_use",
                f"Another chai is using {path.parent}. Stop it or give the second workspace "
                "its own folder.",
            ) from None
    return handle


@contextmanager
def locked_workspace(path):
    """Hold the folder lock across startup and serving, including early exits.

    A server adds its database to the list this yields. If its shutdown was cut short, a
    thread may still be writing, so the lock then stays until the process ends.
    """
    handle = lock_workspace(path)
    serving = []
    try:
        yield serving
    finally:
        if all(db.closed for db in serving):
            os.close(handle)


def write_private(marker, content):
    """Replace the private file durably before advancing to the next step."""
    staged = marker.with_name(marker.name + ".tmp")
    staged.unlink(missing_ok=True)
    handle = os.open(
        staged, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600
    )
    with os.fdopen(handle, "wb") as file:
        file.write(content)
        file.flush()
        os.fsync(file.fileno())
    os.replace(staged, marker)
    directory = os.open(marker.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def _rotate(db, previous, *, running):
    """Keep both values until SQLite commits, then retire the previous one."""
    marker = db.path.with_suffix(".continuity")
    secret = secrets.token_bytes(32)
    write_private(marker, previous + secret)
    record = {"digest": hashlib.sha256(secret).hexdigest()}
    if running:
        record["running"] = True
    with db.transaction() as conn:
        conn.execute(SET_SETTING, ("continuity", encode(record), now()))
    write_private(marker, secret)


def _matching_secret(content, digest, *, first):
    """Recognize a single marker or either side of one staged replacement."""
    if len(content) == 33 and content.startswith(b"+"):
        if first:
            return b"+"
        content = content[1:]
    if len(content) in (32, 64):
        for start in range(0, len(content), 32):
            secret = content[start : start + 32]
            if hashlib.sha256(secret).hexdigest() == digest:
                return secret
    return None


def open_continuity(db):
    """Accept the matching half of an interrupted rotation, even on first start."""
    marker = db.path.with_suffix(".continuity")
    row = db.one("SELECT data FROM settings WHERE key='continuity'")
    record = json.loads(row["data"]) if row else {}
    digest = record.get("digest")
    cause = None
    previous = b"+"  # The first start has no previous record.
    try:
        content = read_private(marker)
    except FileNotFoundError:
        if record.get("backup"):
            cause = "marker_mismatch"
        elif row:
            cause = "marker_missing" if digest else "unclean_stop"
    else:
        if content is None:
            cause = "marker_unsafe"
        elif record.get("backup") or not (
            previous := _matching_secret(content, digest, first=not row)
        ):
            cause = "marker_mismatch"
    if cause:
        with db.transaction() as conn:
            enter_recovery(conn, cause, backup=bool(record.get("backup")))
        remove_marker(marker)
        previous = b"+"
    elif record.get("running"):
        logging.getLogger(__name__).info("Chai stopped early. Resuming the same workspace.")
    _rotate(db, previous, running=True)


def _renew(db, *, running):
    """Replace the value while serving. After a withdrawal, a failure must leave no match
    for an earlier copy; at a clean stop the pair in place still proves this workspace."""
    marker = db.path.with_suffix(".continuity")
    with db.lock:
        if db.closed:
            raise sqlite3.OperationalError("The marker may belong to the next server.")
        try:
            row = db.one("SELECT data FROM settings WHERE key='continuity'")
            record = json.loads(row["data"]) if row else {}
            if not record.get("running"):
                return
            previous = read_private(marker)
            if not previous or hashlib.sha256(previous).hexdigest() != record["digest"]:
                raise OSError("The workspace marker changed.")
            _rotate(db, previous, running=running)
        except OSError, sqlite3.Error:
            if running:
                try:
                    with db.transaction() as conn:
                        conn.execute(SET_SETTING, ("continuity", encode({"digest": None}), now()))
                finally:
                    remove_marker(marker)
            raise


@contextmanager
def withdrawal(db):
    """Retire earlier snapshots after the change commits and before returning success."""
    yield
    _renew(db, running=True)


def seal_continuity(db):
    """Leave a fresh single marker for a clean shutdown."""
    _renew(db, running=False)


def own_schema(target, schema):
    """Replace the restored file's triggers and views with this installation's own.

    A backup is a whole database: a trigger or view it brought would run inside the
    workspace on later writes, so only the schema objects of this installation stay.
    """
    rows = target.execute(
        "SELECT type,name FROM sqlite_master WHERE type IN ('trigger','view') ORDER BY type='view'"
    ).fetchall()
    for kind, name in rows:
        quoted = '"' + name.replace('"', '""') + '"'
        target.execute(f"DROP {kind.upper()} IF EXISTS {quoted}")
    for sql in schema:
        target.execute(sql)


def backup_version(source):
    """Apply the startup checks to an uploaded backup before reading its tables."""
    try:
        return upgrade.version(source)
    except upgrade.UpgradeError as error:
        raise DomainError(422, "backup_version", error.message, error.details) from error


def restore_database(workspace, source_path, request=None):
    """Convert an older backup separately so the upload stays unchanged."""
    with closing(upgrade.readonly(source_path)) as source:
        number = backup_version(source)
    if number == upgrade.SCHEMA_VERSION:
        return _restore_current(workspace, source_path, request)
    upgraded = workspace.db.temp_file("upgrade")
    try:
        try:
            upgrade.check_room(source_path, upgraded)
            upgrade.convert(source_path, upgraded, number)
        except upgrade.UpgradeError as error:
            if error.code == "upgrade_room":
                raise DomainError(507, error.code, error.message, error.details) from error
            raise DomainError(
                422,
                "backup_integrity",
                "Chai could not update this backup for the current version. Choose another backup.",
            ) from error
        result = _restore_current(workspace, upgraded, request)
    finally:
        workspace.db.remove_temp(upgraded)
    compact(workspace.db)
    return result


def _restore_current(workspace, source_path, request):
    """Verify the exact copy that will replace the workspace."""
    # SQLite can skip CHECK constraints in quick_check on a read-only connection.
    with closing(sqlite3.connect(source_path)) as source:
        if backup_version(source) != upgrade.SCHEMA_VERSION:
            raise DomainError(
                422, "backup_version", "Choose a backup that matches this version of chai."
            )
        if (
            source.execute("PRAGMA quick_check").fetchone()[0] != "ok"
            or source.execute("PRAGMA foreign_key_check").fetchall()
        ):
            raise DomainError(
                422, "backup_integrity", "Chai found errors in this backup. Choose another backup."
            )
        if source.execute(TABLES).fetchall() != fresh_schema(TABLES):
            raise DomainError(
                422,
                "backup_schema",
                "The backup's tables differ from the ones this version creates, so nothing was "
                "restored. Restore a backup that this version or an earlier release made.",
            )
        # Both copies exist now; check the room the replacement itself still needs.
        status = storage_status(workspace.db)
        size = Path(source_path).stat().st_size
        needed = replace_room(size, status["database_bytes"])
        if status["free_bytes"] < needed:
            raise backup_too_large(size, status, needed)
        # The owner password, the pause, the tokens' rows and the continuity and recovery
        # records belong to the installation performing the restore; recovery then ends
        # every sign-in, token and grant.
        worker = getattr(workspace, "worker", None)
        if worker:
            worker.stop()
        rollback_name = workspace.db.temp_file("rollback")
        restoring = restoring_marker(workspace.db)
        try:
            with workspace.db.lock:
                if request is not None:
                    with workspace.db.connect() as conn:
                        check_owner(workspace, conn, request, "restore a backup")
                kept = [
                    (row["key"], row["data"], row["version"], row["updated_at"])
                    for row in workspace.db.all(
                        "SELECT * FROM settings WHERE key IN "
                        "('auth','automation','continuity','recovery','matching_runtime','ai_usage','ai_plan','updates','update_check')"
                    )
                ]
                tokens = workspace.db.all("SELECT * FROM api_tokens")
                generation = workspace.db.one(f"SELECT {GENERATION} AS value")["value"]
                providers = workspace.db.all("SELECT id,policy,runtime,version FROM providers")
                schema = [row["sql"] for row in workspace.db.all(OBJECTS)]
                workspace.db.backup(rollback_name)
                # The page copy below commits before the fixups do: until they commit or
                # the rollback is back in place, this marker, with the settings kept,
                # sends the next start into recovery. It takes its name only once written
                # whole, so a failed write leaves none.
                staged = workspace.db.temp_file("restoring")
                try:
                    handle = os.open(staged, os.O_WRONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
                    with os.fdopen(handle, "w") as file:
                        json.dump({"settings": kept, "providers": providers}, file)
                        if file.tell() > MARKER_BYTES:
                            raise DomainError(
                                409, "restore_marker", "Too much state for safe recovery."
                            )
                        file.flush()
                        os.fsync(file.fileno())
                    os.replace(staged, restoring)
                finally:
                    workspace.db.remove_temp(staged)
                fsync_directory(restoring.parent)
                try:
                    with workspace.db.connect() as target:
                        source.backup(target)
                        own_schema(target, schema)
                        backup_generation = target.execute(f"SELECT {GENERATION}").fetchone()[0]
                        target.execute("DELETE FROM api_tokens")
                        keep_settings(target, kept)
                        if tokens:
                            columns = list(tokens[0])
                            target.executemany(
                                f"INSERT INTO api_tokens({','.join(columns)}) "
                                f"VALUES({','.join('?' for _ in columns)})",
                                [tuple(token[key] for key in columns) for token in tokens],
                            )
                        keep_providers(target, providers)
                        # Recovery moves past both generations, so nothing either side
                        # issued works again.
                        target.execute(
                            SET_SETTING,
                            (
                                "generation",
                                encode({"value": max(generation, backup_generation)}),
                                now(),
                            ),
                        )
                        enter_recovery(target, "restore")
                        target.commit()
                except BaseException:
                    with (
                        closing(upgrade.readonly(rollback_name)) as previous,
                        workspace.db.connect() as target,
                    ):
                        previous.backup(target)
                    remove_marker(restoring)
                    raise
                remove_marker(restoring)
        finally:
            workspace.db.remove_temp(rollback_name)
            # A failed rollback leaves the marker: no work starts until a restart recovers.
            if worker and not os.path.lexists(restoring):
                worker.start()
    return {
        "restored": True,
        "sign_in_required": True,
        "message": "Workspace restored. Sign in again and make the keys you still need; "
        "no job site is contacted until you press Go on with this data.",
    }


def backup_file_for(workspace, path=None):
    """Prepare a download from the live workspace or a kept backup, leaving both unchanged."""
    name = workspace.db.temp_file("backup")
    try:
        source = workspace.db.connect() if path is None else closing(upgrade.readonly(path))
        with workspace.db.lock, source as conn:
            write_backup(conn, name)
    except BaseException:
        workspace.db.remove_temp(name)
        raise
    return name


async def restore_upload(workspace, request):
    """Receive a raw SQLite upload within the restore limit and restore it."""
    # Refuse before writing anything when the declared size cannot fit.
    status = storage_status(workspace.db)
    limit = status["restore_limit_bytes"]
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > limit:
        raise backup_too_large(int(declared), status)
    name = workspace.db.temp_file("restore")

    count = 0
    try:
        with open(name, "wb") as upload:  # noqa: ASYNC230 - local temp file, bounded chunks
            async for chunk in request.stream():
                count += len(chunk)
                if count > limit:
                    raise backup_too_large(count, status)
                upload.write(chunk)
        with open(name, "rb") as check_file:  # noqa: ASYNC230 - 16-byte local read
            header = check_file.read(16)
        if header != b"SQLite format 3\x00":
            raise DomainError(422, "backup_format", "Choose a chai backup file.")
        # Uploads can overlap. Claim the exchange without yielding the event loop.
        if workspace.maintenance:
            raise DomainError(
                503, "restoring", "A workspace restore is in progress. Retry shortly."
            )
        workspace.maintenance = True
    except BaseException:
        workspace.db.remove_temp(name)
        raise

    def exchange():
        """The thread owns the file and maintenance even if the request is cancelled."""
        try:
            with withdrawal(workspace.db):
                result = restore_database(workspace, name, request)
                with workspace.db.transaction() as conn:
                    events.record(conn, "workspace_restored", ("workspace", "backup"))
                # Other jobs now: build the duplicate index and missing signals again.
                workspace.reset_duplicates()
                workspace.warm_duplicates()
                return result
        except sqlite3.DatabaseError:
            raise DomainError(
                422, "backup_format", "Chai could not read this backup. Choose another chai backup."
            )
        finally:
            # A failed rollback leaves the workspace closed until a restart recovers it.
            workspace.maintenance = os.path.lexists(restoring_marker(workspace.db))
            workspace.db.remove_temp(name)

    return await asyncio.shield(asyncio.to_thread(exchange))
