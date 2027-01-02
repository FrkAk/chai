"""Time budgets of the hot REST reads on a large synthetic workspace.

The workspace has 25,000 jobs with their ingest signals and verdicts, 500 applications in
every stage, 20 company sources and career entries (large_fixtures.py). Each route is
read once to warm up, then the median of five reads must stay under its budget.

The budgets were set from the median on an Apple M-series laptop, times three
for a shared CI runner, times two again for noise, rounded up; a route that
outgrows its budget has become several times slower, not a little noisier.
Measured on the laptop (2026-11): applications 24 ms, the reads of Street 38 ms in
all, new 12 ms (29 ms with counts or facets), text search 106 ms;
the three reads of a busy timeline (1,500 entries) 13 ms. Stats must stay
under 50 ms.

Run them alone with ``uv run pytest -m performance``; skip them with
``-m "not performance"``.
"""

import statistics
import time

import pytest
from fastapi.testclient import TestClient

from chai.career import EntryCreate, HighlightCreate, TemplateCreate, background
from chai.jobs.discovery.runs import source_failures
from chai.web.app import create_app
from conftest import BASE_URL
from document_fixtures import guided_application
from large_fixtures import seed_large, seed_signals, seed_verdicts

pytestmark = pytest.mark.performance

JOBS, APPLICATIONS, SOURCES = 25_000, 500, 20
# Reads of Street, the first page, measured together as one budget.
TODAY = (
    "/api/v1/applications?stage=ready&sort=deadline&limit=5",
    "/api/v1/applications?limit=1",
    "/api/v1/applications?stage=shortlisted&sort=deadline&limit=200",
    "/api/v1/applications?needs=reply_overdue&sort=applied&limit=200",
)
BUDGETS_MS = {
    "applications": (("/api/v1/applications?limit=200",), 200),
    "today": (TODAY, 300),
    "jobs new": (("/api/v1/jobs?triage=new&limit=200",), 100),
    "jobs new counts": (("/api/v1/jobs?triage=new&limit=200&include_counts=true",), 200),
    "jobs new facets": (("/api/v1/jobs?triage=new&limit=200&include_facets=true",), 200),
    "jobs by verdict": (("/api/v1/jobs?verdict=relevant&sort=best&limit=200",), 100),
    "jobs unlisted counts": (
        ("/api/v1/jobs?verdict=unlisted&limit=200&include_counts=true",),
        200,
    ),
    "jobs search": (("/api/v1/jobs?q=engineer&limit=200",), 700),
    "stats": (("/api/v1/stats?period=all",), 50),
    "sources with counts": (("/api/v1/sources?limit=100",), 200),
    # Revisions are searched in the text derived from their sources.
    "document search": (("/api/v1/documents?q=Northstar&limit=100",), 50),
}
# The three timeline reads of test_a_busy_timeline_stays_within_its_budget together.
TIMELINE_BUDGET_MS = 100
# The failing sources of the collection status, without its other counts.
FAILURES_BUDGET_MS = 80


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    app = create_app(tmp_path_factory.mktemp("budgets") / "large.sqlite", start_worker=False)
    workspace, career = app.state.workspace, app.state.career
    seed_large(workspace, JOBS, APPLICATIONS, sources=SOURCES)
    seed_signals(workspace)
    for index in range(20):
        entry = career.create_entry(
            EntryCreate(
                kind="project",
                title=f"Synthetic project {index:02d}",
                narrative="Built reliable services.",
                skills=["Python"],
            )
        )
        career.create_highlight(
            HighlightCreate(
                career_id=entry["id"], text=f"Synthetic claim {index:02d}", approved=True
            )
        )
    career.create_template(
        TemplateCreate(name="Synthetic CV", tex="Synthetic TeX", is_default=True)
    )
    seed_verdicts(workspace)
    with TestClient(app, base_url=BASE_URL) as client:
        client.post(
            "/api/v1/auth/setup",
            json={"password": "synthetic-password", "setup_code": app.state.auth.setup_code},
        )
        yield client


def median_ms(client, routes, reads=5):
    for route in routes:
        response = client.get(route)
        assert response.status_code == 200, (route, response.text)
    times = []
    for _ in range(reads):
        started = time.perf_counter()
        for route in routes:
            client.get(route)
        times.append(time.perf_counter() - started)
    return statistics.median(times) * 1000


@pytest.mark.parametrize("name", list(BUDGETS_MS))
def test_hot_reads_stay_within_their_budget(client, name):
    routes, budget = BUDGETS_MS[name]
    elapsed = median_ms(client, routes)
    assert elapsed < budget, f"{name}: {elapsed:.0f} ms, budget {budget} ms"


def test_a_busy_timeline_stays_within_its_budget(client):
    """The first page of the timelines of a job with 1,200 events and 300 notes, with counts."""
    workspace = client.app.state.workspace
    job = workspace.ingest_job({"title": "Busy", "company": "Synthetic", "posting": "Busy."})
    application = guided_application(workspace, job["id"], "Pinned.")
    with workspace.db.transaction() as conn:
        for index in range(1_200):
            stamp = f"2026-{1 + index % 12:02d}-{1 + index % 28:02d}T10:{index % 60:02d}:00+00:00"
            on_application = application["id"] if index % 2 else None
            conn.execute(
                "INSERT INTO events(id,job_id,application_id,kind,payload,created_at,actor) "
                "VALUES(?,?,?,?,?,?,?)",
                (f"busy-{index}", job["id"], on_application, "job_edited", "{}", stamp, "owner"),
            )
            if index % 4 == 0:
                conn.execute(
                    "INSERT INTO notes(id,job_id,application_id,body,created_at,updated_at,"
                    "author) VALUES(?,?,?,?,?,?,?)",
                    (
                        f"busy-{index}",
                        job["id"],
                        on_application,
                        "Note " * 40,
                        stamp,
                        stamp,
                        "owner",
                    ),
                )
    routes = (
        f"/api/v1/applications/{application['id']}/timeline?limit=50",
        f"/api/v1/jobs/{job['id']}/timeline?limit=50",
        f"/api/v1/applications/{application['id']}/timeline?limit=50&kinds=note&who=owner",
    )
    assert client.get(routes[1]).json()["total"] >= 1_500
    elapsed = median_ms(client, routes)
    # The other budgets count the workspace as stated: remove the busy job again.
    workspace.forget_job(job["id"], workspace.get_job(job["id"])["version"])
    assert elapsed < TIMELINE_BUDGET_MS, f"timeline: {elapsed:.0f} ms"


def test_a_long_history_of_failures_stays_within_its_budget(client):
    """Every source has failed each hourly check of 90 days."""
    db = client.app.state.workspace.db
    with db.transaction() as conn:
        conn.execute("UPDATE sources SET enabled=1")
        conn.execute(
            "WITH RECURSIVE hours(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM hours WHERE n<2160) "
            "INSERT INTO collection_runs(id,source_id,source_name,source_version,source_snapshot,"
            "created_at) SELECT s.id||':'||n,s.id,s.name,1,'{}',"
            "strftime('%Y-%m-%dT%H:%M:%f000+00:00','2026-01-01',n||' hours') FROM hours,sources s"
        )
        conn.execute(
            "INSERT INTO tasks(id,kind,source_id,run_id,state,next_run_at,created_at,updated_at) "
            "SELECT id,'collect',source_id,id,'failed',created_at,created_at,created_at "
            "FROM collection_runs"
        )
    assert client.get("/api/v1/collection").json()["sources_failing"] == SOURCES
    times = []
    for _ in range(5):
        with db.connect() as conn:
            started = time.perf_counter()
            source_failures(conn)
            times.append(time.perf_counter() - started)
    elapsed = statistics.median(times) * 1000
    # The other budgets count the workspace as stated: remove the checks again.
    with db.transaction() as conn:
        conn.execute("DELETE FROM collection_runs")
        conn.execute("UPDATE sources SET enabled=0")
    assert elapsed < FAILURES_BUDGET_MS, f"failures: {elapsed:.0f} ms"


def test_the_verdict_groups_of_a_large_workspace_add_up_to_new(client):
    """Unlisted overlaps the three verdict groups that partition new jobs."""
    counts = client.get("/api/v1/jobs?limit=1&include_counts=true").json()["counts"]
    verdicts = counts["verdicts"]
    listed = {
        group: client.get(f"/api/v1/jobs?limit=1&verdict={group}").json()["total"]
        for group in ("relevant", "hidden", "unchecked", "unlisted")
    }
    assert listed == {group: verdicts[group] for group in listed}
    assert all(listed.values()) and 0 < verdicts["hidden_outdated"] < verdicts["hidden"]
    assert (
        sum(listed[group] for group in ("relevant", "hidden", "unchecked")) == counts["new"] > 8_000
    )


def test_the_workspace_is_as_large_as_stated(client):
    jobs = client.get("/api/v1/jobs?limit=1&include_counts=true").json()
    applications = client.get("/api/v1/applications?limit=1").json()
    assert jobs["total"] == JOBS and applications["total"] == APPLICATIONS
    sources = client.get("/api/v1/sources?limit=100").json()["items"]
    assert len([item for item in sources if item["counts"]["found"]]) >= SOURCES // 2


def test_matching_next_stays_within_budget(client):
    """Select and count one waiting job, including the runner's full input."""
    ws = client.app.state.workspace
    ws.set_settings(
        "matching",
        {
            "enabled": True,
            "allowed": {
                "provider": "claude",
                "account": "reader@example.org",
                "background": background.FORM,
                "id": "a" * 32,
                "generation": 0,
                "at": "2026-01-01",
            },
        },
    )
    ws.preferences.update_preferences(
        "looking_for", {"expected_version": 0, "items": [{"text": "Roles: Engineer"}]}
    )
    token = ws.auth.create_token("Synthetic runner", scope="matching")
    headers = {"Authorization": "Bearer " + token["token"]}
    times = []
    for _ in range(6):
        started = time.perf_counter()
        response = client.post("/api/v1/matching/next", headers=headers, json={"ready": "a" * 32})
        times.append(time.perf_counter() - started)
        assert response.status_code == 200 and response.json()["job"]["id"]
    elapsed = statistics.median(times[1:]) * 1000
    assert elapsed < 100, f"matching next: {elapsed:.0f} ms"
