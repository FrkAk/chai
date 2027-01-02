"""What the system says of other processes: /proc on Linux, ps elsewhere.

If ps fails, so does the test. It never takes that for a process that has ended.
"""

import subprocess
import sys
import time
from pathlib import Path

from chai.assistant import process

LINUX = sys.platform == "linux"


def _ps(*options):
    """The output of ps, one line for each process."""
    command = ["/bin/ps", "-ww", *options]
    return subprocess.run(command, stdout=subprocess.PIPE, check=True, timeout=10).stdout


def _stat(pid):
    """State and parent of a process on Linux, or nothing if it is gone or being reaped."""
    try:
        return Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[:2]
    except FileNotFoundError, ProcessLookupError:
        return None


def running(pid):
    """Whether the process exists and has not ended."""
    if LINUX:
        stat = _stat(pid)
        return stat is not None and stat[0] != "Z"
    states = dict(map(bytes.split, _ps("-A", "-o", "pid=", "-o", "stat=").splitlines()))
    return not states.get(str(pid).encode(), b"Z").startswith(b"Z")


def children(pid, command=""):
    """The child processes of ``pid`` that have ``command`` in their command line."""
    if LINUX:
        every = [int(path.name) for path in Path("/proc").glob("[0-9]*")]
        found = [child for child in every if (stat := _stat(child)) and stat[1] == str(pid)]
        return [
            child
            for child in found
            if not command or command.encode() in Path(f"/proc/{child}/cmdline").read_bytes()
        ]
    lines = _ps("-A", "-o", "pid=", "-o", "ppid=", "-o", "command=").splitlines()
    rows = [line.split(None, 2) for line in lines]
    return [int(row[0]) for row in rows if int(row[1]) == pid and command.encode() in row[-1]]


def started_with(pid):
    """The command line and the environment of a process, as any program of its user sees them."""
    if LINUX:
        seen = b"".join(Path(f"/proc/{pid}/{name}").read_bytes() for name in ("cmdline", "environ"))
    else:
        seen = _ps("-E", "-p", str(pid), "-o", "command=")
    assert b"PATH=" in seen, "the system does not show the environment"
    return seen


def clock_starts(monkeypatch, ready):
    """Start the time limit of a CLI only once ``ready()`` is true, or the CLI has ended.

    Otherwise a slow computer could stop the CLI before it has done what the test is about.
    Until then it gets no input.
    """

    class Popen(subprocess.Popen):
        """A program whose start takes as long as it needs."""

        def __init__(self, *args, **options):
            """Return once the program is ready."""
            super().__init__(*args, **options)
            deadline = time.monotonic() + 30
            while not ready() and self.poll() is None:
                assert time.monotonic() < deadline, "the CLI did not start"
                time.sleep(0.02)

    monkeypatch.setattr(process, "Popen", Popen)


def given(environment):
    """The variables a program got from chai, without the one a Mac adds to every program."""
    if sys.platform == "darwin":
        return {k: v for k, v in environment.items() if k != "__CF_USER_TEXT_ENCODING"}
    return environment
