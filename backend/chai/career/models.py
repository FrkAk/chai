"""Typed inputs of the Profile, career entries, highlights, templates and imports, with defaults."""

from __future__ import annotations

import json
import re
from operator import not_
from typing import Annotated, Any, Literal, get_args

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    ValidationInfo,
    field_validator,
    model_validator,
)

DEFAULT_PROFILE = {
    "name": "",
    "headline": "",
    "location": "",
    "email": "",
    "phone": "",
    "summary": "",
    "links": [],
    "metadata": {},
}


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @field_validator("metadata", "rules", "links", check_fields=False)
    @classmethod
    def finite_json(cls, value):
        if value is not None:
            try:
                encoded = json.dumps(value, allow_nan=False)
            except (TypeError, ValueError) as error:
                raise ValueError("Use finite JSON values.") from error
            if len(encoded) > 1000000:
                raise ValueError("Structured metadata exceeds the 1 MB limit.")
        return value


class NonNullUpdate(Input):
    @field_validator("*", mode="before")
    @classmethod
    def reject_null(cls, value, info: ValidationInfo):
        if value is None and info.field_name not in ("dates", "job_id"):
            raise ValueError(
                "Omit unchanged fields; clear text with an empty string or use an empty list/object."
            )
        return value


class PhotoUpdate(Input):
    expected_version: int = Field(ge=0, strict=True)
    png: str = Field(min_length=1, max_length=1_500_000)


class ProfileUpdate(NonNullUpdate):
    expected_version: int = Field(ge=0, strict=True)
    name: str | None = Field(default=None, max_length=200, description="Owner only.")
    headline: str | None = Field(default=None, max_length=500)
    location: str | None = Field(default=None, max_length=300, description="Owner only.")
    email: str | None = Field(default=None, max_length=300, description="Owner only.")
    phone: str | None = Field(default=None, max_length=100, description="Owner only.")
    summary: str | None = Field(default=None, max_length=20000)
    links: list[dict[str, str]] | None = Field(default=None, max_length=50)
    metadata: dict[str, Any] | None = Field(
        default=None,
        description="Free-form extension values. What the owner wants, facts employers ask about and writing rules belong in the preferences.",
    )


EntryKind = Literal[
    "experience",
    "project",
    "course",
    "education",
    "award",
    "publication",
    "fact",
    "skill",
    "language",
    "other",
]


# What a job was. Only regular work counts toward years and level.
Employment = Literal["work", "internship", "student_job", "volunteer"]
# How a job counts. Beside a study it is regular work only if the person says so.
Counts = Literal[Employment, "beside_study"]
# The level of a job, as its title or the person says it.
Level = Literal["junior", "mid", "senior", "staff", "principal", "lead", "manager"]


class CareerDates(Input):
    kind: Literal["single", "period"]
    start: str
    end: str | None = None
    current: bool = False

    @field_validator("start", "end")
    @classmethod
    def valid_partial_date(cls, value):
        if value is not None and not re.fullmatch(
            r"(?!0000)[0-9]{4}(?:-(?:0[1-9]|1[0-2]))?", value
        ):
            raise ValueError("Use a year (YYYY) or a year and month (YYYY-MM).")
        return value

    @model_validator(mode="after")
    def valid_period(self):
        if self.kind == "single":
            if self.end is not None or self.current:
                raise ValueError("A single date has no end date or Present flag.")
        elif self.current == (self.end is not None):
            raise ValueError("A period requires either an end date or Present, not both.")
        elif self.end is not None:
            # Compare the known bounds without assigning unknown months to stored dates.
            start_min = self.start if len(self.start) == 7 else self.start + "-01"
            end_max = self.end if len(self.end) == 7 else self.end + "-12"
            if start_min > end_max:
                raise ValueError("The end date precedes the start date.")
        return self


def recency(dates: CareerDates | None) -> str:
    """Sort descending by current status, end and start, with undated entries last."""
    if dates is None:
        return ""
    # A space sorts before the hyphen of a known month in the same year.
    last = dates.end or dates.start
    return f"{int(dates.current)}{last} {dates.start}"


MAX_POSITION = 2**63 - 1
Position = Annotated[int, Field(ge=0, le=MAX_POSITION, strict=True)]


class EntryFields(Input):
    @field_validator("title", "organization", check_fields=False)
    @classmethod
    def clean_header(cls, value, info: ValidationInfo):
        if value is not None:
            value = value.strip()
            if info.field_name == "title" and not value:
                raise ValueError("Entry titles must not be blank.")
        return value

    @field_validator("metadata", check_fields=False)
    @classmethod
    def dedicated_fields(cls, value):
        if value is not None and {"organization", "dates", "skills", "position"} & value.keys():
            raise ValueError("Organization, dates, skills and position have dedicated fields.")
        if value and value.get("employment_kind", "work") not in get_args(Employment):
            raise ValueError("employment_kind is work, internship, student_job or volunteer.")
        if value and value.get("job_level", "none") not in ("none", *get_args(Level)):
            raise ValueError(f"job_level is none, {', '.join(get_args(Level))}.")
        return value

    @field_validator("skills", check_fields=False)
    @classmethod
    def normalized_skills(cls, value):
        if value is None:
            return value
        result, seen = [], set()
        for skill in value:
            skill = skill.strip()
            if not skill or len(skill) > 200:
                raise ValueError("Use skill names containing 1–200 characters.")
            if skill.casefold() not in seen:
                result.append(skill)
                seen.add(skill.casefold())
        return result


class EntryCreate(EntryFields):
    kind: EntryKind = "experience"
    title: str = Field(min_length=1, max_length=300)
    job_id: str | None = Field(default=None, min_length=1, max_length=100)
    separate: bool = False
    organization: str = Field(default="", max_length=300)
    dates: CareerDates | None = None
    skills: list[str] = Field(default_factory=list, max_length=200)
    position: Position | None = None
    narrative: str = Field(default="", max_length=100000)
    metadata: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        description="A retry with the same key returns the first result.",
    )


class EntryUpdate(EntryFields, NonNullUpdate):
    expected_version: int = Field(ge=1, strict=True)
    kind: EntryKind | None = None
    title: str | None = Field(default=None, min_length=1, max_length=300)
    job_id: str | None = Field(default=None, min_length=1, max_length=100)
    separate: bool | None = None
    organization: str | None = Field(default=None, max_length=300)
    dates: CareerDates | None = None
    skills: list[str] | None = Field(default=None, max_length=200)
    position: Position | None = None
    narrative: str | None = Field(default=None, max_length=100000)
    metadata: dict[str, Any] | None = None


class JobProject(EntryFields):
    """A job that becomes a project, with the name the person gives it."""

    career_id: str
    expected_version: int = Field(ge=1, strict=True)
    title: str = Field(min_length=1, max_length=300)


class JobProjects(Input):
    items: list[JobProject] = Field(
        min_length=2, max_length=200, description="All entries with one same_job."
    )


HighlightLine = Annotated[str, Field(min_length=1, max_length=5000)]


def _bounded_source(lines: dict[int, str]) -> dict[int, str]:
    """The cited lines and their separators must fit in one old CV."""
    if sum(map(len, lines.values())) + len(lines) - 1 > 100000:
        raise ValueError("Use at most 100,000 characters from the old CV.")
    return lines


SourceLines = Annotated[
    dict[Annotated[int, Field(ge=1, le=100000)], str], AfterValidator(_bounded_source)
]


class SavedQuestion(Input):
    """An open question and its position in the reading."""

    order: int = Field(ge=0)
    question: str
    why: str


class HighlightCreate(Input):
    cv_questions: list[SavedQuestion] = Field(
        default_factory=list,
        exclude_if=not_,
        description="Owner only. Restore open questions when undoing a deletion.",
    )
    cv_source: SourceLines | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="Owner only. Restore the original lines when undoing a deletion.",
    )
    career_id: str = Field(description="The career entry it belongs to.")
    idempotency_key: str | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        description="A retry with the same key returns the first result.",
    )
    text: HighlightLine
    approved: bool = Field(default=False, description="true is owner only.")
    position: Position | None = None
    always_include: bool = Field(
        default=False,
        description="Always include in the CV unless the job gives a reason to leave it out (★ in the dashboard); true is owner only.",
    )
    metadata: dict[str, Any] = Field(
        default_factory=dict,
        description="Free-form values the product does not act on, such as an agent's own selection hints.",
    )


class HighlightUpdate(NonNullUpdate):
    expected_version: int = Field(ge=1, strict=True)
    career_id: str | None = None
    text: str | None = Field(default=None, min_length=1, max_length=5000)
    approved: bool | None = Field(
        default=None,
        description="true is owner only, as is withdrawing an approved one or changing its text or entry.",
    )
    position: Position | None = None
    always_include: bool | None = Field(default=None, description="true is owner only.")
    metadata: dict[str, Any] | None = None


RULES_DESCRIPTION = (
    "Typed limits max_pages, max_bullets and max_bullet_chars; any other key (such as engine "
    "or date_format) is free-form. Writing rules belong in the preferences, not in a template."
)


class TemplateCreate(Input):
    name: str = Field(min_length=1, max_length=200)
    kind: Literal["cv", "letter"] = "cv"
    tex: str = Field(default="", max_length=1000000)
    guidance: str = Field(default="", max_length=20000)
    rules: dict[str, Any] = Field(default_factory=dict, description=RULES_DESCRIPTION)
    is_default: bool = False
    idempotency_key: str | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        description="A retry with the same key returns the first result.",
    )

    @field_validator("rules")
    @classmethod
    def validate_rules(cls, value):
        return validate_rules(value)


class TemplateUpdate(NonNullUpdate):
    expected_version: int = Field(ge=1, strict=True)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    kind: Literal["cv", "letter"] | None = None
    tex: str | None = Field(default=None, max_length=1000000)
    guidance: str | None = Field(default=None, max_length=20000)
    rules: dict[str, Any] | None = Field(default=None, description=RULES_DESCRIPTION)
    is_default: bool | None = None

    @field_validator("rules")
    @classmethod
    def validate_rules(cls, value):
        return validate_rules(value) if value is not None else None


class ImportPreview(Input):
    text: str = Field(min_length=1, max_length=500000)
    title: str = Field(default="Imported career notes", max_length=300)


class ImportQuestion(SavedQuestion):
    """The reading order and the selected highlight, or the entry itself."""

    highlight: int | None = Field(default=None, ge=0)


class ImportEntry(EntryCreate):
    """Selected lines belong to the new entry and share its idempotency key."""

    highlights: list[Annotated[HighlightLine, Field(pattern=r"\S")]] = Field(
        default_factory=list,
        max_length=100,
        # Keep the original entry fingerprint when there are no lines.
        exclude_if=not_,
        description="Selected lines in order. Each becomes an unverified highlight.",
    )

    # Even an empty list identifies a model reading with no selected facts.
    cv_sources: list[SourceLines] | None = Field(
        default=None, max_length=100, exclude_if=lambda value: value is None
    )

    questions: list[ImportQuestion] = Field(default_factory=list, exclude_if=not_)

    @model_validator(mode="after")
    def sources_match(self):
        """One bounded set of original lines per selected fact, including missing citations."""
        if any(
            q.highlight is not None and q.highlight >= len(self.highlights) for q in self.questions
        ):
            raise ValueError("Choose a fact for each question.")
        if self.cv_sources is not None and len(self.cv_sources) != len(self.highlights):
            raise ValueError("Include the old CV lines for each fact in order.")
        return self


class CareerImport(Input):
    looking_for: list[Annotated[str, Field(min_length=1, max_length=2000, pattern=r"\S")]] = Field(
        default_factory=list, max_length=200
    )
    entries: list[ImportEntry] = Field(default_factory=list, max_length=200)
    profile: dict[str, Any] | None = None
    expected_profile_version: int | None = Field(default=None, ge=0, strict=True)


class ReviewItem(Input):
    type: Literal["entry", "highlight"]
    id: str = Field(min_length=1, max_length=100)
    expected_version: int = Field(ge=1, strict=True)
    verified: bool | None = Field(
        default=None,
        description="A highlight's verification is its approval.",
    )
    visibility: Literal["visible", "ask", "hidden"] | None = Field(
        default=None,
        description="ask (entries only): goes into an application only after the owner says yes for that application; hidden: never read by an agent token.",
    )

    @model_validator(mode="after")
    def highlight_visibility(self):
        """A highlight is shown or hidden; ask first is for entries."""
        if self.type == "highlight" and self.visibility == "ask":
            raise ValueError("A highlight is visible or hidden; ask is for career entries.")
        return self


class CareerReview(Input):
    items: list[ReviewItem] = Field(min_length=1, max_length=200)


# The filters, page and detail of each list: MCP's value, REST's query string.
class EntryQuery(Input):
    q: str = ""
    kind: str = ""
    limit: int = 100
    offset: int = 0
    summary: bool = True


class HighlightQuery(Input):
    career_id: str = ""
    approved: bool | None = None
    limit: int = 100
    offset: int = 0
    summary: bool = True
    q: str = ""


class TemplateQuery(Input):
    kind: str = ""
    limit: int = 100
    offset: int = 0
    summary: bool = True
    q: str = ""


# Batch reads and saves (career_get, career_save, highlights_save, templates_save). An
# item with an id updates that record with its version; without one it creates one.
# Each item is checked against the create or update model on its own.
class CareerRead(Input):
    ids: list[str] | None = Field(
        default=None, max_length=50, description="Up to 50 entry ids; omit to search q and kind."
    )
    q: str = Field(default="", max_length=1000)
    kind: str = Field(default="", max_length=40)


class CareerItem(Input):
    career_id: str | None = Field(default=None, description="Update this entry; omit to add one.")
    expected_version: int | None = Field(default=None, ge=1, description="Required to update.")
    kind: EntryKind | None = None
    title: str | None = Field(default=None, max_length=300)
    job_id: str | None = Field(default=None, min_length=1, max_length=100)
    separate: bool | None = None
    organization: str | None = Field(default=None, max_length=300)
    dates: CareerDates | None = None
    skills: list[str] | None = Field(default=None, max_length=200)
    position: int | None = Field(default=None, ge=0)
    narrative: str | None = Field(default=None, max_length=100000)
    metadata: dict[str, Any] | None = None
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=200)


class CareerSave(Input):
    items: list[CareerItem] = Field(min_length=1, max_length=50)


class HighlightAnswer(Input):
    question: str = Field(min_length=1, max_length=400, description="Its id.")
    said: Literal["line", "no", "dont_know", "ask_again"] = Field(
        default="line", description="line: the item's text; ask_again takes an answer back."
    )
    career_id: str | None = Field(
        default=None, description="As in the question, or the entry the owner named."
    )
    career_version: int | None = Field(default=None, ge=1, strict=True)
    highlight_id: str | None = None
    highlight_version: int | None = Field(default=None, ge=1, strict=True)


class HighlightItem(Input):
    highlight_id: str | None = Field(default=None, description="Update this one; omit to add one.")
    expected_version: int | None = Field(default=None, ge=1, description="Required to update.")
    career_id: str | None = Field(default=None, description="Its entry; required to add one.")
    text: str | None = Field(default=None, max_length=5000)
    approved: bool | None = None
    always_include: bool | None = Field(
        default=None, description="In every CV unless the job gives a reason to leave it out."
    )
    position: int | None = Field(default=None, ge=0)
    metadata: dict[str, Any] | None = None
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=200)
    answer: HighlightAnswer | None = Field(
        default=None,
        description="The owner's answer to a question of workspace_context, with its ids and versions; only text goes beside it.",
    )


class HighlightsSave(Input):
    items: list[HighlightItem] = Field(min_length=1, max_length=100)


class TemplateSave(Input):
    template_id: str | None = Field(default=None, description="Update this one; omit to add one.")
    expected_version: int | None = Field(default=None, ge=1, description="Required to update.")
    name: str | None = Field(default=None, max_length=200)
    kind: Literal["cv", "letter"] | None = None
    tex: str | None = Field(default=None, max_length=1000000)
    guidance: str | None = Field(default=None, max_length=20000)
    rules: dict[str, Any] | None = Field(default=None, description=RULES_DESCRIPTION)
    is_default: bool | None = None
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=200)


def validate_rules(value):
    for key, low, high in [
        ("max_bullet_chars", 20, 5000),
        ("max_bullets", 1, 100),
        ("max_pages", 1, 30),
    ]:
        if key in value and (
            isinstance(value[key], bool)
            or not isinstance(value[key], int)
            or not low <= value[key] <= high
        ):
            raise ValueError(f"{key} must be an integer between {low} and {high}.")
    return value
