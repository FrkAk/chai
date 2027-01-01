"""Make the demo workspace's CV and letters again, from its fictional person's facts.

    uv run python scripts/demo_papers.py

After changing a CV template, regenerate the dashboard previews separately with
``uv run python scripts/demo_papers.py --looks`` (also needs pdftoppm and ImageMagick 7).

The demo is seeded into a temporary workspace. chai's own renderer prints the CV from the
facts in it, and the letters below under the same name. The PDFs in ``chai.demo`` are
replaced, and the dashboard's example of a CV by chai with them. Needs a Chromium browser. Everything in them is invented.
"""

import argparse
import io
import shutil
import subprocess
import tempfile
from html import escape
from pathlib import Path

from pypdf import PdfReader

from chai.demo import seed_demo
from chai.demo.records import FILES
from chai.desk.documents.pdf import pdf_text
from chai.desk.fresh import from_answer
from chai.desk.inputs import preview
from chai.desk.render import make_pdf, print_paper
from chai.desk.snapshot import Facts, Look
from chai.web.app import create_app

# What the dashboard shows as the look of every CV that chai puts together.
OWN_LOOK = Path(__file__).parents[1] / "frontend/public/assets/chai-cv.pdf"

# Each stands in a checked line or skill of the demo's person.
COMPETENCIES = (
    "Python APIs",
    "Asynchronous workers",
    "API latency and tracing",
    "Deployment with rollback",
    "Docker and Linux",
    "On-call operations",
)

# By file name: the role, the company, its place and three paragraphs.
LETTERS = {
    "demo-letter": (
        "Senior backend engineer, grid data",
        "Voltline Grid Analytics",
        "Amsterdam",
        (
            "I am applying for your senior backend position on grid data. Your services "
            "receive meter readings, check them and serve them to forecasting models. At "
            "Zahlwerk GmbH I built Python APIs and asynchronous workers for a developer "
            "platform, which is close to what you describe.\n\n"
            "When our endpoints became slow, I added request tracing first and only then "
            "improved the slowest paths. That reduced API p95 latency by 20%.\n\n"
            "Your team also operates what it builds. I designed a deployment workflow with "
            "health checks and rollback that reduced the manual steps from nine to three. I "
            "also documented the rollout and helped four colleagues operate the services. I "
            "would be glad to talk."
        ),
    ),
    "demo-letter-meridian": (
        "Backend engineer, data APIs",
        "Meridian Insurance Group",
        "Berlin",
        (
            "I am applying for the backend position in your new data APIs team. You are "
            "replacing nightly file exports with APIs that partners call directly. At "
            "Zahlwerk GmbH I built Python APIs and asynchronous workers for a developer "
            "platform.\n\n"
            "When our endpoints became slow, I added request tracing first and only then "
            "improved the slowest paths. That reduced API p95 latency by 20%. Partners who "
            "move from files to APIs notice exactly that.\n\n"
            "You ask for help with adoption by other teams. I documented the rollout of our "
            "services and helped four colleagues operate them, and I would bring the same "
            "habit to the people who start calling your APIs. I would be glad to talk."
        ),
    ),
    "demo-letter-fernhill": (
        "Platform engineer",
        "Fernhill Mobility",
        "Remote, Europe",
        (
            "I am applying for your platform position. Your team gives the product teams the "
            "tools they use to ship every day, and making releases safe and simple for "
            "colleagues is the part of my work I enjoy most.\n\n"
            "I designed a deployment workflow with health checks and rollback. It cut the "
            "manual steps from nine to three and made release status visible to the whole "
            "team. I built it with Docker on Linux.\n\n"
            "Your engineers share an on-call rotation. At Zahlwerk GmbH I documented our "
            "services and helped four colleagues operate them, and I added request tracing "
            "to the core endpoints. I would be glad to talk."
        ),
    ),
}


def demo_facts(folder):
    """The demo profile's opening and the facts for its first Ready job."""
    app = create_app(folder / "demo.sqlite", start_worker=False)
    seed_demo(app)
    career, db = app.state.career, app.state.workspace.db
    with db.connect() as conn:
        application = conn.execute(
            "SELECT a.id FROM applications a JOIN jobs j ON j.id=a.job_id WHERE j.company=?",
            ("Voltline Grid Analytics",),
        ).fetchone()["id"]
        _, record = preview(conn, application, "en", [])
    return Facts.model_validate(record["facts"]), career.get_profile()["summary"]


def make_cv(facts, opening, folder, look=Look.CLASSIC, photo=None):
    """The CV in the form that an agent answers in, with every checked line in its own words."""
    texts = {line.id: line.text for line in facts.highlights}
    numbered = [(str(number), entry) for number, entry in enumerate(facts.entries, 1)]

    def places(kind):
        """The entries of one kind, each with all of its lines."""
        return [
            {
                "entry": number,
                "lines": [
                    {"text": texts[key], "facts": [f"{number}.{line}"], "why": ""}
                    for line, key in enumerate(entry.highlight_ids, 1)
                ],
            }
            for number, entry in numbered
            if entry.kind == kind
        ]

    skills = [skill for skill in facts.skills if skill.id not in facts.languages]
    answer = {
        "headline": {"text": facts.entries[0].title, "facts": ["1"]},
        "summary": {"text": opening, "facts": []},
        "competencies": [{"text": text, "facts": []} for text in COMPETENCIES],
        "jobs": places("experience"),
        "projects": places("project"),
        "skills": [*(f"S{number}" for number, _ in enumerate(skills, 1)), "L"],
        "education": [number for number, entry in numbered if entry.kind == "education"],
        "questions": [],
        "left_out": [],
        "to_send": [],
    }
    rendered = make_pdf(facts, from_answer(facts, {}, answer), folder, look, photo)
    return rendered.pdf


def make_letter(facts, name, folder):
    """Print one invented letter and check its page and wording before saving."""
    role, company, city, text = LETTERS[name]
    person = facts.profile
    css = """
    @page { size: A4; margin: 15.3mm; }
    body { margin: 0; font: 10pt/1.42 "Liberation Sans", Arial, sans-serif; }
    h1 { margin: 0 0 2pt; font-size: 14pt; }
    header, address { font: 9pt/1.42 "Liberation Sans", Arial, sans-serif; color: #555; }
    a { color: #165ac4; text-decoration: none; }
    h2 { border-top: 0.6pt solid #aaa; padding-top: 8pt; margin: 8pt 0 1pt; font-size: 11pt; }
    p { margin: 7.5pt 0 0; }
    footer { margin-top: 12pt; }
    """
    email = escape(person.email)
    paragraphs = "".join(f"<p>{escape(line)}</p>" for line in text.split("\n\n"))
    body = f"""<h1>{escape(person.name)}</h1>
    <header>{escape(person.location)} &nbsp;|&nbsp; <a href="mailto:{email}">{email}</a> &nbsp;|&nbsp; {escape(person.phone)}</header>
    <h2>Cover Letter: {escape(role)}</h2>
    <address>{escape(company)} &nbsp;&nbsp; {escape(city)}</address>
    <p>Dear Hiring Team,</p>{paragraphs}
    <footer>Kind regards,<br>{escape(person.name)}</footer>"""
    pdf = print_paper(folder, f"Cover Letter - {person.name}", "en", css, body)
    words = " ".join((pdf_text(pdf) or "").split())
    if len(PdfReader(io.BytesIO(pdf)).pages) != 1 or " ".join(text.split()) not in words:
        raise ValueError(f"Check the text and length of {name}.")
    return pdf


def make_looks(facts, opening, folder):
    """Print the same invented CV with and without the demo portrait in each look."""
    portrait = Path(__file__).with_name("demo-portrait.png").read_bytes()
    for look in Look:
        for photo in (None, portrait):
            pdf = make_cv(facts, opening, folder, look, photo)
            if len(PdfReader(io.BytesIO(pdf)).pages) != 1:
                raise ValueError(f"The {look} example must fit one page.")
            page = subprocess.run(
                ["pdftoppm", "-singlefile", "-scale-to", "1600", "-"],
                input=pdf,
                capture_output=True,
                check=True,
                timeout=30,
            )
            large = ["+dither", "-colors", "96", "-define", "webp:lossless=true"]
            pictures = {"photo" if photo else "large": large}
            if not photo:
                pictures["small"] = ["-resize", "160x226!", "-quality", "80"]
            for size, options in pictures.items():
                name = f"cv-{look}.webp" if size == "small" else f"cv-{look}-{size}.webp"
                subprocess.run(
                    [
                        "magick",
                        "ppm:-",
                        *options,
                        "-define",
                        "webp:method=6",
                        str(OWN_LOOK.with_name(name)),
                    ],
                    input=page.stdout,
                    check=True,
                    timeout=30,
                )


def main():
    """Replace the four PDFs, and the copy of the CV that shows chai's own look."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--looks", action="store_true", help="Only print the CV look previews.")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temporary:
        folder = Path(temporary)
        facts, opening = demo_facts(folder)
        if args.looks:
            make_looks(facts, opening, folder)
            return
        papers = {"demo-cv": make_cv(facts, opening, folder)}
        papers |= {name: make_letter(facts, name, folder) for name in LETTERS}
    for name, pdf in papers.items():
        (FILES / f"{name}.pdf").write_bytes(pdf)
        print(f"{name}.pdf: {len(pdf)} bytes")
    shutil.copy(FILES / "demo-cv.pdf", OWN_LOOK)


if __name__ == "__main__":
    main()
