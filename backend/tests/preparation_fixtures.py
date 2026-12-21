"""The synthetic candidate in German and English."""

from chai.career import EntryCreate, HighlightCreate
from chai.career.models import CareerReview
from chai.desk.snapshot import Facts

# The synthetic candidate's wording per language; ids and dates are shared.
WORDING = {
    "de": {
        "e1": "Senior Backend-Entwicklerin",
        "e2": "Backend-Entwicklerin",
        "e3": "Fahrplan-Prüfer",
        "e4": "M.Sc. Informatik",
        "e5": "B.Sc. Wirtschaftsinformatik",
        "e6": "Certified Kubernetes Administrator",
        "h1": "Entwicklung einer Sendungsverfolgungs-API in Go für 12 Partnerunternehmen",
        "h2": "Migration von 3 Altsystemen auf PostgreSQL mit Kafka als Ereignisbus",
        "h3": "Betreuung von 2 Werkstudierenden im Plattform-Team",
        "h4": "Umsetzung von SEPA-Lastschrift-Workflows in Python mit FastAPI",
        "h5": "Verkürzung der Abrechnungslaufzeit von 6 Stunden auf 45 Minuten",
        "h6": "Offenes Werkzeug zur Prüfung von GTFS-Fahrplandaten, geschrieben in Go",
        "h7": "Abschlussarbeit über Ereignisströme in verteilten Systemen",
        "native": "Deutsch (Muttersprache)",
    },
    "en": {
        "e1": "Senior Backend Engineer",
        "e2": "Backend Engineer",
        "e3": "Timetable Checker",
        "e4": "M.Sc. Computer Science",
        "e5": "B.Sc. Business Informatics",
        "e6": "Certified Kubernetes Administrator",
        "h1": "Built a shipment tracking API in Go used by 12 partner companies",
        "h2": "Migrated 3 legacy systems to PostgreSQL with Kafka as the event bus",
        "h3": "Mentored 2 working students on the platform team",
        "h4": "Implemented SEPA direct debit workflows in Python with FastAPI",
        "h5": "Cut the billing run from 6 hours to 45 minutes",
        "h6": "Open tool that checks GTFS timetable data, written in Go",
        "h7": "Thesis on event streams in distributed systems",
        "native": "German (native)",
    },
}
# Each entry's organization and place, and the profile, as the owner wrote them: one
# spelling in every language.
PLACES = {
    "e1": ("Rheinfracht Logistik GmbH", "Köln"),
    "e2": ("Zahlwerk Süd AG", "München"),
    "e3": ("", ""),
    "e4": ("Universität Rheinaue", "Köln"),
    "e5": ("Hochschule Düsselaue", "Düsseldorf"),
    "e6": ("Wolkenhain Computing Foundation", ""),
}
PROFILE = {
    "name": "Mara Grünwald",
    "email": "mara.gruenwald@example.org",
    "phone": "+41 00 000 00 00",
    "location": "Köln, Deutschland",
    "links": [{"label": "GitHub", "url": "https://code.example.org/example-mara-40"}],
}
CONTACT_MARKERS = (
    "example-mara",
    PROFILE["name"],
    PROFILE["email"],
    PROFILE["phone"],
    PROFILE["location"],
)
KINDS = {
    "e1": "experience",
    "e2": "experience",
    "e3": "project",
    "e4": "education",
    "e5": "education",
    "e6": "course",
}
DATES = {
    "e1": {"kind": "period", "start": "2021-03", "current": True},
    "e2": {"kind": "period", "start": "2019-01", "end": "2021-02"},
    "e3": {"kind": "single", "start": "2023"},
    "e4": {"kind": "period", "start": "2017-10", "end": "2019-09"},
    "e5": {"kind": "period", "start": "2013", "end": "2016"},
    "e6": {"kind": "single", "start": "2022-05"},
}
HIGHLIGHTS = {
    "e1": ["h1", "h2", "h3"],
    "e2": ["h4", "h5"],
    "e3": ["h6"],
    "e4": ["h7"],
}


def entry(language, entry_id, **changes):
    """A synthetic entry in one language, with fields replaced."""
    organization, location = PLACES[entry_id]
    return {
        "id": entry_id,
        "kind": KINDS[entry_id],
        "title": WORDING[language][entry_id],
        "organization": organization,
        "location": location,
        "dates": DATES[entry_id],
        "highlight_ids": HIGHLIGHTS.get(entry_id, []),
    } | changes


def highlights(language, *entry_ids):
    """The synthetic highlights of the entries, in one language."""
    return [
        {
            "id": highlight_id,
            "entry_id": entry_id,
            "text": WORDING[language][highlight_id],
            "always_include": highlight_id == "h1",
        }
        for entry_id in entry_ids
        for highlight_id in HIGHLIGHTS.get(entry_id, [])
    ]


def facts(language, **changes):
    """The synthetic candidate's visible facts in one language, with fields replaced."""
    wording = WORDING[language]
    ids = ["e2", "e1", "e3", "e5", "e4", "e6"]
    skills = ["Python", "Go", "SQL", "PostgreSQL", "Kafka", "Kubernetes", wording["native"]]
    value = {
        "language": language,
        "profile": PROFILE,
        "entries": [entry(language, entry_id) for entry_id in ids],
        "highlights": highlights(language, *ids),
        "skills": [{"id": f"s{index}", "name": name} for index, name in enumerate(skills)],
        "languages": ["s6"],
        "page_budget": {"max_pages": 2},
    }
    return Facts.model_validate(value | changes)


def review(career, kind, record, visibility, verified):
    """Record the owner's decision on a newly saved entry or highlight."""
    item = {
        "type": kind,
        "id": record["id"],
        "expected_version": record["version"],
        "verified": verified,
        "visibility": visibility,
    }
    career.review_facts(CareerReview(items=[item]))
    return record["id"]


def career_entry(career, title, *, visibility="visible", verified=True, **fields):
    """Save an entry and record the owner's review."""
    record = career.create_entry(EntryCreate(title=title, **fields))
    return review(career, "entry", record, visibility, verified)


def highlight(career, parent, text, *, visibility="visible", verified=True, **fields):
    """Save a highlight with its own approval and visibility."""
    record = career.create_highlight(HighlightCreate(career_id=parent, text=text, **fields))
    return review(career, "highlight", record, visibility, verified)


def load_person(workspace, name):
    """Check all the synthetic entries of a corpus candidate in a fresh workspace."""
    from chai.career import CareerService, ProfileUpdate
    from corpus_fixtures import personas

    person = personas()[name]
    career = CareerService(workspace)
    career.update_profile(ProfileUpdate(expected_version=1, **person.profile.model_dump()))
    for item in person.entries:
        parent = career_entry(
            career,
            item.title,
            kind=item.kind,
            organization=item.organization,
            dates=item.dates,
            skills=item.skills,
            visibility=person.visibility.get(item.key, "visible"),
        )
        for line in item.highlights:
            highlight(career, parent, line.text)
    return person


def visitor_services(workspace, count):
    """A full first half page, a long museum job and two shorter, older jobs."""
    from chai.career import CareerService, ProfileUpdate

    career = CareerService(workspace)
    opening = " ".join(
        [
            "I help visitors find their way through the museum. I coordinate volunteers, run tours and prepare resources for local families."
        ]
        * 6
    )
    career.update_profile(ProfileUpdate(expected_version=1, **PROFILE, summary=opening))
    career_entry(
        career,
        "Tools",
        kind="skill",
        skills=["Planning", "Training", "Research", "Events", "Tours", "Scheduling"],
    )
    for index, (org, title) in enumerate(
        [
            ("River Museum", "Visitor services coordinator"),
            ("Town Theatre", "Usher"),
            ("District Library", "Assistant"),
        ]
    ):
        parent = career_entry(
            career,
            title,
            organization=org,
            dates={"kind": "single", "start": str(2025 - index * 4)},
        )
        if index == 0:
            for n in range(count):
                highlight(
                    career,
                    parent,
                    f"Prepared visitor guide {n + 1} for new colleagues and trained them to assist families at the welcome desk during weekend events, group visits, lectures and workshops for school classes.",
                )
        elif index == 1:
            highlight(career, parent, "Checked tickets and helped families find their seats.")
            highlight(
                career,
                parent,
                "Organized the cloakroom and answered questions about evening performances.",
            )
        else:
            highlight(career, parent, "Cataloged rare books and restored damaged library records.")
            highlight(career, parent, "Taught readers how to find books using the archive catalog.")
    return {
        "title": "Library assistant",
        "posting": "Catalog rare books, restore damaged library records and teach readers to use the archive catalog.",
    }
