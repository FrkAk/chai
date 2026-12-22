"""The demo's documents follow the demo's own writing rules, and its PDFs print the
letters of scripts/demo_papers.py and facts of the demo's own person."""

import importlib.util
import re
from io import BytesIO
from pathlib import Path

import pytest
from pypdf import PdfReader

from chai.demo import seed_demo
from chai.demo.records import FILES

ROOT = Path(__file__).resolve().parents[3]
SPEC = importlib.util.spec_from_file_location("demo_papers", ROOT / "scripts/demo_papers.py")
demo_papers = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(demo_papers)
PAPERS = ("demo-cv", *demo_papers.LETTERS)


def words(text):
    return re.findall(r"[a-z0-9']+", text.lower())


def printed(name):
    """The words of a committed PDF, which is one page long."""
    (page,) = PdfReader(BytesIO((FILES / f"{name}.pdf").read_bytes())).pages
    return words(page.extract_text())


def runs(tokens):
    """Every five words in a row."""
    return {tuple(tokens[i : i + 5]) for i in range(len(tokens) - 4)}


@pytest.mark.parametrize("name", demo_papers.LETTERS)
def test_a_demo_letter_is_short_and_its_pdf_prints_it(name):
    _role, company, _city, letter = demo_papers.LETTERS[name]
    assert len(words(letter)) < 200
    text = " ".join(printed(name))
    for part in (company, letter, "Deniz Kaya"):
        assert " ".join(words(part)) in text


def test_the_demo_cv_shows_the_demos_person_and_checked_lines_only(app):
    seed_demo(app)
    text = " ".join(printed("demo-cv"))
    lines = app.state.workspace.db.all("SELECT text FROM claims WHERE approved")
    assert lines
    entries = ("Zahlwerk GmbH", "Rollfeld Logistik", "Reliable deployment workflow, 2023")
    for part in ("Deniz Kaya", *entries, *(x["text"] for x in lines)):
        assert " ".join(words(part)) in text


def test_the_checks_find_nothing_in_the_papers_of_a_ready_application(client, app):
    seed_demo(app)
    ready = client.get("/api/v1/applications", params={"stage": "ready"}).json()["items"]
    assert len(ready) == 3
    for item in ready:
        documents = client.get(
            "/api/v1/documents", params={"application_id": item["id"], "current": True}
        ).json()["items"]
        assert {document["kind"] for document in documents} == {"cv", "letter"}
        for document in documents:
            checks = client.get(f"/api/v1/documents/{document['id']}").json()["checks"]
            assert checks == [], (item["job"]["company"], document["kind"])


def test_hidden_highlights_appear_in_no_document_and_freightwise_has_a_brief(app):
    seed_demo(app)
    db = app.state.workspace.db
    used = set().union(*(runs(printed(name)) for name in PAPERS))
    hidden = db.all("SELECT text FROM claims WHERE NOT approved")
    assert hidden
    for row in hidden:
        assert not runs(words(row["text"])) & used, row["text"]
    briefs = db.all(
        "SELECT n.body FROM notes n JOIN jobs j ON j.id=n.job_id WHERE j.company='Freightwise' "
        "AND n.author='agent:Claude Code' AND n.pinned_at IS NULL"
    )
    assert any(row["body"].startswith("Interview brief:") for row in briefs)
