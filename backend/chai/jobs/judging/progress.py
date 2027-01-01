"""How far the automatic checks are and how long the rest takes, from what the queue stores.

The pace is the one of the last finished checks, so it holds for any number of agents and
includes the attempts that gave no answer.
"""

from datetime import UTC, datetime
from typing import NamedTuple

from pydantic import BaseModel, Field

from ...dates import day_start, local_day
from . import DAY, after

# A stop of up to so many minutes is part of the work: a check that gives no answer, a rest after
# an edit, one more try or a place that opens soon. After a longer one the work begins anew.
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
    later: int = Field(
        description="Waiting jobs left at `ends_at`: they are tried again later, or the daily "
        "limit stops them."
    )


class Work(NamedTuple):
    """The waiting jobs while the checks go on, as the queue knows them."""

    begins: list[str]  # when each job can be read, "" for now and for one that is being read
    reads: int  # how many are being read: they have their places already
    places: int  # how many more the daily limit allows now
    limit: int
    taken: list[str]  # the starts that count against the limit, the oldest first


def view(conn, started, runs, work, stamp):
    """The ``CheckProgress`` of the ``started`` checks. ``work`` is None while they stand still."""
    midnight = day_start(local_day(stamp))
    # Not from job_verdicts: an answer of the person's own agent can have replaced it there.
    answers = conn.execute(
        "SELECT created_at,job_id FROM events WHERE created_at>=? AND kind='job_judged' "
        "AND payload->>'automatic' ORDER BY created_at",
        (min([midnight, *started[:1]]),),
    ).fetchall()
    seconds = _pace(started, [at for at, _ in answers], stamp) if work else None
    ends, goes_on, later = _time_left(work, seconds, stamp) if seconds else (None, None, 0)
    return {
        "checked_today": len({job_id for at, job_id in answers if at >= midnight}),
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


def _pace(started, answers, stamp):
    """Seconds from one of the last 20 answers to the next, or None before there are 5.

    Only those since the last long stop count, as what was before it says nothing of now.
    """
    begin = stamp
    for start in reversed(started):
        if after(start, SHORT_STOP) < begin:
            break
        begin = start
    marks = [begin, *(at for at in answers if at > begin)][-21:]
    steps = len(marks) - 1
    return (_seconds(marks[-1]) - _seconds(marks[0])) / steps if steps >= 5 else None


def _time_left(work, pace, stamp):
    """When the jobs are checked or a long stop comes, when the checks go on if that is the daily
    limit, and how many jobs are left then."""
    at = _seconds(stamp)
    taken = [_seconds(start) for start in work.taken]
    for done, begin in enumerate(sorted(work.begins)):
        full = done >= work.reads + work.places
        opens = taken[-work.limit] + DAY * 60 if full else at
        start = max(at, opens, _seconds(begin) if begin else at)
        if start > at + SHORT_STOP * 60:
            return _stamp(at), _stamp(opens) if start == opens else None, len(work.begins) - done
        if done >= work.reads:
            taken.append(start)
        at = start + pace
    return _stamp(at), None, 0


def _seconds(stamp):
    """A stored moment as a number that can be added to."""
    return datetime.fromisoformat(stamp).timestamp()


def _stamp(seconds):
    """A number of ``_seconds`` as the API writes a moment."""
    return datetime.fromtimestamp(seconds, UTC).isoformat(timespec="microseconds")
