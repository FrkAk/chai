"""Owner settings and runner operations for automatic job judging."""

from fastapi import Request

from ...assistant import plan
from ...jobs.judging import queue, settings
from ..responses import Matching, MatchingInput, MatchingPaused, MatchingReported
from .operation import OWNER, WRITE, WS, operation


@operation("GET /matching", access=OWNER, tags=["matching"])
def matching_get(ws: WS, request: Request) -> Matching:
    """Read automatic judging settings, who checks jobs and why judging is on hold.

    The first password sets version 1 for an empty workspace. A missing setting has
    version 0. While waiting, before_start lists the collection version and enabled
    source IDs and versions. Keep this snapshot with the choices you show.
    """
    return settings.read(ws, request)


@operation("PATCH /matching", access=OWNER, tags=["matching"])
def matching_update(ws: WS, request: Request, body: settings.MatchingUpdate) -> Matching:
    """Start looking, change job checks, stop (enabled false) or revoke (allowed false).

    Send expected_version. First time, add start from before_start. For checks add
    enabled and allowed true, provider, account, login_version, daily_limit and
    agreed (person_version, model and effort as shown). Send limit alone.
    """
    if body.limit:
        return settings.answer_limit(ws, request, body.limit)
    return settings.update(ws, request, body)


@operation("POST /matching/daily-more", access=OWNER, tags=["matching"])
def matching_daily_more(ws: WS, request: Request, body: settings.DailyMore) -> Matching:
    """Let checks go on once past the daily stop shown in matching_get."""
    return settings.answer_daily(ws, request, body)


@operation("POST /matching/retry", access=OWNER, tags=["matching"])
def matching_retry(ws: WS, request: Request, body: settings.MatchingAsk | None = None) -> Matching:
    """Look for waiting jobs now, and start chai's own checking again after it failed.

    Without a job, resume after a Codex warning. Name a job to have it checked first.
    What stops its check is the error code.
    """
    settings.ask(ws, request, body)
    if ws.helper:
        ws.helper.retry()
    return settings.read(ws, request)


@operation("POST /matching/next", access=WRITE, mcp=False, tags=["matching"])
def matching_next(ws: WS, body: queue.MatchingNext) -> MatchingInput | MatchingPaused:
    """Take one job for automatic judging or learn why the runner must wait.

    On check_cli verify the subscription and the account digest, then echo the
    permission ID as ready. Only a current permission releases a job and counts
    toward the rolling 24-hour limit.
    """
    answer = queue.next_job(ws, body.ready)
    # While a limit holds the checks, only a new reading can end the wait early.
    limited = answer["wait"] in ("check_cli", "quota_reserved", "pending_quota")
    if body.ready is None and limited:
        plan.read(ws, answer["harness"], permission=answer["permission"])
    return answer


@operation("POST /matching/report", access=WRITE, mcp=False, tags=["matching"])
def matching_report(ws: WS, body: queue.MatchingReport) -> MatchingReported:
    """Report the chosen CLI's status with a matching token.

    Echo the permission ID on each report and include the job and handout IDs for a run.
    Login, quota, missing CLI and unsent reports return the slot.
    """
    return queue.report(ws, body)
