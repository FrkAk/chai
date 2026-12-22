"""The demo's ads without an application: new ones, checked and not, and those put aside.

Three dismissals by Claude Code each name a preference.
"""

from ..actors import OWNER, acting_as, batch
from ..career.background import numbered, view
from ..jobs.judging.person import person, search_lines
from ..models import JobJudge
from .marker import ago
from .postings import NEW_JOBS, NOTHING_STATED, POSTINGS, REVIEWED, STATED


def seed_ads(records):
    """Write the new ads and the ones put aside."""
    _new(records)
    _dismissed(records)


def _new(records):
    """Keep reviewed jobs in New and let the service validate their evidence."""
    # Two sources had this ad; the reviewed one came later and may repeat it.
    records.collect(
        "spreeland-integrations",
        "Integration engineer (m/w/d)",
        "Spreeland Energie GmbH",
        "Berlin (hybrid)",
        "europe",
        3,
        posting="Build Python integrations with electricity meters in Berlin. On call one week in four.",
    )
    with records.workspace.db.connect() as conn:
        told = person(conn)
        lines = numbered(view(conn)["text"])
        lines.update(search_lines(lines, told["looking_for"], told["ruled_out"]))
        numbers = {text: number for number, text in lines.items()}
    items = []
    metadata = {
        "sundial": {"date_posted": records.day(-3), "job_type": "fulltime"},
        "kestrel": {"application_deadline": records.day(7)},
        "kiln": {"description_complete": False},
    }
    for spec, verdict, reason, score, points, broken in reversed(REVIEWED):
        job = records.collect(*spec, **metadata.get(spec[0], {}))
        if spec[0] == "sundial":
            _profile(records, job["id"])
        items.append(
            {
                "job_id": job["id"],
                "content_version": job["content_version"],
                "points": [
                    {
                        "asks": quote,
                        "quote": quote,
                        "meets": meets,
                        "how": note,
                        "facts": [numbers[line]] if line else [],
                    }
                    for quote, line, note, meets in points
                ],
                "rules_out": [{"quote": broken[0], "line": numbers[broken[1]]}]
                if broken[1]
                else [],
                "check": [],
                "highlights": [],
                "ad": NOTHING_STATED | STATED.get(spec[0], {}),
                "score": score,
                "reason": reason,
                "verdict": verdict,
            }
        )
    with acting_as(records.agent):
        result = records.workspace.judge_jobs(
            JobJudge(person_version=told["person_version"], items=items)
        )
    if result["failed"]:
        raise ValueError(result["items"])

    # A likely duplicate of the Ready Voltline job, found again by the search.
    records.collect(
        "voltline-grid-data",
        "Senior Backend Engineer - Grid Data",
        "Voltline Grid Analytics",
        "Amsterdam, Netherlands",
        "search",
        2,
        posting=POSTINGS["voltline"],
    )
    kelpie = records.collect(
        "kelpie-senior-python",
        "Senior Python Engineer, Developer Tools",
        "Kelpie Labs",
        "Toronto, Canada (remote)",
        "feed",
        2,
        ("CAD", 140000, 165000),
        POSTINGS["kelpie"],
    )
    records.collect(
        "cobalt-billing",
        "Software Engineer, Billing",
        "Cobalt Telecom",
        "Dublin",
        "europe",
        0.1,
        ("EUR", 55000, 65000),
        POSTINGS["cobalt"],
    )
    found = {}
    for key, title, company, location, source, days, salary, about, role in NEW_JOBS:
        found[key] = records.collect(
            key, title, company, location, source, days, salary, f"{about}\n\n{role}"
        )
    with records.workspace.db.transaction() as conn:
        conn.execute(
            "UPDATE postings SET unlisted_at=? WHERE job_id=?",
            (ago(days=1), found["redwing-maintenance-data"]["id"]),
        )
    with records.moment(hours=10), acting_as(records.agent), batch():
        records.note(
            kelpie,
            "Close to what you did: they build a tool for releases, like the one you made. "
            "It is a senior job, and they want you to teach others.",
        )
        records.note(
            found["tallgrass-senior-backend"],
            "You need a permit to work in the US, and you are an EU citizen. I left it for you "
            "to decide.",
        )


def _dismissed(records):
    """Include owner decisions as well as dismissals with a quoted preference."""
    for index, (_, _, company, location, source, *_) in enumerate(NEW_JOBS[:28]):
        title, work = (
            ("Office manager", "Organize travel and welcome visitors."),
            ("Payroll specialist", "Prepare payroll and advise staff on benefits."),
            ("Customer advisor", "Answer customer calls and process returns."),
            ("Recruiter", "Plan interviews and coordinate hiring."),
        )[index % 4]
        job = records.collect(
            f"office-{index}",
            title,
            company,
            location,
            source,
            index + 2,
            posting=f"Join {company} in our local office. {work} This is a full-time position.",
        )
        with records.moment(days=index + 1):
            records.dismiss(job, OWNER, "I want to work on software.")

    german = records.collect(
        "spreeland-backend",
        "Backend-Entwickler/in Python (m/w/d)",
        "Spreeland Energie GmbH",
        "Berlin, Germany",
        "europe",
        1,
        posting=POSTINGS["spreeland"],
    )
    agency = records.collect(
        "pixelwright-frontend",
        "Frontend Engineer (React)",
        "Pixelwright Studio",
        "Amsterdam, Netherlands",
        "search",
        3,
        posting=POSTINGS["pixelwright"],
    )
    london = records.collect(
        "northpeak-staff-backend",
        "Staff Backend Engineer",
        "Northpeak Trading",
        "London, United Kingdom",
        "europe",
        5,
        ("GBP", 120000, 140000),
        POSTINGS["northpeak"],
    )
    with records.moment(hours=18):
        records.dismiss(german, records.agent, "The ad asks for fluent German. You wrote B2.")
    with records.moment(days=2, hours=20):
        records.dismiss(
            agency,
            records.agent,
            "Frontend role at an agency; you rule out pure frontend roles and agencies.",
        )
    with records.moment(days=4):
        records.dismiss(
            london,
            records.agent,
            "On site in London five days a week; you look for hybrid in Munich, Berlin, "
            "Amsterdam or Lisbon, or remote within Europe.",
        )


def _profile(records, job_id):
    """Show one invented company search without starting a program."""
    facts = [
        ("product", "They plan shifts for hospitals and bus depots."),
        ("size", "The Munich team has 28 people."),
        ("experience", "Three engineers mention pairing on their first project."),
        ("pay", "Two engineers in Munich report earning €82,000 a year."),
        ("news", "The team opened a training room for dispatchers."),
    ]
    lines = [
        {
            "kind": kind,
            "text": text,
            "url": "https://example.org/" + ("about" if kind in {"product", "size"} else kind),
            "date": records.day(-30),
        }
        for kind, text in facts
    ]
    records.workspace.save_company_profile(job_id, "claude", lines)
