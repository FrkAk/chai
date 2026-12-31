"""How much of the person's plan automatic checks leave alone, and what the person says to that.

The percentages are of what is used. A limit is ``short`` up to a day and ``long`` from a week
to a month. Checks stop at ``STOP_AT`` until the window of the limit starts again, unless the
person lets them go on. After the ordinary steps through 70%, both limits stop again at 85%.
"""

from datetime import datetime, timedelta
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from ...models import Harness, Input, Since

WindowKind = Literal["short", "long"]
Reply = Literal["go_on", "stop"]

NOTICE_AT = {"short": 30, "long": 40}
STOP_AT = {"short": 30, "long": 60}
LAST_STEP = 85
# So many points under the answered step are a refill. Less can be rounding by the program.
REFILL = 20
# An older reading counts only if it was at the stop: use grows until the window starts again.
FRESH = timedelta(minutes=30)
# Programs move the reset of one window by a second or so from answer to answer.
SAME_RESET = timedelta(minutes=5)


class LimitAnswer(BaseModel):
    """What the person said about one limit, kept until its window starts again."""

    account: str | None  # a digest, never the name
    minutes: int
    resets_at: Since | None
    until: Since
    answer: Reply
    step: int  # 0 once the limit was filled up: the answer ended, its version goes on
    version: int


class LimitAnswerInput(Input):
    """The version, step and reset the person saw stop an answer to a question of the past."""

    program: Harness
    limit: WindowKind = Field(description="The name it has in the plan of matching_get.")
    until: Since = Field(description="As matching_get shows it for this limit.")
    step: int = Field(ge=30, le=LAST_STEP, description="The step the person was asked about.")
    expected_version: int = Field(
        ge=0, strict=True, description="The version of this limit, not of the settings."
    )
    answer: Reply = Field(
        description="go_on: checks go on, and each further step is asked about. "
        "stop: chai checks none by itself until the limit starts again."
    )

    @field_validator("step")
    @classmethod
    def allowed_step(cls, step):
        """Keep obsolete steps out of new answers."""
        if step != LAST_STEP and step not in range(30, 71, 10):
            raise ValueError("Send the step shown in the question.")
        return step


class PlanLimit(BaseModel):
    minutes: int | None = Field(description="How long the limit counts before it starts again.")
    used_percent: int | None = Field(description="Null while it is not known.")
    until: str | None = Field(description="When the limit starts again.")
    step: int | None = Field(description="The highest step passed, up to 85%.")
    asks: bool = Field(description="Whether to ask the person about this step now.")
    holds: bool = Field(description="Whether automatic checks wait for this limit.")
    stops_at: int = Field(description="The stop that holds or comes next.")
    goes_past: bool = Field(description="Whether the person let checks go on past stops_at.")
    answer: Reply | None
    version: int = Field(description="Send this version with the answer to this limit.")


class PlanLimits(BaseModel):
    """What a person sees of the plan. An absent limit is null, an unknown one has no percent."""

    held_by: WindowKind | None = Field(description="The limit that holds the checks longest.")
    short: PlanLimit | None = Field(description="Up to a day, usually 5 hours.")
    long: PlanLimit | None = Field(description="A week or a month.")


def step_of(kind, used):
    """The highest step that ``used`` percent has passed, or None below the first."""
    if used < NOTICE_AT[kind]:
        return None
    if used < STOP_AT[kind]:
        return NOTICE_AT[kind]
    return LAST_STEP if used >= LAST_STEP else min(int(used) // 10 * 10, 70)


def counts(kind, window, stamp):
    """Whether a reading still says something about now."""
    return (
        window.used_percent >= STOP_AT[kind]
        or datetime.fromisoformat(stamp) - window.read_at <= FRESH
    )


def is_close(first, second):
    """Whether two times are the reset of the same window."""
    return abs(datetime.fromisoformat(first) - datetime.fromisoformat(second)) <= SAME_RESET


def standing_answer(saved, account, window, stamp):
    """``saved``, unless it was given for another account or an earlier window."""
    if saved is None or saved["account"] != account or saved["until"] <= stamp:
        return None
    if window and window.resets_at and saved["resets_at"]:
        return saved if is_close(window.ends, saved["resets_at"]) else None
    return saved


def is_refilled(window, saved):
    """Whether so much less is used than at a "go on" that the provider has filled the limit up.

    It can do that early and leave the reset as it was.
    """
    return window.used_percent <= saved["step"] - REFILL


def limit_view(kind, window, saved, stamp, enabled, initial):
    """One limit as the person sees it, from its last reading and the standing answer."""
    known = window is not None and counts(kind, window, stamp)
    stopped = saved is not None and saved["answer"] == "stop"
    passed = saved["step"] if saved else 0
    # Only an old approval at 80 or 90 covers the final stop.
    if passed in (80, 90):
        passed = 70 if stopped else LAST_STEP
    step = step_of(kind, window.used_percent) if known else None
    if stopped:
        step = max(step or 0, passed)
    first = STOP_AT[kind]
    stops_at = LAST_STEP if step == LAST_STEP or (not stopped and passed >= first) else first
    over = known and window.used_percent >= stops_at
    goes_past = not stopped and passed >= LAST_STEP
    if stopped:  # it ends by itself then, whatever a later reading says
        minutes, until = saved["minutes"], saved["until"]
    elif known:
        minutes, until = window.minutes, window.ends
    else:
        minutes = until = None
    return {
        "minutes": minutes,
        "used_percent": int(window.used_percent) if known else None,
        "until": until,
        "step": step,
        "asks": bool(enabled and step and not stopped and step > passed),
        "holds": enabled and (stopped or (over and not goes_past)),
        "stops_at": stops_at,
        "goes_past": goes_past,
        "answer": saved["answer"] if passed else None,
        "version": initial + (saved["version"] if saved else 0),
    }


def limits_view(plan, answers, stamp, enabled, initial):
    """Both limits and the one that holds longest, or None while nothing is known of the plan.

    While the checks are not ``enabled``, no limit asks or holds.
    """
    stopped = {kind for kind, saved in answers.items() if saved and saved["answer"] == "stop"}
    if plan is None and not stopped:
        return None
    view = {
        kind: limit_view(kind, plan and getattr(plan, kind), saved, stamp, enabled, initial)
        if plan is None or getattr(plan, f"has_{kind}") or kind in stopped
        else None
        for kind, saved in answers.items()
    }
    holding = [kind for kind, limit in view.items() if limit and limit["holds"]]
    return view | {"held_by": max(holding, key=lambda kind: view[kind]["until"], default=None)}
