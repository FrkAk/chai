"""The career facts a preparation run is built from, frozen with its snapshot.

Text is one line without ``<!--``.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import AfterValidator, Field, model_validator

from ..career.models import CareerDates, Counts
from ..models import Input


def one_line(value: str) -> str:
    """The text with each run of whitespace, line breaks included, as a single space."""
    if "<!--" in value:
        raise ValueError("Remove the HTML comment opening <!-- from the text.")
    return " ".join(value.split())


Line = Annotated[str, AfterValidator(one_line)]
Wording = Annotated[str | None, AfterValidator(lambda value: (value and one_line(value)) or None)]


class Look(StrEnum):
    """Built-in styles for the same CV text."""

    CLASSIC = "classic"
    MODERN = "modern"
    EXECUTIVE = "executive"
    LEADERSHIP = "leadership"
    COMPACT = "compact"


class Profile(Input):
    """The candidate's name and contact details; empty text when not given."""

    name: Line
    email: Line
    phone: Line
    location: Line
    links: list[dict[str, str]] = Field(default_factory=list)


class Entry(Input):
    """A career entry with the ids of its highlights in order."""

    id: str
    kind: Literal["experience", "project", "education", "course", "award", "publication", "other"]
    title: Wording
    organization: Line
    location: Line
    # Snapshots from before grouping keep the individual headings they printed.
    separate: bool = True
    job_id: str | None = None
    dates: CareerDates | None
    highlight_ids: list[str]
    # What the person wrote under "In short", once they agreed that it goes.
    in_short: str = ""
    # What a job counts as, and the tools named for the entry.
    employment: Counts | None = None
    skills: list[str] = Field(default_factory=list)


class Highlight(Input):
    """One sentence of evidence under an entry."""

    id: str
    entry_id: str
    text: Wording
    always_include: bool


class Skill(Input):
    """A skill the candidate verified."""

    id: str
    name: Wording


class PageBudget(Input):
    """The most pages the CV may take; going over always fails the render."""

    max_pages: int = Field(ge=1, strict=True)


class Facts(Input):
    """The part of a preparation snapshot its documents are built from.

    ``languages`` are the ids of the skills that are spoken languages.
    """

    # A chat has no CV language.
    language: str | None
    profile: Profile
    # What the person says they are, in Profile.
    headline: Line = ""
    entries: list[Entry]
    highlights: list[Highlight]
    skills: list[Skill]
    languages: list[str] = Field(default_factory=list)
    page_budget: PageBudget

    @model_validator(mode="after")
    def consistent_ids(self):
        """Refuse a repeated id, or a highlight not listed exactly once, by its own entry."""
        ids = [item.id for items in (self.entries, self.highlights, self.skills) for item in items]
        if len(set(ids)) != len(ids):
            raise ValueError("Give each entry, highlight and skill its own id.")
        listed = sorted(
            (highlight_id, entry.id)
            for entry in self.entries
            for highlight_id in entry.highlight_ids
        )
        if listed != sorted((highlight.id, highlight.entry_id) for highlight in self.highlights):
            raise ValueError("List each highlight once, in the highlight_ids of its own entry.")
        return self
