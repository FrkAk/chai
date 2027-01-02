"""``chai match``: check the waiting jobs with the owner's chosen harness.

The service decides what may leave this machine: ``POST /matching/next`` hands out one
job, or the reason to wait. Each job gets one CLI run without tools (``harness.run``), whose
answer the service checks and stores as the job's verdict. An unusable answer is reported by
code and leaves the job without a new opinion. Several agents read at the same time, each in a
thread with its own job and run folder. Only the first thread talks to the service and checks
the sign-in, one job after the other.
Output holds counts, reasons and the codes of refused answers, never the text of a job, of
Preferences or of a CLI.
"""

import argparse
import contextlib
import fcntl
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
import traceback
from collections import Counter, deque
from concurrent import futures
from dataclasses import dataclass
from pathlib import Path
from typing import get_args

from pydantic import RootModel

from ..assistant import detection, harness
from ..assistant.detection import NAMES, SIGN_IN
from ..assistant.process import Interrupt, current
from ..home import chai_home, run_folder
from ..jobs.judging import (
    BUSY,
    CHECK_FOLDERS,
    CHECK_SECONDS,
    MAX_AD_AGE_DAYS,
    OUTDATED,
    Refusal,
)
from ..web.responses import BatchResult, MatchingInput, MatchingPaused, MatchingReported
from .client import UNAUTHORIZED, UNREACHABLE, USAGE, Client, Failure, local_time
from .match_prompt import build
from .runner import follow

SCHEMA = Path(__file__).with_name("match.schema.json")
# Seconds between two questions to the service, and at most until a notification.
POLL = 60
NOTIFY_WITHIN = 600
# Seconds without a call after the harness refused several at once, doubled by each further
# refusal before an agent alone has an answer, and how long one agent then works alone. An
# hour, like the wait for a plan that is used up, so that a harness which takes only one is
# asked for more once an hour.
REST, ALONE = 30, 3600
REFUSED = frozenset(get_args(Refusal))
# Codes of a job or of Preferences that changed during the run: the answer is dropped, and
# the service hands the job out again if it still waits. The first two can refuse a whole call.
CHANGED = (
    "person_changed",
    "search_not_described",
    "conflict",
    "job_not_new",
    "job_kept",
    "not_found",
    # Somebody judged the job or the owner ended the check since, or the answer is sent
    # again and it is unknown whose verdict the job has.
    "not_handed_out",
)
# Why the service holds the next jobs back while the CLI itself can work.
LATER = ("daily_limit", "quota_reserved", "settling")
# A run that read the job, even when the answer is unusable.
ANSWERED = ("success", "schema_rejected", "tool_violation")
ANSWER_FIELDS = ("points", "rules_out", "highlights", "check", "ad", "score", "verdict", "reason")


class Next(RootModel[MatchingInput | MatchingPaused]):
    """The answer of ``POST /matching/next``: one job, or why to wait."""


@dataclass(frozen=True)
class Checked:
    """The ``verdict`` stored for a job, None when none was.

    ``refusal`` says why the CLI's own answer was not stored as it was: the run's outcome or
    the service's code.
    """

    verdict: str | None
    refusal: str | None


@dataclass
class Check:
    """One job at the agent with this folder. ``shared`` once another works at the same time."""

    task: MatchingInput
    agent: str
    permission: str
    login: harness.Result
    asked: float
    shared: bool = False


@dataclass
class Delivery:
    """What the service does not have yet: the state of the CLI, after the answer if any."""

    report: dict
    answer: tuple[MatchingInput, harness.Result] | None = None


def add_parser(subparsers):
    """Add ``chai match`` and its options."""
    parser = subparsers.add_parser(
        "match",
        help="check new jobs against what you look for with Claude Code, Codex or Antigravity",
        description="Check waiting jobs with the CLI chosen in Settings › AI and your "
        f"subscription. Up to {len(CHECK_FOLDERS)} agents work at the same time, and each reads "
        "one job. Each check sends the ad, What I look for and I rule out "
        "as you wrote them, the languages you speak, up to eight earlier decisions and, once "
        "you allow it, facts from your profile without your name, contacts, employers and "
        "schools to Anthropic, OpenAI or Google. "
        f"Chai skips ads over {MAX_AD_AGE_DAYS} days old. For undated ads, "
        "chai counts from the day it first saw them. "
        "Chai stops at your daily limit unless you let checks go on or ask for a job check. "
        "Chai applies to no jobs. "
        "Settings › AI creates the start command with the token it needs.",
    )
    parser.add_argument(
        "--watch", action="store_true", help="keep running and check new jobs as chai finds them"
    )
    parser.add_argument(
        "--notify",
        action="store_true",
        help="with --watch, show a desktop notification when new jobs fit",
    )
    # How the service starts its own runner (assistant/helper.py).
    parser.add_argument("--helper", action="store_true", help=argparse.SUPPRESS)
    return parser


def run(args) -> int:
    """Check jobs until none waits or, with ``--watch``, until stopped."""
    if args.notify and not args.watch:
        raise Failure("--notify works only together with --watch.", USAGE)
    pipe, link = None, {}
    if args.helper:
        sys.excepthook = _place
        pipe = open(0, "rb", buffering=0, closefd=False)  # noqa: SIM115 - read to the end
        link = json.loads(pipe.readline())
    with only_runner(), Client(**link) as client:
        runner = Runner(client, args.watch, args.notify)
        if pipe:
            runner.wake = threading.Event()
            threading.Thread(target=follow, args=(pipe, runner.wake), daemon=True).start()
        try:
            return runner.work()
        finally:
            runner.stop()
            runner.summarize()


def _place(kind, error, trace):
    """Print where an unexpected error arose; its message could hold the text of a job."""
    print(kind.__name__, *traceback.format_tb(trace), sep="\n", file=sys.stderr)


@contextlib.contextmanager
def only_runner():
    """Hold ``match.lock`` in chai's folder, or refuse a second runner.

    SIGTERM and SIGHUP stop the runner like Ctrl+C, so it stops its CLI.
    """
    try:
        folder = chai_home()
        if any((path / ".git").exists() for path in (folder, *folder.parents)):
            raise ValueError(f"{folder} is inside a Git work tree. Set CHAI_HOME outside it.")
        lock = (folder / "match.lock").open("a")
    except (ValueError, OSError) as error:
        raise Failure(str(error), USAGE) from None
    with lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Failure(
                "Chai or another chai match already checks jobs on this computer.", BUSY
            ) from None
        # A closed terminal sends SIGHUP, which nohup leaves ignored.
        previous = {
            number: signal.signal(number, signal.default_int_handler)
            for number in (signal.SIGTERM, signal.SIGHUP)
            if signal.getsignal(number) != signal.SIG_IGN
        }
        try:
            yield
        finally:
            for number, handler in previous.items():
                signal.signal(number, handler)


class Runner:
    """The loop of one ``chai match``: what it checked, said and has yet to send or announce."""

    def __init__(self, client, watch, notify):
        self.client, self.watch, self.notify = client, watch, notify
        self.counts = Counter()
        self.refused = Counter()
        self.summarized = 0
        self.said = None
        self.fits, self.fits_since = set(), 0.0  # the new jobs to announce
        self.outbox = deque()
        self.agents = {folder: Interrupt() for folder in CHECK_FOLDERS}
        self.busy = {}  # the Check of each run that is not over
        self.pool = futures.ThreadPoolExecutor(len(CHECK_FOLDERS))
        self.steady = False  # whether the CLI has answered since the last wait
        self.alone_until = self.rest_until = 0.0
        self.rest = REST
        self.cli = None  # the owner's choice, as the service last named it
        self.permission = None
        self.wake = None  # the service's sign to ask again, for its own runner
        self.login = None  # its last checked sign-in
        self.login_failed = False
        self.refusals = 0
        self.notify_failed = False

    def work(self) -> int:
        """Check job after job; return the exit status once the service says to wait."""
        if self.notify and shutil.which("notify-send") is None:
            print("notify-send is not installed, so chai shows no notifications.", flush=True)
            self.notify = False
        while True:
            try:
                wait = self._step()
            except Failure as failure:
                if failure.status == UNAUTHORIZED:
                    if self.wake:
                        raise Failure("Chai ended the token of its helper.", UNAUTHORIZED) from None
                    raise _token_failure(failure) from None
                if failure.code == "restoring":
                    failure = Failure("Chai is being restored, so it checks no jobs now.")
                elif failure.status == UNREACHABLE:
                    failure = Failure(
                        f"{failure} Start it with: uv run chai dashboard", UNREACHABLE
                    )
                if not self.watch or failure.status == USAGE:
                    raise failure from None
                self._say(f"{failure} (chai match keeps trying every minute)")
            else:
                if wait is None:
                    continue
                if not self.watch:
                    return 0 if wait in ("nothing_waiting", *LATER) else 1
            if self.fits:
                self._announce()
            if self.wake:
                self.wake.wait(POLL)
                self.wake.clear()
            else:
                time.sleep(POLL)
            self.login_failed = False

    def _step(self):
        """Run one job, or say why none is handed out and return that reason."""
        self._deliver()
        if self.fits and time.monotonic() - self.fits_since >= NOTIFY_WITHIN:
            self._announce()
        if len(self.busy) >= self._places():
            self._collect()
            return None
        if (left := self.rest_until - time.monotonic()) > 0:
            time.sleep(left)
            return None
        answer = self._ask_next()
        if isinstance(answer, MatchingInput):  # Never take a job before checking the login.
            raise Failure(OUTDATED, USAGE)
        if answer.wait == "check_cli":
            # Before a job is handed out, so nothing delays its run and none is counted in vain.
            if not self._check_cli(answer):
                return None
            at_work = {check.agent for check in self.busy.values()}
            agent = next(name for name in self.agents if name not in at_work)
            with contextlib.ExitStack() as cleanup:
                try:
                    folder = cleanup.enter_context(run_folder(agent))
                except OSError as error:
                    self._say(
                        f"Chai cannot make its run folder in {chai_home()}: {error.strerror}."
                    )
                    self._keep_report("failed")
                    return None
                asked = time.time()
                permission = answer.permission
                answer = self._ask_next(ready=permission)
                if isinstance(answer, MatchingInput):
                    if self._stands(answer, permission):
                        check = Check(answer, agent, permission, self.login, asked)
                        self._start(check, folder, cleanup.pop_all())
                    elif self.permission == permission:  # else the handout has ended with it
                        self._keep_report("unsent", answer)
                    return None
            if answer.wait == "check_cli":  # the owner changed the permission
                return None
        if self.busy:  # what the service says of the rest can change with each of them
            self._collect()
            return None
        self.steady = False
        # A sign-in can look valid and still be refused, so one refusal is believed until
        # the next poll.
        if answer.wait == "pending_login" and not self.login_failed:
            self.login = harness.preflight(self.cli)
            if self.login.outcome == "success":
                self._keep_report("ready")
                return None
        self.summarize()
        self.counts.clear()
        self.refused.clear()
        self.summarized = 0
        self._say(_wait_line(answer, self.watch, self.login))
        return answer.wait

    def _places(self):
        """How many agents may work now.

        After a wait the first one works alone until it has an answer: if the sign-in has to be
        renewed, one program does it and not three at once.
        """
        return len(CHECK_FOLDERS) if self.steady and time.monotonic() >= self.alone_until else 1

    def _ask_next(self, ready=None):
        """Ask for work, echoing the permission ID only after checking its login."""
        answer = self.client.post("/matching/next", Next, {"ready": ready}).root
        if not isinstance(answer, MatchingInput):
            self.permission = answer.permission
        if answer.harness != self.cli:
            self.cli, self.login, self.alone_until = answer.harness, None, 0.0
        return answer

    def _stands(self, task, permission):
        """Whether the CLI may still read all of ``task``, whose reply may have come late."""
        # No UUID4 grant is all zeros. Recheck permission without taking another job.
        now = self._ask_next(ready="0" * 32)
        # What the service says of the other jobs while it lets this CLI read.
        allowed = now.wait in ("check_cli", "retry_later", *LATER)
        return (
            allowed
            and now.harness == task.harness
            and now.permission == permission
            and now.person_version == task.person_version
        )

    def _check_cli(self, answer):
        """Whether the chosen CLI can take a job; what keeps it from one is kept for delivery."""
        self.login = harness.preflight(
            self.cli, permission=answer.permission, account_digest=answer.account_digest
        )
        if self.login.outcome == "account_changed":
            self._keep_report("account_changed")
            return False
        self.login_failed = self.login.outcome == "pending_login"
        if self.login.outcome == "success":
            return True
        if detection.find_cli(self.cli) is None:
            self._keep_report("cli_missing")
        elif self.login_failed:
            self._keep_report("pending_login")
        else:
            self._say(self.login.detail)
            self._keep_report("failed")
        return False

    def _start(self, check, folder, cleanup):
        """Let the agent of ``check`` read its job in ``folder``, which ``cleanup`` removes."""
        if not self.said:
            stop = "" if self.wake else " Stop it with Ctrl+C."
            self._say(
                f"{NAMES[check.task.harness]} will check your new jobs, "
                f"up to {len(CHECK_FOLDERS)} at the same time.{stop}"
            )
        check.shared = bool(self.busy)
        for other in self.busy.values():
            other.shared = True
        run = self.pool.submit(_read, check, folder, cleanup, self.agents[check.agent])
        self.busy[run] = check

    def _collect(self):
        """Note what the next agents to finish have, or wait until the service is asked again."""
        done, _ = futures.wait(self.busy, POLL, futures.FIRST_COMPLETED)
        for run in done:
            check = self.busy.pop(run)
            self._note(check, run.result())

    def stop(self):
        """End what the agents run, and wait until they have cleaned up."""
        for interrupt in self.agents.values():
            interrupt.send()
        self.pool.shutdown()

    def _note(self, check, run):
        """Keep the answer of a ``check`` and the state of its CLI for delivery."""
        task, name = check.task, NAMES[check.task.harness]
        if run is None:
            print("The computer slept before a job was checked. Chai tries it later.", flush=True)
            return
        crowded = check.shared and run.too_many
        state, ending = run.outcome, None
        if state in ANSWERED:
            state = "ready" if crowded else run.hold or "ready"
        elif crowded:
            state = "unsent"  # the job goes back and the plan is not used up
        elif state == "update_required":
            self._say(run.detail)
            state = "failed"
        elif state == "timeout":
            state, ending = "failed", "gave no answer in time"
        elif state == "failed" and run.exit_code is None:
            ending = "could not be started"
        elif state == "failed":
            ending = f"failed with exit code {run.exit_code}"
        if crowded:
            self._go_alone(name)
        elif state == "ready":
            self.steady = True
            if not check.shared:
                self.rest = REST
        # Refusals of agents that worked at the same time are one.
        again = state == "pending_login" and not self.login_failed
        self.login_failed = state == "pending_login"
        self.refusals = self.refusals + again if self.login_failed else 0
        if self.refusals > 1:  # a sign-in that only looks valid: the service's own wait applies
            state, ending = "failed", "did not accept its sign-in"
        if ending:
            line = f"{name} {ending}."
            if self.refusals > 1:
                line += f" If this keeps happening, sign in again: {SIGN_IN[task.harness]}"
            print(line, flush=True)
        self._keep_report(state, task, check.permission, run)

    def _go_alone(self, name):
        """Rest, longer with each refusal, and then let one agent work for a while."""
        self._say(f"{name} does not take so many checks at once. One agent goes on alone.")
        moment = time.monotonic()
        self.rest_until, self.alone_until = moment + self.rest, moment + ALONE
        self.rest *= 2

    def _keep_report(self, state, task=None, permission=None, run=None):
        """Keep the state of the CLI for the next delivery, with the job and the model it was
        run for, the tokens it used and its answer."""
        answer = (task, run) if run and run.outcome in ANSWERED else None
        report = {
            "harness": task.harness if task else self.cli,
            "state": state,
            "job_id": task.job.id if task else None,
            "handout": task.handout if task else None,
            "permission": permission or self.permission,
            "usage": run and run.usage,
            "model": task.model if task else None,
        }
        self.outbox.append(Delivery(report, answer))

    def _deliver(self):
        """Send each answer, then the state of its CLI; keep what does not reach the service."""
        while self.outbox:
            first = self.outbox[0]
            try:
                if first.answer:
                    task, run = first.answer
                    checked = store(self.client, task, run)
                    if checked.verdict is None and checked.refusal in REFUSED:
                        first.report["refusal"] = {
                            "code": checked.refusal,
                            "content_version": task.job.content_version,
                            "person_version": task.person_version,
                        }
                    self._count(task, checked)
                    first.answer = None
                self.client.post("/matching/report", MatchingReported, first.report)
                self.outbox.popleft()
            except Failure as failure:
                if failure.status != UNREACHABLE and failure.code != "restoring":
                    # It would be refused again.
                    if first.answer:
                        first.answer = None
                    else:
                        self.outbox.popleft()
                if failure.code == "validation":  # the running chai does not know this report
                    raise Failure(OUTDATED, USAGE) from None
                raise

    def _count(self, task, checked):
        """Count opinions and refusals separately. Announce only a new job that fits."""
        if checked.verdict is None:
            if checked.refusal not in REFUSED:
                return
            self.refused[checked.refusal] += 1
        else:
            self.counts[checked.verdict] += 1
            if checked.verdict != "fits":
                self.fits.discard(task.job.id)
            elif not task.job.recheck and self.notify:
                if not self.fits:
                    self.fits_since = time.monotonic()
                self.fits.add(task.job.id)
        if (self.counts.total() + self.refused.total()) % 10 == 0:
            self.summarize()

    def _say(self, line):
        """Print a status line unless it is the one said last."""
        if line != self.said:
            print(line, flush=True)
            self.said = line

    def summarize(self):
        """Print the verdicts counted since the last wait, if any are new."""
        total = self.counts.total()
        attempts = total + self.refused.total()
        if attempts == self.summarized:
            return
        self.summarized = attempts
        lines = []
        if total:
            lines.append(
                f"Checked {total} {'job' if total == 1 else 'jobs'}: {self.counts['fits']} fit, "
                f"{self.counts['maybe']} maybe, {self.counts['no_fit']} not relevant."
            )
        if self.refused:
            codes = ", ".join(f"{code} {count}" for code, count in sorted(self.refused.items()))
            lines.append(f"No opinion ({codes}). Open the job to check it again.")
        print(*lines, flush=True)

    def _announce(self):
        """Show on the desktop how many new jobs fit when they were checked: the search can have
        changed since."""
        text = f"{len(self.fits)} new {'job' if len(self.fits) == 1 else 'jobs'}"
        self.fits.clear()
        desktop = ("PATH", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS", "DISPLAY")
        try:
            subprocess.run(
                ["notify-send", f"Chai: {text} fit your search when checked"],
                env={name: os.environ[name] for name in desktop if name in os.environ},
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
                check=True,
            )
        except OSError, subprocess.SubprocessError:
            if not self.notify_failed:
                print("The desktop did not show a notification. Checking goes on.", flush=True)
            self.notify_failed = True


def _read(check: Check, folder: Path, cleanup, interrupt: Interrupt) -> harness.Result | None:
    """What the thread of one agent does. It shares nothing with the other agents."""
    current.interrupt = interrupt
    with cleanup:
        return ask(check.task, check.login, folder, check.asked)


def ask(
    task: MatchingInput, login: harness.Result, folder: Path, asked: float
) -> harness.Result | None:
    """Run the CLI on the job of ``task`` in ``folder``, after its successful ``login``.

    None when more than a minute passed since the service was ``asked`` (``time.time()``),
    as when the computer slept: the limit or the permission may have ended since.
    """
    text = build(task)
    if time.time() - asked > 60:
        return None
    try:
        return harness.run(
            task.harness,
            run_dir=folder,
            login=login,
            prompt=text,
            schema_path=SCHEMA,
            model=task.model,
            effort=task.effort,
            timeout=CHECK_SECONDS,
        )
    except OSError:  # such as a full disk
        return harness.Result("failed")
    except ValueError, RecursionError:  # a number of 5,000 digits, deep nesting
        return harness.Result("schema_rejected")


def store(client, task: MatchingInput, run: harness.Result) -> Checked:
    """Submit one proposal. Only the service can decide which points the ad supports."""
    if run.outcome != "success":
        return Checked(None, run.outcome)
    answer = {name: run.proposal.get(name) for name in ANSWER_FIELDS}
    item = {"job_id": task.job.id, "content_version": task.job.content_version, **answer}
    body = {
        "person_version": task.person_version,
        "model": f"{task.harness} {task.model or 'default'}",
        "items": [item],
    }
    try:
        result = client.post("/jobs/judge", BatchResult, body).items[0]
    except ValueError:  # text or a number that JSON over HTTP cannot carry
        return Checked(None, "validation")
    except Failure as failure:
        if failure.code not in ("validation", *CHANGED[:2]):
            raise
        return Checked(None, failure.code)
    if result.ok:
        return Checked(result.result["verdict"], None)
    if result.error["code"] not in REFUSED.union(CHANGED):
        raise Failure(result.error["message"], code=result.error["code"])
    return Checked(None, result.error["code"])


def _wait_line(answer, watch, login):
    """Why no job is checked now and what the owner can do about it."""
    name, cli = answer.harness, NAMES.get(answer.harness)
    resume = ""
    if answer.resume_at:
        at = local_time(answer.resume_at)
        resume = f"Checking goes on at {at}." if watch else f"Run this command again after {at}."
    match answer.wait:
        case "off":
            return "Automatic checking of new jobs is off. Turn it on in Settings › AI."
        case "not_allowed":
            return "Allow job checks in Settings › AI."
        case "account_changed":
            if name == "antigravity":
                return "Check the Antigravity account and startup settings, then allow checks again in Settings › AI."
            return (
                f"{cli} does not show the sign-in you allowed. "
                "Check it and allow checks again in Settings › AI."
            )
        case "search_not_described":
            return "First write a sentence on What I look for."
        case "codex_warning":
            return (
                "Codex reported a warning. Check your Codex settings, then press Try again "
                "in Settings › AI."
            )
        case "pending_login":
            if login and login.outcome == "update_required":
                return login.detail
            line = f"{cli} needs a sign-in: {SIGN_IN[name]}"
            if login and login.outcome == "pending_login":
                line = login.detail
            return f"{line} (in another terminal). Checking then goes on." if watch else line
        case "cli_missing":
            if detection.find_cli(name):
                return f"{cli} is installed now. {resume}"
            return f"{cli} was not found. {detection.install_hint(name)}"
        case "pending_quota":
            return f"The usage limit of {cli} is reached. {resume}"
        case "quota_reserved":
            return f"Chai leaves the rest of your {cli} plan to you. {resume}"
        case "model_unavailable":
            return "Your account does not have this model. Choose another in Settings › AI."
        case "daily_limit":
            return f"Your limit of job checks started in 24 hours is reached. {resume}"
        case "failed":
            return f"The last check with {cli} failed. {resume}"
        case "retry_later":
            return f"The jobs still waiting could not be checked yet. {resume}"
        case "settling":
            return f"What you look for or your profile just changed. {resume}"
        case "automation_paused":
            return "Chai is paused, so it checks no jobs. Let it go on under Where jobs come from."
        case "recovery_required":
            return "Chai waits for you to press Go on with this data in Settings › Your data."
        case "providers_closed":
            return "This chai is a demo, so it checks no jobs."
        case "nothing_waiting":
            line = "No jobs are waiting for an automatic check."
            return f"{line} Chai looks for more every minute." if watch else line


def _token_failure(failure):
    """The refused token's ``Failure``, naming where a new one comes from."""
    reason = {
        None: "The token in CHAI_TOKEN is missing or damaged.",
        "token_expired": "The token in CHAI_TOKEN has expired.",
        "token_ended": "The token in CHAI_TOKEN ended when chai was restored.",
        "scope": "The token in CHAI_TOKEN is not for checking jobs.",
        "forbidden": "The token in CHAI_TOKEN is not for checking jobs.",
    }.get(failure.code, "The token in CHAI_TOKEN was refused.")
    return Failure(f"{reason} Make a new start command in Settings › AI.", UNAUTHORIZED)
