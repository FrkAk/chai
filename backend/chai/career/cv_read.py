"""Read proposed facts beside the lines the owner allowed the model to see."""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Required, TypedDict

from ..common import clean_line, cv_lines, unique_keys
from .models import CareerDates, Employment, EntryKind, Input
from .outgoing import contacts

SCHEMA = Path(__file__).with_name("cv.schema.json")
_MARK = re.compile(r"\[(?:name|email|phone|link|removed)\]", re.IGNORECASE)


class Cited(Input):
    text: str
    lines: list[int]


class Fact(Cited):
    id: str


class Skill(Input):
    name: str
    lines: list[int]


class Language(Skill):
    level: str | None


class Entry(Input):
    id: str
    kind: Literal["experience", "project", "education", "course", "award", "publication", "other"]
    title: str
    organization: str | None
    place: str | None
    employment: Employment | Literal["not_a_job"]
    start: str | None
    end: str | None
    current: bool
    facts: list[Fact]
    skills: list[Skill]
    lines: list[int]
    unsure: str | None


class ReadingQuestion(Input):
    about: str
    question: str
    why: str


class Reading(Input):
    """Check the closed answer even when a harness received the schema."""

    headline: str | None
    location: str | None
    looks_for: list[Cited]
    entries: list[Entry]
    languages: list[Language]
    other_skills: list[Skill]
    other_facts: list[Fact]
    questions: list[ReadingQuestion]


class CVProfile(TypedDict, total=False):
    name: str
    headline: str
    email: str
    phone: str
    location: str
    links: list[dict[str, str]]


@dataclass
class Proposal:
    """A proposed fact with the available lines from the old CV."""

    text: str
    lines: list[int]
    missing: bool
    id: str


class CVEntry(TypedDict, total=False):
    id: str
    kind: Required[EntryKind]
    title: str
    organization: str
    location: str
    dates: CareerDates
    employment: Employment
    skills: list[str]
    skill_lines: dict[str, list[int]]
    facts: list[Proposal]
    unsure: str


@dataclass
class Row[T]:
    """The proposal and the lines that can be shown beside it."""

    values: T
    lines: set[int]
    marks: set[str]


@dataclass
class Preview:
    """A proposal for confirmation alongside the original lines."""

    profile: Row[CVProfile]
    entries: list[Row[CVEntry]]
    lines: dict[int, str]
    unused: dict[int, str]
    questions: list[ReadingQuestion]
    looks_for: list[Cited]


def numbered(text: str, *, prepared=False) -> str:
    """Number the exact lines to place between the prompt markers."""
    lines = text.split("\n") if prepared else cv_lines(text).values()
    return "\n".join(f"{i}: {line}" for i, line in enumerate(lines, 1))


def _profile(answer, original, lines, used, used_by_skills):
    """Locate the two unnumbered fields locally. A street stays on this computer."""
    profile = Row({}, set(), set())
    rest = lines.copy()
    for key, limit in (("headline", 500), ("location", 300)):
        value = (getattr(answer, key) or "").strip()
        if not value:
            continue
        if len(value) <= limit and not _MARK.search(value):
            whole = re.compile(r"(?<!\w)" + re.escape(value) + r"(?!\w)")
            for i, line in lines.items():
                if whole.search(_MARK.sub(" ", line)) and whole.search(original[i]):
                    profile.values[key] = value
                    profile.lines.add(i)
                    rest[i] = whole.sub(" ", rest[i], count=1)
                    break
        if key not in profile.values:
            profile.marks.add("invalid_" + key)

    for i, line in lines.items():
        before, hidden, _ = line.partition("[removed]")
        if i in used or re.search(r"\w", _MARK.sub("", before)) and i not in profile.lines:
            break
        if not hidden:
            continue
        source = original[i] + "\n" + original.get(i + 1, "")
        for start, stop, kind in contacts(source, []):
            if kind != "address" or start >= len(original[i]):
                continue
            city = profile.values.get("location")
            end = stop
            if city:
                match = re.match(r"[ ,\n]*" + re.escape(city) + r"(?!\w)", source[stop:])
                if not match or i + source[: stop + match.end()].count("\n") not in profile.lines:
                    rest[i] = source[start:stop] + " " + rest[i]
                    break
                end += match.end()
            place = re.sub(r",?\n,? *", ", ", source[start:end])
            if len(place) <= 300:
                profile.values["location"] = place
                profile.marks.discard("invalid_location")
                profile.lines.update(range(i, i + source[:end].count("\n") + 1))
            break
        break
    used = used | used_by_skills
    unused = {}
    for i, line in rest.items():
        left = " ".join(_MARK.sub(" ", line).split()).strip(" ,;:|·•")
        if i not in used and any(c.isalnum() for c in left):
            unused[i] = original[i] if _MARK.search(line) and i not in profile.lines else left
    return profile, unused


def _shortened(employer, line, original):
    """Whether one word of the name was taken out right beside ``employer``, not the whole name."""
    name = re.escape(employer)
    beside = rf"\[name\][ &+-]*{name}|{name}[ &+-]*\[name\]"
    line = re.sub(beside, lambda match: match[0].replace("[name]", "\0"), line)
    # Between two other marks the copy and the original are the same.
    return any(
        "\0" in part and re.search(re.escape(part).replace("\0", r"[\w-]+"), f"\n{original}\n")
        for part in _MARK.split(f"\n{line}\n")
    )


def check(text: str, raw: str, *, sent: str) -> Preview:
    """Resolve citations against the visible copy. The owner checks each fact."""
    try:
        answer = Reading.model_validate(json.loads(raw, object_pairs_hook=unique_keys), strict=True)
    except ValueError, RecursionError:
        raise ValueError("malformed_answer") from None
    original = cv_lines(text)
    lines = dict(enumerate(sent.split("\n"), 1))
    visible = {i: _MARK.sub(" ", line) for i, line in lines.items()}
    available = {i for i, line in visible.items() if line.strip()}
    entries = []
    used = set()
    used_by_skills = set()

    def add(kind, title, ids, facts=(), skills=()):
        """Resolve citations by number, preserving each fact even when its evidence fails."""
        cited = set(ids) & available
        row = Row({"kind": kind, "facts": []}, cited, set())
        entries.append(row)
        if kind != "skill" and (not cited or len(cited) != len(ids)):
            row.marks.add("missing_lines")
        title = clean_line(title)
        if title and len(title) <= 300 and not _MARK.search(title):
            row.values["title"] = title
        else:
            row.marks.add("invalid_title")
        for fact in facts:
            words = clean_line(fact.text)
            if not words or len(words) > 5000 or _MARK.search(words):
                row.marks.add("invalid_highlights")
                continue
            numbers = sorted(set(fact.lines) & available)
            missing = not numbers or len(numbers) != len(fact.lines)
            row.values["facts"].append(Proposal(words, numbers, missing, fact.id))
            cited.update(numbers)
        names: dict[str, tuple[str, set[int]]] = {}
        for skill in skills:
            name = clean_line(skill.name)
            key = name.casefold()
            numbers = set(skill.lines) & available
            if (
                not 1 <= len(name) <= 200
                or _MARK.search(name)
                or (len(names) >= 200 and key not in names)
                or (
                    any(k in {"email", "link"} for _, _, k in contacts(name, ()))
                    and not any(name in visible[i] for i in numbers)
                )
            ):
                row.marks.add("invalid_skills")
                continue
            names.setdefault(key, (name, set()))[1].update(numbers)
            used_by_skills.update(numbers)
        if names:
            skill_lines = {name: sorted(numbers) for name, numbers in names.values()}
            row.values.update(skills=list(skill_lines), skill_lines=skill_lines)
        (used_by_skills if kind == "skill" else used).update(cited)
        return row

    for item in answer.entries:
        row = add(
            "fact" if item.kind == "other" else item.kind,
            item.title,
            item.lines,
            item.facts,
            item.skills,
        )
        row.values["id"] = item.id
        for key, value in (("organization", item.organization), ("location", item.place)):
            if value := clean_line(value or ""):
                if len(value) <= 300 and not _MARK.search(value):
                    row.values[key] = value
                    if key == "organization" and any(
                        _shortened(value, lines[i], original[i])
                        for i in available.intersection(item.lines)
                    ):
                        row.marks.add("same_title_employer")
                else:
                    row.marks.add("invalid_" + key)
        if item.kind == "experience" and item.employment != "not_a_job":
            row.values["employment"] = item.employment
        if item.unsure:
            row.values["unsure"] = clean_line(item.unsure)
        if item.start or item.end or item.current:
            try:
                row.values["dates"] = CareerDates(
                    kind="period" if item.end or item.current else "single",
                    start=item.start,
                    end=item.end or None,
                    current=item.current,
                )
            except ValueError:
                row.marks.add("invalid_dates")

    if answer.other_facts:
        # A "fact" entry sends its title as a skill. This heading is only a container.
        add(
            "other",
            "From my old CV",
            sorted({i for f in answer.other_facts for i in f.lines}),
            answer.other_facts,
        )
    if answer.other_skills:
        add(
            "skill",
            "Skills",
            sorted({i for s in answer.other_skills for i in s.lines}),
            skills=answer.other_skills,
        )
    for language in answer.languages:
        add("language", " ".join(filter(None, (language.name, language.level))), language.lines)
    for look in answer.looks_for:
        used.update(look.lines)
    profile, unused = _profile(answer, original, lines, used, used_by_skills)
    return Preview(profile, entries, original, unused, answer.questions, answer.looks_for)
