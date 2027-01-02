"""A large synthetic workspace for the performance budget of the dashboard.

The dashboard's performance budget is measured on 5,000 jobs
and 500 applications. Writing them one by one through the services takes
minutes, so this writes the same rows the services would in one transaction:
jobs with their identities and observations, applications in every stage
(half of the Shortlisted ones Ready), current CV and letter revisions with a PDF
sharing one blob, employer replies and the events of each stage change.
Everything is fictional.
"""

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import get_args

from chai.common import new_id
from chai.models import Building

PDF = b"%PDF-1.4\nSynthetic large-workspace PDF"
# The text a CV or letter derives from its source: about 2,500 characters.
DOCUMENT_TEXT = "\n".join(
    f"• Built reliable data services for team {index}, measured and documented."
    for index in range(32)
)
TITLES = (
    "Data Engineer",
    "Senior Backend Engineer",
    "Platform Engineer",
    "Analytics Engineer",
    "Machine Learning Engineer",
    "Software Engineer",
    "Site Reliability Engineer",
    "Frontend Developer",
)
COMPANIES = ("Example Labs", "Sample Grid", "Northstar Labs", "Fjord Analytics", "Cedar Systems")
LOCATIONS = ("Zurich, Switzerland", "Remote, Europe", "Basel, Switzerland", "Geneva, Switzerland")
STAGES = ("shortlisted", "shortlisted", "applied", "applied", "interview", "offer", "closed")


def stamp(moment):
    return moment.isoformat(timespec="microseconds")


def seed_signals(workspace):
    """Give each job its evidence row and flag one in fifty as a likely duplicate."""
    from chai.jobs.job_signals import FORMAT

    with workspace.db.transaction() as conn:
        conn.execute(
            "INSERT INTO job_signals(job_id,format,content_version,duplicate_checked,"
            "duplicate_of,duplicate_confidence,computed_at) "
            "SELECT id,?,content_version,1,iif(row_number() OVER jobs_by_date%50=0,"
            "lag(id) OVER jobs_by_date,NULL),iif(row_number() OVER jobs_by_date%50=0,0.9,NULL),? "
            "FROM jobs WHERE id NOT IN (SELECT job_id FROM job_signals) "
            "WINDOW jobs_by_date AS (ORDER BY created_at,id)",
            (FORMAT, stamp(datetime.now(UTC))),
        )


def seed_verdicts(workspace):
    """Judge four jobs in five, in every way a job can be, and stop listing every tenth job.

    Half of the answers rest on the search and the background as they are now.
    """
    from chai.jobs.judging.person import still_so

    with workspace.db.transaction() as conn:
        conn.execute(
            "INSERT INTO job_verdicts(job_id,verdict,reason,content_version,looking_for_version,"
            "ruled_out_version,judged_by,judged_at,kept_at,background) "
            "SELECT id,CASE rowid%5 WHEN 0 THEN 'fits' WHEN 1 THEN 'maybe' ELSE 'no_fit' END,"
            "'Synthetic reason.',content_version,rowid%2,0,'agent:Synthetic agent',created_at,"
            "CASE rowid%5 WHEN 3 THEN created_at END,iif(rowid%2,'',?) FROM jobs WHERE rowid%5<4",
            (still_so(conn),),
        )
        conn.execute("UPDATE postings SET unlisted_at=last_seen_at WHERE rowid%10=9")


def seed_large(workspace, jobs, applications, sources=0):
    """Write ``jobs`` jobs and ``applications`` applications (on the first jobs).

    With ``sources``, that many company sources are created and four jobs in five
    are first observed by one of them, so the per-source counts have something to count.
    """
    now = datetime.now(UTC)
    sha = hashlib.sha256(PDF).hexdigest()
    with workspace.db.transaction() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO blobs(sha256,content,size) VALUES(?,?,?)",
            (sha, PDF, len(PDF)),
        )
        source_ids = [new_id() for _ in range(sources)]
        conn.executemany(
            "INSERT INTO sources(id,name,kind,config,created_at,updated_at) VALUES(?,?,?,?,?,?)",
            [
                (
                    source_id,
                    f"{COMPANIES[index % len(COMPANIES)]} board {index}",
                    "greenhouse",
                    json.dumps({"board": f"synthetic{index}"}),
                    stamp(now),
                    stamp(now),
                )
                for index, source_id in enumerate(source_ids)
            ],
        )
        job_rows, identities, postings = [], [], []
        for index in range(jobs):
            job_id, created = new_id(), stamp(now - timedelta(minutes=jobs - index))
            url = f"https://example.test/large/{index}"
            title = TITLES[index % len(TITLES)]
            # Of any four jobs of a triage, two name a moment, one a day and one nothing.
            posted = now - timedelta(days=index % 45, minutes=jobs - index)
            dates = {"date_posted": posted.date().isoformat()} if index % 4 else {}
            if index % 4 > 1:
                dates["published_at"] = posted.strftime("%Y-%m-%dT%H:%M:%SZ")
            job_rows.append(
                (
                    job_id,
                    f"{title} {index:04d}",
                    COMPANIES[index % len(COMPANIES)],
                    LOCATIONS[index % len(LOCATIONS)],
                    url,
                    f"{title} for a synthetic team.\n\nResponsibilities\nBuild reliable services.",
                    "shortlisted"
                    if index < applications
                    else ("dismissed" if index % 3 else "new"),
                    json.dumps({"source": "linkedin", **dates}),
                    created,
                    created,
                )
            )
            identities.append(("url:" + url, job_id))
            source = source_ids[index % sources] if sources and index % 5 else None
            postings.append(
                (new_id(), job_id, source, "url:" + url, url, "{}", sha, created, created)
            )
        conn.executemany(
            "INSERT INTO jobs(id,title,company,location,url,posting,triage,metadata,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            job_rows,
        )
        conn.executemany("INSERT INTO job_identities(identity,job_id) VALUES(?,?)", identities)
        conn.executemany(
            "INSERT INTO postings(id,job_id,source_id,identity,url,payload,content_hash,first_seen_at,"
            "last_seen_at) VALUES(?,?,?,?,?,?,?,?,?)",
            postings,
        )
        buildings = get_args(Building)
        for index in range(applications):
            job_id = job_rows[index][0]
            status = STAGES[index % len(STAGES)]
            app_id = new_id()
            created = now - timedelta(days=60, minutes=index)
            applied = now - timedelta(days=5 + index % 55) if status != "shortlisted" else None
            # Ready is computed: both documents complete. The others lack the letter's PDF.
            ready = status == "shortlisted" and index % 2 == 0
            outcome = (
                ("rejected", "no_response", "not_pursued")[index % 3]
                if status == "closed"
                else None
            )
            if outcome == "not_pursued":
                applied = None
            conn.execute(
                "INSERT INTO applications(id,job_id,status,outcome,applied_at,created_at,updated_at,"
                "priority,deadline,concluded_on,building) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (
                    app_id,
                    job_id,
                    status,
                    outcome,
                    stamp(applied) if applied else None,
                    stamp(created),
                    stamp(now - timedelta(minutes=index)),
                    1 + index % 5 if status == "shortlisted" else None,
                    (now + timedelta(days=index % 30)).date().isoformat()
                    if status == "shortlisted"
                    else None,
                    now.date().isoformat() if outcome == "no_response" else None,
                    buildings[(applications - 1 - index) % len(buildings)],
                ),
            )
            conn.execute(
                "INSERT INTO events(id,job_id,application_id,kind,payload,created_at,subject_type,subject_id,actor) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    new_id(),
                    job_id,
                    app_id,
                    "application_created",
                    json.dumps({"status": "shortlisted"}),
                    stamp(created),
                    "application",
                    app_id,
                    "owner",
                ),
            )
            if status == "shortlisted" and index % 4 == 3:
                continue  # some Shortlisted applications have no document yet
            for kind in ("cv", "letter"):
                document_id = new_id()
                conn.execute(
                    "INSERT INTO documents(id,application_id,kind,title,text,text_from,created_at) "
                    "VALUES(?,?,?,?,?,'tex',?)",
                    (
                        document_id,
                        app_id,
                        kind,
                        "CV" if kind == "cv" else "Letter",
                        f"{job_rows[index][2]}\n{DOCUMENT_TEXT}",
                        stamp(created),
                    ),
                )
                if status == "shortlisted" and not ready and kind == "letter":
                    continue  # its letter waits for the PDF
                conn.execute(
                    "INSERT INTO files(id,sha256,name,media_type,size,document_id,created_at) "
                    "VALUES(?,?,?,?,?,?,?)",
                    (
                        new_id(),
                        sha,
                        f"{kind}.pdf",
                        "application/pdf",
                        len(PDF),
                        document_id,
                        stamp(created),
                    ),
                )
            kind = {"interview": "interview", "offer": "offer", "closed": "rejection"}.get(status)
            if kind and applied and outcome != "no_response":
                conn.execute(
                    "INSERT INTO replies(id,application_id,kind,date,created_by,"
                    "updated_by,created_at,updated_at) VALUES(?,?,?,?,'owner','owner',?,?)",
                    (
                        new_id(),
                        app_id,
                        kind,
                        (applied + timedelta(days=4)).date().isoformat(),
                        stamp(now),
                        stamp(now),
                    ),
                )
