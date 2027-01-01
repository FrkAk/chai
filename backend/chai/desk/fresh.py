"""Read a whole CV from one answer. A draft can cite a fact without proving the line."""

import re
from pathlib import Path

from ..common import encode, new_id
from ..models import Input
from .choosing import fact_numbers
from .headings import SECTIONS
from .proposal import (
    FreshPage,
    FreshProposal,
    Omission,
    ToSend,
    WrittenEntry,
    WrittenLine,
    entry_order,
    words_in,
)
from .snapshot import Facts

SCHEMA = Path(__file__).with_name("fresh.schema.json")


class Phrase(Input):
    """The line under the name, the opening or a competency, and the fact numbers behind it."""

    text: str
    facts: list[str]


class Bullet(Phrase):
    """A job or project line also explains what it shows this employer."""

    why: str


class Place(Input):
    """The lines the writer put under a job or project."""

    entry: str
    lines: list[Bullet]


class Title(Input):
    """The new wording of one printed fact."""

    entry: str
    title: str


class Words(Input):
    """The headings and date patterns in the writer's form."""

    summary: str
    competencies: str
    experience: str
    projects: str
    volunteering: str
    education: str
    certifications: str
    awards: str
    publications: str
    skills: str
    languages: str
    skills_languages: str
    other: str
    present: str
    months: list[str]


class Answer(Input):
    """The answer form given to the harness, without local ids or edits."""

    language: str
    titles: list[Title]
    words: Words
    headline: Phrase
    summary: Phrase
    competencies: list[Phrase]
    jobs: list[Place]
    projects: list[Place]
    skills: list[str]
    education: list[str]
    questions: list[str]
    left_out: list[Omission]
    to_send: list[ToSend]


def from_answer(facts: Facts, job: dict[str, str], answer: dict) -> FreshProposal:
    """Assign ids once and bind the writer's numbers to the snapshot, never to live records."""
    # Fill missing labels before validating the form and rejecting lone surrogates.
    without_labels = False
    if isinstance(answer, dict):
        without_labels = not {"words", "language", "titles"}.intersection(answer)
        answer = {"titles": [], **answer}
        if answer.get("language") is None:
            answer["language"] = ""
        supplied = answer.get("words")
        if supplied is None or isinstance(supplied, dict):
            defaults = dict.fromkeys(Words.model_fields, "") | {"months": []}
            answer["words"] = defaults | {
                k: v for k, v in (supplied or {}).items() if v is not None
            }
    given = Answer.model_validate_json(encode(answer))
    if len(given.to_send) > 6:
        raise ValueError("List up to six things the employer asks for.")
    numbers = fact_numbers(facts)
    kinds = {entry.id: entry.kind for entry in facts.entries}
    kinds |= {skill.id: "skill" for skill in facts.skills}
    headed = set()
    for kind, group in (("experience", given.jobs), ("project", given.projects)):
        for place in group:
            ids = numbers.get(place.entry, []) if place.entry.isdecimal() else []
            if [kinds[key] for key in ids] != [kind] or place.entry in headed:
                raise ValueError("Put each job or project under its own number, once.")
            headed.add(place.entry)

    def listed(chosen: list[str], *allowed: str) -> list[str]:
        """Keep each shared record of these kinds once; any other number drops out alone."""
        kept = {}
        for number in chosen:
            ids = numbers.get(number, [])
            if ids and all(kinds.get(key) in allowed for key in ids):
                kept.setdefault(tuple(ids), number)
        return list(kept.values())

    skills = listed(given.skills, "skill")
    education = listed(given.education, "education", "course", "award", "publication", "other")
    cited = set(skills + education + given.headline.facts + given.summary.facts)
    for phrase in given.competencies:
        cited.update(phrase.facts)
    for place in given.jobs + given.projects:
        cited.add(place.entry)
        for bullet in place.lines:
            cited.update(bullet.facts)
    for omission in given.left_out:
        cited.update(part.strip() for part in omission.what.split(","))

    def line(phrase: Phrase) -> WrittenLine:
        """Even identical text with the same sources can be edited independently."""
        return WrittenLine(
            id=f"line:{new_id()}",
            text=phrase.text,
            words=phrase.text,
            facts=[number for number in phrase.facts if numbers.get(number)],
            why=phrase.why if isinstance(phrase, Bullet) else "",
        )

    def entry(place: Place) -> WrittenEntry:
        """Keep the line even if none of its references were shared."""
        return WrittenEntry(entry=place.entry, lines=[line(item) for item in place.lines])

    printed = headed | set(skills) | {n.partition(".")[0] for n in education}
    originals = {item.id: item.title for item in facts.entries}
    originals.update({skill.id: skill.name for skill in facts.skills})
    for n, item in enumerate(facts.entries, 1):
        if str(n) in printed and item.kind == "other":
            printed.update(f"{n}.{i}" for i in range(1, len(item.highlight_ids) + 1))
    originals.update({item.id: item.text for item in facts.highlights})
    titles = {}
    for item in given.titles:
        key = item.entry
        if (
            key in printed
            and numbers.get(key)
            and item.title.strip()
            and item.title != originals[numbers[key][0]]
        ):
            titles[key] = line(Phrase(text=item.title, facts=[key]))
            cited.add(key)

    labels = {}
    if not without_labels or facts.language not in SECTIONS:
        words = given.words.model_dump(exclude={"months"})
        tag = given.language.strip()
        words["language"] = (
            tag if re.fullmatch(r"[a-zA-Z]{2,3}(?:-[a-zA-Z0-9]{1,8})*", tag) else "und"
        )
        for month in range(12):
            pattern = given.words.months[month] if month < len(given.words.months) else ""
            words[f"month_{month + 1:02}"] = pattern.strip() or f"YYYY-{month + 1:02}"
        for key, text in words.items():
            value = text.strip() or key.replace("_", " ").capitalize()
            labels[key] = line(Phrase(text=value, facts=[]))

    page = FreshPage(
        labels=labels,
        titles=titles,
        headline=line(given.headline),
        summary=line(given.summary),
        competencies=[line(item) for item in given.competencies],
        jobs=[entry(place) for place in given.jobs],
        projects=[entry(place) for place in given.projects],
        skills=skills,
        education=education,
        questions=given.questions,
        left_out=given.left_out,
        sources={key: ids for key, ids in numbers.items() if ids and key in cited},
    )
    find = words_in(job)
    return FreshProposal(
        form="fresh-v1",
        page=page,
        entry_order=entry_order(facts),
        to_send=[item for item in given.to_send if find(item.quote)],
    )
