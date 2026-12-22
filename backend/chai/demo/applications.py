"""The demo's applications, in every stage, by the owner and by the agent.

Eleven applications include three Ready with the agent's CV and letter,
priorities 1 to 3, deadlines and a salary range with its basis; two Shortlisted
that still need work; and Applied (one past its no-reply period), Interview with
its time and the agent's interview brief, Offer with the day to answer by, and a
rejection.
"""

import asyncio
import re

from ..actors import OWNER, acting_as, batch
from ..common import encode, new_id
from ..desk import conversation
from ..desk.documents import DocumentCreate
from .marker import ago
from .postings import POSTINGS
from .records import FILES, Upload

# Sent applications, oldest first: key, title, company, location, source, days since
# found, salary, days since sent, and the replies (kind, days ago, note).
SENT = (
    (
        "larchmont",
        "Data platform engineer",
        "Larchmont Bank",
        "Lisbon (hybrid)",
        "search",
        58,
        ("EUR", 60000, 75000),
        52,
        (),
    ),
    (
        "quayside",
        "Backend engineer, payments API",
        "Quayside Payments",
        "London (hybrid)",
        "search",
        44,
        ("GBP", 80000, 95000),
        38,
        (("rejection", 17, "They chose a candidate with more payments experience."),),
    ),
    (
        "saltmarsh",
        "Backend engineer, forecasting platform",
        "Saltmarsh Analytics",
        "Copenhagen (hybrid)",
        "search",
        40,
        ("DKK", 620000, 700000),
        34,
        (
            ("interview", 24, "Two video interviews: system design, then the team."),
            ("offer", 3, "Written offer: DKK 680,000 a year. Answer by the end of next week."),
        ),
    ),
    (
        "freightwise",
        "Python backend engineer",
        "Freightwise",
        "Remote, Europe",
        "search",
        30,
        ("EUR", 70000, 85000),
        23,
        (("interview", 9, "Technical interview with two backend engineers, video call."),),
    ),
    (
        "lindgren",
        "Backend engineer, supplier APIs",
        "Lindgren Climate Tech",
        "Stockholm (hybrid)",
        "feed",
        16,
        ("SEK", 650000, 720000),
        12,
        (),
    ),
    (
        "lumacare",
        "Backend engineer, patient platform",
        "Lumacare Health",
        "Dublin",
        "search",
        12,
        ("EUR", 75000, 90000),
        6,
        (),
    ),
)

# What Larchmont Bank asked for, and what was written on its form.
LARCHMONT_FORM = {
    "questions": [
        {"id": "notice", "label": "What is your notice period?", "type": "text"},
        {"id": "relocate", "label": "Can you move to Lisbon?", "type": "boolean"},
    ],
    "answers": {"notice": "One month to the end of a month.", "relocate": True},
    "requirements": [
        {"kind": "language", "text": "Fluent English.", "resolved": True},
        {
            "kind": "other",
            "text": "Answer the two questions on their form.",
            "resolved": True,
        },
    ],
}

# Ready applications: the job, who shortlisted it, priority, deadline (days ahead), the
# letter, the salary range and its basis, and the agent's note.
READY = (
    (
        (
            "senior-backend-grid-data",
            "Senior backend engineer, grid data",
            "Voltline Grid Analytics",
            "Amsterdam (hybrid)",
            "voltline",
            6,
            ("EUR", 80000, 95000),
            POSTINGS["voltline"],
        ),
        "agent",
        1,
        12,
        "demo-letter",
        "EUR 85,000–95,000",
        (
            "The ad says EUR 80,000–95,000. The EUR 80,000 you ask for is the lowest they "
            "pay, and the job is senior, so aim for the upper half."
        ),
        (
            "The CV starts with the faster endpoints and the safer releases. The letter says "
            "what they mean for the services in the ad."
        ),
    ),
    (
        (
            "meridian-data-apis",
            "Backend engineer, data APIs",
            "Meridian Insurance Group",
            "Berlin (hybrid)",
            "europe",
            5,
            ("EUR", 75000, 85000),
            POSTINGS["meridian"],
        ),
        "agent",
        2,
        9,
        "demo-letter-meridian",
        "EUR 80,000–85,000",
        ("The ad says EUR 75,000–85,000, and you ask for EUR 80,000."),
        (
            "They want someone who helps other teams use the APIs. The letter answers with the "
            "guide you wrote for your colleagues."
        ),
    ),
    (
        (
            "fernhill-platform",
            "Platform engineer",
            "Fernhill Mobility",
            "Remote, Europe",
            "feed",
            4,
            None,
            POSTINGS["fernhill"],
        ),
        "agent",
        3,
        20,
        "demo-letter-fernhill",
        "EUR 80,000–85,000",
        ("The ad names no salary. You ask for EUR 80,000, so say EUR 80,000–85,000."),
        (
            "Remote in Europe, as you want it. The letter starts with the safer releases. They "
            "would like Terraform. Your CV does not name it, so the letter does not either."
        ),
    ),
)


# The agent's brief for the Freightwise technical interview, in the sections of the
# prepare-interview skill; saved as a note, unpinned.
INTERVIEW_BRIEF = """Interview brief: Freightwise, technical interview with two backend engineers.

What they need
- APIs for carriers and shippers, in Python with SQL.
- Slow synchronous work moved to asynchronous workers.
- Safer deployment and rollback with Docker and continuous delivery.
- Operations the whole team finds simpler.

Stories
- Workers: at Zahlwerk GmbH you moved long-running jobs from request handlers to a queue \
of workers with retries and idempotent steps.
- Deployment: your workflow with health checks and automatic rollback cut the manual \
steps from nine to three; you designed it, the team uses it.
- Latency: tracing first, then the slowest endpoints; API p95 latency down by 20%.
- Operations: you documented the services until four colleagues could run them on call.

Likely questions
- Design an API that accepts a shipment and returns a price quickly. (Workers story.)
- How do you make a retried job safe to run twice? (Idempotent steps.)
- Tell us about a deployment that went wrong. (Health checks and rollback.)
- Why Freightwise? (Simpler operations for a remote team, as in the ad.)

Weak spots
- You have not worked in logistics. Say so, and say that other teams use the APIs and \
workers you built every day.

Logistics
- You can start in February 2027. Your notice period is one month to the end of a month.
- You are an EU citizen, and the job is remote in Europe.
- They pay EUR 70,000–85,000. You ask for EUR 80,000.

Questions to ask
- Which synchronous work would you move to workers first?
- How does a release reach production today, and how often do you roll back?
- How is on-call shared in a team that meets in person twice a year?"""


def seed_applications(records):
    """Write every application of the demo, oldest first."""
    _sent(records)
    _ready(records)
    _shortlisted(records)


def _papers(records, application, company, days, letter=None, previous=None):
    """The agent's CV (and letter) for an application, as finished PDFs.

    Returns the id of the CV; ``previous`` is that of the version it replaces.
    """
    kinds = [("cv", "demo-cv")] + ([("letter", letter)] if letter else [])
    with records.moment(days=days), acting_as(records.agent), batch():
        for kind, name in kinds:
            data = (FILES / f"{name}.pdf").read_bytes()
            document = records.documents.create_document(
                DocumentCreate(
                    application_id=application["id"],
                    kind=kind,
                    title=f"{'CV' if kind == 'cv' else 'Letter'} for {company}",
                    previous_id=previous if kind == "cv" else None,
                    pdf={"name": f"{kind}.pdf", "size": len(data)},
                )
            )
            asyncio.run(records.documents.upload(Upload(document["uploads"]["pdf"], data)))
            if kind == "cv":
                cv = document["id"]
    return cv


def _sent(records):
    """Record the six sent dates and the replies, with the days that lie ahead."""
    # The next Thursday that leaves a day to prepare.
    thursday = 2 + (1 - records.today.weekday()) % 7
    ahead = {
        ("freightwise", "interview"): {
            "interview": {
                "day": records.day(thursday),
                "time": "16:00",
                "timezone": "Europe/Berlin",
            }
        },
        ("saltmarsh", "offer"): {"answer_by": records.day(8)},
    }
    for key, title, company, location, source, found, salary, sent, replies in SENT:
        job = records.collect(
            f"{key}-{re.sub(r'[^a-z0-9]+', '-', title.lower()).strip('-')}",
            title,
            company,
            location,
            source,
            found,
            salary,
            POSTINGS[key],
        )
        with records.moment(days=found - 1):
            application = records.shortlist(job, OWNER)
            if key != "quayside":
                with acting_as(OWNER):
                    application = records.change(application, priority=2 if replies else 3)
        if key == "larchmont":
            with records.moment(days=found - 2), acting_as(OWNER):
                application = records.change(application, **LARCHMONT_FORM)
                _notice_talk(records, application["id"], found - 2)
                records.note(job, "Maria from the meetup knows the team lead.", application)
        _papers(records, application, company, found - 2)
        with records.moment(days=sent), acting_as(OWNER):
            records.change(application, stage="applied", applied_at=ago(days=sent))
        for kind, days, note in replies:
            with records.moment(days=days), acting_as(OWNER):
                records.change(
                    application,
                    reply={
                        "kind": kind,
                        "date": records.day(-days),
                        "note": note,
                        **ahead.get((key, kind), {}),
                    },
                )
        if key == "freightwise":
            with records.moment(days=8), acting_as(OWNER):
                records.note(
                    job,
                    "Video call with Sam and Priya, 60 minutes. Prepare the deployment "
                    "story and questions about on-call.",
                    application,
                )
            with records.moment(days=7), acting_as(records.agent):
                records.note(job, INTERVIEW_BRIEF, application)


def _notice_talk(records, key, days):
    """Show the kept answer on the sent form without asking a program or granting permission."""
    question = (
        "I have to give a month’s notice, counting from the end of the month. How do I put it?"
    )
    answer = LARCHMONT_FORM["answers"]["notice"]
    reply = new_id()
    draft = {
        "kind": "draft",
        "complete": True,
        "text": answer,
        "length": len(answer),
        "over": 0,
        "looked": True,
        "marks": [],
    }
    digest = conversation.fingerprint({"question": "notice", "answer": answer})
    kept = {digest: conversation.warning(reply, 0, draft)}
    words = f"<draft>{answer}</draft>"
    with records.workspace.db.transaction() as conn:
        conn.execute("INSERT INTO chats(application_id,kept) VALUES(?,?)", (key, encode(kept)))
        conn.executemany(
            "INSERT INTO chat_messages(id,application_id,number,by,text,as_sent,parts,created_at,delivered,"
            "state,provider,model,question_id) VALUES(?,?,?,?,?,?,?,?,?,'complete','claude','opus','notice')",
            [
                (new_id(), key, 1, "person", question, question, "[]", ago(days=days), 1),
                (reply, key, 2, "chai", words, words, encode([draft]), ago(days=days), 0),
            ],
        )


def _ready(records):
    """Prepare three applications in priority order."""
    for job_spec, by, priority, deadline, letter, salary, basis, summary in READY:
        job = records.collect(*job_spec)
        days = job_spec[5]
        with records.moment(days=days - 1):
            application = records.shortlist(job, by)
            actor = OWNER if by is OWNER else records.agent
            with acting_as(actor):
                records.change(application, priority=priority, deadline=records.day(deadline))
        first = _papers(records, application, job["company"], 2) if priority == 1 else None
        _papers(records, application, job["company"], 1, letter=letter, previous=first)
        with records.moment(hours=20), acting_as(records.agent), batch():
            records.change(application, salary=salary)
            records.note(job, f"Salary basis: {basis}", application)
            records.note(job, summary, application)


def _shortlisted(records):
    """Leave one draft and one application without documents."""
    # By the agent, needing its letter and a code sample: closing within a week.
    carbon = records.collect(
        "carbon-ledger-emissions",
        "Software engineer, emissions data",
        "Carbon Ledger Foundation",
        "Remote, Europe",
        "feed",
        3.5,
        ("EUR", 65000, 75000),
        POSTINGS["carbon"],
    )
    with records.moment(days=2.5):
        application = records.shortlist(carbon, "agent")
        with acting_as(records.agent), batch():
            application = records.change(
                application,
                priority=1,
                deadline=records.day(5),
                required_documents=["cv", "letter"],
                questions=[
                    {
                        "id": "motivation",
                        "label": "Why do you want to work on open climate data?",
                        "type": "text",
                        "required": True,
                        "max_length": 1500,
                    },
                    {"id": "start", "label": "When can you start?", "type": "text"},
                ],
                answers={"start": "From February 2027."},
                requirements=[
                    {
                        "kind": "attachment",
                        "text": "A link to a public code sample.",
                        "blocking": True,
                        "note": "Which repository should be linked?",
                    }
                ],
            )
    _papers(records, application, carbon["company"], 2)
    # By the owner, no documents yet.
    tessellate = records.collect(
        "tessellate-geospatial-api",
        "Backend engineer, geospatial APIs",
        "Tessellate Maps",
        "Barcelona (hybrid)",
        "europe",
        3,
        ("EUR", 55000, 65000),
        POSTINGS["tessellate"],
    )
    with records.moment(days=2), acting_as(OWNER):
        records.workspace.create_application(
            {
                "job_id": tessellate["id"],
                "priority": 2,
                "requirements": [
                    {
                        "kind": "language",
                        "text": "Fluent English.",
                        "resolved": True,
                        "note": "English at C1.",
                    }
                ],
            }
        )
