"""The name a CV, a letter or another file is saved under."""

import pytest

from chai.desk.documents import UploadReservation
from chai.desk.documents.names import paper_name
from document_fixtures import PDF, pdf_revision, source_revision


@pytest.mark.parametrize(
    ("person", "company", "name"),
    [
        ("Ada Example", "Company", "Ada_Example_Company_CV.pdf"),
        ("Jörg Müßig-Änders", "Öko Straße GmbH", "Joerg_Muessig-Aenders_Oeko_Strasse_CV.pdf"),
        # The same letters, taken apart into a letter and a mark.
        ("Jo\u0308rg", "O\u0308ko", "Joerg_Oeko_CV.pdf"),
        ("IŞIL YILDIZ", "ÖRNEK", "ISIL_YILDIZ_OERNEK_CV.pdf"),
        ("Işıl Yıldız", "İyi Örnek", "Isil_Yildiz_Iyi_Oernek_CV.pdf"),
        ("Zoë Čapková", "Łódź Ærlig Søren", "Zoe_Capkova_Lodz_Aerlig_Soren_CV.pdf"),
        ("Ада Андрей", "例会社", "Ада_Андрей_例会社_CV.pdf"),
        ("Conor O’Brien", "Mother's Oven", "Conor_OBrien_Mothers_Oven_CV.pdf"),
        ("Ada", "Example GmbH & Co. KG", "Ada_Example_CV.pdf"),
        ("Ada", "Example S.p.A.", "Ada_Example_CV.pdf"),
        ("Ada", "Example, Inc.", "Ada_Example_CV.pdf"),
        ("Ada", "Research & Trade – North", "Ada_Research_Trade_North_CV.pdf"),
        # No path, no control character, no mark that turns the text around.
        ("../../Ada", "C:\\Example/..\r\nX: 1", "Ada_C_Example_X_1_CV.pdf"),
        ("Ada\u202e\u200b\x00", '"Example"; %41', "Ada_Example_41_CV.pdf"),
        ("Ada", "- Example -", "Ada_Example_CV.pdf"),
        ("", "Example", "Example_CV.pdf"),
        ("Ada", "", "Ada_CV.pdf"),
        ("Ada", "***", "Ada_CV.pdf"),
        ("", "", "CV.pdf"),
    ],
)
def test_a_cv_is_named_after_the_person_and_the_company(person, company, name):
    assert paper_name(person, company, "cv") == name


@pytest.mark.parametrize(
    ("company", "kept"),
    [
        ("Example " * 5, "Example_Example_Example_Example_Example"),
        (
            "Institute for Synthetic Weather and Invented Clouds",
            "Institute_for_Synthetic_Weather_and",
        ),
        ("x" * 60, "x" * 40),
    ],
)
def test_a_long_company_ends_after_a_word(company, kept):
    assert paper_name("Ada", company, "letter") == f"Ada_{kept}_Letter.pdf"


def saved_as(client, file):
    """The Content-Disposition of ``file`` when it is opened."""
    return client.get(f"/api/v1/files/{file['id']}/content").headers["content-disposition"]


@pytest.fixture
def application(app):
    workspace = app.state.workspace
    workspace.set_settings("profile", {"name": "Ada Example"})
    job = workspace.ingest_job(
        {"title": "Synthetic baker", "company": "例 GmbH", "posting": "Bake bread."}
    )
    return workspace.create_application({"job_id": job["id"]})


def test_an_opened_and_a_downloaded_paper_have_the_same_name(app, client, application):
    documents = app.state.documents
    cv = pdf_revision(documents, client.put, application["id"])["files"][0]
    names = "filename=\"Ada_Example___CV.pdf\"; filename*=UTF-8''Ada_Example_%E4%BE%8B_CV.pdf"
    assert saved_as(client, cv) == "inline; " + names
    grant = documents.reserve_download(cv["id"])
    for url, headers in (
        (f"/api/v1/files/{cv['id']}/content?inline=false", {}),
        (grant["url"], grant["headers"]),
    ):
        response = client.get(url, headers=headers)
        assert response.headers["content-disposition"] == "attachment; " + names
    # The record keeps the name the file came with.
    assert cv["name"] == "cv.pdf"
    letter = pdf_revision(documents, client.put, application["id"], "letter")["files"][0]
    assert saved_as(client, letter).endswith("_Letter.pdf")


def cv_for(app, client, job):
    """``job`` saved over HTTP, and a CV made for it."""
    app.state.workspace.set_settings("profile", {"name": "Ada"})
    job = client.post("/api/v1/jobs", json={"title": "Baker"} | job).json()
    made = app.state.workspace.create_application({"job_id": job["id"]})
    return job, pdf_revision(app.state.documents, client.put, made["id"])["files"][0]


@pytest.mark.parametrize(
    ("job", "name"),
    [
        ({}, "Ada_CV.pdf"),
        ({"url": "https://jobs.example.org/1"}, "Ada_CV.pdf"),
        ({"url": "https://jobs.example.org:8443/1", "source_key": "url:http://["}, "Ada_CV.pdf"),
        # Not the way the host is written, so somebody stated it.
        (
            {"url": "https://ovens.example.test/1", "company": "Ovens.example.test"},
            "Ada_Ovens_example_test_CV.pdf",
        ),
        (
            {"url": "https://jobs.ovens.example.test/1", "company": "ovens.example.test"},
            "Ada_ovens_example_test_CV.pdf",
        ),
        # Nothing tells this name from the stand-in.
        ({"url": "https://ovens.example.test/1", "company": "ovens.example.test"}, "Ada_CV.pdf"),
    ],
)
def test_what_stands_in_for_a_company_is_no_part_of_the_name(app, client, job, name):
    _, cv = cv_for(app, client, job)
    assert f'filename="{name}"' in saved_as(client, cv)


@pytest.mark.parametrize("url", ["", "https://jobs.example.org/1"])
def test_a_stand_in_is_known_after_the_address_changed(app, client, url):
    job, cv = cv_for(app, client, {"url": url})
    for change, name in (
        ({"url": "https://careers.ovens.example.test/2"}, "Ada_CV.pdf"),
        # A correction holds, also when it is the name of the host.
        ({"company": "careers.ovens.example.test"}, "Ada_careers_ovens_example_test_CV.pdf"),
    ):
        version = client.get(f"/api/v1/jobs/{job['id']}").json()["version"]
        changed = client.patch(
            f"/api/v1/jobs/{job['id']}", json=change | {"expected_version": version}
        )
        assert changed.status_code == 200, changed.text
        assert f'filename="{name}"' in saved_as(client, cv)


def test_other_files_keep_their_own_name(app, client, application):
    documents = app.state.documents
    revision = source_revision(documents, client.put, application["id"])
    source = next(file for file in revision["files"] if file["name"].endswith(".tex"))
    assert 'filename="document.tex"' in saved_as(client, source)
    grant = documents.reserve_upload(
        UploadReservation(
            owner_type="job",
            owner_id=application["job_id"],
            name='the "ad" 100%.pdf',
            size=len(PDF),
            media_type="application/pdf",
        )
    )
    ad = client.put(grant["url"], headers=grant["headers"], content=PDF).json()
    assert saved_as(client, ad) == (
        "inline; filename=\"the _ad_ 100_.pdf\"; filename*=UTF-8''the%20%22ad%22%20100%25.pdf"
    )
