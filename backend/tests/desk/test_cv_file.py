"""Owner-only, local text extraction before any career import."""

import asyncio
import io
import logging
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from pypdf import PdfReader, PdfWriter, Transformation

from chai.desk.documents import files
from document_fixtures import text_pdf

URL = "/api/v1/career/import/file"
OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
WORD = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE = "http://schemas.openxmlformats.org/package/2006"
MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml"


def package(parts):
    """Build a compressed Word package in memory."""
    data = io.BytesIO()
    with ZipFile(data, "w", ZIP_DEFLATED) as archive:
        for path, content in parts.items():
            archive.writestr(path, content)
    return data.getvalue()


def word(body, *, main="document.xml", headers=(), footers=(), **extras):
    """Build the Word package, its content types and the section's running heads."""
    overrides = [f'<Override PartName="/word/{main}" ContentType="{MIME}.document.main+xml"/>']
    references, links = [], []
    for kind, root, parts in (("header", "hdr", headers), ("footer", "ftr", footers)):
        for i, part in enumerate(parts, 1):
            name = f"{kind}{i}.xml"
            variant = ("first", "default", "even")[i - 1]
            extras[f"word/{name}"] = f'<w:{root} xmlns:w="{WORD}">{part}</w:{root}>'
            overrides.append(f'<Override PartName="/word/{name}" ContentType="{MIME}.{kind}+xml"/>')
            links.append(f'<Relationship Id="{kind}{i}" Type="{REL}/{kind}" Target="{name}"/>')
            references.append(f'<w:{kind}Reference w:type="{variant}" r:id="{kind}{i}"/>')
    return package(
        {
            "[Content_Types].xml": (
                f'<Types xmlns="{PACKAGE}/content-types">'
                '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                f"{''.join(overrides)}</Types>"
            ),
            "_rels/.rels": (
                f'<Relationships xmlns="{PACKAGE}/relationships">'
                f'<Relationship Id="main" Type="{REL}/officeDocument" Target="word/{main}"/></Relationships>'
            ),
            f"word/_rels/{main}.rels": f'<Relationships xmlns="{PACKAGE}/relationships">{"".join(links)}</Relationships>',
            f"word/{main}": (
                f'<w:document xmlns:w="{WORD}" xmlns:r="{REL}"><w:body>{body}'
                f"<w:sectPr>{''.join(references)}<w:titlePg/></w:sectPr></w:body></w:document>"
            ),
            **extras,
        }
    )


def paragraph(text):
    """One Word paragraph with a single run."""
    return f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>"


def pdf(writer):
    """Serialize a synthetic PDF."""
    data = io.BytesIO()
    writer.write(data)
    return data.getvalue()


def test_pdf_columns_and_scan(app, client, caplog):
    """Keep both columns in stream order and identify pages without text."""
    writer = PdfWriter()
    page = writer.add_blank_page(612, 792)
    for x, lines in [(0, ("Nurse", "Night shifts")), (250, ("Training", "First aid"))]:
        column = PdfReader(io.BytesIO(text_pdf(*lines))).pages[0]
        page.merge_transformed_page(column, Transformation().translate(x, 0))
    writer.add_blank_page(612, 792)
    db = app.state.workspace.db
    before = db.one("SELECT count(*) AS n FROM events")["n"]
    with caplog.at_level(logging.INFO):
        response = client.post(URL, content=pdf(writer))
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {
        "text": "Nurse\nNight shifts\nTraining\nFirst aid",
        "empty_pages": [2],
        "cut": False,
    }
    assert "Night shifts" not in caplog.text
    assert db.one("SELECT count(*) AS n FROM events")["n"] == before
    for table in ("knowledge", "blobs", "files"):
        assert db.one(f"SELECT count(*) AS n FROM {table}")["n"] == 0


@pytest.mark.parametrize(
    "file,expected",
    [
        (text_pdf("Mira Linden", "Cloud Architect"), "[name]\nCloud Architect"),
        (
            text_pdf("Cloud Architect", "Mira Linden", "Python 3"),
            "Cloud Architect\n[name]\nPython 3",
        ),
        (text_pdf("Mira Linden | Cloud Architect"), "[name] | Cloud Architect"),
        (text_pdf("Cloud Architect | Mira Linden"), "Cloud Architect | [name]"),
        (text_pdf("MIRA LINDEN", "Cloud Architect"), "[name]\nCloud Architect"),
        (text_pdf("Mira", "Linden", "Cloud Architect"), "[name]\n\nCloud Architect"),
        (text_pdf("MIRA", "LINDEN", "Cloud Architect"), "[name]\n\nCloud Architect"),
        (
            word(paragraph("Cloud Architect"), headers=[paragraph("Mira Linden")]),
            "[name]\nCloud Architect",
        ),
        (
            word(
                paragraph("Cloud Architect") + paragraph("Python") * 9,
                footers=[paragraph("Mira Linden")],
            ),
            "Cloud Architect\n" + "Python\n" * 9 + "[name]",
        ),
    ],
    ids=[
        "first",
        "title",
        "together",
        "reversed",
        "capitals",
        "split",
        "split capitals",
        "header",
        "footer",
    ],
)
def test_a_first_cv_shows_any_name_still_in_the_copy(client, file, expected):
    """The reader can put the name on either side of the title or outside the body."""
    text = client.post(URL, content=file).raise_for_status().json()["text"]
    prepare = "/api/v1/career/import/prepare"
    preview = client.post(prepare, json={"text": text}).raise_for_status().json()
    lines = preview["sent"].split("\n")
    assert preview["review"] == [number for number, line in enumerate(lines, 1) if line]
    if preview["name"].title() == "Mira Linden":
        assert preview["sent"] == expected
    corrected = client.post(prepare, json={"text": text, "name": "Mira Linden"})
    assert corrected.raise_for_status().json()["sent"] == expected


def test_docx_order(client):
    """Read the header, list, table cells and footer once in order, ignoring other parts."""
    body = (
        "<w:p><w:pPr><w:numPr/></w:pPr><w:r><w:t>Elektro</w:t></w:r>"
        "<w:r><w:t>technik</w:t><w:br/><w:t>Prüfung</w:t></w:r></w:p>"
        f"<w:tbl><w:tr><w:tc>{paragraph('2022')}</w:tc>"
        f"<w:tc>{paragraph('München')}{paragraph('Elektrikerin')}</w:tc></w:tr></w:tbl>"
    )
    data = word(
        body,
        headers=[paragraph("İpek Işık")],
        footers=[paragraph("Fußzeile")],
        **{"word/comments.xml": paragraph("omit")},
    )
    assert client.post(URL, content=data).json() == {
        "text": "İpek Işık\nElektrotechnik\nPrüfung\n2022\nMünchen\nElektrikerin\nFußzeile",
        "cut": False,
        "empty_pages": [],
    }


def test_text_box(client):
    """Word stores the same sidebar in a modern shape and a VML fallback."""
    box = f"<w:txbxContent>{paragraph('Kenntnisse')}{paragraph('Schaltschrankbau')}</w:txbxContent>"
    shape = "http://schemas.microsoft.com/office/word/2010/wordprocessingShape"
    body = f"""
    <w:p><w:r><w:t>Jonas Beispiel</w:t></w:r>
    <w:r><mc:AlternateContent xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"
        xmlns:wps="{shape}" xmlns:v="urn:schemas-microsoft-com:vml"
        xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
        xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">
      <mc:Choice Requires="wps"><w:drawing><wp:inline><a:graphic><a:graphicData uri="{shape}">
        <wps:wsp><wps:txbx>{box}</wps:txbx></wps:wsp>
      </a:graphicData></a:graphic></wp:inline></w:drawing></mc:Choice>
      <mc:Fallback><w:pict><v:rect><v:textbox>{box}</v:textbox></v:rect></w:pict></mc:Fallback>
    </mc:AlternateContent></w:r><w:r><w:t>Elektriker</w:t></w:r></w:p>"""
    assert client.post(URL, content=word(body)).json()["text"] == (
        "Jonas Beispiel\nKenntnisse\nSchaltschrankbau\nElektriker"
    )


def test_tracked_move(client):
    """Only the new location of a moved run contributes visible text."""
    run = "<w:r><w:t>Ward nurse</w:t></w:r>"
    body = (
        f'<w:p><w:moveFrom w:id="1" w:author="Example">{run}</w:moveFrom></w:p>'
        f'{paragraph("Training")}<w:p><w:moveTo w:id="2" w:author="Example">{run}</w:moveTo></w:p>'
    )
    assert client.post(URL, content=word(body)).json()["text"] == "Training\nWard nurse"


def test_run_separators(client):
    """Keep nonbreaking hyphens and both kinds of run tabs, ignoring tab stops."""
    body = paragraph("Ausbildung") + (
        '<w:p><w:pPr><w:tabs><w:tab w:val="left" w:pos="720"/></w:tabs></w:pPr>'
        "<w:r><w:t>2015</w:t><w:noBreakHyphen/><w:t>2018</w:t><w:tab/><w:t>Pflege</w:t>"
        '<w:ptab w:alignment="right" w:relativeTo="margin" w:leader="none"/><w:t>Köln</w:t></w:r></w:p>'
    )
    assert (
        client.post(URL, content=word(body)).json()["text"] == "Ausbildung\n2015-2018\tPflege\tKöln"
    )


def test_header_variants(client):
    """First, default and even pages share contact lines. Keep repetitions in the body."""
    name, email = paragraph("İpek Işık"), paragraph("ipek@example.org")
    data = word(
        paragraph("Engineer") * 2,
        headers=[name + paragraph("Berlin"), name, name],
        footers=[email, email + paragraph("Seite 2"), email],
    )
    assert client.post(URL, content=data).json()["text"] == (
        "İpek Işık\nBerlin\nEngineer\nEngineer\nipek@example.org\nSeite 2"
    )


def test_named_main_part(client):
    """The package identifies the document even with a nonstandard file name."""
    data = word(paragraph("Engineer"), main="document2.xml", **{"word/document.xml": "unused"})
    assert client.post(URL, content=data).json()["text"] == "Engineer"


def test_worker(client, monkeypatch):
    """Neither file parser runs on the event loop."""

    def read(data):
        """Check the worker context before parsing."""
        with pytest.raises(RuntimeError, match="no running event loop"):
            asyncio.get_running_loop()
        return files.CVText(text="Engineer", cut=False, empty_pages=[])

    monkeypatch.setattr(files, "cv_text", read)
    assert client.post(URL, content=b"CV").json()["text"] == "Engineer"


def test_bounds(app, client):
    """Apply the shared byte limit even on streams and return reviewable text only."""
    data = word(paragraph("ü" * 100001))
    result = client.post(URL, content=data).json()
    assert result["cut"] and result["text"] == "ü" * 100000
    writer = PdfWriter()
    for _ in range(51):
        writer.add_blank_page(612, 792)
    result = client.post(URL, content=pdf(writer)).json()
    assert result == {"text": "", "empty_pages": list(range(1, 51)), "cut": True}
    app.state.documents.max_file_bytes = len(data)
    assert client.post(URL, content=data).is_success
    assert client.post(URL, content=iter([data, b"x"])).status_code == 413


def test_protected(client):
    """An encrypted CV is different from a scan."""
    writer = PdfWriter()
    writer.append(io.BytesIO(text_pdf("Engineer")))
    writer.encrypt("synthetic")
    assert client.post(URL, content=pdf(writer)).json()["error"]["code"] == "cv_protected"


def test_pdf_without_open_password(client):
    """A PDF with editing restrictions opens normally without a password."""
    writer = PdfWriter()
    writer.append(io.BytesIO(text_pdf("Engineer")))
    writer.encrypt("", owner_password="synthetic", algorithm="AES-128")
    assert client.post(URL, content=pdf(writer)).json()["text"] == "Engineer"


@pytest.mark.parametrize("prefix", [b"\xef\xbb\xbf\n", b" " * 1023], ids=["bom", "last"])
def test_pdf_preamble(client, prefix):
    """A PDF header can begin anywhere in the first KiB of a CV import."""
    response = client.post(URL, content=prefix + text_pdf("Nurse"))
    assert response.json()["text"] == "Nurse"


def test_word_password_flag(client):
    """Encrypted ZIP parts get a protection message before the XML reader runs."""
    data = bytearray(word(paragraph("Nurse")))
    data[data.index(b"PK\x01\x02") + 8] |= 1
    assert client.post(URL, content=bytes(data)).json()["error"]["code"] == "cv_protected"


@pytest.mark.parametrize(
    ("data", "code"),
    [
        (b"other", "cv_format"),
        (OLE, "legacy_doc"),
        (OLE + "EncryptedPackage".encode("utf-16-le"), "cv_protected"),
        (b"%PDF-1.4\nprivate", "cv_damaged"),
        (b"PK\x03\x04", "cv_damaged"),
        (package({"other.xml": "private"}), "cv_format"),
        (word("<w:p>"), "cv_damaged"),
        (b" " * 1024 + text_pdf("Nurse"), "cv_format"),
        (word("<w:sdt>" * 129 + "</w:sdt>" * 129), "cv_damaged"),
        (word(paragraph("Nurse"), **{str(i): "" for i in range(1025)}), "cv_damaged"),
        (word(f'<w:p xmlns:x="{"a" * 257}"/>'), "cv_damaged"),
        (word(paragraph("x" * 3000000), headers=[paragraph("y" * 2000000)]), "cv_damaged"),
        (word("", **{"word/document.xml": f'<w:hdr xmlns:w="{WORD}"/>'}), "cv_damaged"),
        (
            word(
                "",
                **{
                    "[Content_Types].xml": f'<!DOCTYPE Types><Types xmlns="{PACKAGE}/content-types"/>'
                },
            ),
            "cv_damaged",
        ),
        (
            word(
                "",
                **{
                    "word/document.xml": (
                        '<!DOCTYPE w:document [<!ENTITY x SYSTEM "urn:private">]>'
                        f'<w:document xmlns:w="{WORD}"/>'
                    ).encode("utf-16")
                },
            ),
            "cv_damaged",
        ),
    ],
)
def test_refusals(client, data, code, caplog):
    """Refuse invalid inputs without returning or logging their contents."""
    with caplog.at_level(logging.INFO):
        response = client.post(URL, content=data)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == code
    assert "private" not in response.text + caplog.text
    assert not any(
        record.name.startswith(("pypdf", "chai.desk.documents")) for record in caplog.records
    )


def test_word_alternate_emoji_and_tracked_deletion(client):
    """Use fallback text only when the modern choice gave no visible text."""
    body = """<w:p><w:r><mc:AlternateContent xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" xmlns:w16se="urn:example">
    <mc:Choice Requires="w16se"><w16se:symEx/></mc:Choice>
    <mc:Fallback><w:t>📞</w:t></mc:Fallback></mc:AlternateContent><w:t> 030 000</w:t></w:r>
    <w:del><w:r><w:delText>2019</w:delText><w:noBreakHyphen/><w:br/><w:tab/></w:r></w:del><w:r><w:t> 2021</w:t></w:r></w:p>"""
    assert client.post(URL, content=word(body)).json()["text"] == "📞 030 000 2021"


def test_repeated_header_jobs_are_preserved(client):
    """Only repetitions from an earlier variant are removed."""
    lines = ["Nurse", "2015", "Berlin", "Nurse", "2019", "Berlin"]
    header = "".join(map(paragraph, lines))
    data = word(paragraph("Ward"), headers=[header, header])
    assert client.post(URL, content=data).json()["text"].splitlines() == [*lines, "Ward"]


@pytest.mark.parametrize("kind", ["default", "template", "absent_header"])
def test_word_minor_manifest_errors(client, kind):
    """A missing optional story or an alternate main declaration preserves the document."""
    declaration = (
        f'<Override PartName="/word/document.xml" ContentType="{MIME}.document.main+xml"/>'
    )
    if kind == "default":
        declaration = declaration.replace(
            'Override PartName="/word/document.xml"', 'Default Extension="xml"'
        )
    elif kind == "template":
        declaration = declaration.replace(".document.main", ".template.main")
    else:
        declaration += f'<Override PartName="/word/header1.xml" ContentType="{MIME}.header+xml"/>'
    data = package(
        {
            "[Content_Types].xml": f'<Types xmlns="{PACKAGE}/content-types">{declaration}</Types>',
            "word/document.xml": f'<w:document xmlns:w="{WORD}">{paragraph("Gardener")}</w:document>',
        }
    )
    assert client.post(URL, content=data).json()["text"] == "Gardener"
