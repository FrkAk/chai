"""Company boards read as their vendors publish them: locations, remote flags, pages, types.

Every payload is synthetic and mirrors the public shape of its vendor's answer.
"""

import html
import json
import time
import tracemalloc
from datetime import UTC, datetime, timedelta
from itertools import pairwise

import httpx
import pytest

from chai import dates
from chai.career.preferences import PreferencesService, PreferencesUpdate
from chai.common import now
from chai.errors import DomainError
from chai.jobs.collectors import company, policy
from chai.jobs.collectors.policy import (
    ProviderBudget,
    ProviderDeferred,
    ProviderPatch,
    provider_for_url,
)
from chai.jobs.discovery import Filters, SourceCreate, SourcePatch, SourcePreview, feeds, tasks
from chai.jobs.discovery.managed import require_destination
from chai.jobs.discovery.models import SourceTest
from chai.jobs.discovery.network import MAX_FEED_BYTES, MAX_LISTING_BYTES
from chai.jobs.discovery.resolution import detect_source
from chai.jobs.discovery.runs import source_failures
from chai.models import JobInput, JobPatch
from chai.store.operations import restore_database
from chai.store.snapshots import export_records
from chai.web.interfaces.core import jobs_create
from discovery_fixtures import mock_http, open_gate, patch_discovery

TEXT = "<p>Design, build and operate the synthetic platform services of Example.</p>"


def collect(kind, answers, *, board="example", locations=(), preview=False, **config):
    """Collect ``kind`` with ``answers``: the first (url fragment, payload) a URL contains."""
    calls = []

    def request(url, **kwargs):
        calls.append(url)
        for fragment, payload in answers:
            if fragment in url:
                if isinstance(payload, Exception):
                    raise payload
                return payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        raise AssertionError(url)

    source = {
        "name": "Example",
        "kind": kind,
        "config": {
            "board": board,
            **config,
            "filters": Filters(locations=list(locations)).model_dump(),
        },
    }
    items = company.collect(source, request, feeds.html_text, preview=preview)
    return [feeds.normalize_posting(item) for item in items], source, calls


def run(service, source):
    service.queue_collection(source["id"])
    task = service.claim_task("test", kind="collect")
    service.run_task(task, "test")
    return service.get_task(task["id"])


def test_a_remote_role_in_a_city_passes_a_remote_filter(monkeypatch):
    rows, _, _ = collect(
        "workable",
        [
            (
                "widget/accounts",
                {
                    "jobs": [
                        {
                            "shortcode": "AB12",
                            "title": "Machine Learning Engineer",
                            "telecommuting": True,
                            "city": "Paris",
                            "state": "Île-de-France",
                            "country": "France",
                            "url": "https://apply.workable.com/j/AB12",
                            "description": TEXT,
                        },
                        {
                            "shortcode": "CD34",
                            "title": "Office Manager",
                            "telecommuting": False,
                            "city": "Paris",
                            "country": "France",
                            "description": TEXT,
                        },
                    ]
                },
            )
        ],
        locations=["Remote"],
    )
    assert [row["metadata"]["external_id"] for row in rows] == ["AB12"]
    assert rows[0]["metadata"]["is_remote"] is True

    # Lever states it as a workplace type, read once the posting is normalized.
    lever = [
        {
            "id": "1",
            "text": "Engineer",
            "workplaceType": "remote",
            "categories": {"location": "Berlin"},
        },
        {
            "id": "2",
            "text": "Engineer",
            "workplaceType": "onsite",
            "categories": {"location": "Berlin"},
        },
    ]
    monkeypatch.setattr(feeds, "_json", lambda url, *names: lever)
    source = {
        "kind": "lever",
        "name": "Example",
        "config": {"board": "example", "filters": Filters(locations=["Remote"]).model_dump()},
    }
    assert [item["metadata"]["external_id"] for item in feeds.fetch_postings(source)] == ["1"]


def test_greenhouse_reads_the_cities_of_a_hybrid_role_from_its_offices():
    offices = {
        "offices": [
            {
                "id": 1,
                "name": "EMEA",
                "location": None,
                "parent_id": None,
                "child_ids": [2],
                "departments": [],
            },
            {
                "id": 2,
                "name": "London",
                "location": "London, United Kingdom",
                "parent_id": 1,
                "child_ids": [],
                "departments": [{"id": 7, "name": "Engineering", "jobs": [{"id": 101}]}],
            },
        ]
    }
    rows, _, calls = collect(
        "greenhouse",
        [
            (
                "/jobs/101",
                {"content": TEXT, "departments": [{"id": 7, "name": "Engineering"}]},
            ),
            (
                "/jobs",
                {
                    "jobs": [
                        {
                            "id": 101,
                            "title": "Engineer",
                            "location": {"name": "Hybrid"},
                            "absolute_url": "https://boards.greenhouse.io/example/jobs/101",
                            "first_published": "2026-03-09T16:05:19-04:00",
                        },
                        {"id": 102, "title": "Engineer", "location": {"name": "Hybrid"}},
                    ]
                },
            ),
            ("/offices", offices),
        ],
        locations=["London"],
    )
    assert len(rows) == 1 and rows[0]["location"] == "Hybrid · London, United Kingdom"
    assert rows[0]["metadata"]["departments"] == ["Engineering"]
    assert rows[0]["metadata"]["date_posted"] == "2026-03-09"
    assert rows[0]["metadata"]["published_at"] == "2026-03-09T20:05:19Z"
    # One offices request a run; the unmatched role costs no detail request.
    assert sum(url.endswith("/offices") for url in calls) == 1
    assert not any(url.endswith("/102") for url in calls)


PERSONIO = b"""<?xml version="1.0" encoding="UTF-8"?>
<workzag-jobs>
  <position>
    <id>7001</id>
    <office>Berlin</office>
    <additionalOffices><office>Hamburg</office><office>Remote</office></additionalOffices>
    <name>Werkstudent Marketing (m/w/d)</name>
    <jobDescriptions>
      <jobDescription><name>Deine Aufgaben</name><value>&lt;p&gt;Du planst Kampagnen.&lt;/p&gt;</value></jobDescription>
    </jobDescriptions>
    <employmentType>working_student</employmentType>
    <schedule>part-time</schedule>
    <createdAt>2026-09-17T07:57:12+00:00</createdAt>
  </position>
  <position>
    <id>7002</id>
    <office>Munich</office>
    <name>Praktikum Data (m/w/d)</name>
    <jobDescriptions>
      <jobDescription><name>Aufgaben</name><value>Daten auswerten.</value></jobDescription>
    </jobDescriptions>
    <employmentType>intern</employmentType>
    <schedule>full-time</schedule>
  </position>
</workzag-jobs>
"""


def test_personio_reads_german_text_other_offices_and_the_com_host():
    rows, _, calls = collect("personio", [("/xml", PERSONIO)], locations=["Hamburg"])
    # Without ?language=en: a position written only in German keeps its text.
    assert calls == ["https://example.jobs.personio.de/xml"]
    assert len(rows) == 1 and "Du planst Kampagnen." in rows[0]["posting"]
    assert rows[0]["location"] == "Berlin · Hamburg · Remote"
    assert rows[0]["metadata"]["job_type"] == "parttime"
    assert rows[0]["metadata"]["date_posted"] == "2026-09-17"
    assert rows[0]["metadata"]["published_at"] == "2026-09-17T07:57:12Z"
    rows, _, _ = collect("personio", [("/xml", PERSONIO)])
    assert rows[1]["metadata"]["job_type"] == "internship"
    assert rows[1]["metadata"]["job_types"] == ["internship", "fulltime"]
    assert rows[1]["metadata"]["job_type_raw"] == ["intern", "full-time"]

    detected = detect_source("https://example.jobs.personio.com/job/7001")
    assert (detected["kind"], detected["config"]["board"]) == ("personio", "example")
    assert provider_for_url("https://example.jobs.personio.com/xml") == "personio"


@pytest.mark.parametrize("outcome", ["english", "denied", "unavailable", "filtered", "paced"])
def test_personio_only_looks_for_missing_selected_text(collection, monkeypatch, outcome):
    """Keep the original listing and copy usable English text only by its position ID."""
    workspace, service = collection
    open_gate(service, "personio")
    default = PERSONIO.replace(
        b"<value>Daten auswerten.</value>", b"<value>&lt;p&gt;&amp;nbsp;&lt;/p&gt;</value>"
    ).replace(
        b"</workzag-jobs>",
        b"<position><id>7004</id><name>Baker</name><office>Bremen</office></position></workzag-jobs>",
    )
    english = (
        PERSONIO.replace(b"Praktikum Data (m/w/d)", b"Data internship")
        .replace(b"Munich", b"London")
        .replace(b"Daten auswerten.", b"Analyze trial data.")
        .replace(b"Du planst Kampagnen.", b"Plan test campaigns.")
        .replace(
            b"</workzag-jobs>",
            b"<position><id>7003</id><name>Test engineer</name><office>Berlin</office>"
            b"<jobDescriptions><jobDescription><value>Test equipment.</value></jobDescription>"
            b"</jobDescriptions></position>"
            b"<position><id>7004</id><jobDescriptions><jobDescription>"
            b"<value>Bake bread.</value></jobDescription></jobDescriptions></position></workzag-jobs>",
        )
    )
    calls = []
    before_request = ProviderBudget.before

    def wait_once(budget, method, url):
        """Simulate a long gate interval just before the English request."""
        if outcome == "paced" and url.endswith("?language=en") and budget.requests:
            raise ProviderDeferred("personio", "provider_interval", now())
        before_request(budget, method, url)

    def send(request):
        """Serve the listing, an exact robots rule and the English response."""
        assert request.url.host == "example.jobs.personio.de"
        path = request.url.raw_path
        calls.append(path)
        if path == b"/xml":
            return httpx.Response(200, content=default)
        if path == b"/robots.txt":
            rule = "Disallow: /xml?language=en$" if outcome == "denied" else "Allow: /"
            return httpx.Response(
                200, text=f"User-agent: *\n{rule}\n", headers={"Content-Type": "text/plain"}
            )
        assert path == b"/xml?language=en"
        return (
            httpx.Response(503)
            if outcome == "unavailable"
            else httpx.Response(200, content=english)
        )

    mock_http(monkeypatch, send)
    monkeypatch.setattr(ProviderBudget, "before", wait_once)
    source = service.create_source(
        SourceCreate(
            name="Example",
            kind="personio",
            config={"board": "example"},
            **({"filters": Filters(locations=["Hamburg"])} if outcome == "filtered" else {}),
        )
    )
    task = run(service, source)
    if outcome == "paced":
        assert task["state"] == "queued" and task["result"]["pending_descriptions"] == 2
        assert workspace.list_jobs()["total"] == 1
        service.run_task(service.claim_task("test", kind="collect"), "test")
        task = service.get_task(task["id"])
    expected = [b"/xml"]
    if outcome != "filtered":
        expected.append(b"/robots.txt")
    if outcome in ("english", "unavailable", "paced"):
        expected.append(b"/xml?language=en")
    assert calls == expected
    assert task["state"] == "succeeded"
    assert task["result"]["unavailable_descriptions"] == (
        2 if outcome in ("denied", "unavailable") else 0
    )
    jobs = {job["title"]: job for job in workspace.list_jobs()["items"]}
    original = workspace.get_job(jobs.pop("Werkstudent Marketing (m/w/d)")["id"])
    assert "Du planst Kampagnen." in original["posting"]
    if outcome in ("english", "paced"):
        recovered = workspace.get_job(jobs.pop("Praktikum Data (m/w/d)")["id"])
        assert recovered["location"] == "Munich"
        assert "Analyze trial data." in recovered["posting"]
        assert "Bake bread." in workspace.get_job(jobs.pop("Baker")["id"])["posting"]
    assert not jobs


@pytest.mark.parametrize("status", [401, 403])
def test_personio_refusal_stops_automatic_checks_and_is_shown_in_preview(
    collection, monkeypatch, discovery_clock, status
):
    """Keep the text already read and wait for an explicit check after refusal."""
    workspace, service = collection
    open_gate(service, "personio")
    default = PERSONIO.replace(b"<value>Daten auswerten.</value>", b"")
    calls = []
    refused = True

    def send(request):
        """Serve the main feed and refuse the English feed."""
        assert request.url.host == "example.jobs.personio.de"
        path = request.url.raw_path
        calls.append(path)
        if path == b"/xml":
            return httpx.Response(200, content=default)
        if path == b"/robots.txt":
            return httpx.Response(404)
        assert path == b"/xml?language=en"
        if refused:
            return httpx.Response(status, headers={"Content-Encoding": "gzip"})
        return httpx.Response(200, content=PERSONIO)

    mock_http(monkeypatch, send)
    config = {"board": "example"}
    source = service.create_source(
        SourceCreate(name="Example", kind="personio", config=config, enabled=True)
    )
    task = run(service, source)
    assert task["state"] == "failed"
    assert task["error"] == "Personio refused access to the English job list."
    assert [job["title"] for job in workspace.list_jobs()["items"]] == [
        "Werkstudent Marketing (m/w/d)"
    ]
    assert calls == [b"/xml", b"/robots.txt", b"/xml?language=en"]

    discovery_clock.advance(2 * 86400)
    service.schedule_due()
    assert service.claim_task("test", kind="collect") is None
    assert len(calls) == 3
    shown = service.list_sources()["items"][0]
    assert shown["next_run_at"] is None
    assert shown["access_refused"]
    assert service.get_collection()["next_run_at"] is None

    service.retry_task(task["id"])
    service.run_task(service.claim_task("test", kind="collect"), "test")
    assert service.get_task(task["id"])["state"] == "failed"
    assert calls[3:] == [b"/robots.txt", b"/xml?language=en"]

    listing = service.preview_source(SourceTest(kind="personio", config=config, only=[]))
    assert listing["diagnostics"][0]["state"] == "ok"
    preview = service.preview_source(
        SourceTest(kind="personio", config=config, only=["personio:example:7002"])
    )
    assert preview["diagnostics"][0]["state"] == "error"
    assert preview["diagnostics"][0]["message"] == task["error"]
    assert calls[5:] == [b"/xml", b"/robots.txt", b"/xml?language=en"]
    assert preview["items"][0]["posting"] == "Deine Aufgaben\n\nDu planst Kampagnen."

    refused = False
    service.retry_task(task["id"])
    service.run_task(service.claim_task("test", kind="collect"), "test")
    assert service.get_task(task["id"])["state"] == "succeeded"
    shown = service.get_source(source["id"])
    assert not shown.get("access_refused") and shown["next_run_at"]
    discovery_clock.advance(2 * 86400)
    service.schedule_due()
    assert service.claim_task("test", kind="collect") is not None


def test_personio_checkpoints_only_the_english_texts_it_needs(collection, monkeypatch):
    """Keep the one useful translation when collection stops before saving the ads."""
    workspace, service = collection
    open_gate(service, "personio")
    default = PERSONIO.replace(b"<value>Daten auswerten.</value>", b"")
    english = PERSONIO.replace(b"Daten auswerten.", b"Analyze trial data.").replace(
        b"Du planst Kampagnen.", b"Unneeded text. " * 1000
    )
    calls = []

    def send(request):
        """Serve both feeds with invented descriptions."""
        assert request.url.host == "example.jobs.personio.de"
        path = request.url.raw_path
        calls.append(path)
        if path == b"/robots.txt":
            return httpx.Response(404)
        assert path in (b"/xml", b"/xml?language=en")
        return httpx.Response(200, content=default if path == b"/xml" else english)

    fetch_postings = tasks.fetch_postings

    def stop_after_checkpoint(source):
        """Stop after the adapter checkpoints the English answer."""

        def stop(_):
            """End the attempt before the first ad is stored."""
            raise ProviderDeferred("personio", "collection_batch")

        source["on_item"] = stop
        return fetch_postings(source)

    mock_http(monkeypatch, send)
    source = service.create_source(
        SourceCreate(name="Example", kind="personio", config={"board": "example"})
    )
    with monkeypatch.context() as stopping:
        stopping.setattr(tasks, "fetch_postings", stop_after_checkpoint)
        task = run(service, source)
    assert task["state"] == "queued"
    checkpoint = service.get_task(task["id"], include_checkpoint=True)["payload"]["checkpoint"]
    assert checkpoint["responses"]["https://example.jobs.personio.de/xml?language=en"] == {
        "7002": "Aufgaben\n\nAnalyze trial data."
    }

    service.db.execute("UPDATE tasks SET next_run_at=? WHERE id=?", (now(), task["id"]))
    service.run_task(service.claim_task("test", kind="collect"), "test")
    assert service.get_task(task["id"])["state"] == "succeeded"
    assert workspace.list_jobs()["total"] == 2
    assert calls == [b"/xml", b"/robots.txt", b"/xml?language=en"]


def test_reviewed_personio_only_allows_the_default_feed_robots_and_exact_english_feed():
    """The reviewed source can read its own English feed and the rules that govern it."""
    source = {"kind": "personio", "config": {"board": "example"}}
    base = "https://example.jobs.personio.de"
    for path in ("/xml", "/xml?language=en", "/robots.txt"):
        require_destination(source, "GET", base + path)
    for url in (
        base + "/xml?language=de",
        base + "/xml?language=en&extra=true",
        "https://other.jobs.personio.de/xml?language=en",
    ):
        with pytest.raises(DomainError, match="reviewed source"):
            require_destination(source, "GET", url)


def smartrecruiters_row(number, **place):
    return {
        "id": str(number),
        "name": f"Engineer {number}",
        "releasedDate": "2026-11-15T12:18:34.522Z",
        "location": {"city": "Stuttgart", "region": "Baden-Württemberg", "country": "de", **place},
        "typeOfEmployment": {"id": "permanent", "label": "Full-time"},
    }


def test_smartrecruiters_matches_country_names_and_knows_its_total():
    listing = {
        "offset": 0,
        "limit": 100,
        "totalFound": 2,
        "content": [
            smartrecruiters_row(
                1, fullLocation="Stuttgart, Baden-Württemberg, Germany", remote=False, hybrid=True
            ),
            smartrecruiters_row(
                2, city="Lyon", country="fr", fullLocation="Lyon, France", remote=True
            ),
        ],
    }
    detail = {"jobAd": {"sections": {"jobDescription": {"text": TEXT}}}}
    rows, _, _ = collect(
        "smartrecruiters", [("postings?", listing), ("postings/", detail)], locations=["Germany"]
    )
    assert [row["location"] for row in rows] == ["Stuttgart, Baden-Württemberg, Germany"]
    assert rows[0]["metadata"]["workplace_type"] == "hybrid"
    assert rows[0]["metadata"]["job_type"] == "fulltime"
    rows, _, _ = collect(
        "smartrecruiters", [("postings?", listing), ("postings/", detail)], locations=["Remote"]
    )
    assert [row["metadata"]["external_id"] for row in rows] == ["2"]

    # Exactly max_candidates roles: the stated total says the board was read whole.
    pages = {
        offset: {
            "totalFound": 200,
            "content": [smartrecruiters_row(offset + number) for number in range(100)],
        }
        for offset in (0, 100)
    }
    _, source, calls = collect(
        "smartrecruiters",
        [("offset=0", pages[0]), ("offset=100", pages[100]), ("postings/", detail)],
        max_results=1,
        max_candidates=200,
    )
    assert not source.get("candidate_capped")
    assert sum("offset=" in url for url in calls) == 2


def join_page(state):
    return (
        '<script id="__NEXT_DATA__" type="application/json">'
        + json.dumps({"props": {"pageProps": {"pageData": state}}})
        + "</script>"
    ).encode()


def join_job(number):
    return {
        "id": number,
        "idParam": f"{number}-engineer",
        "title": f"Engineer {number}",
        "city": {"cityName": "Berlin", "countryName": "Germany"},
        "createdAt": "2026-05-04T14:49:10.217Z",
        "employmentType": {"name": "Employee"},
        "workplaceType": "HYBRID",
    }


def test_joincom_reads_every_page_once_and_keeps_the_listing_location():
    pagination = {"pageCount": 2, "pageSize": 5, "total": 6}
    first = {"jobs": {"items": [join_job(n) for n in range(1, 6)], "pagination": pagination}}
    # Pages overlap: job 5 is listed again on page two.
    second = {"jobs": {"items": [join_job(5), join_job(6)], "pagination": pagination}}
    detail = {
        "job": {
            "description": TEXT,
            "city": {"cityName": "Berlin", "countryName": "Deutschland"},
            "employmentType": {"googleType": "FULL_TIME", "name": "Angestellte/r"},
        }
    }
    rows, source, calls = collect(
        "joincom",
        [("?page=2", join_page(second)), ("-engineer", join_page(detail)), ("", join_page(first))],
        locations=["Germany"],
    )
    assert sorted(row["metadata"]["external_id"] for row in rows) == [str(n) for n in range(1, 7)]
    assert {row["location"] for row in rows} == {"Berlin, Germany"}
    assert rows[0]["metadata"]["job_type"] == "fulltime"
    assert rows[0]["metadata"]["workplace_type"] == "hybrid"
    assert rows[0]["metadata"]["date_posted"] == "2026-05-04"
    assert not source.get("candidate_capped")
    assert calls.count("https://join.com/companies/example?page=2") == 1


def test_rippling_gives_one_item_per_role_with_every_location():
    listing = [
        {
            "uuid": "a1",
            "name": "Account Executive",
            "url": "https://ats.rippling.com/example/jobs/a1",
            "workLocation": {"label": "Boston, MA", "id": "Boston, MA"},
        },
        {
            "uuid": "a1",
            "name": "Account Executive",
            "url": "https://ats.rippling.com/example/jobs/a1",
            "workLocation": {"label": "Austin, TX", "id": "Austin, TX"},
        },
        {"uuid": "b2", "name": "Analyst", "workLocation": {"label": "Remote", "id": "Remote"}},
    ]
    detail = {
        "description": {"role": TEXT},
        "employmentType": {"label": "SALARIED_FT", "id": "Salaried, full-time"},
        "createdOn": "2026-10-06T16:36:07.947000-07:00",
    }
    rows, _, calls = collect("rippling", [("/jobs/", detail), ("/jobs", listing)])
    assert [(row["source_key"], row["location"]) for row in rows] == [
        ("rippling:example:a1", "Boston, MA · Austin, TX"),
        ("rippling:example:b2", "Remote"),
    ]
    assert rows[0]["metadata"]["job_type"] == "fulltime"
    assert len(calls) == 3


def oracle_listing(rows, total):
    return {"items": [{"TotalJobsCount": total, "requisitionList": rows}]}


def oracle_row(number, *secondary):
    return {
        "Id": str(number),
        "Title": f"Engineer {number}",
        "PrimaryLocation": "New York, NY, United States",
        "PostedDate": "2026-11-13",
        "secondaryLocations": [{"Name": name, "CountryCode": "US"} for name in secondary],
    }


def test_oracle_matches_secondary_locations_and_checks_its_site():
    site = ("recruitingCESites/CX", {"SiteNumber": "CX", "SiteName": "Careers"})
    detail = ("Details?", {"items": [{"ExternalDescriptionStr": TEXT}]})
    listing = oracle_listing([oracle_row(1, "Plano, TX, United States"), oracle_row(2)], 2)
    rows, _, calls = collect(
        "oracle",
        [site, detail, ("JobRequisitions?", listing)],
        board="example.fa.oraclecloud.com/CX",
        locations=["Plano"],
    )
    assert [row["location"] for row in rows] == [
        "New York, NY, United States · Plano, TX, United States"
    ]
    assert calls[0].endswith("/recruitingCESites/CX?onlyData=true")

    # Exactly max_candidates roles with a known total: not capped.
    page = oracle_listing([oracle_row(n) for n in range(50)], 50)
    _, source, _ = collect(
        "oracle",
        [site, detail, ("JobRequisitions?", page)],
        board="example.fa.oraclecloud.com/CX",
        max_results=1,
        max_candidates=50,
    )
    assert not source.get("candidate_capped")

    # An unknown site would answer with the default site's jobs: it is refused instead.
    missing = DomainError(502, "source_http", "HTTP 404", {"http_status": 404})
    with pytest.raises(DomainError) as caught:
        collect(
            "oracle",
            [("recruitingCESites/", missing), ("JobRequisitions?", listing)],
            board="example.fa.oraclecloud.com/NOPE",
        )
    assert caught.value.code == "board_unavailable"
    assert caught.value.message == (
        "Chai found no open job list for “example.fa.oraclecloud.com/NOPE” at Oracle. "
        "Check the address of their careers page."
    )


def test_recruitee_joins_its_locations_and_drops_inline_images():
    image = "data:image/png;base64," + "iVBORw0KGgo" * 50000
    offer = {
        "id": 1,
        "title": "Support Lead",
        "careers_url": "https://example.recruitee.com/o/support-lead",
        "location": "Sofia, Sofia (stolitsa), Bulgaria",
        "city": "Sofia",
        "country": "Bulgaria",
        "locations": [
            {"name": "Sofia", "city": "Sofia", "state": "Sofia (stolitsa)", "country": "Bulgaria"},
            {"name": "Istanbul", "city": "İstanbul", "state": "İstanbul", "country": "Türkiye"},
        ],
        "description": f'{TEXT}<img src="{image}">',
        "requirements": "",
        "remote": False,
        "hybrid": True,
        "employment_type_code": "fulltime_fixed_term",
        "published_at": "2026-10-27 12:11:34 UTC",
    }
    # Escaped as JSON escapes a slash, too.
    body = json.dumps({"offers": [offer]}).replace("/", "\\/").encode()
    checkpoint = {}
    calls = []

    def request(url, **kwargs):
        calls.append(url)
        return body

    source = {
        "name": "Example",
        "kind": "recruitee",
        "config": {"board": "example", "filters": Filters(locations=["Türkiye"]).model_dump()},
        "checkpoint": checkpoint,
        "on_checkpoint": lambda value: None,
    }
    items = [
        feeds.normalize_posting(item) for item in company.collect(source, request, feeds.html_text)
    ]
    assert len(items) == 1
    assert items[0]["location"] == "Sofia, Sofia (stolitsa), Bulgaria · İstanbul, İstanbul, Türkiye"
    assert items[0]["metadata"]["workplace_type"] == "hybrid"
    assert items[0]["metadata"]["job_types"] == ["fulltime", "temporary"]
    assert items[0]["metadata"]["job_type_raw"] == "fulltime_fixed_term"
    assert items[0]["metadata"]["published_at"] == "2026-10-27T12:11:34Z"
    assert "base64" not in items[0]["posting"] and "Design, build" in items[0]["posting"]


def test_bamboohr_waits_for_the_country_and_reads_type_and_remote():
    listing = {
        "result": [
            {
                "id": "15",
                "jobOpeningName": "Security Engineer",
                "employmentStatusLabel": "Full-Time Netherlands",
                "location": {"city": "Mayfair", "state": "London, City of"},
                "atsLocation": {"country": None, "state": None, "province": None, "city": None},
                "isRemote": None,
                "locationType": "1",
            },
            {
                "id": "16",
                "jobOpeningName": "Analyst",
                "employmentStatusLabel": "Part-Time",
                "location": {"city": None, "state": None},
                "atsLocation": {"country": "Germany", "state": None, "city": "Berlin"},
                "isRemote": None,
                "locationType": "0",
            },
        ]
    }

    def detail(country):
        return {
            "result": {
                "jobOpening": {
                    "description": TEXT,
                    "location": {
                        "city": "Mayfair",
                        "state": "London, City of",
                        "postalCode": "W1S 2BX",
                        "addressCountry": country,
                    },
                    "datePosted": "2026-06-04",
                }
            }
        }

    rows, _, calls = collect(
        "bamboohr",
        [("/careers/15/", detail("United Kingdom")), ("/careers/list", listing)],
        locations=["United Kingdom"],
    )
    assert [row["location"] for row in rows] == ["Mayfair, London, City of, United Kingdom"]
    assert rows[0]["metadata"]["job_type"] == "fulltime"
    assert rows[0]["metadata"]["is_remote"] is True
    assert rows[0]["metadata"]["workplace_type"] == "remote"
    assert rows[0]["metadata"]["country"] == "United Kingdom"
    # The Berlin role names its country in the listing: filtered out without a detail.
    assert not any("/careers/16/" in url for url in calls)


@pytest.mark.parametrize(
    ("kind", "board"),
    [
        ("greenhouse", "example"),
        ("workable", "example"),
        ("recruitee", "example"),
        ("personio", "example"),
        ("teamtailor", "example"),
        ("rippling", "example"),
        ("joincom", "example"),
        ("ashby", "example"),
        ("lever", "example"),
    ],
)
def test_a_missing_board_is_named_and_not_retried(collection, monkeypatch, kind, board):
    _, service = collection
    calls = []

    def send(request):
        calls.append(str(request.url))
        return httpx.Response(404, text="Not found")

    mock_http(monkeypatch, send)
    source = service.create_source(SourceCreate(name="Example", kind=kind, config={"board": board}))
    task = run(service, source)
    assert task["state"] == "failed" and len(calls) == 1
    assert task["result"]["attempt_history"][-1]["reason"] == "board_unavailable"
    assert f"“{board}”" in task["error"]


def test_a_redirect_to_the_vendor_home_page_is_a_missing_board(collection, monkeypatch):
    _, service = collection
    calls = []

    def send(request):
        calls.append(str(request.url))
        return httpx.Response(302, headers={"Location": "https://www.bamboohr.com/"})

    mock_http(monkeypatch, send)
    source = service.create_source(
        SourceCreate(name="Example", kind="bamboohr", config={"board": "example"})
    )
    task = run(service, source)
    assert task["state"] == "failed" and calls == ["https://example.bamboohr.com/careers/list"]
    assert task["result"]["attempt_history"][-1]["reason"] == "board_unavailable"


def test_an_empty_board_unlists_its_jobs_only_when_the_next_run_confirms_it(
    collection, monkeypatch
):
    workspace, service = collection
    listing = {"value": [smartrecruiters_row(1), smartrecruiters_row(2)]}

    def send(request):
        url = str(request.url)
        if "postings?" in url:
            return httpx.Response(
                200, json={"totalFound": len(listing["value"]), "content": listing["value"]}
            )
        return httpx.Response(200, json={"jobAd": {"sections": {"jobDescription": {"text": TEXT}}}})

    mock_http(monkeypatch, send)
    service.update_provider(
        "smartrecruiters",
        ProviderPatch(
            expected_version=service.providers.get("smartrecruiters")["version"],
            min_interval_seconds=0,
        ),
    )
    source = service.create_source(
        SourceCreate(name="Example", kind="smartrecruiters", config={"board": "Example"})
    )
    assert run(service, source)["state"] == "succeeded"
    assert workspace.list_jobs()["total"] == 2
    listing["value"] = []
    first = run(service, source)
    assert first["state"] == "succeeded" and not first["result"].get("unlisted")
    assert first["result"]["listing_empty"]
    assert workspace.list_jobs(signal="no_longer_listed")["total"] == 0
    second = run(service, source)
    assert second["result"]["unlisted"] == 2
    assert workspace.list_jobs(signal="no_longer_listed")["total"] == 2


def test_rss_dates_and_job_types_share_one_vocabulary(monkeypatch):
    feed = (
        b"<rss><channel><item><guid>1</guid><title>Engineer</title>"
        b"<link>https://example.org/1</link><description>Build APIs</description>"
        b"<pubDate>Wed, 21 Oct 2026 12:54:56 +0000</pubDate></item></channel></rss>"
    )
    monkeypatch.setattr(feeds, "fetch_bytes", lambda *args, **kwargs: feed)
    rows = feeds.fetch_postings(
        {"kind": "rss", "name": "Example", "config": {"url": "https://example.org/feed"}}
    )
    assert rows[0]["metadata"]["date_posted"] == "2026-10-21"
    assert rows[0]["metadata"]["published_at"] == "2026-10-21T12:54:56Z"

    table = {
        "fulltime_fixed_term": ["fulltime", "temporary"],  # Recruitee
        "fulltime_permanent": ["fulltime"],
        "full-or-part-time": ["fulltime", "parttime"],  # Personio
        "working_student": ["parttime"],
        "Full-Time Netherlands": ["fulltime"],  # BambooHR
        "Part-Time": ["parttime"],
        "SALARIED_FT": ["fulltime"],  # Rippling
        "FULL_TIME": ["fulltime"],  # JOIN
        "FullTime": ["fulltime"],  # Ashby
        "Contractor": ["contract"],
        "Internship": ["internship"],
        "International Sales": [],
        "Employee": [],
        "fulltime": ["fulltime"],  # Keep values the filter already accepts
        "internship": ["internship"],
        "perdiem": [],
    }
    assert {value: feeds.job_types([value]) for value in table} == table
    first = feeds.normalize_posting({"metadata": {"job_type": "Full-Time Netherlands"}})
    assert first["metadata"]["job_type"] == "fulltime"
    assert first["metadata"]["job_type_raw"] == "Full-Time Netherlands"
    # Normalizing again keeps the board's value.
    assert feeds.normalize_posting(first)["metadata"] == first["metadata"]


def test_a_publication_time_is_kept_in_utc_and_a_date_stays_a_date():
    """Each source's date form gives the day it names and, with a zone, the UTC moment."""
    table = {  # given: (date_posted, published_at)
        "2026-03-09T16:05:19-04:00": ("2026-03-09", "2026-03-09T20:05:19Z"),  # Greenhouse
        "2026-09-17T07:57:12+00:00": ("2026-09-17", "2026-09-17T07:57:12Z"),  # Personio
        "2026-10-27 12:11:34 UTC": ("2026-10-27", "2026-10-27T12:11:34Z"),  # Recruitee
        # RSS: the day the feed names, the moment in UTC.
        "Wed, 21 Oct 2026 23:54:56 -0200": ("2026-10-21", "2026-10-22T01:54:56Z"),
        "Wed, 21 Oct 2026 12:54 GMT": ("2026-10-21", "2026-10-21T12:54:00Z"),
        1793270300000: ("2026-10-29", "2026-10-29T10:38:20Z"),  # Lever, milliseconds
        1797624033: ("2026-12-18", "2026-12-18T20:00:33Z"),  # seconds
        "2026-11-13": ("2026-11-13", None),
        "2024-02-29T24:00": ("2024-02-29", None),
        "2026-03-01T24:00:00+01:00": ("2026-03-01", "2026-03-01T23:00:00Z"),
        "2026-12-31T24:00:00.0000000Z": ("2026-12-31", "2027-01-01T00:00:00Z"),
        "2026-03-01T00:30:00,1234567+0100": ("2026-03-01", "2026-02-28T23:30:00Z"),
        # A time without its zone, or RFC 822's unknown zone, says only the day.
        "2026-10-27T12:11:34": ("2026-10-27", None),
        "Wed, 21 Oct 2026 12:54:56 -0000": ("2026-10-21", None),
        # A moment that UTC cannot hold keeps its day.
        "0001-01-01T00:30:00+01:00": ("0001-01-01", None),
        "Fri, 31 Dec 9999 23:00:00 -0200": ("9999-12-31", None),
        "soon": (None, None),
    }
    for given, (day, moment) in table.items():
        metadata = feeds.normalize_posting({"metadata": {"published_at": given}})["metadata"]
        assert (metadata["date_posted"], metadata.get("published_at")) == (day, moment), given
        assert metadata["published_raw"] == given
        precision = "time" if moment else "date" if day else None
        assert metadata.get("published_precision") == precision, given
        # Normalizing again reads its own values and keeps the source's.
        assert feeds.normalize_posting({"metadata": metadata})["metadata"] == metadata

    # A portal's date is a date; a refresh with a new time replaces the archived one.
    portal = feeds.normalize_posting({"metadata": {"date_posted": "2026-11-13"}})["metadata"]
    assert portal["published_precision"] == "date" and "published_at" not in portal
    archived = feeds.normalize_posting({"metadata": {"published_at": 1797624033}})["metadata"]
    refreshed = feeds.normalize_posting(
        {"metadata": {**archived, "published_at": "2026-12-19T09:30:00+01:00"}}
    )["metadata"]
    assert refreshed["published_at"] == "2026-12-19T08:30:00Z"
    assert refreshed["published_raw"] == "2026-12-19T09:30:00+01:00"
    # A board that re-dates a posting in the archive's own form replaces the kept value.
    for first, again in (
        ("2026-11-13", "2026-11-20"),
        ("2026-10-27T10:00:00Z", "2026-11-20T10:00:00Z"),
    ):
        kept = feeds.normalize_posting({"metadata": {"published_at": first}})["metadata"]
        redated = feeds.normalize_posting({"metadata": {**kept, "published_at": again}})
        assert redated["metadata"]["published_raw"] == again, again


@pytest.mark.parametrize(
    "raw",
    [
        "2026-02-30",
        "2026-03-01oops",
        "2026-03-01X04:30:00Z",
        "2026-03-00T24:00:00+01:00",
        "2026-03-01T24:00:00.0000001Z",
        "2026-03-01T04:30:00+01:65",
        "2026-03-01T04:30:00-0160",
        "2026-03-01T04:30:00+24:00",
        "Wed, 21 Oct 2026 12:54:56 +0165",
        "Wed, 21 Oct 2026 12:54:5 +0165",
        "Wed, 21 Oct 2026 12:54 -165",
        "Wed, 21 Oct 2026 12:54:56 0165",
    ],
)
def test_invalid_publication_keeps_only_the_source_string(raw):
    """Neither detection nor the archived posting can rely on a malformed date."""
    assert dates.published(raw) is None
    item = feeds.normalize_posting({"metadata": {"published_at": raw}})
    metadata = item["metadata"]
    assert metadata["published_raw"] == raw and metadata["date_posted"] is None
    assert "published_at" not in metadata and "published_precision" not in metadata
    assert feeds.normalize_posting(item) == item


@pytest.mark.parametrize("value", [True, ["2026-03-01"], {"date": "2026-03-01"}])
def test_publication_requires_a_string_or_epoch(value):
    """Unexpected field types supply no publication evidence."""
    metadata = feeds.normalize_posting({"metadata": {"published_at": value}})["metadata"]
    assert metadata["date_posted"] is None
    assert "published_raw" not in metadata and "published_at" not in metadata


def test_a_revised_publication_can_name_another_day_at_the_same_instant():
    """Only replaying the normalized timestamp should keep the old written day."""
    item = feeds.normalize_posting({"metadata": {"published_at": "2026-02-28T23:30:00Z"}})
    raw = "2026-03-01T00:30:00+01:00"
    revised = feeds.normalize_posting({"metadata": {**item["metadata"], "published_at": raw}})
    assert revised["metadata"]["date_posted"] == "2026-03-01"
    assert revised["metadata"]["published_raw"] == raw
    assert revised["metadata"]["published_at"] == "2026-02-28T23:30:00Z"
    assert feeds.normalize_posting(revised) == revised


def test_a_large_listing_is_read_and_a_larger_one_is_named(collection, monkeypatch):
    _, service = collection
    size = {"value": MAX_FEED_BYTES + 1024}

    def send(request):
        padding = "x" * (size["value"] - 200)
        return httpx.Response(
            200,
            json={"jobs": [{"id": "1", "title": "Engineer", "descriptionPlain": padding}]},
        )

    mock_http(monkeypatch, send)
    source = service.create_source(
        SourceCreate(name="Example", kind="ashby", config={"board": "example"})
    )
    assert run(service, source)["state"] == "succeeded"
    size["value"] = MAX_LISTING_BYTES + 1024
    task = run(service, source)
    assert task["state"] == "failed"
    assert task["result"]["attempt_history"][-1]["reason"] == "source_too_large"
    assert "“example” at Ashby is larger than" in task["error"]
    assert "“example”" in task["error"] and "64 MB" in task["error"]


def greenhouse_jobs(count, content=True):
    """A synthetic board; the listing escapes each description as Greenhouse does."""
    return {
        "jobs": [
            {
                "id": 9000 + index,
                "title": f"Engineer {index}",
                "location": {"name": "Remote"},
                "absolute_url": f"https://boards.greenhouse.io/example/jobs/{9000 + index}",
                **(
                    {
                        "content": html.escape(f"<p>Build service {index} &amp; run it.</p>"),
                        "departments": [{"id": 7, "name": "Engineering"}],
                    }
                    if content
                    else {}
                ),
            }
            for index in range(count)
        ]
    }


def test_a_greenhouse_board_reads_every_description_in_one_listing(collection, monkeypatch):
    workspace, service = collection
    calls = []

    def send(request):
        calls.append(str(request.url))
        if request.url.path.endswith("/offices"):
            return httpx.Response(200, json={"offices": []})
        return httpx.Response(200, json=greenhouse_jobs(254))

    mock_http(monkeypatch, send)
    source = service.create_source(
        SourceCreate(
            name="Example", kind="greenhouse", config={"board": "example", "max_results": 300}
        )
    )
    assert run(service, source)["state"] == "succeeded"
    assert len(calls) <= 3 and not any("/jobs/" in url for url in calls)
    assert workspace.list_jobs()["total"] == 254
    assert not service.db.one("SELECT 1 FROM settings WHERE key LIKE 'opened_ads:%'")

    # The text equals what one detail request a job reads.
    bulk, _, _ = collect("greenhouse", [("/jobs", greenhouse_jobs(3)), ("/offices", {})])
    details = [
        (f"/jobs/{row['id']}", {key: row[key] for key in ("content", "departments")})
        for row in greenhouse_jobs(3)["jobs"]
    ]
    single, _, calls = collect(
        "greenhouse", [*details, ("/jobs", greenhouse_jobs(3, content=False)), ("/offices", {})]
    )
    assert sum("/jobs/" in url for url in calls) == 3
    assert [row["posting"] for row in bulk] == [row["posting"] for row in single]
    assert bulk[0]["posting"] == "Build service 0 & run it."
    assert bulk[0]["metadata"]["departments"] == ["Engineering"]


def test_a_greenhouse_row_without_text_stays_pending_in_the_checkpoint():
    listing = greenhouse_jobs(3)
    listing["jobs"][1]["content"] = ""
    checkpoint, calls = {}, []

    def request(url, **kwargs):
        calls.append(url)
        if "/jobs/" in url:
            raise ProviderDeferred("greenhouse", "collection_batch")
        return json.dumps(listing if "/jobs" in url else {}).encode()

    source = {
        "name": "Example",
        "kind": "greenhouse",
        "config": {"board": "example"},
        "checkpoint": checkpoint,
    }
    rows = company.collect(source, request, feeds.html_text)
    assert calls[-1].endswith("/jobs/9001") and len(calls) == 3
    assert checkpoint["pending_details"] == 1 and not checkpoint["complete"]
    assert [row["metadata"]["description_status"] for row in rows] == [
        "complete",
        "pending",
        "complete",
    ]


def test_a_greenhouse_board_too_large_for_one_listing_reads_details():
    too_large = DomainError(422, "source_too_large", "Too large.", {"maximum_bytes": 1})
    listing = greenhouse_jobs(1, content=False)
    detail = {"content": TEXT, "application_deadline": "2026-03-01T20:00:00Z"}
    calls = []

    def request(url, **kwargs):
        """Only the detail gives the date."""
        calls.append(url)
        if url.endswith("/jobs?content=true"):
            raise too_large
        if url.endswith("/offices"):
            return b"{}"
        return json.dumps(detail if url.endswith("/jobs/9000") else listing).encode()

    source = {"name": "Example", "kind": "greenhouse", "config": {"board": "example"}}
    rows = company.collect(source, request, feeds.html_text)
    assert calls[:2] == [
        "https://boards-api.greenhouse.io/v1/boards/example/jobs?content=true",
        "https://boards-api.greenhouse.io/v1/boards/example/jobs",
    ]
    assert rows[0]["posting"] and calls[-1].endswith("/jobs/9000")
    first = feeds.normalize_posting(rows[0])
    assert first["metadata"]["application_deadline"] == "2026-03-01"

    known = {first["source_key"]: first["metadata"]}
    source["known_posting"] = lambda key: first["posting"]
    source["detail_checked"] = source["detail_checks"]
    calls.clear()
    second = company.collect(source, request, feeds.html_text, known=known)
    assert not any(url.endswith("/jobs/9000") for url in calls)
    assert feeds.normalize_posting(second[0])["metadata"]["application_deadline"] == "2026-03-01"

    listing["jobs"][0]["application_deadline"] = None
    third = company.collect(source, request, feeds.html_text, known=known)
    assert "application_deadline" not in feeds.normalize_posting(third[0])["metadata"]


def test_scheduled_fallback_keeps_the_small_list_and_counts_a_missing_page():
    """A missing ad in the first turn cannot hide later ads or disappear from the counts."""
    checkpoint, calls = {}, []
    source = {
        "name": "Example",
        "kind": "greenhouse",
        "config": {"board": "example", "max_results": 1},
        "scheduled": True,
        "checkpoint": checkpoint,
    }

    def request(url, **kwargs):
        """Only the plain list fits. Its first ad has gone."""
        path = url.rsplit("/", 1)[-1]
        calls.append(path)
        if path == "jobs?content=true":
            raise DomainError(422, "source_too_large", "Too large.")
        if path == "jobs":
            return json.dumps(greenhouse_jobs(2, content=False)).encode()
        if path == "9000":
            raise DomainError(422, "source_http", "Gone.", {"http_status": 410})
        return json.dumps({"content": TEXT} if path == "9001" else {}).encode()

    company.collect(source, request, feeds.html_text)
    assert not checkpoint["complete"] and checkpoint["postponed_descriptions"] == 1
    [item] = company.collect(source, request, feeds.html_text)
    assert item["posting"] and checkpoint["complete"]
    assert checkpoint["unavailable_descriptions"] == 1
    assert calls == ["jobs?content=true", "jobs", "offices", "9000", "9001"]


def test_greenhouse_labels_drop_placeholder_and_repeated_offices():
    def office(id, name, location, job, parent=None):
        return {
            "id": id,
            "name": name,
            "location": location,
            "parent_id": parent,
            "departments": [{"id": 7, "name": "Engineering", "jobs": [{"id": job}]}],
        }

    listing = greenhouse_jobs(3)
    listing["jobs"][0]["location"] = {"name": "Remote, Poland"}
    listing["jobs"][1]["location"] = {"name": "No Office"}
    listing["jobs"][2]["location"] = {"name": "Hybrid"}
    offices = {
        "offices": [
            office(1, "No Office", None, 9000),
            office(2, "Poland", "Poland", 9000),
            office(3, "Turkey", "Istanbul, Turkey", 9000),
            office(4, "Berlin", "Berlin, Germany", 9001),
            # The region and its city both list the role: the city names it.
            office(5, "EMEA", None, 9002),
            office(6, "Zurich", "Zurich, Switzerland", 9002, parent=5),
            office(7, "Zurich HQ", "Zurich", 9002, parent=5),
        ]
    }
    rows, _, _ = collect("greenhouse", [("/jobs", listing), ("/offices", offices)])
    assert [row["location"] for row in rows] == [
        "Remote, Poland · Istanbul, Turkey",
        "Berlin, Germany",
        "Hybrid · Zurich, Switzerland",
    ]
    assert company.places(" Paris ", "N/A", "Paris", "New York", "York") == (
        "Paris · New York · York"
    )


BILLION_LAUGHS = b"""<?xml version="1.0"?>
<!DOCTYPE lolz [
  <!ENTITY lol "lol">
  <!ENTITY lol2 "&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;">
  <!ENTITY lol3 "&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;">
  <!ENTITY lol4 "&lol3;&lol3;&lol3;&lol3;&lol3;&lol3;&lol3;&lol3;&lol3;&lol3;">
]>
<rss><channel><item><guid>1</guid><title>&lol4;</title></item></channel></rss>"""
EXTERNAL_ENTITY = b"""<?xml version="1.0"?>
<!DOCTYPE workzag-jobs [<!ENTITY secret SYSTEM "file:///etc/hostname">]>
<workzag-jobs><position><id>1</id><name>&secret;</name></position></workzag-jobs>"""


@pytest.mark.parametrize(
    "body",
    [
        BILLION_LAUGHS,
        EXTERNAL_ENTITY,
        b'<?xml version="1.0"?><!DOCTYPE rss SYSTEM "https://example.org/rss.dtd"><rss/>',
    ],
)
@pytest.mark.parametrize("kind", ["rss", "personio", "teamtailor"])
def test_xml_declarations_are_refused_with_a_typed_error(monkeypatch, kind, body):
    monkeypatch.setattr(feeds, "fetch_bytes", lambda *args, **kwargs: body)
    with pytest.raises(DomainError) as refused:
        feeds.fetch_postings(
            {
                "kind": kind,
                "name": "Example",
                "config": {"url": "https://example.org/feed", "board": "example"},
            }
        )
    assert refused.value.code == "source_xml_declarations" and refused.value.status == 422


def test_plain_xml_with_character_references_still_parses():
    # A declaration in another encoding is refused as well.
    utf16 = BILLION_LAUGHS.replace(b'"1.0"?>', b'"1.0" encoding="UTF-16"?>')
    with pytest.raises(DomainError) as refused:
        company.xml(utf16.decode().encode("utf-16"))
    assert refused.value.code == "source_xml_declarations"
    root = company.xml(b"<rss><title>R&amp;D &#8212; &lt;Example&gt;</title></rss>")
    assert root.findtext("title") == "R&D — <Example>"
    with pytest.raises(DomainError) as invalid:
        company.xml(b"<rss><title>&undefined;</title></rss>")
    assert invalid.value.code == "source_format"


def teamtailor_item(number, status="hybrid", *offices):
    locations = "".join(
        f"<tt:location><tt:name>{name}</tt:name><tt:city>{city}</tt:city>"
        f"<tt:country>{country}</tt:country></tt:location>"
        for name, city, country in offices
    )
    return (
        f"<item><title>Engineer {number}</title><guid>role-{number}</guid>"
        f"<link>https://example.teamtailor.com/jobs/{number}-engineer</link>"
        f"<description>{html.escape(TEXT)}</description><remoteStatus>{status}</remoteStatus>"
        f"<tt:locations>{locations}</tt:locations></item>"
    )


def teamtailor_feed(*items):
    namespace = 'xmlns:tt="https://teamtailor.com/locations"'
    return f"<rss {namespace}><channel>{''.join(items)}</channel></rss>".encode()


def test_teamtailor_reads_every_page_and_maps_remote_status():
    feed = teamtailor_feed(
        teamtailor_item(
            1, "hybrid", ("Headquarters", "Paris", "France"), ("Berlin", "Berlin", "Germany")
        ),
        teamtailor_item(2, "none", ("Madrid", "Madrid", "Spain")),
    )
    rows, _, calls = collect("teamtailor", [("offset=0", feed)], locations=["Germany"])
    assert calls == ["https://example.teamtailor.com/jobs.rss?per_page=100&offset=0"]
    assert provider_for_url(calls[0]) == "teamtailor"
    assert [row["location"] for row in rows] == ["Paris, France · Berlin, Germany"]
    assert rows[0]["url"] == "https://example.teamtailor.com/jobs/1-engineer"
    assert rows[0]["posting"] == feeds.html_text(TEXT)
    assert rows[0]["metadata"]["workplace_type"] == "hybrid"

    # A fully remote role listed in a city passes a Remote filter; a hybrid one does not.
    feed = teamtailor_feed(
        teamtailor_item(3, "fully", ("Paris", "Paris", "France")),
        teamtailor_item(4, "hybrid", ("Paris", "Paris", "France")),
    )
    rows, _, _ = collect("teamtailor", [("offset=0", feed)], locations=["Remote"])
    assert [row["metadata"]["external_id"] for row in rows] == ["role-3"]
    assert rows[0]["metadata"]["is_remote"] is True

    # The feed pages by 100 to its end; a preview reads the first page only.
    page = teamtailor_feed(*(teamtailor_item(n) for n in range(100)))
    pages = [("offset=0", page), ("offset=100", teamtailor_feed(teamtailor_item(100)))]
    rows, source, calls = collect("teamtailor", pages, max_results=200)
    assert len(rows) == 101 and sum("offset=" in url for url in calls) == 2
    assert not source.get("candidate_capped")
    _, _, calls = collect("teamtailor", pages, preview=True)
    assert sum("offset=" in url for url in calls) == 1

    # A failed later page keeps the pages already read.
    failure = DomainError(503, "source_unavailable", "Teamtailor is unavailable.")
    rows, source, _ = collect(
        "teamtailor", [("offset=0", page), ("offset=100", failure)], max_results=200
    )
    assert len(rows) == 100 and source["collection_error"].code == "source_unavailable"


# Conditional listings --------------------------------------------------------


def greenhouse_board(monkeypatch, board):
    """Serve ``board["jobs"]`` with ``board["etag"]``, and 304 to a request holding it.

    Returns the (path, If-None-Match) of each request. A posting's own page is
    ``board["page"]``, or gone.
    """
    calls = []

    def send(request):
        held = request.headers.get("if-none-match")
        calls.append((request.url.path, held))
        if request.url.path.endswith("/offices"):
            return httpx.Response(200, json={"offices": []})
        if not request.url.path.endswith("/jobs"):
            return (
                httpx.Response(200, json=board["page"]) if "page" in board else httpx.Response(404)
            )
        if not board["etag"]:
            return httpx.Response(200, json=board["jobs"])
        if held == board["etag"]:
            return httpx.Response(304, headers={"ETag": board["etag"]})
        return httpx.Response(200, json=board["jobs"], headers={"ETag": board["etag"]})

    mock_http(monkeypatch, send)
    return calls


def last_seen(service):
    """Each posting's last sighting, by identity."""
    return {
        row["identity"]: row["last_seen_at"]
        for row in service.db.all("SELECT identity,last_seen_at FROM postings")
    }


def greenhouse_source(service):
    """A Greenhouse source for the board "example", its requests unspaced."""
    open_gate(service, "greenhouse")
    return service.create_source(
        SourceCreate(name="Example", kind="greenhouse", config={"board": "example"})
    )


def test_greenhouse_preview_keeps_the_listing_when_one_detail_fails(collection, monkeypatch):
    """A missing detail does not turn the whole preview into an error."""
    _, service = collection
    open_gate(service, "greenhouse")

    def send(request):
        """Return a listing with one unavailable detail."""
        if request.url.path.endswith("/jobs"):
            return httpx.Response(200, json=greenhouse_jobs(1, content=False))
        if request.url.path.endswith("/offices"):
            return httpx.Response(200, json={"offices": []})
        return httpx.Response(503)

    mock_http(monkeypatch, send)
    preview = service.preview_source(SourcePreview(kind="greenhouse", config={"board": "example"}))
    assert preview["diagnostics"][0]["state"] == "ok"
    assert preview["items"][0]["title"] == "Engineer 0"


def test_an_unchanged_board_costs_one_request_and_keeps_its_jobs_listed(collection, monkeypatch):
    workspace, service = collection
    board = {"jobs": greenhouse_jobs(3), "etag": 'W/"1"'}
    calls = greenhouse_board(monkeypatch, board)
    source = greenhouse_source(service)
    first = run(service, source)
    assert first["state"] == "succeeded" and len(calls) == 2
    listing = "https://boards-api.greenhouse.io/v1/boards/example/jobs?content=true"
    assert first["result"]["validators"] == {listing: {"etag": 'W/"1"'}}
    seen = last_seen(service)

    calls.clear()
    second = run(service, source)
    # The weak ETag goes back verbatim; the offices and texts are not read again.
    assert calls == [("/v1/boards/example/jobs", 'W/"1"')]
    assert second["state"] == "succeeded" and second["result"]["unchanged"]
    assert second["result"]["validators"] == first["result"]["validators"]
    assert second["result"]["received"] == 0 and "unlisted" not in second["result"]
    assert service.providers.get("greenhouse")["runtime"]["last_status"] == 304
    assert service.get_run(second["run_id"])["unchanged"]
    # Every posting the board listed is seen again, and none is unlisted.
    again = last_seen(service)
    assert len(again) == 3 and all(again[key] > seen[key] for key in seen)
    assert workspace.list_jobs(signal="no_longer_listed")["total"] == 0

    # A changed board is read in full: what it no longer lists is gone.
    board.update(jobs=greenhouse_jobs(2), etag='W/"2"')
    third = run(service, source)
    assert not third["result"].get("unchanged") and third["result"]["unlisted"] == 1


@pytest.mark.parametrize("change", ["cancel", "delete", "edit"])
@pytest.mark.parametrize("unchanged", [False, True])
def test_board_changes_need_a_current_check(collection, monkeypatch, change, unchanged):
    """Stop or edit the check after the last callback, including on an HTTP 304."""
    workspace, service = collection
    board = {"jobs": greenhouse_jobs(2), "etag": '"1"'}
    calls = greenhouse_board(monkeypatch, board)
    source = greenhouse_source(service)
    assert run(service, source)["result"]["created"] == 2
    seen = last_seen(service)
    if not unchanged:
        board.update(jobs=greenhouse_jobs(1), etag='"2"')
    task = service.queue_collection(source["id"])

    def fetch(snapshot):
        """Let the provider finish before invalidating the result."""
        items = feeds.fetch_postings(snapshot)
        if change == "cancel":
            service.cancel_task(task["id"])
        elif change == "delete":
            service.delete_source(source["id"], source["version"])
        else:
            service.update_source(
                source["id"], SourcePatch(expected_version=source["version"], name="Updated")
            )
            service.db.execute("UPDATE sources SET last_error='New error'")
        return items

    monkeypatch.setattr(tasks, "fetch_postings", fetch)
    done = run(service, source)
    assert workspace.list_jobs(signal="no_longer_listed")["total"] == 0
    if unchanged:
        assert calls[-1][1] == '"1"' and last_seen(service) == seen
    else:
        assert done["result"]["existing"] == 1
    if change == "edit":
        assert service.get_source(source["id"])["last_error"] == "New error"
        assert not done["result"].get("validators")
    else:
        assert done["state"] == "cancelled"


def test_empty_confirmation_needs_adjacent_checks_of_one_scope(collection, monkeypatch):
    """Changing the source or a run override starts empty confirmation over."""
    workspace, service = collection
    board = {"jobs": greenhouse_jobs(1), "etag": '"1"'}
    greenhouse_board(monkeypatch, board)
    source = greenhouse_source(service)
    assert run(service, source)["result"]["created"] == 1
    board.update(jobs=greenhouse_jobs(0), etag='"2"')
    assert run(service, source)["result"]["listing_empty"]
    source = service.update_source(
        source["id"], SourcePatch(expected_version=source["version"], name="Updated")
    )
    for options in ({}, {"max_results": 10}, {}):
        service.queue_collection(source["id"], overrides=options)
        assert run(service, source)["result"]["listing_empty"]
        assert workspace.list_jobs(signal="no_longer_listed")["total"] == 0
    assert run(service, source)["result"]["unlisted"] == 1


@pytest.mark.parametrize("empty", [True, False])
@pytest.mark.parametrize("interruption", ["cancel", "fail", "retry"])
def test_interrupted_check_breaks_listing_history(collection, monkeypatch, empty, interruption):
    """An interrupted override can add a posting absent from the previous listing."""
    workspace, service = collection
    original = greenhouse_jobs(0 if empty else 1)
    board = {"jobs": original, "etag": '"1"'}
    calls = greenhouse_board(monkeypatch, board)
    source = greenhouse_source(service)
    assert run(service, source)["state"] == "succeeded"
    options = {} if interruption == "retry" else {"max_results": 10}
    task = service.queue_collection(source["id"], overrides=options)

    def interrupt(snapshot):
        """Keep the live observations without accepting the listing."""
        items = feeds.fetch_postings(snapshot)
        if interruption == "fail":
            raise DomainError(422, "source_format", "Incomplete listing.")
        service.cancel_task(task["id"])
        return items

    board.update(jobs=greenhouse_jobs(2), etag='"2"')
    with monkeypatch.context() as patch:
        patch.setattr(tasks, "fetch_postings", interrupt)
        assert run(service, source)["state"] in ("failed", "cancelled")
    assert workspace.list_jobs()["total"] == 2
    board.update(jobs=original, etag='"1"')
    if interruption == "retry":
        service.retry_task(task["id"])
    calls.clear()
    result = run(service, source)["result"]
    assert calls[0][1] is None
    if empty:
        assert result["listing_empty"] and not result.get("unlisted")
        assert run(service, source)["result"]["unlisted"] == 2
    else:
        if interruption == "retry":
            result = run(service, source)["result"]
        assert result["unlisted"] == 1


@pytest.mark.parametrize("empty", [True, False])
def test_retry_after_a_filtered_listing_breaks_listing_history(collection, monkeypatch, empty):
    """A cancelled check saw the post even though its new city excluded it from the count."""
    workspace, service = collection
    nurse = greenhouse_post(91, 9, "Nurse", "Berlin")
    board = {"jobs": {"jobs": [nurse]}, "etag": '"1"'}
    calls = greenhouse_board(monkeypatch, board)
    source = greenhouse_source(service)
    source = service.update_source(
        source["id"],
        SourcePatch(expected_version=source["version"], filters=Filters(locations=["Berlin"])),
    )
    assert run(service, source)["result"]["created"] == 1
    if empty:
        board.update(jobs={"jobs": []}, etag='"empty"')
        assert run(service, source)["result"]["listing_empty"]
    original = board.copy()
    task = service.queue_collection(source["id"])

    def cancel(snapshot):
        """Stop after the nonempty listing was checked against the filter."""
        items = feeds.fetch_postings(snapshot)
        assert snapshot["listed_keys"] == {"greenhouse:example:91"}
        service.cancel_task(task["id"])
        return items

    board.update(jobs={"jobs": [greenhouse_post(91, 9, "Nurse", "Bonn")]}, etag='"2"')
    with monkeypatch.context() as patch:
        patch.setattr(tasks, "fetch_postings", cancel)
        stopped = run(service, source)
    assert stopped["state"] == "cancelled" and stopped["result"]["received"] == 0

    board.update(original)
    calls.clear()
    service.retry_task(task["id"])
    retry = run(service, source)
    assert retry["state"] == "succeeded" and calls[0][1] is None
    assert workspace.list_jobs(signal="no_longer_listed")["total"] == 0
    if empty:
        assert retry["result"]["listing_empty"]
        assert run(service, source)["result"]["unlisted"] == 1
    else:
        assert retry["result"]["existing"] == 1
        assert run(service, source)["result"]["unchanged"]


@pytest.mark.parametrize("replacement", [None, '"current"'])
def test_retry_of_completed_listing_uses_only_the_new_validator(
    collection, monkeypatch, replacement
):
    """A fresh response after cancellation can replace or drop the old listing's ETag."""
    _, service = collection
    board = {"jobs": greenhouse_jobs(0), "etag": '"empty"'}
    calls = greenhouse_board(monkeypatch, board)
    source = greenhouse_source(service)
    task = service.queue_collection(source["id"])

    def cancel(snapshot):
        """Stop after the empty listing's final checkpoint was persisted."""
        items = feeds.fetch_postings(snapshot)
        service.cancel_task(task["id"])
        return items

    with monkeypatch.context() as patch:
        patch.setattr(tasks, "fetch_postings", cancel)
        assert run(service, source)["state"] == "cancelled"
    checkpoint = service.get_task(task["id"], include_checkpoint=True)["payload"]["checkpoint"]
    assert checkpoint["complete"] and checkpoint["validators"] and not checkpoint.get("responses")

    board.update(jobs=greenhouse_jobs(1), etag=replacement)
    service.retry_task(task["id"])
    retry = run(service, source)["result"]
    assert retry["received"] == retry["created"] == 1
    seen = last_seen(service)
    board.update(jobs=greenhouse_jobs(0), etag='"empty"')
    calls.clear()
    result = run(service, source)["result"]
    assert calls[0][1] == replacement
    assert result["listing_empty"] and not result.get("unlisted") and last_seen(service) == seen
    assert run(service, source)["result"]["unlisted"] == 1


def test_resuming_cached_listing_keeps_its_validator(collection, monkeypatch):
    """An interrupted board still has the listing body when only offices remain."""
    _, service = collection
    board = {"jobs": greenhouse_jobs(1), "etag": '"cached"'}
    calls = greenhouse_board(monkeypatch, board)
    source = greenhouse_source(service)
    task = service.queue_collection(source["id"])

    fetch = feeds.fetch_bytes

    def interrupt(url, **kwargs):
        """Stop when the collector asks for offices after saving the listing."""
        if url.endswith("/offices"):
            service.cancel_task(task["id"])
        return fetch(url, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(feeds, "fetch_bytes", interrupt)
        assert run(service, source)["state"] == "cancelled"
    checkpoint = service.get_task(task["id"], include_checkpoint=True)["payload"]["checkpoint"]
    assert not checkpoint["complete"] and checkpoint["responses"]
    service.retry_task(task["id"])
    calls.clear()
    assert run(service, source)["result"]["created"] == 1
    assert calls == [("/v1/boards/example/offices", None)]
    assert run(service, source)["result"]["unchanged"]
    assert calls[-1][1] == '"cached"'


@pytest.mark.parametrize("full_tag, recheck", [(None, False), ('"full"', False), ('"full"', True)])
def test_retry_switching_listings_drops_the_old_validator(
    collection, monkeypatch, full_tag, recheck
):
    """A full listing replaces the cancelled compact listing, even without an ETag."""
    workspace, service = collection
    source = greenhouse_source(service)
    task = service.queue_collection(source["id"])
    monkeypatch.setattr(feeds, "MAX_LISTING_BYTES", 2048)
    compact = True
    held = []

    def send(request):
        """Switch between the two representations by exceeding the full listing's limit."""
        if request.url.path.endswith("/offices"):
            if len(held) == 1:
                service.cancel_task(task["id"])
            return httpx.Response(200, json={"offices": []})
        full = "content" in request.url.params
        if full and compact:
            return httpx.Response(200, content=b"x" * (feeds.MAX_LISTING_BYTES + 1))
        tag = full_tag if full else '"compact"'
        held.append(request.headers.get("if-none-match"))
        if tag and held[-1] == tag:
            return httpx.Response(304)
        return httpx.Response(
            200, json=greenhouse_jobs(1 if full else 2), headers={"ETag": tag} if tag else {}
        )

    mock_http(monkeypatch, send)
    assert run(service, source)["state"] == "cancelled"
    compact = False
    service.retry_task(task["id"])
    assert run(service, source)["result"]["created"] == 1
    if recheck:
        assert run(service, source)["result"]["unchanged"]
    compact = True
    result = run(service, source)["result"]
    assert held[-1] is None
    assert result["created"] == 1 and workspace.list_jobs()["total"] == 2
    assert run(service, source)["result"]["unchanged"] and held[-1] == '"compact"'


def test_ambiguous_stored_validators_force_a_full_read(collection, monkeypatch):
    """Older task results can carry tags for both Greenhouse listing URLs."""
    _, service = collection
    calls = greenhouse_board(monkeypatch, {"jobs": greenhouse_jobs(1), "etag": '"full"'})
    source = greenhouse_source(service)
    first = run(service, source)
    result = first["result"]
    result["validators"]["https://boards-api.greenhouse.io/v1/boards/example/jobs"] = {
        "etag": '"compact"'
    }
    service.db.execute("UPDATE tasks SET result=? WHERE id=?", (json.dumps(result), first["id"]))
    calls.clear()
    assert run(service, source)["result"]["existing"] == 1
    assert calls[0][1] is None
    assert run(service, source)["result"]["unchanged"]


def test_listing_error_uses_the_bounded_task_retry(collection, monkeypatch):
    """Each failed listing rolls back its marks but still costs two requests."""
    workspace, service = collection
    calls = greenhouse_board(monkeypatch, {"jobs": greenhouse_jobs(1), "etag": '"1"'})
    source = greenhouse_source(service)
    missing = workspace.ingest_job({"source_key": "greenhouse:example:1", "posting": TEXT})
    unlist_missing = tasks.unlist_missing
    marked = []

    def fail_after_marking(connection, source, started_at, stamp):
        """Fail inside the transaction after the real listing update."""
        marked.extend(unlist_missing(connection, source, started_at, stamp))
        raise DomainError(503, "listing_error", "Could not finish the listing.")

    monkeypatch.setattr(tasks, "unlist_missing", fail_after_marking)
    for attempt, state in enumerate(("queued", "queued", "failed"), 1):
        task = run(service, source)
        assert marked == [missing["id"]] * attempt
        assert task["state"] == state
        result = task["result"]
        history = result["attempt_history"]
        assert result["failure_attempts"] == len(history) == attempt
        assert history[-1]["state"] == state
        assert history[-1]["reason"] == "listing_error"
        assert history[-1]["requests"] == 2
        assert result["http_requests"] == len(calls) == attempt * 2
        assert not {"unlisted", "validators", "listing_read_at"} & result.keys()
        assert workspace.list_jobs(signal="no_longer_listed")["total"] == 0
        service.db.execute("UPDATE tasks SET next_run_at=created_at WHERE id=?", (task["id"],))


@pytest.mark.parametrize("change", ["override", "cap", "partial"])
def test_validator_requires_previous_complete_scope(collection, monkeypatch, change):
    """No validator may skip past an intervening scope or an incomplete listing."""
    _, service = collection
    board = {"jobs": greenhouse_jobs(2), "etag": '"1"'}
    calls = greenhouse_board(monkeypatch, board)
    source = greenhouse_source(service)
    if change == "override":
        assert run(service, source)["result"]["validators"]
        service.queue_collection(source["id"], overrides={"max_results": 10})
    elif change == "cap":
        board.update(jobs=greenhouse_jobs(2, content=False), page={"content": TEXT})
        source = service.update_source(
            source["id"], SourcePatch(expected_version=source["version"], config={"max_results": 1})
        )
    else:
        board["jobs"]["meta"] = {"total": 3}
    assert run(service, source)["state"] == "succeeded"
    calls.clear()
    assert run(service, source)["state"] == "succeeded"
    assert calls[0][1] is None


@pytest.mark.parametrize("unchanged", [False, True])
def test_task_completion_failure_rolls_back_listing(collection, monkeypatch, unchanged):
    """A rejected task update leaves the last successful listing intact."""
    workspace, service = collection
    board = {"jobs": greenhouse_jobs(2), "etag": '"1"'}
    greenhouse_board(monkeypatch, board)
    source = greenhouse_source(service)
    assert run(service, source)["result"]["created"] == 2
    seen = last_seen(service)
    if not unchanged:
        board.update(jobs=greenhouse_jobs(1), etag='"2"')
    service.db.execute(
        "CREATE TRIGGER reject_success BEFORE UPDATE OF state ON tasks "
        "WHEN NEW.state='succeeded' BEGIN SELECT RAISE(IGNORE); END"
    )
    assert run(service, source)["state"] != "succeeded"
    assert workspace.list_jobs(signal="no_longer_listed")["total"] == 0
    if unchanged:
        assert last_seen(service) == seen


def test_a_filtered_post_stays_listed_when_another_disappears(collection, monkeypatch):
    """A change of city excludes the post from collection but leaves it on the board."""
    workspace, service = collection
    nurse = greenhouse_post(91, 9, "Nurse", "Berlin")
    clerk = greenhouse_post(92, 10, "Clerk", "Berlin")
    board = {"jobs": {"jobs": [nurse, clerk]}, "etag": '"1"'}
    calls = greenhouse_board(monkeypatch, board)
    source = greenhouse_source(service)
    source = service.update_source(
        source["id"],
        SourcePatch(expected_version=source["version"], filters=Filters(locations=["Berlin"])),
    )
    assert run(service, source)["result"]["created"] == 2
    seen = last_seen(service)

    calls.clear()
    board.update(jobs={"jobs": [greenhouse_post(91, 9, "Nurse", "Bonn", text="")]}, etag='"2"')
    result = run(service, source)["result"]
    assert result["unlisted"] == 1
    assert result["listed"] == result["received"] == 0
    assert [path.rsplit("/", 1)[-1] for path, _ in calls] == ["jobs", "offices"]
    assert [job["title"] for job in workspace.list_jobs(signal="no_longer_listed")["items"]] == [
        "Clerk"
    ]
    assert run(service, source)["result"]["unchanged"]
    assert last_seen(service) == seen
    assert {job["location"] for job in workspace.list_jobs()["items"]} == {"Berlin"}

    board.update(jobs={"jobs": [nurse, clerk]}, etag='"3"')
    assert run(service, source)["result"]["existing"] == 2
    assert workspace.list_jobs(signal="no_longer_listed")["total"] == 0


def test_a_large_board_can_lose_almost_all_its_jobs_in_under_a_second(workspace):
    """Keep the first occurrence of each job when many postings disappear together."""
    source = {
        "kind": "greenhouse",
        "config": {"board": "example"},
        "listed_keys": {"greenhouse:example:00000"},
    }
    ids = [f"{n:05}" for n in range(20_000)]
    with workspace.db.transaction() as conn:
        conn.executemany(
            "INSERT INTO jobs(id,title,company,created_at,updated_at) VALUES(?,'Cook','Example','2026','2026')",
            ((key,) for key in ids),
        )
        conn.executemany(
            "INSERT INTO postings(id,job_id,identity,content_hash,first_seen_at,last_seen_at) "
            "VALUES(?1,?1,'greenhouse:example:'||?1,'','2026','2026')",
            ((key,) for key in ids),
        )
        started = time.perf_counter()
        marked = tasks.unlist_missing(conn, source, "2027", "2027")
        elapsed = time.perf_counter() - started
    assert marked == ids[1:]
    assert elapsed < 1


@pytest.mark.parametrize(
    ("listed", "filters", "updated"),
    [
        ("2 Locations", Filters(locations=["Berlin"]), "Kiel"),
        ("Berlin", Filters(circles=[{"id": 2950159, "km": 30}]), "Berlin, US"),
    ],
)
def test_workday_detail_can_exclude_a_listed_post(
    collection, monkeypatch, listed, filters, updated
):
    """A filtered detail leaves the archived posting and its last successful check alone."""
    workspace, service = collection
    open_gate(service, "workday")
    listing = {"title": "Florist", "externalPath": "/job/1", "locationsText": listed}
    detail = {"location": "Bonn", "additionalLocations": ["Berlin"], "jobDescription": TEXT}
    checks = []

    def send(request):
        """The detail can qualify a city named in the listing."""
        if request.url.path.endswith("/jobs"):
            return httpx.Response(200, json={"jobPostings": [listing], "total": 1})
        checks.append(request.url.path)
        return httpx.Response(200, json={"jobPostingInfo": detail})

    mock_http(monkeypatch, send)
    source = service.create_source(
        SourceCreate(
            name="Example",
            kind="workday",
            config={"board": "example.wd5.myworkdayjobs.com/Careers"},
            filters=filters,
        )
    )
    assert run(service, source)["result"]["created"] == 1
    seen = last_seen(service)
    checked = service.db.one("SELECT checked_at FROM posting_details")["checked_at"]
    monkeypatch.setattr(
        company, "now", lambda: (datetime.fromisoformat(checked) + timedelta(days=2)).isoformat()
    )
    detail.update(additionalLocations=[updated], jobDescription="Changed text")
    assert run(service, source)["result"]["received"] == 0
    assert len(checks) == 2
    assert workspace.list_jobs(signal="no_longer_listed")["total"] == 0
    assert last_seen(service) == seen
    assert service.db.one("SELECT checked_at FROM posting_details")["checked_at"] == checked


@pytest.mark.parametrize(
    "partial", ["facets", "short", "missing_path", "repeated_page", "boolean_total", "string_total"]
)
def test_a_partial_workday_listing_cannot_establish_absence(collection, monkeypatch, partial):
    """Partial pages and unidentifiable posts leave coverage uncertain."""
    workspace, service = collection
    open_gate(service, "workday")
    board = "example.wd5.myworkdayjobs.com/Careers"
    workspace.ingest_job({"source_key": f"workday:{board}:/job/1", "posting": TEXT})
    config = {"board": board}
    if partial == "facets":
        config["facets"] = {"locationHierarchy1": ["region"]}
    source = service.create_source(
        SourceCreate(
            name="Example",
            kind="workday",
            config=config,
            filters=Filters(exclude_titles=["Clerk"]),
        )
    )
    row = {"title": "Clerk", "externalPath": "/job/2"}
    if partial == "missing_path":
        del row["externalPath"]
    listing = {"jobPostings": [row], "total": 2 if partial == "short" else 1}
    if partial == "repeated_page":
        listing = {"jobPostings": [{**row, "externalPath": f"/job/{n}"} for n in range(2, 22)]}
    if partial == "boolean_total":
        listing["total"] = True
    if partial == "string_total":
        listing["total"] = "1"
    mock_http(monkeypatch, lambda request: httpx.Response(200, json=listing))
    assert run(service, source)["state"] == "succeeded"
    assert workspace.list_jobs(signal="no_longer_listed")["total"] == 0


@pytest.mark.parametrize(
    ("kind", "board", "scenario"),
    [
        ("smartrecruiters", "example", "shrinking"),
        ("oracle", "example.fa.oraclecloud.com/CX", "shrinking"),
        ("workday", "example.wd5.myworkdayjobs.com/Careers", "overlap"),
        ("workday", "example.wd5.myworkdayjobs.com/Careers", "growing"),
        ("joincom", "example", "repeated"),
        ("joincom", "example", "growing"),
        ("joincom", "example", "fewer_pages"),
        ("joincom", "example", "stable"),
    ],
)
def test_only_stable_board_pages_establish_absence(collection, monkeypatch, kind, board, scenario):
    """A final row count can hide page movement even when every request succeeded."""
    workspace, service = collection
    open_gate(service, kind)
    workspace.ingest_job({"source_key": f"{kind}:{board}:missing", "posting": TEXT})
    source = service.create_source(
        SourceCreate(
            name="Example",
            kind=kind,
            config={"board": board},
            filters=Filters(exclude_titles=["Engineer"]),
        )
    )
    if kind == "smartrecruiters":
        pages = [
            {"totalFound": 101, "content": [smartrecruiters_row(n) for n in range(100)]},
            {"totalFound": 100, "content": []},
        ]
    elif kind == "oracle":
        pages = [oracle_listing([oracle_row(n) for n in range(50)], 51), oracle_listing([], 50)]
    elif kind == "workday":
        rows = [{"title": "Engineer", "externalPath": f"/job/{n}"} for n in range(1, 22)]
        rows[0]["title"] = "Florist"
        pages = [
            {"total": 21, "jobPostings": rows[:20]},
            {"jobPostings": rows[19:]}
            if scenario == "overlap"
            else {"total": 22, "jobPostings": rows[20:]},
        ]
    else:
        rows = [join_job(n) for n in range(1, 7)]
        first = {"pageCount": 3 if scenario == "fewer_pages" else 2}
        second = {"pageCount": 2}
        if scenario == "growing":
            first["total"], second["total"] = 6, 7
        last_rows = rows[:5] if scenario == "repeated" else rows[5:]
        pages = [
            {"jobs": {"items": rows[:5], "pagination": first}},
            {"jobs": {"items": last_rows, "pagination": second}},
        ]

    def send(request):
        """Return each listing page once, after Oracle's site check."""
        if "recruitingCESites" in request.url.path:
            return httpx.Response(200, json={"SiteNumber": "CX"})
        if request.url.path.endswith("/job/1"):
            return httpx.Response(200, json={"jobPostingInfo": {"jobDescription": TEXT}})
        page = pages.pop(0)
        if kind == "joincom":
            return httpx.Response(200, content=join_page(page))
        return httpx.Response(200, json=page)

    mock_http(monkeypatch, send)
    task = run(service, source)
    assert task["state"] == "succeeded"
    assert not pages
    if kind == "workday":
        assert task["result"]["created"] == 1
    expected = 1 if scenario == "stable" else 0
    assert workspace.list_jobs(signal="no_longer_listed")["total"] == expected


@pytest.mark.parametrize("kind", ["lever", "ashby"])
def test_inline_board_presence_precedes_filtering_and_has_no_page_limit(
    collection, monkeypatch, kind
):
    """Every matching post is kept, and only known identities can establish absence."""
    _, service = collection
    open_gate(service, kind)
    rows = []

    def post(number, title="Nurse"):
        """Use Ashby's URL fallback and Lever's explicit ID."""
        if kind == "ashby":
            return {
                "jobUrl": f"https://example.org/jobs/{number}",
                "title": title,
                "descriptionPlain": TEXT,
            }
        return {"id": str(number), "text": title, "descriptionPlain": TEXT}

    mock_http(
        monkeypatch,
        lambda request: httpx.Response(200, json={"jobs": rows} if kind == "ashby" else rows),
    )
    source = service.create_source(
        SourceCreate(
            name="Example",
            kind=kind,
            config={"board": "example", "max_results": 2},
            filters=Filters(titles=["Nurse"]),
        )
    )
    rows[:] = [post(1), post(2)]
    assert run(service, source)["result"]["created"] == 2
    rows[:] = [post(1, "Manager"), post(3), post(4), post(5), {}]
    unknown = run(service, source)
    assert unknown["state"] == "succeeded" and not unknown["result"].get("unlisted")
    assert unknown["result"]["created"] == 3 and not unknown["result"].get("result_capped")
    rows.pop()
    if kind == "ashby":
        rows.append({**post(2), "isListed": False})
    assert run(service, source)["result"]["unlisted"] == 1
    assert (
        service.db.one("SELECT identity FROM postings WHERE unlisted_at IS NOT NULL")["identity"]
        == f"{kind}:example:2"
    )


# How much one check reads ----------------------------------------------------


@pytest.mark.parametrize("kind", ["lever", "recruitee"])
def test_a_board_that_lists_its_texts_is_kept_whole(collection, monkeypatch, kind):
    """216 posts with the default of 100 pages, which such a board does not need."""
    workspace, service = collection
    open_gate(service, kind)
    rows = [
        {"id": str(number), "text": f"Nurse {number}", "descriptionPlain": TEXT}
        if kind == "lever"
        else {"id": number, "title": f"Nurse {number}", "description": TEXT}
        for number in range(1, 217)
    ]
    mock_http(
        monkeypatch,
        lambda request: httpx.Response(200, json=rows if kind == "lever" else {"offers": rows}),
    )
    source = service.create_source(
        SourceCreate(name="Example", kind=kind, config={"board": "example"})
    )
    for created in (216, 0):
        result = run(service, source)["result"]
        assert result["received"] == 216 and result["created"] == created
        assert "result_capped" not in result
    assert workspace.list_jobs()["total"] == 216


def smartrecruiters_board(monkeypatch, service, numbers, titles=None, **config):
    """Serve the posts in ``numbers``. Return their source and the numbers opened."""
    opened = []

    def send(request):
        """The listing names the posts; each text is on its own page."""
        number = request.url.path.rsplit("/", 1)[-1]
        if number == "postings":
            rows = [
                smartrecruiters_row(number)
                | ({"name": titles[number]} if number in (titles or {}) else {})
                for number in numbers
            ]
            return httpx.Response(200, json={"totalFound": len(rows), "content": rows})
        opened.append(int(number))
        return httpx.Response(200, json={"jobAd": {"sections": {"jobDescription": {"text": TEXT}}}})

    mock_http(monkeypatch, send)
    open_gate(service, "smartrecruiters")
    source = service.create_source(
        SourceCreate(name="Example", kind="smartrecruiters", config={"board": "example", **config})
    )
    return source, opened


@pytest.mark.parametrize(
    "limit, visits",
    [(1, [[1], [11], [2], [13], [3]]), (2, [[1, 2], [3, 11], [4, 12], [5, 13], [6, 14]])],
)
def test_arrivals_and_oldest_waits_share_detail_reads(collection, monkeypatch, limit, visits):
    """Even a single read alternates while new jobs keep arriving at the top."""
    _, service = collection
    numbers = list(range(1, 11))
    source, opened = smartrecruiters_board(monkeypatch, service, numbers, max_results=limit)
    for day, expected in enumerate(visits):
        if day:
            numbers.insert(0, 10 + day)
        opened.clear()
        assert run(service, source)["state"] == "succeeded"
        assert opened == expected


@pytest.mark.parametrize("limit, arrivals", [(1, [21]), (2, [21, 22]), (6, list(range(21, 31)))])
def test_a_burst_stays_recent_until_read(collection, monkeypatch, limit, arrivals):
    """The newest remaining group still gets every other read on the next visit."""
    _, service = collection
    numbers = list(range(1, 21))
    source, opened = smartrecruiters_board(monkeypatch, service, numbers, max_results=limit)
    assert finish(service, source)["state"] == "succeeded"
    numbers[:0] = arrivals
    opened.clear()
    for _ in range(0, 2 * len(arrivals), limit):
        assert finish(service, source)["state"] == "succeeded"
    start = 0 if limit == 1 else 1
    assert opened[start : 2 * len(arrivals) : 2] == arrivals


def test_a_resumed_check_continues_with_the_other_end(collection, monkeypatch):
    """One listing and one detail fill the first batch of each visit."""
    _, service = collection
    numbers = list(range(1, 21))
    source, opened = smartrecruiters_board(monkeypatch, service, numbers, max_results=2)
    monkeypatch.setattr(policy, "REQUEST_BATCH_SIZE", 2)
    assert finish(service, source)["attempts"] > 1
    numbers.insert(0, 21)
    assert finish(service, source)["attempts"] > 1
    assert opened == [1, 2, 3, 21]


@pytest.mark.parametrize(
    "schedule", [{"kind": "interval", "minutes": 1440}, {"kind": "daily", "times": ["07:00"]}]
)
def test_scheduled_board_replaces_an_old_list_after_restart(
    collection, monkeypatch, discovery_clock, schedule
):
    """Keep the saved job, drop the stale queue and read the new list only once."""
    from chai.jobs.discovery import DiscoveryService
    from jobs.test_collection_runs import run_next

    workspace, service = collection
    monkeypatch.setattr(company, "now", discovery_clock.stamp)
    open_gate(service, "smartrecruiters")
    numbers, calls = [4], []

    def send(request):
        """Only pages on the current list can be opened."""
        label = request.url.path.rsplit("/", 1)[-1]
        calls.append(label)
        if label == "postings":
            rows = [smartrecruiters_row(i) for i in numbers]
            return httpx.Response(200, json={"totalFound": len(rows), "content": rows})
        return httpx.Response(200, json={"jobAd": {"sections": {"jobDescription": {"text": TEXT}}}})

    mock_http(monkeypatch, send)
    source = service.create_source(
        SourceCreate(
            name="Example",
            kind="smartrecruiters",
            config={"board": "example", "max_results": 1},
            schedule=schedule,
        )
    )
    # Only the obsolete list is missing job 4, saved before this check started.
    assert run(service, source)["result"]["created"] == 1
    calls.clear()
    numbers[:] = [0, 1, 2]
    discovery_clock.advance(1)
    service.update_source(
        source["id"], SourcePatch(expected_version=source["version"], enabled=True)
    )
    old = run_next(service)
    assert old["state"] == "queued"
    assert calls == ["postings", "0"]
    discovery_clock.advance(8 * 86400)
    numbers[:] = [0, 1, 3, 4]
    service = DiscoveryService(workspace)
    if schedule["kind"] == "daily":
        # The collection loop can win the race at startup.
        assert service.claim_task("owner") is None
    service.schedule_due()
    ended = service.get_run(old["run_id"])
    assert ended["state"] == "succeeded" and ended["partial"]
    assert ended["counts"]["postponed_descriptions"] == 2
    assert not workspace.list_jobs(signal="no_longer_listed")["total"]
    assert run_next(service)["state"] == "queued"
    discovery_clock.advance(1)
    done = run_next(service)
    assert done["state"] == "succeeded"
    assert calls[:3] == ["postings", "0", "postings"]
    assert sorted(calls[3:]) == ["1", "3"]
    assert done["run_id"] != old["run_id"]
    assert done["result"]["created"] == 2
    assert {row["title"] for row in workspace.list_jobs()["items"]} == {
        "Engineer 0",
        "Engineer 1",
        "Engineer 3",
        "Engineer 4",
    }
    assert not workspace.list_jobs(signal="no_longer_listed")["total"]
    service.schedule_due()
    assert service.claim_task("worker") is None


@pytest.mark.parametrize("growing", [False, True])
def test_each_day_gets_a_new_check_even_after_a_missing_ad(
    collection, monkeypatch, discovery_clock, growing
):
    """Run one turn a day, either on a growing board or with two missing pages."""
    from chai.jobs.discovery import DiscoveryService
    from jobs.test_collection_runs import run_next

    workspace, service = collection
    monkeypatch.setattr(company, "now", discovery_clock.stamp)
    open_gate(service, "smartrecruiters")
    numbers, opened = ([] if growing else [1, 2, 3]), []

    def send(request):
        """Advertise each job even when its detail page is missing."""
        label = request.url.path.rsplit("/", 1)[-1]
        if label == "postings":
            rows = [smartrecruiters_row(i) | {"releasedDate": None} for i in numbers]
            return httpx.Response(200, json={"totalFound": len(rows), "content": rows})
        opened.append(int(label))
        if not growing and label != "3":
            return httpx.Response(404)
        return httpx.Response(200, json={"jobAd": {"sections": {"jobDescription": {"text": TEXT}}}})

    mock_http(monkeypatch, send)
    service.create_source(
        SourceCreate(
            name="Example",
            kind="smartrecruiters",
            config={"board": "example", "max_results": 1},
            schedule={"kind": "interval", "minutes": 1440},
            enabled=True,
        )
    )
    previous = None
    for day in range(10 if growing else 3):
        if growing:
            numbers.extend([2 * day, 2 * day + 1])
        service = DiscoveryService(workspace)
        service.schedule_due()
        if previous:
            old = service.get_task(previous["id"])
            assert old["state"] == "succeeded" and not old["error"]
        current = run_next(service)
        assert not previous or current["run_id"] != previous["run_id"]
        assert len(opened) == day + 1
        previous = current
        discovery_clock.advance(86400)
    if growing:
        assert workspace.list_jobs()["total"] == 10
    else:
        assert opened == [1, 2, 3] and workspace.list_jobs()["total"] == 1
        assert workspace.list_jobs()["items"][0]["ad_age"]["kind"] == "first_look"


@pytest.mark.parametrize("count, before_pause", [(150, 100), (400, 13)])
def test_scheduled_board_finishes_in_three_short_days(
    collection, monkeypatch, discovery_clock, count, before_pause
):
    """Refresh after a day's pause, keep finished work and let another source run."""
    _, service = collection
    clock = discovery_clock
    monkeypatch.setattr(company, "now", clock.stamp)
    opened, pages, visits = [], [], []
    retry = None

    def send(request):
        """A request takes the full five seconds between visits."""
        nonlocal retry
        if request.url.host == "small.example.org":
            return httpx.Response(200, text="<rss><channel/></rss>")
        visits.append(clock.elapsed)
        clock.advance(5)
        if request.url.path.endswith("/postings"):
            start = int(request.url.params["offset"])
            pages.append(start)
            rows = [smartrecruiters_row(i) for i in range(start, min(start + 100, count))]
            return httpx.Response(200, json={"totalFound": count, "content": rows})
        if len(opened) == before_pause and retry is None:
            retry = clock.elapsed + 86400
            return httpx.Response(429, headers={"Retry-After": "86400"})
        opened.append(int(request.url.path.rsplit("/", 1)[-1]))
        return httpx.Response(200, json={"jobAd": {"sections": {"jobDescription": {"text": TEXT}}}})

    mock_http(monkeypatch, send)
    board = service.create_source(
        SourceCreate(
            name="Example",
            kind="smartrecruiters",
            config={"board": "example", "max_results": 12},
            enabled=True,
            schedule={"kind": "interval", "minutes": 1440},
        )
    )
    first = service.claim_task("test")
    small = service.create_source(
        SourceCreate(
            name="Small",
            kind="rss",
            url="https://small.example.org/jobs",
            enabled=True,
            schedule={"kind": "interval", "minutes": 4320},
        )
    )
    service.run_task(first, "test")
    assert 0 < len(opened) <= 12
    other = service.claim_task("test")
    assert other["source_id"] == small["id"]
    service.run_task(other, "test")
    assert service.get_task(other["id"])["state"] == "succeeded"
    # A click during the automatic run coalesces with it and must not strand the rest.
    assert service.queue_collection(board["id"])["id"] == first["id"]
    current = first
    for _ in range(count):
        task = service.get_task(current["id"])
        if task["state"] != "queued":
            break
        due = datetime.fromisoformat(task["next_run_at"])
        clock.advance((due - clock.moment).total_seconds())
        if clock.elapsed % 86400 >= 7200:
            clock.advance(86400 - clock.elapsed % 86400)
        assert clock.elapsed < 3 * 86400
        service.schedule_due()
        current = service.claim_task("test")
        service.run_task(current, "test")
    assert task["state"] == "succeeded" and task["source_id"] == board["id"]
    ended = service.get_run(first["run_id"])
    assert ended["partial"] and ended["state"] == "succeeded"
    assert ended["counts"]["listed"] == count
    assert ended["counts"]["postponed_descriptions"] == count - before_pause
    assert ended["counts"]["pending_descriptions"] == 0
    assert task["result"]["created"] + ended["counts"]["created"] == count
    assert not service.get_run(current["run_id"])["partial"]
    offsets = list(range(0, count, 100))
    assert pages == offsets * 2
    assert opened == list(range(count))
    assert visits[len(offsets) + before_pause + 1] >= retry
    assert all(visit % 86400 < 7200 for visit in visits)
    assert all(b - a >= 5 for a, b in pairwise(visits))
    assert service.claim_task("test") is None


def test_unread_ads_near_the_age_limit_come_first():
    """Dates outside the window do not take a turn from an ad that can still be checked."""
    today = datetime.now(UTC).date()
    rows = [
        smartrecruiters_row(i) | {"releasedDate": (today - timedelta(days=age)).isoformat()}
        for i, age in enumerate([19, 2, 14, 11])
    ]
    items, _, _ = collect(
        "smartrecruiters",
        [
            ("limit=", {"totalFound": len(rows), "content": rows}),
            ("postings/", {"jobAd": {"sections": {"jobDescription": {"text": TEXT}}}}),
        ],
    )
    assert [row["title"] for row in items] == [
        "Engineer 2",
        "Engineer 3",
        "Engineer 1",
        "Engineer 0",
    ]


@pytest.mark.parametrize("days, first", [(1, "new"), (6, "waiting")])
def test_a_chosen_city_comes_before_an_unclear_place_until_the_seventh_day(days, first):
    """A new office match goes first across visits, without starving unclear locations."""
    earlier = datetime.now(UTC) - timedelta(days=days)
    source = {
        "kind": "workday",
        "name": "Example",
        "config": {
            "board": "example.wd5.myworkdayjobs.com/Careers",
            "max_results": 1,
            "filters": {"only_cities": ["Bonn"]},
        },
        "waiting_details": {
            "workday:example.wd5.myworkdayjobs.com/Careers:/job/waiting": earlier.isoformat()
        },
    }
    opened = []

    def request(url, *, body=None, **kwargs):
        """Only the second listing names the chosen city."""
        if body:
            return json.dumps(
                {
                    "jobPostings": [
                        {
                            "externalPath": "/job/waiting",
                            "title": "Engineer",
                            "locationsText": "2 Locations",
                        },
                        {"externalPath": "/job/new", "title": "Engineer", "locationsText": "Bonn"},
                    ]
                }
            ).encode()
        opened.append(url.rsplit("/", 1)[-1])
        return json.dumps({"jobPostingInfo": {"location": "Bonn", "jobDescription": TEXT}}).encode()

    company.collect(source, request, feeds.html_text)
    assert opened == [first]


def test_the_checks_of_a_large_board_open_every_post_in_turn(collection, monkeypatch):
    """New posts first, a limited number a check, then those checked longest ago."""
    _, service = collection
    source, opened = smartrecruiters_board(monkeypatch, service, range(1, 6), max_results=2)
    for created, received, waiting in ((2, 2, 3), (2, 4, 1), (1, 5, 0)):
        task = run(service, source)
        result = task["result"]
        assert (result["created"], result["received"]) == (created, received)
        assert result["listed"] == 5 and result["postponed_descriptions"] == waiting
        assert result["unavailable_descriptions"] == 0
        assert result.get("result_capped", False) == bool(waiting)
        said = " ".join(result["diagnostics"][0].get("warnings", []))
        assert ("The others follow at the next checks." in said) == bool(waiting)
        check = service.get_run(task["run_id"])
        assert check["partial"] == bool(waiting)
        assert check["counts"]["postponed_descriptions"] == waiting
    assert opened == [1, 2, 3, 4, 5]

    # Days later their texts are read again, the oldest first.
    for number, days in {3: 9, 5: 8, 1: 7, 4: 6, 2: 5}.items():
        checked_at = (datetime.now(UTC) - timedelta(days=days)).isoformat(timespec="microseconds")
        service.db.execute(
            "UPDATE posting_details SET checked_at=? WHERE identity=?",
            (checked_at, f"smartrecruiters:example:{number}"),
        )
    opened.clear()
    result = run(service, source)["result"]
    assert opened == [3, 5]
    assert result["received"] == 5 and "result_capped" not in result


@pytest.mark.parametrize(
    "line,order",
    [
        ("Roles: Nurse", [[4, 5], [1, 2], [3]]),
        ("I like nurses", [[1, 2], [3, 4], [5]]),
    ],
)
def test_posts_with_a_close_title_are_opened_first(collection, monkeypatch, line, order):
    """The two nurses are the last of the list. Every other post follows, whatever its title."""
    workspace, service = collection
    PreferencesService(workspace).update_preferences(
        "looking_for", PreferencesUpdate(expected_version=0, items=[{"text": line}])
    )
    titles = {3: 2027, 4: "Night Nurse", 5: "Nurse"}
    source, opened = smartrecruiters_board(
        monkeypatch, service, range(1, 6), titles=titles, max_results=2
    )
    for numbers in order:
        opened.clear()
        assert run(service, source)["state"] == "succeeded"
        assert opened == numbers
    assert workspace.list_jobs()["total"] == 5


def test_a_very_long_title_does_not_fill_the_memory():
    """One letter can become eighteen when a title is compared, and a list may have 64 MB."""
    rows = [smartrecruiters_row(1), smartrecruiters_row(2) | {"name": "\ufdfa" * 1_000_000}]
    listing = json.dumps({"totalFound": 2, "content": rows}, ensure_ascii=False).encode()
    text = json.dumps({"jobAd": {"sections": {"jobDescription": {"text": TEXT}}}}).encode()
    source = {
        "name": "Example",
        "kind": "smartrecruiters",
        "config": {"board": "example", "filters": {}},
        "close_title": lambda title: "Engineer" in title,
    }
    tracemalloc.start()
    try:
        items = company.collect(
            source, lambda url, **_: listing if "limit=" in url else text, feeds.html_text
        )
        assert tracemalloc.get_traced_memory()[1] < 50_000_000
    finally:
        tracemalloc.stop()
    assert [len(item["title"]) for item in items] == [10, 400]


def test_a_closed_post_is_noticed_while_others_wait(collection, monkeypatch):
    """The listing is whole, so a post that is not on it is gone."""
    workspace, service = collection
    numbers = [1, 2, 3, 4, 5]
    source, _ = smartrecruiters_board(monkeypatch, service, numbers, max_results=2)
    assert run(service, source)["result"]["created"] == 2
    numbers.remove(1)
    result = run(service, source)["result"]
    assert result["result_capped"] and result["unlisted"] == 1
    closed = workspace.list_jobs(signal="no_longer_listed")["items"]
    assert [job["title"] for job in closed] == ["Engineer 1"]


def test_a_check_in_several_steps_keeps_its_page_limit(collection, monkeypatch):
    """The listing and one page fit into a step, the others follow in the next ones."""
    _, service = collection
    source, opened = smartrecruiters_board(monkeypatch, service, range(1, 7), max_results=3)
    monkeypatch.setattr(policy, "REQUEST_BATCH_SIZE", 2)
    task = run(service, source)
    assert task["state"] == "queued" and opened == [1]
    monkeypatch.setattr(policy, "REQUEST_BATCH_SIZE", 40)
    service.db.execute("UPDATE tasks SET next_run_at=? WHERE id=?", (now(), task["id"]))
    service.run_task(service.claim_task("test", kind="collect"), "test")
    result = service.get_task(task["id"])["result"]
    assert opened == [1, 2, 3]
    assert result["created"] == 3 and result["postponed_descriptions"] == 3


def collector_clock(monkeypatch):
    """Return a function that moves the collector's clock on by some hours."""
    clock = [datetime.now(UTC)]
    monkeypatch.setattr(company, "now", lambda: clock[0].isoformat(timespec="microseconds"))

    def later(hours):
        """The time between two checks."""
        clock[0] += timedelta(hours=hours)

    return later


def finish(service, source):
    """Run one check to its end, with its tries after an error."""
    task = run(service, source)
    while task["state"] == "queued":
        service.db.execute("UPDATE tasks SET next_run_at=? WHERE id=?", (now(), task["id"]))
        service.run_task(service.claim_task("test", kind="collect"), "test")
        task = service.get_task(task["id"])
    return task


def test_a_new_post_without_a_stated_place_is_opened_before_a_second_look(collection, monkeypatch):
    """Only the page of a post for "2 Locations" says where it is."""
    _, service = collection
    open_gate(service, "workday")
    later = collector_clock(monkeypatch)
    rows = [
        {"title": f"Nurse {n}", "externalPath": f"/job/{n}", "locationsText": "Berlin"}
        for n in range(1, 7)
    ]
    opened = []

    def send(request):
        """Every post is in Berlin."""
        if request.url.path.endswith("/jobs"):
            return httpx.Response(200, json={"jobPostings": rows, "total": len(rows)})
        opened.append(request.url.path.rsplit("/", 1)[-1])
        return httpx.Response(
            200, json={"jobPostingInfo": {"location": "Berlin", "jobDescription": TEXT}}
        )

    mock_http(monkeypatch, send)
    source = service.create_source(
        SourceCreate(
            name="Example",
            kind="workday",
            config={"board": "example.wd5.myworkdayjobs.com/Careers", "max_results": 2},
            filters=Filters(locations=["Berlin"]),
        )
    )
    for _ in range(3):
        run(service, source)
        later(12)
    rows.append({"title": "Nurse 7", "externalPath": "/job/7", "locationsText": "2 Locations"})
    later(12)
    opened.clear()
    result = run(service, source)["result"]
    assert opened == ["7", "1"]  # Posts 1 to 6 are all due, more than a check opens.
    assert result["created"] == 1 and result["received"] == 7
    assert result["postponed_descriptions"] == 0 and "result_capped" not in result


def bamboohr_board(monkeypatch, service, count, fitting, **config):
    """Serve ``count`` posts, some of them in Berlin. Return their source and those opened."""
    opened = []
    rows = [
        {
            "id": n,
            "jobOpeningName": f"Nurse {n}",
            "location": {"city": "Berlin" if n in fitting else "Kiel"},
        }
        for n in range(1, count + 1)
    ]

    def send(request):
        """The listing names no country, so chai reads the place on the page of each post."""
        if request.url.path.endswith("/list"):
            return httpx.Response(200, json={"result": rows})
        number = int(request.url.path.split("/")[-2])
        opened.append(number)
        place = {**rows[number - 1]["location"], "addressCountry": "Germany"}
        return httpx.Response(
            200, json={"result": {"jobOpening": {"description": TEXT, "location": place}}}
        )

    mock_http(monkeypatch, send)
    open_gate(service, "bamboohr")
    source = service.create_source(
        SourceCreate(
            name="Example",
            kind="bamboohr",
            config={"board": "example", **config},
            filters=Filters(locations=["Berlin"]),
        )
    )
    return source, opened


def test_posts_that_do_not_fit_are_remembered_and_opened_in_the_same_turn(collection, monkeypatch):
    """Each page once, then kept and other posts alike, those opened longest ago first."""
    workspace, service = collection
    later = collector_clock(monkeypatch)
    source, opened = bamboohr_board(monkeypatch, service, 5, {2, 5}, max_results=2)
    for received, waiting in ((1, 3), (1, 1), (2, 0)):
        task = run(service, source)
        result = task["result"]
        assert result["listed"] == 5 and result["received"] == received
        assert result["postponed_descriptions"] == waiting
        assert service.get_run(task["run_id"])["partial"] == bool(waiting)
        later(1)
    assert opened == [1, 2, 3, 4, 5]
    assert {job["title"] for job in workspace.list_jobs()["items"]} == {"Nurse 2", "Nurse 5"}

    opened.clear()
    assert run(service, source)["result"]["unavailable_descriptions"] == 0
    assert opened == []  # Read within the last day.
    later(30)
    for _ in range(3):
        task = run(service, source)
        assert not service.get_run(task["run_id"])["partial"]
        later(1)
    assert opened == [1, 2, 3, 4, 5]


@pytest.mark.parametrize("answer", [500, 404, b"{}", b"null", b"[]", b'"No"'])
def test_pages_that_give_no_text_hold_up_no_other_post(collection, monkeypatch, answer):
    """They came first at every check, so the posts after them were never opened."""
    workspace, service = collection
    later = collector_clock(monkeypatch)
    source, _ = smartrecruiters_board(monkeypatch, service, range(1, 5), max_results=2)
    board, both = feeds.fetch_bytes, answer in (404, b"{}")

    def fetch(url, **kwargs):
        """The page of post 1 is broken, and with a 404 or no text that of post 2 too."""
        number = url.rsplit("/", 1)[-1]
        if number != "1" and (number != "2" or not both):
            return board(url, **kwargs)
        if isinstance(answer, bytes):
            return answer
        raise DomainError(502, "source_http", "Not available.", {"http_status": answer})

    monkeypatch.setattr(feeds, "fetch_bytes", fetch)
    for _ in range(3):
        task = finish(service, source)
        assert task["state"] == "succeeded" and not task["error"]
        later(25)
    kept = {job["title"] for job in workspace.list_jobs()["items"]}
    assert kept == {f"Engineer {n}" for n in ((3, 4) if both else (2, 3, 4))}
    assert task["result"]["unavailable_descriptions"] == (2 if both else 1)


def test_a_broken_page_of_joincom_is_loaded_again(collection, monkeypatch):
    """What could not be read must not stay in the memory of the check."""
    workspace, service = collection
    open_gate(service, "joincom")
    listing = join_page({"jobs": {"items": [join_job(1), join_job(2)]}})
    text = join_page({"job": {"description": TEXT}})
    broken = [b"<p>Back soon.</p>"] * 4

    def send(request):
        """The page of job 1 is broken four times."""
        path = request.url.path
        if not path.endswith("-engineer"):
            return httpx.Response(200, content=listing)
        return httpx.Response(
            200, content=broken.pop() if broken and path.endswith("/1-engineer") else text
        )

    mock_http(monkeypatch, send)
    source = service.create_source(
        SourceCreate(name="Example", kind="joincom", config={"board": "example"})
    )
    task = finish(service, source)
    assert task["state"] == "succeeded" and len(broken) == 1
    assert [job["title"] for job in workspace.list_jobs()["items"]] == ["Engineer 2"]
    assert finish(service, source)["state"] == "succeeded" and not broken
    assert workspace.list_jobs()["total"] == 2


@pytest.mark.parametrize("status", [401, 403])
def test_a_page_that_asks_for_a_login_is_told(collection, monkeypatch, status):
    """That is no ad without a text. The next check opens another one first."""
    workspace, service = collection
    later = collector_clock(monkeypatch)
    source, _ = smartrecruiters_board(monkeypatch, service, range(1, 5), max_results=1)
    service.db.execute("UPDATE sources SET enabled=1")
    tries = []

    def send(request):
        """The page of post 1 is closed."""
        number = request.url.path.rsplit("/", 1)[-1]
        if number == "postings":
            rows = [smartrecruiters_row(number) for number in range(1, 5)]
            return httpx.Response(200, json={"totalFound": 4, "content": rows})
        tries.append(number)
        return httpx.Response(
            status if number == "1" else 200,
            json={"jobAd": {"sections": {"jobDescription": {"text": TEXT}}}},
        )

    mock_http(monkeypatch, send)
    task = finish(service, source)
    assert task["state"] == "failed" and set(tries) == {"1"}
    with service.db.connect() as conn:
        assert source_failures(conn)["source_failures"][0]["reason"] == "blocked"
    for _ in range(3):
        later(1)
        assert finish(service, source)["state"] == "succeeded"
    assert workspace.list_jobs()["total"] == 3 and tries[-3:] == ["2", "3", "4"]


def test_a_page_that_was_not_there_is_opened_again_at_the_next_check(collection, monkeypatch):
    """A new post can be on the list a little before its page is."""
    workspace, service = collection
    later = collector_clock(monkeypatch)
    source, opened = smartrecruiters_board(monkeypatch, service, [1, 2])
    board, missing = feeds.fetch_bytes, ["1"]

    def fetch(url, **kwargs):
        """The page of post 1 comes after the first check."""
        if url.rsplit("/", 1)[-1] in missing:
            raise DomainError(502, "source_http", "Not available.", {"http_status": 404})
        return board(url, **kwargs)

    monkeypatch.setattr(feeds, "fetch_bytes", fetch)
    assert finish(service, source)["result"]["created"] == 1
    missing.clear()
    later(1)
    assert finish(service, source)["result"]["created"] == 1
    assert opened == [2, 1]
    assert workspace.list_jobs()["total"] == 2


def test_a_clock_that_was_wrong_holds_up_no_post(collection, monkeypatch):
    """The computer said next year once. What it wrote down then does not count."""
    _, service = collection
    later = collector_clock(monkeypatch)
    source, opened = bamboohr_board(monkeypatch, service, 3, {1})
    later(24 * 365)
    run(service, source)
    later(-24 * 365)
    opened.clear()
    run(service, source)
    assert sorted(opened) == [1, 2, 3]
    opened.clear()
    run(service, source)
    assert opened == []


def test_an_edited_source_opens_every_post_again(collection, monkeypatch):
    """Other filters can let a post pass that did not fit. The number of pages changes nothing."""
    _, service = collection
    source, opened = bamboohr_board(monkeypatch, service, 3, {1})
    run(service, source)

    def edit(**changes):
        """Change the source and check it."""
        nonlocal source
        opened.clear()
        source = service.update_source(
            source["id"], SourcePatch(expected_version=source["version"], **changes)
        )
        return run(service, source)["result"]

    edit(config={"max_results": 50})
    assert opened == []
    assert edit(filters=Filters(locations=["Kiel"]))["created"] == 2
    assert opened == [2, 3]


@pytest.mark.parametrize("end", ["delete", "restore"])
def test_what_chai_remembers_of_opened_posts_goes_with_them(collection, monkeypatch, tmp_path, end):
    """It names only posts on the list, is in no export and ends with its source."""
    workspace, service = collection
    source, _ = bamboohr_board(monkeypatch, service, 3, {1})
    backup = tmp_path / "before.sqlite"
    service.db.backup(backup)

    def remembered():
        """The posts chai knows it opened and did not keep."""
        rows = service.db.all("SELECT data FROM settings WHERE key LIKE 'opened_ads:%'")
        return [sorted(json.loads(row["data"])["ads"]) for row in rows]

    run(service, source)
    assert remembered() == [["bamboohr:example:2", "bamboohr:example:3"]]
    assert "bamboohr:example:2" not in "".join(export_records(service.db))
    rows = [{"id": n, "jobOpeningName": f"Nurse {n}"} for n in (1, 3)]
    mock_http(monkeypatch, lambda request: httpx.Response(200, json={"result": rows}))
    run(service, source)
    assert remembered() == [["bamboohr:example:3"]]
    if end == "delete":
        service.delete_source(source["id"])
    else:
        restore_database(workspace, backup)
    assert remembered() == []


def test_texts_that_wait_for_a_new_look_are_not_skipped_by_an_unchanged_board(
    collection, monkeypatch
):
    """A 304 would leave the third text unread until the board changes or a day is over."""
    _, service = collection
    board = {
        "jobs": greenhouse_jobs(3, content=False),
        "etag": '"1"',
        "page": {"content": TEXT},
    }
    calls = greenhouse_board(monkeypatch, board)
    source = greenhouse_source(service)
    assert run(service, source)["result"]["validators"]
    source = service.update_source(
        source["id"], SourcePatch(expected_version=source["version"], config={"max_results": 2})
    )
    service.db.execute("UPDATE posting_details SET checked_at='2026-01-01T00:00:00+00:00'")
    for pages in (2, 1):
        calls.clear()
        assert run(service, source)["state"] == "succeeded"
        assert sum("/jobs/" in path for path, _ in calls) == pages


def test_an_unchanged_personio_feed_is_asked_with_its_last_modified_date(collection, monkeypatch):
    workspace, service = collection
    open_gate(service, "personio")
    stamp = "Wed, 16 Dec 2026 08:00:00 GMT"
    calls = []

    def send(request):
        held = request.headers.get("if-modified-since")
        calls.append((request.headers.get("if-none-match"), held))
        if held == stamp:
            return httpx.Response(304)
        return httpx.Response(200, content=PERSONIO, headers={"Last-Modified": stamp})

    mock_http(monkeypatch, send)
    source = service.create_source(
        SourceCreate(name="Example", kind="personio", config={"board": "example"})
    )
    assert run(service, source)["state"] == "succeeded"
    second = run(service, source)
    assert calls == [(None, None), (None, stamp)]
    assert second["state"] == "succeeded" and second["result"]["unchanged"]
    assert workspace.list_jobs()["total"] == 2
    assert workspace.list_jobs(signal="no_longer_listed")["total"] == 0


def test_an_edited_source_reads_its_board_in_full(collection, monkeypatch):
    _, service = collection
    calls = greenhouse_board(monkeypatch, {"jobs": greenhouse_jobs(3), "etag": '"1"'})
    source = greenhouse_source(service)
    assert run(service, source)["state"] == "succeeded"
    source = service.update_source(
        source["id"],
        SourcePatch(expected_version=source["version"], filters=Filters(titles=["Engineer"])),
    )
    calls.clear()
    edited = run(service, source)
    assert calls[0] == ("/v1/boards/example/jobs", None)
    assert edited["state"] == "succeeded" and not edited["result"].get("unchanged")


def test_a_304_to_a_request_without_validators_is_an_error(collection, monkeypatch):
    _, service = collection
    mock_http(monkeypatch, lambda request: httpx.Response(304))
    task = run(service, greenhouse_source(service))
    assert task["state"] == "queued" and not task["result"].get("unchanged")
    assert task["result"]["attempt_history"][-1]["reason"] == "source_http"
    assert (
        task["error"]
        == "Chai could not get the page from the site (HTTP 304). Check the address or try again later."
    )


def test_a_check_that_left_work_open_is_not_reused(collection, monkeypatch):
    _, service = collection
    jobs = greenhouse_jobs(3)
    jobs["jobs"][2]["content"] = ""  # its text is only on its own page, which is gone
    board = {"jobs": jobs, "etag": '"1"'}
    calls = greenhouse_board(monkeypatch, board)
    source = greenhouse_source(service)
    assert run(service, source)["result"]["unavailable_descriptions"] == 1
    # A text the last check could not read is asked for again.
    calls.clear()
    assert run(service, source)["state"] == "succeeded"
    assert calls[0] == ("/v1/boards/example/jobs", None)

    # A board that answered empty: its next empty answer confirms its jobs are gone.
    board.update(jobs={"jobs": []}, etag='"2"')
    assert run(service, source)["result"]["listing_empty"]
    calls.clear()
    confirmed = run(service, source)
    assert calls[0] == ("/v1/boards/example/jobs", None)
    assert confirmed["result"]["unlisted"] == 2


@pytest.mark.parametrize(
    "etag", ['"\u00fc"', '"' + "x" * 1024 + '"'], ids=["non-ascii", "oversized"]
)
def test_a_validator_that_cannot_be_sent_back_is_not_kept(collection, monkeypatch, etag):
    _, service = collection
    calls = []

    def send(request):
        calls.append(request.headers.get("if-none-match"))
        if request.url.path.endswith("/offices"):
            return httpx.Response(200, json={"offices": []})
        return httpx.Response(200, json=greenhouse_jobs(1), headers=[(b"ETag", etag.encode())])

    mock_http(monkeypatch, send)
    source = greenhouse_source(service)
    first = run(service, source)
    assert first["state"] == "succeeded" and "validators" not in first["result"]
    second = run(service, source)
    assert second["state"] == "succeeded" and calls == [None] * 4


def test_an_unchanged_board_is_read_in_full_once_a_day(collection, monkeypatch):
    _, service = collection
    calls = greenhouse_board(monkeypatch, {"jobs": greenhouse_jobs(2), "etag": '"1"'})
    source = greenhouse_source(service)
    first = run(service, source)

    def read(task, hours_ago):
        """Date the last full read of the board ``hours_ago`` back."""
        stamp = (datetime.now(UTC) - timedelta(hours=hours_ago)).isoformat(timespec="microseconds")
        service.db.execute(
            "UPDATE tasks SET result=json_set(result,'$.listing_read_at',?) WHERE id=?",
            (stamp, task["id"]),
        )
        return stamp

    stamp = read(first, 23)
    calls.clear()
    second = run(service, source)
    assert calls == [("/v1/boards/example/jobs", '"1"')]
    assert second["result"]["unchanged"] and second["result"]["listing_read_at"] == stamp

    read(second, 25)
    calls.clear()
    third = run(service, source)
    # Its listing without the validator, then its offices: texts and places are read again.
    assert calls == [("/v1/boards/example/jobs", None), ("/v1/boards/example/offices", None)]
    assert not third["result"].get("unchanged")
    assert third["result"]["listing_read_at"] == third["result"]["started_at"]


# Posts of one Greenhouse job -------------------------------------------------


def greenhouse_post(post, job, title, city, language="en", text=TEXT):
    """A listing row; the posts of one job share its internal id, a prospect post has none."""
    return {
        "id": post,
        "internal_job_id": job,
        "requisition_id": "REQ-1" if job else None,
        "title": title,
        "language": language,
        "location": {"name": city},
        "absolute_url": f"https://example.org/careers/?gh_jid={post}",
        "first_published": "2026-10-26T09:09:55-04:00",
        "content": html.escape(text),
    }


def greenhouse_listing(service, monkeypatch, listing):
    """A source of a board that answers ``listing`` (changed in place), no validator, no offices."""

    def send(request):
        """The listing for every request but the offices."""
        if request.url.path.endswith("/offices"):
            return httpx.Response(200, json={"offices": []})
        return httpx.Response(200, json=listing)

    mock_http(monkeypatch, send)
    return greenhouse_source(service)


def observations(workspace, job_id):
    """A job's postings: identity -> unlisted_at."""
    rows = workspace.db.all("SELECT identity,unlisted_at FROM postings WHERE job_id=?", (job_id,))
    return {row["identity"]: row["unlisted_at"] for row in rows}


def test_malformed_archived_countries_do_not_block_other_omissions(collection, monkeypatch):
    """Only the missing job with valid country evidence matches the board's current filter."""
    workspace, service = collection
    listing = {"jobs": [greenhouse_post(3, 30, "Clerk", "Germany")]}
    source = greenhouse_listing(service, monkeypatch, listing)
    source = service.update_source(
        source["id"],
        SourcePatch(
            expected_version=source["version"], filters=Filters(locations=["Remote", "Germany"])
        ),
    )
    for post, countries in ((1, [12]), (2, ["Germany"])):
        workspace.ingest_job(
            {
                "source_id": source["id"],
                "source_key": f"greenhouse:example:{post}",
                "title": f"Engineer {post}",
                "location": "France",
                "posting": TEXT,
                "metadata": {"eligible_countries": countries},
            }
        )

    task = run(service, source)
    assert task["state"] == "succeeded" and task["result"]["unlisted"] == 1
    jobs = {
        job["title"]: job["signals"]["no_longer_listed"] for job in workspace.list_jobs()["items"]
    }
    assert jobs == {"Engineer 1": False, "Engineer 2": True, "Clerk": False}


@pytest.mark.parametrize("change_filter", [False, True])
def test_a_company_board_filters_on_places_past_the_storage_limit(
    collection, monkeypatch, change_filter
):
    """Keep the original display limit and use the full place for collection and omission."""
    workspace, service = collection
    places = " · ".join(f"Office {number}, Germany" for number in range(30))
    assert len(places) > 500
    listing = {
        "jobs": [
            greenhouse_post(91, 9, "Engineer", f"{places} · Munich, Germany"),
            greenhouse_post(92, 10, "Clerk", f"{places} · Berlin, Germany"),
        ]
    }
    source = greenhouse_listing(service, monkeypatch, listing)
    source = service.update_source(
        source["id"],
        SourcePatch(expected_version=source["version"], filters=Filters(locations=["Munich"])),
    )

    task = run(service, source)
    assert task["state"] == "succeeded"
    assert task["result"]["created"] == 1
    assert [(job["title"], job["location"]) for job in workspace.list_jobs()["items"]] == [
        ("Engineer", places[:500])
    ]

    if change_filter:
        source = service.update_source(
            source["id"],
            SourcePatch(expected_version=source["version"], filters=Filters(locations=["Berlin"])),
        )
    listing["jobs"].pop(0)
    task = run(service, source)
    assert task["state"] == "succeeded"
    unlisted = 0 if change_filter else 1
    assert task["result"].get("unlisted", 0) == unlisted
    assert workspace.list_jobs(signal="no_longer_listed")["total"] == unlisted


def test_greenhouse_items_name_the_job_of_their_post(collection, monkeypatch):
    listing = {
        "jobs": [
            greenhouse_post(9101, 9100, "Platform Engineer", "Berlin, Germany"),
            greenhouse_post(9201, None, "Open application", "Berlin, Germany"),
        ]
    }
    rows, _, _ = collect("greenhouse", [("/jobs", listing), ("/offices", {})])
    assert rows[0]["source_key"] == "greenhouse:example:9101"
    assert rows[0]["job_key"] == "greenhouse:example:job:9100"
    assert rows[0]["metadata"]["internal_job_id"] == 9100
    assert rows[0]["metadata"]["requisition_id"] == "REQ-1"
    assert "job_key" not in rows[1] and "internal_job_id" not in rows[1]["metadata"]

    # A Test shows the posts, not the key.
    _, service = collection
    greenhouse_listing(service, monkeypatch, listing)
    preview = service.preview_source(
        SourcePreview(name="Example", kind="greenhouse", config={"board": "example"})
    )
    assert preview["total"] == 2 and not any("job_key" in item for item in preview["items"])


def test_the_posts_of_one_greenhouse_job_are_one_job_with_a_posting_each(collection, monkeypatch):
    workspace, service = collection
    listing = {
        "jobs": [
            greenhouse_post(9101, 9100, "Platform Engineer (m/f/d)", "Berlin, Germany"),
            greenhouse_post(9102, 9100, "Platform Engineer (m/f/d)", "Munich, Germany"),
            greenhouse_post(9103, 9100, "Senior Platform Engineer (m/f/d)", "Hamburg, Germany"),
            greenhouse_post(9104, 9100, "Platform Engineer (m/f/d)", "Cologne, Germany"),
        ]
    }
    source = greenhouse_listing(service, monkeypatch, listing)
    task = run(service, source)
    assert (task["result"]["received"], task["result"]["created"]) == (4, 1)
    (job,) = workspace.list_jobs()["items"]
    # The job shows the post seen first and names every post's place; each post is
    # an observation of it.
    places = "Berlin, Germany · Munich, Germany · Hamburg, Germany · Cologne, Germany"
    assert (job["title"], job["location"]) == ("Platform Engineer (m/f/d)", places)
    posts = [f"greenhouse:example:{post}" for post in (9101, 9102, 9103, 9104)]
    assert observations(workspace, job["id"]) == dict.fromkeys(posts)
    version = workspace.get_job(job["id"])["version"]
    refreshed = workspace.db.all("SELECT id FROM events WHERE kind='job_refreshed'")

    # A later check sights every post again without rewriting the job.
    assert run(service, source)["result"]["existing"] == 4
    assert workspace.get_job(job["id"])["version"] == version
    assert workspace.db.all("SELECT id FROM events WHERE kind='job_refreshed'") == refreshed
    assert [item["id"] for item in workspace.list_jobs(location="Munich")["items"]] == [job["id"]]
    assert [item["id"] for item in workspace.list_jobs(q="Hamburg")["items"]] == [job["id"]]

    # A post the board stops listing is unlisted on its own; the job stays listed.
    listing["jobs"].pop(2)
    assert run(service, source)["result"]["unlisted"] == 1
    unlisted = [post for post, at in observations(workspace, job["id"]).items() if at]
    assert unlisted == ["greenhouse:example:9103"]
    assert not workspace.get_job(job["id"])["signals"]["no_longer_listed"]
    assert workspace.list_jobs(signal="no_longer_listed")["total"] == 0

    # Once the board lists none of its posts, the job is no longer listed.
    listing["jobs"] = [greenhouse_post(9501, 9500, "Data Engineer", "Berlin, Germany")]
    run(service, source)
    assert workspace.get_job(job["id"])["signals"]["no_longer_listed"]
    assert workspace.list_jobs(signal="no_longer_listed")["total"] == 1

    # A pasted link of any post finds the job.
    resolved = workspace.resolve_jobs({"url": "https://job-boards.greenhouse.io/example/jobs/9102"})
    (found,) = resolved["items"]
    assert found["id"] == job["id"] and "greenhouse:example:9102" in found["matched_by"]


def test_greenhouse_posts_sharing_a_careers_page_are_listed_independently(collection, monkeypatch):
    """The internal job groups posts, even when different jobs use the same URL."""
    workspace, service = collection
    listing = {
        "jobs": [
            greenhouse_post(9101, 9100, "Baker", "Berlin"),
            greenhouse_post(9201, 9200, "Florist", "Hamburg"),
            greenhouse_post(9102, 9100, "Bäcker", "Munich"),
        ]
    }
    for post in listing["jobs"]:
        post["absolute_url"] = "https://example.org/careers"
    source = greenhouse_listing(service, monkeypatch, listing)
    assert run(service, source)["result"]["created"] == 2
    jobs = {job["title"]: job["id"] for job in workspace.list_jobs()["items"]}
    assert observations(workspace, jobs["Baker"]) == {
        "greenhouse:example:9101": None,
        "greenhouse:example:9102": None,
    }
    assert observations(workspace, jobs["Florist"]) == {"greenhouse:example:9201": None}

    listing["jobs"].pop()
    assert run(service, source)["result"]["unlisted"] == 1
    posts = observations(workspace, jobs["Baker"])
    assert posts["greenhouse:example:9101"] is None and posts["greenhouse:example:9102"]
    assert not workspace.get_job(jobs["Baker"])["signals"]["no_longer_listed"]


@pytest.mark.parametrize("origin", ["board", "manual"])
@pytest.mark.parametrize("name_source", [False, True])
async def test_pasting_a_greenhouse_careers_page_keeps_the_boards_observation(
    collection, monkeypatch, origin, name_source
):
    """A manual paste cannot strand the board's first writer under a URL identity."""
    workspace, service = collection
    url = "https://example.org/careers"
    first = greenhouse_post(9101, 9100, "Baker", "Berlin") | {"absolute_url": url}
    listing = {"jobs": [first]}
    source = greenhouse_listing(service, monkeypatch, listing)
    paste = JobInput(
        url=url,
        posting="Bake bread.",
        source_id=source["id"] if name_source else None,
        metadata={"custom": True},
    )
    if origin == "manual":
        await jobs_create(workspace, paste)
    run(service, source)
    (job,) = workspace.list_jobs()["items"]
    before = workspace.db.one("SELECT * FROM postings")
    assert before["source_id"] == source["id"]

    assert (await jobs_create(workspace, paste))["id"] == job["id"]
    assert workspace.db.one("SELECT metadata_origin FROM jobs")["metadata_origin"] == "caller"
    assert observations(workspace, job["id"]) == {"greenhouse:example:9101": None}
    for title in ("Head Baker", "Pastry Chef"):
        first["title"] = title
        assert run(service, source)["state"] == "succeeded"
        assert workspace.get_job(job["id"])["title"] == title
    (after,) = workspace.db.all("SELECT * FROM postings")
    for key in ("id", "identity", "first_seen_at", "source_id"):
        assert after[key] == before[key]

    listing["jobs"] = [greenhouse_post(9102, 9100, "Bäcker", "Munich")]
    assert run(service, source)["result"]["unlisted"] == 1
    assert observations(workspace, job["id"])["greenhouse:example:9101"]
    run(service, source)
    assert workspace.get_job(job["id"])["title"] == "Bäcker"
    listing["jobs"] = [greenhouse_post(9201, 9200, "Florist", "Hamburg")]
    run(service, source)
    assert workspace.get_job(job["id"])["signals"]["no_longer_listed"]


@pytest.mark.parametrize("first", ["keyed", "keyless"])
async def test_a_keyless_collection_keeps_its_own_observation(collection, monkeypatch, first):
    """A second source may confirm a URL without a key, in either collection order."""
    workspace, service = collection
    keyed = greenhouse_source(service)
    keyless = service.create_source(
        SourceCreate(name="Other", kind="greenhouse", config={"board": "other"})
    )
    url = "https://example.org/careers"
    item = {"url": url, "posting": "Bake bread."}

    def collect(source):
        """Only one of the two sources supplies an external ID."""
        if source["id"] == keyed["id"]:
            metadata = {"ats": "greenhouse", "board": "example", "external_id": "9101"}
            return [item | {"source_key": "greenhouse:example:9101", "metadata": metadata}]
        return [item]

    patch_discovery(monkeypatch, "fetch_postings", collect)
    initial, later = (keyless, keyed) if first == "keyless" else (keyed, keyless)
    assert run(service, initial)["state"] == "succeeded"
    assert run(service, later)["state"] == "succeeded"
    (job,) = workspace.list_jobs()["items"]
    rows = workspace.db.all("SELECT source_id,identity FROM postings WHERE job_id=?", (job["id"],))
    assert {row["source_id"]: row["identity"] for row in rows} == {
        keyed["id"]: "greenhouse:example:9101",
        keyless["id"]: "url:" + url,
    }
    before = workspace.db.all("SELECT * FROM postings ORDER BY id")
    await jobs_create(workspace, JobInput(url=url, posting="Shape dough.", source_id=keyed["id"]))
    assert workspace.db.all("SELECT * FROM postings ORDER BY id") == before


def test_a_greenhouse_job_names_the_places_its_details_can_save(collection, monkeypatch):
    workspace, service = collection
    cities = [f"Synthetic City Number {n}, Example Region, Germany" for n in range(1, 21)]
    listing = {
        "jobs": [
            greenhouse_post(9100 + n, 9100, "Platform Engineer", city)
            for n, city in enumerate(cities, 1)
        ]
    }
    source = greenhouse_listing(service, monkeypatch, listing)
    run(service, source)
    (job,) = workspace.list_jobs()["items"]
    job = workspace.get_job(job["id"])
    # The first places in the board's order, up to the next one that would pass 500 characters.
    kept = job["location"].split(" · ")
    assert len(kept) > 1 and kept == cities[: len(kept)]
    assert len(job["location"]) <= 500 < len(" · ".join(cities[: len(kept) + 1]))
    run(service, source)
    assert workspace.get_job(job["id"])["version"] == job["version"]

    # The details dialog sends every field back.
    fields = {key: job[key] for key in ("company", "location", "posting")}
    edit = {**fields, "title": "Staff Platform Engineer", "expected_version": job["version"]}
    assert workspace.update_job(job["id"], edit)["title"] == "Staff Platform Engineer"


def test_a_greenhouse_job_of_one_post_moves_with_it(collection, monkeypatch):
    workspace, service = collection
    listing = {"jobs": [greenhouse_post(9101, 9100, "Platform Engineer", "Berlin, Germany")]}
    source = greenhouse_listing(service, monkeypatch, listing)
    run(service, source)
    listing["jobs"][0]["location"] = {"name": "Hamburg, Germany"}
    run(service, source)
    (job,) = workspace.list_jobs()["items"]
    assert job["location"] == "Hamburg, Germany"
    assert workspace.list_jobs(location="Berlin")["total"] == 0


def test_the_next_open_post_writes_a_greenhouse_job_once_its_first_post_closes(
    collection, monkeypatch
):
    """Only the same post can reuse its original publication date on a later check."""
    workspace, service = collection
    listing = {
        "jobs": [
            greenhouse_post(9101, 9100, "Platform Engineer (m/f/d)", "Berlin, Germany"),
            greenhouse_post(9102, 9100, "Senior Platform Engineer (m/f/d)", "Munich, Germany"),
        ]
    }
    listing["jobs"][1].pop("first_published")
    source = greenhouse_listing(service, monkeypatch, listing)
    run(service, source)
    (job,) = workspace.list_jobs()["items"]
    listing["jobs"][0].pop("first_published")
    run(service, source)
    assert workspace.get_job(job["id"])["metadata"]["date_posted"] == "2026-10-26"
    listing["jobs"].pop(0)
    # The check that misses the first post unlists it when it ends ...
    run(service, source)
    assert workspace.get_job(job["id"])["url"].endswith("gh_jid=9101")
    # ... and the next one takes the job's fields from the post still listed.
    run(service, source)
    taken = workspace.get_job(job["id"])
    assert taken["title"] == "Senior Platform Engineer (m/f/d)"
    assert taken["url"].endswith("gh_jid=9102") and taken["metadata"]["external_id"] == "9102"
    assert taken["metadata"]["date_posted"] is None
    listing["jobs"][0]["title"] = "Staff Platform Engineer (m/f/d)"
    run(service, source)
    assert workspace.get_job(job["id"])["title"] == "Staff Platform Engineer (m/f/d)"


def test_a_copy_merged_into_a_greenhouse_job_leaves_the_board_writing_it(collection, monkeypatch):
    workspace, service = collection
    copy = workspace.ingest_job(
        {
            "url": "https://www.linkedin.com/jobs/view/1",
            "title": "Platform Engineer",
            "company": "Example",
            "posting": "A synthetic copy of the role on a job site.",
        }
    )
    listing = {"jobs": [greenhouse_post(9101, 9100, "Platform Engineer (m/f/d)", "Berlin")]}
    source = greenhouse_listing(service, monkeypatch, listing)
    run(service, source)
    board = workspace.resolve_jobs({"source_key": "greenhouse:example:9101"})["items"][0]
    workspace.merge_jobs(copy["id"], board["id"], copy["version"], board["version"])
    listing["jobs"][0]["title"] = "Senior Platform Engineer (m/f/d)"
    run(service, source)
    assert workspace.get_job(board["id"])["title"] == "Senior Platform Engineer (m/f/d)"


def test_a_copy_merged_into_a_greenhouse_job_keeps_its_places(collection, monkeypatch):
    workspace, service = collection
    value = {
        "url": "https://www.linkedin.com/jobs/view/4242",
        "title": "Platform Engineer (m/f/d)",
        "company": "Example",
        "location": "Berlin, Germany",
        "posting": "A synthetic copy of the role on a job site.",
        "source_key": "linkedin:4242",
    }
    copy = workspace.ingest_job(value)
    listing = {
        "jobs": [
            greenhouse_post(9101, 9100, "Platform Engineer (m/f/d)", "Berlin, Germany"),
            greenhouse_post(9102, 9100, "Platform Engineer (m/f/d)", "Munich, Germany"),
        ]
    }
    source = greenhouse_listing(service, monkeypatch, listing)
    run(service, source)
    board = workspace.resolve_jobs({"source_key": "greenhouse:example:9101"})["items"][0]
    workspace.merge_jobs(copy["id"], board["id"], copy["version"], board["version"])
    moved = (
        "SELECT count(*) n FROM events, json_each(payload,'$.fields') field "
        "WHERE kind='job_refreshed' AND job_id=? AND field.value='location'"
    )
    before = workspace.db.one(moved, (board["id"],))["n"]
    for _ in range(3):
        # The job site and the board list the role again.
        workspace.ingest_job(value)
        run(service, source)
        assert workspace.get_job(board["id"])["location"] == "Berlin, Germany · Munich, Germany"
    assert workspace.db.one(moved, (board["id"],))["n"] == before


@pytest.mark.parametrize("override_place", [False, True])
def test_omission_uses_the_board_posts_place_after_a_merge(collection, monkeypatch, override_place):
    """A shorter refresh still supplies the place for omission, unless the owner edits it."""
    workspace, service = collection
    places = " · ".join(f"Office {number}, Germany" for number in range(30))
    post = greenhouse_post(91, 9, "Engineer", f"{places} · Munich")
    listing = {"jobs": [post, greenhouse_post(92, 10, "Clerk", "Berlin")]}
    source = greenhouse_listing(service, monkeypatch, listing)
    source = service.update_source(
        source["id"],
        SourcePatch(expected_version=source["version"], filters=Filters(locations=["Munich"])),
    )
    assert run(service, source)["result"]["created"] == 1
    (board,) = workspace.list_jobs()["items"]
    copy = workspace.ingest_job(
        {
            "url": "https://example.org/copy/91",
            "title": "Engineer",
            "location": "Berlin",
            "posting": "A synthetic copy of the role.",
        }
    )
    workspace.merge_jobs(copy["id"], board["id"], copy["version"], board["version"])
    post["location"]["name"] = "Munich"
    assert run(service, source)["result"]["existing"] == 1
    board = workspace.get_job(board["id"])
    assert "Munich" not in board["location"]
    if override_place:
        workspace.update_job(
            board["id"], JobPatch(expected_version=board["version"], location="Berlin")
        )

    listing["jobs"].remove(post)
    task = run(service, source)
    assert task["state"] == "succeeded"
    assert task["result"].get("unlisted", 0) == (0 if override_place else 1)
    assert (observations(workspace, board["id"])["greenhouse:example:91"] is None) == override_place


def test_a_job_merged_from_two_job_sites_takes_the_location_it_is_given(collection):
    workspace, _ = collection
    sites = [
        {
            "url": f"https://jobs.example.{site}/view/7",
            "title": "Platform Engineer",
            "company": "Example",
            "location": city,
            "posting": f"A synthetic copy of the role on a job site in {city}.",
        }
        for site, city in (("org", "Berlin, Germany"), ("net", "Munich, Germany"))
    ]
    first, second = (workspace.ingest_job(value) for value in sites)
    workspace.merge_jobs(second["id"], first["id"], second["version"], first["version"])
    job = workspace.ingest_job({**sites[0], "location": "Hamburg, Germany"})
    assert job["location"] == "Hamburg, Germany"


def test_greenhouse_posts_without_an_internal_job_stay_separate_jobs(collection, monkeypatch):
    workspace, service = collection
    listing = {
        "jobs": [
            greenhouse_post(9201, None, "Open application", "Berlin, Germany"),
            greenhouse_post(9202, None, "Open application", "Munich, Germany"),
        ]
    }
    source = greenhouse_listing(service, monkeypatch, listing)
    assert run(service, source)["result"]["created"] == 2
    assert workspace.list_jobs()["total"] == 2


def test_a_translated_post_of_a_greenhouse_job_keeps_the_text_seen_first(collection, monkeypatch):
    workspace, service = collection
    german = "<p>Entwickle und betreibe die synthetischen Plattformdienste von Example.</p>"
    listing = {
        "jobs": [
            greenhouse_post(9301, 9300, "Platform Engineer (m/f/d)", "Berlin, Germany"),
            greenhouse_post(9302, 9300, "Plattformingenieur (m/w/d)", "Berlin", "de", german),
        ]
    }
    source = greenhouse_listing(service, monkeypatch, listing)
    run(service, source)
    (job,) = workspace.list_jobs()["items"]
    job = workspace.get_job(job["id"])
    assert job["title"] == "Platform Engineer (m/f/d)" and job["posting"] == feeds.html_text(TEXT)
    assert set(observations(workspace, job["id"])) == {
        "greenhouse:example:9301",
        "greenhouse:example:9302",
    }

    # The board's order does not decide which language the job shows.
    listing["jobs"].reverse()
    run(service, source)
    assert workspace.get_job(job["id"])["version"] == job["version"]


def test_jobs_collected_per_post_before_job_keys_are_duplicates_to_merge(collection, monkeypatch):
    workspace, service = collection
    posts = [
        greenhouse_post(9401, 9400, "Platform Engineer (m/f/d)", "Berlin, Germany"),
        greenhouse_post(9402, 9400, "Platform Engineer (m/f/d)", "Munich, Germany"),
    ]
    # Collected before the internal id was read: one job per post.
    listing = {"jobs": [{**post, "internal_job_id": None} for post in posts]}
    source = greenhouse_listing(service, monkeypatch, listing)
    assert run(service, source)["result"]["created"] == 2
    assert workspace.duplicate_jobs({})["total"] == 0

    listing["jobs"] = posts
    task = run(service, source)
    assert task["state"] == "succeeded" and "identity_conflicts" not in task["result"]
    first, second = (
        workspace.resolve_jobs({"source_key": f"greenhouse:example:{post}"})["items"][0]
        for post in (9401, 9402)
    )
    assert first["id"] != second["id"]
    holders = workspace.db.all(
        "SELECT job_id FROM job_identities WHERE identity='greenhouse:example:job:9400'"
    )
    assert holders == [{"job_id": first["id"]}]
    (group,) = workspace.duplicate_jobs({})["items"]
    assert set(group["job_ids"]) == {first["id"], second["id"]}
    assert "requisition_id" in group["signals"] and group["tier"] == "high"

    # Once the owner merges them, the next check keeps one job with both posts.
    workspace.merge_jobs(second["id"], first["id"], second["version"], first["version"])
    assert run(service, source)["state"] == "succeeded"
    assert workspace.list_jobs()["total"] == 1
    assert set(observations(workspace, first["id"])) == {
        "greenhouse:example:9401",
        "greenhouse:example:9402",
    }


def test_lever_listed_number_wins_over_the_hosted_url(collection, monkeypatch):
    """The hosted URL need not end in the posting number."""
    workspace, service = collection
    open_gate(service, "lever")
    source = service.create_source(
        SourceCreate(name="Example", kind="lever", config={"board": "example", "region": "eu"})
    )
    row = {
        "id": "2",
        "text": "Engineer",
        "hostedUrl": "https://jobs.eu.lever.co/example/advert-2",
        "descriptionPlain": TEXT,
    }
    mock_http(monkeypatch, lambda request: httpx.Response(200, json=[row]))
    assert run(service, source)["result"]["created"] == 1
    row["descriptionPlain"] = ""
    assert run(service, source)["state"] == "succeeded"
    assert workspace.list_jobs(signal="no_longer_listed")["total"] == 0


@pytest.mark.parametrize(
    ("before", "kind"),
    [
        ("whole", "new_since"),
        ("known link", "new_since"),
        ("older link", "found"),
        ("first", "first_look"),
        ("failed", "found"),
        ("short", "found"),
        ("filtered", "found"),
        ("another city", "found"),
        ("changed filters", "found"),
        ("empty once", "found"),
    ],
)
def test_an_undated_ad_needs_a_whole_comparable_board(collection, monkeypatch, before, kind):
    """Only absence from the preceding full list says when an ad appeared."""
    workspace, service = collection
    listing = {"jobs": [greenhouse_post(1, 10, "Driver", "Berlin")]}
    source = greenhouse_listing(service, monkeypatch, listing)
    source = service.update_source(
        source["id"],
        SourcePatch(expected_version=source["version"], filters=Filters(locations=["Berlin"])),
    )
    if before in ("filtered", "another city", "changed filters"):
        listing["jobs"].append(
            greenhouse_post(3 if before == "another city" else 2, 20, "Clerk", "Kiel")
        )
    if before == "short":
        listing["meta"] = {"total": 9}
    if before == "empty once":
        listing["jobs"].clear()
    if before == "older link":
        workspace.ingest_job({"url": "https://example.org/careers/?gh_jid=2", "title": "Clerk"})
    if before != "first":
        previous = run(service, source)
        assert previous["state"] == "succeeded"
        if before == "failed":
            service.queue_collection(source["id"])
            task = service.claim_task("test", kind="collect")
            service.db.execute("UPDATE tasks SET state='failed' WHERE id=?", (task["id"],))
        if before == "changed filters":
            source = service.update_source(
                source["id"],
                SourcePatch(
                    expected_version=source["version"],
                    filters=Filters(locations=["Berlin", "Kiel"]),
                ),
            )
    city = "Kiel" if before == "changed filters" else "Berlin"
    post = greenhouse_post(2, 20, "Clerk", city, text="Keep the books of the harbor in Kiel.")
    del post["first_published"]
    if before == "known link":
        workspace.ingest_job({"url": post["absolute_url"], "title": "Clerk"})
    listing.clear()
    listing["jobs"] = [post]
    assert run(service, source)["state"] == "succeeded"
    (job,) = workspace.list_jobs(q="Clerk")["items"]
    age = job["ad_age"]
    assert age["kind"] == kind
    assert age["at"] == (
        previous["result"]["started_at"] if kind == "new_since" else job["created_at"]
    )
    assert workspace.get_job(job["id"])["ad_age"] == age


def test_a_boards_dates_and_returns_outlive_its_runs(collection, monkeypatch, tmp_path):
    """A date renewal and a return each keep the earlier evidence, even after restore."""
    from chai.store.retention import prune

    workspace, service = collection
    post = greenhouse_post(1, 10, "Clerk", "Berlin")
    listing = {"jobs": [post]}
    source = greenhouse_listing(service, monkeypatch, listing)
    run(service, source)
    (job,) = workspace.list_jobs()["items"]
    listing["jobs"] = [greenhouse_post(2, 20, "Nurse", "Kiel")]
    assert run(service, source)["result"]["unlisted"] == 1
    gone = workspace.get_job(job["id"])["postings"][0]["unlisted_at"]
    post["first_published"] = "2026-11-25"
    listing["jobs"].append(post)
    run(service, source)
    back = workspace.get_job(job["id"])["postings"][0]["last_seen_at"]
    run(service, source)
    service.db.execute("UPDATE collection_runs SET created_at='2020-01-01'")
    assert prune(service.db, keep=0)["runs"] == 4
    backup = tmp_path / "jobs.sqlite"
    service.db.backup(backup)
    restore_database(workspace, backup)
    age = workspace.get_job(job["id"])["ad_age"]
    assert age["kind"] == "posted" and age["at"] == "2026-10-26T13:09:55Z"
    assert age["renewed_at"] == "2026-11-25"
    row = service.db.one("SELECT payload FROM postings WHERE job_id=?", (job["id"],))
    assert json.loads(row["payload"])["history"]["returns"] == [[gone, back]]


def test_a_known_ad_can_gain_a_date_after_chai_found_it(collection, monkeypatch):
    """A date later than a sighting is a renewal, even without the original day."""
    workspace, service = collection
    post = greenhouse_post(1, 10, "Clerk", "Berlin")
    del post["first_published"]
    source = greenhouse_listing(service, monkeypatch, {"jobs": [post]})
    run(service, source)
    first = "2026-03-01T10:00:00.000000+00:00"
    service.db.execute("UPDATE postings SET first_seen_at=?", (first,))
    service.db.execute("UPDATE jobs SET created_at=?", (first,))
    post["first_published"] = "2026-04-04"
    run(service, source)
    (job,) = workspace.list_jobs()["items"]
    assert job["ad_age"]["at"] == first
    assert job["ad_age"]["renewed_at"] == "2026-04-04"


def test_an_unchanged_board_is_the_most_recent_whole_look(collection, monkeypatch):
    """A 304 confirms the same list at a later time."""
    workspace, service = collection
    board = {"jobs": greenhouse_jobs(1), "etag": '"1"'}
    greenhouse_board(monkeypatch, board)
    source = greenhouse_source(service)
    run(service, source)
    previous = run(service, source)["result"]
    assert previous["unchanged"]
    post = greenhouse_post(8801, 8800, "Caterer", "Berlin")
    del post["first_published"]
    board.update(jobs={"jobs": [post]}, etag='"2"')
    run(service, source)
    (job,) = workspace.list_jobs(q="Caterer")["items"]
    assert job["ad_age"]["kind"] == "new_since"
    assert job["ad_age"]["at"] == previous["started_at"]


@pytest.mark.parametrize("by", ["address", "key"])
def test_a_pasted_ad_is_listed_again_once_its_source_is_gone(collection, monkeypatch, by):
    """No check of the board can say so any more."""
    workspace, service = collection
    post = greenhouse_post(1, 10, "Driver", "Berlin")
    listing = {"jobs": [post]}
    source = greenhouse_listing(service, monkeypatch, listing)
    run(service, source)
    listing["jobs"] = [greenhouse_post(2, 20, "Clerk", "Kiel")]
    run(service, source)
    paste = {"url": "https://boards.greenhouse.io/example/jobs/1", "title": "Driver"}
    if by == "key":
        paste = {"source_key": "greenhouse:example:1", "url": post["absolute_url"]}
    assert workspace.list_jobs(signal="no_longer_listed")["total"] == 1
    service.delete_source(source["id"])
    assert not workspace.ingest_job(paste)["signals"]["no_longer_listed"]


@pytest.mark.parametrize("trouble", ["unavailable", "waiting", "failed for good", "short"])
def test_the_first_look_lasts_until_a_board_was_read(collection, monkeypatch, trouble):
    """Neither a failed try, a wait nor a part of the board ends it."""
    workspace, service = collection
    post = greenhouse_post(1, 10, "Driver", "Berlin")
    del post["first_published"]
    source = greenhouse_listing(service, monkeypatch, {"jobs": [post]})
    fetch = tasks.fetch_postings

    def fail(source):
        """Refuse the first try, or read a part of the board."""
        if trouble == "short":
            source["candidate_capped"] = True
            return []
        if trouble == "waiting":
            raise ProviderDeferred("greenhouse", "provider_interval", now())
        raise DomainError(422 if "good" in trouble else 503, "listing_error", "Try again.")

    monkeypatch.setattr(tasks, "fetch_postings", fail)
    first = run(service, source)
    monkeypatch.setattr(tasks, "fetch_postings", fetch)
    if first["state"] == "queued":
        service.db.execute("UPDATE tasks SET next_run_at=?", (now(),))
        service.run_task(service.claim_task("test", kind="collect"), "test")
    else:
        run(service, source)
    (job,) = workspace.list_jobs()["items"]
    assert job["ad_age"]["kind"] == "first_look"
    assert "undated" in job["ad_age"]


@pytest.mark.parametrize("look", ["first", "another city", "saved before"])
def test_an_undated_ad_of_a_board_stands_behind_a_recent_one(collection, monkeypatch, look):
    """The list and queue still include it, unless its place was given long ago."""
    from chai.jobs.groups import waiting_jobs

    workspace, service = collection
    post = greenhouse_post(1, 10, "Driver", "Berlin")
    del post["first_published"]
    source = greenhouse_listing(service, monkeypatch, {"jobs": [post]})
    if look == "another city":
        source = service.update_source(
            source["id"],
            SourcePatch(expected_version=source["version"], filters=Filters(locations=["Kiel"])),
        )
        run(service, source)
        source = service.update_source(
            source["id"],
            SourcePatch(expected_version=source["version"], filters=Filters(locations=["Berlin"])),
        )
    today = datetime.now(UTC).date()
    workspace.ingest_job(
        {
            "title": "Baker",
            "posting": "Make bread.",
            "metadata": {"date_posted": (today - timedelta(days=1)).isoformat()},
        }
    )
    run(service, source)
    if look == "saved before":
        service.db.execute("UPDATE postings SET payload=json_remove(payload,'$.history')")
        run(service, source)
    titles = ["Driver", "Baker"] if look == "saved before" else ["Baker", "Driver"]
    assert [job["title"] for job in workspace.list_jobs()["items"]] == titles
    with workspace.db.connect() as conn:
        assert [row["title"] for row in waiting_jobs(conn, today.isoformat())] == titles


@pytest.mark.parametrize(
    "kind", ["oracle", "workday", "smartrecruiters", "joincom", "bamboohr", "greenhouse"]
)
def test_a_detail_naming_only_the_first_office_keeps_the_nearby_second(
    collection, monkeypatch, kind
):
    """The same nearby office qualifies the listing preview and the collected ad."""
    workspace, service = collection
    open_gate(service, kind)
    primary = "New York, NY, United States"
    secondary = "Plano, TX, United States"
    both = f"{primary} · {secondary}"
    board = "example"
    if kind == "oracle":
        board = "example.fa.oraclecloud.com/CX"
        answers = [
            ("recruitingCESites/CX", {"SiteNumber": "CX", "SiteName": "Careers"}),
            ("Details?", {"items": [{"PrimaryLocation": primary, "ExternalDescriptionStr": TEXT}]}),
            ("JobRequisitions?", oracle_listing([oracle_row(1, secondary)], 1)),
        ]
    elif kind == "workday":
        board = "example.wd5.myworkdayjobs.com/Careers"
        row = {"title": "Engineer", "externalPath": "/job/1", "locationsText": both}
        answers = [
            ("/jobs", {"jobPostings": [row], "total": 1}),
            ("/job/1", {"jobPostingInfo": {"location": primary, "jobDescription": TEXT}}),
        ]
    elif kind == "smartrecruiters":
        row = smartrecruiters_row(1, fullLocation=both)
        answers = [
            ("postings?", {"totalFound": 1, "content": [row]}),
            (
                "postings/",
                {
                    "location": {"fullLocation": primary},
                    "jobAd": {"sections": {"jobDescription": {"text": TEXT}}},
                },
            ),
        ]
    elif kind == "joincom":
        row = join_job(1) | {"city": {"cityName": both}}
        answers = [
            ("-engineer", join_page({"job": {"description": TEXT, "city": {"cityName": primary}}})),
            ("", join_page({"jobs": {"items": [row]}})),
        ]
    elif kind == "bamboohr":
        row = {"id": "1", "jobOpeningName": "Engineer", "location": {"city": both}}
        opening = {"description": TEXT, "location": {"city": primary}}
        answers = [
            ("/careers/list", {"result": [row]}),
            ("/careers/1/detail", {"result": {"jobOpening": opening}}),
        ]
    else:
        row = {
            "id": 1,
            "title": "Engineer",
            "location": {"name": both},
            "absolute_url": "https://example.test/1",
        }
        answers = [
            ("jobs?", {"jobs": [row]}),
            ("/offices", {"offices": []}),
            ("/jobs/1", {"content": TEXT, "location": {"name": primary}}),
        ]

    def send(request):
        """Serve the listing and the shorter office list on the ad."""
        for fragment, payload in answers:
            if fragment in str(request.url):
                if isinstance(payload, bytes):
                    return httpx.Response(200, content=payload)
                return httpx.Response(200, json=payload)
        raise AssertionError(request.url)

    mock_http(monkeypatch, send)
    settings = {
        "kind": kind,
        "config": {"board": board},
        "filters": {"circles": [{"id": 4719457, "km": 30}]},
    }
    preview = service.preview_source(SourceTest(**settings, details=False))
    assert preview["place_matches"][0]["match"] == "near"
    source = service.create_source(SourceCreate(name="Example", **settings))
    task = run(service, source)
    assert task["state"] == "succeeded", task
    assert task["result"]["created"] == 1
    assert workspace.list_jobs()["items"][0]["location"] == both
