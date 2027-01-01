"""A written CV and its saved page."""

import json

import pytest
from pydantic import ValidationError

from chai.common import encode
from chai.desk import fresh
from chai.desk.proposal import FreshProposal, stored
from desk.test_choosing import agree
from preparation_fixtures import facts

JOB = {
    "title": "Engineer",
    "company": "Example Rail",
    "location": "Bremen",
    "text": "Send a sample and a letter.",
}


def answer():
    """Two lines about the same work do not share an edit target."""
    line = {
        "text": "Built an API and moved three systems to PostgreSQL.",
        "facts": ["2.1", "2.2"],
        "why": "They need an API for the migration.",
    }
    return {
        "headline": {"text": "Coordinator", "facts": ["2", "2.0", "S2"]},
        "summary": {"text": "Backend engineer.\nWorks in Go.", "facts": ["2", "2.0", "S2"]},
        "competencies": [
            {"text": "API design", "facts": ["2.1"]},
            {"text": "Event streams", "facts": ["2.2", "S5"]},
        ],
        "jobs": [{"entry": "2", "lines": [line, line.copy()]}],
        "projects": [
            {
                "entry": "3",
                "lines": [{"text": "Checked timetables.", "facts": ["3.1"], "why": "Rail data."}],
            }
        ],
        "skills": ["L", "S2", "S1"],
        "education": ["6", "5"],
        "questions": ["Which customers used it?", "Did you train them?", "How often?"],
        "left_out": [
            {"what": "S3, S4", "why": "Covered in the job."},
            {"what": "1.1", "why": "No payments here."},
        ],
        "to_send": [
            {"quote": "a sample", "kind": "attachment"},
            {"quote": "a letter", "kind": "letter"},
        ],
    }


def test_only_the_supplied_answer_form_can_create_a_page():
    """The harness cannot assign ids, supply an edit or declare its own sources."""
    assert agree(fresh.SCHEMA, fresh.Answer)
    for extra in ({"id": "h2"}, {"words": "Edited."}, {"sources": {"1": ["e1"]}}):
        data = answer()
        data["jobs"][0]["lines"][0].update(extra)
        with pytest.raises(ValidationError):
            fresh.from_answer(facts("en"), JOB, data)


def test_a_page_keeps_its_order_and_line_ids_through_an_edit_and_a_move():
    """No entry, skill or fact is added to the page during editing."""
    frozen = facts("en")
    frozen.entries[1].in_short = "I designed the API."
    data = answer()
    draft = fresh.from_answer(frozen, JOB, data)
    saved = stored(draft.model_dump_json())
    assert isinstance(saved, FreshProposal) and saved == draft
    page = saved.page
    assert page.summary.text == data["summary"]["text"]
    assert page.summary.facts == ["2", "2.0", "S2"]
    assert page.sources["2"] == page.sources["2.0"] == ["e1"]
    assert [page.sources[number] for number in page.skills] == [["s6"], ["s1"], ["s0"]]
    assert [page.sources[number] for number in page.education] == [["e6"], ["e4"]]
    assert page.sources["S3"] == ["s2"] and page.sources["S4"] == ["s3"]
    assert [item.model_dump() for item in page.left_out] == data["left_out"]
    assert page.questions == data["questions"]
    assert [item.model_dump() for item in saved.to_send] == data["to_send"]
    assert len(page.jobs) == 1 and page.jobs[0].entry == "2"
    first, second = page.jobs[0].lines
    assert first.facts == ["2.1", "2.2"] and first.why == data["jobs"][0]["lines"][0]["why"]
    assert [page.sources[number] for number in first.facts] == [["h1"], ["h2"]]
    lines = [page.summary, *page.competencies, first, second, *page.projects[0].lines]
    ids = {line.id for line in lines}
    assert len(ids) == len(lines) and ids.isdisjoint(
        key for keys in page.sources.values() for key in keys
    )
    first.words = "I built the API."
    page.jobs[0].lines.reverse()
    page.competencies.reverse()
    again = stored(saved.model_dump_json())
    assert again.page == page
    assert again.page.jobs[0].lines[1].id == first.id
    assert again.page.jobs[0].lines[1].text == second.words != first.words
    assert draft.page.jobs[0].lines[0].words == first.text


def test_an_unsent_number_never_becomes_a_fact_or_replaces_the_line():
    """Drop only the absent references, leaving the known fact and written words intact."""
    data = answer()
    numbers = ["h1", "1.0", "6.1", "9", "2.1"]
    data["jobs"][0]["lines"][0]["facts"] = numbers
    data["to_send"] = [
        {"quote": quote, "kind": "other"}
        for quote in ("Engineer", "Bremen", "Example Rail", "a sample", "a referral")
    ]
    saved = fresh.from_answer(facts("en"), JOB, data)
    line = saved.page.jobs[0].lines[0]
    assert line.facts == ["2.1"] and line.words == data["jobs"][0]["lines"][0]["text"]
    assert not set(numbers[:-1]).intersection(saved.page.sources)
    assert [item.quote for item in saved.to_send] == [
        "Engineer",
        "Bremen",
        "Example Rail",
        "a sample",
    ]


@pytest.mark.parametrize("damage", ["duplicate", "absent", "version", "missing list", "extra"])
def test_a_broken_stored_page_is_never_repaired_with_new_ids(damage):
    """The version and the ids of the whole page are required on reload."""
    raw = fresh.from_answer(facts("en"), JOB, answer()).model_dump(mode="json")
    if damage == "duplicate":
        raw["page"]["summary"]["id"] = raw["page"]["projects"][0]["lines"][0]["id"]
    elif damage == "absent":
        del raw["page"]["competencies"][0]["id"]
    elif damage == "version":
        raw["form"] = "fresh-v2"
    elif damage == "missing list":
        del raw["to_send"]
    else:
        raw["gaps"] = []
    with pytest.raises(ValidationError):
        stored(json.dumps(raw))


@pytest.mark.parametrize(
    "field",
    ["questions", "competencies", "summary", "bullet", "comment", "omission", "send", "unicode"],
)
def test_oversized_or_unsafe_words_are_refused_instead_of_truncated(field):
    """The draft fits the same edit limits and cannot insert an HTML comment."""
    data = answer()
    if field == "questions":
        data["questions"].append("A fourth?")
    elif field == "competencies":
        data["competencies"] *= 5
    elif field == "omission":
        data["left_out"][0]["why"] = "X" * 301
    elif field == "send":
        data["to_send"] *= 4
    elif field == "unicode":
        data["summary"]["text"] = "\ud800"
    elif field == "summary":
        data["summary"]["text"] = "X" * 801
    else:
        data["jobs"][0]["lines"][0]["text"] = "<!--" if field == "comment" else "X" * 501
    with pytest.raises(ValueError):
        fresh.from_answer(facts("en"), JOB, data)


def test_the_owner_can_reopen_a_draft_without_changing_it(app, client):
    """The failed print leaves the draft ready to try again."""
    ws = app.state.workspace
    ad = JOB.copy()
    ad["posting"] = ad.pop("text")
    job = ws.ingest_job(ad)
    application = ws.create_application({"job_id": job["id"]})["id"]
    path = f"/api/v1/applications/{application}/cv"
    frozen = facts("en")
    record = {"job": JOB, "facts": frozen.model_dump()}
    draft = fresh.from_answer(frozen, JOB, answer())
    ws.db.execute(
        """INSERT INTO preparation_runs
           (id,application_id,provider,uses_ai,state,inputs_digest,snapshot,proposal,started_at)
           VALUES('draft',?,'claude',1,'failed','input',?,?,?)""",
        (application, encode(record), draft.model_dump_json(), "2026-01-01T10:00:00+00:00"),
    )
    result = client.get(path).json()
    assert result["id"] == "draft"
    assert result["page"] == draft.page.model_dump()
    assert result["to_send"] == answer()["to_send"]
    assert result["can_make_pdf"]
    assert ws.db.one("SELECT proposal FROM preparation_runs")["proposal"] == draft.model_dump_json()


def test_the_page_keeps_the_writers_words_and_the_persons_dates():
    """Changed titles share the line editor without overwriting their sources."""
    from chai.desk.page import review
    from chai.desk.proposal import compile_payload

    frozen = facts("en")
    frozen.language = "Brazilian Portuguese"
    frozen.entries[4].kind = "other"
    data = answer() | {
        "language": "pt-BR",
        "words": {
            "months": ["janeiro", "fevereiro", "março de YYYY"],
            "experience": "Experiência",
            "present": "atual",
        },
        "titles": [
            {"entry": n, "title": title}
            for n, title in (
                ("2", "Engenheira"),
                ("3", frozen.entries[2].title),
                ("S1", "Python"),
                ("L1", "Alemão"),
                ("5.1", "Tese"),
                ("99", "Fora"),
            )
        ],
        "skills": ["L1", "S1"],
    }
    page = fresh.from_answer(frozen, JOB, data).page
    assert set(page.titles) == {"2", "L1", "5.1"}
    assert page.titles["2"] in page.lines()
    printed = compile_payload(frozen, page)
    assert printed["lang"] == "pt-BR"
    assert printed["experience"][0]["dates"] == "março de 2021 – atual"
    assert printed["experience"][0]["role"] == "Engenheira"
    assert printed["other"][0]["lines"][-1] == "Tese"
    assert printed["skills"][-1]["items"] == ["Alemão"]
    details = review(frozen, page.model_dump(), {})
    assert details["sections"][0]["heading"] == "Experiência"
    assert details["cited"]["2"].startswith(frozen.entries[1].title)
    page.titles["2"].words = "Engenheira de dados"
    assert compile_payload(frozen, page)["experience"][0]["role"] == "Engenheira de dados"
    assert frozen.entries[1].title != page.titles["2"].words
    data["language"] = "not a tag"
    data["jobs"][0]["entry"] = "1"
    fallback = compile_payload(frozen, fresh.from_answer(frozen, JOB, data).page)
    assert fallback["lang"] == "und"
    assert fallback["experience"][0]["dates"] == "janeiro 2019 – fevereiro 2021"


def test_a_missing_language_tag_and_month_leave_the_rest_editable():
    """A missing word cannot discard a finished CV."""
    from chai.desk.proposal import compile_payload

    frozen = facts("en")
    frozen.language = "español"
    data = answer() | {"language": None, "words": {"present": "actualidad", "summary": None}}
    page = fresh.from_answer(frozen, JOB, data).page
    assert page.labels["language"].words == "und"
    assert page.labels["summary"].words
    assert compile_payload(frozen, page)["experience"][0]["dates"] == "2021-03 – actualidad"
    page.labels["month_03"].words = "marzo de YYYY"
    assert compile_payload(frozen, page)["experience"][0]["dates"] == "marzo de 2021 – actualidad"


def test_profile_dates_are_independent_of_the_printed_month():
    """The review follows the printed month through edits and keeps the original evidence."""
    from chai.desk.page import review
    from chai.desk.proposal import compile_payload

    frozen = facts("en")
    data = answer() | {
        "language": "es",
        "words": {"months": ["enero YYYY", "febrero YYYY", "abril YYYY"]},
        "titles": [{"entry": "2", "title": "Ingeniera"}],
    }
    page = fresh.from_answer(frozen, JOB, data).page
    for month in ("abril", "octubre"):
        page.labels["month_03"].words = f"{month} YYYY"
        printed = compile_payload(frozen, page)["experience"][0]
        shown = review(frozen, page.model_dump(), {})
        assert printed["dates"].startswith(f"{month} 2021")
        heading = shown["entry_headings"]["2"]
        assert heading == ", ".join(
            (printed["role"], printed["context"], printed["location"], printed["dates"])
        )
        assert "March 2021" in shown["cited"]["2"]
        assert "March 2021" in shown["cited"]["2.1"]
