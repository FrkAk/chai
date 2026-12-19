"""The public search and detail pages behind the shared request gate."""

import httpx
import pytest

from chai.actors import acting_as, token_actor
from chai.errors import DomainError
from chai.jobs.collectors.policy import ProviderDeferred, ProviderPatch
from chai.jobs.discovery import DiscoveryService, SourceCreate, SourcePatch, SourcePreview
from chai.jobs.discovery.feeds import fetch_postings
from chai.models import JobInput
from chai.web.interfaces.core import jobs_create
from discovery_fixtures import mock_http, open_gate, patch_discovery
from jobs.test_collection_runs import run_next
from jobs.test_fetching import job, page

SITE = "arbeitsagentur"
SEARCH = {"query": "Baker", "location": "Munich", "radius_km": 50, "providers": [SITE]}
LIST = """
<jb-job-liste>
 <a href="/jobsuche/jobdetail/A-1">First</a>
 <a href="/jobsuche/jobdetail/A-1">Again</a>
 <a href="https://elsewhere.example.org/jobsuche/jobdetail/B">Other site</a>
 <a href="/jobsuche/jobdetail/A-2">Second</a>
</jb-job-liste>
"""


def test_search_resumes_after_a_limit_without_repeating_the_list(
    collection, monkeypatch, discovery_clock
):
    """Keep the first ad, pause on the second and finish after restart."""
    workspace, service = collection
    open_gate(service, SITE)
    calls = []

    def send(request):
        """Refuse the second ad once."""
        calls.append(request.url.path)
        if request.url.path.endswith("suche"):
            assert dict(request.url.params) == {
                "suchbereich": "jobs",
                "was": "Baker",
                "wo": "Munich",
                "umkreis": "50",
                "sort": "veroeffdatum",
            }
            return httpx.Response(200, text=LIST)
        if len(calls) == 3:
            return httpx.Response(429, headers={"Retry-After": "120"})
        return httpx.Response(200, text=page(job()))

    mock_http(monkeypatch, send)
    saved = service.create_source(SourceCreate(name="Bakers", kind="sites", config=SEARCH))
    service.queue_collection(saved["id"])
    interrupted = run_next(service)
    assert interrupted["state"] == "queued"
    assert interrupted["result"]["created"] == interrupted["result"]["pending_descriptions"] == 1
    assert workspace.list_jobs()["total"] == 1
    service = DiscoveryService(workspace)
    assert service.claim_task("worker") is None
    with pytest.raises(ProviderDeferred, match="refused"):
        service.update_provider(
            SITE,
            ProviderPatch(expected_version=service.providers.get(SITE)["version"]),
            clear_cooldown=True,
        )
    discovery_clock.advance(121)
    done = run_next(service)
    assert done["state"] == "succeeded" and done["result"]["created"] == 2
    assert [path.split("/")[-1] for path in calls] == ["suche", "A-1", "A-2", "A-2"]
    keys = workspace.db.all(
        "SELECT identity FROM job_identities WHERE identity LIKE 'arbeitsagentur:%'"
    )
    assert {row["identity"] for row in keys} == {"arbeitsagentur:A-1", "arbeitsagentur:A-2"}


@pytest.mark.parametrize(
    ("status", "body", "paused"),
    [
        (401, "", True),
        (403, "", True),
        (302, "", True),
        (200, '<input type="password">', True),
        (200, '<div class="g-recaptcha"></div>', True),
        (200, "<html>Unreadable</html>", False),
    ],
)
def test_access_check_ends_a_search(collection, monkeypatch, status, body, paused):
    """One refused detail ends this run without opening the second one."""
    workspace, service = collection
    open_gate(service, SITE)
    answers = iter(
        [
            httpx.Response(200, text=LIST),
            httpx.Response(status, text=body, headers={"Location": "/login"}),
        ]
    )
    mock_http(monkeypatch, lambda request: next(answers))
    source = service.create_source(SourceCreate(name="Bakers", kind="sites", config=SEARCH))
    service.queue_collection(source["id"])
    result = run_next(service)
    assert result["state"] == "failed" and "stopped" in result["error"]
    assert service.providers.get(SITE)["runtime"]["requests_day"] == 2
    assert workspace.list_jobs()["total"] == 0
    assert service.providers.get(SITE)["policy"]["enabled"] is not paused
    assert ("Resume" in result["error"]) == paused


def test_block_survives_restart_without_stalling_linkedin(collection, monkeypatch):
    """Even a preview can stop the site before the first source is saved."""
    workspace, service = collection
    open_gate(service, SITE)
    answers = iter([httpx.Response(403), httpx.Response(200, text="<jb-job-liste/>")])
    mock_http(monkeypatch, lambda request: next(answers))
    preview = SourcePreview(kind="sites", config=SEARCH)
    assert "Resume" in service.preview_source(preview)["diagnostics"][0]["message"]
    service = DiscoveryService(workspace)
    mixed = {**SEARCH, "providers": [SITE, "linkedin"]}
    source = service.create_source(SourceCreate(name="Bakers", kind="sites", config=mixed))
    patch_discovery(
        monkeypatch,
        "fetch_postings",
        lambda s: [] if s["provider"] == "linkedin" else fetch_postings(s),
    )
    for _ in range(2):
        service.queue_collection(source["id"])
        tasks = [run_next(service), run_next(service)]
        assert {t["payload"]["provider"]: t["state"] for t in tasks} == {
            "linkedin": "succeeded",
            SITE: "failed",
        }
    paused = service.providers.get(SITE)
    assert paused["runtime"]["requests_day"] == 1
    assert "stopped" in paused["runtime"]["last_error"]
    service.update_provider(SITE, ProviderPatch(expected_version=paused["version"], enabled=True))
    assert service.preview_source(preview)["diagnostics"][0]["state"] == "ok"


def test_removing_a_site_stops_a_frozen_check_and_its_retry(collection, monkeypatch):
    """An old snapshot no longer gives permission to read a removed site."""
    _, service = collection
    with acting_as(token_actor("owner", "Owner key")):
        saved = service.create_source(
            SourceCreate(name="Bakers", kind="sites", config=SEARCH, enabled=True)
        )
    agent = token_actor("program", "Search key", "agent", "discovery")
    with acting_as(agent):
        queued = service.queue_collection(saved["id"])
    calls = []
    patch_discovery(monkeypatch, "fetch_postings", lambda source: calls.append(source) or [])
    service.update_source(
        saved["id"],
        SourcePatch(expected_version=saved["version"], config={"providers": ["linkedin"]}),
    )
    assert service.get_task(queued["id"])["state"] == "cancelled"
    with acting_as(agent), pytest.raises(DomainError, match="no longer in the saved search"):
        service.retry_task(queued["id"])
    # Even a queued retry has to pass the check again.
    service.db.execute("UPDATE tasks SET state='queued' WHERE id=?", (queued["id"],))
    assert run_next(service)["state"] == "cancelled"
    assert not calls


def test_daily_limit_covers_links_and_previews_after_restart(collection, discovery_clock):
    """An hour still leaves the whole day's limit in force."""
    workspace, service = collection
    open_gate(service, SITE)
    url = "https://www.arbeitsagentur.de/jobsuche/jobdetail/A-1"
    for _ in range(25):
        service.http_budget(SITE).before("GET", url)
    discovery_clock.advance(3600)
    service = DiscoveryService(workspace)
    with pytest.raises(ProviderDeferred, match="25 visits"):
        service.fetch_bytes(url)
    diagnostic = service.preview_source(SourcePreview(kind="sites", config=SEARCH))["diagnostics"][
        0
    ]
    assert diagnostic["state"] == "deferred" and diagnostic["requests"] == 0
    assert service.providers.get(SITE)["runtime"]["next_allowed_at"] == diagnostic["next_run_at"]
    discovery_clock.advance(86400)
    service.http_budget(SITE).before("GET", url)


def test_preview_only_asks_for_three_ads_and_keeps_recent_or_undated_ones(collection, monkeypatch):
    """Without a place, omit the radius. No request goes to an employer link."""
    _, service = collection
    open_gate(service, SITE)
    calls = []

    def send(request):
        """Return four ads with the oldest one first to test the age filter."""
        calls.append(request.url)
        if len(calls) == 1:
            assert "umkreis" not in request.url.params and "wo" not in request.url.params
            return httpx.Response(
                200, text="".join(f'<a href="/jobsuche/jobdetail/J-{i}">Ad</a>' for i in range(4))
            )
        return httpx.Response(
            200, text=page(job(datePosted="2000-01-01" if len(calls) == 2 else None))
        )

    mock_http(monkeypatch, send)
    preview = service.preview_source(SourcePreview(kind="sites", config={**SEARCH, "location": ""}))
    assert len(calls) == preview["request_estimate"]["total"] == 4
    assert [item["source_key"] for item in preview["items"]] == [
        "arbeitsagentur:J-1",
        "arbeitsagentur:J-2",
    ]


@pytest.mark.parametrize("first", [True, False])
def test_employer_text_wins_on_the_same_board_address(collection, monkeypatch, first):
    """Two strong references attach to one job, whichever is read first."""
    workspace, service = collection
    open_gate(service, SITE)
    url = "https://jobs.lever.co/example/123"
    answers = iter(
        [
            httpx.Response(200, text=LIST),
            httpx.Response(200, text=page(job(url=url))),
            httpx.Response(404),
        ]
    )
    mock_http(monkeypatch, lambda request: next(answers))
    employer = service.create_source(
        SourceCreate(name="Example", kind="lever", config={"board": "example"})
    )
    portal = service.create_source(SourceCreate(name="Bakers", kind="sites", config=SEARCH))

    def board():
        """Archive a complete ad supplied directly by the employer."""
        workspace.ingest_job(
            {
                "source_id": employer["id"],
                "source_key": "lever:example:123",
                "url": url,
                "posting": "Bake bread for the morning shift.",
                "metadata": {"ats": "lever"},
            },
            metadata_origin="provider",
        )

    if first:
        board()
    service.queue_collection(portal["id"])
    assert run_next(service)["state"] == "succeeded"
    if not first:
        board()
    [ad] = workspace.list_jobs()["items"]
    assert workspace.get_job(ad["id"])["posting"] == "Bake bread for the morning shift."


async def test_an_employer_link_keeps_its_text_when_the_portal_lists_it(collection, monkeypatch):
    """The owner can load a single ad without following the employer's board."""
    workspace, service = collection
    open_gate(service, SITE, "lever")
    url = "https://jobs.lever.co/example/123"
    answers = iter(
        [
            httpx.Response(200, json={"descriptionPlain": "Bake bread for the morning shift."}),
            httpx.Response(200, text=LIST),
            httpx.Response(200, text=page(job(url=url))),
            httpx.Response(404),
        ]
    )
    mock_http(monkeypatch, lambda request: next(answers))
    saved = await jobs_create(workspace, JobInput(url=url))
    source = service.create_source(SourceCreate(name="Bakers", kind="sites", config=SEARCH))
    service.queue_collection(source["id"])
    assert run_next(service)["result"]["existing"] == 1
    assert workspace.get_job(saved["id"])["posting"] == "Bake bread for the morning shift."
