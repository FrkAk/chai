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

    ``used`` holds the tokens that the harness reported for the whole talk so far.
    ``tell`` gets this object when the ID is known and when the tokens change.
    """

    def __init__(self, id=None, used=None, tell=lambda talk: None):
        """Accept only a complete ID."""
        if id is not None and not ID.fullmatch(id):
            raise ValueError("A talk needs its complete ID.")
        self.id, self.used, self.tell = id, used, tell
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
            self.record = remember(harness, identifier, new=not self.continues)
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


def _path(harness, identifier):
    """Where the record of one talk lies."""
    return chai_home() / f"{harness}-{identifier}.pending"


def _waiting(path):
    """A failed deletion moves the record's time ahead to the next attempt."""
    try:
        return 0 < path.lstat().st_mtime - time.time() <= RETRY
    except FileNotFoundError:
        return False


def _warn(harness, failed):
    """Keep the notice in Settings until nothing of this harness is left to delete."""
    folder = chai_home()
    if failed:
        (folder / f"{harness}-warning").touch(mode=0o600)
    elif not any(_waiting(path) for path in folder.glob(f"{harness}-*.pending")):
        (folder / f"{harness}-warning").unlink(missing_ok=True)


def remember(harness, identifier, *, new=True):
    """A locked private file survives a killed helper and keeps the clean-up off a live run."""
    file = _path(harness, identifier).open("xb" if new else "ab")
    try:
        os.fchmod(file.fileno(), 0o600)
        # The run before may still be stopping.
        fcntl.flock(file, fcntl.LOCK_EX)
        if not file.tell():
            file.write(identifier.encode())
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
                pending.write(identifier.encode())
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


def sweep(named):
    """Delete each recorded talk that no run holds and no chat names.

    ``named()`` reads the IDs that chats name now.
    """
    kept = named()
    for path in chai_home().glob("*.pending"):
        match = RECORD.fullmatch(path.name)
        if not match or match[2] in kept or path.is_symlink():
            continue
        harness, identifier = match.groups()
        with contextlib.suppress(FileNotFoundError, BlockingIOError):
            if _waiting(path):
                continue
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as record:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                if (
                    not stat.S_ISREG(os.fstat(fd).st_mode)
                    or record.read(37) != identifier.encode()
                    or not os.path.samestat(os.fstat(fd), path.lstat())
                    # A run that ended since the first look may have given its talk to a chat.
                    or identifier in named()
                ):
                    continue
                deleted = _delete(harness, identifier)
                if deleted:
                    path.unlink()
                else:
                    later = time.time() + RETRY
                    os.utime(path, (later, later))
                _warn(harness, not deleted)


def _delete(harness, identifier):
    """Whether the harness no longer has this talk."""
    try:
        return service(harness).forget(identifier)
    except OSError, ValueError:
        return False
