"""How far the automatic checks are and how long the rest takes, from what the queue stores.

The pace is the one of the last finished checks, so it holds for any number of agents and
includes the attempts that gave no answer.
"""

from datetime import UTC, datetime
from typing import NamedTuple

from pydantic import BaseModel, Field

from ...dates import day_start, local_day
from . import CHECK_SECONDS, DAY, after

# So many of the last checks give the pace, and with fewer than these it says nothing yet.
LAST, ENOUGH = 20, 5
# A stop shorter than this many minutes is a part of the time left and not worth a word.
SHORT_STOP = 10


class JobRead(BaseModel):
    job_id: str
    title: str
    company: str
    since: str


class CheckProgress(BaseModel):
    """What a person sees of the work on all waiting jobs."""

    checked_today: int = Field(
        description="Jobs that automatic checks answered since midnight, each counted once."
    )
    reading: list[JobRead] = Field(description="The jobs being read now, one per agent.")
    goes_on: bool = Field(description="Whether the checks go on with waiting jobs by themselves.")
    ends_at: str | None = Field(
        description="About when the waiting jobs are checked, or when the daily limit stops the "
        "checks before that. Null while they stand still or too few checks give a pace."
    )
    goes_on_at: str | None = Field(
        description="When the checks go on, if the daily limit stops them at `ends_at`."
    )
    later: int = Field(description="Waiting jobs that are only tried again after `ends_at`.")


class Work(NamedTuple):
    """The waiting jobs while the checks go on, as the queue knows them."""

    begins: list[str]  # when each job can be read, "" for now and for one that is being read
    reads: int  # how many are being read: they have their places already
    places: int  # how many more the daily limit allows now
    limit: int
    taken: list[str]  # the starts that count against the limit, the oldest first


def view(conn, started, runs, work, stamp):
    """The ``CheckProgress`` of the ``started`` checks. ``work`` is None while they stand still."""
    checks = _finished(conn, started)
    midnight = day_start(local_day(stamp))
    seconds = _pace(checks, stamp) if work else None
    ends, goes_on, later = _time_left(work, seconds, stamp) if seconds else (None, None, 0)
    return {
        "checked_today": sum(end >= midnight for _, end in checks),
        "reading": [
            {"job_id": run.subject, "since": run.since, "title": title, "company": company}
            for run in runs
            for title, company in conn.execute(
                "SELECT title,company FROM jobs WHERE id=?", (run.subject,)
            )
        ],
        "goes_on": work is not None,
        "ends_at": ends,
        "goes_on_at": goes_on,
        "later": later,
    }


def _finished(conn, started):
    """The start and the end of each answered job among ``started``, in the order of their end."""
    if not started:
        return []
    starts = {}
    for at, job_id in started:
        starts.setdefault(job_id, []).append(at)
    answers = conn.execute(
        "SELECT job_id,judged_at FROM job_verdicts WHERE judged_at>=? ORDER BY judged_at",
        (started[0][0],),
    )
    return [
        (max(before), end)
        for job_id, end in answers
        if (before := [at for at in starts.get(job_id, ()) if at <= end])
    ]


def _pace(checks, stamp):
    """Seconds from one answer to the next, or None while too few ``checks`` say so.

    Where nothing ended for longer than one check can last, the checks stood still. What was
    before that is left out.
    """
    begin, count = stamp, 0
    for start, end in reversed(checks[-LAST:]):
        if after(end, CHECK_SECONDS / 60 + 1) < begin:
            break
        begin, count = min(begin, start), count + 1
    return (_seconds(checks[-1][1]) - _seconds(begin)) / count if count >= ENOUGH else None


def _time_left(work, pace, stamp):
    """When the jobs are checked, when the checks go on if the daily limit stops them before that,
    and how many jobs wait longer."""
    at = _seconds(stamp)
    taken = [_seconds(start) for start in work.taken]
    for done, begin in enumerate(sorted(work.begins)):
        if begin and _seconds(begin) > at:
            return _stamp(at), None, len(work.begins) - done
        if done >= work.reads:
            if done - work.reads >= work.places:
                opens = taken[-work.limit] + DAY * 60
                if opens > at + SHORT_STOP * 60:
                    return _stamp(at), _stamp(opens), 0
                at = max(at, opens)
            taken.append(at)
        at += pace
    return _stamp(at), None, 0


def _seconds(stamp):
    """A stored moment as a number that can be added to."""
    return datetime.fromisoformat(stamp).timestamp()


def _stamp(seconds):
    """A number of ``_seconds`` as the API writes a moment."""
    return datetime.fromtimestamp(seconds, UTC).isoformat(timespec="microseconds")
