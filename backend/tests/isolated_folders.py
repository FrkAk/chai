"""Temporary folders for tests that run Chai outside Git."""

import tempfile
from pathlib import Path

from chai.assistant.harness import inside_git


def temporary_directory(prefix):
    """Create a disposable directory outside Git, even when /tmp contains .git."""
    for candidate in (tempfile.gettempdir(), "/var/tmp", "/tmp", "/dev/shm"):
        root = Path(candidate).resolve()
        if not inside_git(root):
            try:
                return tempfile.TemporaryDirectory(dir=root, prefix=prefix)
            except OSError:
                continue
    raise OSError("Chai tests need a writable temporary folder outside Git.")
