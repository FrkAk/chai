"""Resolve a fresh CV against the snapshot that supplied its numbered facts."""

from dataclasses import dataclass, field
from uuid import NAMESPACE_OID, uuid5

from .choosing import fact_numbers
from .headings import OTHER_HEADING, degree_year, format_dates, sections_for
from .proposal import FreshPage, WrittenEntry, WrittenLine, entry_order, project_groups, work_rows
from .snapshot import Facts


def other_lines(facts: Facts, page: FreshPage):
    """Give implicit Profile lines stable ids before a draft's first local edit."""
    words = {item.id: item.text for item in facts.highlights}
    for number in page.education:
        n = number.partition(".")[0]
        entry = facts.entries[int(n) - 1]
        if entry.kind != "other":
            continue
        page.sources[n] = [entry.id]
        place = WrittenEntry(entry=n, lines=[])
        page.other.append(place)
        for i, key in enumerate(entry.highlight_ids, 1):
            fact = f"{n}.{i}"
            page.sources[fact] = [key]
            line = page.titles.pop(fact, None)
            place.lines.append(
                line
                or WrittenLine(
                    id=f"line:{uuid5(NAMESPACE_OID, key).hex}",
                    text=words[key],
                    words=words[key],
                    facts=[fact],
                    why="",
                )
            )


@dataclass
class Selection:
    """Snapshot records that must still be shared when the person uses the CV."""

    used: set[str] = field(default_factory=set)
    stories: set[str] = field(default_factory=set)
    parents: set[str] = field(default_factory=set)
    invalid: dict[str, str] = field(default_factory=dict)


def selection(facts: Facts, page: FreshPage) -> Selection:
    """Resolve the printed entries and citations without interpreting the draft."""
    result = Selection()
    numbers = fact_numbers(facts)
    entries = {e.id: e for e in facts.entries}
    parents = {h.id: h.entry_id for h in facts.highlights}
    skills = {s.id for s in facts.skills}

    def resolve(number):
        """Trust only numbers mapped to the same records in the snapshot."""
        ids = numbers.get(number, [])
        return ids if page.sources.get(number) == ids else []

    for line in page.lines():
        if line.out:
            continue
        for number in line.facts:
            for key in resolve(number):
                result.used.add(key)
                if number.endswith(".0"):
                    result.stories.add(key)
                if key not in skills:
                    result.parents.add(parents.get(key, key))
    headings = set()
    for number in [place.entry for place in page.jobs + page.projects] + page.education:
        headings.update(resolve(number))
    if not any(entries[k].kind in ("experience", "project", "education") for k in headings):
        result.invalid["entry"] = "Choose a job, project or degree."
    result.used.update(headings)
    for key in headings:
        if entries[key].kind == "other" and not page.other:
            result.used.update(entries[key].highlight_ids)
    for number in page.skills:
        result.used.update(resolve(number))
    result.used.update(result.parents)
    return result


def review(facts: Facts, page, evidence, order: list[str] | None = None):
    """Show the printed headings and the original facts behind each draft line."""
    numbers = fact_numbers(facts)
    words = {h.id: h.text for h in facts.highlights}
    words.update({s.id: s.name for s in facts.skills})
    labels = {key: line["words"] for key, line in page.get("labels", {}).items()}
    result = {}
    entries = {str(i): e for i, e in enumerate(facts.entries, 1)}
    for number, ids in page["sources"].items():
        if numbers.get(number) != ids:
            continue
        if not number[0].isdecimal():
            result[number] = ", ".join(filter(None, (words[key] for key in ids)))
            continue
        index = number.split(".")[0]
        entry = entries[index]
        heading = (
            entry.title,
            entry.organization,
            format_dates(entry.dates, "en" if labels else facts.language),
        )
        result[index] = ", ".join(filter(None, heading))
        if "." in number:
            text = entry.in_short if number.endswith(".0") else words.get(ids[0])
            result[number] = " · ".join(filter(None, (result[index], text)))
    # Match the order of the printed sections in this view only.
    by_id = {key: i for i, key in enumerate(entry_order(facts) if order is None else order)}
    rank = {n: by_id[entry.id] for n, entry in entries.items()}
    for section_name in ("jobs", "projects"):
        page[section_name].sort(key=lambda item: rank[item["entry"]])
    # An “In short” number can name the same entry. Keep it for citations and show the heading.
    headings = {entry.id: n for n, entry in entries.items()}
    study = [headings[page["sources"][n][0]] for n in page["education"]]
    study.sort(key=rank.get)
    page["education"] = []
    skills = page["skills"]
    skills.sort(key=lambda n: n.startswith("L"))
    titles = sections_for(
        facts.language,
        labels,
        any(n.startswith("S") for n in skills),
        any(n.startswith("L") for n in skills),
    )
    sections = []

    def section(heading, numbers):
        """Keep only sections which have something on the page."""
        if numbers:
            sections.append({"heading": heading, "entries": numbers})

    projects = project_groups(
        [entries[p["entry"]] for p in page["projects"]],
        {entries[j["entry"]].id for j in page["jobs"]},
    )
    employers = {}
    companies = {}

    def work(key):
        """Keep title dates and wording below the employer's own period."""
        chosen = [
            entries[job["entry"]]
            for job in page["jobs"]
            if (entries[job["entry"]].employment == "volunteer") == (key == "volunteering")
        ]
        numbers = []
        for entry, company, heading in work_rows(chosen, facts.language, labels):
            n = headings[entry.id]
            numbers.append(n)
            numbers.extend(headings[p.id] for p in projects.get(entry.id, []))
            companies[n] = company
            if heading:
                employers[n] = heading
        section(titles[key], numbers)

    work("experience")
    section(titles["projects"], [headings[p.id] for p in projects.get(None, [])])
    work("volunteering")
    other = [n for n in study if entries[n].kind == "other"]
    if other:
        page["education"].extend(other)
        sections.append(
            {
                "heading": labels["other"] if labels else OTHER_HEADING[facts.language],
                "entries": other,
                "lines": {
                    place["entry"]: [line["words"] for line in place["lines"] if not line["out"]]
                    for place in page["other"]
                }
                if page.get("other")
                else {n: [words[key] for key in entries[n].highlight_ids] for n in other},
            }
        )
    for kind, key in (
        ("education", "education"),
        ("course", "certifications"),
        ("publication", "interests"),
        ("award", "awards"),
    ):
        numbers = [n for n in study if entries[n].kind == kind]
        page["education"].extend(numbers)
        section(titles[key], numbers)
    entry_headings = {}
    for part in sections:
        for n in part["entries"]:
            entry = entries[n]
            title = page["titles"][n]["words"] if n in page["titles"] else entry.title
            dates = (
                degree_year(entry.dates)
                if entry.kind == "education" and not labels
                else format_dates(entry.dates, facts.language, labels)
            )
            organization = "" if entry.kind == "project" else companies.get(n, entry.organization)
            entry_headings[n] = ", ".join(
                filter(
                    None,
                    (
                        title,
                        organization,
                        entry.location if entry.kind == "experience" else "",
                        dates,
                    ),
                )
            )
    return {
        "draft_version": evidence.get("version", 1),
        "cited": result,
        "entry_headings": entry_headings,
        "employer_headings": employers,
        "under_jobs": [headings[p.id] for key, group in projects.items() if key for p in group],
        "sections": sections,
        "competencies_heading": titles["competencies"],
        "skills_heading": titles["skills"],
    }
