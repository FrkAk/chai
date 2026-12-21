"""All that a job check gets of the person, and the one version that names it.

The owner allows a version and a run is started with it, so both compare all of it. An answer
is compared only in what can make it wrong. Whatever else goes one day belongs into ``person``.
"""

import hashlib
import json

from ...career import background
from ...career.outgoing import ad_text, job_facts, preference_lines, private_words, without
from ...career.preferences import spoken_languages
from ...common import any_order, encode
from ...errors import DomainError
from ...language_signals import spoken_line

# An edit to a dismissal reason does not change dismissed_by. Check its author too.
_EXAMPLES = """
SELECT j.title,v.verdict,
 CASE WHEN v.kept_at IS NULL THEN 'dismissed' ELSE 'kept' END AS decision,
 CASE WHEN v.kept_at IS NULL THEN j.dismissed_reason ELSE '' END AS reason
FROM job_verdicts v JOIN jobs j ON j.id=v.job_id
WHERE ((v.verdict='no_fit' AND j.triage!='dismissed'
 AND EXISTS(SELECT 1 FROM events e WHERE e.job_id=j.id AND e.kind='verdict_kept'
  AND e.actor='owner' AND e.created_at>=v.kept_at))
 OR (v.verdict IN ('fits','maybe') AND j.triage='dismissed' AND j.dismissed_by='owner'))
 AND NOT EXISTS(SELECT 1 FROM events e WHERE e.job_id=j.id AND e.kind='job_edited'
  AND e.created_at>=coalesce(v.kept_at,j.dismissed_at) AND e.actor IS NOT 'owner'
  AND json_extract(e.payload,'$.fields[0]')='dismissed_reason')
ORDER BY coalesce(v.kept_at,j.dismissed_at) DESC,j.id LIMIT 8
"""


def _name(part):
    """Identify a part of what goes. Only the first two determine whether a stored verdict is current."""
    return hashlib.sha256(encode(part).encode()).hexdigest()[:16]


def _background_name(part):
    """The same for the background, with the form of its text in front."""
    return background.VERSION + _name(part)[: 16 - len(background.VERSION)]


def person(conn, *, preview=False) -> dict:
    """The job check input, or what the person can choose to share."""
    return _inputs(conn, preview)[0]


def _inputs(conn, preview):
    """The lines on the search, earlier decisions and the version that also names Profile.

    The version names the lines on the search with the languages, the background as
    it goes, and the rest: the decisions and all lines of Profile with their ticks. It changes with
    what is said, not with a job that has gone on for a month more, and the first two not with
    the order of the lines. The lines on the search count as they go to a check and as they
    stand, contacts included: a program with a key of its own reads them so.
    """
    private = private_words(conn)
    sections = dict(conn.execute("SELECT section,items FROM preference_sections").fetchall())
    facts = job_facts(sections["facts"], private)
    selected = []
    if facts:
        from .settings import _load

        selected = _load(conn)[0]["allowed"].get("facts", [])
    allowed = [text for key, text in facts.items() if key in selected]
    told = {
        "looking_for": preference_lines(sections["looking_for"], private),
        "ruled_out": preference_lines(sections["ruled_out"], private),
        "examples": [
            dict(row)
            | {
                "title": ad_text(row["title"], private)[:80],
                "reason": without(row["reason"], private, wishes=True),
            }
            for row in conn.execute(_EXAMPLES)
        ],
    }
    written = [
        [item["text"] for item in json.loads(sections[name])]
        for name in ("looking_for", "ruled_out")
    ]
    goes, lines = background.versions(conn)
    parts = (
        _name(
            [
                *map(any_order, (*written, told["looking_for"], told["ruled_out"])),
                spoken_line(spoken_languages(conn)),
            ]
        ),
        _background_name([goes, any_order(allowed)] if allowed else goes),
        _name([told["examples"], lines, list(facts)]),
        # A reorder must not bind an incoming number to a different line. It need
        # not put jobs back in the queue or invalidate already stored references.
        _name([lines, told["looking_for"], allowed, told["ruled_out"]])[:12],
    )
    if preview:
        told["facts"] = [
            {"id": key, "text": text, "goes": key in selected} for key, text in facts.items()
        ]
    else:
        told["looking_for"].extend(allowed)
    # Withdrawing these optional facts alone must not trigger another run. Reads
    # still compare the full version, since the reason can repeat a withdrawn fact.
    without_facts = f"{parts[0]}-{_background_name(goes)}" if allowed else None
    return told | {"person_version": "-".join(parts)}, without_facts


def search_lines(numbers, looking_for, ruled_out):
    """Continue the numbers of Profile through the wishes and allowed facts."""
    return dict(enumerate(looking_for + ruled_out, max(numbers, default=0) + 1))


def went(read: str) -> str:
    """The parts of a version that an answer rests on, as it is stored with the answer."""
    return "-".join(read.split("-")[:2])


def still_so(conn) -> str:
    """The search and background as a check would receive them now."""
    return went(person(conn)["person_version"])


def _changed():
    """Refuse with the one step that helps."""
    return DomainError(
        409,
        "person_changed",
        "The owner's profile, search preferences or earlier decisions changed. "
        'Call workspace_context with include ["background"] for the text and its '
        "person_version. Then judge again the jobs that were not saved, from that text.",
    )


def check_yes(conn, read: str) -> set[str]:
    """Refuse a yes to anything else than all that is true now."""
    seen = person(conn, preview=True)
    if seen["person_version"] != read:
        raise DomainError(
            409,
            "person_changed",
            "Your profile, wishes or decisions changed. Read what goes again.",
        )

    return {fact["id"] for fact in seen["facts"]}


def check_answer(conn, read: str, numbered: bool):
    """Refuse an answer whose words can be wrong now, or must not be kept.

    That is so if the lines on the search or the background changed as they went. Decisions about
    other jobs and lines that do not go take nothing from it. ``check_new`` is for a decision
    about the job itself.
    """
    told, without_facts = _inputs(conn, False)
    current = told["person_version"]
    if went(read) != went(current) or (numbered and read.split("-")[3:] != current.split("-")[3:]):
        raise _changed()
    return told, without_facts
