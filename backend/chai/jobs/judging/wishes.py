"""The jobs whose check the owner asked for: wishes in the queue of the automatic checks.

What became of a wish is worked out at each read, so none stays because a runner went away.
"""

import json
from operator import itemgetter
from typing import Literal, NamedTuple

from ...common import encode
from . import CHECK_SECONDS, DAY, after


class Wish(NamedTuple):
    """One wish: ``answered`` has its opinion, but the runner has not reported its run yet."""

    id: str
    judged_at: str | None
    state: Literal["waiting", "running", "answered", "failed"]


def wishes(conn, asked, stamp) -> list[Wish]:
    """The wishes of ``asked`` that still hold, in the order of the presses."""
    if not asked:
        return []
    jobs = conn.execute(
        "SELECT j.id,j.triage='new' AND v.kept_at IS NULL AS open,v.judged_at "
        "FROM json_each(?) a JOIN jobs j ON j.id=a.key LEFT JOIN job_verdicts v ON v.job_id=j.id "
        "ORDER BY a.value->>'at'",
        (encode(asked),),
    ).fetchall()
    # A check that is a minute late has ended, or its runner is gone.
    day, late = after(stamp, -DAY), after(stamp, -CHECK_SECONDS / 60 - 1)
    found = []
    for job_id, is_open, judged_at in jobs:
        at, before, handed, failed = itemgetter("at", "before", "handed", "failed")(asked[job_id])
        judged = judged_at and judged_at != before
        if at <= day:
            continue
        if handed and handed > late and not failed:
            state = "answered" if judged else "running"
        elif judged or not is_open:
            continue
        else:
            state = "failed" if handed else "waiting"
        found.append(Wish(job_id, judged_at, state))
    return found


def _last_asked(conn, job_id):
    """The owner's wish if the last check of the job is its own, not a later automatic one."""
    return conn.execute(
        "SELECT a.value->>'before' AS before,a.value->>'refused' AS refused "
        "FROM settings s,json_each(s.data,'$.asked') a WHERE s.key='matching_runtime' "
        "AND a.key=?1 AND a.value->>'handed'=(SELECT max(r.value->>0) "
        "FROM json_each(s.data,'$.started') r WHERE r.value->>1=?1)",
        (job_id,),
    ).fetchone()


def note_refusal(conn, job_id, runner):
    """Remember that chai refused what ``runner`` made of a job the owner asked for.

    The AI has read the ad then: its run is over, whatever else it met.
    """
    if _last_asked(conn, job_id):
        conn.execute(
            "UPDATE settings SET data=json_set(data,?,json('true')) "
            "WHERE key='matching_runtime' AND json_extract(data,?)=?",
            (f'$.asked."{job_id}".refused', f'$.pending."{job_id}"[0]', runner),
        )


def keeps_opinion(conn, item):
    """Whether ``item`` stands in for a refused answer about a job that the owner asked to have
    checked again: then the earlier opinion says more."""
    wish = _last_asked(conn, item.job_id)
    return bool(wish and wish["before"] and wish["refused"])


def any_open(conn, stamp):
    """Whether a check that the owner asked for waits or runs, also while automatic checks are
    off. A run is over at its report: ending it at the opinion would lose what it used."""
    row = conn.execute(
        "SELECT json_extract(data,'$.asked') FROM settings WHERE key='matching_runtime'"
    ).fetchone()
    asked = json.loads(row[0]) if row and row[0] else {}
    return any(wish.state != "failed" for wish in wishes(conn, asked, stamp))
