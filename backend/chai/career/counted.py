"""What chai counts from Profile: how long, with which skills and languages.

Plain code counts, no AI is asked, and what Profile does not say stays unknown. ``background.py``
writes the result down for an AI program.
"""

import json
import re
from datetime import date
from typing import Any, Literal, NamedTuple, get_args

from ..common import comparable
from ..language_signals import NAMES, fold, language_name
from .models import Counts, Level
from .outgoing import OUTGOING, OUTGOING_LINE, folded, private_words, without
from .preferences import settings_record
from .records import employment_of

Use = Literal[Counts, "project", "study", "named"]
_USES = (*get_args(Counts), "project", "study")


class Time(NamedTuple):
    """How long, to the month, and until which year. What the dates do not say is None."""

    months: int | None
    # Some dates have no month or are missing: these months are sure, there can be more.
    at_least: bool = False
    until: int | None = None
    now: bool = False


class _Span(NamedTuple):
    """The months of one entry that are sure, counted from year 0."""

    months: frozenset[int] | None
    rough: bool
    until: int | None
    now: bool


class Skill(NamedTuple):
    """A skill, with its time in each kind of work, regular work first. Empty is none."""

    name: str
    used: dict[Use, Time]


class Entry(NamedTuple):
    """An entry of Profile as it counts. Only its skills are without contacts."""

    row: dict[str, Any]
    use: Use
    # Of regular work, where the person says one.
    level: Level | None
    span: _Span
    skills: list[str]
    # Its own words, each line with its id.
    lines: list[tuple[str, str]]


class Counted(NamedTuple):
    """What Profile adds up to on a day."""

    country: str
    work: Time
    early: Time
    volunteering: Time
    skills: list[Skill]
    # What Profile says of each, then the names of the others ticked in the preferences.
    languages: list[str]
    # The newest first.
    entries: list[Entry]
    unchecked: int


def _month(text, missing):
    """A month since year 0. ``missing`` stands for the month of a date that has only a year."""
    return int(text[:4]) * 12 + (int(text[5:]) - 1 if len(text) > 4 else missing)


def _this_month(today):
    """The month of a day since year 0."""
    return today.year * 12 + today.month - 1


def span_of(dates, today):
    """The sure months of an entry's dates, or None for one that has not begun."""
    if not dates:
        return _Span(None, False, None, False)
    this_month = _this_month(today)
    # Without its month, a year counts from the sure side.
    start = dates["start"]
    if _month(start, 0) > this_month:
        return None
    if dates["kind"] == "single":
        return _Span(None, False, int(start[:4]), False)
    end = dates.get("end")
    now = not end or _month(end, 0) >= this_month
    last = min(_month(end, 0), this_month) if end else this_month
    rough = len(start) == 4 or bool(end and len(end) == 4)
    return _Span(frozenset(range(_month(start, 11), last + 1)), rough, last // 12, now)


def studied(rows, today) -> set[int]:
    """Every month in which the person can have studied. ``rows`` are the entries that may be
    used where this counts, because the number of years tells of a study that is kept back.
    """
    months = set()
    for row in rows:
        dates = json.loads(row["dates"] or "null")
        if row["kind"] == "education" and dates and dates["kind"] == "period":
            end = dates.get("end")
            last = _month(end, 11) if end else _this_month(today)
            months.update(range(_month(dates["start"], 0), last + 1))
    return months


def counts_as(row, metadata, dates, study: set[int], today) -> Counts:
    """What a job counts as. A title like "Research Assistant" does not say that a job was held
    beside a ``study``, so only the person can make one that lies inside it regular work.
    """
    use = employment_of(row, metadata)
    if use != "work" or metadata.get("employment_kind") == "work" or not dates:
        return use
    now = _this_month(today)
    end = dates["start"] if dates["kind"] == "single" else dates.get("end")
    ends = _month(dates["start"], 11), min(_month(end, 0), now) if end else now
    return "beside_study" if {*range(min(ends), max(ends) + 1)} <= study else use


def time_of(spans):
    """All spans together. A month in two jobs counts once."""
    months = frozenset().union(*(span.months or () for span in spans))
    ends = [span.until for span in spans if span.until]
    if not months and spans:
        return Time(months=None, until=max(ends, default=None), now=any(s.now for s in spans))
    return Time(
        months=len(months),
        at_least=any(span.rough or span.months is None for span in spans),
        until=max(ends, default=None),
        now=any(span.now for span in spans),
    )


def _skills(entries, jobs):
    """Every skill with the time in each kind of work whose entries have it."""
    checked = {job.row["id"]: job.use for job in jobs if job.row["verified"]}
    used = {}
    for entry in entries:
        # Keep the project's own lines but infer no kind of work from a withheld job.
        job_id = entry.row["job_id"]
        use = checked.get(job_id) if job_id else entry.use
        if use is None:
            continue
        for name in entry.skills:
            _, spans = used.setdefault(comparable(name), (name, {}))
            if use != "named":
                spans.setdefault(use, []).append(entry.span)
    skills = [
        Skill(name, {use: time_of(spans[use]) for use in _USES if use in spans})
        for name, spans in used.values()
    ]

    def rank(skill):
        """Regular work first, then the longest time."""
        for use, time in skill.used.items():
            return _USES.index(use), -(time.months or 0)
        return len(_USES), 0

    return sorted(skills, key=rank)


def languages_in(title) -> set[str]:
    """The code of each language that a title of Profile names, also beside a level."""
    words = re.findall(r"[^\W\d_]+", title)
    # ``folded`` also reads "Franzoesisch", but takes the "ue" of "Portuguese" for an umlaut.
    codes = {NAMES.get(fold(word)) or NAMES.get(folded(word)[0]) for word in words}
    return codes - {None}


def _languages(entries, ticked, private):
    """The languages in the person's own words, then those that only the preferences name."""
    said, named = [], set()
    for entry in entries:
        if entry.row["kind"] == "language":
            text = ", ".join(filter(None, (entry.row["title"], entry.row["narrative"])))
            said.append(without(text, private))
            named |= languages_in(entry.row["title"])
    return [*filter(None, said), *(language_name(code) for code in ticked if code not in named)]


def _read(conn, private, today):
    """The entries that may be counted, newest first."""
    lines = {}
    # A line that a program added and nobody approved proves nothing.
    for entry_id, line_id, text in conn.execute(
        "SELECT k.id,c.id,c.text FROM claims c JOIN knowledge k ON k.id=c.knowledge_id "
        f"WHERE c.visibility='visible' AND {OUTGOING_LINE} ORDER BY c.position,c.created_at,c.id"
    ):
        lines.setdefault(entry_id, []).append((line_id, text))
    entries = []
    rows = conn.execute(
        "SELECT k.id,k.kind,k.job_id,k.verified,k.title,k.organization,k.dates,k.skills,"
        "k.narrative,k.metadata "
        f"FROM knowledge k WHERE k.visibility='visible' AND {OUTGOING} "
        "ORDER BY k.position,k.created_at,k.id"
    ).fetchall()
    study = studied(rows, today)
    for row in rows:
        row = dict(row)
        row["dates"] = json.loads(row["dates"] or "null")
        span = span_of(row["dates"], today)
        if span is None:
            continue
        kind = row["kind"]
        level = None
        if kind == "experience":
            metadata = json.loads(row["metadata"])
            use = counts_as(row, metadata, row["dates"], study, today)
            stated = metadata.get("job_level")
            level = stated if use == "work" and stated in get_args(Level) else None
        else:
            use = {"project": "project", "education": "study", "course": "study"}.get(kind, "named")
        tags = json.loads(row["skills"]) or [row["title"]] * (kind == "skill")
        skills = [name for tag in tags if (name := without(tag, private))]
        said = [(row["id"], row["narrative"]), *lines.get(row["id"], [])]
        entries.append(Entry(row, use, level, span, skills, said))
    entries.sort(
        key=lambda e: (
            e.span.now,
            e.span.until or 0,
            max(e.span.months or [0]),
            (e.row["dates"] or {}).get("start", ""),
        ),
        reverse=True,
    )
    return entries


def counted(conn, today: date) -> Counted:
    """Count Profile on a day."""
    private = private_words(conn)
    entries = _read(conn, private, today)
    jobs = [entry for entry in entries if entry.row["kind"] == "experience"]
    settings = settings_record(conn)
    return Counted(
        country=settings["country"],
        work=time_of([job.span for job in jobs if job.use == "work"]),
        early=time_of([job.span for job in jobs if job.use not in ("work", "volunteer")]),
        volunteering=time_of([job.span for job in jobs if job.use == "volunteer"]),
        skills=_skills(entries, jobs),
        languages=_languages(entries, settings["spoken_languages"], private),
        entries=entries,
        unchecked=conn.execute(
            f"SELECT count(*) FROM knowledge k WHERE k.visibility='visible' AND NOT {OUTGOING}"
        ).fetchone()[0],
    )
