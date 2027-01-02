"""Answers about a job, in the form of ``jobs_judge`` and of a run of ``chai match``, and the
owner's yes to a harness."""

from chai.common import now
from chai.demo.postings import NOTHING_STATED
from chai.jobs.judging.person import person

REASON = "Days only, as you wish."


def person_version(ws):
    """What names all that is known of the owner now, for an answer that read it."""
    with ws.db.connect() as conn:
        return person(conn)["person_version"]


def say_yes(ws, provider="claude", account="owner@example.org", workspace=None):
    """The one yes to a harness with this account, as PATCH /ai saves it."""
    yes = {"account": account, "workspace": workspace, "at": now()}
    ws.set_settings("harnesses", ws.get_settings("harnesses")["data"] | {provider: yes})


def answered(verdict, *points, broken=None, reason=REASON, ad=None):
    """Build the same numbered answer for a connected agent and an automatic check."""
    rows = []
    for quote, meets, *details in points:
        number, how = details + [None, ""][len(details) :]
        rows.append(
            {
                "asks": quote,
                "quote": quote,
                "meets": meets,
                "how": how,
                "facts": [number] if number else [],
            }
        )
    return {
        "points": rows,
        "rules_out": [{"quote": broken[0], "line": broken[1]}] if broken else [],
        "highlights": [],
        "check": [],
        "ad": ad or NOTHING_STATED,
        "score": {"fits": 90, "maybe": 60, "no_fit": 10}[verdict],
        "verdict": verdict,
        "reason": reason,
    }
