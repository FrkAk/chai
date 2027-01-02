"""No-follow access to one Antigravity conversation."""

import contextlib
import os
import re
import shutil
from pathlib import Path

from ...process import execute
from . import read_file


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


def clean(identifier, executable, variables, folder):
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
    if result is None:
        return False
    # The person can delete a saved talk in Antigravity first.
    return result[0] == 0 or f'conversation "{identifier}" not found' in result[2]
