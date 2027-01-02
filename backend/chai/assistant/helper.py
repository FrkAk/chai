"""Start chai's own child processes for job checks and runs the person starts.

While the owner lets the chosen CLI check jobs, the service keeps one ``chai match --watch``
as a child, which works over the REST API like any other. The child's stdin is the only
channel. Its first line holds the address and the token, which never stand in arguments or
the environment; each further byte means "look now"; and its end, also when the service is
killed, makes the child stop its CLI and itself.
"""

import asyncio
import contextlib
import fcntl
import hashlib
import json
import logging
import os
import secrets
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime, timedelta

from ..access import GENERATION, HELPER
from ..ai_runs import Usage, count
from ..common import new_id, now
from ..home import chai_home, run_folder
from ..jobs.judging import BUSY, CHECK_FOLDERS
from ..jobs.judging.settings import helper_stopped, helper_task
from .browser import BROWSER_SETTINGS
from .detection import environment

LOG = logging.getLogger(__name__)
COMMAND = "import sys; from chai.cli import main; sys.exit(main())"
# The programs of one permitted AI run each, by the name of their lock and run folder.
RUNS = {
    "web": "from chai.cli.web import main; main()",
    "answer": "from chai.cli.answer import main; main()",
    "cv": "from chai.cli.cv import main; main()",
    "write": "from chai.cli.write import main; main()",
    "propose": "from chai.cli.propose import main; main()",
}
# Where the child reaches the service, by the address it listens on.
LOOPBACK = {"127.0.0.1": "127.0.0.1", "0.0.0.0": "127.0.0.1", "::1": "[::1]", "::": "[::1]"}
# Seconds between two looks at the settings and the jobs, for a child to stop, and until
# one that asks for nothing counts as hung.
POLL, GRACE, SILENCE = 2, 4, 600
# Seconds after the first crash, doubled by each further one; the last ends the tries.
PAUSE, CRASHES = 5, 5


@contextlib.contextmanager
def reserving(helper):
    """Own the ID before its row can commit and until its task takes over."""
    run_id = new_id()
    if helper:
        helper.starting.add(run_id)
    try:
        yield run_id
    finally:
        if helper:
            helper.starting.remove(run_id)


def owned_runs(helper):
    """Copy starts first so a handoff between reads cannot lose a run."""
    if not helper:
        return set()
    owned = helper.starting.copy()
    for active in (helper.writing, helper.proposing):
        if active:
            owned.add(active[0])
    return owned


@contextlib.asynccontextmanager
async def run_child(provider, data, name="cv"):
    """Start one of RUNS without a chai token or workspace address."""
    env = environment(provider, answer=name == "answer") | {"CHAI_HOME": str(chai_home())}
    if name == "write":
        env.update({k: os.environ[k] for k in BROWSER_SETTINGS if k in os.environ})
    child = await asyncio.create_subprocess_exec(
        sys.executable,
        "-P",
        "-c",
        RUNS[name],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        env=env,
        limit=8 << 20,
    )

    try:
        child.stdin.write(data + b"\n")
        yield child
    finally:
        child.stdin.close()
        # Shutdown can cancel a web search already stopping after a withdrawal.
        cleanup = asyncio.create_task(_reap_child(child))
        try:
            await asyncio.shield(cleanup)
        except asyncio.CancelledError:
            await cleanup
            raise


async def _reap_child(child):
    """Allow pipe closure to stop the supervisor and clean the run folder before killing."""
    try:
        await asyncio.wait_for(child.wait(), timeout=2)
    except TimeoutError:
        with contextlib.suppress(ProcessLookupError):
            child.kill()
        await child.wait()


def clean_runs():
    """Remove a previous run only if no other service or matching command owns it."""
    home = chai_home(create=False)
    locks = {name: name for name in RUNS} | dict.fromkeys(CHECK_FOLDERS, "match")
    for name, owner in locks.items():
        if not (home / "runs" / name).exists():
            continue
        try:
            with (home / f"{owner}.lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with run_folder(name):
                    if name == "cv":
                        LOG.info("Reading your CV was interrupted. Start the read again.")
        except BlockingIOError:
            continue
        except OSError:
            LOG.warning("Could not remove the previous %s files.", name)


def _expiry():
    """When a token made or renewed now ends: a computer may sleep between two renewals."""
    return (datetime.now(UTC) + timedelta(days=1)).isoformat(timespec="microseconds")


class Helper:
    """Starts, wakes and stops the child from one thread.

    ``process`` is the running child. ``state`` is what the owner reads while no one asks
    for jobs: ``starting``, ``helper_failed`` or ``helper_busy``. ``running`` holds the runs
    the person started, by purpose, while the AI program works on them.
    """

    def __init__(self, workspace):
        self.workspace = workspace
        self.starting = set()
        self.writing = self.proposing = None
        self.reading = False
        self.running = {}
        self.answers = {}
        self.stopping, self.wake = threading.Event(), threading.Event()
        self.thread = self.url = self.process = self.task = None
        self.state, self.crashes, self.start_at = "starting", [], 0
        self.heard_at = self.renew_at = self.polled_at = 0
        # Starts that failed in a row since a child asked for a job, and the owner's
        # cancelled handouts that this child knows of.
        self.failures = self.cancelled = 0

    def start(self, host, port):
        """Begin to watch, now that the service listens on ``host`` and ``port``."""
        if host not in LOOPBACK:
            LOG.warning("Chai checks no jobs by itself: it listens on %s only.", host)
            self.workspace.helper = None
            return
        self.url = f"http://{LOOPBACK[host]}:{port}"
        self.thread = threading.Thread(target=self._watch, name="chai-helper", daemon=True)
        self.thread.start()

    def stop(self):
        """Tell the child to stop; ``join`` waits until it did."""
        self.stopping.set()
        self.wake.set()

    def join(self):
        """Wait until the child and its token are gone."""
        if self.thread:
            self.thread.join(GRACE + 1)

    def begin(self, run):
        """Note that the AI program gets its text now and is at work on ``run``, an ``AiRun``."""
        run.since = now()
        self.running[run.purpose] = run

    def end(self, purpose, usage=None):
        """Count the run of ``purpose`` once, with the ``usage`` that the child reported.

        Nothing happens if it never began or has already ended. A count that cannot be stored
        is lost, so that it costs nobody the answer.
        """
        run = self.running.pop(purpose, None)
        if run is None:
            return
        try:
            with self.workspace.db.transaction() as conn:
                count(conn, purpose, run.program, Usage(**usage) if usage else None)
        except sqlite3.Error:
            LOG.exception("Chai could not count an AI run.")

    def retry(self):
        """Forget earlier crashes and look for jobs now."""
        self._reset()
        self.task = None
        self.wake.set()

    def asked(self):
        """Note that the child asked for a job."""
        self.heard_at, self.failures = time.monotonic(), 0

    def _reset(self):
        """Forget the failures."""
        self.state, self.crashes, self.start_at, self.failures = "starting", [], 0, 0

    def _watch(self):
        """Follow the owner's settings and the jobs until the service stops."""
        try:
            while not self.stopping.is_set():
                try:
                    self._step(helper_task(self.workspace))
                except OSError, sqlite3.Error:
                    LOG.exception("The helper could not be started or looked after.")
                    if self.process is None:
                        self._crashed()
                self.wake.wait(POLL)
                self.wake.clear()
        finally:
            self._end()

    def _step(self, task):
        """Bring the child in line with ``task``, the work the owner allows now."""
        changed, self.task = task != self.task, task
        if task is None:
            self._end()
            self._reset()
            return
        wall = time.time()
        if self.polled_at and wall - self.polled_at > 60:
            # Neither process could poll while asleep. The child may already have
            # been refused its day-long token, last issued an hour before renew_at.
            self.heard_at, self.start_at = time.monotonic(), 0
            changed = True
            if self.process and (
                self.process.poll() is not None or wall >= self.renew_at + 23 * 3600
            ):
                self._end()
        self.polled_at = wall
        if self.process and task[0] > self.cancelled:
            self._end()  # the owner ended what it works on
        if self.process is None:
            if self.state != "helper_failed" and time.monotonic() >= self.start_at:
                self.cancelled = task[0]
                self._begin()
        elif (code := self.process.poll()) is not None:
            self._end()
            if code == BUSY:
                self.state, self.start_at = "helper_busy", time.monotonic() + 300
            else:
                self._crashed()
        elif time.monotonic() - self.heard_at > SILENCE:
            LOG.warning("The helper asked for no job in %s seconds.", SILENCE)
            self._end()
            self._crashed()
        else:
            if changed:
                self._tell(b"\n")
            if wall >= self.renew_at:
                self.renew_at = wall + 3600
                self.workspace.db.execute(
                    "UPDATE api_tokens SET expires_at=? WHERE id=?", (_expiry(), HELPER)
                )

    def _begin(self):
        """Start the child with a new token, which replaces the one before."""
        token = "chai_" + secrets.token_urlsafe(32)
        self.workspace.db.execute(
            "INSERT OR REPLACE INTO api_tokens(id,name,kind,scope,token_hash,created_at,"
            f"expires_at,generation) VALUES(?,'chai','agent','matching',?,?,?,{GENERATION})",
            (HELPER, hashlib.sha256(token.encode()).hexdigest(), now(), _expiry()),
        )
        try:
            process = subprocess.Popen(
                [sys.executable, "-P", "-c", COMMAND, "match", "--watch", "--helper"],
                bufsize=0,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                # A Ctrl+C in the terminal of the service must not look like a crash.
                start_new_session=True,
            )
        except OSError:
            helper_stopped(self.workspace)
            raise
        self.heard_at, self.renew_at = time.monotonic(), time.time() + 3600
        self.process = process
        threading.Thread(target=self._log, args=(process.stdout,), daemon=True).start()
        self._tell(json.dumps({"url": self.url, "token": token}).encode() + b"\n")

    def _log(self, output):
        """Copy the child's lines, which hold counts and reasons only, to the service's log."""
        with output:
            for line in output:
                LOG.info("%s", line.decode(errors="replace").rstrip())
        self.wake.set()

    def _tell(self, line):
        """Write to the child; a dead one is noticed at the next step."""
        with contextlib.suppress(BrokenPipeError):
            self.process.stdin.write(line)

    def _end(self):
        """Stop the child, if any, and end its token and what it was reading."""
        if self.process is None:
            return
        self.process.stdin.close()
        try:
            self.process.wait(GRACE)
        except subprocess.TimeoutExpired:
            self.process.kill()  # its CLI then ends too (process.py)
            self.process.wait()
        self.process = None
        helper_stopped(self.workspace)

    def _crashed(self):
        """Wait longer after each crash; stop trying when they do not end, or when no
        child gets as far as asking for a job."""
        moment = time.monotonic()
        self.crashes = [at for at in self.crashes if moment - at < 900] + [moment]
        self.start_at = moment + PAUSE * 2 ** (len(self.crashes) - 1)
        self.failures += 1
        self.state = "starting"
        if max(len(self.crashes), self.failures) >= CRASHES:
            self.state = "helper_failed"
            LOG.warning("The helper stopped %s times, so chai checks no jobs now.", CRASHES)
