import json
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from .addresses import clean_address, is_web_address
from .common import visible_text
from .dates import day_zone

Harness = Literal["claude", "codex", "antigravity"]
Language = Annotated[str, Field(max_length=300, pattern=r"^[^\r\n]*\S[^\r\n]*$")]
# A name that programs read and filter by: stored without unseen characters.
SeenName = Annotated[
    str, BeforeValidator(lambda value: visible_text(value) if isinstance(value, str) else value)
]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @field_validator("metadata", "raw", "answers", check_fields=False)
    @classmethod
    def finite_json(cls, value):
        if value is not None:
            try:
                encoded = json.dumps(value, allow_nan=False)
            except (ValueError, TypeError) as error:
                raise ValueError("Use finite JSON values.") from error
            if len(encoded) > 2_000_000:
                raise ValueError("Structured data exceeds the 2 MB limit.")
        return value


class Versioned(Input):
    expected_version: int = Field(ge=1)


class JobInput(Input):
    url: str = Field(default="", max_length=4000)
    title: SeenName = Field(default="", max_length=400)
    company: SeenName = Field(default="", max_length=300)
    location: SeenName = Field(default="", max_length=500)
    posting: str = Field(default="", max_length=200_000)
    metadata: dict[str, Any] = Field(default_factory=dict)
    source_key: str | None = Field(default=None, max_length=1000)
    source_id: str | None = None
    raw: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        description="A retry with the same key returns the first result.",
    )

    @field_validator("url")
    @classmethod
    def valid_url(cls, value):
        if value and not is_web_address(value := clean_address(value)):
            raise ValueError(
                "Use an HTTP or HTTPS job URL without credentials, spaces or backslashes."
            )
        return value


class JobPatch(Versioned):
    title: SeenName | None = Field(default=None, min_length=1, max_length=400)
    company: SeenName | None = Field(default=None, min_length=1, max_length=300)
    location: SeenName | None = Field(default=None, max_length=500)
    url: str | None = Field(default=None, max_length=4000)
    posting: str | None = Field(default=None, max_length=200_000)
    metadata: dict[str, Any] | None = None

    @field_validator("url")
    @classmethod
    def valid_url(cls, value):
        return JobInput.valid_url(value) if value else value


def dismiss_reason():
    return Field(
        default=None,
        max_length=500,
        description="With dismissed: why, in a short sentence, shown under Put aside (for example 'Junior role; I look for senior roles').",
    )


Triage = Literal["new", "shortlisted", "dismissed"]


class DistinctInput(Input):
    other_id: str = Field(
        min_length=1,
        max_length=100,
        description="The job flagged as its likely duplicate that is in fact a different vacancy.",
    )


class MergeInput(Versioned):
    target_id: str
    target_version: int


class NoteInput(Input):
    body: str = Field(min_length=1, max_length=30_000)
    idempotency_key: str | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        description="A retry with the same key returns the first note.",
    )
    application_id: str | None = Field(
        default=None, description="Put the note on this application of the job."
    )
    pinned: bool = False


class Question(Input):
    id: str = Field(min_length=1, max_length=100)
    label: str = Field(min_length=1, max_length=2000)
    type: Literal["text", "choice", "boolean", "number"] = "text"
    required: bool = False
    options: list[str] = Field(default_factory=list, max_length=100)
    max_length: int | None = Field(default=None, ge=1, le=50_000)


RequirementKind = Literal[
    "authorship",
    "attachment",
    "reference",
    "format",
    "language",
    "eligibility",
    "deadline",
    "other",
]
Priority = Annotated[int, Field(ge=1, le=5, description="1 is the highest priority, 5 the lowest.")]


def salary_field():
    """Accept expected pay as text. Blank or null clears it."""
    return Field(
        default=None,
        max_length=300,
        description="Expected pay as text (range, currency); never in a document.",
    )


def blank_as_none(value):
    return (value.strip() or None) if isinstance(value, str) else value


class Requirement(Input):
    """An employer requirement from the posting or the form."""

    id: str | None = Field(
        default=None,
        min_length=1,
        max_length=100,
        description="Assigned when omitted.",
    )
    kind: RequirementKind = "other"
    text: str = Field(min_length=1, max_length=2000, description="The requirement as stated.")
    blocking: bool = Field(
        default=False,
        description="Blocks Ready until resolved.",
    )
    resolved: bool = False
    note: str = Field(default="", max_length=2000, description="Resolution or open question.")


def valid_deadline(value):
    if value is None:
        return value
    try:
        parsed = date.fromisoformat(value)
    except ValueError as error:
        raise ValueError("Use an ISO date (YYYY-MM-DD).") from error
    if len(value) != 10 or parsed.isoformat() != value:
        raise ValueError("Use an ISO date (YYYY-MM-DD).")
    return value


def latest_day():
    """The latest calendar day anywhere on Earth now (UTC+14): later days are in the future."""
    return (datetime.now(UTC) + timedelta(hours=14)).date().isoformat()


def past_day(value):
    """An ISO date that is not in the future, as an employer response or a closing has."""
    value = valid_deadline(value)
    if value is not None and value > latest_day():
        raise ValueError("Use a day that is not in the future.")
    if value is not None and value < "2000-01-01":
        raise ValueError("Use a day from 2000 on.")
    return value


def _parse_time(value, zone):
    """Use the caller's zone only when the input has no offset."""
    try:
        # The replacement also accepts some malformed inputs; keep validation unchanged.
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))  # noqa: FURB162
    except ValueError as error:
        raise ValueError("Use an ISO8601 date or timestamp.") from error
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=zone)


def normalized_date(value, *, end=False, zone=UTC):
    """Return a UTC instant, including the whole local day for an upper date limit."""
    if not value:
        return value
    parsed = _parse_time(value, zone)
    if end and len(value) == 10:
        parsed += timedelta(days=1, microseconds=-1)
    try:
        return parsed.astimezone(UTC).isoformat(timespec="microseconds")
    except OverflowError as error:
        raise ValueError("Choose a date within the supported range.") from error


def not_blank(value):
    value = value.strip()
    if not value:
        raise ValueError("Write some text; a blank value is left out.")
    return value


# Shared field types: validation runs once per type instead of once per model.
Day = Annotated[str, AfterValidator(valid_deadline)]  # YYYY-MM-DD
PastDay = Annotated[str, AfterValidator(past_day)]  # YYYY-MM-DD, not in the future
Since = Annotated[str, AfterValidator(normalized_date)]  # a date or timestamp, from its start
Until = Annotated[str, AfterValidator(lambda value: normalized_date(value, end=True))]
NonBlank = Annotated[str, AfterValidator(not_blank)]  # stripped, not empty
Salary = Annotated[str, AfterValidator(blank_as_none)]  # stripped; blank is none


class SubjectRef(Input):
    """A filter by changed record: subject_id needs its subject_type."""

    subject_type: str | None = Field(default=None, max_length=50)
    subject_id: str | None = Field(default=None, max_length=100)

    @model_validator(mode="after")
    def whole_reference(self):
        if self.subject_id is not None and self.subject_type is None:
            raise ValueError("Provide subject_type when filtering by subject_id.")
        return self


# How an application ended: hired (accepted), turned down by the employer (rejected),
# stopped by the owner (not_pursued) or no answer within the no-reply period (no_response).
Outcome = Literal["accepted", "rejected", "not_pursued", "no_response"]
OUTCOMES = ("accepted", "rejected", "not_pursued", "no_response")


DocumentKindRequired = Literal["cv", "letter"]
Building = Literal[
    "twintowers",
    "townhall",
    "bakery",
    "citygate",
    "stonetower",
    "bayhouse",
    "lighthouse",
    "windworks",
    "kiln",
    "clocktower",
    "gable",
    "office",
    "observatory",
]
Stage = Literal["shortlisted", "applied", "interview", "offer", "closed"]
ReplyKind = Literal["interview", "rejection", "offer", "other"]


def required_documents_field(default=None):
    """The papers an application needs. Without a default it changes the stored list."""
    start = "What Ready needs (default cv)" if default else "Replaces the list"
    return Field(
        default=default,
        max_length=2,
        description=f"{start}; add letter if the ad asks for one or the owner wants one.",
    )


class ApplicationInput(Input):
    job_id: str
    required_documents: list[DocumentKindRequired] = required_documents_field(["cv"])
    questions: list[Question] = Field(default_factory=list, max_length=100)
    priority: Priority | None = Field(
        default=None,
        description="1 is the highest, 5 the lowest; applications_list sort=deadline is the sending order.",
    )
    deadline: Day | None = Field(default=None, description="Closing date as YYYY-MM-DD.")
    requirements: list[Requirement] = Field(default_factory=list, max_length=100)
    salary: Salary | None = salary_field()
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=200)


class Interview(Input):
    """An appointment on a local day, optionally at a specific instant."""

    day: Day
    time: str | None = Field(default=None, pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")
    timezone: str | None = Field(default=None, max_length=100)
    offset: str | None = Field(default=None, pattern=r"^[+-][0-9]{2}:[0-9]{2}$")

    @model_validator(mode="after")
    def resolve_time(self):
        """Round-trip both folds through UTC to exclude gaps and resolve repeated times."""
        if self.time is None:
            if self.timezone is not None or self.offset is not None:
                raise ValueError("Give a time with the time zone or offset.")
            return self
        if not self.timezone:
            raise ValueError("Give the interview's IANA time zone.")
        try:
            zone = ZoneInfo(self.timezone)
        except (ValueError, ZoneInfoNotFoundError) as error:
            raise ValueError("Use a valid IANA time zone.") from error
        local = datetime.fromisoformat(f"{self.day}T{self.time}")
        offsets = set()
        for fold in (0, 1):
            candidate = local.replace(tzinfo=zone, fold=fold)
            try:
                restored = candidate.astimezone(UTC).astimezone(zone)
            except OverflowError as error:
                raise ValueError("Choose a date within the supported range.") from error
            if restored.replace(tzinfo=None) == local:
                offsets.add(candidate.strftime("%:z"))
        if not offsets:
            raise ValueError("That local time does not exist in this time zone.")
        if self.offset is None and len(offsets) > 1:
            raise ValueError(
                "That time occurs twice. Give the UTC offset: " + " or ".join(sorted(offsets))
            )
        if self.offset is not None and self.offset not in offsets:
            raise ValueError("The UTC offset does not match that local time and time zone.")
        if self.offset is None:
            self.offset = offsets.pop()
        return self


class ReplySchedule(Input):
    interview: Interview | None = None
    answer_by: Day | None = None


class ReplyChange(ReplySchedule):
    """An employer reply to record, correct or remove."""

    id: str | None = Field(
        default=None,
        max_length=100,
        description="The reply to correct or remove; omit to record a new reply.",
    )
    kind: ReplyKind | None = Field(
        default=None,
        description="interview (an invitation), rejection, offer or other (any other answer). Required for a new reply.",
    )
    date: PastDay | None = Field(
        default=None,
        description="The day it arrived (YYYY-MM-DD, not in the future). Defaults to today for a new reply.",
    )
    note: str | None = Field(default=None, max_length=2000)
    remove: bool = Field(default=False, description="With id: delete a reply recorded by mistake.")

    @model_validator(mode="after")
    def valid_change(self):
        """Keep removal exclusive and corrections of required fields non-null."""
        if self.id is not None and any(
            getattr(self, field) is None for field in self.model_fields_set & {"kind", "date"}
        ):
            raise ValueError("Omit kind and date to leave them unchanged.")
        if self.remove and (self.id is None or self.model_fields_set - {"id", "remove"}):
            raise ValueError("remove takes the id of the reply only.")
        if self.id is None and self.kind is None:
            raise ValueError("A new reply needs its kind.")
        return self


class ReminderFields(Input):
    """Owner actions on an Applied application. Null takes back an action."""

    asked_again_on: PastDay | None = Field(default=None, description="Owner only. Follow-up day.")
    news_on: Day | None = Field(
        default=None, description="Owner only. Ask about news again on this day."
    )
    snoozed_until: Day | None = Field(
        default=None,
        description="Owner only. Resume reminders on this day. An elapsed pause has no effect.",
    )


class ApplicationFields(ReminderFields):
    """The fields of an application change; ApplicationPatch adds its version."""

    stage: Stage | None = Field(
        default=None,
        description="applied is the stamp Applied (applied_at defaults to now); shortlisted again undoes it while the application has no reply, clearing applied_at. Both are owner only, as is changing applied_at. Record an employer reply with reply, which sets the stage itself.",
    )
    outcome: Outcome | None = Field(
        default=None,
        description="Required to close: accepted, rejected (by the employer), not_pursued (stopped by the owner) or no_response (no answer within the no-reply period; only for a sent application).",
    )
    questions: list[Question] | None = Field(default=None, max_length=100)
    answers: dict[str, Any] | None = None
    applied_at: str | None = None
    required_documents: list[DocumentKindRequired] | None = required_documents_field()
    priority: Priority | None = None
    deadline: Day | None = Field(
        default=None, description="Closing date as YYYY-MM-DD; null clears it."
    )
    requirements: list[Requirement] | None = Field(
        default=None,
        max_length=100,
        description="Replaces the whole requirement list; include existing ids to keep them.",
    )
    closed_on: PastDay | None = None
    closing_note: str | None = Field(default=None, max_length=2000)
    concluded_on: PastDay | None = Field(
        default=None,
        description="For no_response, the day you concluded that no reply will come (YYYY-MM-DD, not in the future). Defaults to today.",
    )
    salary: Salary | None = salary_field()
    reply: ReplyChange | None = Field(
        default=None,
        description="Record an employer reply (kind, date, note) and move the stage with it in the same change: interview moves an Applied application to Interview, offer moves it to Offer, rejection closes it as rejected; other never moves the stage. A Closed application without a reply (no_response) is reopened the same way. With id: correct a reply's kind, date or note, or remove it (remove=true); a correction never moves the stage.",
    )

    @field_validator("applied_at")
    @classmethod
    def valid_applied_date(cls, value):
        """Check the year before changing zones, which can underflow for year one."""
        if not value:
            return value
        if len(value) == 10:
            valid_deadline(value)
        zone = day_zone.get()
        sent = _parse_time(value, zone)
        if sent.year < 2000:
            raise ValueError("Use a day from 2000 on.")
        try:
            past_day(sent.astimezone(zone).date().isoformat())
            return sent.astimezone(UTC).isoformat(timespec="microseconds")
        except OverflowError as error:
            raise ValueError("Use a day that is not in the future.") from error

    @model_validator(mode="after")
    def reject_null_fields(self):
        for key in self.model_fields_set & {
            "stage",
            "questions",
            "answers",
            "requirements",
            "required_documents",
            "reply",
        }:
            if getattr(self, key) is None:
                raise ValueError(f"{key} cannot be null; omit it to keep the existing value.")
        return self


class ApplicationPatch(Versioned, ApplicationFields):
    """A change of one application, with its version."""


class NotePatch(Versioned):
    body: str | None = Field(default=None, min_length=1, max_length=30_000)
    pinned: bool | None = Field(
        default=None,
        description="true pins it (unpinning the other note of its job or application); false unpins it.",
    )

    @model_validator(mode="after")
    def some_change(self):
        if self.body is None and self.pinned is None:
            raise ValueError("Give body, pinned or both.")
        return self


TimelineKind = Literal["note", "event", "reply"]
TimelineWho = Literal["owner", "agent", "system", "unknown"]


class TimelineQuery(Input):
    kinds: list[TimelineKind] | None = Field(
        default=None,
        max_length=3,
        description="Only these kinds of entry: note, event (a recorded change) and reply (an employer reply recorded, corrected or removed). Every kind when omitted.",
    )
    who: list[TimelineWho] | None = Field(
        default=None,
        max_length=4,
        description="Only entries by: owner (the dashboard or an owner token), agent (an agent token), system, unknown (no author was recorded).",
    )
    scope: Literal["job", "application"] | None = Field(
        default=None,
        description="Only the entries of the job itself (job) or of its applications (application). An application's timeline includes its job's entries unless scope=application.",
    )
    since: Since | None = Field(default=None, description="Only entries at or after this time.")
    until: Until | None = Field(
        default=None, description="Only entries at or before this time (a date includes its day)."
    )
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0)


class BulkItem(Versioned):
    id: str


class JobBulk(Input):
    action: Literal["shortlisted", "dismissed", "new", "forget"]
    items: list[BulkItem] = Field(min_length=1, max_length=200)
    reason: str | None = dismiss_reason()

    @model_validator(mode="after")
    def reason_with_dismissal(self):
        if self.reason and self.action != "dismissed":
            raise ValueError("A reason goes with the dismissed action only.")
        return self


def unique_items(items, label):
    if len({item.id for item in items}) != len(items):
        raise ValueError(f"Select each {label} once.")
    return items


class ApplicationBulk(Input):
    action: Literal["close", "reopen", "delete"]
    items: list[BulkItem] = Field(min_length=1, max_length=200)
    closed_on: PastDay | None = None
    closing_note: str | None = Field(default=None, max_length=2000)
    outcome: Outcome | None = Field(default=None, description="With close: how it ended.")
    stage: Literal["shortlisted", "applied", "interview", "offer"] | None = Field(
        default=None, description="With reopen: the stage to return to."
    )

    @model_validator(mode="after")
    def valid_options(self):
        if self.action == "close" and self.outcome is None:
            raise ValueError("Close needs an outcome.")
        if self.action != "close" and any(
            v is not None for v in (self.outcome, self.closed_on, self.closing_note)
        ):
            raise ValueError("An outcome goes with close only.")
        if self.action == "reopen" and self.stage is None:
            raise ValueError("Reopen needs a stage: shortlisted, applied, interview or offer.")
        if self.action != "reopen" and self.stage is not None:
            raise ValueError("A stage goes with reopen only.")
        unique_items(self.items, "application")
        return self


class JobResolve(Input):
    url: str = Field(default="", max_length=4000)
    source_key: str | None = Field(default=None, min_length=1, max_length=1000)

    @field_validator("url")
    @classmethod
    def valid_url(cls, value):
        return JobInput.valid_url(value) if value else value

    @model_validator(mode="after")
    def some_identity(self):
        if not self.url and not self.source_key:
            raise ValueError("Provide a job URL or source_key.")
        return self


class DuplicateQuery(Input):
    triage: Triage | None = None
    job_id: str | None = Field(default=None, max_length=100)
    match_location: bool = False
    min_confidence: float = Field(
        default=0.5,
        ge=0,
        le=1,
        description="Lowest group confidence to return: 0.85 high tier only, 0.5 medium and high, 0 every candidate.",
    )
    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0)


Employment = Literal[
    "full_time",
    "part_time",
    "working_student",
    "internship",
    "freelance",
    "permanent",
    "fixed_term",
    "unknown",
]


class JobQuery(Input):
    q: str = Field(default="", max_length=1000)
    url: str | None = Field(
        default=None,
        max_length=4000,
        description="Includes board and redirect variants.",
    )
    triage: Literal["new", "shortlisted", "dismissed", "active"] | None = Field(
        default=None,
        description="active: not dismissed.",
    )
    company: str | None = Field(default=None, max_length=300, description="Exact name.")
    location: str | None = Field(default=None, max_length=500, description="Contains this text.")
    city_id: int | None = Field(default=None, gt=0, le=2**31 - 1)
    km: int = Field(default=30, ge=0, le=200)
    unclear: bool | None = None
    source: str | None = Field(
        default=None,
        max_length=300,
        description="Board, ATS or manual.",
    )
    source_id: str | None = Field(default=None, max_length=100, description="Saved source.")
    remote: bool | None = Field(default=None, description="Exact metadata.is_remote flag.")
    complete: bool | None = Field(
        default=None,
        description="False for needs_text.",
    )
    job_type: str | None = Field(
        default=None, max_length=100, description="Exact metadata.job_type."
    )
    work_mode: Literal["remote_or_hybrid", "onsite", "unknown"] | None = Field(
        default=None, description="Site or check."
    )
    employment: Employment | None = Field(default=None, description="Site or check.")
    only_with_pay: bool | Literal["unknown"] = Field(
        default=False, description="Pay given or unknown."
    )
    created_since: Since | None = None
    created_until: Until | None = None
    signal: (
        Literal["likely_duplicate", "no_longer_listed", "language_required", "pending"] | None
    ) = Field(
        default=None,
        description="pending: not computed yet.",
    )
    posting_language: str | None = Field(
        default=None,
        max_length=40,
        description="Written in this language (tag or name) or unknown.",
    )
    posting_language_not: str | None = Field(
        default=None,
        max_length=40,
        description="Another language or unknown.",
    )
    requires: str | None = Field(
        default=None,
        max_length=40,
        description="Language tag, name or unknown.",
    )
    dismissed_by: str | None = Field(
        default=None,
        max_length=200,
        pattern=r"^(owner|agent|system|unknown|agent:.+)$",
        description="owner, agent, agent:<token name>, system or unknown.",
    )
    batch_id: str | None = Field(
        default=None,
        max_length=100,
        description="From one write.",
    )
    dismissed_since: Since | None = None
    verdict: Literal["relevant", "hidden", "unchecked", "unlisted"] | None = Field(
        default=None,
        description="relevant: fits, maybe or kept; hidden: no_fit; unchecked: no verdict; unlisted overlaps them.",
    )
    hide_unspoken_required: bool | None = Field(
        default=None,
        description="Hide unmet quoted language requirements.",
    )
    sort: Literal[
        "relevance", "best", "found", "newest", "oldest", "company", "title", "dismissed"
    ] = Field(
        default="relevance",
        description="relevance: best matches of q, then newest; dismissed: latest first; best: fits and kept, maybe, unchecked (near titles first), no_fit, by score within fits and maybe.",
    )
    limit: int = Field(default=20, ge=1, le=200)
    offset: int = Field(default=0, ge=0)
    include_facets: bool = Field(
        default=False,
        description="Companies, places, sources, job types and languages.",
    )
    include_counts: bool = Field(
        default=False,
        description="Totals by triage, verdict and who dismissed.",
    )

    @model_validator(mode="after")
    def valid_range(self):
        if self.created_since and self.created_until and self.created_since > self.created_until:
            raise ValueError("The start date must not follow the end date.")
        return self


class ApplicationQuery(Input):
    q: str = Field(default="", max_length=1000)
    job_id: str | None = None
    stage: Literal["shortlisted", "ready", "applied", "interview", "offer", "closed"] | None = (
        Field(
            default=None,
            description="ready: Shortlisted, documents done, unblocked.",
        )
    )
    needs: Literal["documents", "reply_overdue", "ask_again", "close"] | None = Field(
        default=None,
        description="documents: Shortlisted and missing a document. reply_overdue: no reply past no_reply_days. ask_again and close: due reminders.",
    )
    ready: bool | None = None
    outcome: Outcome | None = None
    company: str | None = Field(
        default=None, max_length=300, description="Exactly this company name."
    )
    source: str | None = Field(default=None, max_length=100)
    priority: int | None = Field(default=None, ge=1, le=5)
    has_deadline: bool | None = None
    deadline_since: Day | None = None
    deadline_until: Day | None = None
    applied_since: str | None = None
    applied_until: str | None = None
    sort: Literal[
        "relevance",
        "updated",
        "activity",
        "newest",
        "oldest",
        "company",
        "stage",
        "applied",
        "deadline",
        "priority",
        "needs",
    ] = Field(default="relevance", description="relevance: q's best matches first, then updated.")
    limit: int = Field(default=20, ge=1, le=200)
    offset: int = Field(default=0, ge=0)

    @field_validator("applied_since", "applied_until")
    @classmethod
    def sending_range(cls, value, info):
        """Use the same local calendar as the sending date."""
        return normalized_date(value, end=info.field_name == "applied_until", zone=day_zone.get())


# Batch reads and writes (the MCP tools and their REST twins). Each item of a batch
# write succeeds or fails on its own: rules are checked per item by the services.
Identifier = Annotated[str, Field(min_length=1, max_length=100)]


class JobIds(Input):
    ids: list[Identifier] = Field(min_length=1, max_length=20, description="Up to 20 job ids.")


class ApplicationIds(Input):
    ids: list[Identifier] = Field(
        min_length=1, max_length=20, description="Up to 20 application ids."
    )


class TriageItem(Input):
    job_id: Identifier
    to: Triage = Field(
        description="new, shortlisted (starts its application) or dismissed (needs a reason); a shortlisted job whose application has work is undone by closing the application."
    )
    reason: str | None = Field(
        default=None,
        max_length=500,
        description="Required with dismissed: one sentence the owner reads.",
    )


class JobTriage(Input):
    items: list[TriageItem] = Field(min_length=1, max_length=200)


REASON_CHARS = 600
# The tool describes quotes once for points, broken lines and highlights.
AdQuote = Annotated[str, Field(max_length=600)]


def _line_number(value):
    """Some harnesses quote a decimal number. A boolean or a fraction is never a line."""
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        return int(value)
    return value


LineNumber = Annotated[int, Field(strict=True), BeforeValidator(_line_number)]


class AdPoint(Input):
    asks: str = Field(max_length=600, description="The point in a few words.")
    quote: AdQuote
    meets: Literal["yes", "partly", "no", "unknown"] = Field(
        description="no = their lines show they lack it. unknown = their lines leave it open."
    )
    how: str = Field(
        max_length=600,
        description='What they have for it, or what is missing, to them as "you", in a few words.',
    )
    facts: list[LineNumber] = Field(description="The numbers of their lines that show it.")


class BrokenLine(Input):
    line: LineNumber = Field(description="The number of the line of theirs that the ad breaks.")
    quote: AdQuote


class AdHomeOffice(Input):
    value: Literal["no", "some_days", "full", "not_said"]
    quote: str


class AdContract(Input):
    value: Literal["permanent", "fixed_term", "freelance", "internship", "not_said"]
    quote: str


class AdHours(Input):
    value: Literal["full_time", "part_time", "full_or_part_time", "not_said"]
    quote: str


class AdAgency(Input):
    value: Literal["yes", "no", "not_said"]
    quote: str


# JSON has no other numbers, and a pay of 1e400 or a boolean is none.
Amount = Annotated[float, Field(strict=True, ge=0, allow_inf_nan=False)]


class AdPay(Input):
    from_: Amount | None = Field(alias="from")
    to: Amount | None
    per: Literal["year", "month", "hour"] | None
    currency: str | None = Field(max_length=8, description="As EUR.")
    quote: str


class WrittenLanguage(Input):
    tag: str = Field(max_length=200, description="Its language tag, such as en or pt.")
    quote: str = Field(description="A line of the ad in this language.")


class AdLanguage(Input):
    language: str = Field(max_length=200)
    need: Literal["required", "welcome"]
    level: str | None = Field(max_length=200)
    quote: str
    tag: str | None = Field(
        default=None, max_length=200, description="Its language tag, such as de."
    )
    choice: int | None = Field(
        default=None,
        strict=True,
        description="Languages of which one is enough share a number. Any other has its own.",
    )


class AdStates(Input):
    written_in: list[WrittenLanguage] | None = Field(
        default=None, description="Languages the ad is written in."
    )
    home_office: AdHomeOffice
    contract: AdContract
    hours: AdHours | None = None
    agency: AdAgency
    pay: AdPay
    languages: list[AdLanguage] = Field(
        description="Languages the ad asks applicants to have. The language it is written in is none by itself."
    )


class VerdictItem(Input):
    job_id: Identifier
    content_version: int = Field(ge=1)
    points: list[AdPoint] = Field(
        description="Decisive points first: work, tools, level, who can do it and where."
    )
    rules_out: list[BrokenLine] = Field(
        description="Exact words that break a firm line of theirs. Usually empty."
    )
    highlights: list[AdQuote] = Field(
        description="Other places they should see when they read the ad, such as pay, hours, travel or something odd."
    )
    check: list[Annotated[str, Field(max_length=600)]] = Field(
        description="What to ask the employer or find out before applying."
    )
    ad: AdStates = Field(
        # One sentence for every quote below: the list of tools has little room.
        description="Quote exact words from one line of the ad. Empty if it does not say.",
    )
    score: int = Field(
        strict=True, ge=0, le=100, description="0 to 100 in steps of 5, by the scale."
    )
    verdict: Literal["fits", "maybe", "no_fit"] = Field(description="By the scale.")
    reason: str = Field(
        # Check each reason in the service so one refusal does not reject the batch.
        json_schema_extra={"maxLength": REASON_CHARS},
        description='One or two sentences to the person as "you", in the language they write in: '
        f"what decides it, and what they should know first. No score. At most {REASON_CHARS} characters.",
    )


class JobJudge(Input):
    person_version: str = Field(
        max_length=64,
        description='From workspace_context with include ["background"], read before you judged.',
    )
    model: str = Field(default="", max_length=80)
    items: list[VerdictItem] = Field(min_length=1, max_length=50)


class JobKeep(Input):
    kept: bool = Field(description="true keeps the job in the relevant ones; false undoes it.")
    expected_kept_at: str | None = Field(
        default=None, description="With kept false: the kept_at of the Keep to undo."
    )

    @model_validator(mode="after")
    def undo_names_its_keep(self):
        if self.kept != (self.expected_kept_at is None):
            raise ValueError("expected_kept_at goes with kept false, and only with it.")
        return self


class LinkInput(Input):
    other_id: Identifier = Field(
        description="The job to keep: the one job_id's duplicate signal names."
    )
    decision: Literal["same", "different"] = Field(
        description="same: one vacancy (owner only). different: two."
    )
    expected_version: int | None = Field(
        default=None, ge=1, description="Required with same: job_id's version."
    )
    other_version: int | None = Field(
        default=None, ge=1, description="With same, optional: other_id's version."
    )


class ApplicationsCreate(Input):
    items: list[ApplicationInput] = Field(min_length=1, max_length=50)


class NewReply(ReplySchedule):
    kind: ReplyKind
    date: PastDay | None = Field(default=None, description="YYYY-MM-DD; today when omitted.")
    note: str | None = Field(default=None, max_length=2000)


class ReplyFix(ReplySchedule):
    reply_id: Identifier
    kind: ReplyKind | None = None
    date: PastDay | None = None
    note: str | None = Field(default=None, max_length=2000)
    delete: bool = False


# Fields of an application that only change with the version read (applications_get).
VERSIONED_FIELDS = (
    "closed_on",
    "closing_note",
    "asked_again_on",
    "news_on",
    "snoozed_until",
    "priority",
    "deadline",
    "required_documents",
    "requirements",
    "questions",
    "answers",
    "salary",
)


class ApplicationItem(ReminderFields):
    application_id: Identifier
    expected_version: int | None = Field(
        default=None,
        ge=1,
        description="Application version required for reply_fix, reminders, priority, deadline, documents, requirements, questions, answers or salary.",
    )
    stage: Stage | None = Field(
        default=None,
        description="closed needs outcome; from closed it reopens; applied is the stamp Applied, shortlisted its undo.",
    )
    outcome: Outcome | None = None
    applied_on: PastDay | None = Field(
        default=None,
        description="Owner only. With applied: the day it was sent; today when omitted.",
    )
    closed_on: PastDay | None = None
    closing_note: str | None = Field(default=None, max_length=2000)
    concluded_on: PastDay | None = None
    reply: NewReply | None = Field(
        default=None,
        description="An employer reply to a sent application: interview, offer and rejection move the stage; other never does. Not with stage.",
    )
    reply_fix: ReplyFix | None = Field(
        default=None, description="Correct or delete a recorded reply."
    )
    priority: Priority | None = None
    deadline: Day | None = None
    required_documents: list[DocumentKindRequired] | None = required_documents_field()
    requirements: list[Requirement] | None = Field(
        default=None, max_length=100, description="Replaces the list; keep ids to keep items."
    )
    questions: list[Question] | None = Field(
        default=None, max_length=100, description="Replaces the list; keep ids to keep items."
    )
    answers: dict[str, Any] | None = Field(
        default=None, description="Replaces all answers: include those to keep."
    )
    salary: Salary | None = salary_field()

    @model_validator(mode="after")
    def version_for_fields(self):
        if self.expected_version is None and self.model_fields_set & set(VERSIONED_FIELDS):
            raise ValueError(
                "Give expected_version (from applications_get) to change these fields."
            )
        return self


class ApplicationsUpdate(Input):
    items: list[ApplicationItem] = Field(min_length=1, max_length=200)
