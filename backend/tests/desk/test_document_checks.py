"""File and contact checks on finished PDFs, including REST and MCP reads."""

import hashlib
import io
import logging
import time

import pytest
from pypdf import PdfReader, PdfWriter
from pypdf.generic import NameObject, StreamObject

from chai.actors import OWNER, acting_as, token_actor
from chai.career import EntryCreate, ProfileUpdate
from chai.career.models import CareerReview
from chai.demo import seed_demo
from chai.desk.documents import pdf
from chai.desk.documents.checks import check
from chai.desk.documents.pdf import Reading
from corpus_fixtures import CORPUS, personas, postings
from document_fixtures import PDF, SOURCE, pdf_revision, source_revision, tex, text_pdf, upload
from doubles import Clock
from web.test_owner_fields import ok, rest

AGENT = token_actor("synthetic", "Synthetic agent", "agent", "interactive")
JOB = {
    "title": "Platform Engineer",
    "company": "Fernhill Mobility",
    "location": "Berlin",
    "posting": "We are looking for an engineer. You know Kubernetes and Terraform, and you will "
    "run our services on AWS for 30 cities. Experience with the tools of our team is a plus.",
}
PROFILE = {
    "name": "Robin Muster",
    "email": "robin.muster@example.org",
    "phone": "+49 221 000 4471",
    "location": "Köln",
}


def test_file_checks():
    """Unreadable, empty and partial files say nothing about missing contacts."""

    def codes(reading, size=1):
        """Return the checks for one CV."""
        return [item["code"] for item in check(reading, size, "cv", PROFILE)]

    assert codes(Reading(None)) == ["unreadable"]
    assert codes(Reading("")) == ["no_text"]
    assert codes(Reading("Robin", cut=True), 2_500_001) == ["text_cut", "large_file"]
    assert codes(Reading("Robin"), 2_500_000) == ["email_missing", "phone_missing"]


def test_a_letter_needs_only_the_email():
    """A phone number is optional in a letter, even with one in Profile."""
    assert (
        check(Reading(PROFILE["email"] + " Team player with 99 projects."), 1, "letter", PROFILE)
        == []
    )
    assert [item["code"] for item in check(Reading("Hello"), 1, "letter", PROFILE)] == [
        "email_missing"
    ]


@pytest.mark.parametrize(
    ("field", "recorded", "text", "there"),
    [
        ("email", "robin-muster@example.org", "robin-\nmuster@example.org", True),
        ("email", "robin.muster@example.org", "robin.mus-\nter@example.org", True),
        ("email", "robin.muster@example.org", "r.muster@example.org", False),
        ("phone", "+49 30 00000", "(030) 000-00", True),
        ("phone", "030 00000", "+49 (0)30 000 00", True),
        ("phone", "0049 211 000 4471", "+49 211 / 000 44 71", True),
        ("phone", "+49 211 000 4471", "0221 / 000 44 71", False),
        ("phone", "+49 211 000 4471", "0211 000 44715", False),
        ("phone", "+44 20 0000 4471", "+44 20 0000 4471", True),
    ],
)
def test_a_contact_is_found_however_it_is_written(field, recorded, text, there):
    """A missing contact names the value to check."""
    profile = {"email": "", "phone": "", field: recorded}
    found = check(Reading(text), 1, "cv", profile)
    assert [item["code"] for item in found] == ([] if there else [f"{field}_missing"])
    assert all(item["message"].endswith(f"Check that it is there: {recorded}") for item in found)


@pytest.mark.parametrize("persona_id", personas())
def test_contacts_across_the_corpus(app, client, persona_id):
    """Read contact details in German and English CVs across five layouts."""
    persona = personas()[persona_id]
    app.state.career.update_profile(
        ProfileUpdate(expected_version=1, **persona.profile.model_dump())
    )
    job = app.state.workspace.ingest_job(JOB)
    application = app.state.workspace.create_application({"job_id": job["id"]})
    data = (CORPUS / "personas" / persona_id / "cv.pdf").read_bytes()
    cv = pdf_revision(app.state.documents, client.put, application["id"], data=data)
    assert app.state.documents.finished_pdf(cv["id"])["checks"] == []


def test_the_demo_documents_leave_nothing_to_look_at(app):
    """The sample PDFs include the contact details from the demo profile."""
    seed_demo(app)
    documents, named = app.state.documents, {}
    for document in documents.list_documents()["items"]:
        found = documents.finished_pdf(document["id"])["checks"]
        named.setdefault(document["kind"], []).extend(item["message"] for item in found)
    assert named == {"cv": [], "letter": []}


@pytest.fixture
def setup(app):
    """An application, and a career of one visible job and one with a tool of its own."""
    workspace, career = app.state.workspace, app.state.career
    job = workspace.ingest_job(JOB)
    application = workspace.create_application({"job_id": job["id"]})
    career.update_profile(ProfileUpdate(expected_version=1, **PROFILE))
    fields = {
        "kind": "experience",
        "dates": {"kind": "period", "start": "2019-03", "end": "2023-05"},
    }
    shown = career.create_entry(
        EntryCreate(title="Backend Engineer", organization="Zahlwerk GmbH", **fields)
    )
    other = career.create_entry(
        EntryCreate(
            title="Night Auditor", organization="Hotel Polder", skills=["GraphQL"], **fields
        )
    )
    return application["id"], shown["id"], other["id"]


LINES = [
    "robin.muster@example.org 0221 0004471",
    "Backend Engineer, Zahlwerk GmbH 03/2019 - 05/2023",
    "Team player with GraphQL and 99 projects. E D U C A T I O N",
]


def hide(app, entry_id):
    """Hide an entry from agents."""
    item = {"type": "entry", "id": entry_id, "expected_version": 1, "visibility": "hidden"}
    app.state.career.review_facts(CareerReview(items=[item]))


def test_an_agent_learns_nothing_of_a_hidden_entry(app, client, setup):
    """Neither caller gets questions about missing entries, names, numbers or wording."""
    application_id, shown, other = setup
    documents = app.state.documents
    cv = pdf_revision(
        documents, client.put, application_id, data=text_pdf(*LINES), career_ids=[shown, other]
    )
    hide(app, other)
    owner = documents.finished_pdf(cv["id"])["checks"]
    assert owner == []
    with acting_as(AGENT):
        agent = documents.finished_pdf(cv["id"])["checks"]
    assert agent == owner
    with acting_as(OWNER):
        app.state.career.delete_entry(other, 2)
    with acting_as(AGENT):
        assert documents.finished_pdf(cv["id"])["checks"] == agent


def test_rest_and_mcp_return_the_checks_of_one_document_only(app, mcp, setup, owner_token):
    """Both read the same findings on a finished CV or letter; lists and creates have none, a
    revision without its PDF has null, and Ready does not depend on them."""
    application_id, shown, _ = setup
    documents, put = app.state.documents, mcp.client.put
    data = text_pdf(PROFILE["email"], "Terraform on AWS")
    cv = pdf_revision(documents, put, application_id, data=data, career_ids=[shown])

    def read(path):
        """A REST read by the owner."""
        return rest(mcp, owner_token, "GET", path).json()

    finding = {
        "code": "phone_missing",
        "message": "Could not find your phone number in the text. Check that it is there: "
        + PROFILE["phone"],
    }
    # MCP omits null fields, including the absent PDF excerpt.
    assert read(f"/documents/{cv['id']}")["checks"] == [finding | {"line": None}]
    assert ok(mcp.call("documents_get", {"document_id": cv["id"]}))["checks"] == [finding]
    (listed,) = read("/documents?summary=false")["items"]
    assert "checks" not in cv and "checks" not in listed
    pdf_revision(documents, put, application_id, "letter")
    assert app.state.workspace.get_application(application_id)["ready"] is True
    for fields in (
        {"kind": "answers", "content": {"tools": "GraphQL"}},
        {"kind": "cv", "pdf": {"name": "cv.pdf", "size": 9}},
    ):
        made = documents.create_document({"application_id": application_id, **fields})
        assert read(f"/documents/{made['id']}")["checks"] is None


def test_without_profile_contacts_only_the_file_is_checked(app, client):
    """A person who has recorded nothing yet hears about the file alone."""
    job = app.state.workspace.ingest_job(JOB)
    application = app.state.workspace.create_application({"job_id": job["id"]})
    cv = pdf_revision(app.state.documents, client.put, application["id"], data=text_pdf(*LINES))
    assert app.state.documents.finished_pdf(cv["id"])["checks"] == []


def test_the_machine_reading_stands_beside_the_source(app, mcp, setup, owner_token, token):
    """A revision with a source also returns what a machine reads in its PDF, bounded; one read
    from its PDF does not repeat it."""
    application_id, shown, _ = setup
    documents, put = app.state.documents, mcp.client.put
    made = source_revision(
        documents, put, application_id, text="Source only wording.", pdf=False, career_ids=[shown]
    )
    source = hashlib.sha256(tex("Source only wording.")).hexdigest()
    data = text_pdf("PDF only wording.", *["Backend Engineer at Zahlwerk GmbH"] * 700)
    assert upload(documents, put, made["id"], "cv.pdf", data, "application/pdf", source).is_success
    path = f"/documents/{made['id']}"
    read = rest(mcp, owner_token, "GET", path).json()
    assert read["text"] == "Source only wording."
    assert next(f for f in read["files"] if f["media_type"] == "application/pdf")["pdf_pages"] == 1
    assert read["pdf_text"]["text"].startswith("PDF only wording.\nBackend Engineer")
    assert (len(read["pdf_text"]["text"]), read["pdf_text"]["cut"]) == (20_000, True)
    assert (
        ok(mcp.call("documents_get", {"document_id": made["id"]}))["pdf_text"] == read["pdf_text"]
    )
    alone = pdf_revision(documents, put, application_id, "letter", data=text_pdf("Hello"))
    assert documents.finished_pdf(alone["id"])["pdf_text"] is None


def test_page_count_includes_pages_without_text(app, client, setup):
    """The preview can turn to the second page even when it has no text."""
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(text_pdf("Robin Muster"))))
    writer.add_blank_page()
    data = io.BytesIO()
    writer.write(data)
    made = pdf_revision(app.state.documents, client.put, setup[0], data=data.getvalue())
    read = client.get(f"/api/v1/documents/{made['id']}").json()
    assert read["files"][0]["pdf_pages"] == 2


def test_an_unreadable_pdf_is_never_hidden_by_its_source(app, client, setup):
    """The source's text does not stand in for a PDF that cannot be opened."""
    made = source_revision(app.state.documents, client.put, setup[0], text=SOURCE)
    assert made["text_from"] == "tex"
    read = app.state.documents.finished_pdf(made["id"])
    assert read["pdf_pages"] is None
    files = client.get(f"/api/v1/documents/{made['id']}").json()["files"]
    assert all("pdf_pages" not in file for file in files)
    assert [item["code"] for item in read["checks"]] == ["unreadable"] and read["pdf_text"] is None


def emoji_pdf():
    """A PDF whose font reads A as half of a character pair and B as a whole one."""
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(text_pdf("AB"))))
    names = StreamObject()
    names.set_data(b"1 beginbfchar <41> <D83D> endbfchar 1 beginbfchar <42> <D83DDE00> endbfchar")
    font = writer.pages[0]["/Resources"]["/Font"]["/F1"]
    font[NameObject("/ToUnicode")] = writer._add_object(names)
    data = io.BytesIO()
    writer.write(data)
    return data.getvalue()


@pytest.mark.parametrize("source", [True, False])
def test_half_a_character_in_a_pdf_never_fails_the_read(app, client, setup, source):
    """Half a pair is replaced and a whole emoji kept, beside a source and stored without one."""
    documents, data = app.state.documents, emoji_pdf()
    if source:
        made = source_revision(documents, client.put, setup[0], text="Hello", pdf=False)
        digest = hashlib.sha256(tex("Hello")).hexdigest()
        sent = upload(documents, client.put, made["id"], "cv.pdf", data, "application/pdf", digest)
        assert sent.status_code == 200
    else:
        made = pdf_revision(documents, client.put, setup[0], data=data)
    read = client.get(f"/api/v1/documents/{made['id']}")
    assert read.status_code == 200 and read.json()["complete"] is True
    text = read.json()["pdf_text"]["text"] if source else read.json()["text"]
    assert text == "\ufffd\U0001f600"


@pytest.mark.parametrize("for_import", [False, True])
def test_pdf_time_limit_between_pages(monkeypatch, for_import):
    """An expensive page may finish but no further page starts after twenty seconds."""
    clock = Clock()
    monkeypatch.setattr(pdf, "monotonic", clock)
    writer = PdfWriter()
    for line in ("Nurse", "Ward", "Training"):
        writer.append(io.BytesIO(text_pdf(line)))
    data = io.BytesIO()
    writer.write(data)
    page = type(writer.pages[0])
    extract = page.extract_text

    def slow_extract(self):
        """Advance the clock as each real page finishes."""
        clock.advance(10)
        return extract(self)

    monkeypatch.setattr(page, "extract_text", slow_extract)
    assert pdf.read_pdf(data.getvalue(), for_import=for_import) == Reading(
        "Nurse\nWard", cut=True, timed_out=True, pages=3
    )
    assert clock.elapsed == 20
    assert pdf.pdf_text(data.getvalue()) is None


def test_pdf_failure_log(caplog):
    """Only finished documents record an exception type, without file content."""
    with caplog.at_level(logging.INFO):
        assert pdf.read_pdf(b"%PDF-1.4\nprivate") == Reading(None)
    assert caplog.messages == ["No text from a PDF (PdfStreamError)."]


def test_a_broken_encrypted_or_long_pdf_never_fails_the_read(monkeypatch):
    """What pypdf cannot open gives no text; a long text is cut at the bounds, and says so."""
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(text_pdf("Robin Muster"))))
    writer.encrypt("synthetic", algorithm="RC4-128")
    encrypted = io.BytesIO()
    writer.write(encrypted)
    for data in (PDF, text_pdf("Robin")[:80], encrypted.getvalue()):
        assert pdf.read_pdf(data) == Reading(None)
    pages = PdfWriter()
    for _ in range(3):
        pages.append(io.BytesIO(text_pdf("Robin Muster")))
    data = io.BytesIO()
    pages.write(data)
    assert pdf.read_pdf(data.getvalue()).cut is False
    monkeypatch.setattr(pdf, "MAX_PAGES", 2)
    assert pdf.read_pdf(data.getvalue()) == Reading("Robin Muster\nRobin Muster", cut=True, pages=3)
    monkeypatch.setattr(pdf, "MAX_CHARACTERS", 5)
    assert pdf.read_pdf(data.getvalue()) == Reading("Robin", cut=True, pages=3)


@pytest.mark.performance
def test_a_large_record_is_read_within_its_budget(app, client, setup):
    """200 entries and 2,000 highlights: 210 ms on a laptop (2026-12), times six as in
    test_performance_budgets.py."""
    application_id, shown, _ = setup
    sentence = " ".join(posting.posting for posting in postings("technik"))[:150]
    with app.state.workspace.db.transaction() as conn:
        for number in range(200):
            conn.execute(
                "INSERT INTO knowledge(id,kind,title,narrative,created_at,updated_at) "
                "VALUES(?,'project',?,?,'','')",
                (f"entry{number}", f"Project {number}", sentence * 5),
            )
            conn.executemany(
                "INSERT INTO claims(id,knowledge_id,text,created_at,updated_at) VALUES(?,?,?,'','')",
                [(f"line{number}-{n}", f"entry{number}", f"{n} {sentence}") for n in range(10)],
            )
    data = (CORPUS / "personas/technik/cv.pdf").read_bytes()
    cv = pdf_revision(
        app.state.documents, client.put, application_id, data=data, career_ids=[shown]
    )
    started = time.perf_counter()
    assert client.get(f"/api/v1/documents/{cv['id']}").json()["checks"]
    assert time.perf_counter() - started < 1.3


def test_time_cut_pdf_is_retried_on_a_later_read(app, client, setup, monkeypatch):
    """Temporary machine load must not persist a fragment or mark the PDF unreadable."""
    writer = PdfWriter()
    for line in ("Chef", "Bakery"):
        writer.append(io.BytesIO(text_pdf(line)))
    data = io.BytesIO()
    writer.write(data)
    docs = app.state.documents
    with monkeypatch.context() as slow:
        slow.setattr(pdf, "MAX_SECONDS", 0)
        made = pdf_revision(docs, client.put, setup[0], data=data.getvalue())
        assert made["text"] is None
    assert docs.get_document(made["id"])["text"] == "Chef\nBakery"
