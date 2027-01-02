"""Response models: what each operation returns, for OpenAPI and the generated client.

The services return plain dictionaries; REST validates them against these models
and leaves out what a record does not carry (``response_model_exclude_unset``).
Models based on Out pass through fields they do not name. Models that return a
limited selection of untrusted data use BaseModel to discard extra fields.
A field that only some records or options carry has a default.
"""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ..ai_runs import AiRun, Effort, RunDefaults
from ..career.models import Employment
from ..career.preferences import PreferenceItem
from ..desk.proposal import FreshPage
from ..desk.snapshot import Look
from ..jobs.discovery.models import SiteTerms
from ..jobs.judging import MAX_AD_AGE_DAYS, Refusal, ReportState
from ..jobs.judging.progress import CheckProgress
from ..jobs.judging.reserve import PlanLimits
from ..jobs.judging.settings import FirstStart
from ..models import REASON_CHARS, AdPay, AdStates, Building, Harness, Language
from ..street.profiles import CompanyProfile

Number = int | float
Json = dict[str, Any]


class Out(BaseModel):
    model_config = ConfigDict(extra="allow")


class Record(Out):
    id: str
    version: int


class Page(Out):
    total: int
    limit: int | None = None
    offset: int | None = None


class Deleted(Out):
    """A permanent deletion."""

    deleted: bool
    id: str | None = None
    name: str | None = None


class DeletedDocument(Deleted):
    """A discarded paper may still await a checkpoint."""

    cleanup_pending: bool | None = None


class TransferGrant(Out):
    """A one-shot grant: send the request to ``url`` with ``headers`` before it expires."""

    url: str = Field(description="Absolute, on the workspace's public origin.")
    method: str
    headers: dict[str, str]
    curl: str | None = Field(default=None, description="The same request as a shell line.")


class FileGrant(TransferGrant):
    expires_at: str
    max_bytes: int | None = None


class OperationGrant(TransferGrant):
    expires_in: int


# Batches


class BatchItem(Out):
    index: int = Field(description="The item's position in the request.")
    id: str | None = Field(default=None, description="The record; none for a failed create.")
    ok: bool
    version: int | None = Field(default=None, description="The record's version after a change.")
    result: Json | None = None
    error: Json | None = Field(default=None, description="The Error body of a failed item.")


class BatchResult(Out):
    """One result per selected item; each item succeeds or fails on its own."""

    batch_id: str | None = Field(
        default=None, description="The batch of the recorded changes (changes_list batch_id)."
    )
    items: list[BatchItem]
    total: int
    succeeded: int
    failed: int


# Workspace


class Storage(Out):
    database_bytes: int
    free_bytes: int
    restore_limit_bytes: int
    restore_limit_configured_bytes: int | None = None
    retention_days: int
    kept_runs_per_source: int


class WorkspaceInfo(Out):
    name: str
    version: str
    schema_version: int
    origin: str | None = None
    api_base: str
    mcp_endpoint: str
    single_owner: bool
    actor: str = Field(description="owner, agent:<token name> or system: the label of changes.")
    storage: Storage
    workflow: str
    demo: bool = Field(
        default=False,
        description="A disposable demo workspace: fictional data, nothing kept, no job site contacted.",
    )


class WorkspaceContextSettings(Out):
    ask_again_days: int
    no_reply_days: int
    spoken_languages: list[str]
    spoken_line: str | None = Field(default=None, description="The language line for jobs_judge.")
    version: int
    collection: Json


class MatchingExample(BaseModel):
    title: str
    verdict: Literal["fits", "maybe", "no_fit"]
    decision: Literal["kept", "dismissed"]
    reason: str


class CareerQuestion(BaseModel):
    """One question about Profile."""

    id: str
    because: str = Field(description="Why the model asked.")
    question: str
    career_id: str | None = Field(
        description="The entry that the answer belongs to; null: the owner says where."
    )
    career_version: int | None
    highlight_id: str | None = Field(description="The line that a better one replaces.")
    highlight_version: int | None


class WorkspaceContext(Out):
    """workspace_context: what to know before deciding or writing."""

    workspace: Json
    counts: dict[str, int]
    settings: WorkspaceContextSettings
    profile: Json
    preferences: Json
    career: list[Json]
    templates: list[Json]
    job_lines: list[str] | None = Field(
        default=None,
        description="Numbered search lines for jobs_judge, following the numbers in background.",
    )
    background: str | None = Field(
        default=None,
        description="All of Profile that a job is compared with, without its names.",
    )
    questions: list[CareerQuestion] | None = Field(
        default=None,
        description="Questions about Profile, in the order of the reading. highlights_save takes the answers.",
    )
    decisions: list[MatchingExample] | None = Field(
        default=None, description="The owner's newest decisions about jobs that were judged."
    )
    person_version: str | None = Field(
        default=None,
        description="Names background, decisions and the lines on the search, for jobs_judge.",
    )
    skills: list[Json]
    feedback: list[Json] = Field(
        default=[], description="The owner's corrections of agent work since the previous read."
    )
    feedback_more: bool | None = Field(
        default=None,
        description="true: more corrections matched than feedback lists (the newest 30); read the earlier ones with feedback_since.",
    )


class Event(Out):
    id: str
    kind: str
    created_at: str
    actor: str | None = None
    batch_id: str | None = None
    job_id: str | None = None
    application_id: str | None = None
    payload: Json = {}
    subject: Json | None = None


class EventPage(Page):
    items: list[Event]


class SkillSummary(Out):
    name: str
    title: str
    summary: str
    description: str
    example: str
    files: list[str]
    file_details: list[Json] = []


class SkillList(Out):
    items: list[SkillSummary]
    total: int


class Skill(Out):
    name: str
    path: str
    content: str


# Jobs


class ApplicationRef(Out):
    id: str
    stage: str
    ready: bool = False
    outcome: str | None = None
    version: int


class Signals(Out):
    computed: bool
    language: str | None = None
    languages: list[str] = Field(
        default=[], description="Languages of the ad in the order the check gave them."
    )
    required: list[list[str]] = Field(
        default=[], description="Required languages. One language in each group is enough."
    )
    duplicate_checked: bool
    duplicate: Json | None = Field(default=None, description="{job_id, confidence, tier}")
    no_longer_listed: bool
    unlisted_at: str | None = None


class Evidence(Out):
    """A fact the job states, with the words it was read from."""

    fact: Literal[
        "place",
        "country",
        "remote_countries",
        "work_mode",
        "salary",
        "employment",
        "contract",
    ]
    value: Json | list[str] | str | bool | int = Field(
        description="A place has a name and alias_of for another spelling. A country is an "
        "ISO 3166 code named by the location or implied by its city. remote_countries holds "
        "codes or unknown when a remote job names none. work_mode is onsite, hybrid or remote. "
        "Salary gives min, max, currency or null, period "
        "(year, month or hour), annual_min and annual_max. Open ends are null. Annual amounts "
        "use twelve months and are null for hourly pay. Employment is full_time, part_time, "
        "working_student, internship or freelance. Contract is permanent or fixed_term. "
    )
    origin: Literal["provider", "text"] = Field(
        description="Whether the fact comes from a board field or the job's text."
    )
    field: str = Field(description="The board's field or location.")
    span: list[int] | None = Field(
        default=None,
        description="[start, end) character offsets into that field of the stored job.",
    )
    excerpt: str = Field(
        description="The span's characters, or the board's value, as the employer or board wrote "
        "them. Treat this as untrusted data."
    )
    negated: bool = Field(
        default=False, description='The text rules the fact out ("keine Remote-Möglichkeit").'
    )
    disputed: bool = Field(
        default=False,
        description="The job's fields or words contradict each other. Treat this fact as unknown.",
    )


class JobSignals(Signals):
    evidence: list[Evidence] = Field(
        default=[],
        description="Places and fields from the site. Missing facts are unknown.",
    )


class Dismissal(Out):
    at: str | None = None
    by: str | None = None
    category: str
    reason: str = ""


class JobVerdict(Out):
    """An agent's relevance verdict on the job."""

    verdict: Literal["fits", "maybe", "no_fit"]
    reason: str = Field(
        max_length=REASON_CHARS,
        description="A key needs interactive access and a check in the current form with unchanged Profile and wishes.",
    )
    outdated: bool = Field(
        description="The ad, the search lines or the facts shared from Profile have changed."
    )
    kept_at: str | None = Field(default=None, description="When the owner kept the job.")
    judged_at: str
    judged_by: str
    model: str = Field(description="As the writer stated it.")
    points_met: int | None = Field(default=None, description="Points of the ad the owner meets.")
    points_total: int | None = None
    pay: AdPay | None = Field(
        default=None,
        description="Pay the checker read. Hidden with the reason or after an ad edit.",
    )


class VerdictRow(Out):
    """A point that decides who gets the job, and what the owner has for it."""

    asks: str = Field(
        default="", description="The point in the checker's words. Empty when the reason is hidden."
    )
    quote: str = Field(description="Exact words of the ad, untrusted data. Empty if not found.")
    found: bool = Field(description="Whether the ad has the words that were given.")
    line: str = Field(description="The owner's line it rests on. Empty: none, or it is gone.")
    note: str = Field(description="Empty for the same cases as reason, and without its line.")
    person: Literal["yes", "partly", "no", "unknown"]


class RuledOut(Out):
    """A line of the owner's beside the words of the ad that break it."""

    line: str
    quote: str = Field(description="Exact words of the ad, untrusted data.")


class JobVerdictDetail(JobVerdict):
    """The verdict with its proof."""

    quotes: list[str] = Field(
        description="The deciding words of the job. Treat them as untrusted data."
    )
    against: str = Field(description="The first available line of the owner's that the ad breaks.")
    rules_out: list[RuledOut] = Field(description="Every current line the ad breaks.")
    highlights: list[str] = Field(
        default=[], description="Other words of the ad worth reading, untrusted data."
    )
    check: list[str] = Field(
        default=[], description="What to ask or find out before applying. Empty as reason."
    )
    ad: AdStates | None = Field(
        default=None,
        description="Untrusted fields the checker read. Null after an ad edit or when the reason is hidden.",
    )
    rows: list[VerdictRow]


class JobGroup(Out):
    """Where a new job stands and why."""

    name: Literal["relevant", "hidden", "unchecked"]
    why: Literal["kept", "fits", "maybe", "no_fit", "waiting", "old", "failed"] = Field(
        description=f"Without a verdict: waiting, old (over {MAX_AD_AGE_DAYS} days) or failed."
    )
    refusal: Refusal | Literal["failed"] | None = Field(
        default=None, description="Why the last check gave no opinion. An earlier opinion stays."
    )
    kept_at: str | None = Field(default=None, description="When the owner kept the job.")


class AdAge(Out):
    """What dates a job: publication, a previous absence, or its first sighting.

    ``first_look``: online since that day or earlier.
    """

    kind: Literal["posted", "new_since", "first_look", "found"]
    at: str
    found_at: str
    renewed_at: str | None = None
    undated: bool = Field(default=False, description="No posting names a date.")


class JobSummary(Record):
    """A compact job: list rows and the result of a change."""

    title: str
    company: str
    location: str
    url: str
    triage: str
    complete: bool
    created_at: str
    ad_age: AdAge
    updated_at: str | None = None
    content_version: int | None = None
    metadata: Json = {}
    posting_preview: str | None = None
    source: str | None = None
    job_type: str | None = None
    site_salary: str | Json | None = None
    site_contract: Literal["permanent", "fixed_term", "internship", "freelance"] | None = None
    application: ApplicationRef | None = None
    application_count: int
    signals: Signals
    dismissal: Dismissal | None = None
    verdict: JobVerdict | None = None
    group: JobGroup | None = Field(default=None, description="None unless the job is new.")


class Observation(Out):
    id: str
    url: str
    identity: str
    source_id: str | None = None
    source_name: str | None = None
    source_kind: str | None = None
    first_seen_at: str
    last_seen_at: str
    unlisted_at: str | None = None
    added_by: str | None = Field(
        default=None, description="Who added it, if no source found it: an actor label."
    )


class Job(JobSummary):
    """A job in full: the posting, its overrides and every observation."""

    note_count: int = Field(description="Notes on the job and all its applications.")
    document_count: int = Field(
        description="Papers across all its applications, each counted once regardless of version."
    )
    posting: str
    signals: JobSignals
    verdict: JobVerdictDetail | None = None
    overrides: Json = {}
    site_url: str = Field(
        default="",
        description="Where the site named by source has the ad, by chai's own record.",
    )
    employer_url: str = Field(
        default="",
        description="Another address of the job that an ad gave, on another host. It may redirect.",
    )
    postings: list[Observation] = []
    created: bool | None = Field(default=None, description="On jobs_create: a new job.")
    needs_text: bool | None = Field(
        default=None,
        description="On jobs_create: the posting text is missing; add it with jobs_update.",
    )
    hint: str | None = Field(
        default=None, description="On jobs_create by an agent: how the missing text gets here."
    )


class VerdictCounts(Out):
    """Relevant, hidden and unchecked add up to ``new``. Unlisted overlaps all three."""

    relevant: int
    hidden: int
    unchecked: int
    unchecked_failed: int = Field(description="Ads whose check gave no opinion.")
    unchecked_old: int = Field(description="Other unchecked ads past the age for automatic checks.")
    unchecked_unlisted_fresh: int = Field(description="Other unchecked ads no longer listed.")
    unlisted: int
    hidden_outdated: int = Field(description="The hidden ones judged before a change.")


class JobCounts(Out):
    all: int
    new: int
    shortlisted: int
    dismissed: int
    dismissed_by: dict[str, int]
    verdicts: VerdictCounts
    close: int | None = Field(
        description="Unchecked jobs with a title like the owner's job titles; null without job titles."
    )


class UnknownFields(Out):
    """Jobs in this group shown by switching these filters to Not known."""

    fields: list[Literal["only_with_pay", "employment", "work_mode", "requires"]]
    count: int


class City(Out):
    hint: str | None = None
    id: int
    name: str
    state: str
    country: str


class SearchCity(City):
    km: int


class JobPage(Page):
    city: SearchCity | None = None
    unclear_count: int | None = None
    items: list[JobSummary]
    counts: JobCounts | None = None
    facets: dict[str, list[str]] | None = None
    unspoken_required: Json | None = None
    unknown_fields: list[UnknownFields] | None = None


class ResolvedJob(JobSummary):
    matched_by: list[str]
    applications: list[Json] = []


class ResolvedJobs(Out):
    items: list[ResolvedJob]
    total: int
    url: str | None = None
    identities: list[str] = []
    identity_conflict: bool = False


class JobBatch(Out):
    items: list[Job]
    missing: list[str] = Field(default=[], description="Requested ids that do not exist.")


class DuplicateGroup(Out):
    reference_id: str
    job_ids: list[str]
    size: int
    confidence: Number
    tier: str
    signals: list[str] = []
    reasons: Json = {}
    identical_postings: bool
    merge_blocked: bool
    open_application_ids: list[str] = []
    items: list[Json]


class DuplicatePage(Page):
    items: list[DuplicateGroup]
    min_confidence: Number
    tiers: dict[str, Number]


# Notes and the timeline


class Note(Record):
    job_id: str
    application_id: str | None = None
    scope: str = Field(description="job or application")
    body: str
    author: str | None = None
    pinned: bool
    pinned_at: str | None = None
    created_at: str
    updated_at: str


class EmployerApplication(BaseModel):
    id: str
    job_id: str
    title: str
    stage: str
    applied_at: str | None
    first_recorded_reply: str | None
    closed_on: str | None
    recorded_outcome: str | None


class Fit(BaseModel):
    reason: str = Field(max_length=REASON_CHARS)
    judged_by: str
    model: str


class OtherJob(BaseModel):
    company: str
    likely_duplicate: bool
    id: str
    title: str
    triage: str
    fit: Fit | None = None


class ReadPay(BaseModel):
    currency: str
    period: Literal["hour", "month", "year"]
    min: Number | None
    max: Number | None


class Employer(BaseModel):
    name_match_only: bool
    reviewed_name: str | None
    names: list[str]
    industries: list[str]
    cities: list[str]
    careers: str | None
    applications: list[EmployerApplication]
    notes: list[Note]
    other_jobs: list[OtherJob]
    ads: int
    ads_with_pay: int
    ads_with_unclear_pay: int
    pay: list[ReadPay]


class EmployerRead(BaseModel):
    employer: Employer | None
    profile: CompanyProfile | None


class TimelineItem(Out):
    id: str
    type: str = Field(description="note or event")
    kind: str = Field(description="note, event or reply")
    scope: Json
    job_id: str | None = None
    application_id: str | None = None
    actor: str | None = None
    batch_id: str | None = None
    created_at: str
    note: Json | None = None
    event: Json | None = None


class Timeline(Page):
    items: list[TimelineItem]
    counts: dict[str, int]
    scope: Json


# Applications


class EmployerRequirement(Out):
    id: str
    kind: str
    text: str
    blocking: bool
    resolved: bool
    note: str = ""


class InterviewTime(Out):
    day: str
    time: str | None = None
    timezone: str | None = None
    offset: str | None = None


class NextInterview(InterviewTime):
    reply_id: str = Field(description="The reply that holds it, to correct it by.")


class Reply(Record):
    interview: InterviewTime | None = None
    answer_by: str | None = None
    application_id: str
    job_id: str | None = None
    kind: str
    date: str
    note: str = ""
    created_by: str | None = None
    updated_by: str | None = None
    created_at: str
    updated_at: str


class ApplicationRow(Record):
    """An application as lists show it; ready and missing are computed."""

    job_id: str
    cv_writing: Literal["running", "review", "failed"] | None = None
    building: Building = Field(description="The permanent building assigned at creation.")
    empty: bool = Field(
        description="Undoing the shortlist would remove this application without losing work."
    )
    stage: str
    outcome: str | None = None
    priority: int | None = None
    deadline: str | None = None
    salary: str | None = Field(default=None, description="The owner's pay expectation.")
    applied_at: str | None = None
    closed_on: str | None = None
    on_street: bool
    concluded_on: str | None = None
    asked_again_on: str | None = None
    news_on: str | None = None
    news_due: bool
    snoozed_until: str | None = None
    quiet_since: str | None = Field(
        default=None, description="Latest sent, follow-up or reply day while Applied."
    )
    quiet_days: int | None = None
    ask_again_on: str | None = None
    close_on: str | None = None
    reminder: Literal["ask_again", "close"] | None = None
    required_documents: list[str]
    ready: bool
    missing: list[str] = Field(description="cv, letter and requirement:<id> still missing.")
    documents_count: int
    open_requirements: int
    blocking_requirements: int
    preparation: list[Json] = []
    next_interview: NextInterview | None = Field(
        default=None,
        description="Earliest interview that has not begun. A day without a time counts from midnight to the end of that day in the caller's time zone. Null when none remain.",
    )
    answer_by: str | None = None
    last_reply: Json | None = None
    created_at: str
    updated_at: str
    job: Json


class FormQuestion(Out):
    """A question of the employer's application form."""

    id: str
    label: str
    type: str = "text"
    required: bool = False
    options: list[str] = []
    max_length: int | None = None


class Application(ApplicationRow):
    """An application in full, with its job, form, requirements and replies."""

    job: Job | JobSummary
    questions: list[FormQuestion] = []
    answers: Json = {}
    requirements: list[EmployerRequirement] = []
    closing_note: str | None = None
    replies: list[Reply] = []
    pinned_note: Note | None = None
    from_shortlist: bool = False


class ApplicationChange(Application):
    """The application after a change; its job is the compact summary."""


class ApplicationBatch(Out):
    items: list[Application]
    missing: list[str] = Field(default=[], description="Requested ids that do not exist.")


class NoReply(Out):
    days: int
    source: str
    overdue: int | None = None


class ApplicationPage(Page):
    items: list[ApplicationRow]
    stage_counts: dict[str, int]
    ask_again_due: int
    close_due: int
    no_reply: NoReply | None = None
    sources: list[str] | None = None


class Stats(Out):
    period: str
    since: str | None = None
    applied: int
    replied: int
    reply_rate: Number | None = None
    interviews: int
    interview_rate: Number | None = None
    median_days_to_reply: Number | None = None
    funnel: list[Json]
    by_source: list[Json] | None = None


# Documents and files


class WorkspaceFile(Record):
    pdf_pages: int | None = Field(
        default=None, description="Page count when reading a CV or letter revision."
    )
    owner_type: str
    owner_id: str
    name: str
    media_type: str
    size: int
    sha256: str
    source_sha256: str | None = None
    url: str
    created_at: str


class FilePage(Page):
    items: list[WorkspaceFile]


class Document(Record):
    proposed: bool = False
    written_by: Harness | None = None
    editable_cv: bool = False
    look: Look | None = None
    with_photo: bool | None = None
    can_change_look: bool = False
    look_blocked: str | None = None
    application_id: str
    kind: str
    title: str
    revision_number: int
    previous_id: str | None = None
    complete: bool = Field(description="A CV or letter whose PDF is stored.")
    text: str | None = None
    text_from: str | None = Field(default=None, description="tex or pdf")
    source_sha256: str | None = None
    content: Json | None = None
    highlight_ids: list[str] = []
    career_ids: list[str] = []
    note: str = ""
    files: list[WorkspaceFile] = []
    file_count: int | None = None
    created_at: str


class Uploads(Out):
    pdf: FileGrant | None = None
    source: FileGrant | None = None


class NewDocument(Document):
    uploads: Uploads | None = Field(
        default=None, description="CV or letter: PUT each file's bytes with its grant."
    )


class DocumentPage(Page):
    items: list[Document]


class Comparison(Out):
    document_id: str
    other_id: str | None = None
    added: int
    removed: int
    lines: list[Json]
    text: Json


class DocumentCheck(Out):
    code: str
    message: str = Field(description="What it names follows the first colon.")
    line: str | None = Field(default=None, description="An excerpt of the PDF's own text.")


class PdfText(Out):
    text: str
    cut: bool = Field(description="Whether more follows than this text.")


class DocumentDetail(Document):
    copy_text: str | None = Field(
        default=None,
        description="A finished CV in plain text, from the words kept for this version.",
    )
    checks: list[DocumentCheck] | None = Field(
        default=None,
        description="CV or letter with its PDF: facts to look at, never a verdict. An empty list means nothing found.",
    )
    pdf_text: PdfText | None = Field(
        default=None, description="What a machine reads in the PDF, when text is the source's."
    )
    comparison: Comparison | None = Field(
        default=None, description="With compare_to: the line diff against that revision."
    )


# Career


class Profile(Out):
    name: str
    email: str
    phone: str
    location: str
    headline: str
    summary: str
    links: list[Json] = []
    metadata: Json = {}
    version: int


NEEDS_CHECK = (
    "Only in full reads of the owner. Job checks can use it only after the owner verifies it."
)


class CareerEntry(Record):
    job_id: str | None = None
    separate: bool = False
    employer_block: str | None = None
    employer_dates: Json | None = None
    same_job: str | None = Field(
        default=None,
        description="Jobs with the same value have one title without a break. They may be one job with different projects.",
    )
    needs_check: bool | None = Field(default=None, description=NEEDS_CHECK)
    kind: str
    title: str
    organization: str
    narrative: str | None = None
    narrative_preview: str | None = None
    dates: Json | None = None
    skills: list[str] = []
    metadata: Json | None = None
    employment: Employment | None = Field(
        default=None,
        description="What a job was: metadata.employment_kind, which only the owner sets, or as the title says.",
    )
    position: int
    highlight_count: int | None = None
    highlight_preview: str | None = None
    file_count: int | None = None
    verified: bool = Field(
        description="Set by the owner only; an agent token cannot change a verified entry's kind, title, organization, dates, skills or narrative."
    )
    visibility: Literal["visible", "ask", "hidden"] = Field(
        description="ask: goes into an application only after the owner says yes for that application; hidden: never read by an agent token. Set by the owner only."
    )
    created_at: str
    updated_at: str


class Highlight(Record):
    cv_source: dict[int, str] | None = Field(
        default=None, description="Original CV lines, owner only."
    )
    needs_check: bool | None = Field(default=None, description=NEEDS_CHECK)
    career_id: str
    career_title: str | None = None
    career_organization: str | None = None
    text: str | None = None
    text_preview: str | None = None
    approved: bool = Field(description="The highlight's verification; only the owner approves.")
    always_include: bool
    position: int
    metadata: Json | None = None
    visibility: Literal["visible", "hidden"] = Field(
        description="hidden: never read by an agent token. Set by the owner only."
    )
    created_at: str
    updated_at: str


class BackgroundLine(Out):
    """A line of the background. Without an id it cannot be taken out."""

    text: str
    id: str | None
    goes: bool = Field(description="Whether the text has it.")


class BesideBackground(BaseModel):
    """What else goes of the owner with each ad, word for word."""

    looking_for: list[str]
    ruled_out: list[str]
    examples: list[MatchingExample] = Field(description="The newest decisions, as they go.")


class WaitingEntry(Out):
    """An entry that needs the owner's check, or has lines that do."""

    entry: CareerEntry
    lines: list[Highlight] = Field(description="Its lines that need a check of their own.")


class JobFact(Out):
    """A line from Facts about me, after contact details are taken out."""

    id: str
    text: str
    goes: bool


class Background(Out):
    """The owner's background for comparing jobs: Profile with totals, without its name fields."""

    text: str
    person_version: str = Field(description="Names this text and what goes beside it.")
    facts: list[JobFact]
    lines: list[BackgroundLine]
    unchecked: int = Field(description="Visible entries that wait for the owner and are not in it.")
    waiting: list[WaitingEntry] = Field(
        description="All that is not in the text only because the owner has not checked it."
    )
    beside: BesideBackground


class CareerPage(Page):
    items: list[CareerEntry]


class CareerBatch(Out):
    items: list[CareerEntry] = Field(description="Full entries with highlights and files.")
    missing: list[str] = []


class HighlightPage(Page):
    items: list[Highlight]


class ReviewedFact(Record):
    type: Literal["entry", "highlight"]
    verified: bool
    visibility: Literal["visible", "ask", "hidden"]


class ReviewResult(Out):
    items: list[ReviewedFact] = Field(description="Each fact after the review, in request order.")


class Template(Record):
    kind: str
    name: str
    is_default: bool
    tex: str | None = None
    guidance: str | None = None
    rules: Json | None = None
    file_count: int | None = None
    files: list[WorkspaceFile] = []
    created_at: str
    updated_at: str


class TemplatePage(Page):
    items: list[Template]


class ImportPreviewResult(Out):
    entries: list[Json]
    warnings: list[Any] = []
    profile: Json | None = None


class ImportResult(Out):
    items: list[CareerEntry]
    total: int
    profile: Profile | None = None


# Preferences


class WaitingRule(Out):
    text: str
    by: str = Field(description="The actor label of who wrote it.")
    at: str


class PreviousList(Out):
    """The earlier list, with the key name and time of the first change by an agent or script."""

    items: list[PreferenceItem]
    by: str
    at: str


class PreferenceSection(Out):
    section: str
    title: str
    description: str
    items: list[Json] = Field(description="{text} and, in writing, {text, scope}.")
    version: int
    updated_at: str | None = None
    updated_by: str | None = None
    before: PreviousList | None = Field(
        default=None, description="Only the owner sees this list and decides which list to keep."
    )
    waiting: list[WaitingRule] | None = Field(
        default=None, description="working_with_me for the owner: rules agents wrote, undecided."
    )
    hint: str | None = Field(
        default=None, description="On an agent's change to working_with_me: what happens next."
    )


class Settings(Out):
    city: SearchCity | None = None
    ask_again_days: int
    no_reply_days: int
    spoken_languages: list[str]
    country: str = Field(description="Where the owner lives, as an ISO 3166-1 code, or empty.")
    version: int
    updated_at: str | None = None


class Preferences(Out):
    sections: list[PreferenceSection]
    settings: Settings


# Collection


class SourceFailure(BaseModel):
    name: str
    reason: Literal["blocked", "not_found", "no_response", "invalid_config", "other"]


class Collection(Out):
    places: list[City] | None = None
    enabled: bool
    version: int
    sources_failing: int | None = None
    source_failures: list[SourceFailure] = Field(
        default_factory=list,
        max_length=3,
        description="Up to three sources, longest failing first within each one's recent checks.",
    )
    kinds: Json | None = None
    providers: list[Json] | None = None
    fetches: Json | None = None
    results: BatchResult | None = Field(
        default=None, description="collection_update: one result per cancel and retry."
    )
    source_count: int
    enabled_sources: int
    queued_tasks: int
    running_tasks: int
    next_run_at: str | None = None


class ProviderCapability(Out):
    supported: bool
    kind: str
    description: str
    transport_version: str
    credentials_required: bool


class ProviderPolicy(Out):
    enabled: bool
    min_interval_seconds: Number = Field(description="Seconds between two requests.")


class ProviderRuntime(Out):
    """The shared window: when the next request may go and what the last one answered."""

    next_allowed_at: str | None = None
    cooldown_until: str | None = None
    last_request_at: str | None = None
    last_status: int | None = None
    last_error: str | None = None
    requests_hour: int
    requests_day: int
    total_requests: int


class Provider(Record):
    name: str
    capability: ProviderCapability
    policy: ProviderPolicy
    runtime: ProviderRuntime
    updated_at: str | None = None


class ProviderList(Out):
    items: list[Provider]
    total: int


class Task(Out):
    id: str
    kind: str
    state: str
    attempts: int
    run_id: str | None = None
    source_id: str | None = None
    source_name: str | None = None
    job_id: str | None = None
    job_title: str | None = None
    payload: Json = {}
    result: Json | None = None
    error: str | None = None
    next_run_at: str | None = None
    created_at: str
    updated_at: str


class RunTask(Out):
    """One fetch of a run, without its inputs and result."""

    id: str
    kind: str
    provider: str | None = None
    state: str
    attempts: int
    error: str | None = None
    next_run_at: str | None = None
    updated_at: str


class CollectionRun(Out):
    id: str
    state: str
    source_id: str | None = None
    source_name: str | None = None
    source_version: int | None = None
    managed: bool = Field(description="A scheduled check of a source the directory controls.")
    counts: Json = {}
    http_requests: int | None = None
    partial: bool | None = None
    unchanged: bool | None = Field(
        default=None, description="The board answered unchanged since the last check read it."
    )
    task_ids: list[str] = []
    tasks: list[RunTask] = []
    created_at: str
    started_at: str | None = None
    finished_at: str | None = None
    next_run_at: str | None = None


class CollectionRunPage(Page):
    items: list[CollectionRun]


class Detection(Out):
    """How long after publication a source found the jobs it added, in seconds."""

    count: int = Field(description="Jobs measured: published with a time, after the settings.")
    p50_s: int | None = None
    p90_s: int | None = None
    max_s: int | None = None
    no_time: int = Field(description="Jobs whose source gave no publication time.")
    excluded: int = Field(
        description="Jobs published before the source was added or last changed, or found"
        " before or over 30 days after publication."
    )


class Source(Record):
    circles: list[SearchCity] = []
    circle_error: str | None = None
    name: str
    kind: str
    url: str
    enabled: bool
    managed: bool = Field(
        description="One of the Reviewed sources: change it there, not as a source."
    )
    automatic_collection: bool
    config: Json
    filters: Json
    around: list[str] = Field(
        default=[],
        description="Large cities in the filters. Each stands for the towns around it too.",
    )
    schedule: Json
    counts: dict[str, int] = Field(
        default={},
        description="Jobs saved under this source, ever shortlisted, applied and replied. "
        "Only the first source counts a shared posting here. For the last check, "
        "last_run.counts.created and existing count new and known postings respectively.",
    )
    detect: Detection | None = Field(
        default=None, description="How soon its new jobs of the last 7 days were found."
    )
    last_run: Json | None = None
    last_outcome: str | None = None
    access_refused: bool | None = None
    last_error: str | None = None
    next_run_at: str | None = None
    created_at: str
    updated_at: str


class SourcePage(Page):
    items: list[Source]


class SourceDetail(Source):
    recent_runs: list[Json] = Field(default=[], description="The latest checks, newest first.")


class SitemapPosting(BaseModel):
    """Only these fields from a job page may appear in the preview."""

    url: str = Field(max_length=2000, description="The canonical address actually fetched.")
    title: str = Field(max_length=400)
    company: str = Field(max_length=300)
    location: str = Field(max_length=500)
    description_complete: bool = Field(description="False if the posting text was truncated.")


class SitemapPreviewResult(BaseModel):
    """One owner preview. Items already read remain available when a later request stops."""

    automatic_collection: Literal[False]
    status: Literal[
        "ok",
        "partial",
        "empty",
        "denied",
        "missing",
        "unsupported",
        "unavailable",
        "provider_paused",
        "provider_interval",
        "provider_cooldown",
        "blocked_site",
        "provider_redirect",
        "private_url",
        "robots_invalid",
        "robots_pacing",
        "robots_unavailable",
        "sitemap_denied",
        "sitemap_unsupported",
        "sitemap_unavailable",
    ]
    retry_at: str | None = Field(description="Earliest retry time, if known. No retry is queued.")
    requests: int = Field(description="Budget reservations, including failed lookups.")
    eligible: int = Field(description="Distinct eligible job page URLs.")
    filtered: int = Field(description="Paths outside the selection or already used for discovery.")
    rejected: int = Field(description="Invalid or off-site sitemap entries.")
    denied: int = Field(description="Job pages disallowed by robots.txt.")
    attempted: int = Field(description="Allowed job pages tried, including failed attempts.")
    unavailable: int = Field(description="Job pages that could not be retrieved.")
    unsupported: int = Field(description="Job pages with unsupported or incomplete responses.")
    missing: int = Field(description="Pages without a single usable structured posting.")
    unchecked: int = Field(description="Eligible URLs left unchecked.")
    items: list[SitemapPosting] = Field(max_length=3)


class ListedPlace(Out):
    """A place on a company's list of jobs."""

    name: str = Field(description="As most of its jobs write it.")
    jobs: int
    yours: bool = Field(
        description='Within the distance chosen in First steps, or a match for "Where:" if no city was picked.'
    )
    around: bool = Field(description="A large city. It stands for the towns around it too.")
    chosen: str | None = Field(description="The place in the filters that means this one.")


class PlaceMatch(Out):
    title: str
    location: str
    match: Literal["near", "unclear", "away"]
    lost: bool


class SourcePreviewResult(Out):
    place_matches: list[PlaceMatch] = []
    items: list[Json]
    total: int
    preview_limit: int
    listed: int | None = Field(
        default=None, description="Matching jobs the board lists, when it says."
    )
    on_list: int | None = Field(
        default=None, description="All jobs on a company's list, when it says."
    )
    read: int | None = Field(default=None, description="Jobs of the list read for this answer.")
    whole_list: bool | None = Field(default=None, description="Whether that is the whole list.")
    places: list[ListedPlace] = Field(
        default=[],
        description="Where the jobs read are, whatever places the filters name: at most 60, "
        "yours first, then the most frequent.",
    )
    diagnostics: list[Json] = []


class SourceSchemas(Out):
    items: list[Json]
    terms: list[SiteTerms] = []
    schedule_schema: Json
    run_overrides_schema: Json


# Owner


class Recovery(Out):
    cause: str = Field(
        description="restore: a backup replaced the workspace; restore_interrupted: a "
        "restore stopped before it finished; unclean_stop, marker_missing: the last stop "
        "was not proven clean, and collection continues; marker_mismatch, marker_unsafe: "
        "the database is not the one last stopped cleanly here."
    )
    detected_at: str
    generation: int = Field(
        description="The workspace generation recovery moved to; every earlier token is ended."
    )
    sources: list[str] = Field(description="The sources recovery turned off.")


class Automation(Out):
    paused: bool = Field(description="Every request to a job site waits until resumed.")
    paused_at: str | None = None
    recovery: Recovery | None = Field(
        default=None, description="Recovery until the owner completes it; cause says what it holds."
    )


class AIStartup(BaseModel):
    """Names of components that may start with a run."""

    hooks: list[str]
    servers: list[str]
    plugins: list[str]


class AIPermission(BaseModel):
    account: str | None
    at: str
    current: bool = Field(description="It covers the account that is signed in now.")


class AIProgram(BaseModel):
    """What the owner can see about a local harness."""

    version: str | None
    state: Literal[
        "not_installed",
        "signed_out",
        "signed_in",
        "unsupported_login",
        "timeout",
        "failed",
        "demo",
        "update_required",
    ]
    auth_method: str | None
    account: str | None
    login_version: str | None = Field(
        default=None,
        description="Opaque version of the account and workspace shown when asking permission.",
    )
    account_unanswered: bool = Field(
        description="It is signed in, and did not answer which account that is."
    )
    plan: str | None
    adds_global_instructions: bool
    models: dict[str, str] | None = Field(
        description="Model names and their labels, or null if the harness supplied no list."
    )
    startup: AIStartup | None = Field(
        description="For Antigravity, null means chai could not check. Empty lists mean none found. Other harnesses return null."
    )
    cleanup_warning: bool = Field(
        description="Chai could not confirm that it removed local run history."
    )
    permission: AIPermission | None = Field(
        description="The owner's yes to this harness, or null until they allow it."
    )


class AIPrograms(BaseModel):
    claude: AIProgram
    codex: AIProgram
    antigravity: AIProgram


class AIModels(BaseModel):
    claude: str | None
    codex: str | None
    antigravity: str | None


class AIEfforts(BaseModel):
    claude: Effort | None
    codex: Effort | None
    antigravity: None


class Preparation(Out):
    harness: Harness | None = Field(
        description="The harness that prepares documents, or null until the owner chooses one."
    )
    version: int
    defaults: RunDefaults
    models: AIModels = Field(
        description="Except job checks and Codex web searches. Null uses defaults.models."
    )
    efforts: AIEfforts = Field(
        description="Null uses defaults.effort except for Antigravity, which takes no separate effort."
    )


MatchingWait = Literal[
    "off",
    "providers_closed",
    "recovery_required",
    "automation_paused",
    "account_changed",
    "not_allowed",
    "search_not_described",
    "pending_login",
    "codex_warning",
    "pending_quota",
    "quota_reserved",
    "model_unavailable",
    "cli_missing",
    "failed",
    "daily_limit",
    "nothing_waiting",
    "retry_later",
    "settling",
]


class AskedJob(BaseModel):
    job_id: str
    state: Literal["waiting", "running", "failed"]


class CheckedAgain(BaseModel):
    """The waiting jobs that have an answer from before a change."""

    jobs: int
    now: int = Field(description="How many of them are read now or can be.")
    next_at: str | None = Field(
        description="The others are not read before this time. Null if there are none, or if "
        "that is not known."
    )
    settling: bool = Field(
        description="Whether `next_at` is when the owner has changed nothing that goes for a few "
        "minutes. Each change starts this again."
    )


class ModelRecheck(BaseModel):
    """An offer to check these jobs again with the current model."""

    jobs: int
    later: bool = Field(description="The remaining places today cannot cover the whole queue.")
    version: str = Field(description="Identifies the answers and model shown to the owner.")


class Matching(BaseModel):
    version: int
    before_start: FirstStart | None = None
    enabled: bool
    harness: Harness | None
    daily_limit: int
    daily_more: str | None = None
    defaults: RunDefaults
    models: AIModels = Field(description="For job checks. Null uses defaults.models.")
    efforts: AIEfforts = Field(
        description="Null uses defaults.effort except for Antigravity, which takes no separate effort."
    )
    account: str | None = Field(description="The account allowed to check jobs, or null if none.")
    state: (
        MatchingWait | Literal["judging", "starting", "helper_failed", "helper_busy", "no_runner"]
    ) = Field(
        description="What checking does or waits for. While nobody checks: `starting`, "
        "`helper_failed` (it stopped again and again; `matching_retry` starts it), "
        "`helper_busy` (another chai on this computer uses the CLI) or `no_runner` (this "
        "installation starts no helper: run `chai match`). `quota_reserved` leaves the rest "
        "of the plan to the person: `plan.held_by` names the limit. `settling` waits until the "
        "person has made no change for a few minutes."
    )
    runner: Literal["chai", "command"] | None = Field(
        description="Who asked for jobs in the last 10 minutes: this chai or a `chai match` command."
    )
    checking: bool = Field(description="Whether the CLI is reading a job right now.")
    runs: list[AiRun] = Field(
        description="What the harness works on right now for this chai, job checks last."
    )
    since: str | None
    resume_at: str | None
    waiting: int = Field(
        description="Jobs awaiting an automatic check or recheck, including any in progress. "
        f"Ads over {MAX_AD_AGE_DAYS} days old are excluded. Age counts from publication "
        "or, for undated ads, the day chai first saw them (UTC)."
    )
    again: CheckedAgain
    recheck: ModelRecheck | None
    asked: list[AskedJob] = Field(
        description="The jobs the owner asked to check now, the next one first. A failed one "
        "has changed nothing and stays for a day."
    )
    used_today: int = Field(
        description="Checks that count against daily_limit: those of the last 24 hours."
    )
    progress: CheckProgress
    runner_seen_at: str | None
    plan: PlanLimits | None = Field(
        description="How much of the allowed harness's plan is used, or null while not known."
    )


class MatchingJob(BaseModel):
    id: str
    content_version: int
    title: str
    company: str
    location: str
    open_to: str = Field(description="Countries in the site's field of a remote ad, or empty.")
    pay_field: str = Field(description="The pay in the site's field, or empty.")
    posting: str
    complete: bool
    recheck: bool


class MatchingPaused(BaseModel):
    permission: str | None
    account_digest: str | None = Field(
        description="On check_cli, SHA-256 of permission ID plus account in UTF-8, else null."
    )
    wait: MatchingWait | Literal["check_cli"]
    resume_at: str | None
    harness: Harness | None
    model: str | None
    effort: Effort | None
    remaining_today: int
    person_version: str | None = Field(
        description="With ready: names all that goes of the owner now. If it is not the one of "
        "the job you hold, do not send that job and report it as unsent."
    )


class MatchingInput(BaseModel):
    handout: str = Field(description="Return this ID with the report for this run.")
    wait: None
    resume_at: None
    harness: Harness
    model: str | None
    effort: Effort | None
    remaining_today: int
    person_version: str = Field(description="Names all that goes of the owner with this job.")
    job: MatchingJob
    looking_for: list[str]
    ruled_out: list[str]
    background: str = Field(description="Profile without its name fields, its lines numbered.")
    examples: list[MatchingExample]


class MatchingReported(BaseModel):
    state: ReportState


class PasswordChanged(Out):
    updated: bool
    sign_in_required: bool
    api_tokens_preserved: bool


class Token(Out):
    id: str
    name: str
    kind: str
    scope: str | None = Field(
        default=None, description="An agent token's scope; owner tokens have none."
    )
    expires_at: str
    created_at: str
    token: str | None = Field(default=None, description="The secret, shown only once.")


class TokenRow(Out):
    id: str
    name: str
    kind: str
    scope: str | None = Field(
        default=None, description="An agent token's scope; owner tokens have none."
    )
    expires_at: str
    state: str = Field(
        description="active; expired past expires_at; ended by a restore or recovery of the workspace."
    )
    created_at: str
    last_used_at: str | None = None


class TokenList(Out):
    items: list[TokenRow]
    total: int


class Device(Out):
    id: str
    name: str
    created_at: str
    last_used_at: str = Field(description="The first use of the newest day it was used.")


class DeviceList(Out):
    items: list[Device]
    total: int


class DeviceCode(Out):
    code: str
    expires_in: int = Field(description="Seconds until the code ends. It works once.")
    qr_codes: dict[str, str] = Field(
        description="A picture as a data URI for each url of GET /phone. Scanning it signs in."
    )


class PhoneNetwork(BaseModel):
    """A private network this computer is in now."""

    network: str = Field(description="What to send to open chai in it.")
    address: str
    interface: str | None = Field(
        description="The name of a connection without a router, such as a VPN. Chai knows it only "
        "by the address: another one that gives the computer this address counts as the same."
    )
    confirmed: bool
    url: str | None = Field(description="Where a phone opens chai, while it is open there.")
    problem: str | None = Field(description="Why it is not open in a confirmed network.")


class PhoneStatus(BaseModel):
    on: bool
    problem: str | None = Field(description="Why chai knows no network and is closed.")
    networks: list[PhoneNetwork]


class AwakeStatus(BaseModel):
    on: bool
    problem: str | None = Field(description="Why the computer can fall asleep all the same.")


class KeptBackup(Out):
    name: str
    kind: str = Field(description="scheduled or pre_upgrade.")
    size_bytes: int
    created_at: str


class BackupAttempt(Out):
    outcome: str = Field(description="ok, failed or skipped.")
    attempted_at: str
    error: str | None = None


class BackupSchedule(Out):
    enabled: bool
    keep: int
    interval_hours: int
    last_at: str | None = None
    age_hours: Number | None = None
    ok: bool
    last_attempt: BackupAttempt | None = None


class BackupList(Out):
    items: list[KeptBackup]
    total: int
    schedule: BackupSchedule


class AtLoginStatus(BaseModel):
    on: bool
    message: str | None = None


class UpdateStatus(BaseModel):
    running: str
    updated: bool
    installation: Literal["ready", "preparing", "backup", "restarting", "failed"] | None = None
    daily: bool
    version: int
    checked_at: str | None
    failed: bool
    current: bool
    available: str | None
    notice: bool
    release_url: str | None
    guide_url: str


class CVJob(BaseModel):
    title: str
    company: str
    location: str
    text: str


class CVLineEntry(BaseModel):
    id: str
    title: str
    organization: str
    dates: str


class CVFact(CVLineEntry):
    kind: str
    lines: list[str]


class CVAsk(BaseModel):
    id: str
    title: str
    organization: str
    lines: list[str]
    included: bool


class CVInShort(BaseModel):
    digest: str = Field(description="Names these exact words in an answer.")
    title: str
    organization: str
    text: str = Field(description="What the person wrote under In short, as it would go.")
    agreed: bool = Field(description="The owner let this exact text go for an earlier CV.")
    goes: bool


class LeftOut(BaseModel):
    no_dates: int
    hidden: int
    unchecked: int


class ProfilePhoto(BaseModel):
    cleanup_pending: bool | None = None
    version: int
    png: str | None


class CVPreview(BaseModel):
    has_photo: bool
    with_photo: bool
    look: Look
    digest: str
    language: Language
    job: CVJob
    facts: list[CVFact]
    ask: list[CVAsk]
    in_short: list[CVInShort]
    left_out: LeftOut
    sent: str = Field(description="The exact prompt, including any wish.")
    blocked: (
        Literal[
            "no_ad_text",
            "no_facts",
            "no_selected_heading",
            "browser_missing",
            "unavailable",
            "closed",
            "unsupported_text",
        ]
        | None
    )


class SearchProposalPreview(BaseModel):
    sent: str = Field(description="The exact text the agent would read.")
    digest: str = Field(description="Send it back to start with this text.")
    blocked: Literal["search_not_described", "automation_paused", "unavailable"] | None


class ProposedSearch(BaseModel):
    """A search to add with sources_save, its id as the idempotency key."""

    id: str
    query: str
    place: str = Field(description="The proposed place, or empty for the whole country.")
    country: str = Field(description="The market, as a saved search takes it.")
    remote: bool
    because: str = Field(description="Why, in one line to the person, or empty.")
    saved: bool = Field(description="A source has these words in this place already.")
    paused: bool = Field(description="Every such source is paused, so chai does not search it.")


class SearchProposal(BaseModel):
    id: str
    state: Literal["running", "ready", "failed", "stopped", "closed"]
    provider: Harness
    started_at: str
    ended_at: str | None
    code: (
        Literal[
            "account_changed",
            "automation_paused",
            "changed",
            "codex_warning",
            "login_check_failed",
            "model_unavailable",
            "no_searches",
            "not_installed",
            "pending_quota",
            "permission",
            "restarted",
            "signed_out",
            "timeout",
            "unavailable",
            "unusable_answer",
            "update_required",
        ]
        | None
    ) = Field(description="Why a run failed or stopped by itself.")
    reset: str | None = Field(
        description="When the plan limit ends, in the words of the harness: 3:45pm."
    )
    searches: list[ProposedSearch] = Field(
        description="Undecided searches, kept through a later run until it answers."
    )
    outdated: bool = Field(
        description="What they look for or their profile changed since these searches were proposed."
    )


class CVToSend(BaseModel):
    quote: str = Field(description="What the ad wants sent or done, in its own words.")
    kind: Literal["letter", "attachment", "reference", "format", "language", "other"]


class ChatMark(BaseModel):
    start: int
    end: int
    text: str
    reason: Literal["nowhere", "unsaid"]
    why: str = ""


class CVSection(BaseModel):
    """The localized heading and the draft entries it covers."""

    heading: str
    entries: list[str]
    lines: dict[str, list[str]] | None = None


class CVRun(BaseModel):
    id: str
    application_id: str
    state: Literal["running", "review", "used", "thrown_away", "stopped", "failed"]
    step: Literal["checking", "choosing", "making_pdf"] | None
    provider: Harness
    uses_ai: bool
    reopened: bool = False
    changed: bool = Field(description="The person changed the draft.")
    language: Language
    started_at: str
    ended_at: str | None
    code: str | None
    reset: str | None = Field(
        description="When the plan limit ends, in the words of the harness: 3:45pm."
    )
    document_id: str | None
    waiting: CVRun | None = Field(
        description="The run before whose CV still waits to be used or thrown away. No start is "
        "taken until then."
    )
    ad_changed: bool = Field(
        description="The title, company, location or text differs from the ad this run used."
    )
    job_content_version: int = Field(
        description="The job's content_version when ad_changed was checked."
    )
    can_make_pdf: bool
    page: FreshPage | None = None
    draft_version: int | None = None
    cited: dict[str, str] | None = None
    entry_headings: dict[str, str] | None = None
    group_headings: dict[str, str] | None = None
    under_jobs: list[str] | None = None
    sections: list[CVSection] | None = None
    competencies_heading: str | None = None
    skills_heading: str | None = None
    to_send: list[CVToSend] = Field(
        description="A proposal only: nothing of it is among the requirements by itself."
    )


class ChatPreview(BaseModel):
    message: str | None = Field(description="What helps if code says that nothing can go now.")
    search: bool
    search_text: str
    search_model: str
    search_effort: Effort | None
    notice: str | None
    account: str | dict[str, str | None] | None
    code: str | None
    model: str
    effort: Effort | None
    digest: str
    sent: str
    as_sent: str
    second_look: str | None = Field(
        description="An answer for the form is read a second time. This shows what goes with the draft."
    )
    continues: bool = Field(
        description="The harness has the earlier part of this talk, so only what is new goes."
    )
    ad_cut: bool
    allowed: bool = Field(description="The owner allowed this harness with this account.")


class ChatPart(BaseModel):
    kind: Literal["talk", "draft"]
    text: str
    complete: bool
    checking: bool = False
    looked: bool = False
    checked_by: Harness | None = None
    look_reason: str | None = None
    marks: list[ChatMark] | None = None
    length: int | None = None
    over: int | None = None


class ChatMessage(BaseModel):
    search_state: Literal["searching", "found", "empty", "failed", "off", "busy"] | None = None
    sources: list[str] = Field(default_factory=list)
    id: str
    application_id: str
    number: int
    by: Literal["person", "chai"]
    delivered: bool | None = Field(
        description="True after the harness received the message, false after refusal before release, null when unknown or for a reply."
    )
    text: str | None = None
    as_sent: str | None
    parts: list[ChatPart]
    created_at: str
    state: Literal["writing", "complete", "stopped", "failed"]
    provider: Harness
    model: str
    question_id: str | None
    code: str | None
    message: str | None = None


class ChatStarted(BaseModel):
    message_id: str
    version: int


class KeptDraft(BaseModel):
    message_id: str
    part: int


class Conversation(BaseModel):
    search: bool
    version: int
    read_only: bool
    messages: list[ChatMessage]
    new_talk: int | None = Field(
        description="The number of the message that began the harness's talk, if others stand above."
    )
    kept: dict[str, KeptDraft]
