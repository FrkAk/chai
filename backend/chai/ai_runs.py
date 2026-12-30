"""What the runs of an AI program that chai starts have in common, and what they used."""

import json
from datetime import date, datetime, timedelta
from typing import Literal, get_args

from pydantic import BaseModel, Field, model_validator

from .common import encode, now
from .dates import local_day
from .errors import DomainError
from .models import Harness, Input

Purpose = Literal["check_job", "read_cv", "propose_searches", "make_cv", "chat", "web_search"]
Effort = Literal["low", "medium", "high"]
# More tokens than one run can use, so a larger number is a mistake.
MOST_TOKENS = 10**9


class RunDefaults(BaseModel):
    """What a run uses for each choice the person left open."""

    models: dict[Harness, str]
    effort: Effort = Field(
        description="Default for Claude Code and Codex. Antigravity takes no separate effort."
    )


CHECK_DEFAULTS = RunDefaults(
    models={"claude": "sonnet", "codex": "gpt-6.1-terra", "antigravity": "gemini-helium-medium"},
    effort="medium",
)
OTHER_DEFAULTS = RunDefaults(
    models={"claude": "opus", "codex": "gpt-6.2-sol", "antigravity": "gemini-helium-medium"},
    effort="medium",
)


WEB_OVERRIDES = {"codex": ("gpt-6-luna", None)}


class AiRun(BaseModel):
    """A harness at work now. Its account is left out: only the owner reads that.

    For a job check, the model and the effort are those chosen now, for the next one.
    """

    purpose: Purpose
    program: Harness
    model: str | None = None
    effort: Effort | None = None
    subject: str | None = None  # the job or the application
    since: str | None = None  # when it got its text


class Choice(Input):
    """The model and the effort of one program, as the person changes them."""

    provider: Harness | None = None
    model: str | None = Field(
        default=None,
        pattern=r"^([A-Za-z0-9][A-Za-z0-9._:-]{0,59})?$",
        description="Model name, or an empty string to use the default.",
    )
    effort: Effort | Literal[""] | None = Field(
        default=None, description="An empty string uses the default."
    )

    @model_validator(mode="after")
    def check_choice(self):
        """A model and an effort belong to one program, and null is not the default."""
        for field in self.model_fields_set & {"provider", "model", "effort"}:
            if getattr(self, field) is None:
                raise ValueError(f"Omit {field} to keep its value.")
        if self.model_fields_set & {"model", "effort"} and not self.provider:
            raise ValueError("Choose a provider for the model or the effort.")
        if self.provider == "antigravity" and self.effort:
            raise ValueError("Choose the effort as part of the Antigravity model.")
        return self


def held(ws, conn):
    """Why the native service or workspace permits no work now, if so."""
    return (
        not ws.helper
        or ws.helper.stopping.is_set()
        or ws.maintenance
        or ws.demo
        or ws.discovery.providers.hold(connection=conn)
    )


def choices(data):
    """The models and the efforts in the ``data`` of a setting, null where nothing is chosen."""
    return {
        name: {program: data.get(name, {}).get(program) for program in get_args(Harness)}
        for name in ("models", "efforts")
    }


def choose(data, value: Choice):
    """Put the choice in ``value`` into the ``data`` of a setting and name what changed."""
    changed = []
    for field in ("model", "effort"):
        new, chosen = getattr(value, field), data.setdefault(f"{field}s", {})
        if new is not None and new != (chosen.get(value.provider) or ""):
            chosen[value.provider] = new or None
            changed.append(field)
    return changed


def choice(conn, purpose: Purpose, program: Harness | None) -> tuple[str | None, Effort | None]:
    """Apply the defaults independently, only once a harness is known."""
    if program is None:
        return None, None
    # Codex supplies its own web tool. The writing model may reject that tool's schema.
    if purpose == "web_search" and program in WEB_OVERRIDES:
        return WEB_OVERRIDES[program]
    checks = purpose == "check_job"
    defaults = CHECK_DEFAULTS if checks else OTHER_DEFAULTS
    key = "matching" if checks else "preparation"
    row = conn.execute("SELECT data FROM settings WHERE key=?", (key,)).fetchone()
    return effective(json.loads(row[0]) if row else {}, program, defaults)


def effective(data, program: Harness, defaults: RunDefaults) -> tuple[str, Effort | None]:
    """Resolve the saved settings or the ones about to be saved with a permission."""
    chosen = choices(data)
    model = chosen["models"][program] or defaults.models[program]
    if program == "antigravity":
        return model, None
    return model, chosen["efforts"][program] or defaults.effort


def check_shown(permission, chosen):
    """Refuse an old page before sending anything or saving its permission."""
    if (permission.model, permission.effort) != chosen:
        raise DomainError(
            409,
            "choice_changed",
            "The model or effort changed. Load the page again before you allow it.",
        )


def allowed(conn, purpose: Purpose, permission) -> tuple[str | None, Effort | None]:
    """The model and the effort of a run allowed once, unless the person was shown others."""
    chosen = choice(conn, purpose, permission.provider)
    check_shown(permission, chosen)
    return chosen


class Usage(Input):
    """The tokens of one run. The cached ones are part of ``input_tokens``."""

    input_tokens: int = Field(ge=0, le=MOST_TOKENS, strict=True)
    cached_input_tokens: int = Field(default=0, ge=0, le=MOST_TOKENS, strict=True)
    output_tokens: int = Field(ge=0, le=MOST_TOKENS, strict=True)


def count(conn, purpose: Purpose, program: Harness, usage: Usage | None):
    """Add a run that ended now to this hour. ``usage`` is None if it did not say what it used.

    The hours are in UTC and stay for 8 days: the limits of a plan are per 5 hours and per week.
    """
    stamp = now()
    row = conn.execute("SELECT data FROM settings WHERE key='ai_usage'").fetchone()
    data = json.loads(row[0]) if row else {}
    oldest = (datetime.fromisoformat(stamp) - timedelta(days=8)).isoformat()[:13]
    hours = {hour: runs for hour, runs in data.get("hours", {}).items() if hour >= oldest}
    programs = hours.setdefault(stamp[:13], {}).setdefault(purpose, {})
    before = programs.get(program, {})
    used = usage or Usage(input_tokens=0, output_tokens=0)
    added = {"runs": 1, "unreported": int(usage is None)} | used.model_dump()
    programs[program] = {name: before.get(name, 0) + value for name, value in added.items()}
    conn.execute(
        "INSERT INTO settings(key,data,updated_at) VALUES('ai_usage',?,?) ON CONFLICT(key) "
        "DO UPDATE SET data=excluded.data,updated_at=excluded.updated_at",
        (encode(data | {"hours": hours}), stamp),
    )


class RunTotal(BaseModel):
    """Runs and reported tokens for one period, including cached input once."""

    runs: int
    unreported: int
    tokens: int
    cached_input_tokens: int


class Periods(BaseModel):
    """Today is included in the seven days."""

    today: RunTotal
    week: RunTotal

    @classmethod
    def empty(cls):
        """Start both periods with no runs."""
        zero = RunTotal(runs=0, unreported=0, tokens=0, cached_input_tokens=0)
        return cls(today=zero, week=zero.model_copy())

    def add(self, counts, today):
        """Add one hour to the periods it belongs to."""
        for total in (self.week, self.today) if today else (self.week,):
            total.runs += counts["runs"]
            total.unreported += counts["unreported"]
            total.tokens += counts["input_tokens"] + counts["output_tokens"]
            total.cached_input_tokens += counts["cached_input_tokens"]


class ProgramUsage(BaseModel):
    """What one harness used for chai, in all and by kind of work."""

    program: Harness
    total: Periods
    work: dict[Purpose, Periods]


class AIUsage(BaseModel):
    """The harnesses that ran in the last seven local days."""

    programs: list[ProgramUsage]


def used(conn, stamp) -> AIUsage:
    """Group UTC hours by the local day on which each hour began."""
    row = conn.execute("SELECT data FROM settings WHERE key='ai_usage'").fetchone()
    hours = json.loads(row[0]).get("hours", {}) if row else {}
    today = local_day(stamp)
    first = (date.fromisoformat(today) - timedelta(days=6)).isoformat()
    programs = {}
    for hour, work in hours.items():
        day = local_day(f"{hour}:00:00+00:00")
        if not first <= day <= today:
            continue
        for purpose, runs in work.items():
            for name, counts in runs.items():
                if name not in programs:
                    programs[name] = ProgramUsage(program=name, total=Periods.empty(), work={})
                program = programs[name]
                if purpose not in program.work:
                    program.work[purpose] = Periods.empty()
                program.total.add(counts, day == today)
                program.work[purpose].add(counts, day == today)
    return AIUsage(programs=[programs[name] for name in get_args(Harness) if name in programs])
