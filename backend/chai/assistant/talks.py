"""Private records of what a harness saved for chai, and the deletion of what no chat needs."""

import contextlib
import fcntl
import os
import re
import stat
import time

from ..home import chai_home
from .adapters import service

ID = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}")
RECORD = re.compile(rf"(claude|codex|antigravity)-({ID.pattern})\.pending")
# Seconds until a deletion that failed is tried again.
RETRY = 3600


class Talk:
    """The saved talk of one run. Without an ID the run starts one and fills it in.

    ``database`` is the name that ``database_name`` gives the one whose chat holds the talk.
    ``used`` holds the tokens that the harness reported for the whole talk so far.
    ``tell`` gets this object when the ID is known and when the tokens change.
    """

    def __init__(self, database, id=None, used=None, tell=lambda talk: None):
        """Accept only a complete ID."""
        if id is not None and not ID.fullmatch(id):
            raise ValueError("A talk needs its complete ID.")
        self.database, self.id, self.used, self.tell = database, id, used, tell
        self.continues = id is not None
        self.record = None

    def claim(self, harness, identifier):
        """Record a new talk before its ID can be lost. Refuse another talk than the one asked for."""
        if not ID.fullmatch(identifier) or self.id not in (None, identifier):
            raise ValueError
        if self.record:
            return
        self.id = identifier
        try:
            self.record = remember(harness, identifier, self.database, new=not self.continues)
        except OSError:
            raise ValueError from None
        if not self.continues:
            self.tell(self)

    def finish(self, harness, started):
        """Let the clean-up look at the talk again."""
        if started:
            finish(harness, self.id, self.record)
        elif self.record:
            self.record.close()


def database_name(db):
    """Name this database in a record. A moved Chai folder keeps the name."""
    return os.path.relpath(db.path, chai_home())


def _content(identifier, database=None):
    """Only a talk of a chat names its database. Any service may delete what another run left."""
    return os.fsencode(f"{identifier}\n{database}" if database else identifier)


def _path(harness, identifier):
    """Where the record of one talk lies."""
    return chai_home() / f"{harness}-{identifier}.pending"


def _left(path):
    """Whether this talk still has to go: no chat can name it, or its deletion failed."""
    try:
        record = path.lstat()
    except FileNotFoundError:
        return False
    # An ID alone has 36 bytes. Only a failed deletion sets a time after the change itself.
    return record.st_size == 36 or record.st_mtime_ns > record.st_ctime_ns


def _warn(harness, failed):
    """Keep the notice in Settings until nothing of this harness is left to delete."""
    folder = chai_home()
    if failed:
        (folder / f"{harness}-warning").touch(mode=0o600)
    elif not any(_left(path) for path in folder.glob(f"{harness}-*.pending")):
        (folder / f"{harness}-warning").unlink(missing_ok=True)


def remember(harness, identifier, database=None, *, new=True):
    """A locked private file survives a killed helper and keeps the clean-up off a live run."""
    file = _path(harness, identifier).open("xb" if new else "ab")
    try:
        os.fchmod(file.fileno(), 0o600)
        # The run before may still be stopping.
        fcntl.flock(file, fcntl.LOCK_EX)
        # A database that got another name takes its talks along.
        file.truncate(0)
        file.write(_content(identifier, database))
        file.flush()
    except OSError:
        file.close()
        raise
    return file


def finish(harness, identifier, record, delete=None):
    """End a run. ``delete`` removes at once what an unsaved run left behind."""
    try:
        path = _path(harness, identifier)
        if identifier and record is None:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
            with os.fdopen(fd, "wb") as pending:
                os.fchmod(fd, 0o600)
                pending.write(_content(identifier))
        if not identifier or (delete and not delete()):
            _warn(harness, True)
            return
        if delete:
            path.unlink(missing_ok=True)
        _warn(harness, False)
    except OSError, ValueError:
        with contextlib.suppress(OSError):
            _warn(harness, True)
    finally:
        if record:
            record.close()


def sweep(named, database):
    """Delete each recorded talk that no run holds and no chat of this database names.

    ``named()`` reads the IDs that chats name now. An error at one record comes after the others.
    """
    kept = named()
    failure = None
    for path in chai_home().glob("*.pending"):
        match = RECORD.fullmatch(path.name)
        if not match or match[2] in kept:
            continue
        harness, identifier = match.groups()
        contents = _content(identifier), _content(identifier, database)
        try:
            found = path.lstat()
            # A failed deletion moves the record's time ahead to the next attempt.
            if not stat.S_ISREG(found.st_mode) or 0 < found.st_mtime - time.time() <= RETRY:
                continue
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as record:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                if (
                    record.read() not in contents
                    or not os.path.samestat(os.fstat(fd), path.lstat())
                    # A run that ended since the first look may have given its talk to a chat.
                    or identifier in named()
                ):
                    continue
                later = time.time() + RETRY
                os.utime(path, (later, later))
                deleted = _delete(harness, identifier)
                if deleted:
                    path.unlink()
                _warn(harness, not deleted)
        except FileNotFoundError, BlockingIOError:
            continue
        except OSError as error:
            failure = error
    if failure:
        raise failure


def _delete(harness, identifier):
    """Whether the harness no longer has this talk."""
    try:
        return service(harness).forget(identifier)
    except OSError, ValueError:
        return False
