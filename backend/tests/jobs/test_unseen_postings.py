"""The postings the reading rules are never tuned to (``corpus/unseen/README.md``): their
labels are valid, and a report counts what the rules make of them without failing on a miss.
"""

import json
from collections import Counter
from typing import Annotated, Literal, get_args

import pytest
from pydantic import Field, TypeAdapter

from corpus_fixtures import (
    SHIPPED,
    UNSEEN,
    Criteria,
    Hours,
    Level,
    PayScheme,
    Period,
    Qualification,
    Shifts,
    Strict,
    job_input,
    postings,
)
from jobs.test_corpus import check_expectation, fact_needs, holds, plan_needs

PLANS = TypeAdapter(dict[str, Criteria]).validate_json(
    (UNSEEN / "plans.json").read_text(encoding="utf-8")
)
POSTINGS = [posting for plan in PLANS for posting in postings(plan, UNSEEN)]


class Named(Strict):
    """A place by its folded name: lower case, without accents or hyphens."""

    name: str = Field(pattern=r"^[a-z][a-z ]*$")


class Stated(Strict):
    """A language with the level a posting names, or null."""

    code: str = Field(pattern=r"^[a-z]{2}$")
    level: Level | None


class PayRange(Strict):
    """A stated pay range; an end the posting leaves open is null."""

    min: float | None
    max: float | None
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    period: Period


class Grade(Strict):
    """A pay grade of a public scheme."""

    scheme: PayScheme
    group: str


def listed(model, criterion):
    """The values a list ``criterion`` of ``model`` accepts."""
    return get_args(model.model_fields[criterion].annotation)[0]


def derived(plan, expect):
    """The outcome and review reason that follow from a label's failed and unknown criteria.

    Shifts, pay, languages and seniority are optional unless the ``plan`` weighs them as
    required, every other criterion is required unless it weighs it as optional.
    """
    optional = {"shifts", "min_salary", "languages", "seniority"}
    for name, weight in plan.weights.items():
        if weight.required is not None:
            (optional.discard if weight.required else optional.add)(name)
    unknown = set(expect.unknown or [])
    assert unknown.isdisjoint(expect.failed)
    asked = plan.model_fields_set - {"weights", "exclusions", "pay_grades"}
    if plan.pay_grades:
        asked.add("min_salary")
    if set(expect.failed) - optional:
        return "blocked", None
    if required := unknown - optional:
        excluded = all(name.startswith("exclude_") for name in required)
        return "review", "exclusion_unknown" if excluded else "required_unknown"
    if asked <= unknown | set(expect.failed):
        return "review", "nothing_met"
    return "recommended", None


COUNTRY = Annotated[str, Field(pattern=r"^[A-Z]{2}$")]
# The value a label of each fact may state.
VALUES = {
    "agency": Literal[True],
    "contract": listed(Criteria, "contract"),
    "country": COUNTRY,
    "employment": listed(Criteria, "employment"),
    "language": Stated,
    "pay_grade": Grade,
    "place": Named,
    "qualification": Qualification,
    "remote_countries": list[COUNTRY] | Literal["unknown"],
    "salary": PayRange,
    "seniority": listed(Criteria, "seniority"),
    "shift": listed(Shifts, "ruled_out"),
    "status": listed(Criteria, "status"),
    "weekly_hours": Hours,
    "work_mode": listed(Criteria, "work_modes"),
    "years_min": int,
}


def test_every_posting_belongs_to_a_plan_and_is_numbered_by_its_file():
    """Every posting file sits under its plan and carries that plan and its file's number."""
    files = sorted(path.relative_to(UNSEEN).parts for path in UNSEEN.rglob("postings/*/*.json"))
    assert {plan for _, plan, _ in files} == set(PLANS)
    assert sorted((posting.persona, posting.id) for posting in POSTINGS) == [
        (plan, f"{plan}-{name.partition('-')[0]}") for _, plan, name in files
    ]


@pytest.mark.parametrize("posting", POSTINGS, ids=lambda posting: posting.id)
def test_a_label_is_valid(posting):
    """Each fact has a value the format knows and is labeled once, not also negated, and the
    expectation follows the plan, its own failed and unknown criteria and each stage's rules."""
    plan = PLANS[posting.persona]
    expect = posting.expect
    stated = []
    for fact in expect.evidence:
        TypeAdapter(VALUES[fact.fact]).validate_python(fact.value, strict=True)
        if fact.fact in {"salary", "weekly_hours"}:
            low, high = fact.value.get("min"), fact.value.get("max")
            assert None in (low, high) or low <= high, fact
        stated.append((fact.fact, fact.value["code"] if fact.fact == "language" else fact.value))
    assert all(stated.count(item) == 1 for item in stated)
    check_expectation(posting, plan)
    assert (expect.outcome, expect.review_reason) == derived(plan, expect)
    assert not expect.auto_prepare and expect.cv is None
    assert plan_needs(plan) | {fact_needs(fact) for fact in expect.evidence} <= set(posting.needs)


def test_report(workspace, capsys):
    """Print how many labeled facts the readers find, miss or cannot read yet, and how many they
    read wrongly."""
    facts = Counter()
    for posting in POSTINGS:
        job = workspace.get_job(workspace.ingest_job(job_input(posting))["id"])
        found = job["signals"]["evidence"]
        labels = posting.expect.evidence
        for want in labels:
            if any(holds(item, want) for item in found):
                facts["found"] += 1
            else:
                facts["missing" if fact_needs(want) in SHIPPED else "deferred"] += 1
        facts["wrong"] += len(
            {
                json.dumps([item["fact"], item["value"], item["negated"]], sort_keys=True)
                for item in found
                if item["fact"] in VALUES.keys() - {"place"}
                and not any(holds(item, want) for want in labels)
            }
        )
    with capsys.disabled():
        print(f"\n{len(POSTINGS)} unseen postings\nfacts: {dict(facts)}")
