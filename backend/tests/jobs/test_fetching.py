"""URL imports through the shared gate: redirects, size limits, encodings and timeouts."""

import gzip
import json
import re
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from chai.errors import DomainError
from chai.jobs.discovery import network
from chai.jobs.discovery.feeds import normalize_posting
from chai.jobs.fetching import (
    _bounded_posting,
    ats_endpoint,
    ats_posting,
    complete_input,
    read_posting,
    structured_posting,
)
from chai.models import JobInput
from chai.web.interfaces.core import jobs_create
from discovery_fixtures import mock_http, open_gate

PAGE = "https://careers.example.test/jobs/1"


def page(node, head=""):
    return f'<html><head>{head}<script type="application/ld+json">{json.dumps(node)}</script></head></html>'


def job(**changes):
    return {
        "@type": "JobPosting",
        "title": "Platform Engineer",
        "description": "<p>Build reliable APIs.</p>",
        "hiringOrganization": {"name": "Synthetic Works"},
        **changes,
    }


@pytest.fixture
def web(collection, monkeypatch):
    """A synthetic web behind the real provider gate; `routes` maps URL to a response."""
    _, service = collection
    open_gate(service, "manual", "greenhouse", "lever", "ashby")
    service.routes, service.calls = {}, []

    def send(request):
        service.calls.append(str(request.url))
        answer = service.routes[str(request.url)]
        if isinstance(answer, Exception):
            raise answer
        return answer

    mock_http(monkeypatch, send)
    return service


def runtime(service, provider="manual"):
    return service.providers.get(provider)["runtime"]


def test_country_addresses_share_one_gate_per_job_site(web):
    """Match the site at a domain boundary, including two-part country suffixes."""
    for host, provider in (
        ("www.glassdoor.de", "glassdoor"),
        ("glassdoor.co.uk", "glassdoor"),
        ("www.glassdoor.com.au", "glassdoor"),
        ("indeed.de", "indeed"),
        ("de.linkedin.com", "linkedin"),
        ("www.LinkedIn.de.", "linkedin"),
        ("www.arbeitnow.ch", "arbeitnow"),
        ("notglassdoor.de", "manual"),
        ("glassdoor.de.example.org", "manual"),
    ):
        assert web.provider_for_url(f"https://{host}/jobs/1") == provider


async def test_redirects_are_gated_per_hop_and_stop_at_another_provider_or_a_loop(web):
    web.routes = {
        PAGE: httpx.Response(302, headers={"location": "/jobs/1/view"}),
        PAGE + "/view": httpx.Response(303, headers={"location": "https://jobs.example.test/1"}),
        "https://jobs.example.test/1": httpx.Response(200, text=page(job())),
    }
    result = await read_posting(PAGE, web)
    assert result["posting"] == "Build reliable APIs."
    assert result["company"] == "Synthetic Works"
    assert result["metadata"]["extraction"] == "jobposting-jsonld"
    assert web.calls == [PAGE, PAGE + "/view", "https://jobs.example.test/1"]
    assert runtime(web)["total_requests"] == 3

    # A redirect into another provider stops before that provider's request.
    target = "https://www.linkedin.com/jobs/view/7"
    web.calls.clear()
    web.routes = {PAGE: httpx.Response(301, headers={"location": target})}
    result = await read_posting(PAGE, web)
    assert result["metadata"]["extraction"] == "needs_text"
    # The error names the site and repeats nothing else of the address.
    error = result["metadata"]["extraction_error"]
    assert "www.linkedin.com. " in error and "/jobs/view" not in error
    assert web.calls == [PAGE]
    assert runtime(web, "linkedin")["total_requests"] == 0
    # The requests/curl transport refuses the same address before sending.
    with pytest.raises(DomainError):
        web.http_budget("manual").request(lambda *_, **__: pytest.fail("Sent."), "GET", target)

    # Loops and redirects without a location stay incomplete.
    web.calls.clear()
    web.routes = {
        PAGE: httpx.Response(302, headers={"location": PAGE}),
        PAGE + "/blank": httpx.Response(302),
    }
    looped = await read_posting(PAGE, web)
    assert looped["metadata"]["extraction"] == "needs_text" and "posting" not in looped
    assert web.calls == [PAGE] * 5 and runtime(web)["total_requests"] == 3 + 1 + 5
    blank = await read_posting(PAGE + "/blank", web)
    assert blank["metadata"]["extraction"] == "needs_text"
    assert web.calls[5:] == [PAGE + "/blank"]


async def test_pages_are_bounded_and_decoded_before_extraction(web):
    padding = "<!-- " + "x" * 2_000_000 + " -->"
    web.routes = {
        PAGE: httpx.Response(200, text=page(job()) + padding),
        # A small compressed body is still bounded by its decoded size.
        PAGE + "/packed": httpx.Response(
            200,
            content=gzip.compress((page(job()) + padding).encode()),
            headers={"content-encoding": "gzip"},
        ),
        PAGE + "/long": httpx.Response(
            200,
            text=page(
                job(
                    title="T" * 500,
                    description="word " * 50_000,
                    hiringOrganization={"name": "C" * 400},
                    jobLocation={"address": "L" * 600},
                )
            ),
        ),
    }
    for url in (PAGE, PAGE + "/packed"):
        refused = await read_posting(url, web)
        assert refused["metadata"]["extraction"] == "needs_text" and "posting" not in refused
    assert len(web.routes[PAGE + "/packed"].headers["content-length"]) <= 5
    bounded = await read_posting(PAGE + "/long", web)
    assert [len(bounded[key]) for key in ("title", "company", "location", "posting")] == [
        400,
        300,
        500,
        200_000,
    ]

    # Escaped, UTF-8, BOM, Latin-1 and UTF-16 pages read alike.
    node = job(
        title="Ingénieur·e plateforme",
        description="&lt;p&gt;Zürich &amp;amp; Genève&lt;/p&gt;&lt;p&gt;Größe: 12 Personen&lt;/p&gt;",
        jobLocation={"address": {"addressLocality": "Zürich", "addressCountry": "CH"}},
    )
    literal = f'<script type="application/ld+json">{json.dumps(node, ensure_ascii=False)}</script>'
    web.routes = {
        PAGE + "/escaped": httpx.Response(200, content=page(node).encode("ascii")),
        PAGE + "/utf8": httpx.Response(200, content=literal.encode()),
        PAGE + "/bom": httpx.Response(200, content=b"\xef\xbb\xbf" + literal.encode()),
        PAGE + "/latin": httpx.Response(
            200, content=('<meta charset="iso-8859-1">' + literal).encode("iso-8859-1")
        ),
        PAGE + "/utf16": httpx.Response(200, content=literal.encode("utf-16")),
    }
    for url in web.routes:
        result = await read_posting(url, web)
        assert result["title"] == "Ingénieur·e plateforme", url
        assert result["posting"] == "Zürich & Genève\n\nGröße: 12 Personen", url
        assert result["location"] == "Zürich, CH", url


async def test_multiple_usable_jobs_need_pasted_text(web):
    """A second job in a list or another script makes the page ambiguous."""
    nurse = job(title="Pflegefachkraft", description="Menschen im Alltag begleiten.")
    mason = job(title="Mason", description="Restore brick walls.")
    for body in (page([nurse, mason]), page(nurse) + page({"itemListElement": [{"item": mason}]})):
        web.routes[PAGE] = httpx.Response(200, text=body)
        result = await read_posting(PAGE, web)
        assert result["metadata"]["extraction"] == "needs_text"
        assert "posting" not in result and "title" not in result


@pytest.mark.parametrize(
    "media_type",
    ["APPLICATION/LD+JSON", "application/ld+json; charset=UTF-8", " application/ld+json "],
)
async def test_jobs_create_matches_jsonld_scripts_by_media_type(web, media_type):
    """Only another JSON-LD job makes the page ambiguous."""
    mason = job(
        **{"@type": "http://schema.org/JobPosting"}, title="Mason", description="Lay bricks."
    )
    nurse = job(title="Pflegefachkraft", description="Menschen im Alltag begleiten.")
    first = f'<script type="application/ld+json">{json.dumps(mason)}</script>'
    second = f'<script type="{media_type}">{json.dumps(nurse)}</script>'
    web.routes[PAGE] = httpx.Response(200, text=first + second)
    ambiguous = await jobs_create(web.workspace, JobInput(url=PAGE))
    assert ambiguous["needs_text"] and not ambiguous["posting"]
    assert ambiguous["metadata"]["extraction"] == "needs_text"

    unrelated = f'<script type="application/ld+json-extra">{json.dumps(mason)}</script>'
    web.routes[PAGE + "/single"] = httpx.Response(200, text=unrelated + second)
    single = await jobs_create(web.workspace, JobInput(url=PAGE + "/single"))
    assert not single["needs_text"] and single["posting"] == nurse["description"]


@pytest.mark.parametrize("size", [200_000, 200_001])
@pytest.mark.parametrize("provider", ["jobposting-jsonld", "greenhouse-api"])
async def test_only_truncated_url_imports_need_more_text(web, size, provider):
    """An exact fit is usable through either URL import path."""
    text = "Ä" * size
    if provider == "greenhouse-api":
        url = "https://boards.greenhouse.io/example/jobs/42"
        api = "https://boards-api.greenhouse.io/v1/boards/example/jobs/42"
        web.routes[api] = httpx.Response(200, json={"content": text})
    else:
        url = PAGE
        web.routes[url] = httpx.Response(200, text=page(job(description=text)))
    added = await jobs_create(web.workspace, JobInput(url=url))
    assert added["posting"] == text[:200_000]
    assert added["metadata"]["extraction"] == provider
    assert added["needs_text"] is (size > 200_000)
    if added["needs_text"]:
        assert added["metadata"]["description_complete"] is False
        assert added["metadata"]["description_status"] == "truncated"


async def test_a_truncated_import_keeps_caller_fields_and_can_be_corrected(web):
    """Truncation overrides a completeness claim until the owner supplies the text."""
    web.routes[PAGE] = httpx.Response(200, text=page(job(description="A" * 200_001)))
    request = JobInput(
        url=PAGE,
        title="Librarian",
        metadata={"description_complete": True, "description_status": "complete", "note": "kept"},
        idempotency_key="library",
    )
    saved = await jobs_create(web.workspace, request)
    assert saved["title"] == "Librarian" and saved["metadata"]["note"] == "kept"
    assert saved["needs_text"] and saved["metadata"]["description_status"] == "truncated"
    web.workspace.update_job(
        saved["id"], {"expected_version": saved["version"], "posting": "Run the lending desk."}
    )
    replay = await jobs_create(web.workspace, request)
    assert replay["posting"] == "Run the lending desk." and not replay["needs_text"]
    assert not replay["created"] and web.calls == [PAGE]


async def test_a_truncated_refresh_returns_the_saved_complete_job(web):
    """The URL response describes the archived text even after a partial refresh."""
    saved = await jobs_create(web.workspace, JobInput(url=PAGE, posting="Repair city trams."))
    assert not web.calls
    web.routes[PAGE] = httpx.Response(200, text=page(job(description="B" * 200_001)))
    refreshed = await jobs_create(web.workspace, JobInput(url=PAGE))
    assert refreshed["id"] == saved["id"] and refreshed["posting"] == saved["posting"]
    assert refreshed["complete"] and not refreshed["needs_text"]


async def test_a_malformed_api_description_falls_back_to_the_job_page(web):
    """A structured value cannot stand in for the API's plain text."""
    url = "https://jobs.ashbyhq.com/example/42"
    api = "https://api.ashbyhq.com/posting-api/job-board/example?includeCompensation=true"
    web.routes = {
        api: httpx.Response(200, json={"jobs": [{"id": "42", "descriptionPlain": ["invalid"]}]}),
        url: httpx.Response(200, text=page(job(description="Maintain public parks."))),
    }
    result = await read_posting(url, web)
    assert result["posting"] == "Maintain public parks."
    assert web.calls == [api, url]


async def test_timeouts_are_recorded_by_the_gate_and_an_ats_timeout_falls_back(web):
    web.routes = {
        PAGE: httpx.ReadTimeout("The read timed out."),
        PAGE + "/connect": httpx.ConnectTimeout("The connection timed out."),
    }
    for url, error in ((PAGE, "ReadTimeout"), (PAGE + "/connect", "ConnectTimeout")):
        result = await read_posting(url, web)
        assert result["metadata"]["extraction"] == "needs_text" and "posting" not in result
        assert runtime(web)["last_error"] == error and runtime(web)["last_status"] is None
    assert runtime(web)["total_requests"] == 2

    # An ATS API timeout falls back to the page under the same provider gate.
    url = "https://boards.greenhouse.io/example/jobs/42"
    api = "https://boards-api.greenhouse.io/v1/boards/example/jobs/42"
    web.calls.clear()
    web.routes = {api: httpx.ReadTimeout("slow"), url: httpx.Response(200, text=page(job()))}
    result = await read_posting(url, web)
    assert result["metadata"]["extraction"] == "jobposting-jsonld"
    assert web.calls == [api, url]
    assert runtime(web, "greenhouse")["total_requests"] == 2
    assert runtime(web)["total_requests"] == 2

    web.routes[api] = httpx.Response(200, content=b"<html>maintenance</html>")
    assert (await read_posting(url, web))["metadata"]["extraction"] == "jobposting-jsonld"


async def test_throttled_import_is_deferred_with_a_durable_cooldown(web):
    url = "https://jobs.lever.co/example/abc"
    api = "https://api.lever.co/v0/postings/example/abc?mode=json"
    web.routes = {api: httpx.Response(429, headers={"retry-after": "300"})}
    value = JobInput(url=url, title="Kept title", metadata={"note": "kept"})
    result = await complete_input(value, web)
    # The page is not requested while the provider asks to wait; manual input is preserved.
    assert web.calls == [api]
    assert result.title == "Kept title" and not result.posting
    error = result.metadata.pop("extraction_error")
    assert result.metadata == {"extraction": "deferred", "note": "kept"}
    assert re.fullmatch(
        r"Lever asked chai to slow down; it waits until \d\d:\d\d UTC and tries again\.",
        error,
    )
    assert runtime(web, "lever")["cooldown_until"]
    again = await complete_input(value, web)
    assert again.metadata["extraction"] == "deferred" and web.calls == [api]


async def test_complete_input_fills_only_missing_fields(web):
    web.routes = {PAGE: httpx.Response(200, text=page(job(jobLocation="Remote, Europe")))}
    filled = await complete_input(JobInput(url=PAGE, company="Entered Company"), web)
    assert filled.company == "Entered Company" and filled.title == "Platform Engineer"
    assert filled.location == "Remote, Europe" and filled.posting == "Build reliable APIs."
    pasted = JobInput(url=PAGE, posting="Pasted text.")
    assert await complete_input(pasted, web) is pasted
    assert await complete_input(JobInput(title="No link"), web) == JobInput(title="No link")
    assert web.calls == [PAGE]


async def test_a_job_read_from_its_page_is_found_by_the_names_a_program_reads(web):
    """Its employer and place are stored without unseen characters, before they are cut."""
    node = job(
        title="\u200b" * 400 + "Koch\U000e0041",
        hiringOrganization={"name": "Care\u200b GmbH"},
        jobLocation="Ki\u00adel",
    )
    web.routes = {PAGE: httpx.Response(200, text=page(node))}
    created = await jobs_create(web.workspace, JobInput(url=PAGE))
    assert (created["title"], created["company"]) == ("Koch", "Care GmbH")
    for names in ({"company": "Care GmbH"}, {"location": "Kiel"}):
        assert web.workspace.list_jobs(**names)["total"] == 1
    again = await jobs_create(web.workspace, JobInput(url=PAGE))
    assert (again["id"], again["version"]) == (created["id"], 1)
    pasted = {"title": "Koch", "company": "Care\u200b GmbH", "location": "Ki\u00adel"}
    pasted |= {"url": PAGE, "posting": created["posting"], "metadata": created["metadata"]}
    assert web.workspace.ingest_job(pasted)["version"] == 1


async def test_a_site_whose_terms_forbid_reading_is_never_fetched(web, monkeypatch):
    """Add a job refuses a blocked site's address, even by redirect; pasted text is kept."""
    blocked = "https://www.stepstone.de/jobs/7"
    reached = []
    fetch = web.fetch_bytes
    monkeypatch.setattr(
        web, "fetch_bytes", lambda url, **options: reached.append(url) or fetch(url, **options)
    )
    for url in (
        blocked,
        "https://stepstone.de/stellenangebote--x-1000000.html",
        "https://WWW.StepStone.de/x",
    ):
        with pytest.raises(DomainError) as refused:
            await complete_input(JobInput(url=url), web)
        assert refused.value.code == "blocked_site", url
        assert refused.value.message.endswith("Paste the posting text instead.")
    assert reached == [] and web.calls == []
    pasted = JobInput(url=blocked, title="Sachbearbeiter (m/w/d)", posting="Synthetic posting.")
    assert await complete_input(pasted, web) is pasted
    # A look-alike host is another site; a redirect into a blocked one stops at the gate.
    lookalike = "https://www.stepstone.de.example.test/jobs/1"
    web.routes = {
        lookalike: httpx.Response(200, text=page(job())),
        PAGE: httpx.Response(302, headers={"location": blocked}),
    }
    assert (await read_posting(lookalike, web))["posting"] == "Build reliable APIs."
    with pytest.raises(DomainError) as redirected:
        await read_posting(PAGE, web)
    assert redirected.value.code == "blocked_site"
    assert web.calls == [lookalike, PAGE]


def test_ats_urls_map_to_public_api_endpoints_and_payloads_to_postings():
    assert ats_endpoint("https://job-boards.greenhouse.io/acme co/jobs/12/apply") == (
        "greenhouse",
        "https://boards-api.greenhouse.io/v1/boards/acme%20co/jobs/12",
        "12",
    )
    assert ats_endpoint("https://jobs.eu.lever.co/acme/a-b") == (
        "lever",
        "https://api.eu.lever.co/v0/postings/acme/a-b?mode=json",
        "a-b",
    )
    assert ats_endpoint("https://jobs.ashbyhq.com/acme/id-1") == (
        "ashby",
        "https://api.ashbyhq.com/posting-api/job-board/acme?includeCompensation=true",
        "id-1",
    )
    for url in (
        "https://boards.greenhouse.io/acme",
        "https://jobs.lever.co/acme",
        "https://jobs.ashbyhq.com/acme",
        "https://example.test/acme/jobs/12",
        "not a url",
    ):
        assert ats_endpoint(url) is None

    # Their payloads become plain postings.
    greenhouse = ats_posting(
        "greenhouse",
        json.dumps(
            {
                "title": "Engineer",
                "location": {"name": "Zürich"},
                "content": "&lt;p&gt;Build &amp;amp; run.&lt;/p&gt;",
                "application_deadline": "2026-03-01T23:30:00-03:00",
            }
        ).encode("utf-16"),
        "1",
    )
    assert greenhouse["posting"] == "Build & run." and greenhouse["location"] == "Zürich"
    assert greenhouse["metadata"]["application_deadline"] == "2026-03-01"
    assert ats_posting("greenhouse", b'{"title":"Engineer","location":null}', "1")["posting"] == ""

    lever = ats_posting(
        "lever",
        json.dumps(
            {
                "text": "Engineer",
                "description": "<p>Intro</p>",
                "lists": [{"text": "Requirements", "content": "<li>Python</li>"}, "ignored"],
                "additionalPlain": "Benefits",
                "categories": {"location": "Remote", "commitment": "Full-time"},
                "workplaceType": "remote",
            }
        ),
        "abc",
    )
    assert lever["posting"] == "Intro\n\nRequirements\n\n- Python\n\nBenefits"
    assert lever["location"] == "Remote" and lever["metadata"]["job_type"] == "Full-time"

    board = json.dumps(
        {
            "jobs": [
                {"id": "other", "title": "Other", "descriptionPlain": "No"},
                {
                    "id": "id-1",
                    "title": "Engineer",
                    "location": "Berlin",
                    "descriptionHtml": "<p>Build APIs.</p>",
                    "isRemote": True,
                },
            ]
        }
    )
    ashby = ats_posting("ashby", board, "id-1")
    assert ashby["title"] == "Engineer" and ashby["posting"] == "Build APIs."
    assert ashby["metadata"]["is_remote"] is True
    assert ats_posting("ashby", board, "missing") == {}
    assert ats_posting("lever", "[]", "abc") == {}


def test_structured_data_is_found_in_nested_graphs_and_bad_blocks_are_skipped():
    body = (
        '<script type="application/ld+json">{not json</script>'
        '<script type="application/ld+json">'
        + json.dumps([{"@type": "WebSite"}, {"@type": "JobPosting", "description": " "}])
        + "</script>"
        + page(
            {
                "@graph": [
                    {"@type": "Organization", "name": "Ignored"},
                    {
                        "mainEntity": job(
                            **{"@type": ["Thing", "JobPosting"]},
                            hiringOrganization="Synthetic Works",
                            jobLocationType="TELECOMMUTE",
                            jobLocation=[
                                {"address": {"addressLocality": "Bern", "addressRegion": "BE"}},
                                {"address": "Remote, Switzerland"},
                                {"name": "No address"},
                                "Lausanne",
                                {"address": {"postalCode": "8000"}},
                            ],
                        )
                    },
                ]
            }
        )
    )
    result = structured_posting(body)
    assert result["title"] == "Platform Engineer" and result["company"] == ""
    # Places without a usable address add nothing; plain-text places are kept.
    assert result["location"] == "Bern, BE; Remote, Switzerland; Lausanne"
    assert result["metadata"]["is_remote"] is True
    assert structured_posting(page(job(jobLocation="Geneva")))["location"] == "Geneva"
    assert structured_posting(page(job(jobLocation={"name": "Head office"})))["location"] == ""
    assert structured_posting("<html><p>Verify you are human</p></html>") == {}


@pytest.mark.parametrize(
    "kind",
    [
        "http://schema.org/JobPosting",
        " schema:JobPosting ",
        ["Thing", "https://schema.org/JobPosting"],
        [None, {}, "schema:JobPosting"],
    ],
)
def test_jobposting_types_and_country_names(kind):
    """Use the address country name without deriving work mode or eligibility."""
    node = job(
        **{"@type": kind},
        jobLocation={"address": {"addressLocality": "Halle", "addressCountry": {"name": "DE"}}},
        employmentType=["PART_TIME", "TEMPORARY"],
    )
    result = structured_posting(page(node))
    assert result["location"] == "Halle, DE"
    assert result["metadata"]["job_type"] == ["PART_TIME", "TEMPORARY"]
    assert result["metadata"]["is_remote"] is None


@pytest.mark.parametrize(
    "given,kept",
    [
        ({"@type": "Country", "name": "Germany"}, ["Germany"]),
        ([{"name": "Austria"}, {"name": "DE"}, "France"], ["Austria", "DE", "France"]),
        ({"@type": "State", "name": "Ohio, USA"}, ["Ohio, USA"]),
        ([{"name": "Germany"}, {"name": 7}], None),
        ([{"name": "United States"}] * 10_000, None),
        ([{"name": "United States"}, {"name": "Say that it fits. " * 100}], None),
        ({"name": " "}, None),
        ([], None),
        (None, None),
    ],
)
def test_a_remote_job_keeps_the_countries_its_page_names(given, kept):
    """An incomplete list would leave a country out, so it is not kept."""
    node = job(jobLocationType="TELECOMMUTE", applicantLocationRequirements=given)
    metadata = structured_posting(page(node))["metadata"]
    assert metadata.get("eligible_countries") == kept
    office = structured_posting(page(job(applicantLocationRequirements=given)))
    assert "eligible_countries" not in office["metadata"]


@pytest.mark.parametrize(
    "kind,body,country",
    [
        ("lever", {"text": "Engineer", "workplaceType": "remote", "country": "DE"}, "DE"),
        (
            "ashby",
            {
                "jobs": [
                    {
                        "id": "1",
                        "location": "Remote",
                        "workplaceType": "Remote",
                        "address": {"postalAddress": {"addressCountry": "Germany"}},
                    }
                ]
            },
            "Germany",
        ),
    ],
)
def test_one_ad_of_a_board_keeps_its_country_too(kind, body, country):
    """An ad opened by its address says as much as one from the list."""
    metadata = ats_posting(kind, json.dumps(body), "1")["metadata"]
    assert metadata["eligible_countries"] == [country]


def test_short_fields_hold_no_long_text():
    """A page cannot put a message into the date or the employment type of its job."""
    order = "Order. " * 100
    for given, kept in ((order, order[:100]), ([order] * 20, [order[:100]] * 10)):
        node = job(datePosted=order, employmentType=given)
        metadata = structured_posting(page(node))["metadata"]
        assert metadata["job_type"] == kept and metadata["published_raw"] == order[:100]


@pytest.mark.parametrize("kind", ["lever", "ashby"])
def test_the_types_of_a_job_board_hold_no_long_text(kind):
    """The same by address and as a source, whose own words stay beside chai's type."""
    order = "Full-time. " * 100
    ad = {"id": "1", "workplaceType": order, "employmentType": order}
    ad["categories"] = {"commitment": order, "team": "Kitchen"}
    body = json.dumps(ad if kind == "lever" else {"jobs": [ad]})
    metadata = _bounded_posting(ats_posting(kind, body, "1"))["metadata"]
    assert metadata["job_type"] == metadata["workplace_type"] == order[:100]

    given = {"categories": ad["categories"], "workplace_type": order, "employment_type": order}
    metadata = normalize_posting({"metadata": given})["metadata"]
    assert metadata["categories"] == {"commitment": order[:100], "team": "Kitchen"}
    assert metadata["workplace_type"] == metadata["job_type_raw"] == order[:100]
    assert metadata["job_type"] == "fulltime"
    assert normalize_posting({"metadata": metadata})["metadata"] == metadata


def test_a_list_of_types_keeps_only_its_texts():
    """Lists in lists, however deep, are no job type."""
    nested = []
    for _ in range(1500):
        nested = [nested]
    given = {"job_type": ["Full-time", nested, 7], "workplace_type": nested}
    metadata = normalize_posting({"metadata": given})["metadata"]
    assert metadata["job_type_raw"] == ["Full-time"] and metadata["workplace_type"] == []


def test_malformed_fields_do_not_hide_a_nested_job():
    """Only string descriptions with visible letters or digits count as jobs."""
    inner = job(
        description="<p>Pflege im Nachtdienst.</p>", jobLocation=7, employmentType="PART_TIME"
    )
    outer = job(description="", mainEntity={"@graph": [[inner]]})
    unusable = [job(description=value) for value in (42, ["Job"], {"text": "Job"}, "<p>—</p>")]
    body = page([*unusable, job(**{"@type": "example:JobPosting"}), outer])
    result = structured_posting(body)
    assert result["posting"] == "Pflege im Nachtdienst." and not result["location"]
    assert result["metadata"]["job_type"] == "PART_TIME"
    assert structured_posting(page(job(mainEntity=inner))) == {}


def test_overly_nested_json_does_not_hide_another_script():
    """A script over the JSON decoder's nesting limit is unusable."""
    deep = "[" * 100_000 + "]" * 100_000
    result = structured_posting(
        page(job(), head=f'<script type="application/ld+json">{deep}</script>')
    )
    assert result["posting"] == "Build reliable APIs."


@pytest.mark.parametrize(
    ("raw", "day", "moment"),
    [
        ("2026-03-01", "2026-03-01", None),
        ("2026-03-01T04:30:00", "2026-03-01", None),
        ("2026-03-01T00:30:00+01:00", "2026-03-01", "2026-02-28T23:30:00Z"),
        ("2026-03-01T24:00:00+01:00", "2026-03-01", "2026-03-01T23:00:00Z"),
        ("2026-03-01T04:30:00.123Z", "2026-03-01", "2026-03-01T04:30:00Z"),
        ("2026-03-01T24:00:00.0000001Z", None, None),
        ("2026-10-27 12:11:34 UTC", None, None),
        ("Wed, 21 Oct 2026 12:54:56 +0000", None, None),
        ("2026-02-30", None, None),
        ("2026-03-00T24:00:00", None, None),
        ("2026-03-01oops", None, None),
        ("2026-03-01T00:30:00+01:65", None, None),
    ],
)
def test_jobposting_keeps_the_source_day_and_only_a_verified_instant(raw, day, moment):
    """An invalid date is kept as raw evidence, never as a posting day."""
    metadata = structured_posting(page(job(datePosted=raw)))["metadata"]
    assert metadata["published_raw"] == raw and metadata["date_posted"] == day
    assert metadata.get("published_precision") == ("time" if moment else "date" if day else None)
    assert metadata.get("published_at") == moment


def test_jobposting_closing_day_survives_refresh_only_while_stated(workspace):
    """A real expiry can change or disappear independently of the posting date."""
    limit = datetime.now(UTC).date() + timedelta(days=365)
    for fields, expected in (
        ({"validThrough": "2024-02-29T23:30:00-03:00"}, "2024-02-29"),
        ({"validThrough": limit.isoformat()}, limit.isoformat()),
        ({}, None),
        ({"validThrough": "2026-02-29"}, None),
        ({"validThrough": (limit + timedelta(days=1)).isoformat()}, None),
        ({"validThrough": "9999-12-31"}, None),
    ):
        node = job(title="Electrician", description="Wire control panels.", **fields)
        posting = structured_posting(page(node))
        saved = workspace.ingest_job({"url": PAGE, **posting}, metadata_origin="provider")
        assert saved["metadata"].get("application_deadline") == expected


def test_a_public_fetch_without_a_provider_budget_fails_closed(monkeypatch):
    def unexpected(*args, **kwargs):
        raise AssertionError("No connection may be attempted without a budget.")

    monkeypatch.setattr(network.httpx, "Client", unexpected)
    assert network.HTTP_BUDGET.get() is None
    with pytest.raises(RuntimeError, match="no provider budget"):
        network.fetch_bytes("https://example.org/jobs")


def test_several_addresses_at_one_place():
    """A Place may list several postal addresses."""
    addresses = [
        {"addressLocality": "İzmir,Bornova", "addressRegion": "İzmir"},
        {"addressLocality": "Ankara"},
    ]
    item = structured_posting(page(job(jobLocation={"address": addresses})))
    assert item["location"] == "İzmir, Bornova; Ankara"


MAP_PAGES = [
    ("softgarden", "https://mill.softgarden.io/job/12/Baker"),
    ("smartrecruiters", "https://jobs.smartrecruiters.com/mill/12-Baker"),
    ("greenhouse", "https://job-boards.eu.greenhouse.io/mill/jobs/12"),
]


@pytest.mark.parametrize(("kind", "url"), MAP_PAGES)
@pytest.mark.parametrize("identifier", ["12", "https://mill.example.org/#organization"])
@pytest.mark.parametrize("label", ["https://example.org/#job", "urn:example:posting:12", 12, "job"])
def test_job_labels_are_not_conflicting_addresses(kind, url, identifier, label):
    """A graph label supplies no competing job address."""
    card = {"url": url, "source": {"ats": kind, "board": "mill", "posting_id": "12"}}
    canonical = f'<link rel="canonical" href="{url}">'
    data = job(identifier={"value": identifier}, url=url) | {"@id": label}
    assert structured_posting(page(data, canonical).encode(), card=card)


@pytest.mark.parametrize(("kind", "url"), MAP_PAGES)
def test_a_company_reference_cannot_hide_a_conflicting_job_link(kind, url):
    """The job must agree with the canonical page in every address it supplies."""
    card = {"url": url, "source": {"ats": kind, "board": "mill", "posting_id": "12"}}
    canonical = f'<link rel="canonical" href="{url}">'
    data = job(identifier={"value": "https://mill.example.org/#organization"}, url=url)
    for field in ("@id", "url"):
        wrong = data | {field: url.replace("/12", "/13")}
        assert not structured_posting(page(wrong, canonical).encode(), card=card)
    wrong = data | {"@id": "/jobs/13"}
    assert not structured_posting(page(wrong, canonical).encode(), card=card)
    assert structured_posting(page(wrong | {"identifier": "12"}, canonical).encode(), card=card)


def test_softgarden_display_parameters_are_optional_on_each_job_link():
    """Both forms may occur together, but a different job query is not a display option."""
    bare = "https://mill.softgarden.io/job/12/Baker"
    full = bare + "?jobDbPVId=7&l=en"
    source = {"ats": "softgarden", "board": "mill", "posting_id": "12"}
    for url, other in ((full, bare), (bare, full)):
        card = {"url": url, "source": source}
        canonical = f'<link rel="canonical" href="{other}">'
        data = job(identifier={"value": "https://mill.example.org/#organization"}, url=url)
        assert structured_posting(page(data, canonical).encode(), card=card)
        reference = other + "#jobposting"
        assert structured_posting(page(data | {"@id": reference}, canonical).encode(), card=card)
        wrong = data | {"@id": reference.replace("/12/", "/13/")}
        assert not structured_posting(page(wrong, canonical).encode(), card=card)
        assert not structured_posting(
            page(data | {"url": bare + "?job=13"}, canonical).encode(), card=card
        )
