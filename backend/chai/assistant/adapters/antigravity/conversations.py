"""Private cleanup records and no-follow access to one Antigravity conversation."""

import contextlib
import fcntl
import os
import re
import shutil
import stat
from pathlib import Path

from ....home import chai_home
from ...process import execute
from . import read_file

ID = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}")


@contextlib.contextmanager
def _directory(*parts):
    """Anchor every component at its already opened parent."""
    with contextlib.ExitStack() as stack:
        parent = None
        for part in (Path.home(), ".gemini", "antigravity-cli", "brain", *parts):
            parent = os.open(part, os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
            stack.callback(os.close, parent)
        yield parent


def existing():
    """Only a name absent before launch can belong to the new turn."""
    try:
        with _directory() as brain:
            return set(os.listdir(brain))
    except FileNotFoundError:
        return set()


def sources(identifier, index):
    """Only the final Sources section of an observed search is evidence."""
    with _directory(identifier, ".system_generated", "steps", str(index)) as step:
        data = read_file("output.txt", step).decode()
    _, marker, text = ("\n" + data).rpartition("\nSources:\n")
    if not marker:
        raise ValueError
    return set(
        re.findall(
            r"(?<![^\s(\[])https://vertexaisearch\.cloud\.google\.com/grounding-api-redirect/[A-Za-z0-9_-]{1,2048}={0,2}(?=$|[\s)\]])",
            text,
        )
    )


def remember(identifier):
    """A locked private file survives a killed helper without making live runs retryable."""
    path = chai_home() / f"antigravity-{identifier}.pending"
    file = path.open("xb")
    try:
        os.fchmod(file.fileno(), 0o600)
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        file.write(identifier.encode())
        file.flush()
    except OSError:
        file.close()
        raise
    return file


def _clean(identifier, executable, variables, folder):
    """Remove only this conversation's brain child even when the CLI fails."""
    with contextlib.suppress(FileNotFoundError), _directory(identifier):
        pass
    try:
        result = execute(
            [executable, "conversations", "clean", "--yes", identifier],
            variables,
            folder,
            "",
            1,
            limit=65536,
        )
    finally:
        with contextlib.suppress(FileNotFoundError), _directory() as brain:
            shutil.rmtree(identifier, dir_fd=brain)
    return result is not None and result[0] == 0


def cleanup(identifier, record, executable, variables, folder):
    """Finish the current run first, then retry at most one abandoned record."""
    try:
        path = chai_home() / f"antigravity-{identifier}.pending"
        if identifier and record is None:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
            with os.fdopen(fd, "wb") as pending:
                os.fchmod(fd, 0o600)
                pending.write(identifier.encode())
        if not identifier or not _clean(identifier, executable, variables, folder):
            (path.parent / "antigravity-warning").touch(mode=0o600)
            return
        path.unlink(missing_ok=True)
        for other in path.parent.glob("antigravity-*.pending"):
            old = other.stem.removeprefix("antigravity-")
            if not ID.fullmatch(old):
                continue
            with contextlib.suppress(FileNotFoundError, BlockingIOError):
                fd = os.open(other, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                with os.fdopen(fd, "rb") as pending:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    if (
                        stat.S_ISREG(os.fstat(fd).st_mode)
                        and pending.read(37) == old.encode()
                        and os.path.samestat(os.fstat(fd), other.lstat())
                    ):
                        if _clean(old, executable, variables, folder):
                            other.unlink()
                        else:
                            (path.parent / "antigravity-warning").touch(mode=0o600)
                        break
        if not any(path.parent.glob("antigravity-*.pending")):
            (path.parent / "antigravity-warning").unlink(missing_ok=True)
    except OSError, ValueError:
        with contextlib.suppress(OSError):
            (chai_home() / "antigravity-warning").touch(mode=0o600)
    finally:
        if record:
            record.close()
