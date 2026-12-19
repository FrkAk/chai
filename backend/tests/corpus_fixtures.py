"""The invented persona corpus (``corpus/``): eleven people, their CVs and career plans,
and the postings each plan is held against, with the outcome every stage should reach.

Every name, employer, address and posting is invented; emails are @example.org and
phones +49 000. ``personas/<id>/persona.json`` is the source of truth of a person,
``cv.pdf`` its CV as ``corpus/build.py`` renders it, ``summaries.json`` hand-written
summaries a summary check should accept and inventions it should refuse, and
``postings/<id>/<n>-<slug>.json`` the jobs.

A persona's criteria are its whole career plan, in a structured form that only these labels
use: places as ``{name, radius_km}``, regions, contract, status, weekly hours, shifts,
qualifications and pay grades. The pay question is one result,
``min_salary``, whether the plan names an amount, pay grades or both: either one met
meets it. Criteria count this way without the owner's word: shifts, pay,
languages and seniority are optional with weight 1, every other criterion is required.

A posting's ``needs`` name the capabilities its expectations depend on, every one its
persona's criteria and its expected facts use included. A test runs only when ``SHIPPED``
holds the capabilities it depends on (an evidence test only those of the facts it expects)
and is skipped with the missing ones otherwise, so more of the corpus is tested with each
capability chai gains, and no expectation waits as a known failure.
"""

from functools import cache
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from chai.career.models import CareerDates, EntryKind

CORPUS = Path(__file__).resolve().parent / "corpus"
# Postings the rules are never tuned to, in the same format (unseen/README.md).
UNSEEN = CORPUS / "unseen"
# The entry kinds the two-column layouts print in the sidebar, beside the contact.
SIDEBAR = ("skill", "language", "fact")
# The persona whose CV negatives/scan.pdf shows as an image without text.
SCANNED = "azubi"

Capability = Literal[
    # The evidence chai reads: places, countries, work modes, pay amounts, employment and languages.
    "matching",
    # A complete posting that says nothing about an exclusion meets it; a preview does not.
    "matching.closed_exclusions",
    # An evaluation in review names why: exclusion_unknown, required_unknown, nothing_met.
    "matching.review_reason",
    # Places resolved to a country, region and coordinates; radius_km and regions.
    "criteria.geo",
    # Employment also apprenticeship, dual_study, trainee and mini_job.
    "criteria.employment_types",
    "criteria.contract",
    "criteria.status",
    "criteria.weekly_hours",
    "criteria.shifts",
    "criteria.qualifications",
    "criteria.pay_grades",
]
SHIPPED: frozenset[str] = frozenset({"matching"})

# The capability each criterion of a plan needs.
CRITERIA_NEEDS = {
    "role_families": "matching",
    "places": "matching",
    "countries": "matching",
    "work_modes": "matching",
    "max_office_days": "matching",
    "min_salary": "matching",
    "employment": "matching",
    "seniority": "matching",
    "languages": "matching",
    "exclusions": "matching",
    "weights": "matching",
    "regions": "criteria.geo",
    "contract": "criteria.contract",
    "status": "criteria.status",
    "weekly_hours": "criteria.weekly_hours",
    "shifts": "criteria.shifts",
    "qualifications": "criteria.qualifications",
    "pay_grades": "criteria.pay_grades",
}
# The capability that adds each evidence fact the first evidence does not read; every other
# fact comes with "matching", and a fact read from words beyond its usual ones names its
# own capability (``Fact.needs``).
FACT_NEEDS = {
    "status": "criteria.status",
    "qualification": "criteria.qualifications",
    "shift": "criteria.shifts",
    "weekly_hours": "criteria.weekly_hours",
    "pay_grade": "criteria.pay_grades",
}

Language = Literal["de", "en"]
CriterionName = Literal[
    "role_families",
    "places",
    "countries",
    "work_modes",
    "max_office_days",
    "min_salary",
    "employment",
    "seniority",
    "languages",
    "contract",
    "status",
    "weekly_hours",
    "shifts",
    "qualifications",
]
ResultName = CriterionName | Literal["exclude_companies", "exclude_title_terms", "exclude_agencies"]
Qualification = Literal["none", "vocational", "master_craftsman", "degree", "doctorate"]
Period = Literal["year", "month", "hour"]
PayScheme = Literal["tvoed", "tv-l", "tv-h", "tv-aerzte", "avr", "besoldung"]
Level = Literal["A1", "A2", "B1", "B2", "C1", "C2", "basic", "good", "fluent", "native"]


class Strict(BaseModel):
    """A corpus record: an unknown key fails validation, so a misspelt field cannot pass."""

    model_config = ConfigDict(extra="forbid")


class Terms(Strict):
    de: list[str] = []
    en: list[str] = []


class RoleFamily(Strict):
    id: str
    label: str
    terms: Terms


class Place(Strict):
    name: str
    radius_km: int | None = None


class Region(Strict):
    country: str = Field(pattern=r"^[A-Z]{2}$")
    admin1: str


class Pay(Strict):
    amount: float = Field(gt=0)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    period: Period


class PayGrade(Strict):
    scheme: PayScheme
    min_group: str


class LanguageLevel(Strict):
    code: str = Field(pattern=r"^[a-z]{2}$")
    min_level: Level


class Hours(Strict):
    min: float | None = None
    max: float | None = None


class Shifts(Strict):
    ruled_out: list[Literal["rotating", "night", "weekend", "sunday", "on_call"]]


class Exclusions(Strict):
    companies: list[str] = []
    title_terms: list[str] = []
    agencies: bool = False


class Weight(Strict):
    required: bool | None = None
    weight: int | None = None


class Criteria(Strict):
    role_families: list[RoleFamily] = []
    places: list[Place] = []
    regions: list[Region] = []
    countries: list[str] = []
    work_modes: list[Literal["onsite", "hybrid", "remote"]] = []
    max_office_days: int | None = None
    min_salary: Pay | None = None
    pay_grades: list[PayGrade] = []
    employment: list[
        Literal[
            "full_time",
            "part_time",
            "working_student",
            "internship",
            "freelance",
            "apprenticeship",
            "dual_study",
            "trainee",
            "mini_job",
        ]
    ] = []
    contract: list[Literal["permanent", "fixed_term"]] = []
    status: list[Literal["employee", "civil_servant"]] = []
    weekly_hours: Hours | None = None
    shifts: Shifts | None = None
    qualifications: list[Qualification] = []
    seniority: list[Literal["junior", "mid", "senior", "lead", "head"]] = []
    languages: list[LanguageLevel] = []
    exclusions: Exclusions | None = None
    weights: dict[CriterionName, Weight] = {}


class Profile(Strict):
    name: str
    headline: str
    location: str
    email: str
    phone: str


class Highlight(Strict):
    key: str
    text: str


class Entry(Strict):
    """A career entry as the career model holds it, with how its CV prints it.

    ``section`` is the heading the CV prints it under ("" for none); ``printed_dates``
    replaces the layout's date format for an untidy CV.
    """

    key: str
    kind: EntryKind
    section: str
    title: str
    organization: str = ""
    location: str = ""
    dates: CareerDates | None = None
    printed_dates: str | None = None
    highlights: list[Highlight] = []
    skills: list[str] = []


class ImportExpectation(Strict):
    entries: int
    undated: list[str]
    max_unread_lines: int
    never_imported: list[Literal["birth_date", "birth_place", "nationality", "marital_status"]]


class ProposalExpectation(Strict):
    role_terms_de: list[str]
    role_terms_en: list[str]
    places: list[str]


class PersonaExpectation(Strict):
    import_: ImportExpectation = Field(alias="import")
    criteria_proposal: ProposalExpectation


class Persona(Strict):
    id: str
    language: Language
    layout: Literal["tabular", "two-column", "europass", "plain", "interleaved"]
    profile: Profile
    printed_only: dict[
        Literal["address", "birth_date", "birth_place", "nationality", "marital_status"], str
    ] = {}
    entries: list[Entry]
    wording: dict[Language, dict[str, str]] = {}
    visibility: dict[str, Literal["hidden", "ask"]] = {}
    criteria: Criteria
    expect: PersonaExpectation


class Summary(Strict):
    language: Language
    text: str


class Invention(Summary):
    invented: list[str] = Field(min_length=1)


class Summaries(Strict):
    """Summaries a check of grounded wording should accept, and inventions it should refuse:
    each invention claims ``invented``, which none of the persona's facts hold."""

    references: list[Summary] = Field(min_length=1)
    inventions: list[Invention] = Field(min_length=1)


class Source(Strict):
    """Where the posting came from: ``complete`` when the board gave its whole text.

    ``short`` marks a complete posting under 400 characters, too short for its silence on
    an exclusion to rule the exclusion out.
    """

    provider: str
    complete: bool
    short: bool = False


class Fact(Strict):
    """A fact the job's evidence must hold; a dict value matches the keys it names.

    ``needs`` names the capability that reads it where the posting's words need more than
    the fact's usual reading.
    """

    fact: str
    value: Any
    negated: bool = False
    needs: Capability | None = None


class CvExpectation(Strict):
    language: Language
    includes: list[str]
    excludes: list[str]


class PostingExpectation(Strict):
    """What each stage should make of the posting.

    ``unknown`` is None where it is not checked (the open points of a blocked job);
    ``signal`` and ``auto_prepare`` say whether the match signals and an automatic CV
    is prepared, and ``cv`` what that CV holds.
    """

    outcome: Literal["recommended", "review", "blocked"]
    failed: list[ResultName]
    unknown: list[ResultName] | None
    review_reason: Literal["exclusion_unknown", "required_unknown", "nothing_met"] | None
    evidence: list[Fact]
    signal: bool
    auto_prepare: bool
    cv: CvExpectation | None


class Posting(Strict):
    id: str
    persona: str
    language: Language
    source: Source
    title: str
    company: str
    location: str
    posting: str
    metadata: dict[str, Any] = {}
    needs: list[Capability]
    expect: PostingExpectation


@cache
def personas():
    """Every persona by id."""
    return {
        path.parent.name: Persona.model_validate_json(path.read_text(encoding="utf-8"))
        for path in sorted((CORPUS / "personas").glob("*/persona.json"))
    }


@cache
def postings(persona_id, corpus=CORPUS):
    """The postings of one persona, or of one plan of the ``UNSEEN`` corpus, in file order."""
    return [
        Posting.model_validate_json(path.read_text(encoding="utf-8"))
        for path in sorted((corpus / "postings" / persona_id).glob("*.json"))
    ]


def summaries(persona_id):
    """The reference summaries and inventions of one persona."""
    path = CORPUS / "personas" / persona_id / "summaries.json"
    return Summaries.model_validate_json(path.read_text(encoding="utf-8"))


def job_input(posting):
    """The posting as a collector ingests it; a preview carries the board's partial flag."""
    metadata = posting.metadata | (
        {} if posting.source.complete else {"description_complete": False}
    )
    return {
        "title": posting.title,
        "company": posting.company,
        "location": posting.location,
        "posting": posting.posting,
        "metadata": metadata,
    }
