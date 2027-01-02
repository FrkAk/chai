"""Common runner results, bounded text and token accounting."""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from ..ai_runs import MOST_TOKENS
from .detection import SIGN_IN

Outcome = Literal[
    "success",
    "account_changed",
    "codex_warning",
    "pending_login",
    "pending_quota",
    "model_unavailable",
    "schema_rejected",
    "tool_violation",
    "timeout",
    "failed",
    "session_gone",
    "update_required",
]

# Keep a single replayable draft small even when a CLI prints thousands of events.
ANSWER_BYTES = 64 << 10


@dataclass(frozen=True)
class Result:
    """How a run or a login check ended; a successful run carries its ``proposal``.

    ``hold`` names the login or limit that also stopped a run with a ``tool_violation``.
    ``too_many`` says of a limit that the harness did not say the plan is used up: too many
    calls at once can be the reason.
    """

    outcome: Outcome
    detail: str = ""
    proposal: dict | None = None
    exit_code: int | None = None
    usage: dict[str, int] | None = field(default=None, compare=False)
    hold: Outcome | None = None
    too_many: bool = False
    store: str | None = field(default=None, compare=False)
    grant: tuple[str, str] | None = None
    urls: tuple[str, ...] = ()
    searches_complete: bool = False


@dataclass
class Invocation:
    """One prepared process and the decoder for its completed event stream."""

    argv: list[str]
    prompt: str
    limits: dict
    events: list | None  # None asks for the shared JSON Lines reader.
    decode: Callable[[int, list, str], Result]
    cleanup: Callable[[], None] | None = None


def answer_text(text):
    """Whether a complete answer contains text and fits the draft's byte limit."""
    return isinstance(text, str) and bool(text.strip()) and len(text.encode()) <= ANSWER_BYTES


def _violation(detail, exit_code, error):
    """``tool_violation``, keeping the login or limit named by the run's ``error``."""
    hold = error.outcome if error and error.outcome.startswith("pending_") else None
    return Result(
        "tool_violation",
        detail,
        exit_code=exit_code,
        hold=hold,
        too_many=bool(error and error.too_many),
    )


def token_counts(*inputs, cached, output):
    """Validate token counts from either program, including cached input exactly once."""
    if any(type(count) is not int or count < 0 for count in (*inputs, cached, output)):
        return None
    total = sum(inputs)
    if cached > total or total + output > MOST_TOKENS:
        return None
    return {"input_tokens": total, "cached_input_tokens": cached, "output_tokens": output}


def _mentions(text, phrases):
    """Whether ``text`` contains one of ``phrases``, ignoring case."""
    text = text.lower()
    return any(phrase in text for phrase in phrases)


def _pending_login(harness, reason, exit_code):
    """``pending_login``, naming the command that signs ``harness`` in."""
    detail = f"{reason.rstrip('.')}. Sign in with {SIGN_IN[harness]}"
    return Result("pending_login", detail, exit_code=exit_code)


def _failed(harness, exit_code, text):
    """``failed`` with the exit code and the end of the CLI's error text."""
    return Result(
        "failed", f"{harness} exited with {exit_code}: {_clip(text)}", exit_code=exit_code
    )


def _clip(text):
    """The end of a CLI's text for a detail."""
    return text.strip()[-2000:]
