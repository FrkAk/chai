"""Print a checked PDF in a private folder with a local Chromium browser."""

from __future__ import annotations

import base64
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
from .cv_text import printed, skill_line
from .documents.pdf import pdf_text
from .headings import SECTIONS
from .page import selection
from .proposal import compile_payload
from .snapshot import Look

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
    look: Look = Look.CLASSIC
    # A cropped PNG from the local print request, never part of the writer's payload.
    photo_png: bytes | None = None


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
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:">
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
            # With an empty HOME, Chrome on macOS would ask for a Keychain.
            "--use-mock-keychain",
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
    if sources.photo_png or sources.look != Look.CLASSIC:
        parts = [f"<header><div>{''.join(parts)}</div>"]
        if sources.photo_png:
            data = base64.b64encode(sources.photo_png).decode("ascii")
            parts.append(f'<img alt="" src="data:image/png;base64,{data}">')
        parts.append("</header>")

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

    def entry(style, names, place, dates, lines=""):
        """Keep the dates in a place of their own, after everything they belong to."""
        words = f"<b>{', '.join(text(name) for name in names if name)}{',' if place else ''}</b>"
        if place:
            words += f" {text(place)}"
        period = f'<div class="period">{text(dates)}</div>' if dates else ""
        return (
            f'<div class="{style}"><div class="entry-line"><div>{words}</div> {period}</div>'
            f"{lines}</div>"
        )

    def bullets(item):
        """The lines of a job or a project."""
        points = [item.get("description"), *item.get("bullets", [])]
        points = "".join(f"<li>{text(point)}</li>" for point in points if point)
        return points and f"<ul>{points}</ul>"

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
            if "name" in item:
                rows.append(entry("project", [item["name"]], "", item.get("badge"), bullets(item)))
                continue
            if employer := item.get("employer"):
                rows.append(entry("employer", employer[:1], "".join(employer[1:]), ""))
            style = "job title" if "employer" in item else "job"
            names = [item["role"], item.get("context")]
            rows.append(entry(style, names, item.get("location"), item.get("dates"), bullets(item)))
            if projects := item.get("projects"):
                rows.append(entry("group", [headings["projects"]], "", ""))
                rows.extend(
                    entry("project nested", [p["name"]], "", p.get("badge"), bullets(p))
                    for p in projects
                )
        section(key, rows)
    rows = []
    for item in payload.get("other", []):
        lines = "".join(f"<div>{text(line)}</div>" for line in item.get("lines", []))
        names = [item["title"], item.get("org")]
        rows.append(entry("other", names, "", item.get("dates"), lines and f"<div>{lines}</div>"))
    section("other", rows)
    for key in ("education", "certifications", "interests", "awards"):
        rows = []
        for item in payload.get(key, []):
            if key == "interests":
                line = "<br>".join(map(text, item.splitlines()))
            else:
                line = ", ".join(text(item[k]) for k in ("title", "org", "year") if item.get(k))
            rows.append(f'<div class="row">{line}</div>')
        section(key, rows)
    rows = [
        f'<div class="row">{skill_line(group, html=True)}</div>'
        for group in payload.get("skills", [])
    ]
    section("skills", rows)
    if consent := payload.get("consent"):
        parts.append(f'<div class="section">{text(consent)}</div>')
    return "".join(parts)


def render(sources: Sources, state_dir: Path) -> Rendered:
    """Print the CV and check the text and page count before returning any bytes."""
    css = Path(__file__).with_name("cv.css").read_text("utf-8")
    body = _body(sources)
    if sources.photo_png or sources.look != Look.CLASSIC:
        css += Path(__file__).with_name("cv-looks.css").read_text("utf-8")
        body = f'<article class="{Look(sources.look)}">{body}</article>'
    title = sources.payload["candidate"]["name"] + " - CV"
    pdf = print_paper(state_dir, title, sources.payload.get("lang", ""), css, body)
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
    Raises RenderFailed if no text can be read or the font could not print some characters.
    """
    text = pdf_text(pdf)
    if text is None:
        raise RenderFailed("no_output", "The browser could not print a PDF with readable text.")
    # Chromium prints a missing glyph as glyph zero, even outside the sections checked below.
    if "\x00" in text or "\ufffd" in text:
        raise RenderFailed("missing_glyph", "The PDF fonts cannot print some characters.")

    def pattern(value: str) -> str:
        """A line break can replace a space or split a word. A space cannot split a word."""
        words = re.sub(r"[\ufe0e\ufe0f]", "", value).split()
        return r"[ \n]".join(r"\n?".join(map(re.escape, word)) for word in words)

    sections = DEFAULT_HEADINGS | payload.get("sections", {})
    if payload.get("summary_heading"):
        sections["summary"] = payload["summary_heading"]
    candidate = payload["candidate"]
    fields = {
        "candidate": [candidate["name"], candidate.get("title", "")],
        "summary": [payload.get("summary", "")],
        "competencies": payload.get("competencies", []),
        "experience": [],
        "projects": [],
        "volunteering": [],
        "other": [],
        "education": [],
        "certifications": [],
        "interests": payload.get("interests", []),
    }

    def project_fields(project):
        """Check each project in the section where it was printed."""
        return [
            project["name"],
            project.get("badge", ""),
            project.get("description", ""),
            *project.get("bullets", []),
        ]

    for key in ("experience", "volunteering"):
        for job in payload.get(key, []):
            employer = job.get("context", job.get("company", ""))
            if employer == job["role"] and "context" not in job:
                employer = ""
            fields[key] += [
                *(job.get("employer") or []),
                job["role"],
                employer,
                job.get("location"),
                job.get("dates"),
                *job.get("bullets", []),
            ]
            if job.get("projects"):
                fields[key].append(sections["projects"])
            for project in job.get("projects", []):
                fields[key] += project_fields(project)
    for project in payload.get("projects", []):
        fields["projects"] += project_fields(project)
    for item in payload.get("other", []):
        fields["other"] += [
            item["title"],
            item.get("org"),
            item.get("dates"),
            *item.get("lines", []),
        ]
    for section in ("education", "certifications"):
        for item in payload.get(section, []):
            fields[section] += [item["title"], item.get("org", "")]
    text = re.sub(r"[\ufe0e\ufe0f]", "", unicodedata.normalize("NFC", text))
    rows = (" ".join(line.split()) for line in text.splitlines())
    lines = "\n" + "\n".join(filter(None, rows)) + "\n"

    def heading(key: str) -> re.Pattern[str]:
        """A wrapped title still starts and ends on lines of its own."""
        return re.compile(f"\n{pattern(printed(sections[key]))}\n")

    missing = []
    # A project called Skills cannot stand in for the heading, even at the end of the PDF.
    end = 0
    for key, values in fields.items():
        if not payload.get(key):
            continue
        if key != "candidate" and (key != "summary" or payload.get("summary_heading")):
            if marker := heading(key).search(lines, end):
                end = marker.end() - 1
            elif key in ("volunteering", "other"):
                missing.append(sections[key])
        for value in values:
            if not value:
                continue
            # Only the bullet keeps the competencies of one row apart.
            bullet = "•[ \n]?" if key == "competencies" else ""
            match = re.compile(bullet + pattern(printed(value))).search(lines, end)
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
            whole += r"[ \n]" + pattern(printed(consent))
        if re.fullmatch(whole, actual):
            return
        absent = [
            item
            for item in items
            if not re.search(rf"(?<!\S){pattern(printed(item))}(?=,?(?:\s|$))", actual)
        ]
        missing.extend(absent or [f"Expected {title} to read {expected}."])

    if awards := payload.get("awards"):
        values, rows = [], []
        for award in awards:
            cells = (award["title"], award.get("org"), award.get("year"))
            row = [str(value) for value in cells if value]
            values.extend(row)
            rows.append(", ".join(map(printed, row)))
        expected = " ".join(rows)
        marker = heading("awards").search(tail)
        body = tail[marker.end() :] if marker else None
        if body is not None and skills:
            # An award may itself be named Skills.
            tail = "\n" + body
            match = re.match(pattern(expected), body)
            title = heading("skills")
            boundary = (match and title.match(tail, match.end() + 1)) or title.search(tail)
            if boundary:
                body, tail = tail[: boundary.start()], tail[boundary.start() :]
        check_section("awards", body, expected, values)

    if skills:
        rows, items = [], []
        for skill in skills:
            row = skill["items"]
            rows.append(skill_line(skill))
            items.extend([row] if isinstance(row, str) else row)
        marker = heading("skills").search(tail)
        check_section("skills", tail[marker.end() :] if marker else None, " ".join(rows), items)
    # What a template prints for a value it did not get.
    placeholders = ("{{", "undefined", "NaN")
    written = json.dumps(payload, ensure_ascii=False)
    return missing + [token for token in placeholders if token in text and token not in written]


def make_pdf(facts, proposal, folder, look=Look.CLASSIC, photo_png=None):
    """Check the selected facts and print the saved page intact."""
    checked = selection(facts, proposal.page)
    if checked.invalid:
        raise RenderFailed("selection", "Check the entries for this CV.", checked.invalid)
    payload = compile_payload(facts, proposal.page, proposal.entry_order)
    return render(Sources(payload, min(2, facts.page_budget.max_pages), look, photo_png), folder)
