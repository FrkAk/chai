"""Real PDF prints with Chromium, text checks and failures."""

import hashlib
import io
import json
import re
import shutil
import tempfile
from pathlib import Path

import pytest
from PIL import Image
from pypdf import PdfReader

from chai.desk import render as rendering
from chai.desk.cv_text import plain_text
from chai.desk.documents.checks import check
from chai.desk.documents.pdf import pdf_text, read_pdf
from chai.desk.render import Look, RenderFailed, Sources, missing_text, render
from document_fixtures import text_pdf


def sources(language, change=None, max_pages=2):
    """The synthetic CV of one language, its payload optionally changed in place by ``change``."""
    folder = Path(__file__).parents[1] / "fixtures" / "preparation" / language
    payload = json.loads((folder / "payload.json").read_text(encoding="utf-8"))
    if change:
        change(payload)
    return Sources(
        payload=payload,
        max_pages=max_pages,
    )


@pytest.fixture
def state(tmp_path, monkeypatch):
    """An empty state directory; the test must leave it and its own system temp empty."""
    directory = tmp_path / "state"
    directory.mkdir()
    # Short, like the real one: Chromium puts a Unix socket in it.
    scratch = Path(tempfile.mkdtemp())
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    try:
        yield directory
        assert list(directory.iterdir()) == [] and list(scratch.iterdir()) == []
    finally:
        shutil.rmtree(scratch)


def bullet(job, index, text):
    """A payload change replacing one experience bullet."""

    def change(payload):
        payload["experience"][job]["bullets"][index] = text

    return change


@pytest.mark.renderer
@pytest.mark.parametrize(
    ("language", "printed"),
    [
        ("de", ["Universität Rheinaue", "Verkürzung der Abrechnungslaufzeit", "Berufserfahrung"]),
        ("en", ["Rheinaue University", "Cut the billing run", "Work Experience"]),
    ],
)
def test_a_synthetic_cv_renders_to_one_a4_page_with_its_text(state, language, printed):
    """Umlauts and the localized headings survive into the text layer."""
    rendered = render(sources(language), state)
    assert rendered.pages == 1
    assert rendered.sha256 == hashlib.sha256(rendered.pdf).hexdigest()
    page = PdfReader(io.BytesIO(rendered.pdf)).pages[0]
    size = (float(page.mediabox.width), float(page.mediabox.height))
    assert size == pytest.approx((595.28, 841.89), abs=1)  # A4
    text = pdf_text(rendered.pdf)
    assert all(value in text for value in printed)


@pytest.mark.renderer
@pytest.mark.parametrize("look", Look)
@pytest.mark.parametrize("pages", [1, 2], ids=["short", "full"])
@pytest.mark.parametrize("photo", [False, True], ids=["no-photo", "photo"])
def test_each_look_keeps_the_text_contacts_and_one_optional_photo(state, look, pages, photo):
    """Long names, accents and links survive the same reading order in every look."""
    payload = sources("de").payload
    person = payload["candidate"]
    person["name"] = "Çağla Işık Özdemir-Schönberger von der Mühlenstraße"
    person["portfolio"] = {"url": "https://example.org/work", "display": "example.org/work"}
    if pages == 2:
        payload["experience"] *= 6
    payload["volunteering"] = []
    payload["certifications"] = []
    payload["awards"] = []
    for project in payload["projects"]:
        project["badge"] = "2024"
        project["bullets"] = [project.pop("description")]
    picture = io.BytesIO()
    if photo:
        Image.new("RGB", (72, 72), "teal").save(picture, format="PNG")
    result = render(Sources(payload, pages, look, picture.getvalue() or None), state)
    reading = read_pdf(result.pdf)
    assert result.pages == pages
    assert not check(reading, len(result.pdf), "cv", person)
    alone = {part.strip() for part in re.split(r"[•\n]", reading.text)}
    assert alone.issuperset(payload["competencies"])
    # The copy has a comma before the dates, which stand apart in the PDF.
    printed, expected = (re.sub(r"[\s,]", "", text) for text in (reading.text, plain_text(payload)))
    assert printed == expected
    printed = PdfReader(io.BytesIO(result.pdf)).pages
    assert len(printed[0].images) == int(photo)
    assert all(not page.images for page in printed[1:])
    links = {note.get_object()["/A"]["/URI"] for note in printed[0]["/Annots"]}
    assert links == {"tel:+41000000000", "mailto:" + person["email"], person["portfolio"]["url"]}


@pytest.mark.renderer
def test_a_volunteer_location_that_wraps_inside_a_word_can_print(state):
    """Keep the complete place when the PDF wraps it across lines."""
    place = (
        "Willow-Creek-Neighborhood-Repair-Center-Emergency-Equipment-and-"
        "Community-Donation-Collection-Warehouse-North"
    )
    payload = {
        "lang": "en",
        "candidate": {"name": "Lea Grünwald"},
        "sections": {"volunteering": "Volunteering"},
        "volunteering": [
            {
                "role": "Repair helper",
                "company": "Wrenwheel",
                "context": "Wrenwheel",
                "location": place,
                "dates": "January 2024",
                "bullets": [],
            }
        ],
    }
    text = pdf_text(render(Sources(payload, 1), state).pdf)
    assert place not in text
    assert place in text.replace("\n", "")


@pytest.mark.renderer
def test_the_cv_reads_in_plain_lines(state):
    """A scanner finds one line per fact, in reading order; no commas around missing values."""

    def change(payload):
        """One job without a place, and a degree without a year."""
        del payload["experience"][1]["location"]
        del payload["education"][1]["year"]

    lines = pdf_text(render(sources("en", change), state).pdf).splitlines()
    expected = [
        "Mara Grünwald",
        "Senior Backend Engineer",
        "+41 00 000 00 00, mara.gruenwald@example.org, Cologne, Germany",
        "• Python • Go",
        "• PostgreSQL • Kafka",
        "• FastAPI • Kubernetes",
        "Senior Backend Engineer, Rheinfracht Logistik GmbH, Cologne 2021-2026",
        "Backend Engineer, Zahlwerk Süd AG 2019-2021",
        "Timetable Checker",
        "M.Sc. Computer Science, Rheinaue University, 2019",
        "B.Sc. Business Informatics, Düsselaue University of Applied Sciences",
        "Spoken: German (native), English (fluent)",
    ]
    assert [line for line in lines if line in expected] == expected


def left_edges(pdf):
    """Each piece of text with its distance from the left edge of the page."""
    found = []

    def visit(text, outer, inner, font, size):
        """Combine both matrices, since Chromium scales the page."""
        found.append((text.strip(), outer[0] * inner[4] + outer[4]))

    for page in PdfReader(io.BytesIO(pdf)).pages:
        page.extract_text(visitor_text=visit)
    return found


LONG_TITLE = (
    "Deputy head of production planning, maintenance and continuous improvement in the south"
)


def employers(language, words):
    """Titles at one employer, jobs with projects and without lines. Two pages in every look."""
    sections = {"de": {"experience": "Berufserfahrung", "projects": "Projekte"}}.get(language, {})
    role, long, place, project, line = words

    def title(number, name, **more):
        """One numbered title or project with its own dates."""
        dates = f"{2000 + number}" + f"-{2001 + number}" * (number % 2)
        return {"role": f"{name} {number}", "dates": dates, "bullets": [line] * 3} | more

    def projects(*numbers):
        """Projects of one job."""
        rows = [title(number, project) for number in numbers]
        return [row | {"name": row["role"], "badge": row["dates"]} for row in rows]

    jobs = []
    for start in range(10, 70, 10):
        jobs += [
            title(start, role, employer=[f"Elm Works {start}", place], context=""),
            title(start + 1, long, employer=[], context="", projects=projects(start + 2)),
            title(start + 3, role, context="Birch Packaging", location=place, bullets=[]),
            title(start + 4, long, context="Alder Dairy", projects=projects(start + 5, start + 6)),
        ]
    return {
        "lang": language,
        "candidate": {"name": "Lea Grünwald"},
        "sections": {"other": "Other"} | sections,
        "experience": jobs,
        "other": [{"title": place, "org": role, "dates": "1999", "lines": [line]}],
        "skills": [{"items": [place]}],
    }


@pytest.mark.renderer
@pytest.mark.parametrize("look", Look)
@pytest.mark.parametrize(
    ("language", "words"),
    [
        ("en", ("Engineer", LONG_TITLE, "Munich", "Packing line", "Trained 20 operators.")),
        ("de", ("Köchin", LONG_TITLE, "Köln", "Großküche", "Übergab die Küche.")),
        ("el", ("Μηχανικός", LONG_TITLE, "Αθήνα", "Γραμμή", "Εκπαίδευσε ομάδα.")),
    ],
)
def test_dates_are_read_beside_their_title_in_every_look(state, look, language, words):
    """The company comes first, then each title with its dates, then its lines, on every page."""
    payload = employers(language, words)
    result = render(Sources(payload, 9, look), state)
    assert result.pages > 1
    text = " ".join(pdf_text(result.pdf).split())
    heading = payload["sections"].get("projects", "Projects")
    start = 0
    for job in payload["experience"]:
        fields = [job["context"], job.get("location")]
        line = ", ".join(filter(None, [job["role"], *fields]))
        expected = [f"{', '.join(job.get('employer', []))} {line} {job['dates']}".strip()]
        if projects := job.get("projects"):
            expected.append(f"{heading} {projects[0]['name']} {projects[0]['badge']}")
            expected += [f"{item['name']} {item['badge']}" for item in projects[1:]]
        for part in expected:
            assert part in text[start:]
            start = text.index(part, start) + len(part)
    assert "1999" in text[start:]


@pytest.mark.renderer
@pytest.mark.parametrize("look", Look)
def test_dates_end_at_the_right_edge(state, look):
    """Dates of one length start alike, on every page and below titles of any length."""
    words = ("Engineer", LONG_TITLE, "Munich", "Packing line", "Trained 20 operators.")
    found = left_edges(render(Sources(employers("en", words), 9, look), state).pdf)
    dates = [item for item in found if re.fullmatch(r"\d{4}(-\d{4})?", item[0])]
    assert len(dates) == 43
    years, periods = ([x for text, x in dates if len(text) == length] for length in (4, 9))
    assert max(years) - min(years) < 1 and max(periods) - min(periods) < 1
    assert 595 * 0.8 < periods[0] < years[0] < 595 * 0.9


@pytest.mark.renderer
@pytest.mark.parametrize("look", Look)
def test_long_dates_stay_whole_and_on_the_page(state, look):
    """A title and a company that wrap leave the dates on one line."""
    dates = "September 2019 to September 2022"
    job = {"role": LONG_TITLE, "context": "Birchpackaging" * 9, "location": "Munich"}
    payload = {
        "candidate": {"name": "Lea Grünwald"},
        "experience": [job | {"dates": dates, "bullets": ["Trained 20 operators."] * 2}],
    }
    pdf = render(Sources(payload, 1, look), state).pdf
    assert dates in pdf_text(pdf)
    [left] = [x for text, x in left_edges(pdf) if text == dates]
    assert 595 * 0.6 < left < 595 * 0.7


@pytest.mark.renderer
def test_no_heading_stands_alone_at_the_foot_of_a_page(state):
    """A company, a title and the word above projects go to the next page with their lines."""
    jobs = []
    for number in range(150):
        lines = ["Trained 20 operators."] * (number % 4 + 1)
        project = {"name": "Packing line", "badge": "2022", "bullets": lines}
        lead = {"employer": ["Elm Works"], "role": "Team lead", "dates": "2023", "bullets": lines}
        cook = {"employer": [], "role": "Cook", "dates": "2021", "projects": [project]}
        jobs += [lead, cook]
    payload = {"candidate": {"name": "Lea Grünwald"}, "experience": jobs}
    pdf = render(Sources(payload, 99), state).pdf
    feet = [page.extract_text().splitlines()[-1] for page in PdfReader(io.BytesIO(pdf)).pages]
    assert len(feet) > 30
    assert [foot for foot in feet if not foot.startswith("•")] == []


@pytest.mark.renderer
@pytest.mark.parametrize("section", ["experience", "projects", "other"])
def test_entries_without_lines_fill_the_page(state, section):
    """They may part at the foot of a page instead of moving to the next one together."""
    payload = {
        "candidate": {"name": "Lea Grünwald"},
        "sections": {"other": "Other"},
        "experience": [{"role": "Team lead", "bullets": ["Trained 20 operators."] * 30}],
    }
    key = {"experience": "role", "projects": "name", "other": "title"}[section]
    payload[section] = payload.get(section, []) + [{key: f"Cook {n}"} for n in range(20)]
    pages = PdfReader(io.BytesIO(render(Sources(payload, 2), state).pdf)).pages
    assert ["Cook 0\n" in page.extract_text() for page in pages] == [True, False]
    assert "Cook 19" in pages[1].extract_text()


@pytest.mark.parametrize(
    "lost", ["Elm Works", "Munich", "Team lead", "2021", "Projects", "Packing line", "2022", "1999"]
)
def test_each_part_of_a_grouped_entry_is_missed(lost):
    """The name above the titles and the word above the projects count as much as the titles."""
    payload = {
        "candidate": {"name": "Lea"},
        "sections": {"other": "Other"},
        "experience": [
            {
                "employer": ["Elm Works", "Munich"],
                "role": "Team lead",
                "context": "",
                "dates": "2021",
                "bullets": ["Led ten people"],
                "projects": [
                    {"name": "Packing line", "badge": "2022", "bullets": ["Projects done"]}
                ],
            }
        ],
        "other": [{"title": "Jury", "dates": "1999"}],
    }
    lines = ["Lea", "Work Experience", "Elm Works", "Munich", "Team lead", "2021"]
    lines += ["Led ten people", "Projects", "Packing line", "2022", "Projects done"]
    lines += ["Other", "Jury", "1999"]
    assert missing_text(text_pdf(*lines), payload) == []
    lines.remove(lost)
    assert missing_text(text_pdf(*lines), payload)


@pytest.mark.renderer
def test_copied_lines_match_the_printer(state):
    """Compare short lines before page wrapping can split a word."""
    bullets = [
        "Gal·la Mir · intel·ligència • L·L l · l",
        "Łódź, İzmir, München, São Paulo, Dvořák",
        "Write to _mara_@example.org or _team@example.org_.",
        "https://example.org/_docs_/a_b and docs\\_draft_\\cv",
        "**Bold** and _two words_, snake_case, 2 * 3, *literal*",
        "A**_title_**B and team@_mail_.example.org",
        "“Quotes” ‘here’… 2020–2024 — €50 → £40 ← ¥30 ↑ A ↓ B",
        "A\u200bB\u200cC\u200dD\u2060E\ufeffF\u00a0G",
    ]
    payload = {
        "lang": "de",
        "candidate": {
            "name": "Gal·la Mir",
            "title": "Engineer",
            "email": "_mara_@example.org",
            "location": "Zürich – West",
        },
        "sections": {"experience": "Berufserfahrung"},
        "experience": [
            {
                "role": "_Engineer",
                "company": "Ferry_",
                "context": "Ferry_",
                "location": "Bern",
                "dates": "2025",
                "bullets": bullets,
            }
        ],
        "competencies": [],
        "projects": [],
        "volunteering": [],
        "education": [],
        "certifications": [],
        "awards": [],
        "skills": [],
    }
    pdf = render(Sources(payload, 1), state).pdf
    copied = plain_text(payload).replace("Bern, 2025", "Bern 2025")
    assert copied.split() == pdf_text(pdf).split()
    assert missing_text(pdf, {"candidate": {"name": "Gal | la Mir"}}) == ["Gal | la Mir"]


@pytest.mark.renderer
def test_links_stand_beside_the_other_contacts(state):
    """They can be pressed, a long one stays inside the page, and their digits are no claims."""
    links = {
        "linkedin": "example.org/in/mara-gruenwald-900",
        "github": "example.com/example-mara",
        "portfolio": "example.org/" + "work-samples-" * 12,
    }

    def change(payload):
        """Three links, as the CV of a run gets them."""
        for key, shown in links.items():
            payload["candidate"][key] = {"url": f"https://{shown}", "display": shown}

    rendered = render(sources("en", change), state)
    assert rendered.pages == 1
    text = "".join(pdf_text(rendered.pdf).split())
    assert all(shown in text for shown in links.values())
    [page] = PdfReader(io.BytesIO(rendered.pdf)).pages
    pressed = [note.get_object() for note in page["/Annots"]]
    assert {f"https://{shown}" for shown in links.values()} <= {
        note["/A"]["/URI"] for note in pressed
    }
    assert all(float(note["/Rect"][2]) <= float(page.mediabox.width) - 40 for note in pressed)


@pytest.mark.renderer
def test_the_printer_keeps_the_words_of_a_saved_cv(state):
    """Print the saved wording and titles without a second source document."""
    page = sources("en")
    page.payload["summary"] = "Passionate about reliable payment systems."
    page.payload["experience"][0]["role"] = "Payment systems engineer"
    text = pdf_text(render(page, state).pdf)
    assert page.payload["summary"] in text and "Payment systems engineer" in text


@pytest.mark.renderer
@pytest.mark.parametrize("look", Look)
def test_a_cv_over_its_page_budget_fails_and_leaves_no_pdf(state, look):
    """A draft that exceeds the budget must stay out of storage."""

    payload = sources("en").payload
    payload["projects"] *= 20 if look == Look.COMPACT else 12
    with pytest.raises(RenderFailed) as failed:
        render(Sources(payload, 1, look), state)
    assert failed.value.reason == "page_overflow"


@pytest.mark.renderer
def test_the_text_layer_check_names_what_the_pdf_lacks(state):
    """Checked against the rendered bytes, not the HTML."""
    rendered = render(sources("en"), state)
    payload = sources("en", bullet(1, 0, "Ran the payments on-call rotation")).payload
    assert missing_text(rendered.pdf, payload) == ["Ran the payments on-call rotation"]
    payload = sources("en").payload
    payload["projects"] = [{"name": "Timetable Checker", "bullets": ["Wrote the GTFS parser"]}]
    assert missing_text(rendered.pdf, payload) == ["Wrote the GTFS parser"]
    with pytest.raises(RenderFailed) as failed:
        missing_text(b"%PDF-1.7 broken", payload)
    assert failed.value.reason == "no_output"


def test_competencies_that_run_together_are_reported():
    """A reader of the text takes two without a bullet between them for one."""
    payload = {"candidate": {"name": "Lea"}, "competencies": ["Python APIs", "On-call duty"]}
    for row, missing in [
        ("• Python APIs • On-call duty", []),
        ("• Python APIs On-call duty", ["On-call duty"]),
        ("Python APIs On-call duty", ["Python APIs", "On-call duty"]),
    ]:
        assert missing_text(text_pdf("Lea", "Core Competencies", row), payload) == missing


def test_missing_award_fields_and_skill_lines_are_reported():
    """A missing issuer, date or skill is visible even if the award title survived."""
    payload = {
        "candidate": {"name": "Lea"},
        "sections": {"awards": "Auszeichnungen", "skills": "Kenntnisse"},
        "awards": [{"title": "Lehrpreis", "org": "Nordkreis", "year": "2025"}],
        "skills": [{"items": "Staplerschein"}, {"items": ["Deutsch B1", "Englisch B2"]}],
    }
    assert missing_text(
        text_pdf(
            "Lea",
            "Nordkreis 2025",
            "Auszeichnungen",
            "Lehrpreis",
            "Kenntnisse",
            "Erste Hilfe 2025",
            "Deutsch B1",
        ),
        payload,
    ) == ["Nordkreis", "2025", "Staplerschein", "Englisch B2"]
    assert missing_text(text_pdf("Lea"), payload) == [
        "Auszeichnungen",
        "Lehrpreis",
        "Nordkreis",
        "2025",
        "Kenntnisse",
        "Staplerschein",
        "Deutsch B1",
        "Englisch B2",
    ]


@pytest.mark.parametrize("with_skills", [False, True])
def test_an_award_must_match_the_whole_claim(with_skills):
    """A nomination changes the claim even when every expected word survives."""
    payload = {
        "candidate": {"name": "Lea"},
        "sections": {"awards": "Auszeichnungen"},
        "awards": [{"title": "Lehrpreis", "org": "Nordkreis", "year": "2025"}],
    }
    tail = ["Nordkreis, 2025"]
    if with_skills:
        payload["skills"] = [{"items": ["C", "C++"]}]
        tail += ["Skills", "C, C++"]
    assert missing_text(text_pdf("Lea", "Auszeichnungen", "Lehrpreis,", *tail), payload) == []
    pdf = text_pdf("Lea", "Auszeichnungen", "Lehrpreis (nominiert),", *tail)
    assert missing_text(pdf, payload) == [
        "Expected Auszeichnungen to read Lehrpreis, Nordkreis, 2025."
    ]


def test_an_award_named_skills_is_not_the_skills_heading():
    """The heading after the award's whole line starts the skills."""
    payload = {
        "candidate": {"name": "Lea"},
        "sections": {"awards": "Awards"},
        "awards": [{"title": "Skills", "org": "Nordkreis", "year": "2019 to now"}],
        "skills": [{"items": "German (B2)"}],
    }
    pdf = text_pdf("Lea", "Awards", "Skills, Nordkreis,", "2019 to now", "Skills", "German (B2)")
    assert missing_text(pdf, payload) == []


@pytest.mark.parametrize(
    "wrong",
    [
        "Prize B, North Fund, 2025",
        "Prize A, North Funds, 2025",
        "Prize A, North Fund, 2026",
        "Prize A, 2025",
        "Prize A, North Fund, 2025 (nominee)",
        "North Fund, Prize A, 2025",
        "Prize A, NorthFund, 2025",
    ],
)
def test_an_award_requires_the_exact_values_in_order(wrong):
    """Every value of the award's line counts, and nothing may be added to it."""
    payload = {
        "candidate": {"name": "Lea"},
        "sections": {"awards": "Awards"},
        "awards": [{"title": "Prize A", "org": "North Fund", "year": "2025"}],
    }
    assert missing_text(text_pdf("Lea", "Awards", wrong), payload)


def test_a_summary_cannot_stand_in_for_the_skills_section():
    """The heading and the skill may both occur earlier in the document."""
    payload = {
        "candidate": {"name": "Lea"},
        "summary": "Language skills include English B2",
        "skills": [{"items": "English B2"}],
    }
    pdf = text_pdf("Lea", payload["summary"])
    assert missing_text(pdf, payload) == ["Skills", "English B2"]


def test_a_project_name_cannot_stand_in_for_a_later_section():
    """A heading and a skill in a project still need to appear after the certificates."""
    payload = {
        "candidate": {"name": "Lea"},
        "summary": "Skills taught in German (B2).",
        "projects": [{"name": "Skills", "bullets": ["Taught in German (B2)"]}],
        "sections": {"awards": "Awards"},
        "skills": [{"items": "German (B2)"}],
    }
    earlier = ["Lea", payload["summary"], "Projects", "Skills", "Taught in German (B2)"]
    assert missing_text(text_pdf(*earlier), payload) == ["Skills", "German (B2)"]
    assert missing_text(text_pdf(*earlier, "Skills"), payload) == ["German (B2)"]
    assert missing_text(text_pdf(*earlier, "Skills", "German (B2)"), payload) == []
    earlier += ["Certifications", "First aid"]
    payload["certifications"] = [{"title": "First aid"}]
    payload["awards"] = [{"title": "Teaching Award"}]
    pdf = text_pdf(*earlier, "Awards", "Teaching Award", "Skills", "German (B2)")
    assert missing_text(pdf, payload) == []
    pdf = text_pdf(*earlier, "Awards", "Teaching Awards", "Skills", "German (B2)")
    assert missing_text(pdf, payload) == ["Teaching Award"]


def test_an_award_and_the_next_heading_can_share_a_name():
    """The award still needs its own text ahead of the actual skills heading."""
    payload = {
        "candidate": {"name": "Lea"},
        "sections": {"awards": "Awards"},
        "awards": [{"title": "Skills"}],
        "skills": [{"items": "German (B2)"}],
    }
    assert missing_text(text_pdf("Lea", "Awards", "Skills", "Skills", "German (B2)"), payload) == []
    assert missing_text(text_pdf("Lea", "Awards", "Skills", "German (B2)"), payload) == ["Skills"]


@pytest.mark.parametrize("email", ["skills@example.org", "lea@example.org"])
def test_the_headline_and_project_cannot_replace_the_skills_heading(email):
    """Only the project name under Projects counts as the project name."""
    payload = {
        "candidate": {"name": "Lea", "title": "Skills", "email": email},
        "projects": [{"name": "Skills", "bullets": []}],
        "skills": [{"items": "German (B2)"}],
    }
    earlier = ["Lea", "Skills", email, "Projects", "Skills"]
    assert missing_text(text_pdf(*earlier, "German (B2)"), payload) == ["Skills", "German (B2)"]
    assert missing_text(text_pdf(*earlier, "Skills", "German (B2)"), payload) == []


def test_a_longer_license_cannot_stand_in_for_the_selected_skill():
    """The complete skill must match even when a longer license starts with the same words."""
    license_name = "Fahrerlaubnis Klasse C"
    payload = {"candidate": {"name": "Lea"}, "skills": [{"items": license_name}]}
    assert missing_text(text_pdf("Lea", "Skills", license_name), payload) == []
    assert missing_text(text_pdf("Lea", "Skills", license_name + " + E"), payload) == [
        f"Expected Skills to read {license_name}."
    ]
    payload["skills"] = [{"items": [license_name, "Deutsch B2"]}]
    wrapped = text_pdf("Lea", "Skills", "Fahrerlaubnis", "Klasse C + E, Deutsch B2")
    assert missing_text(wrapped, payload) == [
        f"Expected Skills to read {license_name}, Deutsch B2."
    ]


@pytest.mark.parametrize("other", ["CE", "C1", "C+E"])
def test_a_skill_must_match_the_whole_qualification(other):
    """A license may wrap across lines, and the next skill may share its line."""
    payload = {
        "candidate": {"name": "Lea"},
        "sections": {"skills": "Kenntnisse"},
        "skills": [{"items": ["Fahrerlaubnis Klasse C", "Deutsch B2"]}],
    }
    wrapped = text_pdf("Lea", "Kenntnisse", "Fahrerlaubnis", "Klasse C, Deutsch B2")
    assert missing_text(wrapped, payload) == []
    pdf = text_pdf("Lea", "Kenntnisse", "Fahrerlaubnis", f"Klasse {other}, Deutsch B2")
    assert missing_text(pdf, payload) == ["Fahrerlaubnis Klasse C"]


def test_categories_and_array_items_wrap_before_the_consent():
    """A missing category or extra text changes the requested list even with all items present."""
    payload = {
        "candidate": {"name": "Lea"},
        "sections": {"skills": "Kenntnisse"},
        "skills": [{"category": "Nachweise", "items": ["Fahrerlaubnis Klasse C", "Deutsch B2"]}],
        "consent": "Nur für diese Stelle.",
    }
    earlier = ["Lea", "Kenntnisse"]
    consent = payload["consent"]
    wrapped = text_pdf(*earlier, "Nachweise: Fahrerlaubnis", "Klasse C, Deutsch B2", consent)
    assert missing_text(wrapped, payload) == []
    expected = ["Expected Kenntnisse to read Nachweise: Fahrerlaubnis Klasse C, Deutsch B2."]
    wrong = text_pdf(*earlier, "Nachweise: Fahrerlaubnis", "Klasse C + E, Deutsch B2", consent)
    assert missing_text(wrong, payload) == expected
    no_category = text_pdf(*earlier, "Fahrerlaubnis Klasse C, Deutsch B2", consent)
    assert missing_text(no_category, payload) == expected


@pytest.mark.renderer
def test_typography_the_pdf_prints_in_ascii_still_counts_as_printed(state):
    """Chai prints German quotes, dashes and the euro sign in plain ASCII."""
    new = "Betreuung von 2 Werkstudierenden im „Plattform“-Team – Budget in €"
    run = sources("de", bullet(0, 2, new))
    assert render(run, state).pages == 1


@pytest.mark.renderer
def test_a_job_without_bullets_renders(state):
    """A role can have a heading alone."""
    run = sources("de", lambda payload: payload["experience"][1].pop("bullets"))
    assert render(run, state).pages == 1


@pytest.mark.renderer
def test_a_missing_chromium_fails_the_render(state, tmp_path, monkeypatch):
    """A browser cache without Playwright's Chromium fails at the PDF step."""
    monkeypatch.delenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH", raising=False)
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path))
    with pytest.raises(RenderFailed) as failed:
        render(sources("en"), state)
    assert failed.value.reason == "browser_missing"


@pytest.mark.renderer
def test_a_step_past_its_timeout_is_killed(state, monkeypatch):
    """The timeout expires before the browser can print."""
    monkeypatch.setattr(rendering, "STEP_TIMEOUT", 0.001)
    with pytest.raises(RenderFailed) as failed:
        render(sources("en"), state)
    assert failed.value.reason == "timeout"


def test_without_a_browser_nothing_runs(state, tmp_path, monkeypatch):
    """No known browser, and an explicit missing binary both fail before a run."""
    monkeypatch.setattr("chai.assistant.browser.INSTALLED", {})
    monkeypatch.delenv("PLAYWRIGHT_BROWSERS_PATH", raising=False)
    monkeypatch.delenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH", raising=False)
    with pytest.raises(RenderFailed) as failed:
        render(sources("en"), state)
    assert failed.value.reason == "browser_missing"
    monkeypatch.setenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH", str(tmp_path / "chrome"))
    with pytest.raises(RenderFailed) as failed:
        render(sources("en"), state)
    assert failed.value.reason == "browser_missing"


@pytest.mark.renderer
def test_printing_without_node_keeps_markup_literal(state, tmp_path, monkeypatch):
    """Foreign text stays visible, even where a link or a tag would be active in HTML."""
    monkeypatch.setenv("PATH", str(tmp_path))
    payload = {
        "lang": "tr",
        "candidate": {
            "name": "Çağla Işık",
            "portfolio": {"url": "javascript:alert(1)", "display": "Łódź & Tromsø"},
        },
        "summary": '<script>print()</script> <img src="https://example.org/a">',
    }
    pdf = render(Sources(payload, 1), state).pdf
    page = PdfReader(io.BytesIO(pdf))
    assert page.metadata.title == "Çağla Işık - CV"
    assert not page.pages[0].get("/Annots")
    assert "Łódź & Tromsø" in pdf_text(pdf) and payload["summary"] in pdf_text(pdf)


def test_no_run_root_is_left_when_the_temp_directory_cannot_be_made(state, monkeypatch):
    """The run root goes with the render that made it, even when the next directory fails."""
    made = []

    def mkdtemp(*args, **kwargs):
        """The real mkdtemp for the run root, a full disk for the temp directory."""
        if made:
            raise OSError("No space left on device")
        made.append(real(*args, **kwargs))
        return made[0]

    real = tempfile.mkdtemp
    monkeypatch.setattr(tempfile, "mkdtemp", mkdtemp)
    monkeypatch.setenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH", "/bin/sh")
    with pytest.raises(OSError):
        render(sources("en"), state)
    assert made


def test_the_browser_gets_only_the_paper_and_private_folders(state, monkeypatch):
    """Check the markup and the child environment even when the browser fails."""
    monkeypatch.setenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH", "/bin/sh")
    monkeypatch.setenv("CHAI_TOKEN", "private")

    def fail(command, env, root, prompt, timeout, *, limit):
        """Inspect the inputs at the process boundary."""
        assert set(env) == {"HOME", "TMPDIR", "LANG", "PATH"}
        assert Path(env["TMPDIR"]).resolve().is_relative_to(root.resolve())
        assert root.stat().st_mode & 0o077 == 0
        html = (root / "paper.html").read_text()
        assert "default-src 'none'" in html
        assert "<b>&lt;img&gt;</b> and <i>work</i>" in html
        raise OSError("browser unavailable")

    monkeypatch.setattr(rendering, "execute", fail)
    with pytest.raises(RenderFailed, match="Could not start"):
        render(sources("en", bullet(0, 0, "**<img>** and _work_")), state)


def test_a_word_can_wrap_in_every_section():
    """Only the printer's line break can interrupt a word."""
    word = "state-of-the-art"
    payload = {
        "candidate": {"name": "Lea", "title": word},
        "summary": word,
        "competencies": [word],
        "experience": [{"company": "A", "role": "A", "bullets": [word]}],
        "projects": [{"name": word}],
        "volunteering": [{"role": "B", "context": "C", "dates": "2025", "bullets": [word]}],
        "sections": {"other": "Other", "awards": "Awards"},
        "other": [{"title": word}],
        "education": [{"title": word}],
        "certifications": [{"title": word}],
        "interests": [word],
        "awards": [{"title": word}, {"title": "Skills"}],
        "skills": [{"items": [word]}],
        "consent": word,
    }
    split = ["state-of-the-", "art"]
    lines = [
        "Lea",
        *split,
        *split,
        "Core Competencies",
        "• state-of-the-",
        "art",
        "Work Experience",
        "A",
        *split,
        "Projects",
        *split,
        "Volunteering",
        "B, C, 2025",
        *split,
    ]
    for title in ("Other", "Education", "Certifications", "Publications", "Awards"):
        lines.extend([title, *split])
    lines.extend(["Skills", "Skills", *split, *split])
    assert missing_text(text_pdf(*lines), payload) == []


@pytest.mark.parametrize(
    "lines",
    [
        ("real-", "time", "north"),
        ("real-", "north", "south"),
        ("real-", "time", "south", "north"),
        ("real", "time", "north", "south"),
    ],
)
def test_a_break_cannot_hide_a_missing_or_reordered_claim(lines):
    """The hyphen and both lines after it must survive in order."""
    payload = {
        "candidate": {"name": "Lea"},
        "sections": {"other": "Other"},
        "other": [{"title": "real-time", "lines": ["north", "south"]}],
    }
    assert missing_text(text_pdf("Lea", "Other", *lines), payload)


@pytest.mark.renderer
def test_the_plain_copy_keeps_the_letters_of_a_wrapped_address(state):
    """The same letters survive composition, ligatures and invisible formatting."""
    address = "https://example.org/" + "a" * 160
    line = "Pru\u0308f\u00adstand real\u2011time e\ufb03cient a\u200eb\u200f"
    payload = {
        "candidate": {"name": "Lea", "title": line},
        "summary": address,
        "competencies": [],
        "experience": [],
        "projects": [],
        "volunteering": [],
        "education": [],
        "certifications": [],
        "awards": [],
        "skills": [],
    }
    pdf = render(Sources(payload, 1), state).pdf
    text = pdf_text(pdf)
    assert address not in text and address in text.replace("\n", "")
    assert "Prüfstand real-time efficient ab" in text
    assert plain_text(payload) == f"Lea\nPrüfstand real-time efficient ab\n\n{address}"
    payload["summary"] += "b"
    assert missing_text(pdf, payload) == [address + "b"]


def test_wrapped_headings_still_occupy_whole_lines():
    """Headings can wrap between or inside words and lose a variation selector."""
    payload = {
        "candidate": {"name": "Lea"},
        "sections": {
            "other": "Selected work",
            "awards": "Local honors",
            "skills": "Tech\ufe0fnical skills",
        },
        "other": [{"title": "Repair"}],
        "awards": [{"title": "Medal"}],
        "skills": [{"items": ["Python"]}],
    }
    lines = ["Lea", "Selected", "work", "Repair", "Local", "honors", "Medal"]
    assert missing_text(text_pdf(*lines, "Tech", "nical skills", "Python"), payload) == []
    assert missing_text(text_pdf(*lines, "More Tech", "nical skills", "Python"), payload)
    assert missing_text(text_pdf(*lines, "Tech", "nical skills Python"), payload)
    project = {"candidate": {"name": "Lea"}, "projects": [{"name": "Repair"}]}
    assert missing_text(text_pdf("Lea", "Repair"), project) == []


def test_emphasis_cannot_cross_skill_or_award_fields():
    """Literal underscores in separate fields survive both print and copy."""
    payload = {
        "candidate": {"name": "Lea", "title": ""},
        "sections": {"awards": "Awards", "skills": "Skills"},
        "competencies": [],
        "experience": [],
        "projects": [],
        "volunteering": [],
        "education": [],
        "certifications": [],
        "awards": [{"title": "_Prize", "org": "Fund_", "year": "2025"}],
        "skills": [{"items": ["_Bool", "class_"]}],
    }
    lines = ["Lea", "Awards", "_Prize, Fund_, 2025", "Skills", "_Bool, class_"]
    assert missing_text(text_pdf(*lines), payload) == []
    assert plain_text(payload).split() == " ".join(lines).split()
    assert missing_text(text_pdf(*lines[:-1], "Bool, class"), payload)
    assert missing_text(text_pdf("Lea", "Awards", "Prize, Fund, 2025", *lines[-2:]), payload)
