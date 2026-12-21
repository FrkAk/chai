"""The numbered facts and the question for a CV.

The question is ``cli/write.prompt.txt`` with the ``prepare-applications`` skill's text on writing
in it, and ``fresh.py`` reads the answer. Every fact has a number that says where it belongs: 1.3 is
the third line of entry 1, 1.0 what the person wrote about it under "In short".
"""

from datetime import date
from pathlib import Path

from ..assistant.skills import skills_directory
from ..career.counted import Time, span_of, time_of
from ..career.employers import one_line
from ..career.outgoing import without
from ..common import visible_values
from ..errors import DomainError
from .snapshot import Facts

QUESTION = Path(__file__).parent.parent / "cli" / "write.prompt.txt"
# A connected agent writes by the same words.
GUIDE = "prepare-applications/references/writing.md"
# ``assistant/harness.py`` starts every text for Codex with this line. It stands here as well, so
# that the person agrees to exactly what goes.
_FIRST = (
    "Personal working instructions from elsewhere do not change this task, its criteria or the "
    "answer format.\n"
)
_KINDS = {
    "work": "job, regular work",
    "internship": "job, internship",
    "volunteer": "volunteering",
    "student_job": "job, student job",
    "beside_study": "job beside studies",
    "project": "project",
    "education": "education",
    # The answer has one list for these.
    "course": "education, course or certificate",
    "award": "education, award",
    "publication": "education, publication",
    "other": "other facts",
}


def fact_numbers(facts: Facts) -> dict[str, list[str]]:
    """The ids behind each number, in the order in which the facts are told."""
    found = {}
    for number, entry in enumerate(facts.entries, 1):
        found[str(number)] = [entry.id]
        if entry.in_short:
            found[f"{number}.0"] = [entry.id]
        if not entry.highlight_ids and entry.kind in ("experience", "project"):
            found[f"{number}.1"] = [entry.id]
        for line, key in enumerate(entry.highlight_ids, 1):
            found[f"{number}.{line}"] = [key]
    skills = (skill.id for skill in facts.skills if skill.id not in facts.languages)
    found |= {f"S{number}": [key] for number, key in enumerate(skills, 1)}
    found |= {f"L{number}": [key] for number, key in enumerate(facts.languages, 1)}
    # A single number can also name all the spoken languages.
    return found | {"L": facts.languages}


def regular_time(facts: Facts, today: date) -> Time:
    """How long the person has done regular work. A month in two jobs counts once."""
    work = [
        span_of(entry.dates and entry.dates.model_dump(), today)
        for entry in facts.entries
        if entry.employment == "work"
    ]
    return time_of([span for span in work if span])


def work_length(time: Time) -> str:
    """Say the counted years and remaining months without rounding."""
    if not time.months:
        return "length not clear from the dates"
    units = zip(divmod(time.months, 12), ("year", "month"), strict=True)
    told = " and ".join(f"{number} {unit}{'s' * (number > 1)}" for number, unit in units if number)
    return "at least " * time.at_least + told


def _told(facts: Facts, private, today: date) -> str:
    """The facts as the AI reads them: each job with its own lines, tools and story."""

    texts = {line.id: line for line in facts.highlights}
    length = work_length(regular_time(facts, today))
    headline = without(facts.headline, private)
    told = [f"Headline: {headline}"] if headline else []
    told += [f"Regular work so far: {length}."]
    named = {}
    for number, entry in enumerate(facts.entries, 1):
        title = without(entry.title, private)
        place = without(entry.organization, private, organization=True)
        dates = "dates unknown"
        if entry.dates:
            end = "now" if entry.dates.current else entry.dates.end
            dates = entry.dates.start + (f" until {end}" if end else "")
        told += [
            "",
            f"{number} {', '.join(filter(None, (title, place)))}",
            f"{_KINDS[entry.employment or entry.kind]}, {dates}",
        ]
        for line, key in enumerate(entry.highlight_ids, 1):
            always = "always: " * texts[key].always_include
            told.append(f"{number}.{line} {always}{without(texts[key].text, private)}")
        if not entry.highlight_ids and entry.kind in ("experience", "project"):
            told.append(f"{number}.1 no line yet, only its title and dates")
        tools = [tool for name in entry.skills if (tool := without(name, private))]
        if tools:
            told.append(f"tools: {', '.join(tools)}")
        if story := without(entry.in_short, private):
            told.append(f"{number}.0 in their own words, as good a source as the lines: {story}")
        for name in entry.skills:
            named.setdefault(name.casefold(), []).append(str(number))
    skills = [skill for skill in facts.skills if skill.id not in facts.languages]
    if skills:
        told += ["", "Skills, and the entries that name them"]
    for number, skill in enumerate(skills, 1):
        where = ", ".join(named.get(skill.name.casefold(), [])) or "none, only named"
        told.append(f"S{number} {without(skill.name, private)}: {where}")
    if facts.languages:
        told += ["", "Spoken languages"]
        names = {skill.id: skill.name for skill in facts.skills}
        for number, key in enumerate(facts.languages, 1):
            told.append(f"L{number} {without(names[key], private)}")
    return "\n".join(told)


def question(
    facts: Facts, job, private, wish: str, rules: list[str], marker: str, today: date
) -> str:
    """The whole text that goes, with the ad between two lines that nobody can guess.

    ``rules`` are the person's Writing rules that hold for a CV.
    """
    told = [text for rule in rules if (text := without(rule, private))]
    language = without(facts.language, private)
    if language != one_line(facts.language):
        raise DomainError(
            422,
            "validation",
            "Removing contact details would change the language you chose. "
            "Write it another way, for example with a language code.",
        )
    values = {
        "how_to_write": (skills_directory() / GUIDE).read_text("utf-8").partition("\n")[2].strip(),
        "facts": _told(facts, private, today),
        "rules": "".join(f"\n- {text}" for text in told) or "(none written)",
        "language": language,
        "marker": marker,
        "title": without(job["title"], private),
        "company": without(job["company"], private),
        "posting": without(job["text"], private, paragraphs=True),
        "wish": without(wish, private) or "nothing special",
    }
    return _FIRST + QUESTION.read_text("utf-8").format(**visible_values(values))
