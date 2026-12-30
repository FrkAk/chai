"""Print a checked PDF in a private folder with a local Chromium browser."""

from __future__ import annotations

import hashlib
import io
import json
import re
import tempfile
import unicodedata
from dataclasses import dataclass
from html import escape
from pathlib import Path

from pypdf import PdfReader

from ..assistant.browser import browser_path
from ..assistant.process import execute
from .cv_text import printed
from .documents.pdf import pdf_text
from .headings import SECTIONS
from .page import selection
from .proposal import compile_payload

# Run roots carry this prefix, so the leftovers of an interrupted render can be found.
ROOT_PREFIX = "paper-"
STEP_TIMEOUT = 120
# Use title case for any headings the payload omits.
DEFAULT_HEADINGS = {key: title.title() for key, title in SECTIONS["en"].items()}
DEFAULT_HEADINGS["awards"] = "Awards & Honors"


class RenderFailed(Exception):
    """A render that produced no acceptable PDF; ``reason`` is a stable code."""

    def __init__(self, reason: str, message: str, details=None):
        """Keep the failure code and any text missing from the PDF."""
        super().__init__(message)
        self.reason = reason
        self.details = details


@dataclass(frozen=True)
class Sources:
    """The printable page and its strict page budget."""

    payload: dict
    max_pages: int


@dataclass(frozen=True)
class Rendered:
    """A readable PDF within the page budget."""

    pdf: bytes
    sha256: str
    pages: int


def print_paper(state_dir: Path, title: str, language: str, css: str, body: str) -> bytes:
    """Print trusted markup with escaped fields. No scripts or external resources can load."""
    browser = browser_path()
    if not browser:
        raise RenderFailed("browser_missing", "Install Chrome or Chromium to print the PDF.")
    page = f"""<!doctype html><html lang="{escape(language)}"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<meta http-equiv="x-dns-prefetch-control" content="off">
<title>{escape(title)}</title><style>{css}</style></head><body>{body}</body></html>"""
    # Chrome's singleton socket needs a short path even in a deeply nested workspace.
    with (
        tempfile.TemporaryDirectory(
            prefix=ROOT_PREFIX, dir=state_dir, ignore_cleanup_errors=True
        ) as home,
        tempfile.TemporaryDirectory(prefix=ROOT_PREFIX, ignore_cleanup_errors=True) as scratch,
    ):
        root = Path(home).absolute()
        source = root / "paper.html"
        source.write_text(page, encoding="utf-8")
        pdf = root / "paper.pdf"
        command = [
            browser,
            "--headless",
            "--no-first-run",
            "--disable-extensions",
            "--disable-background-networking",
            "--disable-component-update",
            "--disable-sync",
            "--host-resolver-rules=MAP * ~NOTFOUND",
            "--proxy-server=127.0.0.1:0",
            f"--user-data-dir={root / 'profile'}",
            "--no-pdf-header-footer",
            f"--print-to-pdf={pdf}",
            source.as_uri(),
        ]
        # Keep temporary browser files under the run even if the writer dies.
        (root / "tmp").mkdir()
        short = Path(scratch) / "t"
        short.symlink_to(root / "tmp", target_is_directory=True)
        env = {"HOME": str(root), "TMPDIR": str(short), "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}
        try:
            result = execute(command, env, root, "", STEP_TIMEOUT, limit=4 << 20)
        except OSError as error:
            raise RenderFailed(
                "browser_failed", "Could not start the browser to print the PDF."
            ) from error
        if result is None:
            raise RenderFailed("timeout", f"The browser did not finish within {STEP_TIMEOUT} s.")
        if result[0] or not pdf.is_file():
            raise RenderFailed("no_output", "The browser could not print the PDF.")
        return pdf.read_bytes()


def _contacts(person: dict) -> str:
    """Keep long addresses inside the page and only link to web, phone and email targets."""
    contacts = []

    def link(url, label):
        """Escape the destination independently of the visible text."""
        contacts.append(f'<a href="{escape(url)}">{escape(printed(label))}</a>')

    if phone := person.get("phone"):
        link("tel:" + re.sub(r"[^+0-9]", "", phone), phone)
    if email := person.get("email"):
        link("mailto:" + email, email)
    for key in ("linkedin", "github", "portfolio"):
        if address := person.get(key):
            if address["url"].lower().startswith(("https://", "http://")):
                link(address["url"], address["display"])
            else:
                contacts.append(f"<span>{escape(printed(address['display']))}</span>")
    if location := person.get("location"):
        contacts.append(f"<span>{escape(printed(location))}</span>")
    return " ".join(contacts)


def _body(sources: Sources) -> str:
    """Lay out the saved fields in reading order, keeping the supplied headings."""
    payload = sources.payload
    person = payload["candidate"]
    headings = DEFAULT_HEADINGS | payload.get("sections", {})

    def text(value):
        """Use the same punctuation as the plain copy."""
        return printed(str(value), html=True)

    parts = [f"<h1>{text(person['name'])}</h1>"]
    if title := person.get("title"):
        parts.append(f'<div class="header-title">{text(title)}</div>')
    parts.append(f'<div class="contact-row">{_contacts(person)}</div>')

    def section(key, rows):
        """Keep short sections together and omit empty ones."""
        if rows:
            heading = headings[key]
            style = (
                "section"
                if key in ("experience", "projects", "volunteering", "other")
                else "section short"
            )
            parts.append(
                f'<div class="{style}"><div class="section-title">{text(heading)}</div>{"".join(rows)}</div>'
            )

    if summary := payload.get("summary"):
        if heading := payload.get("summary_heading"):
            parts.append(f'<div class="section section-title">{text(heading)}</div>')
        parts.append(f'<div class="summary-text">{text(summary)}</div>')
    if phrases := payload.get("competencies"):
        tags = " ".join(f'<span class="competency-tag">{text(item)}</span>' for item in phrases)
        section("competencies", [f'<div class="phrases">{tags}</div>'])
    for key in ("experience", "projects", "volunteering"):
        rows = []
        for item in payload.get(key, []):
            if key == "projects":
                style, fields, dates = "project", [item["name"]], item.get("badge")
            else:
                style, fields, dates = (
                    "job",
                    [item["role"], item.get("context"), item.get("location")],
                    item.get("dates"),
                )
            line = [text(field) for field in fields if field]
            if dates:
                line.append(f'<span class="period">{text(dates)}</span>')
            points = [item.get("description"), *item.get("bullets", [])]
            bullets = "".join(f"<li>{text(point)}</li>" for point in points if point)
            rows.append(
                f'<div class="{style}"><div class="entry-line">{", ".join(line)}</div><ul>{bullets}</ul></div>'
            )
        section(key, rows)
    section(
        "other",
        [
            f'<div class="row">{"<br>".join(map(text, row))}</div>'
            for row in payload.get("other", [])
        ],
    )
    for key in ("education", "certifications", "interests", "awards"):
        rows = []
        for item in payload.get(key, []):
            if key == "interests":
                line = "<br>".join(map(text, item.splitlines()))
            else:
                line = ", ".join(text(item[k]) for k in ("title", "org", "year") if item.get(k))
            rows.append(f'<div class="row">{line}</div>')
        section(key, rows)
    rows = []
    for group in payload.get("skills", []):
        items = group["items"]
        prefix = text(group["category"]) + ": " if group.get("category") else ""
        line = text(items) if isinstance(items, str) else ", ".join(map(text, items))
        rows.append(f'<div class="row">{prefix}{line}</div>')
    section("skills", rows)
    if consent := payload.get("consent"):
        parts.append(f'<div class="section">{text(consent)}</div>')
    return "".join(parts)


def render(sources: Sources, state_dir: Path) -> Rendered:
    """Print the CV and check the text and page count before returning any bytes."""
    css = Path(__file__).with_name("cv.css").read_text("utf-8")
    title = sources.payload["candidate"]["name"] + " - CV"
    pdf = print_paper(state_dir, title, sources.payload.get("lang", ""), css, _body(sources))
    missing = missing_text(pdf, sources.payload)
    if missing:
        raise RenderFailed("text_layer", "The PDF's text layer lacks rendered content.", missing)
    # Readable, since its text was.
    pages = len(PdfReader(io.BytesIO(pdf)).pages)
    if pages > sources.max_pages:
        raise RenderFailed("page_overflow", f"The CV is longer than {sources.max_pages} pages.")
    return Rendered(
        pdf=pdf,
        sha256=hashlib.sha256(pdf).hexdigest(),
        pages=pages,
    )


def missing_text(pdf: bytes, payload: dict) -> list[str]:
    """Payload text the PDF's text layer lacks, and placeholders it prints that the payload has not.

    Compares text as the PDF prints it, with whitespace collapsed, since the PDF breaks lines.
    """
    text = pdf_text(pdf)
    if text is None:
        return ["the PDF has no readable text"]
    # Chromium prints a missing glyph as glyph zero, even outside the sections checked below.
    if "\x00" in text or "\ufffd" in text:
        raise RenderFailed("missing_glyph", "The PDF fonts cannot print some characters.")

    def pattern(value: str) -> str:
        """A line break can replace a space or split a word. A space cannot split a word."""
        words = re.sub(r"[\ufe0e\ufe0f]", "", printed(value)).split()
        return r"[ \n]".join(r"\n?".join(map(re.escape, word)) for word in words)

    candidate = payload["candidate"]
    fields = {
        "candidate": [candidate["name"], candidate.get("title", "")],
        "summary": [payload.get("summary", "")],
        "competencies": payload.get("competencies", []),
        "experience": [],
        "projects": [],
        "volunteering": [],
        "other": [line for row in payload.get("other", []) for line in row],
        "education": [],
        "certifications": [],
        "interests": payload.get("interests", []),
    }
    for job in payload.get("experience", []):
        employer = "" if job["company"] == job["role"] else job["company"]
        fields["experience"] += [job["role"], employer, *job.get("bullets", [])]
    for project in payload.get("projects", []):
        fields["projects"] += [
            project["name"],
            project.get("badge", ""),
            project.get("description", ""),
            *project.get("bullets", []),
        ]
    for section in ("education", "certifications"):
        for item in payload.get(section, []):
            fields[section] += [item["title"], item.get("org", "")]
    for role in payload.get("volunteering", []):
        fields["volunteering"] += [
            role["role"],
            role["context"],
            role["dates"],
            *role["bullets"],
        ]

    text = re.sub(r"[\ufe0e\ufe0f]", "", unicodedata.normalize("NFC", text))
    rows = (" ".join(line.split()) for line in text.splitlines())
    lines = "\n" + "\n".join(filter(None, rows)) + "\n"
    sections = DEFAULT_HEADINGS | payload.get("sections", {})
    if payload.get("summary_heading"):
        sections["summary"] = payload["summary_heading"]

    def heading(key: str) -> str:
        """Section titles occupy a line of their own, while body text can wrap."""
        return f"\n{printed(sections[key])}\n"

    missing = []
    # A project called Skills cannot stand in for the heading, even at the end of the PDF.
    end = 0
    for key, values in fields.items():
        if not payload.get(key):
            continue
        if key != "candidate" and (key != "summary" or payload.get("summary_heading")):
            marker = heading(key)
            position = lines.find(marker, end)
            if position != -1:
                end = position + len(marker) - 1
            else:
                missing.append(sections[key])
        for value in values:
            if not value:
                continue
            match = re.compile(pattern(value)).search(lines, end)
            if match:
                end = match.end()
            else:
                missing.append(value)

    tail = lines[end:]
    skills = payload.get("skills")
    consent = payload.get("consent")

    def check_section(key: str, body: str | None, expected: str, items: list[str]) -> None:
        """Compare a whole section and name any missing items on a mismatch."""
        title = sections[key]
        if body is None:
            missing.extend([title, *items])
            return
        actual = body.strip()
        whole = pattern(expected)
        if consent and (key == "skills" or not skills):
            whole += r"[ \n]" + pattern(consent)
        if re.fullmatch(whole, actual):
            return
        absent = [
            item
            for item in items
            if not re.search(rf"(?<!\S){pattern(item)}(?=,?(?:\s|$))", actual)
        ]
        missing.extend(absent or [f"Expected {title} to read {expected}."])

    if awards := payload.get("awards"):
        values, rows = [], []
        for award in awards:
            cells = (award["title"], award.get("org"), award.get("year"))
            row = [str(value) for value in cells if value]
            values.extend(row)
            rows.append(", ".join(row))
        expected = " ".join(rows)
        _, marker, body = tail.partition(heading("awards"))
        if marker and skills:
            # An award may itself be named Skills.
            tail = "\n" + body
            match = re.match(pattern(expected), body)
            boundary = match.end() + 1 if match else 0
            if not tail.startswith(heading("skills"), boundary):
                boundary = tail.find(heading("skills"))
            if boundary != -1:
                body, tail = tail[:boundary], tail[boundary:]
        check_section("awards", body if marker else None, expected, values)

    if skills:
        rows, items = [], []
        for skill in skills:
            row = skill["items"]
            if isinstance(row, str):
                row = [row]
            prefix = f"{skill['category']}: " if skill.get("category") else ""
            rows.append(prefix + ", ".join(row))
            items.extend(row)
        _, marker, body = tail.partition(heading("skills"))
        check_section("skills", body if marker else None, " ".join(rows), items)
    # What a template prints for a value it did not get.
    placeholders = ("{{", "undefined", "NaN")
    written = json.dumps(payload, ensure_ascii=False)
    return missing + [token for token in placeholders if token in text and token not in written]


def make_pdf(facts, proposal, folder):
    """Check the selected facts and print the saved page intact."""
    checked = selection(facts, proposal.page)
    if checked.invalid:
        raise RenderFailed("selection", "Check the entries for this CV.", checked.invalid)
    payload = compile_payload(facts, proposal.page)
    return render(Sources(payload, min(2, facts.page_budget.max_pages)), folder)
