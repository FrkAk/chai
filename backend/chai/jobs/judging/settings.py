"""The owner's settings and account permission for automatic job judging."""

import hashlib
import json
from datetime import UTC, datetime, timedelta
from operator import itemgetter
from typing import Literal, NamedTuple, get_args

from pydantic import AwareDatetime, BaseModel, Field, StrictInt, ValidationError, model_validator

from ... import ai_runs
from ...access import GENERATION, HELPER, check_owner
from ...ai_runs import CHECK_DEFAULTS, AiRun, Choice, Effort, choice, choices, choose
from ...career import background
from ...common import encode, new_id, now
from ...errors import DomainError, conflict
from ...models import Harness, Identifier, Input, Since
from ...store import events
from ...store.operations import SET_SETTING, withdrawal
from ..discovery import managed
from ..groups import OFFER_SQL, waiting_jobs
from ..verdicts import check_new
from . import (
    CHECK_FOLDERS,
    CHECK_SECONDS,
    DAY,
    ReportState,
    account_digest,
    after,
    cancel_handouts,
    login_id,
    progress,
    reserve,
)
from .order import next_fresh
from .person import check_yes, still_so
from .reserve import WindowKind
from .wishes import any_open, wishes

PROVIDERS = get_args(Harness)
MAX_MONTH = 30 * DAY * 105 // 100
# Fresh ads take their own fifth turn in order.choose. Other ranks keep the title rule.
OTHERS_EVERY = 5
# So many minutes without a change of what goes of the owner, before their jobs are checked again:
# half an hour of edits is one round of checks.
REST = 5
# The states in which the queue itself says what comes next. In any other, no job is handed out.
_QUEUE_STATES = (
    "judging",
    "retry_later",
    "settling",
    "daily_limit",
    "quota_reserved",
    "nothing_waiting",
)


class Agreed(Input):
    # Missing model details get the same reload instruction as changed ones.
    model: str | None = None
    effort: Effort | None = None
    person_version: str = Field(
        max_length=64,
        description="Names all that the owner has just read (GET /career/background).",
    )
    facts: list[Identifier] = Field(
        default=[], max_length=200, description="Only the ticked ids from Facts about me."
    )
    without: list[Identifier] = Field(
        default=[], max_length=2000, description="Ids of the lines of Profile that do not go."
    )


class FirstStart(Input):
    """The collection switch and all enabled sites as the owner saw them."""

    collection_version: StrictInt
    sources: dict[str, StrictInt]
    reviewed: managed.StartList | None = None


def first_start(workspace, conn):
    """Read the versions together so an addition or withdrawal invalidates Start."""
    switch = conn.execute("SELECT version FROM settings WHERE key='collection'").fetchone()
    return FirstStart(
        reviewed=managed.first_list(conn, workspace.discovery._directory[0]),
        collection_version=switch[0] if switch else 0,
        sources=dict(conn.execute("SELECT id,version FROM sources WHERE enabled=1").fetchall()),
    )


class DailyMore(Input):
    """The stop the owner saw before allowing another day's worth of checks."""

    expected_version: str = Field(max_length=100)


class MatchingUpdate(Choice):
    """A start replaces the sole permission. Stop retains it, withdrawal ends it."""

    expected_version: int | None = Field(
        default=None, ge=0, strict=True, description="Required, except with limit."
    )
    start: FirstStart | None = Field(
        default=None,
        description="Send before_start back once to start the search, with or without job checks.",
    )
    enabled: bool | None = Field(default=None, strict=True)
    daily_limit: int | None = Field(default=None, ge=1, le=5000, strict=True)
    allowed: bool | None = Field(
        default=None,
        strict=True,
        description="Allow the provider to receive each ad, both search sections, spoken "
        "languages and up to eight earlier decisions.",
    )
    account: str | None = Field(
        default=None,
        pattern=r"\S",
        max_length=500,
        description="Account shown before allowing checks. Without one they cannot be allowed.",
    )
    login_version: str | None = Field(default=None, pattern="^[0-9a-f]{64}$")
    agreed: Agreed | None = Field(
        default=None,
        description="Allow all that goes of the owner with each ad. Checks wait until this is "
        "allowed too.",
    )
    recheck: str | None = Field(
        default=None,
        pattern="^[0-9a-f]{64}$",
        description="Send recheck.version with expected_version alone to check the offered jobs "
        "again with the current model, within the daily limit.",
    )
    limit: reserve.LimitAnswerInput | None = Field(
        default=None,
        description="Lets checks go on past a step of the plan, or stops them until the limit "
        "starts again. Send it in a call of its own. An answer about an earlier state is refused.",
    )

    @model_validator(mode="after")
    def check_fields(self):
        """Require the whole decision on every start, with the account that gets it."""
        fields = self.model_fields_set
        for field in fields - {"account"}:
            if getattr(self, field) is None:
                raise ValueError(f"Omit {field} to keep its value.")
        if self.limit:
            if fields != {"limit"}:
                raise ValueError("Answer about a limit and change settings in separate calls.")
            return self
        if self.expected_version is None:
            raise ValueError("Send the expected_version of the settings you change.")
        if self.recheck and fields != {"expected_version", "recheck"}:
            raise ValueError("Ask to check jobs again in a separate call.")
        if self.start:
            if self.allowed:
                if not self.login_version:
                    raise ValueError("Send the login_version shown with the account.")
                if not self.agreed:
                    raise ValueError("Read and allow what goes with the ads first.")
            elif fields != {"expected_version", "start"}:
                raise ValueError(
                    "To start without job checks, send only start and expected_version."
                )
        if self.allowed:
            if not (self.enabled and self.provider and self.daily_limit and self.account):
                raise ValueError(
                    "Allow a provider, account and daily limit together with enabled. If the "
                    "harness shows no account, update it or sign in again."
                )
        elif self.enabled or "account" in fields or self.login_version:
            raise ValueError("Starting checks requires a new permission.")
        return self


def _load(conn):
    """Read settings and their version, including defaults for a missing row or cleared grants."""
    row = conn.execute("SELECT data,version FROM settings WHERE key='matching'").fetchone()
    data = {"enabled": False, "daily_limit": 150, "allowed": {}}
    if row:
        data.update(json.loads(row["data"]))
    generation = conn.execute(f"SELECT {GENERATION}").fetchone()[0]
    # A previous generation or a grant without an explicit account decision allows nothing.
    grant = data["allowed"]
    if (
        data.get("before_start")
        or grant.get("generation") != generation
        or grant.get("provider") not in PROVIDERS
        or not grant.get("id")
        or not grant.get("account")
    ):
        data["allowed"] = {}
    return data, row["version"] if row else 0, generation


class MatchingAsk(Input):
    job_id: Identifier = Field(
        description="Check this job next, once: also while checks are off, for an old ad, past "
        "the limit of the day and while the rest of the plan is left to the person."
    )
    take_back: bool = Field(
        default=False, description="Do not check it after all, unless its check has begun."
    )


def plan_grant(workspace, conn, program, permission):
    """The current permission, unless the login changed or outbound work is on hold."""
    data, _, _ = _load(conn)
    grant = data["allowed"]
    if grant.get("provider") != program or not grant["account"]:
        return None
    if workspace.discovery.providers.hold(connection=conn):
        return None
    if permission is not None and (not data["enabled"] or grant["id"] != permission):
        return None
    history = runtime(conn, now())
    if history is not None and history["changed_permission"] != grant["id"]:
        if program == "antigravity":
            return grant | {"model": choice(conn, "check_job", program)[0]}
        return grant
    return None


def window_kind(minutes: int) -> WindowKind | None:
    """Allow five percent around a day, a week and a 30-day month, plus calendar months."""
    if 0 < minutes * 100 <= DAY * 105:
        return "short"
    if 7 * DAY * 95 <= minutes * 100 <= 7 * DAY * 105 or 28 * DAY <= minutes <= MAX_MONTH:
        return "long"
    return None


class Window(BaseModel):
    """A limit on the whole account, irrespective of the model used."""

    minutes: int = Field(strict=True, ge=1, le=MAX_MONTH)
    used_percent: float = Field(strict=True, ge=0, le=100)
    resets_at: AwareDatetime | None


class DatedWindow(Window):
    """A limit with the time of its own reading."""

    read_at: AwareDatetime

    @property
    def ends(self) -> str:
        """The reset, or without one the latest time at which the window can end."""
        end = self.resets_at or self.read_at + timedelta(minutes=self.minutes)
        return end.astimezone(UTC).isoformat(timespec="microseconds")

    def runs(self, stamp: datetime) -> bool:
        """Whether it was read before ``stamp`` and has not started again since."""
        return self.read_at <= stamp < datetime.fromisoformat(self.ends)


class Plan(BaseModel):
    """The latest attempt. Missing permission gives no reading time."""

    state: Literal["known", "unknown", "update_required"]
    read_at: AwareDatetime | None
    windows: list[Window] = Field(max_length=2)
    # Kept for judging only. An unreadable limit must not look like a plan without it.
    unreadable: set[WindowKind] = Field(default_factory=set, exclude=True)
    # What an earlier answer said of a limit that this one names without a readable value.
    earlier: list[DatedWindow] = Field(default=[], exclude=True)

    def dated(self) -> list[DatedWindow]:
        """The windows of this answer and the earlier ones, each with its time of reading."""
        return [
            *(DatedWindow(**window.model_dump(), read_at=self.read_at) for window in self.windows),
            *self.earlier,
        ]

    def keep(self, previous, stamp: datetime):
        """Take the windows of ``previous`` that this answer names but does not say."""
        read = {window.minutes for window in self.windows}
        self.earlier = [
            window
            for window in previous.dated()
            if window.runs(stamp)
            and window.minutes not in read
            and window_kind(window.minutes) in self.unreadable
        ]

    def saved(self) -> dict:
        """All that is stored, also what no response shows."""
        data = self.model_dump(mode="json")
        if self.unreadable:
            data["unreadable"] = sorted(self.unreadable)
            data["earlier"] = [window.model_dump(mode="json") for window in self.earlier]
        return data

    def current(self, stamp: datetime):
        """Forget future readings and retain the kinds of windows that have reset."""
        if self.read_at is None or self.read_at > stamp:
            return Plan(state="unknown", read_at=None, windows=[])
        windows, unreadable = [], self.unreadable.copy()
        for window in self.windows:
            if DatedWindow(**window.model_dump(), read_at=self.read_at).runs(stamp):
                windows.append(window)
            elif kind := window_kind(window.minutes):
                unreadable.add(kind)
        return Plan(
            state="known" if windows else "unknown",
            read_at=self.read_at,
            windows=windows,
            unreadable=unreadable,
            earlier=[window for window in self.earlier if window.runs(stamp)],
        )


class PlanReading(NamedTuple):
    """The fullest windows. A present limit with no current value is unknown."""

    read_at: str
    short: DatedWindow | None
    long: DatedWindow | None
    has_short: bool
    has_long: bool
    group: str | None = None


def last_plan(workspace, conn, program: Harness) -> PlanReading | None:
    """Read the current grant's last answer, even after a failed attempt. Never start a CLI."""
    grant = plan_grant(workspace, conn, program, None)
    if not grant:
        return None
    row = conn.execute("SELECT data FROM settings WHERE key='ai_plan'").fetchone()
    if not row:
        return None
    stamp = datetime.fromisoformat(now())
    try:
        entry = json.loads(row[0])[program]
        if entry["grant"] != grant["id"] or entry.get("model") != grant.get("model"):
            return None
        last = Plan.model_validate(entry["last"]).current(stamp)
    except KeyError, TypeError, ValueError, OverflowError, RecursionError:
        return None
    if last.read_at is None:
        return None
    limits = {}
    for window in sorted(last.dated(), key=lambda w: w.used_percent):
        if kind := window_kind(window.minutes):
            limits[kind] = window
    present = limits.keys() | last.unreadable
    if not present:
        return None
    return PlanReading(
        read_at=last.read_at.astimezone(UTC).isoformat(timespec="microseconds"),
        short=limits.get("short"),
        long=limits.get("long"),
        has_short="short" in present,
        has_long="long" in present,
        group=entry.get("group"),
    )


class _Report(BaseModel):
    state: ReportState
    since: Since
    at: Since
    model: str | None = None  # the model the run asked for
    until: Since | None = None  # when the limit it reached starts again, once a reading says so


class _Wish(BaseModel):
    """The owner asked for the check of one job (``wishes.py``)."""

    at: Since
    before: str | None = None  # when the opinion it had then was given
    handed: Since | None = None  # the start of its check
    failed: bool = False
    refused: bool = False  # chai refused an answer of its check, which is not reported yet


class _Recheck(BaseModel):
    """The owner asked this account and model to replace only these answers."""

    permission: str
    model: str
    jobs: dict[str, str]  # job id to the time of its answer


class _Runtime(BaseModel):
    started: list[tuple[Since, str]]
    exhausted_until: Since | None = None
    daily_grant: tuple[Since, int] | None = None
    pending: dict[str, tuple[str, Harness]] = {}
    handouts: dict[str, str] = {}  # survives the verdict until the runner reports usage
    turns: dict[str, str] = {}  # which turn of order.choose a job came from, for the change log
    seen_at: Since | None = None
    seen_by: str | None = None  # the token that asked
    reports: dict[Harness, _Report] = {}
    changed_permission: str | None = None
    cancelled: int = 0  # how often the owner ended the handouts
    asked: dict[str, _Wish] = {}
    recheck: _Recheck | None = None
    overtaken: dict[str, Since] = {}  # the last start of a job that a change left without opinion
    handed: int = 0  # jobs ever handed out unasked: whose turn it is goes on from day to day
    answers: dict[Harness, dict[WindowKind, reserve.LimitAnswer]] = {}  # what the person said
    goes: str = ""  # what went of the owner when somebody last looked (``still_so``)
    goes_at: Since | None = None  # since when, if that was a change


def runtime(conn, stamp):
    """Read the rolling day. Invalid history must block releases but never owner edits."""
    row = conn.execute("SELECT data FROM settings WHERE key='matching_runtime'").fetchone()
    try:
        history = _Runtime.model_validate_json(row[0]) if row else _Runtime(started=[])
    except ValidationError, OverflowError:
        return None
    corrected = False

    def clamp(value, latest=stamp):
        """Keep usage after a clock rollback without extending the normal wait."""
        nonlocal corrected
        if value > latest:
            corrected = True
            return latest
        return value

    cutoff = after(stamp, -DAY)
    history.started = [(clamp(at), job) for at, job in history.started if cutoff < at]
    if history.daily_grant:
        at, count = history.daily_grant
        history.daily_grant = (at, count) if cutoff < at <= stamp else None
        corrected |= at > stamp
    live = {job for _, job in history.started}
    history.pending = {job: actor for job, actor in history.pending.items() if job in live}
    history.handouts = {job: key for job, key in history.handouts.items() if job in live}
    history.turns = {job: turn for job, turn in history.turns.items() if job in live}
    history.overtaken = {job: clamp(at) for job, at in history.overtaken.items() if job in live}
    if history.seen_at and history.seen_at > stamp:
        history.seen_at = None
    if history.exhausted_until:
        end = clamp(history.exhausted_until, after(stamp, DAY))
        history.exhausted_until = end if end > stamp else None
    history.reports = {
        cli: report
        for cli, report in history.reports.items()
        if report.since and report.since <= report.at
    }
    for report in history.reports.values():
        if report.at > stamp:
            report.until = None
        report.at = clamp(report.at)
        report.since = min(report.since, report.at)
    for answers in history.answers.values():
        for answer in answers.values():
            answer.until = clamp(answer.until, after(stamp, answer.minutes + 5))
    if history.goes_at:
        history.goes_at = clamp(history.goes_at)
    for wish in history.asked.values():
        wish.at, wish.handed = clamp(wish.at), wish.handed and clamp(wish.handed)
    data = history.model_dump(mode="json")
    data["asked"] = {wish.id: data["asked"][wish.id] for wish in wishes(conn, data["asked"], stamp)}
    if corrected:
        # Anchor the deadlines on the first observation, even if only the owner polls.
        conn.execute(SET_SETTING, ("matching_runtime", encode(data), stamp))
    return data


def reported_wait(report, stamp):
    """The reported hold and its end, or no hold once the wait has elapsed."""
    if report and report["state"] != "ready":
        state = report["state"]
        if state in ("pending_login", "codex_warning"):
            return state, None
        minutes = {"pending_quota": 60, "model_unavailable": DAY}.get(state, 5)
        end = report.get("until") or after(report["at"], minutes)
        if end > stamp:
            return state, end
    return None, None


def learn_reset(workspace, conn, history, stamp):
    """Update the report for the program that may check jobs."""
    program = _load(conn)[0]["allowed"].get("provider")
    return learn_report_reset(workspace, conn, program, history["reports"].get(program), stamp)


def learn_report_reset(workspace, conn, program, report, stamp):
    """Keep the plan reset with the failure. A later reading loses windows that ended."""
    if reported_wait(report, stamp)[0] != "pending_quota":
        return False
    plan = last_plan(workspace, conn, program)
    if not plan:
        return False
    full = [w.ends for w in (plan.short, plan.long) if w and w.resets_at and w.used_percent >= 100]
    before = report.get("until")
    if full:
        report["until"] = max(full)
    elif before and plan.read_at > report["at"]:
        report["until"] = stamp  # it started again early
    return report.get("until") != before


def running(history, stamp):
    """The jobs that are out and may still be read, each with the time from which it no longer is."""
    ends = {job: after(at, 10) for at, job in history["started"] if job in history["pending"]}
    return {job: end for job, end in ends.items() if end > stamp}


def _rests_until(conn, history, stamp):
    """Until when jobs that were read before wait: the owner may still be changing things.

    Notes in the history what goes of the owner now.
    """
    goes = still_so(conn)
    if goes != history["goes"]:
        history["goes_at"] = stamp if history["goes"] else None
        history["goes"] = goes
        conn.execute(SET_SETTING, ("matching_runtime", encode(history), stamp))
    end = history["goes_at"] and after(history["goes_at"], REST)
    return end if end and end > stamp else None


def retry_after(failed):
    """Wait ten minutes after one unanswered attempt and a day from the first of two."""
    return max(
        (after(at, wait) for at, wait in zip(reversed(failed), (10, DAY), strict=False)),
        default="",
    )


def _starts(waiting, history, rests, stamp):
    """Each of the ``waiting`` jobs in the order of the queue, the time from which it can be
    handed out, "" for now, and what it waits for until then.

    An attempt without an answer holds its job for 10 minutes, and two hold it for a day. A job
    that has an answer, or whose answer came too late for a change, waits for the owner's edits,
    which rest at ``rests``.
    """
    attempts = {}
    for at, job_id in history["started"]:
        attempts.setdefault(job_id, []).append(at)
    starts = []
    for job in waiting:
        answered = max(job["judged_at"] or "", history["overtaken"].get(job["id"], ""))
        failed = [at for at in attempts.get(job["id"], ()) if at > answered]
        ends = [(retry_after(failed), "retry_later")] if failed else []
        if rests and answered:
            ends.append((rests, "settling"))
        end, reason = max(ends, default=("", ""))
        starts.append((job, end if end > stamp else "", reason))
    return starts


def daily_places(history, first, limit, stamp):
    """Places left for automatic checks, and when the rolling limit opens a place."""
    if history["exhausted_until"]:
        return 0, history["exhausted_until"]
    taken = [at for at, _ in history["started"]] + [stamp] * first
    free = limit - len(taken)
    if grant := history["daily_grant"]:
        at, count = grant
        free = max(free, count - sum(start >= at for start in taken))
    # When extra places are used, only starts aging out of the usual limit can open a place.
    opens = (taken or [stamp])[max(0, len(taken) - limit)]
    return max(0, free), after(opens, DAY)


def _pick(starts, places, history, stamp):
    """Return a job, or why none can be handed out and the first time one can."""
    free, opens = places
    if not free:
        return "daily_limit", opens, None
    if starts:
        job, start, reason = min(starts, key=itemgetter(1))
        return (reason, start, None) if start else ("judging", None, job)
    # A runner asks once more before it reads, and what it has may be all there was.
    out = running(history, stamp).values()
    return ("retry_later", min(out), None) if out else ("nothing_waiting", None, None)


def _again(starts, places, sure, rests):
    """How many jobs have an answer from before a change, how many of them are read now, and the
    time before which no other is.

    ``sure`` are the jobs that are read whatever the ``places``: one is out, or the owner's wish.
    """
    free, opens = places
    ready = [job["id"] for job, start, _ in starts if not start and job["id"] not in sure]
    read = sure.union(ready[:free])
    old = [(job["id"], start) for job, start, _ in starts if job["judged_at"]]
    later = [
        start if free and start else max(start, opens) for job, start in old if job not in read
    ]
    next_at = min(later, default=None) or None
    return {
        "jobs": len(old),
        "now": len(old) - len(later),
        "next_at": next_at,
        "settling": bool(next_at) and next_at == rests,
    }


def gate(workspace, conn):
    """The owner's settings, the chosen CLI and why nobody may check jobs now, if so.

    A job the owner asked for is checked also while automatic checks are off.
    """
    data, version, _ = _load(conn)
    off = not data["enabled"] and not any_open(conn, now())
    state = "off" if off else _hold(workspace, conn, data["allowed"])
    return data | {"harness": data["allowed"].get("provider")}, version, state


def gets_background(grant):
    """Whether the owner allowed all that goes with each ad, for an account that they saw."""
    return bool(grant.get("account")) and grant.get("background") == background.FORM


def _hold(workspace, conn, grant):
    """What stops every check, whoever asks for it."""
    if hold := workspace.discovery.providers.hold(connection=conn):
        return hold
    # A check compares with the background, so the yes has to cover both.
    if not gets_background(grant):
        return "not_allowed"
    if not conn.execute(
        "SELECT 1 FROM preference_sections WHERE section IN ('looking_for','ruled_out') "
        "AND json_array_length(items)>0"
    ).fetchone():
        return "search_not_described"
    return None


def helper_task(workspace):
    """None while chai's helper must not run, else a value that changes with its work.

    Its first item grows when the owner ends the handouts.
    """
    with workspace.db.lock, workspace.db.connect() as conn:
        data, version, state = gate(workspace, conn)
        if state:
            return None
        work = (
            "SELECT coalesce((SELECT json_extract(data,'$.cancelled') FROM settings "
            "WHERE key='matching_runtime'),0),"
            "(SELECT max(rowid) FROM jobs),(SELECT sum(version) FROM preference_sections)"
        )
        return *conn.execute(work).fetchone(), data["harness"], version


def helper_stopped(workspace):
    """End the token of chai's helper and what it left in the history but its counted checks."""
    with withdrawal(workspace.db), workspace.db.transaction() as conn:
        conn.execute("DELETE FROM api_tokens WHERE id=?", (HELPER,))
        stamp = now()
        history = runtime(conn, stamp)
        if history is None:
            return
        pending = history["pending"].items()
        for job, wish in history["asked"].items():
            if wish["handed"] and history["pending"].get(job, [HELPER])[0] == HELPER:
                wish["failed"] = True
        history["pending"] = {job: run for job, run in pending if run[0] != HELPER}
        if history["seen_by"] == HELPER:
            history["seen_at"] = history["seen_by"] = None
        conn.execute(SET_SETTING, ("matching_runtime", encode(history), stamp))


def _runner(workspace, history, stamp):
    """Who asked for jobs in the last 10 minutes and still can: chai's helper or a command."""
    if not history or not history["seen_at"] or after(history["seen_at"], 10) <= stamp:
        return None
    if history["seen_by"] != HELPER:
        return "command"
    return "chai" if workspace.helper and workspace.helper.process else None


def _answers(history, grant, plan, stamp):
    """What the person said about each limit, as far as it holds for its window now."""
    saved = history["answers"].get(grant["provider"], {})
    account = account_key(grant, plan)
    return {
        kind: reserve.standing_answer(saved.get(kind), account, plan and getattr(plan, kind), stamp)
        for kind in ("short", "long")
    }


def account_key(grant, plan=None):
    """Tell the accounts of a program apart without keeping a name beyond its permission."""
    if not grant["account"]:
        return None
    # Changing startup settings does not replenish a Google account’s plan.
    key = grant["account"] if grant["provider"] == "antigravity" else login_of(grant)
    if plan and plan.group:
        key = encode([key, plan.group])
    return account_digest(grant["provider"], key)


def login_of(grant):
    """The allowed login as a check compares it."""
    return login_id(grant["account"], grant.get("workspace"))


def end_answers(workspace, program):
    """End each "go on" whose limit the last reading shows filled up or started again.

    One given without a reset ends with the first that is said of its window. Every reading has
    to do this: the next one can be over the stop, as if nothing had happened.
    """
    with workspace.db.transaction() as conn:
        plan = last_plan(workspace, conn, program)
        if not plan:
            return
        stamp = now()
        history = runtime(conn, stamp)
        changed = False
        for kind, saved in _answers(history, _load(conn)[0]["allowed"], plan, stamp).items():
            window = getattr(plan, kind)
            if not window or not saved or saved["answer"] != "go_on":
                continue
            learns = bool(window.resets_at and not saved["resets_at"])
            is_over = reserve.is_refilled(window, saved) or (
                learns and window.ends > after(saved["until"], 5)
            )
            if is_over:
                saved["step"], saved["version"] = 0, saved["version"] + 1
            if learns:
                saved["resets_at"] = window.ends
                saved["until"] = min(saved["until"], window.ends)
            changed |= is_over or learns
        if changed:
            conn.execute(SET_SETTING, ("matching_runtime", encode(history), stamp))


def _initial_version(grant, plan):
    """Bind versions to the account and group within JavaScript's exact integer range."""
    account = account_key(grant, plan) if grant else None
    return int(account[:13], 16) if account else 0


def _limits(workspace, conn, history, grant, stamp, enabled):
    """What is known of the allowed program's plan and which limit holds the checks."""
    if not grant or history is None:
        return None
    plan = last_plan(workspace, conn, grant["provider"])
    return reserve.limits_view(
        plan, _answers(history, grant, plan, stamp), stamp, enabled, _initial_version(grant, plan)
    )


def plan_held(workspace, conn, program):
    """Apply both reserves and the owner's answers to other automatic work."""
    stamp = now()
    history = runtime(conn, stamp)
    if history is None:
        return True
    grant = _load(conn)[0]["allowed"]
    if grant.get("provider") != program:
        return False
    limits = _limits(workspace, conn, history, grant, stamp, True)
    return bool(limits and limits["held_by"])


def _report(history, harness, model):
    """What a runner last said of the program, unless the owner has chosen another model since."""
    report = history["reports"].get(harness)
    if report and report["state"] == "model_unavailable" and report["model"] != model:
        return None
    return report


def _recheck(conn, grant, history, stamp, model, asked):
    """The exact offer and its version, or the answers already requested.

    A new default can change the model without changing the version of the settings.
    """
    if history and (accepted := history["recheck"]):
        if accepted["permission"] == grant.get("id") and accepted["model"] == model:
            return accepted["jobs"], None
        # Switching away and back must not resume a request for an earlier model.
        history["recheck"] = None
        conn.execute(SET_SETTING, ("matching_runtime", encode(history), stamp))
    if not history or not model or not gets_background(grant):
        return {}, None
    label = f"{grant['provider']} {model}"
    busy = {wish.id for wish in asked if wish.state in ("waiting", "running")}
    busy.update(history["pending"])
    sql = OFFER_SQL.format(background=still_so(conn))
    jobs = {job: at for job, at in conn.execute(sql, (model, label, stamp[:10])) if job not in busy}
    if not jobs:
        return {}, None
    version = hashlib.sha256(encode([label, jobs]).encode()).hexdigest()
    return jobs, version


def status(workspace, conn, history, stamp, *, ready=None):
    """Compute the owner's status and eligible job from the same locked snapshot.

    A job the owner asked for comes first, past every limit that is chai's own.
    """
    data, version, state = gate(workspace, conn)
    harness = data["harness"]
    others_first = bool(history) and history["handed"] % OTHERS_EVERY == OTHERS_EVERY - 1
    model, effort = choice(conn, "check_job", harness)
    asked = wishes(conn, history["asked"], stamp) if history else []
    jobs, offer = _recheck(conn, data["allowed"], history, stamp, model, asked)
    waiting = waiting_jobs(conn, stamp[:10], others_first, None if offer else jobs)
    first = [wish for wish in asked if wish.state == "waiting"]
    wish = first[0] if first else None
    limit = data["daily_limit"]
    rests, starts, places, used = None, [], (0, ""), 0
    if history:
        rests = _rests_until(conn, history, stamp)
        starts = _starts(waiting, history, rests, stamp)
        places = daily_places(history, len(first), limit, stamp)
        used = limit if history["exhausted_until"] else len(history["started"])
    recheck = None
    if offer:
        # Count each place once, including fresh jobs in front and checks already out.
        ahead = {job["id"] for job in waiting} | jobs.keys()
        ahead.difference_update(wish.id for wish in first)
        ahead.difference_update(running(history, stamp))
        recheck = {"jobs": len(jobs), "version": offer, "later": len(ahead) > places[0]}
    runner = _runner(workspace, history, stamp)
    runs = [*workspace.helper.running.values()] if workspace.helper else []
    # A check that is a minute late has ended, or its runner is gone.
    late = after(stamp, -CHECK_SECONDS / 60 - 1)
    checks = [
        AiRun(
            purpose="check_job",
            program=harness,
            model=model,
            effort=effort,
            subject=job_id,
            since=at,
        )
        for at, job_id in (history["started"] if runner else ())
        if history["pending"].get(job_id) == [history["seen_by"], harness] and at > late
    ][-len(CHECK_FOLDERS) :]  # one that was never reported can still be among the older ones
    since = resume = job = None
    limits = _limits(workspace, conn, history, data["allowed"], stamp, data["enabled"])
    held = limits[limits["held_by"]]["until"] if limits and limits["held_by"] else ""
    report = _report(history, harness, model) if history else None
    if not state and history is None:
        state = "failed"
    elif not state and history["changed_permission"] == data["allowed"]["id"]:
        state = "account_changed"
    elif state in (None, "off") and report and report["state"] == "codex_warning":
        # Try again must stay available after the runner leaves or a one-off check ends.
        state, since = report["state"], report["since"]
    elif not state and not runner:
        state = workspace.helper.state if workspace.helper else "no_runner"
    elif not state:
        state, resume = reported_wait(report, stamp)
        if state == "pending_login" and not (wish or waiting or running(history, stamp)):
            state = None  # the sign-in is checked again only for work
        if state:
            since = report["since"]
        elif wish:
            state, job = "judging", {"id": wish.id, "judged_at": wish.judged_at}
        elif not data["enabled"]:
            state = "retry_later"  # the last one asked for is out, and "off" would refuse it
        else:
            state, resume, job = _pick(starts, places, history, stamp)
            if waiting and held > (resume or ""):
                state, resume, job = "quota_reserved", held, None
            elif job and job["rank"] == 2 and ready == data["allowed"]["id"]:
                job = next_fresh(workspace, conn, starts, history["handed"] + 1)
    if resume and not wish:
        resume = max(resume, held)
    goes_on = state in _QUEUE_STATES
    sure = set(running(history, stamp)) if history else set()
    sure |= {wish.id for wish in first if goes_on}
    if not goes_on or held:
        free, opens = places
        places = 0, max((held if goes_on else resume) or "", "" if free else opens)
    started = [at for at, _ in history["started"]] if history else []
    work = None
    if data["enabled"] and starts and places[0] and (state == "judging" or checks):
        work = progress.Work(
            begins=["" if job["id"] in sure else start for job, start, _ in starts],
            reads=sum(job["id"] in sure for job, _, _ in starts),
            places=places[0],
            limit=limit,
            taken=started + [stamp] * len(first),
        )
    return (
        {
            "version": version,
            "defaults": CHECK_DEFAULTS.model_dump(),
            "before_start": first_start(workspace, conn) if data.get("before_start") else None,
            "enabled": data["enabled"],
            "harness": harness,
            "daily_limit": limit,
            "daily_more": (
                hashlib.sha256(
                    encode(
                        [version, resume, history["started"][-1], history["daily_grant"]]
                    ).encode()
                ).hexdigest()
                if state == "daily_limit"
                and not held
                and any(not at for _, at, _ in starts)
                and not history["exhausted_until"]
                else None
            ),
            "account": data["allowed"].get("account"),
            "background": gets_background(data["allowed"]),
            "state": state,
            "runner": runner,
            "checking": bool(checks),
            "runs": runs + checks,
            "since": since,
            "resume_at": resume,
            "waiting": len(waiting),
            "recheck": recheck,
            "again": _again(starts, places, sure, rests),
            "asked": [
                {"job_id": wish.id, "state": wish.state}
                for wish in asked
                if wish.state != "answered"
            ],
            "used_today": used,
            "progress": progress.view(conn, started, checks, work, stamp),
            "runner_seen_at": history["seen_at"] if history else None,
            "plan": limits,
        }
        | choices(data),
        job,
        data["allowed"],
    )


def read(workspace, request):
    """Read the owner's settings, chosen CLI and hold in one transaction."""
    with workspace.db.transaction() as conn:
        check_owner(workspace, conn, request, "manage automatic job judging")
        stamp = now()
        return status(workspace, conn, runtime(conn, stamp), stamp)[0]


def ask(workspace, request, value: MatchingAsk | None):
    """Retry after a warning, ask for one job or take that request back.

    Asked again while it waits or runs, nothing changes: one press is at most one run.
    """
    with workspace.db.transaction() as conn:
        check_owner(workspace, conn, request, "ask for the check of a job")
        stamp = now()
        history = runtime(conn, stamp)
        if value is None:
            # A request for one job must not resume automatic checks.
            if history:
                program = _load(conn)[0]["allowed"].get("provider")
                if history["reports"].get(program, {}).get("state") == "codex_warning":
                    del history["reports"][program]
                    conn.execute(SET_SETTING, ("matching_runtime", encode(history), stamp))
            return
        if history is None:
            raise DomainError(409, "matching_runtime", "The judging history is unreadable.")
        asked = {wish.id: wish.state for wish in wishes(conn, history["asked"], stamp)}
        state = asked.get(value.job_id)
        if value.take_back:
            if state == "waiting":
                del history["asked"][value.job_id]
        elif state not in ("waiting", "running"):
            _wish(workspace, conn, history, stamp, value.job_id)
        conn.execute(SET_SETTING, ("matching_runtime", encode(history), stamp))


def _wish(workspace, conn, history, stamp, job_id):
    """Note in ``history`` that the owner asks for this job, unless something stops its check."""
    job = conn.execute(
        "SELECT j.triage,v.kept_at,v.judged_at FROM jobs j LEFT JOIN job_verdicts v "
        "ON v.job_id=j.id WHERE j.id=?",
        (job_id,),
    ).fetchone()
    check_new(job)
    start = max((at for at, task in history["started"] if task == job_id), default="")
    reads = job_id in history["pending"] and start > after(stamp, -CHECK_SECONDS / 60 - 1)
    view, _, grant = status(workspace, conn, history, stamp)
    harness = view["harness"]
    learn_reset(workspace, conn, history, stamp)
    report = _report(history, harness, choice(conn, "check_job", harness)[0])
    said, resume = reported_wait(report, stamp)
    if said in ("failed", "cli_missing"):
        del history["reports"][harness]  # the press is the next try
        said = None
    elif said == "pending_login" and view["state"] != said:
        said = None  # nobody looks at the sign-in again without work, so this can be long ago
    history["asked"][job_id] = {
        "at": stamp,
        "before": job["judged_at"],
        "handed": start if reads else None,
        "failed": False,
        "refused": False,
    }
    hold = _hold(workspace, conn, grant)
    if not hold and history["changed_permission"] == grant["id"]:
        hold = "account_changed"
    if hold or said:
        raise DomainError(
            409,
            hold or said,
            "Chai cannot check this job now.",
            {"resume_at": None if hold else resume},
        )


def update(workspace, request, value: MatchingUpdate):
    """Apply one versioned edit and record only the names of fields that changed."""
    provider = value.provider
    if value.login_version:
        # The shared cache can change in another tab, or on a previous failed press.
        login = workspace.ai.read(True, workspace.demo)[provider]
        place = login.get("workspace")
        if (
            login["state"] != "signed_in"
            or login["account"] != value.account
            or login.get("login_version") != value.login_version
        ):
            raise DomainError(
                409, "account_changed", "Check the signed-in account again before you start."
            )
    if provider == "antigravity" and value.allowed and not value.login_version:
        raise DomainError(
            409, "account_changed", "Check the Antigravity account and startup settings again."
        )
    workspace.ai.check_model(value, workspace.demo, login if value.login_version else None)
    with withdrawal(workspace.db), workspace.db.transaction() as conn:
        check_owner(workspace, conn, request, "manage automatic job judging")
        data, version, generation = _load(conn)
        if value.expected_version != version:
            conflict(
                "The harness or job check settings changed. Look again before saving.",
                details={"id": "matching", "current_version": version},
            )
        hold = workspace.discovery.providers.hold(connection=conn)
        if (value.start or value.allowed or value.agreed) and hold:
            raise DomainError(
                409,
                hold,
                "You cannot grant permission in a demo, during recovery or while paused.",
            )
        stamp = now()
        fields = []
        if value.start:
            if not data.get("before_start") or value.start != first_start(workspace, conn):
                conflict(
                    "Your search changed. Look at the sites again before you start.",
                    {"id": "matching", "current_version": version},
                )
            if conn.execute(
                "SELECT 1 FROM settings WHERE key='collection' AND json_extract(data,'$.enabled')=0"
            ).fetchone():
                raise DomainError(
                    409, "collection_off", "Looking is off. Turn it on before you start."
                )
            if (
                not value.start.sources
                and not value.start.reviewed
                and not (value.allowed and waiting_jobs(conn, stamp[:10]))
            ):
                raise DomainError(
                    409, "nothing_to_start", "Choose a site or add a job to check first."
                )
            if value.start.reviewed:
                managed.reconcile(
                    workspace.discovery, conn, workspace.discovery._directory[0], starting=True
                )
            data["before_start"] = False
            fields.append("before_start")
        elif data.get("before_start") and (value.allowed or value.agreed):
            raise DomainError(409, "before_start", "Go to First steps to start job checks.")
        previous = data["allowed"]
        if value.allowed is False and data.pop("allowed", None):
            fields.append("allowed")

        for field in ("enabled", "daily_limit"):
            new = False if field == "enabled" and value.allowed is False else getattr(value, field)
            if new is not None and new != data[field]:
                data[field] = new
                fields.append(field)
        fields += choose(data, value)
        if not value.login_version:
            place = workspace.ai.workspace(provider, value.account)
            if value.allowed and place and workspace.ai.exact_workspace(provider):
                raise DomainError(
                    409, "account_changed", "Read the account and send its login_version."
                )
        grant = data.get("allowed", {})
        login_changed = (
            grant and (runtime(conn, stamp) or {}).get("changed_permission") == grant["id"]
        )
        known = grant.get("workspace")
        fresh = bool(value.login_version and (value.agreed or provider == "antigravity"))
        # Only a fresh yes to another known workspace can move the permission on this email.
        same_login = (
            grant
            and (grant["provider"], grant["account"]) == (provider, value.account)
            and not login_changed
            and not (fresh and known and place and known != place)
        )
        # A new login check can reveal which workspace the account uses.
        adds_place = same_login and place and not known
        # Turning checks on must not end what the owner asked for while they were off.
        if value.allowed and (
            not same_login
            or (fresh and adds_place)
            or (("enabled" in fields or adds_place) and not any_open(conn, stamp))
        ):
            data["allowed"] = {
                "provider": provider,
                "account": value.account,
                "generation": generation,
                "id": new_id(),
                "at": stamp,
            }
            if same_login:
                place = known or place
                for key in ("background", "facts"):
                    if key in grant:
                        data["allowed"][key] = grant[key]
            if place:
                data["allowed"]["workspace"] = place
            fields.append("allowed")
            if account := account_key(data["allowed"]):
                # A new permission must not be a way round a limit until the next reading.
                key = f"$.{provider}"
                conn.execute(
                    "UPDATE settings SET data=json_set(data,?,?),version=version+1,updated_at=? "
                    "WHERE key='ai_plan' AND json_extract(data,?)=?",
                    (key + ".grant", data["allowed"]["id"], stamp, key + ".account", account),
                )
        if value.agreed and login_changed and not value.allowed:
            raise DomainError(
                409,
                "account_changed",
                "The sign-in is not the one you allowed. Allow the new one first.",
            )
        if value.agreed and _agree(conn, data, value.agreed, value.allowed):
            fields.append("agreed")
        if value.start and value.allowed and _hold(workspace, conn, data["allowed"]):
            raise DomainError(409, "search_not_described", "Say what you want or rule out first.")
        if value.recheck:
            provider = grant.get("provider")
            model, _ = choice(conn, "check_job", provider)
            history = runtime(conn, stamp)
            asked = wishes(conn, history["asked"], stamp) if history else []
            jobs, offer = _recheck(conn, grant, history, stamp, model, asked)
            if not data["enabled"] or value.recheck != offer:
                conflict(
                    "The jobs or the model changed. Look again before you check them.",
                    {"id": "matching", "current_version": version},
                )
            history["recheck"] = {"permission": grant["id"], "model": model, "jobs": jobs}
            conn.execute(SET_SETTING, ("matching_runtime", encode(history), stamp))
            fields.append("recheck")
        if fields:
            version += 1
            conn.execute(SET_SETTING, ("matching", encode(data), stamp))
            events.record(
                conn,
                "matching_started" if value.start else "matching_updated",
                ("settings", "matching"),
                {"fields": sorted(fields), "provider": provider, "version": version},
            )
            if value.start:
                workspace.discovery.start_sources(conn)
        if "allowed" in fields or value.enabled is False:
            cancel_handouts(conn)
        history = runtime(conn, stamp)
        if history and "allowed" in fields and not same_login:
            # Keep the rolling workspace count. A CLI hold belongs to its login.
            programs = {
                login["provider"]
                for login in (previous, data.get("allowed", {}))
                if login.get("account")
            }
            if programs.intersection(history["reports"]):
                for cli in programs:
                    history["reports"].pop(cli, None)
                conn.execute(SET_SETTING, ("matching_runtime", encode(history), stamp))
        if value.allowed and history is None:
            # Unknown usage must exhaust even a subsequently raised limit for a full day.
            history = _Runtime(started=[], exhausted_until=after(stamp, DAY)).model_dump()
            conn.execute(SET_SETTING, ("matching_runtime", encode(history), stamp))
        result = status(workspace, conn, history, stamp)[0]
    if fields and workspace.helper:
        workspace.helper.retry()
    return result


def _agree(conn, data, yes, starting):
    """Allow all that the owner read. Return if anything changed."""
    grant = data.get("allowed", {})
    if not grant.get("account"):
        raise DomainError(409, "not_allowed", "Allow job checks before what goes with them.")
    if starting or not gets_background(grant):
        chosen = ai_runs.effective(data, grant["provider"], CHECK_DEFAULTS)
        ai_runs.check_shown(yes, chosen)
    shown = check_yes(conn, yes.person_version)
    facts = sorted(set(yes.facts))
    if not set(facts) <= shown:
        raise DomainError(422, "unknown_line", "Choose only facts you read on the permission page.")
    changed = background.take_out(conn, set(yes.without))
    changed |= grant.get("facts", []) != facts
    grant["facts"] = facts
    changed |= grant.get("background") != background.FORM
    grant["background"] = background.FORM
    return changed


def answer_limit(workspace, request, value: reserve.LimitAnswerInput):
    """Store what the person says about one limit, if it is about what is true now."""
    with workspace.db.transaction() as conn:
        check_owner(workspace, conn, request, "say how much of the plan job checks may use")
        stamp = now()
        history = runtime(conn, stamp)
        data = _load(conn)[0]
        grant, kind = data["allowed"], value.limit
        plan = window = saved = None
        if history and grant.get("provider") == value.program:
            plan = last_plan(workspace, conn, value.program)
            window = plan and getattr(plan, kind)
            saved = _answers(history, grant, plan, stamp)[kind]
        said = {"answer": value.answer, "step": value.step}
        if saved and saved["answer"] == "go_on":
            said["step"] = max(value.step, saved["step"])  # no step is asked about twice
        shown = reserve.limit_view(
            kind, window, saved, stamp, data["enabled"], _initial_version(grant, plan)
        )
        until, version = shown["until"], shown["version"]
        repeat = (
            saved
            and said == {name: saved[name] for name in said}
            and value.expected_version in (version, version - 1)
        )
        if not repeat:
            if window:
                reset = window.ends if window.resets_at else None
            else:
                reset = saved and saved["resets_at"]
            approved = saved["step"] if saved and saved["answer"] == "go_on" else 0
            if (
                until is None
                or value.expected_version != version
                or value.step > max(shown["step"] or 0, approved)
                or value.until <= stamp
                or not (reserve.is_close(value.until, until) if reset else value.until <= until)
            ):
                conflict(
                    "This limit changed. Look at it again before you answer.",
                    details={"id": kind, "current_version": version},
                )
            history["answers"].setdefault(value.program, {})[kind] = said | {
                "account": account_key(grant, plan),
                "minutes": shown["minutes"],
                "resets_at": reset,
                "until": reset or until,
                "version": 1 + (saved["version"] if saved else 0),
            }
            conn.execute(SET_SETTING, ("matching_runtime", encode(history), stamp))
            events.record(
                conn,
                "matching_limit_answered",
                ("settings", "matching"),
                {"provider": value.program, "limit": kind} | said,
            )
            if workspace.helper and value.answer == "go_on":
                workspace.helper.retry()
        return status(workspace, conn, history, stamp)[0]


def answer_daily(workspace, request, value: DailyMore):
    """Allow one more block of checks only at the daily stop the owner saw."""
    with workspace.db.transaction() as conn:
        check_owner(workspace, conn, request, "let more job checks go on")
        stamp = now()
        history = runtime(conn, stamp)
        view, _, _ = status(workspace, conn, history, stamp)
        if value.expected_version != view["daily_more"]:
            conflict(
                "This limit changed. Look at it again before you answer.",
                details={"current_version": view["daily_more"]},
            )
        history["daily_grant"] = [stamp, view["daily_limit"]]
        conn.execute(SET_SETTING, ("matching_runtime", encode(history), stamp))
        events.record(conn, "matching_daily_answered", ("settings", "matching"))
    if workspace.helper:
        workspace.helper.retry()
    return read(workspace, request)
