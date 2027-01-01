"""Printed lines and their evidence have separate paths all the way to the PDF."""

import hashlib
import re

import pytest

from chai.assistant.helper import Helper
from chai.career import CareerService, ProfileUpdate
from chai.career.models import CareerDates, JobProjects
from chai.career.profile_organization import join
from chai.common import encode, now
from chai.desk import fresh, inputs, render, writing
from chai.desk.cv_text import copy_from
from chai.desk.documents.pdf import pdf_text
from chai.desk.headings import SECTIONS
from chai.desk.page import review, selection
from chai.desk.proposal import compile_payload, stored
from chai.desk.snapshot import Facts, Look
from chai.errors import DomainError
from document_fixtures import pdf_revision, text_pdf
from preparation_fixtures import career_entry, entry as snapshot_entry, facts, highlight


def draft(frozen, words, numbers, *, entry="2", education=("5", "6")):
    """A proposal from a numbered answer, reloaded as it would be for a local edit."""
    german = frozen.language == "de"
    answer = {
        "headline": {"text": "Coordinator", "facts": ["2.1"]},
        "summary": {"text": "Arbeit in Go." if german else "Work in Go.", "facts": ["2.1"]},
        "competencies": [
            {"text": "Go", "facts": ["2.1"]},
            {"text": "PostgreSQL", "facts": ["2.2"]},
        ],
        "jobs": [
            {"entry": entry, "lines": [{"text": words, "facts": numbers, "why": "For the team."}]}
        ],
        "projects": [
            {
                "entry": "3",
                "lines": [
                    {"text": frozen.highlights[5].text, "facts": ["3.1"], "why": "Own project."}
                ],
            }
        ],
        "education": list(education),
        "skills": ["S2", "L"],
        "left_out": [],
        "questions": [],
        "to_send": [],
    }
    return stored(fresh.from_answer(frozen, {}, answer).model_dump_json())


def test_a_line_without_a_shared_source_keeps_its_words_and_no_reference():
    """An absent story, raw id or unknown number cannot become a citation."""
    frozen = facts("en")
    page = draft(frozen, "Processed 86 invoices.", ["2.0", "h1", "99"]).page
    line = page.jobs[0].lines[0]
    assert line.words == line.text == "Processed 86 invoices."
    assert line.facts == [] and not selection(frozen, page).invalid


def test_a_remapped_number_is_not_trusted():
    """A citation counts only while its number means the same record as in the snapshot."""
    frozen = facts("en")
    page = draft(frozen, "Built a service.", ["2.1"]).page
    page.sources["2.1"] = ["h2"]
    assert "h1" not in selection(frozen, page).used


@pytest.mark.parametrize("degree", [["5.0", "5"], ["5.0"]])
def test_a_stored_degree_can_be_named_by_its_story(degree):
    """The heading in the review copy is the same one as in the PDF."""
    frozen = facts("en")
    frozen.entries[4].in_short = "Studied computing."
    saved = draft(frozen, "Worked on shipments.", ["2.1"], education=["6", *degree])
    copy = saved.page.model_dump()
    details = review(frozen, copy, {})
    assert copy["education"] == ["5", "6"]
    assert details["cited"]["5"].startswith(frozen.entries[4].title)
    assert details["cited"]["5.0"].endswith("Studied computing.")
    assert saved.page.education == ["6", "5.0"]


def test_a_wrong_skill_or_education_number_drops_out_alone():
    """Unshared, repeated or misplaced numbers leave the rest of the CV ready to use."""
    frozen = facts("en")
    frozen.languages = []
    frozen.entries[4].in_short = "Studied computing."
    answer = {
        "headline": {"text": "Coordinator", "facts": []},
        "summary": {"text": "Work in Go.", "facts": []},
        "competencies": [],
        "jobs": [{"entry": "2", "lines": []}],
        "projects": [],
        "skills": ["S99", "2.1", "S2", "L", "S2", "5"],
        "education": ["99", "2.1", "5", "5.0", "5", "3", "S1", "6"],
        "left_out": [],
        "questions": [],
        "to_send": [],
    }
    saved = fresh.from_answer(frozen, {}, answer).page
    assert saved.skills == ["S2"] and saved.education == ["5", "6"]
    assert set(saved.sources) == {"2", "5", "6", "S2"}
    assert not selection(frozen, saved).invalid
    assert compile_payload(frozen, saved)


@pytest.mark.parametrize(
    ("jobs", "projects"),
    [
        (["99"], []),
        (["2.0"], []),
        (["L"], []),
        (["3"], []),
        ([], ["2"]),
        (["2", "2"], []),
    ],
)
def test_an_entry_without_its_own_heading_makes_the_answer_unusable(jobs, projects):
    """Lines cannot stand under an unknown, repeated or wrong kind of number."""
    answer = {
        "headline": {"text": "Coordinator", "facts": []},
        "summary": {"text": "Work in Go.", "facts": []},
        "competencies": [],
        "jobs": [{"entry": number, "lines": []} for number in jobs],
        "projects": [{"entry": number, "lines": []} for number in projects],
        "skills": [],
        "education": [],
        "left_out": [],
        "questions": [],
        "to_send": [],
    }
    with pytest.raises(ValueError, match="under its own number"):
        fresh.from_answer(facts("en"), {}, answer)


def test_sources_and_printed_words_have_separate_paths():
    """Only the words on the draft go to the printer."""
    frozen = facts("en")
    frozen.entries[1].in_short = "Planned the pilot."
    page = draft(frozen, "Led the pilot.", ["2.0", "2.1"]).page
    page.summary.words = "A new description."
    checked = selection(frozen, page)
    payload = compile_payload(frozen, page)
    assert "Planned the pilot" not in str(payload)
    assert payload["summary"] == page.summary.words
    assert "Led the pilot." in payload["experience"][0]["bullets"][0]
    assert "For the team" not in str(payload)
    assert page.jobs[0].lines[0].id not in checked.used


@pytest.mark.parametrize(
    ("withdraw", "number", "reason"),
    [
        ("approval", "1.2", "no longer shared"),
        ("changed", "1.2", "changed"),
        ("deleted", "1.2", "deleted"),
        ("story", "1.0", "no longer shared"),
        ("tag", "1", "changed"),
        ("parent", "1", "no longer shared"),
    ],
)
@pytest.mark.parametrize("language", ["en", "de"])
def test_use_rechecks_every_cited_source_and_returns_only_record_ids(
    workspace, withdraw, number, reason, language
):
    """Losing one of several sources stops Use, including one named only by the opening."""
    career = CareerService(workspace)
    parent = career_entry(
        career,
        "Manager",
        dates={"kind": "single", "start": "2021"},
        skills=["Go"],
        narrative="Planned shifts.",
    )
    first = highlight(career, parent, "Built a service.")
    second = highlight(career, parent, "Set up tests.")
    job = workspace.ingest_job({"title": "Coordinator", "posting": "Plan shifts."})
    app = workspace.create_application({"job_id": job["id"]})["id"]
    with workspace.db.transaction() as conn:
        shown, _ = inputs.preview(conn, app, language, [])
        inputs.remember(conn, [item | {"goes": True} for item in shown["in_short"]])
        _, record = inputs.preview(conn, app, language, [])
        frozen = Facts.model_validate(record["facts"])
        answer = {
            "headline": {"text": "Coordinator", "facts": ["1.0"]},
            "summary": {"text": "Shift planning.", "facts": ["1.0"]},
            "jobs": [
                {
                    "entry": "1",
                    "lines": [
                        {
                            "text": "Built and tested a service in Go.",
                            "facts": ["1.1", "1.2"],
                            "why": "Relevant.",
                        }
                    ],
                }
            ],
            "skills": [],
            "education": [],
            "competencies": [],
            "projects": [],
            "questions": [],
            "left_out": [],
            "to_send": [],
        }
        proposal = fresh.from_answer(frozen, record["job"], answer)
        assert inputs.recheck(conn, app, record, proposal) == ([parent], sorted([first, second]))
        if withdraw == "approval":
            conn.execute("UPDATE claims SET approved=0 WHERE id=?", (second,))
        elif withdraw == "changed":
            conn.execute("UPDATE claims SET text='Built the tests.' WHERE id=?", (second,))
        elif withdraw == "deleted":
            conn.execute("DELETE FROM claims WHERE id=?", (second,))
        elif withdraw == "story":
            conn.execute("DELETE FROM settings WHERE key='in_short'")
        elif withdraw == "tag":
            conn.execute("UPDATE knowledge SET skills='[]' WHERE id=?", (parent,))
        else:
            conn.execute("UPDATE knowledge SET visibility='hidden' WHERE id=?", (parent,))
        with pytest.raises(DomainError, match=reason) as failure:
            inputs.recheck(conn, app, record, proposal)
        assert failure.value.details["fact"] == number
        assert f"Fact {number} " in failure.value.message
        if number == "1.2":
            assert failure.value.details["line_id"] == proposal.page.jobs[0].lines[0].id


def test_the_writer_names_what_the_person_is_and_not_the_newest_job():
    """The line under the name follows the page."""
    frozen = facts("en")
    page = draft(frozen, "Built a service.", ["2.1"]).page
    page.headline.words = "Backend engineer for logistics"
    assert compile_payload(frozen, page)["candidate"]["title"] == page.headline.words


@pytest.mark.renderer
@pytest.mark.parametrize("language", ["en", "de"])
def test_publications_print_under_their_own_heading(language, tmp_path):
    """Two of them keep a row each, in the order of their dates."""
    frozen = facts(language)
    rows = {"e4": ("Event Streams", "2024"), "e5": ("Queues", "2021")}
    for item in frozen.entries:
        if item.id in rows:
            title, year = rows[item.id]
            dates = {"kind": "single", "start": year}
            item.kind, item.title, item.organization = "publication", title, "Rail Notes"
            item.dates = CareerDates.model_validate(dates)
    proposal = draft(frozen, "Go.", ["2.1"], education=("4", "5", "6"))
    pdf = render.make_pdf(frozen, proposal, tmp_path).pdf
    heading = SECTIONS[language]["interests"]
    text = "\n".join(line.strip() for line in pdf_text(pdf).splitlines())
    assert f"{heading}\nEvent Streams, Rail Notes, 2024\nQueues, Rail Notes, 2021\n" in text


@pytest.mark.renderer
def test_a_german_cv_and_its_review_show_an_english_talk_and_the_same_sections(tmp_path):
    """Keep the original wording, with the localized paper headings in reading order."""
    frozen = facts("de")
    frozen.profile.email = "_mara_@example.org"
    publication, talk = frozen.entries[3:5]
    talk.kind, talk.title, talk.organization = "other", "Tool selection", "Thistlebit Meetup"
    talk.dates = CareerDates(kind="single", start="2025-09")
    line = next(line for line in frozen.highlights if line.entry_id == talk.id)
    line.text = "Tested A < B."
    publication.kind = "publication"
    frozen.entries.extend(
        [
            publication.model_copy(update={"id": "award", "kind": "award", "title": "Rail Prize"}),
            frozen.entries[1].model_copy(
                update={
                    "id": "volunteer",
                    "title": "Repair helper",
                    "organization": "Wrenwheel Repair Club",
                    "employment": "volunteer",
                    "highlight_ids": [],
                }
            ),
        ]
    )
    frozen.entries.append(
        publication.model_copy(update={"id": "degree", "kind": "education", "title": "Informatik"})
    )
    proposal = draft(
        frozen, "Arbeitete an **Lieferungen**.", ["2.1"], education=("4", "5", "6", "7", "9")
    )
    proposal.page.jobs.append(proposal.page.jobs[0].model_copy(update={"entry": "8", "lines": []}))
    proposal.page.sources["8"] = ["volunteer"]
    assert {talk.id, line.id} <= selection(frozen, proposal.page).used
    copy = proposal.page.model_dump()
    reviewed = review(frozen, copy, {})
    assert reviewed["cited"]["5"] == "Tool selection, Thistlebit Meetup, September 2025"
    assert {
        "heading": "Weitere Angaben",
        "entries": ["5"],
        "lines": {"5": [line.text]},
    } in reviewed["sections"]
    pdf = render.make_pdf(frozen, proposal, tmp_path).pdf
    text = "\n".join(line.strip() for line in pdf_text(pdf).splitlines())
    assert (
        "Weitere Angaben\nTool selection, Thistlebit Meetup September 2025\nTested A < B." in text
    )
    expected = [
        "Kernkompetenzen",
        "Berufserfahrung",
        "Projekte",
        "Ehrenamt",
        "Weitere Angaben",
        "Ausbildung",
        "Zertifikate",
        "Publikationen",
        "Auszeichnungen",
        "Kenntnisse und Sprachen",
    ]
    assert [heading for heading in text.splitlines() if heading in expected] == expected
    copied = copy_from(encode({"facts": frozen.model_dump()}), proposal.model_dump_json())
    assert "_mara_@example.org" in copied
    assert "\n• Arbeitete an Lieferungen.\n\nProjekte\n" in copied
    assert [part.splitlines()[0] for part in copied.split("\n\n")[2:]] == expected
    assert re.sub(r"[•,\s]", "", copied) == re.sub(r"[•,\s]", "", text)
    assert [
        reviewed["competencies_heading"],
        *(section["heading"] for section in reviewed["sections"]),
        reviewed["skills_heading"],
    ] == expected


@pytest.mark.renderer
@pytest.mark.parametrize("language", ["en", "de"])
@pytest.mark.parametrize("draft_kind", ["mixed", "volunteer_only"])
def test_volunteering_prints_after_projects(language, draft_kind, tmp_path):
    """Keep a newer volunteer role and its lines after work and projects."""
    frozen = facts(language)
    volunteer, work, project = frozen.entries[:3]
    volunteer.title = "Repair Helper" if language == "en" else "Reparaturhelferin"
    volunteer.organization = "Wrenwheel Repair Club"
    volunteer.location = ""
    volunteer.employment = "volunteer"
    volunteer.dates = CareerDates(kind="single", start="2024-01")
    words = "Fixed six lamps." if language == "en" else "Sechs Lampen repariert."
    proposal = draft(frozen, words, ["1"], entry="1")
    role = proposal.page.jobs[0]
    proposal.page.headline.words = volunteer.title if draft_kind == "volunteer_only" else work.title
    if draft_kind == "mixed":
        proposal.page.jobs.append(role.model_copy(update={"entry": "2", "lines": []}))
        proposal.page.sources["2"] = [work.id]
        earlier = frozen.entries[3]
        earlier.kind, earlier.employment = "experience", "volunteer"
        earlier.title = "Club Helper" if language == "en" else "Vereinshelferin"
        proposal.page.jobs.insert(0, role.model_copy(update={"entry": "4", "lines": []}))
        proposal.page.sources["4"] = [earlier.id]
    else:
        proposal.page.projects = []
        proposal.page.education = []
    copy = proposal.page.model_dump()
    heading = "Volunteering" if language == "en" else "Ehrenamt"
    entries = ["1", "4"] if draft_kind == "mixed" else ["1"]
    assert {"heading": heading, "entries": entries} in review(frozen, copy, {})["sections"]
    reviewed_role = next(job for job in copy["jobs"] if job["entry"] == "1")
    assert reviewed_role["lines"][0]["words"] == role.lines[0].words

    pdf = render.make_pdf(frozen, proposal, tmp_path).pdf
    (tmp_path / f"cv-{language}-{draft_kind}.pdf").write_bytes(pdf)
    text = "\n".join(line.strip() for line in pdf_text(pdf).splitlines())
    title = work.title if draft_kind == "mixed" else volunteer.title
    assert text.splitlines()[1] == title
    dates = "January 2024" if language == "en" else "Januar 2024"
    printed_role = f"{heading}\n{volunteer.title}, {volunteer.organization} {dates}"
    _, marker, tail = text.partition(f"{printed_role}\n")
    assert marker and tail.splitlines()[0].removeprefix("•").strip() == words
    sections = SECTIONS[language]
    if draft_kind == "mixed":
        assert text.index(sections["experience"]) < text.index(project.title) < text.index(heading)
        assert volunteer.title not in text[: text.index(heading)]
        assert earlier.title in tail and text.count(earlier.title) == 1
    else:
        assert sections["experience"] not in text and sections["projects"] not in text


@pytest.mark.renderer
@pytest.mark.parametrize("language", ["en", "de"])
def test_fresh_pdf_words_and_headings_are_readable_in_order(language, tmp_path):
    """Print the edited opening, measures and a line with several sources."""
    frozen = facts(language)
    if language == "en":
        words = "Accuracy was 91%. Approved 500 EUR."
        opening = "Backend engineer."
        headings = [
            "Core competencies",
            "Work experience",
            "Projects",
            "Education",
            "Skills and languages",
        ]
    else:
        words = "Genauigkeit von 91%. Bewilligt wurden 500 EUR."
        opening = "Erfahrung im Zahlungsverkehr."
        headings = [
            "Kernkompetenzen",
            "Berufserfahrung",
            "Projekte",
            "Ausbildung",
            "Kenntnisse und Sprachen",
        ]
    frozen.entries[1].in_short = words
    proposal = draft(frozen, words, ["2.0", "2.1"], entry="2")
    proposal.page.summary.words = opening
    proposal.page.summary.facts = ["1", "2"]
    proposal.page.sources["1"] = ["e2"]
    shown = review(frozen, proposal.page.model_dump(), {})
    assert shown["competencies_heading"] == headings[0]
    assert [part["heading"] for part in shown["sections"]] == [
        *headings[1:-1],
        SECTIONS[language]["certifications"],
    ]
    assert shown["skills_heading"] == headings[-1]
    result = render.make_pdf(frozen, proposal, tmp_path)
    printed = pdf_text(result.pdf)
    assert printed.splitlines()[1] == proposal.page.headline.words
    text = " ".join(printed.split())
    assert result.pages <= 2
    assert opening in text and "91%" in text and "500 EUR" in text
    assert [text.index(h) for h in headings] == sorted(text.index(h) for h in headings)
    assert "For the team" not in text


@pytest.mark.renderer
def test_the_person_judges_the_words_of_a_fresh_draft(tmp_path):
    """The vendor would reject the changed verb. A missing citation leaves the line intact."""
    frozen = facts("en")
    frozen.highlights[4].text = "Read the public incident report."
    proposal = draft(frozen, "Published the incident report.", ["2.3", "99"])
    proposal.page.summary.facts = []
    result = render.make_pdf(frozen, proposal, tmp_path)
    assert "Published the incident report." in pdf_text(result.pdf)
    assert proposal.page.jobs[0].lines[0].facts == ["2.3"]


@pytest.mark.renderer
def test_overflow_keeps_the_whole_draft(tmp_path):
    """No fallback discards a line or raises the budget."""
    frozen = facts("en")
    proposal = draft(frozen, "Built a service. " * 26, ["2.1"])
    lines = proposal.page.jobs[0].lines
    for i in range(40):
        lines.append(lines[0].model_copy(update={"id": f"line:{i:032x}"}))
    before = proposal.model_dump_json()
    with pytest.raises(render.RenderFailed) as failure:
        render.make_pdf(frozen, proposal, tmp_path)
    assert failure.value.reason == "page_overflow"
    assert proposal.model_dump_json() == before


def test_use_keeps_the_written_line_even_without_a_known_fact(app, client, agent_token, tmp_path):
    """The person can use the draft. A script cannot make that decision."""
    ws = app.state.workspace
    ws.helper = Helper(ws)
    career = app.state.career
    developer = career_entry(career, "Developer", dates={"kind": "single", "start": "2021"})
    highlight(career, developer, "Processed invoices.")
    job = ws.ingest_job({"title": "Dispatcher", "posting": "Read invoices."})
    application = ws.create_application({"job_id": job["id"]})["id"]
    path = f"/api/v1/applications/{application}/cv"
    with ws.db.transaction() as conn:
        _, record = inputs.preview(conn, application, "en", [])
        frozen = Facts.model_validate(record["facts"])
        answer = {
            "headline": {"text": "Coordinator", "facts": ["1"]},
            "summary": {"text": "Work with invoices.", "facts": ["1"]},
            "jobs": [
                {
                    "entry": "1",
                    "lines": [
                        {
                            "text": "Processed invoices.",
                            "facts": ["99", "1.0"],
                            "why": "Checks.",
                        }
                    ],
                }
            ],
            "skills": [],
            "education": [],
            "competencies": [],
            "projects": [],
            "questions": [],
            "left_out": [],
            "to_send": [],
        }
        draft_cv = fresh.from_answer(frozen, record["job"], answer)
        line = draft_cv.page.jobs[0].lines[0]
        assert line.facts == []
        original = draft_cv.model_dump_json()
        generation = conn.execute(f"SELECT {writing.GENERATION}").fetchone()[0]
        conn.execute(
            """INSERT INTO preparation_runs
            (id,application_id,provider,uses_ai,state,inputs_digest,snapshot,proposal,started_at)
            VALUES('draft',?,'claude',1,'running','input',?,?,'2026-11-28T00:00:00+00:00')""",
            (application, encode(record), original),
        )
    data = text_pdf(draft_cv.page.headline.words, line.words)
    (tmp_path / "cv.pdf").write_bytes(data)
    result = {"sha256": hashlib.sha256(data).hexdigest()}
    writing._publish(ws, "draft", generation, tmp_path, result)
    doc = client.get(path).json()["document_id"]
    use = f"/api/v1/documents/{doc}/use"
    version = {"expected_version": ws.documents.get_document(doc)["version"]}
    assert client.post(use, json=version, headers=agent_token["headers"]).status_code == 403
    client.post(use, json=version).raise_for_status()
    used = client.get(path).json()
    assert (
        used["state"] == "used"
        and used["page"]["headline"]["words"] == draft_cv.page.headline.words
    )
    assert (
        ws.db.one("SELECT proposal FROM preparation_runs WHERE id='draft'")["proposal"] == original
    )
    assert ws.documents.get_document(doc)["files"][0]["sha256"] == result["sha256"]


@pytest.mark.renderer
@pytest.mark.parametrize(
    ("title_first", "volunteer_language"),
    [(True, None), (False, None), (False, "en"), (False, "de")],
)
def test_the_owner_can_edit_a_stored_page_and_put_the_line_back(
    app, owner_token, agent_token, title_first, volunteer_language, monkeypatch, tmp_path
):
    """The local child prints a new PDF. An old window cannot change it or use its predecessor."""
    import fcntl

    import httpx

    from assistant.test_helper import native
    from chai.home import chai_home
    from preparation_fixtures import PROFILE

    monkeypatch.setenv("CHAI_HOME", str(tmp_path))
    ws = app.state.workspace
    career = app.state.career
    headline = "" if title_first else "Billing engineer"
    language = volunteer_language or "en"
    career.update_profile(ProfileUpdate(expected_version=1, **PROFILE, headline=headline))
    parent = career_entry(
        career,
        "Developer",
        organization="Harbor Ink",
        dates={"kind": "period", "start": "2021-03", "current": True},
        narrative="I looked after the billing service.",
    )
    source = highlight(career, parent, "Processed invoices.")
    if volunteer_language:
        volunteer = career_entry(
            career,
            "Repair Helper",
            dates={"kind": "single", "start": "2024-01"},
            metadata={"employment_kind": "volunteer"},
        )
    job = ws.ingest_job({"title": "Dispatcher", "posting": "Read invoices."})
    application = ws.create_application({"job_id": job["id"]})["id"]
    path = f"/api/v1/applications/{application}/cv"
    with ws.db.transaction() as conn:
        shown, _ = inputs.preview(conn, application, language, [])
        inputs.remember(conn, [item | {"goes": True} for item in shown["in_short"]])
        _, record = inputs.preview(conn, application, language, [])
        frozen = Facts.model_validate(record["facts"])
        paid = str(next(i for i, entry in enumerate(frozen.entries, 1) if entry.id == parent))
        answer = {
            "headline": {"text": "Coordinator", "facts": [f"{paid}.0"]},
            "summary": {"text": "Billing specialist.", "facts": [f"{paid}.0"]},
            "jobs": [
                {
                    "entry": paid,
                    "lines": [
                        {
                            "text": "Managed invoices.",
                            "facts": [f"{paid}.1"],
                            "why": "They need help with billing.",
                        }
                    ],
                }
            ],
            "skills": [],
            "education": [],
            "competencies": [],
            "projects": [],
            "questions": [],
            "left_out": [],
            "to_send": [],
        }
        original_title = "Developer"
        if volunteer_language:
            number = next(i for i, entry in enumerate(frozen.entries, 1) if entry.id == volunteer)
            answer["jobs"].append({"entry": str(number), "lines": []})
            original_title = "Repair Helper"
        answer["headline"]["text"] = original_title
        draft_cv = fresh.from_answer(frozen, record["job"], answer)
        line = draft_cv.page.jobs[0].lines[0]
        data = text_pdf(original_title, line.words)
        doc = ws.documents.propose_cv(
            conn,
            {"application_id": application},
            data,
            hashlib.sha256(data).hexdigest(),
            pdf_text(data),
            [parent, volunteer] if volunteer_language else [parent],
            [source],
        )
        conn.execute(
            """INSERT INTO preparation_runs
            (id,application_id,provider,uses_ai,state,inputs_digest,snapshot,proposal,revision_id,started_at)
            VALUES('draft',?,'claude',1,'review','input',?,?,?,'2026-11-28T00:00:00+00:00')""",
            (application, encode(record), draft_cv.model_dump_json(), doc),
        )
    with (
        native(app, setting="off") as url,
        httpx.Client(base_url=url, headers=owner_token["headers"], timeout=30) as http,
    ):
        first = http.get(path).raise_for_status().json()
        assert "Processed invoices." in first["cited"][f"{paid}.1"]
        assert "I looked after the billing service." in first["cited"][f"{paid}.0"]
        title = first["page"]["headline"]
        assert title and title["words"] == original_title
        assert http.get(path).json()["page"]["headline"] == title
        edit = {
            "run_id": "draft",
            "line_id": title["id"] if title_first else line.id,
            "expected_version": first["draft_version"],
            "words": "Billing specialist" if title_first else "Read invoices.",
        }
        assert (
            http.post(path + "/line", json=edit, headers=agent_token["headers"]).status_code == 403
        )
        assert http.post(path + "/line", json=edit | {"words": " "}).status_code == 422
        assert http.post(path + "/line", json=edit | {"words": "a" * 501}).status_code == 422
        with (chai_home() / "write.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            busy = http.post(path + "/line", json=edit)
            assert busy.status_code == 409
            assert busy.json()["error"]["message"] == (
                "Chai is putting another CV together. Save this line when it is done."
            )
        changed = http.post(path + "/line", json=edit)
        assert changed.status_code == 200, changed.text
        latest = changed.json()
        assert latest["document_id"] != doc
        page = latest["page"]
        expected = edit["words"] if title_first else original_title
        assert page["headline"]["words"] == expected
        paid_line = next(job["lines"][0] for job in page["jobs"] if job["entry"] == paid)
        changed_line = page["headline"] if title_first else paid_line
        assert changed_line == (title if title_first else line.model_dump()) | {
            "words": edit["words"],
            "edited": True,
        }
        text = ws.documents.get_document(latest["document_id"])["text"]
        assert f"{PROFILE['name']}\n{expected}\n" in text
        assert paid_line["words"] in text
        if volunteer_language:
            assert f"\n{SECTIONS[language]['volunteering']}\nRepair Helper" in text
        assert writing.latest(ws, application)["draft_version"] == 2
        conflict = http.post(path + "/line", json=edit)
        assert (
            conflict.status_code == 409
            and conflict.json()["error"]["details"]["current_version"] == 2
        )
        assert (
            http.post(f"/api/v1/documents/{doc}/use", json={"expected_version": 1}).status_code
            == 404
        )
        restored = (
            http.post(path + "/line", json=edit | {"words": None, "expected_version": 2})
            .raise_for_status()
            .json()
        )
        assert restored["page"] == first["page"]
        assert (
            ws.documents.get_document(restored["document_id"])["text"].splitlines()[1]
            == original_title
        )
        assert restored["draft_version"] == 3
        ws.db.execute("UPDATE claims SET approved=0 WHERE id=?", (source,))
        refused = http.post(path + "/line", json=edit | {"expected_version": 3})
        assert (
            refused.status_code == 409 and refused.json()["error"]["details"]["line_id"] == line.id
        )
        assert http.get(path).json() == restored


def test_review_orders_the_copy_like_the_pdf_and_resolves_only_shared_facts():
    """Putting jobs in print order must leave the saved answer and IDs alone."""
    from chai.desk.page import review

    frozen = facts("en")
    page = draft(frozen, "Worked on shipments.", ["2.1"]).page
    older = draft(frozen, "Processed payments.", ["1.1"], entry="1").page
    page.jobs.insert(0, older.jobs[0])
    page.sources.update(older.sources)
    page.skills.reverse()
    page.education.reverse()
    original = page.model_dump_json()
    copy = page.model_dump()
    details = review(frozen, copy, {"version": 4})
    assert details["draft_version"] == 4
    assert [job["entry"] for job in copy["jobs"]] == ["2", "1"]
    assert copy["skills"] == ["S2", "L"]
    assert copy["education"] == ["5", "6"]
    assert frozen.highlights[0].text in details["cited"]["1.1"]
    assert "1.2" not in details["cited"]
    assert page.model_dump_json() == original


@pytest.mark.parametrize(
    ("kind", "section", "fields"),
    [
        ("experience", "experience", ("role", "context", "location", "dates")),
        ("experience", "volunteering", ("role", "context", "location", "dates")),
        ("project", "projects", ("name", "badge")),
        ("education", "education", ("title", "org", "year")),
        ("course", "certifications", ("title", "org", "year")),
        ("award", "awards", ("title", "org", "year")),
        ("publication", "interests", ()),
        ("other", "other", ("title", "org", "dates")),
    ],
)
@pytest.mark.parametrize("changed", [False, True], ids=["original-title", "changed-title"])
@pytest.mark.parametrize("organization", ["", "Wrenwheel Workshop"], ids=["no-org", "org"])
@pytest.mark.parametrize("dated", [False, True], ids=["undated", "dated"])
def test_review_entry_headings_match_printed_parts(
    kind, section, fields, changed, organization, dated
):
    """The review uses the printed title, organization and dates for each kind."""
    dates = {"kind": "period", "start": "2021-03", "end": "2023-02"} if dated else None
    entry = snapshot_entry(
        "en",
        "e1",
        kind=kind,
        organization=organization,
        dates=dates,
        highlight_ids=[],
        employment="volunteer" if section == "volunteering" else None,
    )
    frozen = facts("en", entries=[entry], highlights=[])
    frozen.language = "español"
    title = "Rail Systems Lead" if changed else entry["title"]
    phrase = {"text": "Rail systems work", "facts": ["1"]}
    place = {"entry": "1", "lines": []}
    answer = {
        "language": "es",
        "words": {"months": ["enero YYYY", "febrero YYYY", "marzo YYYY"]},
        "titles": [{"entry": "1", "title": title}],
        "headline": phrase,
        "summary": phrase,
        "competencies": [],
        "jobs": [place] if kind == "experience" else [],
        "projects": [place] if kind == "project" else [],
        "education": ["1"] if kind not in ("experience", "project") else [],
        "skills": [],
        "questions": [],
        "left_out": [],
        "to_send": [],
    }
    saved = fresh.from_answer(frozen, {}, answer).model_dump()
    page = stored(encode(saved)).page
    assert ("1" in page.titles) == changed
    printed = compile_payload(frozen, page)[section][0]
    if fields:
        printed = ", ".join(filter(None, (printed[key] for key in fields)))
    reviewed = review(frozen, page.model_dump(), {})
    assert reviewed["entry_headings"]["1"] == printed
    if kind == "project" and organization:
        assert organization in reviewed["cited"]["1"]


@pytest.mark.renderer
def test_the_printed_cv_keeps_latin_letters_and_reports_an_unsupported_character(tmp_path):
    """The PDF must give back the letters in the name, including Vietnamese tones."""
    frozen = facts("en")
    frozen.profile.name = "İşıl Çağrı Łukasz Jiří Ștefan Nguyễn Thị Hương"
    proposal = draft(frozen, "Planned routes.", ["2.1"])
    result = render.make_pdf(frozen, proposal, tmp_path)
    assert frozen.profile.name in pdf_text(result.pdf)
    frozen.profile.name = "Missing 𐼿"
    with pytest.raises(render.RenderFailed) as error:
        render.make_pdf(frozen, proposal, tmp_path)
    assert error.value.reason == "missing_glyph"


def test_only_printed_lines_count_and_other_keeps_its_original_evidence():
    """Removing a line keeps its position and words, including a reworded Profile line."""
    from chai.web.interfaces.preparation import CVEdit

    frozen = facts("en")
    talk = frozen.entries[4]
    talk.kind = "other"
    saved = draft(frozen, "Worked on shipments.", ["2.3"])
    row = {"snapshot": encode({"facts": frozen.model_dump()}), "proposal": saved.model_dump_json()}
    page = writing._proposal(row).page
    other = page.other[0].lines[0]
    assert other.id == writing._proposal(row).page.other[0].lines[0].id
    assert talk.highlight_ids[0] in selection(frozen, page).used

    def change(action, target, words=None):
        """Use the same targets as the editor."""
        writing._change_line(
            page,
            CVEdit(run_id="draft", expected_version=1, line_id=target, action=action, words=words),
        )

    with pytest.raises(DomainError):
        change("remove", page.headline.id)
    with pytest.raises(DomainError):
        change("add", "6", "No lines here.")
    for key, group in page.groups().items():
        line = group[0]
        change("edit", line.id, "Changed words.")
        change("remove", line.id)
        assert "Changed words." not in encode(compile_payload(frozen, page))
        if line == other:
            assert talk.highlight_ids[0] not in selection(frozen, page).used
        if key == "2":
            assert compile_payload(frozen, page)["experience"][0]["bullets"] == []
        change("add", key, f"My words for {key}.")
        added = group[-1]
        assert added.own and not added.facts and not added.why
        assert added.words in encode(compile_payload(frozen, page))
        change("restore", line.id)
        assert group[0].words == "Changed words."
        change("edit", line.id)
    assert stored(saved.model_copy(update={"page": page}).model_dump_json()).page == page
    printed = compile_payload(frozen, page)["other"][0]
    assert printed["lines"][0] == other.words
    details = review(frozen, page.model_dump(), {})
    section = next(item for item in details["sections"] if "5" in item["entries"])
    assert section["lines"]["5"] == printed["lines"]
    for _ in range(5):
        change("add", "competencies", "Planning")
    with pytest.raises(DomainError, match="competencies"):
        change("add", "competencies", "One more")


@pytest.mark.parametrize("action", ["add", "edit"])
def test_a_line_needs_visible_words(action):
    """Invisible characters alone must not print an empty bullet."""
    from chai.web.interfaces.preparation import CVEdit

    page = draft(facts("en"), "Worked on shipments.", ["2.3"]).page
    target = "2" if action == "add" else page.jobs[0].lines[0].id
    edit = CVEdit(run_id="draft", expected_version=1, line_id=target, action=action, words="\u200b")
    with pytest.raises(DomainError, match="visible"):
        writing._change_line(page, edit)


@pytest.fixture
def kept_cv(app, client, monkeypatch, tmp_path):
    """The owner can trim a long draft in steps and use the edited copy as a new version."""
    from contextlib import asynccontextmanager, nullcontext
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    ws = app.state.workspace
    career = app.state.career
    parent = career_entry(career, "Developer", dates={"kind": "single", "start": "2021"})
    source = highlight(career, parent, "Read invoices.")
    job = ws.ingest_job({"title": "Dispatcher", "posting": "Read invoices."})
    application = ws.create_application({"job_id": job["id"]})["id"]
    path = f"/api/v1/applications/{application}/cv"
    with ws.db.transaction() as conn:
        _, record = inputs.preview(conn, application, "en", [])
        phrase = {"text": "Invoices", "facts": ["1.1"]}
        answer = {
            "headline": phrase,
            "summary": phrase,
            "jobs": [{"entry": "1", "lines": [phrase | {"why": "Billing"}] * 2}],
            "projects": [],
            "education": [],
            "competencies": [],
            "skills": [],
            "questions": [],
            "left_out": [],
            "to_send": [],
        }
        proposal = fresh.from_answer(Facts.model_validate(record["facts"]), record["job"], answer)
        conn.execute(
            """INSERT INTO preparation_runs
            (id,application_id,provider,uses_ai,state,code,inputs_digest,snapshot,proposal,started_at)
            VALUES('draft',?,'claude',1,'failed','too_long','input',?,?,'2026-11-28T00:00:00+00:00')""",
            (application, encode(record), proposal.model_dump_json()),
        )
    replies = iter(["too_long", "First PDF", "too_long", "Second PDF"])

    @asynccontextmanager
    async def printer(provider, data, name):
        """Only local printing, with a different PDF for each success."""
        assert b'"proposal"' in data and b'"sent"' not in data
        result = next(replies)
        reply = {"code": result}
        if result != "too_long":
            pdf = text_pdf(result)
            (tmp_path / "cv.pdf").write_bytes(pdf)
            reply = {"sha256": hashlib.sha256(pdf).hexdigest()}
        yield SimpleNamespace(
            stdout=SimpleNamespace(readline=AsyncMock(return_value=encode(reply)))
        )

    monkeypatch.setenv("CHAI_HOME", str(tmp_path))
    monkeypatch.setattr(writing, "require_local", lambda _: None)
    monkeypatch.setattr(writing, "run_child", printer)
    monkeypatch.setattr(writing, "run_folder", lambda _: nullcontext(tmp_path))
    for version, line in enumerate(proposal.page.jobs[0].lines, 1):
        edit = {
            "run_id": "draft",
            "line_id": line.id,
            "action": "remove",
            "words": None,
            "expected_version": version,
        }
        result = client.post(path + "/line", json=edit).raise_for_status().json()
        assert result["draft_version"] == version + 1
        assert result["page"]["jobs"][0]["lines"][version - 1]["out"]
        if version == 1:
            assert result["code"] == "too_long" and result["document_id"] is None
            assert client.post(path + "/line", json=edit).status_code == 409
    assert result["state"] == "review" and result["code"] is None

    def use(doc):
        """Use a proposal or a previous version and read the resulting CV."""
        version = ws.documents.get_document(doc)["version"]
        response = client.post(
            f"/api/v1/documents/{doc}/use", json={"expected_version": version}
        ).raise_for_status()
        return ws.documents.get_document(response.json()["id"])

    original = use(result["document_id"])
    assert original["editable_cv"]
    body = {"document_id": original["id"], "expected_version": original["version"]}
    return ws, application, source, path, original, body, use


def test_a_new_look_needs_a_saved_page_and_the_right_to_write(kept_cv, client, token):
    """An uploaded PDF has no printable page, and read-only keys cannot start a print."""
    from conftest import McpClient

    ws, app, _, _, original, _, _ = kept_cv
    upload = pdf_revision(ws.documents, client.put, app, previous_id=original["id"])
    path = "/api/v1/documents/" + upload["id"]
    body = {
        "expected_version": upload["version"],
        "look": "modern",
        "with_photo": False,
        "idempotency_key": "one",
    }
    paper = client.get(path).json()
    assert not paper["can_change_look"] and paper["look"] is None
    blocked = client.post(path + "/look", json=body)
    assert (
        blocked.status_code == 409 and blocked.json()["error"]["message"] == paper["look_blocked"]
    )
    assert "file" in paper["look_blocked"]
    key = token(scope="discovery")
    assert client.post(path + "/look", headers=key["headers"], json=body).status_code == 403
    _, error = McpClient(client, key).call(
        "documents_change_look", dict(body, document_id=upload["id"])
    )
    assert error["code"] == "scope"


def test_another_look_keeps_the_old_pdf_and_never_replaces_a_waiting_one(
    kept_cv, client, agent_token
):
    """A 0.1.3 CV defaults to Classic. A failed print leaves a retry free."""
    from conftest import McpClient

    ws, app, _, path, original, _, _ = kept_cv
    ws.db.execute(
        "UPDATE preparation_runs SET snapshot=json_remove(snapshot,'$.look','$.photo_version') WHERE id='draft'"
    )
    doc = "/api/v1/documents/" + original["id"]
    first = client.get(doc).json()
    assert first["look"] == "classic" and not first["with_photo"] and first["can_change_look"]
    body = {
        "expected_version": first["version"],
        "look": "modern",
        "with_photo": False,
        "idempotency_key": "one",
    }
    url = doc + "/look"
    failed = client.post(url, json=body)
    assert failed.status_code == 409 and failed.json()["error"]["code"] == "too_long"
    assert "another look" in failed.json()["error"]["message"]
    assert ws.documents.list_documents(application_id=app)["total"] == 1
    assert client.get(path).json()["state"] == "used"
    copy, error = McpClient(client, agent_token).call(
        "documents_change_look", dict(body, document_id=first["id"])
    )
    assert error is None and copy["proposed"] and copy["previous_id"] == first["id"]
    assert copy["look"] == "modern" and not copy["with_photo"]
    assert client.post(url, json=body).raise_for_status().json()["id"] == copy["id"]
    assert client.post(url, json=dict(body, idempotency_key="two")).status_code == 409
    assert ws.documents.list_documents(application_id=app)["total"] == 2
    assert (
        ws.documents.list_documents(application_id=app, current=True)["items"][0]["id"]
        == first["id"]
    )
    blocked = client.get(doc).json()
    assert not blocked["can_change_look"] and "review" in blocked["look_blocked"]
    assert blocked["files"] == first["files"]
    assert ws.documents.get_document(first["id"]) == original
    assert not client.get(path).json()["uses_ai"]


def test_a_busy_or_interrupted_print_leaves_no_new_look(kept_cv, monkeypatch):
    """A stopped print makes neither a new version nor a claim on the retry key."""
    import asyncio

    from chai.web.interfaces.documents import CVLook

    ws, app, _, _, original, _, _ = kept_cv
    body = CVLook(
        expected_version=original["version"],
        look="leadership",
        with_photo=False,
        idempotency_key="one",
    )
    with writing._printer(), pytest.raises(DomainError, match="Wait for it to finish"):
        asyncio.run(writing.change_look(ws, original["id"], body))

    async def cancel(*args):
        """Stop after the lock is taken and before a result is available."""
        raise asyncio.CancelledError

    monkeypatch.setattr(writing, "_print", cancel)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(writing.change_look(ws, original["id"], body))
    with writing._printer():
        assert ws.documents.list_documents(application_id=app)["total"] == 1
        assert not ws.db.one("SELECT 1 FROM idempotency_keys WHERE scope='documents'")


def test_a_new_look_rechecks_facts_after_printing(kept_cv, client, monkeypatch):
    """A withdrawn fact stops publication even when the PDF is ready."""
    ws, app, source, _, original, _, _ = kept_cv
    url = "/api/v1/documents/" + original["id"] + "/look"
    body = {
        "expected_version": original["version"],
        "look": "compact",
        "with_photo": False,
        "idempotency_key": "one",
    }
    assert client.post(url, json=body).json()["error"]["code"] == "too_long"
    read = writing._read_pdf

    def withdraw(*args):
        """Hide a printed fact while the browser is working."""
        ws.db.execute("UPDATE claims SET visibility='hidden' WHERE id=?", (source,))
        return read(*args)

    monkeypatch.setattr(writing, "_read_pdf", withdraw)
    for _ in range(2):
        failed = client.post(url, json=body)
        assert failed.status_code == 409 and failed.json()["error"]["code"] == "facts_changed"
    paper = client.get("/api/v1/documents/" + original["id"]).json()
    assert not paper["can_change_look"] and "no longer shared" in paper["look_blocked"]
    assert ws.documents.list_documents(application_id=app)["total"] == 1


def test_reopen_resumes_saved_cuts_only_until_another_cv_is_used(kept_cv, client):
    """Using an earlier version again supersedes unfinished edits in another window."""
    ws, application, _, path, original, body, use = kept_cv
    copy = client.post(path + "/reopen", json=body).raise_for_status().json()
    second = use(copy["document_id"])
    ws.db.execute(
        """INSERT INTO preparation_runs
        (id,application_id,provider,uses_ai,state,code,inputs_digest,snapshot,proposal,evidence,started_at)
        SELECT 'long',application_id,provider,1,'failed','too_long','again',snapshot,proposal,evidence,?
        FROM preparation_runs WHERE id='draft'""",
        (now(),),
    )
    saved = client.get(path).json()
    assert saved["id"] == "long" and saved["draft_version"] > 1
    add = {
        "run_id": saved["id"],
        "expected_version": saved["draft_version"],
        "action": "add",
        "line_id": "1",
        "words": "Planned routes.",
    }
    saved = client.post(path + "/line", json=add).raise_for_status().json()
    assert saved["code"] == "too_long"
    current = {"document_id": second["id"], "expected_version": second["version"]}
    assert client.post(path + "/reopen", json=current).raise_for_status().json() == saved

    restored = use(original["id"])
    assert restored["previous_id"] == second["id"]
    assert ws.get_application(application)["cv_writing"] is None
    add["expected_version"] = saved["draft_version"]
    assert client.post(path + "/line", json=add).status_code == 409
    current = {"document_id": restored["id"], "expected_version": restored["version"]}
    reopened = client.post(path + "/reopen", json=current).raise_for_status().json()
    assert reopened["reopened"] and reopened["document_id"]
    assert reopened["page"]["jobs"][0]["lines"] == []
    draft = ws.documents.get_document(reopened["document_id"])
    assert draft["files"][0]["sha256"] == original["files"][0]["sha256"]
    client.delete(
        f"/api/v1/documents/{draft['id']}",
        params={"expected_version": draft["version"], "proposed_only": True},
    ).raise_for_status()
    discarded = client.get(path).json()
    assert discarded["state"] == "thrown_away"
    assert discarded.get("page") is None
    assert client.post(path + "/reopen", json=current).json()["document_id"] != draft["id"]
    assert ws.documents.get_document(original["id"]) == original


def test_applied_keeps_the_current_cv_until_the_stamp_is_taken_back(kept_cv, client):
    """Use from a stale window cannot change what was sent."""
    ws, application, _, path, original, body, use = kept_cv
    copy = client.post(path + "/reopen", json=body).raise_for_status().json()
    doc = copy["document_id"]
    sent = ws.update_application(
        application,
        {"expected_version": ws.get_application(application)["version"], "stage": "applied"},
    )
    refused = client.post(
        f"/api/v1/documents/{doc}/use",
        json={"expected_version": ws.documents.get_document(doc)["version"]},
    )
    assert refused.status_code == 409 and "Applied" in refused.json()["error"]["message"]
    assert ws.documents.get_document(doc)["proposed"]
    ws.update_application(
        application, {"expected_version": sent["version"], "stage": "shortlisted"}
    )
    assert use(doc)["previous_id"] == original["id"]


def test_reopen_keeps_the_pdf_and_checks_facts_before_copying(kept_cv, client, agent_token):
    """Only the current CV can be copied, while its facts are still available."""
    ws, _, source, path, original, body, use = kept_cv
    reopen = path + "/reopen"
    assert client.post(reopen, json=body, headers=agent_token["headers"]).status_code == 403
    assert client.post(reopen, json=body | {"expected_version": 1}).status_code == 409
    copy = client.post(reopen, json=body).raise_for_status().json()
    assert copy["document_id"] != original["id"] and not copy["uses_ai"] and copy["reopened"]
    assert copy["page"]["jobs"][0]["lines"] == [] and copy["draft_version"] == 1
    assert client.post(reopen, json=body).json() == copy
    add = {
        "run_id": copy["id"],
        "expected_version": copy["draft_version"],
        "action": "add",
        "line_id": "1",
        "words": "Planned routes.",
    }
    assert client.post(path + "/line", json=add).json()["error"]["code"] == "too_long"
    assert client.get(path).json() == copy
    edited = client.post(path + "/line", json=add).raise_for_status().json()
    assert edited["reopened"]
    latest = use(edited["document_id"])
    assert latest["previous_id"] == original["id"] and "Second PDF" in latest["text"]
    before = client.get(f"/api/v1/documents/{original['id']}").json()["copy_text"]
    after = client.get(f"/api/v1/documents/{latest['id']}").json()["copy_text"]
    assert "Planned routes." not in before
    assert after == before + "\n• Planned routes."
    assert ws.documents.get_document(original["id"]) == original
    assert client.post(reopen, json=body).status_code == 409
    for sql, reason in (
        ("UPDATE claims SET visibility='hidden' WHERE id=?", "no longer shared"),
        ("DELETE FROM claims WHERE id=?", "deleted"),
    ):
        ws.db.execute(sql, (source,))
        refused = client.post(
            reopen, json={"document_id": latest["id"], "expected_version": latest["version"]}
        )
        error = refused.json()["error"]
        assert error["code"] == "facts_changed" and reason in error["message"]
        assert client.get(path).json()["state"] == "used"


@pytest.mark.renderer
def test_the_pdf_keeps_the_job_after_its_last_line_is_taken_out(tmp_path):
    """A person's own words reach the PDF without citations, the removed ones do not."""
    from chai.web.interfaces.preparation import CVEdit

    frozen = facts("en")
    proposal = draft(frozen, "Planned a night route.", ["2.1"])
    page = proposal.page
    job = page.jobs[0]
    edit = CVEdit(
        run_id="draft", expected_version=1, line_id=job.lines[0].id, action="remove", words=None
    )
    writing._change_line(page, edit)
    writing._change_line(
        page,
        edit.model_copy(update={"action": "add", "line_id": "3", "words": "I built a timetable."}),
    )
    text = pdf_text(render.make_pdf(frozen, proposal, tmp_path).pdf)
    assert frozen.entries[1].title in text and "Planned a night route." not in text
    assert "I built a timetable." in text


@pytest.mark.parametrize(
    ("section", "kind", "part", "field"),
    [
        ("jobs", "experience", "experience", "role"),
        ("projects", "project", "projects", "name"),
        ("education", "education", "education", "title"),
        ("education", "course", "certifications", "title"),
        ("education", "award", "awards", "title"),
    ],
)
def test_review_and_print_order_chosen_entries_by_dates_then_snapshot(section, kind, part, field):
    """A running entry leads even when it started earlier and the writer reversed ties."""
    frozen = facts("en")
    page = draft(frozen, "Worked on shipments.", ["2.1"]).page
    for entry, dates in zip(
        frozen.entries[:3],
        [
            CareerDates(kind="period", start="2010", current=True),
            CareerDates(kind="single", start="2024"),
            CareerDates(kind="single", start="2024"),
        ],
        strict=True,
    ):
        entry.kind = kind
        entry.dates = dates
        entry.employment = None
    page.sources.update({str(i): [entry.id] for i, entry in enumerate(frozen.entries[:3], 1)})
    place = page.jobs[0]
    page.jobs = []
    page.projects = []
    page.education = []
    numbers = ["3", "2", "1"]
    if section == "education":
        page.education = numbers
    else:
        setattr(
            page, section, [place.model_copy(update={"entry": n, "lines": []}) for n in numbers]
        )
    saved = page.model_dump_json()
    copy = page.model_dump()
    details = review(frozen, copy, {})
    assert details["sections"][0]["entries"] == ["1", "2", "3"]
    printed = compile_payload(frozen, page)
    assert [row[field] for row in printed[part]] == [entry.title for entry in frozen.entries[:3]]
    assert page.model_dump_json() == saved


@pytest.mark.parametrize("print_pdf", [False, pytest.param(True, marks=pytest.mark.renderer)])
def test_an_upgraded_cv_copies_the_entry_order_of_its_saved_pdf(monkeypatch, tmp_path, print_pdf):
    """A proposal from before date ordering keeps newest start and writer project order."""
    frozen = facts("en")
    older, newer, project = frozen.entries[:3]
    older.dates = CareerDates(kind="period", start="2010", current=True)
    newer.dates = CareerDates(kind="period", start="2019", end="2021")
    project.dates = CareerDates(kind="single", start="2024")
    old_project = project.model_copy(
        update={
            "id": "early-project",
            "title": "Signal Box",
            "highlight_ids": [],
            "dates": CareerDates(kind="single", start="2018"),
        }
    )
    frozen.entries.append(old_project)
    choice = draft(frozen, "Worked on shipments.", ["2.1"], education=())
    page = choice.page
    page.sources["1"] = [older.id]
    page.jobs.append(page.jobs[0].model_copy(update={"entry": "1", "lines": []}))
    number = str(len(frozen.entries))
    page.sources[number] = [old_project.id]
    page.projects.insert(0, page.projects[0].model_copy(update={"entry": number, "lines": []}))
    snapshot = encode({"facts": frozen.model_dump()})
    legacy = choice.model_dump_json(exclude={"entry_order"})
    copied = copy_from(snapshot, legacy)
    assert copied.index(f"\n{newer.title},") < copied.index(f"\n{older.title},")
    assert copied.index(f"\n{old_project.title},") < copied.index(f"\n{project.title},")

    reopened = writing._proposal({"proposal": legacy, "snapshot": snapshot, "revision_id": "pdf"})
    assert copy_from(snapshot, reopened.model_dump_json()) == copied
    details = review(frozen, reopened.page.model_dump(), {}, reopened.entry_order)
    assert [section["entries"] for section in details["sections"]] == [["2", "1"], [number, "3"]]
    if print_pdf:
        pdf = render.make_pdf(frozen, reopened, tmp_path).pdf
        text = pdf_text(pdf)
        assert text.index(f"\n{newer.title},") < text.index(f"\n{older.title},")
        assert text.index(f"\n{old_project.title} ") < text.index(f"\n{project.title} ")

    monkeypatch.setattr(
        "chai.desk.proposal.recency",
        lambda dates: dates and dates.start in {"2018", "2019"} or False,
    )
    copied = copy_from(snapshot, choice.model_dump_json())
    assert copied.index(f"\n{older.title},") < copied.index(f"\n{newer.title},")
    assert copied.index(f"\n{project.title},") < copied.index(f"\n{old_project.title},")
    if print_pdf:
        pdf = render.make_pdf(frozen, choice, tmp_path).pdf
        text = pdf_text(pdf)
        assert text.index(f"\n{older.title},") < text.index(f"\n{newer.title},")
        assert text.index(f"\n{project.title} ") < text.index(f"\n{old_project.title} ")


@pytest.mark.parametrize(
    "look", [None, *(pytest.param(look, marks=pytest.mark.renderer) for look in Look)]
)
@pytest.mark.parametrize("place", ["Bonn", "Kiel"], ids=["moved", "stayed"])
def test_titles_at_one_employer_stand_below_its_name(tmp_path, look, place):
    """Draft, copy and PDF name the employer once, and the place once if it stayed the same."""
    frozen = facts("en")
    older, newer, project = frozen.entries[:3]
    project.job_id = newer.id
    for item, title, company, location, start, end in [
        (older, "Operator", "Elm Works GmbH", "Kiel", "2018", "2020"),
        (newer, "Team lead", "Elm Works", place, "2021", "2024"),
    ]:
        item.title, item.organization, item.location = title, company, location
        item.dates = CareerDates(kind="period", start=start, end=end)
        item.separate = False
        item.employment = "work"
    choice = draft(frozen, "Worked on shipments.", ["2.1"], education=())
    page = choice.page
    page.sources["1"] = [older.id]
    page.jobs.append(page.jobs[0].model_copy(update={"entry": "1", "lines": []}))
    employer, lead, operator = "Elm Works, Kiel", "Team lead", "Operator"
    if place == "Bonn":
        employer, lead, operator = "Elm Works", "Team lead, Bonn", "Operator, Kiel"
    details = review(frozen, page.model_dump(), {})
    assert details["sections"][0]["entries"] == ["2", "3", "1"]
    assert details["group_headings"] == {"2": employer, "3": "Projects"}
    assert details["entry_headings"]["2"] == f"{lead}, 2021 to 2024"
    assert details["entry_headings"]["1"] == f"{operator}, 2018 to 2020"
    saved = choice.model_dump_json()
    snapshot = encode({"facts": frozen.model_dump()})
    text = copy_from(snapshot, saved)
    assert f"\n{employer}\n{lead}, 2021 to 2024\n•" in text
    assert f"\n  Projects\n  {project.title}, " in text
    assert text.index(f"  {project.title}") < text.index(f"\n{operator}, 2018 to 2020\n")
    assert text.count("Elm Works") == 1
    if look:
        text = pdf_text(render.make_pdf(frozen, choice, tmp_path, look).pdf)
        assert f"\n{employer}\n{lead} 2021 to 2024\n•" in text
        assert f"\nProjects\n{project.title} " in text
        assert text.index(f"\n{project.title}") < text.index(f"\n{operator} 2018 to 2020\n")
        assert text.count("Elm Works") == 1
    legacy = frozen.model_dump(exclude={"entries": {"__all__": {"separate"}}})
    text = copy_from(encode({"facts": legacy}), saved)
    assert f"\nTeam lead, Elm Works, {place}, 2021 to 2024\n" in text
    assert "\nOperator, Elm Works GmbH, Kiel, 2018 to 2020\n" in text
    if look:
        text = pdf_text(render.make_pdf(Facts.model_validate(legacy), choice, tmp_path, look).pdf)
        assert f"\nTeam lead, Elm Works, {place} 2021 to 2024\n" in text


def test_a_cv_prints_one_job_with_the_projects_it_was_typed_as(app):
    """The company and title stand once, and both periods stand below as projects."""
    ws = app.state.workspace
    names = {}
    for name, line, start, end in [
        ("Control system", "Put six lines on one control system.", "2022-09", "2024-12"),
        ("Bottling line", "Brought a line into service.", "2021-03", "2022-08"),
    ]:
        dates = CareerDates(kind="period", start=start, end=end)
        key = career_entry(ws.career, "Engineer", organization="Elm Works", dates=dates)
        highlight(ws.career, key, line)
        names[key] = name

    def printed():
        """Every job and project of Profile with all its lines, as the CV lays them out."""
        with ws.db.connect() as conn:
            frozen, *_ = inputs._facts(conn, "en", [])
        empty = "competencies", "skills", "education", "left_out", "questions", "to_send"
        answer = {name: [] for name in empty}
        answer |= {name: {"text": "Engineer.", "facts": []} for name in ("headline", "summary")}
        for part, kind in (("jobs", "experience"), ("projects", "project")):
            answer[part] = [
                {
                    "entry": str(number),
                    "lines": [
                        {"text": line.text, "facts": [f"{number}.1"], "why": ""}
                        for line in frozen.highlights
                        if line.id in entry.highlight_ids
                    ],
                }
                for number, entry in enumerate(frozen.entries, 1)
                if entry.kind == kind
            ]
        page = stored(fresh.from_answer(frozen, {}, answer).model_dump_json()).page
        return compile_payload(frozen, page)

    assert [row["role"] for row in printed()["experience"]] == ["Engineer", "Engineer"]
    items = [
        {"career_id": key, "expected_version": ws.career.get_entry(key)["version"], "title": name}
        for key, name in names.items()
    ]
    join(ws, JobProjects(items=items))
    page = printed()
    [job] = page["experience"]
    assert (job["company"], job["role"]) == ("Elm Works", "Engineer")
    assert job["dates"] == "March 2021 to December 2024" and not job["bullets"]
    assert [(row["name"], row["bullets"]) for row in job["projects"]] == [
        ("Control system", ["Put six lines on one control system."]),
        ("Bottling line", ["Brought a line into service."]),
    ]
    assert not page["projects"]


@pytest.mark.parametrize("print_pdf", [False, pytest.param(True, marks=pytest.mark.renderer)])
@pytest.mark.parametrize(("language", "heading"), [("en", "Projects"), ("de", "Projekte")])
def test_a_project_prints_under_its_job_only_when_both_are_chosen(
    tmp_path, print_pdf, language, heading
):
    """Removing a job from a draft leaves its project under Projects."""
    frozen = facts(language)
    older, newer, project = frozen.entries[:3]
    newer.dates = CareerDates(kind="period", start="2022", current=True)
    older.dates = CareerDates(kind="period", start="2018", end="2020")
    older.title = "Dispatcher"
    project.job_id = newer.id
    choice = draft(frozen, "Planned deliveries.", ["2.1"], education=())
    page = choice.page
    page.sources["1"] = [older.id]
    page.jobs.append(page.jobs[0].model_copy(update={"entry": "1", "lines": []}))
    details = review(frozen, page.model_dump(), {})
    assert details["sections"][0]["entries"] == ["2", "3", "1"]
    assert details["under_jobs"] == ["3"]
    assert not compile_payload(frozen, page)["projects"]
    text = copy_from(encode({"facts": frozen.model_dump()}), choice.model_dump_json())
    assert f"\n  {heading}\n  {project.title}, " in text
    assert text.index(newer.title) < text.index(project.title) < text.index(older.title)
    if print_pdf:
        text = pdf_text(render.make_pdf(frozen, choice, tmp_path).pdf)
        assert f"\n{heading}\n{project.title} " in text
        assert text.index(newer.title) < text.index(project.title) < text.index(older.title)
    page.jobs.pop(0)
    assert compile_payload(frozen, page)["projects"][0]["name"] == project.title
    details = review(frozen, page.model_dump(), {})
    assert not details["under_jobs"] and not details["group_headings"]
