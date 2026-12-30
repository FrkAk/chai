"""Google Careers reads only the first public page of an owner's search."""

import json

import httpx
import pytest

from chai.errors import DomainError
from chai.jobs.collectors.google_careers import APPLICATIONS, JOBS, ORIGIN, RESULTS
from chai.jobs.discovery import SourceCreate, SourceTest
from discovery_fixtures import mock_http, open_gate

ROBOTS = ORIGIN + "/robots.txt"
LIST = ORIGIN + RESULTS + "?sort_by=date"
SEARCH = ORIGIN + RESULTS + "?location=Munich%2C%20Germany&sort_by=date"


def check(service, source):
    """Run a queued check through the ordinary worker entry point."""
    service.queue_collection(source["id"])
    task = service.claim_task("test", kind="collect")
    service.run_task(task, "test")
    return service.get_task(task["id"])


def role(number):
    """Make an invented ad with an inaccessible application URL in the source field."""
    row = [None] * 21
    row[0], row[1], row[2], row[7] = str(number), "Kitchen Planner", "/signin", "Tin Kettle"
    row[3] = [None, "<p>Prepare weekday menus.</p>"]
    row[4] = [None, "<p>Plan orders for the kitchen.</p>"]
    row[9] = [["Munich, Germany"], ["Zurich, Switzerland"], ["Remote, Germany"]]
    row[10] = [None, "<p>Work with a small kitchen team.</p>"]
    row[14] = [1770249600, 0]
    return row


def page(rows, total=None):
    """Serialize the inline block in the same form as the results page."""
    data = [rows, None, len(rows) if total is None else total, 20]
    return httpx.Response(
        200,
        html=f"<script>AF_initDataCallback({{key: 'ds:1', data: {json.dumps(data)}}});</script>",
    )


@pytest.fixture
def site(collection, monkeypatch):
    """Reject any request beyond the robots policy and synthetic first page."""
    open_gate(collection[1], "google_careers")
    answers = {
        ROBOTS: httpx.Response(200, text="User-agent: *\nDisallow: /*page="),
        LIST: page([role(1), role(2)]),
        SEARCH: page([role(1), role(2)]),
    }
    calls = []

    def send(request):
        """Return the response for exactly this URL."""
        assert request.method == "GET"
        calls.append(str(request.url))
        return answers[calls[-1]]

    mock_http(monkeypatch, send)
    return answers, calls


def test_keeps_google_filters_and_reads_the_full_ads_from_only_the_first_page(collection, site):
    """Dropping tracking and pagination never opens details or application addresses."""
    workspace, service = collection
    _, calls = site
    pasted = ORIGIN + RESULTS + "?location=Munich%2C%20Germany&page=4&utm_source=test"
    preview = service.preview_source(SourceTest(url=pasted))
    assert calls == [ROBOTS, SEARCH]
    assert preview["kind"] == "google_careers"
    assert preview["on_list"] == 2 and preview["whole_list"] is True
    item = preview["items"][0]
    assert item["company"] == "Tin Kettle"
    assert item["location"] == "Munich, Germany · Zurich, Switzerland · Remote, Germany"
    assert item["metadata"]["is_remote"] is True
    assert item["metadata"]["date_posted"] == "2026-02-05"
    assert "Prepare weekday menus." in item["posting"]
    source = service.create_source(SourceCreate(name="Tin Kettle", url=pasted))
    assert source["url"] == SEARCH
    assert check(service, source)["result"]["created"] == workspace.list_jobs()["total"] == 2
    assert calls == [ROBOTS, SEARCH, ROBOTS, SEARCH]


def test_partial_results_and_other_searches_do_not_mark_jobs_gone(collection, site):
    """A cap, one damaged ad or a different Google search preserves existing jobs."""
    workspace, service = collection
    answers, _ = site
    source = service.create_source(SourceCreate(name="Tin Kettle", url=ORIGIN + JOBS))
    assert check(service, source)["result"]["created"] == 2
    answers[LIST] = page([role(i) for i in range(3, 23)], 31)
    preview = service.preview_source(SourceTest(url=ORIGIN + JOBS))
    assert preview["on_list"] == 31 and preview["read"] == 20
    assert not preview["whole_list"]
    assert "first 20 ads" in preview["diagnostics"][0]["message"]
    task = check(service, source)
    assert task["result"]["created"] == 20
    assert preview["diagnostics"][0]["message"] in task["result"]["diagnostics"][0]["warnings"]
    assert service.read_source(source["id"])["last_run"]["counts"]["first_page_limit"] == 20
    damaged = role(24)
    damaged[3] = damaged[4] = damaged[10] = None
    answers[LIST] = page([role(23), damaged])
    task = check(service, source)
    assert task["result"]["created"] == task["result"]["skipped_ads"] == 1
    answers[SEARCH] = page([])
    search = service.create_source(SourceCreate(name="Tin Kettle", url=SEARCH))
    for _ in range(2):
        assert check(service, search)["state"] == "succeeded"
    assert workspace.list_jobs()["total"] == 23
    assert workspace.list_jobs(signal="no_longer_listed")["total"] == 0
    answers[LIST] = page([])
    for gone in (0, 23):
        task = check(service, source)
        assert task["result"]["listing_empty"]
        assert workspace.list_jobs(signal="no_longer_listed")["total"] == gone


@pytest.mark.parametrize(
    ("reply", "sentence"),
    [
        (httpx.Response(200, html="<p>Changed shape</p>"), "could not read"),
        (httpx.Response(200, html="<title>Before you continue to Google</title>"), "consent"),
        (httpx.Response(200, html="<title>Verify you are human</title>"), "robot check"),
        (httpx.Response(429, headers={"Retry-After": "100"}), "asked chai to slow down"),
    ],
)
def test_refusals_and_changed_data_end_the_preview(collection, site, reply, sentence):
    """No other address is opened after a refusal or a changed page."""
    answers, calls = site
    answers[LIST] = reply
    result = collection[1].preview_source(SourceTest(url=LIST))
    assert not result["items"]
    assert sentence in result["diagnostics"][0]["message"]
    assert calls == [ROBOTS, LIST]


def test_robots_and_an_individual_ad_never_open_the_listing(collection, site):
    """A pasted inner URL is rejected before the gate opens any page."""
    answers, calls = site
    service = collection[1]
    for path in (RESULTS + "12-kitchen-planner", APPLICATIONS + "signin", APPLICATIONS + "apply"):
        with pytest.raises(DomainError, match="Google Careers search"):
            service.preview_source(SourceTest(url=ORIGIN + path))
    assert calls == []
    answers[ROBOTS] = httpx.Response(200, text="User-agent: *\nDisallow: /about/careers")
    preview = service.preview_source(SourceTest(url=LIST))
    assert "does not allow" in preview["diagnostics"][0]["message"]
    assert calls == [ROBOTS]


@pytest.mark.parametrize("part", ["unstructured text", [None, {"markup": "changed"}], []])
def test_a_malformed_section_leaves_the_saved_description_intact(collection, site, part):
    """Keep reading the other ads without replacing an earlier whole ad."""
    workspace, service = collection
    answers, _ = site
    source = service.create_source(SourceCreate(name="Tin Kettle", url=LIST))
    assert check(service, source)["result"]["created"] == 2
    job = next(job for job in workspace.list_jobs()["items"] if job["url"].endswith("/1"))
    saved = workspace.get_job(job["id"])
    damaged = role(1)
    damaged[3] = part
    answers[LIST] = page([damaged, role(3)])
    task = check(service, source)
    assert task["result"]["created"] == task["result"]["skipped_ads"] == 1
    assert workspace.get_job(saved["id"])["posting"] == saved["posting"]


@pytest.mark.parametrize("legacy", [False, True])
def test_a_saved_title_slug_and_the_collected_number_name_the_same_job(collection, site, legacy):
    """Exact Google IDs join current and older URL-only archives."""
    workspace, service = collection
    answers, _ = site
    url = ORIGIN + RESULTS
    saved = workspace.ingest_job(
        {"title": "Kitchen Planner", "url": url + "1-kitchen-planner", "posting": "Plan meals."}
    )
    # Keep a nearby number distinct, even with the same title.
    workspace.ingest_job(
        {"title": "Kitchen Planner", "url": url + "12-kitchen-planner", "posting": "Plan meals."}
    )
    if legacy:
        workspace.db.execute(
            "DELETE FROM job_identities WHERE identity=? AND job_id=?",
            ("google_careers:google:1", saved["id"]),
        )
        workspace.db.execute(
            "UPDATE postings SET identity=? WHERE job_id=?",
            ("url:" + saved["url"], saved["id"]),
        )
    answers[LIST] = page([role(1)])
    source = service.create_source(SourceCreate(name="Tin Kettle", url=LIST))
    task = check(service, source)
    assert task["result"]["created"] == 0 and task["result"]["existing"] == 1
    assert workspace.list_jobs()["total"] == 2
    identity = workspace.db.one(
        "SELECT job_id FROM job_identities WHERE identity='google_careers:google:1'"
    )
    assert identity["job_id"] == saved["id"]


def test_a_foreign_host_does_not_share_a_google_job_number(workspace):
    """Keep the same posting number separate on different hosts."""
    ad = {"title": "Kitchen Planner", "posting": "Plan meals."}
    google = workspace.ingest_job(ad | {"url": ORIGIN + RESULTS + "1-kitchen-planner"})
    foreign = workspace.ingest_job(
        ad | {"url": "https://www.google.com.example.org" + RESULTS + "1-kitchen-planner"}
    )
    assert foreign["id"] != google["id"]
    assert workspace.list_jobs()["total"] == 2
