"""The invented persona corpus: its records hold together, its CVs are the committed
renders with a text layer, it holds no real contact data, and chai reads the facts each
posting states once the capability it needs has shipped.
"""

import hashlib
import json
import re

import pytest

from chai.desk.documents.pdf import pdf_text
from corpus.build import inputs_digest, printed_dates
from corpus_fixtures import (
    CORPUS,
    CRITERIA_NEEDS,
    FACT_NEEDS,
    SCANNED,
    SHIPPED,
    SIDEBAR,
    Criteria,
    job_input,
    personas,
    postings,
    summaries,
)

PERSONAS = list(personas())
POSTINGS = [posting for persona_id in PERSONAS for posting in postings(persona_id)]
# The employment values the first criteria know; any other needs criteria.employment_types.
EMPLOYMENT = {"full_time", "part_time", "working_student", "internship", "freelance"}


def fold(text):
    """``text`` casefolded with its whitespace runs as single spaces."""
    return " ".join(text.split()).casefold()


def cv_text(persona_id):
    """The folded text layer of a persona's committed CV."""
    text = pdf_text((CORPUS / "personas" / persona_id / "cv.pdf").read_bytes())
    assert text, f"the {persona_id} CV has no text layer"
    return fold(text)


def needed(needs):
    """Skip the calling test unless every capability in ``needs`` has shipped."""
    missing = set(needs) - SHIPPED
    if missing:
        pytest.skip(f"needs {', '.join(sorted(missing))}")


def fact_needs(fact):
    """The capability that reads an expected evidence ``fact`` from a posting."""
    if fact.needs:
        return fact.needs
    if fact.fact == "employment" and fact.value not in EMPLOYMENT:
        return "criteria.employment_types"
    return FACT_NEEDS.get(fact.fact, "matching")


def plan_needs(plan):
    """The capabilities that hold a job against the criteria a ``plan`` sets."""
    uses = {CRITERIA_NEEDS[name] for name in plan.model_fields_set}
    if any(place.radius_km for place in plan.places):
        uses.add("criteria.geo")
    if set(plan.employment) - EMPLOYMENT:
        uses.add("criteria.employment_types")
    if plan.exclusions and plan.exclusions.agencies:
        uses.add("matching.closed_exclusions")
    return uses


def holds(item, want):
    """Whether an evidence ``item`` states the expected fact ``want``."""
    return (
        item["fact"] == want.fact
        and item["negated"] == want.negated
        and (
            isinstance(item["value"], dict) and want.value.items() <= item["value"].items()
            if isinstance(want.value, dict)
            else item["value"] == want.value
        )
    )


def check_expectation(posting, plan):
    """Assert that a posting's expectations name only criteria its ``plan`` sets and agree
    with the review and signal rules and its source."""
    expect = posting.expect
    for name in [*expect.failed, *(expect.unknown or [])]:
        if name.startswith("exclude_"):
            assert "exclusions" in plan.model_fields_set, name
        else:
            assert name in plan.model_fields_set or (name == "min_salary" and plan.pay_grades), name
    assert (expect.review_reason is not None) == (expect.outcome == "review")
    assert (expect.unknown is None) == (expect.outcome == "blocked")
    assert expect.outcome != "blocked" or expect.failed
    assert expect.signal == (
        expect.outcome == "recommended" or expect.review_reason == "exclusion_unknown"
    )
    if posting.source.complete:
        assert (len(posting.posting) < 400) == posting.source.short
    if posting.source.short:
        assert posting.source.complete and expect.review_reason == "exclusion_unknown"


def test_every_criterion_names_the_capability_it_needs():
    """Every criterion a plan can set maps to the capability that matches it."""
    assert set(CRITERIA_NEEDS) == set(Criteria.model_fields)


@pytest.mark.parametrize("persona_id", PERSONAS)
def test_a_persona_refers_only_to_its_own_entries(persona_id):
    """A persona's keys are unique and its expectations, visibility and wording name only
    its own entries and printed data."""
    persona = personas()[persona_id]
    entries = [entry.key for entry in persona.entries]
    highlights = [item.key for entry in persona.entries for item in entry.highlights]
    expect = persona.expect.import_
    assert persona.id == persona_id
    assert len(set(entries + highlights)) == len(entries) + len(highlights)
    assert expect.entries == len(entries)
    assert set(expect.undated) <= set(entries)
    assert set(expect.never_imported) <= set(persona.printed_only)
    assert set(persona.visibility) <= set(entries)
    assert persona.language not in persona.wording
    for wording in persona.wording.values():
        assert set(wording) <= set(entries + highlights)


@pytest.mark.parametrize("persona_id", PERSONAS)
def test_reference_numbers_stand_in_the_facts_and_inventions_do_not(persona_id):
    """Every number of a reference summary stands in the persona's entries or printed data,
    and every invented claim stands in its invention and nowhere in the persona."""
    persona = personas()[persona_id]
    whole = (CORPUS / "personas" / persona_id / "persona.json").read_text(encoding="utf-8")
    stated = " ".join(
        [*persona.printed_only.values()]
        + [entry.model_dump_json(exclude={"key", "highlights"}) for entry in persona.entries]
        + [item.text for entry in persona.entries for item in entry.highlights]
    )
    found = summaries(persona_id)
    for summary in found.references + found.inventions:
        assert summary.language == persona.language or summary.language in persona.wording
    for reference in found.references:
        for number in re.findall(r"\d+", reference.text):
            assert re.search(rf"(?<!\d){number}(?!\d)", stated), (reference.text, number)
    for invention in found.inventions:
        for term in invention.invented:
            assert fold(term) in fold(invention.text)
            assert fold(term) not in fold(whole), term


@pytest.mark.parametrize("persona_id", PERSONAS)
def test_a_persona_postings_are_numbered_from_their_files(persona_id):
    """A persona's postings are numbered by their file names and all belong to that persona."""
    files = sorted((CORPUS / "postings" / persona_id).glob("*.json"))
    numbers = [path.name.partition("-")[0] for path in files]
    assert [posting.id for posting in postings(persona_id)] == [
        f"{persona_id}-{number}" for number in numbers
    ]
    assert {posting.persona for posting in postings(persona_id)} == {persona_id}


@pytest.mark.parametrize("posting", POSTINGS, ids=lambda posting: posting.id)
def test_a_posting_needs_what_its_plan_and_expected_facts_use(posting):
    """A posting needs every capability its persona's criteria and its expected facts use."""
    plan = personas()[posting.persona].criteria
    uses = plan_needs(plan) | {fact_needs(fact) for fact in posting.expect.evidence}
    assert uses <= set(posting.needs)


@pytest.mark.parametrize("posting", POSTINGS, ids=lambda posting: posting.id)
def test_a_posting_expectation_follows_the_rules_of_each_stage(posting):
    """A posting's expectations agree with its persona's plan, the review, signal and CV
    rules, and its source: a complete posting is long enough to rule out what it is silent
    on unless it is marked short."""
    persona = personas()[posting.persona]
    expect = posting.expect
    check_expectation(posting, persona.criteria)
    worded = posting.language == persona.language or posting.language in persona.wording
    assert expect.auto_prepare == (expect.signal and worded)
    assert (expect.cv is not None) == expect.auto_prepare
    if expect.cv:
        entries = {entry.key for entry in persona.entries}
        assert expect.cv.language == posting.language
        assert set(expect.cv.excludes) == set(persona.visibility)
        assert set(expect.cv.includes) <= entries - set(expect.cv.excludes)


def test_the_manifest_pins_every_committed_pdf():
    """The manifest pins every committed PDF by its bytes and by the page and print script it
    was printed from, and each PDF stays under 100 kB."""
    manifest = json.loads((CORPUS / "manifest.json").read_text(encoding="utf-8"))
    committed = {path.relative_to(CORPUS).as_posix() for path in CORPUS.rglob("*.pdf")}
    expected = {f"personas/{key}/cv.pdf" for key in personas()} | {"negatives/scan.pdf"}
    assert committed == expected == set(manifest["files"])
    for name, pinned in manifest["files"].items():
        data = (CORPUS / name).read_bytes()
        source = SCANNED if name.startswith("negatives/") else name.split("/")[1]
        assert len(data) < 100_000, name
        assert hashlib.sha256(data).hexdigest() == pinned["sha256"], name
        assert inputs_digest(name, source) == pinned["inputs"], f"{name} is stale: run build.py"


@pytest.mark.parametrize("persona_id", PERSONAS)
def test_a_cv_text_layer_holds_the_persona_facts(persona_id):
    """A CV's text layer holds the persona's contact and printed-only data, each entry's
    title, organization, place, dates and skills."""
    persona = personas()[persona_id]
    text = cv_text(persona_id)
    profile = persona.profile
    printed = [profile.name, profile.email, profile.phone, *persona.printed_only.values()]
    for entry in persona.entries:
        printed += [entry.title, entry.organization, entry.location, *entry.skills]
        printed += [printed_dates(entry, persona)]
    for fact in filter(None, printed):
        assert fold(fact) in text, fact


@pytest.mark.parametrize("layout, interleaved", [("interleaved", True), ("two-column", False)])
def test_a_two_column_cv_reads_in_rows_only_when_its_layout_is_interleaved(layout, interleaved):
    """pypdf reads an interleaved CV's two columns row by row and a two-column CV's one
    column after the other."""
    checked = [persona for persona in personas().values() if persona.layout == layout]
    assert checked, f"no persona uses the {layout} layout"
    for persona in checked:
        text = cv_text(persona.id)
        side = [text.index(fold(e.title)) for e in persona.entries if e.kind in SIDEBAR]
        main = [text.index(fold(e.title)) for e in persona.entries if e.kind not in SIDEBAR]
        assert (min(side) < max(main) and min(main) < max(side)) == interleaved, persona.id


def test_the_scan_has_no_text_layer():
    """Reading a scan returns no text."""
    assert pdf_text((CORPUS / "negatives" / "scan.pdf").read_bytes()) is None


def test_the_corpus_holds_no_real_contact_data():
    """Every email address, web address and domain in the corpus is an example.org, .com or
    .net one, and every phone number is in the +49 000 range."""
    texts = [
        path.read_text(encoding="utf-8")
        for path in CORPUS.rglob("*")
        if path.suffix in {".json", ".txt", ".html"}
    ]
    texts += [
        path.read_text(encoding="utf-8") for path in (CORPUS.parents[1] / "measure").glob("*.json")
    ]
    texts += [pdf_text(path.read_bytes()) or "" for path in CORPUS.rglob("*.pdf")]
    for text in texts:
        hosts = re.findall(r"[\w.+-]+@([\w-]+(?:\.[\w-]+)+)", text)
        hosts += re.findall(r"(?:https?://|www\.)([^\s/\"'<>)]+)", text)
        hosts += re.findall(
            r"(?i)(?<![\w.-])(?:[a-z0-9-]+\.)+(?:de|at|ch|eu|com|org|net|io|info|jobs)(?![\w-])",
            text,
        )
        for host in hosts:
            assert re.fullmatch(r"(?i)(?:[\w-]+\.)*example\.(?:org|com|net)", host), host
        phones = re.findall(r"\+\s*\d[\d\s/().-]{5,}", text)
        phones += re.findall(r"(?i)(?:telefon|tel\.|phone|mobil)[:\s]*([+\d][\d\s/().-]{5,})", text)
        for phone in phones:
            assert phone.startswith("+49 000 "), phone
        national = re.findall(r"(?<![\w+])(?<!\+49 )0\d{2,4}(?:[ /-]?\d{2,}){2,}(?!\w)", text)
        assert not national, national


@pytest.mark.parametrize(
    "posting", [posting for posting in POSTINGS if posting.expect.evidence], ids=lambda p: p.id
)
def test_places_in_the_posting_address(workspace, posting):
    """Only geography is read from the location of an unchecked ad."""
    job = workspace.ingest_job(job_input(posting))
    found = workspace.get_job(job["id"])["signals"]["evidence"]
    for want in posting.expect.evidence:
        if want.fact in {"place", "country"}:
            assert any(holds(item, want) for item in found), want
