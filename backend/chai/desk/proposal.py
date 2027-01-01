"""Read a written CV and lay out its facts for printing."""

from __future__ import annotations

import re
from collections.abc import Callable, Container
from typing import Annotated, Literal

from pydantic import Field, model_validator

from ..career.employers import employer_blocks
from ..career.models import recency
from ..common import comparable
from ..jobs.verdicts import STORED_QUOTE_CHARS
from ..models import Input
from .headings import OTHER_HEADING, degree_year, format_dates, sections_for
from .snapshot import Entry, Facts, Line

PLAIN_MARKS = str.maketrans("‚‘’‹›“”„«»‐‑‒–—―−", "'" * 5 + '"' * 5 + "-" * 7)


class ToSend(Input):
    """What the ad wants applicants to send or do besides the CV, in its own words."""

    quote: str
    kind: Literal["letter", "attachment", "reference", "format", "language", "other"]


class WrittenLine(Input):
    """One line of the draft, with the original text kept through local edits."""

    id: str = Field(pattern=r"^line:[0-9a-f]{32}$")
    text: str
    words: Line
    edited: bool = False
    out: bool = False
    own: bool = False
    facts: list[str]
    why: str = Field(max_length=300)


class WrittenEntry(Input):
    """One job or project in the order the writer gave it."""

    entry: str
    lines: list[WrittenLine]


class Omission(Input):
    """The number or numbers the writer left out together, and why."""

    what: str
    why: str


class FreshPage(Input):
    """A CV written for one job. Only numbers in sources refer to the frozen facts.

    Keep the numbers with their lines. An entry and its story have the same database id,
    and one number can stand for several languages.
    """

    headline: WrittenLine
    summary: WrittenLine
    competencies: list[WrittenLine]
    jobs: list[WrittenEntry]
    projects: list[WrittenEntry]
    other: list[WrittenEntry] = Field(default_factory=list)
    skills: list[str]
    education: list[str]
    questions: list[Annotated[str, Field(max_length=500)]] = Field(max_length=3)
    left_out: list[Omission]
    sources: dict[str, list[str]]
    titles: dict[str, WrittenLine] = Field(default_factory=dict)
    labels: dict[str, WrittenLine] = Field(default_factory=dict)

    def printing(self) -> dict[str, str]:
        """The page's current headings and date words, including local edits."""
        return {key: line.words for key, line in self.labels.items()}

    def groups(self) -> dict[str, list[WrittenLine]]:
        """Only these parts of a page accept additions and removals."""
        return {"competencies": self.competencies} | {
            place.entry: place.lines for place in self.jobs + self.projects + self.other
        }

    def lines(self) -> list[WrittenLine]:
        """Return the editable lines in reading order."""
        lines = [self.headline, self.summary, *self.competencies]
        for entry in self.jobs + self.projects + self.other:
            lines.extend(entry.lines)
        return [*lines, *self.titles.values(), *self.labels.values()]

    def too_many_competencies(self) -> bool:
        """Only competencies still on the page count toward the print limit."""
        return sum(not line.out for line in self.competencies) > 8

    @model_validator(mode="after")
    def check_lines(self):
        """Each line can be edited by id within the same limits as the original."""
        if self.too_many_competencies():
            raise ValueError("Keep up to eight competencies.")
        lines = self.lines()
        # Original Profile lines in Other can be longer than a writer's line.
        originals = {line.id for place in self.other for line in place.lines if not line.own}
        for line in lines:
            if line.id in originals and not line.edited:
                continue
            limit = 800 if line is self.summary else 500
            if (line.id not in originals and len(line.text) > limit) or len(line.words) > limit:
                raise ValueError(f"Keep this part of the CV within {limit} characters.")
        if any(len(item.why) > 300 for item in self.left_out):
            raise ValueError("Keep each reason within 300 characters.")
        if len({line.id for line in lines}) != len(lines):
            raise ValueError("Give each CV line its own id.")
        return self


class FreshProposal(Input):
    """The page and the ad's requests share the existing proposal column."""

    form: Literal["fresh-v1"]
    page: FreshPage
    to_send: list[ToSend] = Field(max_length=6)
    entry_order: list[str] | None = None


def stored(answer: str) -> FreshProposal:
    """Read the saved page without assigning new line ids."""
    return FreshProposal.model_validate_json(answer)


def words_in(job: dict[str, str]) -> Callable[[str], str]:
    """Look a quote up in the job the AI was given.

    The answer is the quote in the form that is compared, and empty if the job does not hold it as
    whole words. Case, spacing and the forms of quotes and dashes do not count.
    """
    texts = [comparable(value).translate(PLAIN_MARKS) for value in job.values()]

    def find(quote: str) -> str:
        """The words of ``quote``, if they stand in one of the texts."""
        if len(quote) > STORED_QUOTE_CHARS:
            return ""
        words = comparable(quote).translate(PLAIN_MARKS)
        # "+" and "#" belong to names such as C++ and C#.
        pattern = rf"(?<!\w){re.escape(words)}(?![\w+#])"
        return words if any(re.search(pattern, text) for text in texts) else ""

    return find


def _links(links: list[dict[str, str]]) -> dict[str, dict[str, str]]:
    """The links of the contact line: LinkedIn, GitHub, then the person's own order, at most three.

    The renderer has three places and calls them linkedin, github and portfolio. The line shows an
    address without what a browser adds by itself.
    """
    found = {}
    for link in links:
        url = "".join(link.get("url", "").split())
        if "://" not in url:
            url = "https://" + url
        shown = re.sub(r"^https?://(?:www\.)?|/$", "", url, flags=re.IGNORECASE)
        if shown != url and re.match(r"[^/@:]+\.[^/@:]+(?:/|$)", shown):
            key = re.sub(r"^[^/?#]+", lambda match: match[0].lower(), shown)
            found.setdefault(key, {"url": url, "display": shown})
    # LinkedIn hands out addresses with the country in front, such as de.linkedin.com.
    sites = (r"(?:\w+\.)?linkedin\.com/", r"github\.com/")
    first = [next((key for key in found if re.match(site, key)), None) for site in sites]
    keys = dict.fromkeys([key for key in first if key] + list(found))
    return dict(zip(("linkedin", "github", "portfolio"), (found[key] for key in keys)))


def entry_order(facts: Facts, legacy_page: FreshPage | None = None) -> list[str]:
    """Keep the original order of revisions saved before order was recorded."""
    if legacy_page is None:
        return [
            item.id
            for item in sorted(facts.entries, key=lambda item: recency(item.dates), reverse=True)
        ]
    projects = [legacy_page.sources[project.entry][0] for project in legacy_page.projects]
    other = sorted(
        (item for item in facts.entries if item.id not in projects),
        key=lambda item: item.dates.start if item.dates else "",
        reverse=True,
    )
    return projects + [item.id for item in other]


def project_groups(projects: list[Entry], jobs: Container[str]):
    """A project stands alone when the selected CV does not include its job."""
    groups = {}
    for project in projects:
        parent = project.job_id if project.job_id in jobs else None
        groups.setdefault(parent, []).append(project)
    return groups


def work_rows(jobs: list[Entry], language, labels):
    """The same employer heading and order in the draft, plain copy and PDF."""
    blocks = employer_blocks((job.id, job.organization, job.dates, job.separate) for job in jobs)
    grouped = {}
    for job in jobs:
        block = blocks.get(job.id)
        grouped.setdefault(block[0] if block else job.id, []).append(job)
    for group in grouped.values():
        for job in group:
            company = job.organization
            heading = ""
            if block := blocks.get(job.id):
                if job.id == block[0]:
                    heading = company + ", " + format_dates(block[1], language, labels)
                company = ""
            yield job, company, heading


def compile_payload(facts: Facts, proposal: FreshPage, order: list[str] | None = None) -> dict:
    """Lay out the chosen entries in the order of this revision."""
    entries = {entry.id: entry for entry in facts.entries}
    skills = {skill.id: skill.name for skill in facts.skills}
    ids = proposal.sources
    labels = proposal.printing()
    titles = {ids[n][0]: line.words for n, line in proposal.titles.items()}
    skills.update(titles)
    jobs = [ids[job.entry][0] for job in proposal.jobs]
    projects = [ids[project.entry][0] for project in proposal.projects]
    bullets = {
        ids[item.entry][0]: [line.words for line in item.lines if not line.out]
        for item in proposal.jobs + proposal.projects + proposal.other
    }
    study = [ids[number][0] for number in proposal.education]
    degrees = [key for key in study if entries[key].kind == "education"]
    courses = [key for key in study if entries[key].kind == "course"]
    awards = [key for key in study if entries[key].kind == "award"]
    publications = [key for key in study if entries[key].kind == "publication"]
    other = [key for key in study if entries[key].kind == "other"]
    title = proposal.headline.words
    competencies = [line.words for line in proposal.competencies if not line.out]
    skill_ids = [key for number in proposal.skills for key in ids[number]]

    def title_of(item):
        """Only titles explicitly worded differently replace the original."""
        return titles.get(item.id, item.title)

    ordered = [entries[key] for key in (entry_order(facts) if order is None else order)]

    def in_order(ids: Container[str]) -> list[Entry]:
        """Pick the section's entries in the order used to print this revision."""
        return [item for item in ordered if item.id in ids]

    def issued_entries(ids: list[str]) -> list[dict]:
        """Certificates, awards and publications share the same title, issuer and date fields."""
        return [
            {
                "title": title_of(item),
                "org": item.organization,
                "year": format_dates(item.dates, facts.language, labels),
            }
            for item in in_order(ids)
        ]

    skill_names = [skills[key] for key in skill_ids if key not in facts.languages]
    languages = [skills[key] for key in skill_ids if key in facts.languages]
    sections = sections_for(facts.language, labels, bool(skill_names), bool(languages))
    by_job = project_groups(in_order(projects), jobs)

    def projects_of(parent):
        """Identify a nested project even when the reader loses indentation."""
        prefix = f"{sections['projects']}: " if parent else ""
        return [
            {
                "name": prefix + title_of(item),
                "badge": format_dates(item.dates, facts.language, labels),
                "bullets": bullets[item.id],
            }
            for item in by_job.get(parent, [])
        ]

    job_rows = {"experience": [], "volunteering": []}
    for section, rows in job_rows.items():
        chosen = [
            item
            for item in in_order(jobs)
            if (item.employment == "volunteer") == (section == "volunteering")
        ]
        for item, company, heading in work_rows(chosen, facts.language, labels):
            rows.append(
                {
                    "company": company or title_of(item),
                    "context": company,
                    **({"employer": heading} if company != item.organization else {}),
                    **({"projects": projects_of(item.id)} if item.id in by_job else {}),
                    "role": title_of(item),
                    "location": item.location,
                    "dates": format_dates(item.dates, facts.language, labels),
                    "bullets": bullets[item.id],
                }
            )
    payload = {
        "lang": labels.get("language", facts.language),
        "page_format": "a4",
        "candidate": {
            # The name stays when empty: the render's text check reads it.
            **{
                key: value
                for key, value in facts.profile.model_dump(exclude={"links"}).items()
                if value or key == "name"
            },
            **_links(facts.profile.links),
            "title": title,
        },
        "sections": sections,
        "competencies": competencies,
        **job_rows,
        "projects": projects_of(None),
        "education": [
            {
                "title": title_of(item),
                "org": item.organization,
                "year": format_dates(item.dates, facts.language, labels)
                if labels
                else degree_year(item.dates),
            }
            for item in in_order(degrees)
        ],
        "certifications": issued_entries(courses),
        "awards": issued_entries(awards),
        "skills": [{"items": names} for names in (skill_names, languages) if names],
    }
    if publications:
        # The renderer joins several items with a comma, so all lines go as one.
        rows = (filter(None, item.values()) for item in issued_entries(publications))
        payload["interests"] = ["\n".join(map(", ".join, rows))]
    if other:
        payload["sections"]["other"] = labels["other"] if labels else OTHER_HEADING[facts.language]
        texts = {line.id: line.text for line in facts.highlights}
        payload["other"] = [
            [
                ", ".join(
                    filter(
                        None,
                        (
                            title_of(item),
                            item.organization,
                            format_dates(item.dates, facts.language, labels),
                        ),
                    )
                ),
                *bullets.get(item.id, (titles.get(key, texts[key]) for key in item.highlight_ids)),
            ]
            for item in in_order(other)
        ]
    payload["summary"] = proposal.summary.words
    if labels:
        payload["summary_heading"] = labels["summary"]
    return payload
