"""The person's background for job checks: Profile without their name, contacts, employers and
schools. Whatever a title or a line says itself stays, and the person reads it before it goes.

Totals come first, since small programs add up dates badly. Then every position, project, study
and course follows with its lines. The text is the same every time while Profile stays the same,
but a job that goes on gets a month longer each month. Its lines have numbers, so that a program
can name the one it goes by.
"""

import hashlib
import json
from datetime import date, datetime
from itertools import count
from typing import NamedTuple

from ..common import any_order, encode, now
from ..dates import day_zone
from ..errors import DomainError
from ..store.operations import SET_SETTING
from .counted import Counted, counted, time_of
from .outgoing import private_words, without
from .preferences import countries

# What the owner agrees to is this form. It goes up with every new kind of fact, and the old yes
# no longer counts.
FORM = 1
# What begins the name of this form in a version.
VERSION = f"{FORM}."

_USED = {
    "work": "Skills used in regular work",
    "internship": "Skills used in internships, not in regular work",
    "student_job": "Skills used in student jobs, not in regular work",
    "volunteer": "Skills used in volunteering, not in regular work",
    "beside_study": "Skills used in jobs beside studies, not in regular work",
    "project": "Skills used in own projects, not in a job",
    "study": "Skills only from studies",
    None: "Skills named without a job or project",
}
_ALSO = {
    "internship": "internships",
    "student_job": "student jobs",
    "volunteer": "volunteering",
    "beside_study": "jobs beside studies",
    "project": "own projects",
    "study": "studies",
}
_PARTS = {
    "experience": "Positions, the newest first",
    "project": "Projects",
    "education": "Studies",
    "course": "Courses and certificates",
}


class Line(NamedTuple):
    """A line of the text. One in the person's own words has an id, and they can take it out."""

    text: str
    id: str | None = None
    goes: bool = True
    # What names it in a stored answer. Other words, also a number that has grown, are another line.
    ref: str | None = None


class Background(NamedTuple):
    """The lines that a program may get, and how many entries wait for the person's check."""

    lines: list[Line]
    unchecked: int


def _long(time):
    """How long in words: "at least 1.2 years"."""
    if not time.months:
        return "time unknown"
    # Half a tenth goes up, as people round.
    tenths = (time.months * 20 + 12) // 24
    return f"{'at least ' * time.at_least}{tenths // 10}.{tenths % 10} years"


def _end(time):
    """Until when in words."""
    return "now" if time.now else f"until {time.until or 'unknown'}"


def _when(time):
    """How long and until when: "1.8 years, until 2025"."""
    return f"{_long(time)}, {_end(time)}" if time.until else _long(time)


def _period(entry):
    """The dates of an entry as Profile has them: "2024-03 until 2025-12"."""
    dates = entry.row["dates"]
    if not dates:
        return "dates unknown"
    if dates["kind"] == "single":
        return dates["start"]
    return f"{dates['start']} until {'now' if entry.span.now else dates['end']}"


def _studies(studies):
    """Whether studies go on or ended. The dates do not say if there is a degree."""
    if any(study.span.now for study in studies):
        return "going on now"
    ends = [study.span.until for study in studies]
    return f"ended {max(ends)}" if all(ends) else "end unknown"


def _skill(skill):
    """A skill with all it was used in: "Java (0.5 years, until 2021; own projects 2.0 years)"."""
    # Studies say nothing of how long a skill was used, only when.
    times = [
        (use, _end(time) if use == "study" else _when(time)) for use, time in skill.used.items()
    ]
    said = [f"{_ALSO[use]} {when}" if at else when for at, (use, when) in enumerate(times)]
    return f"{skill.name} ({'; '.join(said)})" if said else skill.name


def _totals(facts: Counted):
    """What Profile adds up to, one line for each kind of fact."""
    if facts.country:
        yield f"Lives in: {countries()[facts.country]}"
    uses = {entry.use for entry in facts.entries if entry.row["kind"] == "experience"}
    if "work" in uses:
        yield f"Regular work, without internships and student jobs: {_long(facts.work)}"
    if uses - {"work", "volunteer"}:
        beside = " and jobs beside studies" * ("beside_study" in uses)
        yield f"Internships and student jobs{beside}, not counted above: {_long(facts.early)}"
    if "volunteer" in uses:
        yield f"Volunteering: {_long(facts.volunteering)}"
    if studies := [entry for entry in facts.entries if entry.row["kind"] == "education"]:
        yield f"Studies: {_studies(studies)}"
    for best, heading in _USED.items():
        skills = [_skill(skill) for skill in facts.skills if next(iter(skill.used), None) == best]
        if skills:
            yield f"{heading}: {', '.join(skills)}"
    if facts.languages:
        yield f"Languages: {'; '.join(facts.languages)}"


def _digest(text):
    """Identify the wording without keeping another copy of a person's lines."""
    return hashlib.sha256(text.encode()).hexdigest()


# Begins what names a line that chai counts.
COUNTED = "counted "


def _ref(source, text):
    """What names these words of a record or of a kind of total, without saying them."""
    return f"{source} {_digest(text)[:16]}"


def _taken_out(conn):
    """The ids of the lines that the person keeps here."""
    row = conn.execute("SELECT data FROM settings WHERE key='background'").fetchone()
    return set(json.loads(row[0]).get("taken_out", ())) if row else set()


def _entry(entry, private, taken_out):
    """An entry with what was done there."""
    row, kind = entry.row, entry.row["kind"]
    title = without(row["title"], private) or "(title left out)"
    yield Line(title, ref=_ref(row["id"], title))
    about = [_period(entry)]
    if kind == "experience":
        what = {"work": "regular work", "beside_study": "job beside studies"}.get(
            entry.use, entry.use.replace("_", " ")
        )
        level = entry.level and f"level {entry.level}"
        time = time_of([entry.span])
        about = [what, level, *about, time.months and _long(time)]
    about = ", ".join(filter(None, about))
    yield Line(about, ref=_ref(COUNTED + row["id"], about))
    for line_id, text in entry.lines:
        if line := without(text, private):
            words = f"- {line}"
            yield Line(words, line_id, line_id not in taken_out, _ref(line_id, words))
    if entry.skills:
        skills = f"Skills: {', '.join(entry.skills)}"
        yield Line(skills, ref=_ref(row["id"], skills))


def search_words(conn):
    """The person's own words in the background, without generated headings or dates."""
    private = private_words(conn)
    taken_out = _taken_out(conn)
    for entry in counted(conn, datetime.now(day_zone.get()).date()).entries:
        yield from entry.skills
        if entry.row["kind"] == "language":
            yield without(entry.row["title"], private)
            yield without(entry.row["narrative"], private)
        if entry.row["kind"] not in _PARTS:
            continue
        yield without(entry.row["title"], private)
        for line_id, text in entry.lines:
            if line_id not in taken_out:
                yield without(text, private)


def background(conn, today: date) -> Background:
    """Profile on a day as an agent reads it, and as the person sees it before they agree."""
    facts = counted(conn, today)
    private = private_words(conn)
    taken_out = _taken_out(conn)
    lines = [
        Line(text, ref=_ref(COUNTED + text.partition(":")[0], text)) for text in _totals(facts)
    ]
    if lines:
        lines.insert(0, Line("Totals, counted from the dates below"))
    for kind, heading in _PARTS.items():
        entries = [entry for entry in facts.entries if entry.row["kind"] == kind]
        if entries:
            lines += Line(""), Line(heading)
        for entry in entries:
            lines += Line(""), *_entry(entry, private, taken_out)
    return Background(lines, facts.unchecked)


def _today(conn):
    """The background of today."""
    return background(conn, datetime.now(day_zone.get()).date())


def numbered_references(conn) -> dict[int, str | None]:
    """Match the numbers in view, including gaps for lines the owner left out."""
    return {
        number: line.ref
        for number, line in enumerate((line for line in _today(conn).lines if line.text), 1)
        if line.goes
    }


def referred(conn) -> dict[str, str]:
    """The lines that go today by what names each in a stored answer."""
    return {
        line.ref: line.text.removeprefix("- ")
        for line in _today(conn).lines
        if line.ref and line.goes
    }


def versions(conn) -> tuple[str, str]:
    """Name the lines that go in any order, and all lines with their order, ids and ticks.

    Both change with Profile and what the person ticks, not with a new month.
    """
    lines = background(conn, date(2100, 1, 1)).lines
    text = "\n".join(line.text for line in lines if line.goes)
    # A line stays with its position, so that one under another job is another fact.
    goes = sorted(any_order(part.split("\n")) for part in text.split("\n\n"))
    return _digest(encode([FORM, *goes])), _digest(encode([FORM, *lines]))


def view(conn) -> dict:
    """The background of today as the person sees it."""
    found = _today(conn)
    number = count(1)
    lines = [
        line._replace(text=line.text and f"{next(number)} {line.text}") for line in found.lines
    ]
    return {
        "text": "\n".join(line.text for line in lines if line.goes),
        "lines": [{"text": line.text, "id": line.id, "goes": line.goes} for line in lines],
        "unchecked": found.unchecked,
    }


def numbered(text: str) -> dict[int, str]:
    """The lines of the text of ``view`` by their numbers, without the dash before a line."""
    lines = (line.partition(" ") for line in text.split("\n") if line)
    return {int(number): line.removeprefix("- ") for number, _, line in lines}


def take_out(conn, excluded: set[str]) -> bool:
    """Leave these lines out from now on, for an owner who read all of them. Return if it changed."""
    lines = {line.id for line in _today(conn).lines if line.id}
    if not excluded <= lines:
        raise DomainError(422, "unknown_line", "Name only lines of the text that you read.")
    taken_out = _taken_out(conn)
    # What was said about a line of an entry that is hidden now stays.
    kept_here = taken_out - lines | excluded
    if kept_here == taken_out:
        return False
    data = encode({"taken_out": sorted(kept_here)})
    conn.execute(SET_SETTING, ("background", data, now()))
    return True
