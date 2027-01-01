"""Real gate, parser and archive behavior across incomplete collection attempts."""

import json

import pytest
import requests

from chai._vendor.sites import glassdoor, indeed, linkedin
from chai.common import now
from chai.jobs.collectors import policy, sites
from chai.jobs.collectors.policy import ProviderDeferred
from chai.jobs.discovery import DiscoveryService, SourceCreate, tasks
from chai.jobs.groups import waiting_jobs
from chai.jobs.judging.person import still_so
from chai.workspace import Workspace
from discovery_fixtures import open_gate


def response(url, status, body, headers=None):
    result = requests.Response()
    result.url, result.status_code = url, status
    result.headers.update(headers or {})
    result._content = body.encode()
    result._content_consumed = True
    return result


def cards(count):
    return "".join(
        f'<div class="base-search-card" data-entity-urn="urn:li:jobPosting:{index}">'
        '<h3 class="base-search-card__title">Engineer</h3>'
        '<h4 class="base-search-card__subtitle">Example</h4>'
        '<span class="job-search-card__location">Example City</span></div>'
        for index in range(1, count + 1)
    )


def transport(monkeypatch, send, provider=linkedin):
    class Session:
        def __init__(self, gate):
            self.gate = gate

        def get(self, url, **kwargs):
            return self.gate.request(send, "GET", url, **kwargs)

        def post(self, url, **kwargs):
            return self.gate.request(send, "POST", url, **kwargs)

        def close(self):
            pass

    monkeypatch.setattr(
        provider, "create_session", lambda *args, transport=None, **kwargs: Session(transport)
    )


def run_next(service):
    task = service.claim_task("collector", "collect")
    assert task
    service.run_task(task, "collector")
    return service.get_task(task["id"])


def indeed_job(key):
    """Build a portal result with separate requirements and inline emphasis."""
    return {
        "job": {
            "key": str(key),
            "title": f"Engineer {key}",
            "sourceEmployerName": "Example",
            "employer": None,
            "dateOnIndeed": 0,
            "location": {},
            "recruit": {"viewJobUrl": None},
            "attributes": [],
            "compensation": {"baseSalary": None, "estimated": None, "currencyCode": None},
            "description": {
                "html": "<p>Build <b>safe</b> tools.</p><ul><li>English required</li>"
                "<li>German is a plus</li></ul><p hidden>French required</p>"
            },
        }
    }


@pytest.mark.parametrize(
    ("codes", "expected"),
    [
        (["5QWDV", "75GKK"], {"part_time"}),
        (["5QWDV", "CF3CP", "75GKK"], {"full_time", "part_time"}),
        (["5QWDV"], set()),
    ],
)
def test_indeed_keeps_only_the_hours_its_codes_state(collection, monkeypatch, codes, expected):
    """Japan's permanent code cannot supply full-time hours."""
    workspace, service = collection
    open_gate(service, "indeed")

    def send(method, url, **kwargs):
        """Serve the job with the given codes in the normal listing response."""
        row = indeed_job(1)
        row["job"]["attributes"] = [{"key": code} for code in codes]
        page = {"results": [row], "pageInfo": {"nextCursor": None}}
        return response(url, 200, json.dumps({"data": {"jobSearch": page}}))

    transport(monkeypatch, send, indeed)
    source = service.create_source(
        SourceCreate(
            name="Engineering",
            kind="sites",
            config={"query": "engineer", "country": "japan", "providers": ["indeed"]},
        )
    )
    service.queue_collection(source["id"])
    assert run_next(service)["result"]["created"] == 1
    [item] = workspace.list_jobs()["items"]
    job = workspace.get_job(item["id"])
    assert {
        fact["value"] for fact in job["signals"]["evidence"] if fact["fact"] == "employment"
    } == expected
    for hours in ("part_time", "full_time"):
        assert workspace.list_jobs(employment=hours)["total"] == int(hours in expected)


@pytest.mark.parametrize("size", [2, 100])
def test_indeed_posting_lines(collection, monkeypatch, size):
    """Only the visible description reaches the archive, one point per line."""
    workspace, service = collection
    open_gate(service, "indeed")

    calls = []

    def send(method, url, **kwargs):
        """Offer a continuation even on a short page."""
        calls.append(url)
        page = {"results": [indeed_job(i) for i in range(size)], "pageInfo": {"nextCursor": "next"}}
        return response(url, 200, json.dumps({"data": {"jobSearch": page}}))

    transport(monkeypatch, send, indeed)
    source = service.create_source(
        SourceCreate(
            name="Engineering",
            kind="sites",
            config={
                "query": "engineer",
                "country": "usa",
                "providers": ["indeed"],
                "results_wanted": 3,
            },
        )
    )
    service.queue_collection(source["id"])
    assert run_next(service)["result"]["created"] == size
    assert len(calls) == 1
    assert workspace.db.one("SELECT posting FROM jobs")["posting"] == (
        "Build safe tools.\n\n- English required\n- German is a plus"
    )


def test_complete_jobs_only_across_batch_cooldown_and_restart(
    collection, discovery_clock, monkeypatch
):
    """Resume a batch when due and honor the provider cooldown across a restart."""
    workspace, service = collection
    workspace.set_settings("profile", {"summary": "Backend engineer"})
    open_gate(service, "linkedin")
    monkeypatch.setattr(policy, "REQUEST_BATCH_SIZE", 2)
    calls = []

    def send(method, url, **kwargs):
        calls.append(url)
        if "seeMore" in url:
            return response(url, 200, cards(2))
        if url.endswith("/2") and calls.count(url) == 1:
            return response(url, 429, "", {"Retry-After": "120"})
        return response(
            url,
            200,
            '<div class="show-more-less-html__markup"><p>Build <b>reliable</b> APIs.</p><p>Work together.</p></div>',
        )

    transport(monkeypatch, send)
    source = service.create_source(
        SourceCreate(
            name="Engineering",
            kind="sites",
            config={"query": "engineer", "providers": ["linkedin"], "results_wanted": 2},
        )
    )
    queued = service.queue_collection(source["id"])
    first = run_next(service)
    assert first["state"] == "queued" and first["result"]["created"] == 1
    assert first["result"]["pending_descriptions"] == 1
    assert first["result"]["attempt_history"][-1]["reason"] == "collection_batch"
    assert workspace.list_jobs(complete=False)["total"] == 0
    assert first["next_run_at"] == discovery_clock.stamp(1)
    assert service.claim_task("collector", "collect") is None
    discovery_clock.advance(1)
    second = run_next(service)
    assert second["state"] == "queued" and second["result"]["created"] == 1
    assert second["result"]["attempt_history"][-1]["reason"] == "provider_cooldown"
    assert workspace.list_jobs()["total"] == 1

    restarted_workspace = Workspace(workspace.db.path)
    restarted = DiscoveryService(restarted_workspace)
    restarted_workspace.discovery = restarted
    with pytest.raises(ProviderDeferred):
        restarted.http_budget("linkedin").before("GET", "https://www.linkedin.com/jobs/view/2")
    assert len(calls) == 3
    discovery_clock.advance(121)
    final = run_next(restarted)
    assert final["state"] == "succeeded"
    assert final["result"]["received"] == final["result"]["created"] == 2
    assert final["result"]["existing"] == final["result"]["pending_descriptions"] == 0
    assert restarted_workspace.list_jobs(complete=True)["total"] == 2
    assert restarted_workspace.list_jobs(complete=False)["total"] == 0
    assert (
        restarted.db.one("SELECT posting FROM jobs")["posting"]
        == "Build reliable APIs.\n\nWork together."
    )
    assert len(calls) == 4 and sum("seeMore" in url for url in calls) == 1
    assert calls.count("https://www.linkedin.com/jobs/view/1") == 1
    assert restarted.get_run(queued["run_id"])["counts"]["created"] == 2
    runtime = json.loads(
        restarted.db.one("SELECT runtime FROM providers WHERE id='linkedin'")["runtime"]
    )
    assert "runs" not in runtime


@pytest.mark.parametrize("failure", [429, 500])
def test_linkedin_refusal_keeps_archived_text(collection, discovery_clock, monkeypatch, failure):
    """A refusal before cached rows must not write checkpoint HTML into the archive."""
    workspace, service = collection
    open_gate(service, "linkedin")
    attempts = iter([200, failure, None])

    def send(method, url, **kwargs):
        """Leave the first card pending, then refuse it once before recovery."""
        if "seeMore" in url:
            return response(url, 200, cards(3))
        if url.endswith("/1"):
            status = next(attempts)
            if status is not None:
                return response(url, status, "", {"Retry-After": "60"})
        return response(
            url,
            200,
            '<div class="show-more-less-html__markup">'
            "<p>Build <b>tools</b></p><p>German required</p></div>",
        )

    transport(monkeypatch, send)
    service.create_source(
        SourceCreate(
            name="Engineering",
            kind="sites",
            enabled=True,
            config={"query": "engineer", "providers": ["linkedin"]},
        )
    )
    for state, count in (("queued", 2), ("queued", 2), ("succeeded", 3)):
        assert run_next(service)["state"] == state
        jobs = workspace.db.all("SELECT posting,content_version FROM jobs")
        assert [(job["posting"], job["content_version"]) for job in jobs] == [
            ("Build tools\n\nGerman required", 1)
        ] * count
        discovery_clock.advance(61)


def test_linkedin_cached_details_expire_during_a_check(collection, discovery_clock, monkeypatch):
    """Cross the 24-hour boundary without changing cached text or its check time."""
    workspace, service = collection
    monkeypatch.setattr(sites, "datetime", tasks.datetime)
    open_gate(service, "linkedin")
    checked = discovery_clock.stamp()
    listings = iter([cards(1), cards(2)])
    calls = []

    def send(method, url, **kwargs):
        """Return a known card followed by a new one whose detail is delayed."""
        calls.append(url)
        if "seeMore" in url:
            return response(url, 200, next(listings))
        if url.endswith("/2") and calls.count(url) == 1:
            return response(url, 429, "", {"Retry-After": "60"})
        pay = (
            '<div class="compensation__salary">$60,000.00/yr - $65,000.00/yr</div>'
            if url.endswith("/1")
            else ""
        )
        return response(
            url,
            200,
            '<div class="show-more-less-html__markup">'
            "<p>Build <b>tools</b></p><p>Costs: $66,000 - $72,000.</p></div>" + pay,
        )

    transport(monkeypatch, send)
    source = service.create_source(
        SourceCreate(
            name="Engineering",
            kind="sites",
            config={"query": "engineer", "providers": ["linkedin"]},
        )
    )
    service.queue_collection(source["id"])
    assert run_next(service)["result"]["created"] == 1
    [with_pay] = workspace.list_jobs(only_with_pay=True)["items"]
    assert with_pay["site_salary"]["min_amount"] == 60000
    discovery_clock.advance(86400 - 30)
    service.queue_collection(source["id"])
    assert run_next(service)["state"] == "queued"
    discovery_clock.advance(61)
    assert run_next(service)["state"] == "succeeded"
    jobs = workspace.db.all("SELECT posting,content_version FROM jobs")
    assert [(job["posting"], job["content_version"]) for job in jobs] == [
        ("Build tools\n\nCosts: $66,000 - $72,000.", 1)
    ] * 2
    [kept] = workspace.list_jobs(only_with_pay=True)["items"]
    assert kept["id"] == with_pay["id"] and kept["site_salary"] == with_pay["site_salary"]
    saved = workspace.db.one(
        "SELECT checked_at FROM posting_details WHERE identity='linkedin:li-1'"
    )
    assert saved["checked_at"] == checked
    assert len(calls) == 5


@pytest.mark.parametrize(
    ("next_minimum", "next_posting"),
    [(61000, "Build tools."), (60000, "Build tools on Sundays.")],
)
def test_linkedin_first_stated_pay_keeps_the_verdict_until_a_real_change(
    collection, discovery_clock, monkeypatch, next_minimum, next_posting
):
    """Keep the saved verdict on backfill and requeue on a later pay or text change."""
    workspace, service = collection
    monkeypatch.setattr(sites, "datetime", tasks.datetime)
    open_gate(service, "linkedin")
    details = iter([(60000, "Build tools."), (60000, "Build tools."), (next_minimum, next_posting)])

    def send(method, url, **kwargs):
        """Return the same listing with the detail for this check."""
        if "seeMore" in url:
            return response(url, 200, cards(1))
        minimum, posting = next(details)
        return response(
            url,
            200,
            f'<div class="show-more-less-html__markup"><p>{posting}</p></div>'
            f'<div class="compensation__salary">${minimum:,}.00/yr - $65,000.00/yr</div>',
        )

    transport(monkeypatch, send)
    source = service.create_source(
        SourceCreate(
            name="Engineering",
            kind="sites",
            config={"query": "engineer", "country": "usa", "providers": ["linkedin"]},
        )
    )
    service.queue_collection(source["id"])
    assert run_next(service)["result"]["created"] == 1
    with workspace.db.transaction() as conn:
        # A first visit can return no pay at all.
        conn.execute("UPDATE jobs SET metadata=json_set(metadata,'$.salary',NULL)")
        conn.execute("UPDATE job_signals SET evidence='[]'")
        conn.execute(
            "INSERT INTO job_verdicts(job_id,verdict,reason,form,background,content_version,"
            "looking_for_version,ruled_out_version,judged_by,judged_at) "
            "SELECT id,'fits','Fixture verdict',1,?,content_version,1,1,'fixture',? FROM jobs",
            (still_so(conn), discovery_clock.stamp()),
        )
    assert workspace.list_jobs(only_with_pay=True)["total"] == 0

    for changed in (False, True):
        discovery_clock.advance(86401)
        service.queue_collection(source["id"])
        assert run_next(service)["state"] == "succeeded"
        [job] = workspace.list_jobs(only_with_pay=True)["items"]
        assert job["site_salary"]["min_amount"] == (next_minimum if changed else 60000)
        assert job["content_version"] == 1 + changed
        with workspace.db.connect() as conn:
            waiting = waiting_jobs(conn, discovery_clock.stamp()[:10])
        assert [row["id"] for row in waiting] == ([job["id"]] if changed else [])


@pytest.mark.parametrize(
    ("place", "country", "expected"),
    [
        ("London", "canada", "London, Canada"),
        ("London", "uk", "London, UK"),
        ("Portland, Oregon", "usa", "Portland, Oregon, USA"),
        ("London, CANADA", "canada", "London, CANADA"),
        ("London, United Kingdom", "uk", "London, United Kingdom"),
        ("London UK", "uk", "London UK"),
        ("New York USA", "usa", "New York USA"),
        ("Boston, U.S.", "usa", "Boston, U.S."),
        ("Berlin (Deutschland)", "germany", "Berlin (Deutschland)"),
        ("Berlin, DE", "germany", "Berlin, DE"),
        ("東京", "japan", "東京, Japan"),
        ("New York, United States", "usa", "New York, United States"),
        ("Duke", "uk", "Duke, UK"),
        ("Remote", "canada", "Remote"),
        ("Europe", "uk", "Europe"),
        ("EMEA", "germany", "EMEA"),
        *[
            (place, "germany", place)
            for place in (
                "European Union",
                "EU",
                "DACH",
                "DACH-Region",
                "Weltweit",
                "Worldwide",
                "Remote, Europe",
                "Europe, Remote",
                "Hybrid, Europe",
                "Zurich, Switzerland",
                "Zürich (Schweiz)",
                "Zürich, CH",
                "Vaduz, Liechtenstein",
                "London, United Kingdom",
                "São Paulo, Brasil",
                "Germany (Remote)",
                "Germany, Remote",
                "Berlin, Germany (Hybrid)",
                "Berlin Germany",
                "Berlin Deutschland",
            )
        ],
        ("Sächsische Schweiz", "germany", "Sächsische Schweiz, Germany"),
        *[
            (place, "usa", f"{place}, USA")
            for place in (
                "San Diego, CA",
                "Dublin, CA",
                "Indianapolis, IN",
                "Wilmington, DE",
                "Albuquerque, New Mexico",
                "New Mexico",
                "Panama City, Florida",
                "Holland, Michigan",
                "New England",
                "New York, NY",
            )
        ],
        ("Bern, BE", "switzerland", "Bern, BE, Switzerland"),
        ("Lucca, LU", "italy", "Lucca, LU, Italy"),
        ("Cagliari, CA", "italy", "Cagliari, CA, Italy"),
        ("St. John's, NL", "canada", "St. John's, NL, Canada"),
        ("Adelaide, SA", "australia", "Adelaide, SA, Australia"),
        ("Sydney, AU", "australia", "Sydney, AU"),
        ("Toronto, CA", "canada", "Toronto, CA"),
        ("Bern, CH", "switzerland", "Bern, CH"),
        ("Lucca, IT", "italy", "Lucca, IT"),
        ("San Diego, CA, USA", "usa", "San Diego, CA, USA"),
        ("Dublin, OH", "usa", "Dublin, OH, USA"),
        ("Georgia", "usa", "Georgia, USA"),
        ("Hybrid Berlin", "germany", "Hybrid Berlin, Germany"),
        ("", "canada", None),
        ("London", "", "London"),
    ],
)
def test_linkedin_search_location(collection, monkeypatch, place, country, expected):
    """Only the request to LinkedIn qualifies the town with its country."""
    _, service = collection
    open_gate(service, "linkedin")
    locations = []

    def send(method, url, **kwargs):
        """Record the listing query and return the portal's empty page."""
        locations.append(kwargs["params"].get("location"))
        return response(url, 200, linkedin.empty_page)

    transport(monkeypatch, send)
    source = service.create_source(
        SourceCreate(
            name="Engineering",
            kind="sites",
            config={
                "query": "engineer",
                "providers": ["linkedin"],
                "location": place,
                "country": country,
            },
        )
    )
    service.queue_collection(source["id"])
    assert run_next(service)["state"] == "succeeded"
    assert locations == [expected]
    assert service.get_source(source["id"])["config"]["location"] == place


def test_linkedin_remote_value_is_independent_of_search(collection, monkeypatch):
    """Alternating two searches for one posting must not invalidate its verdict."""
    workspace, service = collection
    open_gate(service, "linkedin")

    def send(method, url, **kwargs):
        """Only the description identifies this job as remote."""
        detail = '<div class="show-more-less-html__markup">This role is fully remote.</div>'
        return response(url, 200, cards(1) if "seeMore" in url else detail)

    transport(monkeypatch, send)
    sources = [
        service.create_source(
            SourceCreate(
                name=name,
                kind="sites",
                config={"query": "engineer", "providers": ["linkedin"], "is_remote": remote},
            )
        )
        for name, remote in (("Remote", True), ("All", False))
    ]
    for index, source in enumerate(sources * 5):
        service.queue_collection(source["id"])
        assert run_next(service)["result"]["received"] == 1
        (job,) = workspace.db.all("SELECT metadata,content_version FROM jobs")
        assert json.loads(job["metadata"])["is_remote"] is None
        assert job["content_version"] == 1
        if index == 0:
            # A workspace made before the keyword guess went away.
            workspace.db.execute(
                "UPDATE jobs SET metadata=json_set(metadata,'$.is_remote',json('true'))"
            )
            assert workspace.list_jobs(remote=True)["total"] == 0
            summary = workspace.list_jobs()["items"][0]
            assert summary["metadata"]["is_remote"] is None
            assert workspace.get_job(summary["id"])["metadata"]["is_remote"] is None


def test_linkedin_remote_search_keeps_unknown_modes(collection, monkeypatch):
    """Neither a card nor prose can hide a result."""
    workspace, service = collection
    open_gate(service, "linkedin")
    descriptions = {
        "1": "This role is fully remote.",
        "2": "This role is not remote.",
        "3": "Remote interviews only.",
        "4": "Fully remote. Two days a week in the office.",
        "5": "Hybrid working.",
    }

    def send(method, url, **kwargs):
        """Only the second card mentions remote work, which its text denies."""
        if "seeMore" in url:
            listing = cards(len(descriptions)).split("</div>")
            listing[1] = listing[1].replace("Example City", "Remote")
            return response(url, 200, "</div>".join(listing))
        text = descriptions[url.rsplit("/", 1)[1]]
        return response(url, 200, f'<div class="show-more-less-html__markup">{text}</div>')

    transport(monkeypatch, send)
    source = service.create_source(
        SourceCreate(
            name="Remote",
            kind="sites",
            config={"query": "engineer", "providers": ["linkedin"], "is_remote": True},
        )
    )
    service.queue_collection(source["id"])
    result = run_next(service)["result"]
    assert result["created"] == len(descriptions)
    assert result["http_requests"] == 1 + len(descriptions)
    assert all(
        json.loads(row["metadata"])["is_remote"] is None
        for row in workspace.db.all("SELECT metadata FROM jobs")
    )


@pytest.mark.parametrize("status,path", [(403, "/jobs/view/1"), (200, "/authwall")])
def test_linkedin_provider_access_failure_stops_detail_loop(collection, monkeypatch, status, path):
    workspace, service = collection
    open_gate(service, "linkedin")
    calls = []

    def send(method, url, **kwargs):
        calls.append(url)
        return (
            response(url, 200, cards(3))
            if "seeMore" in url
            else response("https://www.linkedin.com" + path, status, "Sign in")
        )

    transport(monkeypatch, send)
    source = service.create_source(
        SourceCreate(
            name="Engineering",
            kind="sites",
            config={"query": "engineer", "providers": ["linkedin"], "results_wanted": 3},
        )
    )
    service.queue_collection(source["id"])
    result = run_next(service)
    assert result["state"] == "failed"
    assert result["result"]["attempt_history"][-1]["reason"] == "provider_access"
    assert len(calls) == 2 and workspace.list_jobs()["total"] == 0
    assert result["result"]["pending_descriptions"] == 3


@pytest.mark.parametrize(
    ("provider", "answer", "code", "reason"),
    [
        (linkedin, 403, "provider_access", "blocked"),
        (glassdoor, 403, "provider_response", "blocked"),
        (glassdoor, requests.Timeout, "provider_response", "no_response"),
        (linkedin, 200, "provider_response", "other"),
    ],
)
def test_a_failed_portal_search_gives_its_reason(
    collection, discovery_clock, monkeypatch, provider, answer, code, reason
):
    _, service = collection
    name = provider.__name__.rsplit(".", 1)[-1]
    open_gate(service, name)

    def send(method, url, **kwargs):
        if isinstance(answer, int):
            return response(url, answer, "Unexpected page")
        raise answer("Synthetic transport failure")

    transport(monkeypatch, send, provider)
    service.create_source(
        SourceCreate(
            name="Engineering",
            kind="sites",
            config={"query": "engineer", "providers": [name], "country": "germany"},
            enabled=True,
        )
    )
    while (task := run_next(service))["state"] == "queued":
        discovery_clock.advance(3600)
    assert task["result"]["attempt_history"][-1]["reason"] == code
    assert service.read_collection()["source_failures"] == [
        {"name": "Engineering", "reason": reason}
    ]


# A failed status and a failed transport take the two retry paths.
@pytest.mark.parametrize("failure", [503, requests.Timeout])
def test_transient_detail_failure_retries_the_run_without_spending_posting_attempts(
    collection, monkeypatch, failure
):
    workspace, service = collection
    open_gate(service, "linkedin")
    calls = []
    fail_once = True

    def send(method, url, **kwargs):
        nonlocal fail_once
        calls.append(url)
        if "seeMore" in url:
            return response(url, 200, cards(2))
        if fail_once:
            fail_once = False
            if isinstance(failure, int):
                return response(url, failure, "Temporary failure")
            raise failure("Synthetic transport failure")
        return response(url, 200, '<div class="show-more-less-html__markup">Build APIs.</div>')

    transport(monkeypatch, send)
    source = service.create_source(
        SourceCreate(
            name="Engineering",
            kind="sites",
            config={"query": "engineer", "providers": ["linkedin"], "results_wanted": 2},
        )
    )
    service.queue_collection(source["id"])
    first = run_next(service)
    assert first["state"] == "queued" and first["result"]["created"] == 0
    assert first["result"]["pending_descriptions"] == 2
    assert first["result"]["unavailable_descriptions"] == 0
    assert first["result"]["attempt_history"][-1]["reason"] == "provider_response"
    checkpoint = service.get_task(first["id"], include_checkpoint=True)["payload"]["checkpoint"]
    assert checkpoint["detail_attempts"] == {} and len(calls) == 2
    service.db.execute("UPDATE tasks SET next_run_at=? WHERE id=?", (now(), first["id"]))
    final = run_next(service)
    assert final["state"] == "succeeded" and final["result"]["created"] == 2
    assert final["result"]["pending_descriptions"] == 0
    assert final["result"]["unavailable_descriptions"] == 0
    assert workspace.list_jobs(complete=True)["total"] == 2
    assert len(calls) == 4 and sum("seeMore" in url for url in calls) == 1


def test_removed_individual_postings_finish_unavailable_without_retrying_the_provider(
    collection, monkeypatch
):
    status = 410
    workspace, service = collection
    open_gate(service, "linkedin")
    calls = []

    def send(method, url, **kwargs):
        calls.append(url)
        return response(url, 200, cards(2)) if "seeMore" in url else response(url, status, "")

    transport(monkeypatch, send)
    source = service.create_source(
        SourceCreate(
            name="Engineering",
            kind="sites",
            config={"query": "engineer", "providers": ["linkedin"], "results_wanted": 2},
        )
    )
    service.queue_collection(source["id"])
    final = run_next(service)
    assert final["state"] == "succeeded" and final["result"]["created"] == 0
    assert final["result"]["unavailable_descriptions"] == 2
    assert final["result"]["pending_descriptions"] == 0
    assert len(calls) == 3 and workspace.list_jobs()["total"] == 0


def glassdoor_checkpoint(service, task_id):
    """Resume from a successful listing phase without unrelated location/listing calls."""
    task = service.get_task(task_id, include_checkpoint=True)
    task["payload"]["checkpoint"] = {
        "variables": {"keyword": "engineer"},
        "listing_complete": True,
        "jobs": [
            {
                "id": f"gd-{index}",
                "title": "Engineer",
                "company": "Example",
                "job_url": f"https://www.glassdoor.com/job-listing/engineer?jl={index}",
            }
            for index in (1, 2)
        ],
    }
    service.db.execute(
        "UPDATE tasks SET payload=? WHERE id=?", (json.dumps(task["payload"]), task_id)
    )


# A transport failure of a detail batch is covered by the LinkedIn test above.
@pytest.mark.parametrize("failure", [503, "graphql"])
def test_glassdoor_failed_detail_batch_retains_all_candidates_for_retry(
    collection, monkeypatch, failure
):
    workspace, service = collection
    open_gate(service, "glassdoor")
    calls = []
    fail_once = True

    def send(method, url, **kwargs):
        nonlocal fail_once
        calls.append(kwargs["json"][0]["operationName"])
        assert calls[-1] == "JobDetails"
        if fail_once:
            fail_once = False
            if failure == "graphql":
                return response(url, 200, '[{"data":null,"errors":[{"message":"Unavailable"}]}]')
            return response(url, failure, "Unavailable")
        return response(
            url,
            200,
            json.dumps(
                [
                    {
                        "data": {
                            f"j{index}": {"job": {"description": "<p>Build APIs.</p><p>Test.</p>"}}
                            for index in (1, 2)
                        }
                    }
                ]
            ),
        )

    transport(monkeypatch, send, glassdoor)
    source = service.create_source(
        SourceCreate(
            name="Engineering",
            kind="sites",
            config={
                "query": "engineer",
                "country": "usa",
                "providers": ["glassdoor"],
                "results_wanted": 2,
            },
        )
    )
    queued = service.queue_collection(source["id"])
    glassdoor_checkpoint(service, queued["id"])
    first = run_next(service)
    assert first["state"] == "queued" and first["result"]["created"] == 0
    assert first["result"]["attempt_history"][-1]["reason"] == "provider_response"
    assert first["result"]["pending_descriptions"] == 2
    assert first["result"]["unavailable_descriptions"] == 0
    checkpoint = service.get_task(first["id"], include_checkpoint=True)["payload"]["checkpoint"]
    assert checkpoint["detail_attempts"] == {} and calls == ["JobDetails"]
    service.db.execute("UPDATE tasks SET next_run_at=? WHERE id=?", (now(), first["id"]))
    final = run_next(service)
    assert final["state"] == "succeeded" and final["result"]["created"] == 2
    assert final["result"]["pending_descriptions"] == 0
    assert final["result"]["unavailable_descriptions"] == 0
    assert workspace.list_jobs(complete=True)["total"] == 2 and calls == ["JobDetails"] * 2
    assert workspace.db.one("SELECT posting FROM jobs")["posting"] == "Build APIs.\n\nTest."


def test_glassdoor_valid_empty_detail_results_finish_as_unavailable(collection, monkeypatch):
    workspace, service = collection
    open_gate(service, "glassdoor")
    calls = []

    def send(method, url, **kwargs):
        calls.append(kwargs["json"][0]["operationName"])
        return response(url, 200, '[{"data":{"j1":null,"j2":null}}]')

    transport(monkeypatch, send, glassdoor)
    source = service.create_source(
        SourceCreate(
            name="Engineering",
            kind="sites",
            config={
                "query": "engineer",
                "country": "usa",
                "providers": ["glassdoor"],
                "results_wanted": 2,
            },
        )
    )
    queued = service.queue_collection(source["id"])
    glassdoor_checkpoint(service, queued["id"])
    for _ in range(3):
        final = run_next(service)
        service.db.execute("UPDATE tasks SET next_run_at=? WHERE id=?", (now(), queued["id"]))
    assert final["state"] == "succeeded" and final["result"]["created"] == 0
    assert final["result"]["pending_descriptions"] == 0
    assert final["result"]["unavailable_descriptions"] == 2
    assert final["result"].get("failure_attempts", 0) == 0
    assert calls == ["JobDetails"] * 3 and workspace.list_jobs()["total"] == 0


def test_linkedin_searches_share_a_pause_but_indeed_and_reviewed_sources_continue(
    collection, monkeypatch, discovery_clock
):
    """One LinkedIn refusal holds both titles, even across a restart, and no other site."""
    from discovery_fixtures import mock_http, patch_discovery
    from jobs.test_arbeitnow import ROWS, board
    from jobs.test_managed_sources import confirm, proposal

    workspace, service = collection
    linkedin_calls, reviewed = [], []

    def refuse(method, url, **kwargs):
        """Refuse the first search and require a pause for the whole site."""
        linkedin_calls.append(url)
        return response(url, 429, "", {"Retry-After": "600"})

    def listing(method, url, **kwargs):
        """Return one complete Indeed ad while LinkedIn is unavailable."""
        page = {"results": [indeed_job(1)], "pageInfo": {"nextCursor": None}}
        return response(url, 200, json.dumps({"data": {"jobSearch": page}}))

    transport(monkeypatch, refuse)
    transport(monkeypatch, listing, indeed)
    open_gate(service, "arbeitnow")
    patch_discovery(monkeypatch, "public_url", lambda url: url)
    mock_http(monkeypatch, board([ROWS], reviewed))
    first = service.create_source(
        SourceCreate(
            name="Baker",
            kind="sites",
            enabled=True,
            config={"query": "Baker", "providers": ["linkedin"]},
        )
    )
    held = run_next(service)
    assert held["source_id"] == first["id"] and held["state"] == "queued"
    service = DiscoveryService(workspace)
    service.create_source(
        SourceCreate(
            name="Engineer",
            kind="sites",
            enabled=True,
            config={"query": "Engineer", "country": "germany", "providers": ["linkedin", "indeed"]},
        )
    )
    confirm(service, proposal(service, kinds=["arbeitnow"]))
    results = {task["payload"]["provider"]: task for task in (run_next(service) for _ in range(3))}
    assert results["linkedin"]["state"] == "queued"
    assert results["linkedin"]["next_run_at"] == held["next_run_at"]
    assert len(linkedin_calls) == 1
    assert reviewed and results["arbeitnow"]["result"]["created"]
    assert results["indeed"]["result"]["created"] == 1
