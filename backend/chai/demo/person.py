"""The demo's person: the profile and its facts, the templates and the preferences."""

import asyncio
import json

from ..actors import OWNER, acting_as
from ..career import EntryCreate, HighlightCreate, ProfileUpdate, TemplateCreate
from ..career.models import CareerReview
from ..common import examples_dir
from ..desk.documents import UploadReservation
from . import marker
from .records import FILES, Upload

CV_GUIDANCE = (
    "My main CV. Keep the four parts. Choose the first lines and their order for the job, and "
    "use only lines I have checked."
)
LETTER_GUIDANCE = (
    "Write to a person if the ad names one. Start with the job and the company, tell one or "
    "two things I did that fit what they ask for, and end quickly."
)
COMPACT_GUIDANCE = (
    "The short one, for forms that allow little. Only my work and what I can do, four lines at "
    "most."
)


# What Deniz looks for, and what every CV and letter follows.
SENTENCES = {
    "looking_for": [
        {"text": "Forward deployed or backend work, mid to senior"},
        {"text": "Hybrid in Munich, Berlin, Amsterdam or Lisbon, or remote in Europe"},
        {"text": "A team that talks to its customers"},
    ],
    # Two judged ads of the demo quote these lines.
    "ruled_out": [
        {"text": "Roles that need me on site five days a week."},
        {"text": "Night on-call every week"},
        {"text": "Pure frontend roles and agencies that hire for clients."},
    ],
    "facts": [
        {"text": "I can start in February 2027"},
        {"text": "My notice period is one month to the end of a month"},
        {"text": "I ask for EUR 80,000 a year"},
        {"text": "I am an EU citizen and need a visa for the UK and Canada"},
    ],
    "writing": [
        {"text": "Never invent a qualification, a date or a number", "scope": "all"},
        {"text": "three short paragraphs, under 200 words", "scope": "letter"},
        {"text": "one page, drop the oldest work first", "scope": "cv"},
        {"text": "Plain words. No “passionate”, no “leverage”", "scope": "all"},
    ],
    "working_with_me": [
        {"text": "Show me one before you put more than 50 jobs aside"},
        {"text": "Never send anything to an employer for me"},
        {"text": "Prepare 10 applications at most in one go"},
    ],
}
# The lines of each entry, by its title.
LINES = {
    "Backend engineer": (
        "Built Python APIs and asynchronous workers for a developer platform.",
        "Reduced API p95 latency by 20% through endpoint improvements and tracing.",
        "Documented the rollout and helped four colleagues operate the services.",
        "Ran the team's first load tests before a customer launch.",
        "Showed two customers how to call the APIs from their own tools.",
    ),
    "Platform engineer": (
        "Cut deploy time from 40 to 6 minutes.",
        "Ran the on-call rotation for four teams.",
        "Moved 30 services into containers without a night shift.",
    ),
    "Reliable deployment workflow": (
        "Reduced manual deployment steps from nine to three.",
        "Made release status visible to the whole team with health checks and rollback.",
    ),
    "Repair log": (
        "Keeps the history of 400 repaired bikes and radios in one place.",
        "Three repair cafes in Munich use it every month.",
    ),
    "Repair cafe volunteer": ("Repairs radios and lamps on the first Saturday of the month.",),
}
# The lines that go into every CV.
ALWAYS = {
    "Built Python APIs and asynchronous workers for a developer platform.",
    "Reduced API p95 latency by 20% through endpoint improvements and tracing.",
    "Cut deploy time from 40 to 6 minutes.",
    "Reduced manual deployment steps from nine to three.",
}
# What Deniz has not checked yet: none of it stands in the demo's CV or letters.
TO_CHECK = {
    *LINES["Backend engineer"][3:],
    *LINES["Platform engineer"][2:],
    *LINES["Repair log"],
    *LINES["Repair cafe volunteer"],
    "Repair log",
    "Repair cafe volunteer",
    "Programming languages",
    "Ways of working",
    "Award for the best guide",
    "Errors people can act on",
    "First aid course",
}


def career_entries(example):
    """The example entries as Deniz Kaya's own, and the ones only the demo has."""
    entries = {item["title"]: item for item in example["entries"]}
    entries["Backend engineer"] |= {
        "organization": "Zahlwerk GmbH",
        "dates": {"kind": "period", "start": "2021-03", "current": True},
        "narrative": "Built Python APIs and workers for a small developer platform.",
        "metadata": {"location": "Munich"},
        "skills": ["Python", "SQL", "PostgreSQL"],
    }
    entries["Example community award"] |= {
        "title": "Award for the best guide",
        "narrative": "For the guide that lets a small team release without fear.",
        "organization": "Developer evening, Munich",
    }
    publication = entries["A fictional technical note on API reliability"]
    publication |= {
        "title": "Errors people can act on",
        "narrative": "A short paper with a colleague on what an API should say when it fails.",
        "organization": "Workshop on reliable services",
    }
    publication["metadata"]["authors"] = ["Deniz Kaya"]
    entries["Languages"] |= {
        "title": "Programming languages",
        "skills": ["Python", "SQL", "TypeScript", "Bash", "Go"],
    }
    return [
        *entries.values(),
        {
            "kind": "experience",
            "title": "Platform engineer",
            "organization": "Rollfeld Logistik",
            "dates": {"kind": "period", "start": "2018-06", "end": "2021-02"},
            "metadata": {"location": "Augsburg"},
            "skills": ["Docker", "Linux", "Grafana", "On-call"],
        },
        {
            "kind": "education",
            "title": "MSc Computer Science",
            "organization": "Example University",
            "dates": {"kind": "period", "start": "2016", "end": "2018"},
            "narrative": "Thesis on fault-tolerant job queues for web services.",
            "skills": ["Distributed systems", "Python"],
        },
        {
            "kind": "project",
            "title": "Repair log",
            "dates": {"kind": "single", "start": "2022"},
            "narrative": "A small web app for repair cafes, built in the evenings.",
            "skills": ["Python", "SQLite"],
        },
        {
            "kind": "skill",
            "title": "Ways of working",
            "skills": [
                "REST APIs",
                "Tracing",
                "Customer workshops",
                "Technical writing",
                "Load tests",
                "Incident reviews",
            ],
        },
        {
            "kind": "course",
            "title": "First aid course",
            "organization": "Example Rescue Service",
            "dates": {"kind": "single", "start": "2025-04"},
        },
        {
            "kind": "other",
            "title": "Repair cafe volunteer",
            "organization": "Example Repair Cafe, Munich",
            "dates": {"kind": "period", "start": "2022-01", "current": True},
        },
        *(
            {"kind": "language", "title": language, "narrative": level}
            for language, level in (
                ("Turkish", "Native"),
                ("English", "Fluent (C1)"),
                ("German", "B2"),
            )
        ),
    ]


def seed_person(app):
    """Write Deniz Kaya: who they are, what they can prove and what they look for."""
    db, career = app.state.workspace.db, app.state.career
    preferences, documents = app.state.preferences, app.state.documents
    examples = examples_dir()

    def template_text(filename):
        """Personalize the editable sample without altering a PDF's source."""
        return (
            (examples / filename)
            .read_text()
            .replace("Alex Example", "Deniz Kaya")
            .replace("alex@example.test", "deniz@example.org")
            .replace("example.test", "example.org")
        )

    cv_tex = template_text("cv.tex")
    letter_tex = template_text("letter.tex")

    with marker.moment(db, days=70):
        career.update_profile(
            ProfileUpdate(
                expected_version=career.get_profile()["version"],
                name="Deniz Kaya",
                headline="Forward deployed engineer",
                location="Munich",
                email="deniz@example.org",
                phone="+49 170 0000000",
                summary=(
                    "Backend engineer who works with customers. Five years of Python APIs and "
                    "workers in production. I like the part where software meets the people "
                    "who need it."
                ),
                links=[{"label": "Website", "url": "https://example.org"}],
            )
        )
        entries = {
            item["title"]: career.create_entry(EntryCreate.model_validate(item))["id"]
            for item in career_entries(json.loads((examples / "career.json").read_text()))
        }
        for title, texts in LINES.items():
            for text in texts:
                career.create_highlight(
                    HighlightCreate(
                        career_id=entries[title],
                        text=text,
                        approved=text not in TO_CHECK,
                        always_include=text in ALWAYS,
                    )
                )
        with acting_as(OWNER):
            career.review_facts(
                CareerReview(
                    items=[
                        {"type": "entry", "id": id, "expected_version": 1, "verified": True}
                        for title, id in entries.items()
                        if title not in TO_CHECK
                    ]
                )
            )
        # Each template with a sample PDF for its Preview: one of the demo's own documents.
        for name, kind, tex, guidance, rules, sample in (
            (
                "Main CV",
                "cv",
                cv_tex,
                CV_GUIDANCE,
                {"max_pages": 1, "engine": "tectonic"},
                "demo-cv",
            ),
            (
                "Cover letter",
                "letter",
                letter_tex,
                LETTER_GUIDANCE,
                {"max_pages": 1, "engine": "tectonic", "date_format": "D MMMM YYYY"},
                "demo-letter",
            ),
            (
                "Compact CV",
                "cv",
                cv_tex.replace("margin=1.7cm", "margin=1.2cm"),
                COMPACT_GUIDANCE,
                {"max_pages": 1, "max_bullets": 4, "max_bullet_chars": 110, "engine": "tectonic"},
                "demo-cv",
            ),
        ):
            template = career.create_template(
                TemplateCreate(name=name, kind=kind, tex=tex, guidance=guidance, rules=rules)
            )
            data = (FILES / f"{sample}.pdf").read_bytes()
            with acting_as(OWNER):
                grant = documents.reserve_upload(
                    UploadReservation(
                        owner_type="template",
                        owner_id=template["id"],
                        name="sample.pdf",
                        media_type="application/pdf",
                        size=len(data),
                    )
                )
                asyncio.run(documents.upload(Upload(grant, data)))
        example = json.loads((examples / "preferences.json").read_text())
        example["settings"]["spoken_languages"] = ["en", "tr", "de"]
        with acting_as(OWNER):
            for section, items in (example["sections"] | SENTENCES).items():
                preferences.update_preferences(section, {"expected_version": 0, "items": items})
            preferences.update_settings({"expected_version": 0, **example["settings"]})
