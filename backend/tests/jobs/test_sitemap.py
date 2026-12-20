"""Owner-selected careers sitemaps, with synthetic hosts and no saved sources."""

import json
from types import SimpleNamespace
from unittest.mock import Mock

import httpcore
import httpx
import pytest

from chai.actors import acting_as, token_actor
from chai.errors import DomainError
from chai.jobs.collectors import policy
from chai.jobs.discovery import DiscoveryService
from chai.jobs.discovery.models import SitemapTest
from chai.store import operations
from conftest import McpClient
from discovery_fixtures import mock_http, open_gate, synthetic_resolver
from doubles import Clock

ROUTE = "/api/v1/sources/sitemap/preview"
SITE = "https://example.org"
BODY = {"url": SITE + "/map.xml", "job_path": "/jobs"}


@pytest.fixture
def site(monkeypatch):
    """Script each response and record every GET, with normal provider pacing."""
    clock = Clock()
    monkeypatch.setattr(
        policy,
        "time",
        SimpleNamespace(
            time=clock,
            monotonic=lambda: clock.elapsed,
            sleep=clock.advance,
        ),
    )
    synthetic_resolver(monkeypatch, {})
    replies, paths = [], []

    def send(request):
        """Refuse unexpected hosts, methods and requests."""
        assert request.method == "GET" and request.url.host == "example.org"
        paths.append(request.url.raw_path.decode("ascii"))
        return replies.pop(0)

    mock_http(monkeypatch, send)
    return replies, paths, clock


def listing(*paths):
    """Serve one UTF-8 urlset in the given order."""
    entries = "".join(f"<url><loc>{SITE}{path}</loc></url>" for path in paths)
    return httpx.Response(
        200,
        headers={"content-type": "application/xml"},
        text=f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{entries}</urlset>',
    )


def page(title="Pflegefachkraft", description="Betreuen Sie unsere Gäste."):
    """Serve structured data with fields and links that must stay out of the preview."""
    data = {
        "@type": "JobPosting",
        "title": title,
        "description": description,
        "hiringOrganization": {"name": "Example"},
        "jobLocation": "Bremen",
        "url": "https://other.example.org/?secret",
        "employmentType": "secret",
    }
    return httpx.Response(
        200, html=f'<script type="application/ld+json">{json.dumps(data)}</script>'
    )


def test_owner_preview_saves_nothing(app, client, site):
    """The preview returns a projection of the fetched page and only charges the gate."""
    replies, paths, clock = site
    replies.extend([httpx.Response(404), listing("/jobs/1"), page()])
    response = client.post(ROUTE, json=BODY)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["status"] == "ok" and result["automatic_collection"] is False
    assert result["items"] == [
        {
            "url": SITE + "/jobs/1",
            "title": "Pflegefachkraft",
            "company": "Example",
            "location": "Bremen",
            "description_complete": True,
        }
    ]
    assert "secret" not in response.text and "Betreuen" not in response.text
    assert paths == ["/robots.txt", "/map.xml", "/jobs/1"] and clock.elapsed == 10
    service = app.state.discovery
    assert service.providers.get("sitemap")["runtime"]["total_requests"] == result["requests"] == 3
    for table in ("sources", "jobs", "postings", "collection_runs", "tasks"):
        assert not service.db.all(f"SELECT * FROM {table}")


def test_only_owner_can_preview(client, token, owner_token, agent_token, site):
    """No scoped agent or session missing CSRF may start a test."""
    replies, paths, _ = site
    mcp = McpClient(client, agent_token)
    del client.headers["X-CSRF-Token"]
    assert client.post(ROUTE, json=BODY).json()["error"]["code"] == "csrf"
    for scope in ("interactive", "discovery", "matching"):
        assert (
            client.post(ROUTE, json=BODY, headers=token(scope=scope)["headers"]).status_code == 403
        )
    assert "sources_sitemap_preview" not in {
        tool["name"] for tool in mcp.rpc("tools/list")["tools"]
    }
    assert mcp.call("sources_sitemap_preview", BODY)[1]["code"] == "owner_only"
    assert not paths
    replies.extend([httpx.Response(410), listing()])
    assert client.post(ROUTE, json=BODY, headers=owner_token["headers"]).json()["status"] == "empty"


def test_agent_cannot_call_service(workspace, site):
    """Refuse an agent in the service before validating even the URL."""
    service = DiscoveryService(workspace)
    actor = token_actor("agent", "Synthetic", "agent", "discovery")
    with acting_as(actor), pytest.raises(DomainError) as error:
        service.preview_sitemap(SitemapTest(url="invalid", job_path="/jobs"))
    assert error.value.code == "forbidden"
    assert not site[1]


def test_sitemap_cannot_be_saved_or_run(client, site):
    """Generic sources and the owner preview have disjoint contracts."""
    base = "/api/v1/sources"
    value = {"kind": "sitemap", "url": BODY["url"]}
    for route, body in (
        ("", value),
        ("/preview", value),
        ("/run", {**value, "preview": True}),
        ("/batch", {"items": [value]}),
        ("/sitemap/preview", {**BODY, "enabled": True}),
        ("/sitemap/preview", {**BODY, "job_path": 3}),
        ("/sitemap/preview", {**BODY, "url": SITE + "/?secret"}),
        ("/sitemap/preview", {**BODY, "url": SITE + "/robots.txt"}),
    ):
        response = client.post(base + route, json=body)
        assert response.status_code == 422 and "secret" not in response.text
    assert client.patch(base + "/missing", json={**value, "expected_version": 1}).status_code == 422
    schemas = client.get(base + "/schemas").json()["items"]
    assert "sitemap" not in {schema["kind"] for schema in schemas}
    assert not site[1]


@pytest.fixture
def service(workspace):
    """Use a fresh workspace with the real provider store."""
    return DiscoveryService(workspace)


@pytest.mark.parametrize("reason", ["automation_paused", "recovery_required", "providers_closed"])
@pytest.mark.parametrize("stage", ["robots", "map", "only_detail", "first_detail"])
def test_workspace_holds_propagate(service, site, reason, stage):
    """A hold during the last response matters even without a subsequent request."""
    replies, paths, _ = site
    if stage == "robots":
        final = httpx.Response(200, text="User-agent: *\nDisallow: /map.xml")
        expected = ["/robots.txt"]
    elif stage == "map":
        replies.append(httpx.Response(404))
        final = listing()
        expected = ["/robots.txt", "/map.xml"]
    else:
        jobs = listing("/jobs/1") if stage == "only_detail" else listing("/jobs/1", "/jobs/2")
        replies.extend([httpx.Response(404), jobs])
        final = httpx.Response(200, html="<p>No listing</p>")
        expected = ["/robots.txt", "/map.xml", "/jobs/1"]

    def close():
        """Close the workspace gate while streaming the response."""
        if reason == "automation_paused":
            service.set_automation(True)
        elif reason == "recovery_required":
            with service.db.transaction() as connection:
                operations.enter_recovery(connection, "restore")
        else:
            service.providers.closed = True
        yield final.content

    replies.append(httpx.Response(200, headers=final.headers, content=close()))
    for _ in range(2):
        with pytest.raises(DomainError) as error:
            service.preview_sitemap(SitemapTest(**BODY))
        assert error.value.code == reason
    assert paths == expected


@pytest.mark.parametrize(
    ("url", "status"),
    [
        ("https://jobs.lever.co/secret", "provider_redirect"),
        ("https://www.stepstone.de/secret", "blocked_site"),
    ],
)
def test_provider_refusals_precede_dns(service, site, url, status):
    """Do not disclose a blocked address or charge any provider."""
    result = service.preview_sitemap(SitemapTest(url=url, job_path="/jobs"))
    assert not site[1] and result["requests"] == 0
    assert result["status"] == status and "secret" not in str(result)


def test_pinned_lookup_stops_on_rebinding(service, monkeypatch):
    """Use the real transport down to its dial and count even the refused lookup."""
    open_gate(service, "sitemap")
    address = "93.184.216.34"
    lookups = synthetic_resolver(monkeypatch, {"example.org": [address, address, "127.0.0.1"]})
    stream = Mock()
    stream.start_tls.return_value = stream
    stream.get_extra_info.return_value = None
    xml = listing("/jobs/1", "/jobs/2").content
    stream.read.side_effect = [
        b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n",
        f"HTTP/1.1 200 OK\r\nContent-Type: text/xml\r\nContent-Length: {len(xml)}\r\n\r\n".encode()
        + xml,
    ]
    dial = Mock(return_value=stream)
    monkeypatch.setattr(httpcore.SyncBackend, "connect_tcp", dial)
    result = service.preview_sitemap(SitemapTest(**BODY))
    assert result["status"] == "private_url" and result["requests"] == 3
    assert result["attempted"] == result["unchecked"] == 1
    assert lookups == ["example.org"] * 3
    assert [call.args[0] for call in dial.call_args_list] == [address, address]


@pytest.mark.parametrize(
    ("response", "status"),
    [
        (httpx.Response(302, headers={"Location": SITE + "/secret"}), "robots_unavailable"),
        (httpx.Response(403), "robots_unavailable"),
        (httpx.Response(200, html="secret"), "robots_invalid"),
        (httpx.Response(200, text="User-agent: *\nCrawl-delay: 15"), "robots_pacing"),
        (httpx.Response(200, text="User-agent: *\nDisallow: /map.xml$"), "sitemap_denied"),
    ],
)
def test_unreadable_or_denied_policy_stops_before_map(service, site, response, status):
    """Only an absent policy or an explicit allowance permits reading the map."""
    replies, paths, _ = site
    replies.append(response)
    result = service.preview_sitemap(SitemapTest(**BODY))
    assert paths == ["/robots.txt"] and result["status"] == status
    assert "secret" not in str(result)


@pytest.mark.parametrize(
    ("response", "status"),
    [
        (
            httpx.Response(200, headers={"content-type": "text/xml"}, text="<secret>"),
            "sitemap_unsupported",
        ),
        (httpx.Response(404), "sitemap_unavailable"),
        (listing("/jobs/1?secret"), "unsupported"),
        (listing("/home"), "empty"),
    ],
)
def test_only_valid_empty_listing_is_empty(service, site, response, status):
    """Distinguish a valid listing outside the prefix from rejected or unreadable data."""
    replies, paths, _ = site
    replies.extend([httpx.Response(404), response])
    result = service.preview_sitemap(SitemapTest(**BODY))
    assert result["status"] == status and paths == ["/robots.txt", "/map.xml"]
    assert "secret" not in str(result)


def test_bounded_sample_uses_exact_paths_and_keeps_mixed_results(service, site):
    """Denied paths do not use detail slots. Failed attempts do."""
    replies, paths, clock = site
    replies.extend(
        [
            httpx.Response(200, text="User-agent: *\nDisallow: /jobs/a:b/$"),
            listing(
                "/jobs/map",
                "/jobs/a:b/",
                "/jobs/a%3ab/",
                "/jobs/a%3Ab/",
                "/home",
                "/jobs/2",
                "/jobs/3",
                "/jobs/4",
                "/jobs/5?secret",
            ),
            page("Baker", "Bake bread."),
            httpx.Response(302, headers={"Location": "https://other.example.org/secret"}),
            page("", "a" * 200_001),
        ]
    )
    result = service.preview_sitemap(SitemapTest(url=SITE + "/jobs/map", job_path="/jobs"))
    assert result["status"] == "partial" and "secret" not in str(result)
    assert result["eligible"] == 5 and result["filtered"] == 2 and result["rejected"] == 1
    assert result["attempted"] == 3 and result["requests"] == 5 and clock.elapsed == 20
    assert result["denied"] == result["unchecked"] == result["unavailable"] == 1
    assert paths == ["/robots.txt", "/jobs/map", "/jobs/a%3Ab/", "/jobs/2", "/jobs/3"]
    assert [(item["title"], item["description_complete"]) for item in result["items"]] == [
        ("Baker", True),
        ("", False),
    ]


def test_policy_work_is_bounded(service, site):
    """Never look beyond the first twenty candidates even when they are all denied."""
    replies, paths, _ = site
    replies.extend(
        [
            httpx.Response(200, text="User-agent: *\nDisallow: /jobs/a"),
            listing(*(f"/jobs/a{i}" for i in range(20)), "/jobs/b"),
        ]
    )
    result = service.preview_sitemap(SitemapTest(**BODY))
    assert result["status"] == "denied" and result["denied"] == 20 and result["unchecked"] == 1
    assert not result["attempted"] and paths == ["/robots.txt", "/map.xml"]


@pytest.mark.parametrize(
    ("detail", "status"),
    [
        (httpx.Response(200, html="<p>secret</p>"), "missing"),
        (httpx.Response(200, html=page().text * 2), "missing"),
        (
            httpx.Response(200, html='<script type="application/ld+json">{secret</script>'),
            "missing",
        ),
        (httpx.Response(200, text=page().text), "unsupported"),
        (httpx.Response(206, html=page().text), "unsupported"),
        (
            httpx.Response(200, headers={"Content-Range": "bytes 0-5/100"}, html=page().text),
            "unsupported",
        ),
        (httpx.Response(200, html=page().text.ljust(2_000_001)), "unsupported"),
        (page("\ud800"), "unsupported"),
        (page(description="&#" + "1" * 5000 + ";"), "unsupported"),
        (httpx.Response(503, html=page().text), "unavailable"),
    ],
)
def test_unusable_details_are_not_empty(service, site, detail, status):
    """No fallback from missing, ambiguous or incomplete JobPosting data."""
    replies, _, _ = site
    replies.extend([httpx.Response(404), listing("/jobs/1"), detail])
    result = service.preview_sitemap(SitemapTest(**BODY))
    assert result["status"] == status and result[status] == 1
    assert result["attempted"] == 1 and not result["items"] and "secret" not in str(result)


@pytest.mark.parametrize("status", [429, 503])
def test_throttle_stops_even_when_response_close_fails(service, site, status):
    """Keep earlier successes and the persisted cooldown on a response stream failure."""
    replies, paths, clock = site
    throttled = httpx.Response(status, content=iter(()), headers={"Retry-After": "120"})
    throttled.close = Mock(side_effect=httpx.ReadError("secret"))
    replies.extend(
        [httpx.Response(404), listing("/jobs/1", "/jobs/2", "/jobs/3"), page(), throttled]
    )
    result = service.preview_sitemap(SitemapTest(**BODY))
    assert len(result["items"]) == 1 and result["attempted"] == 2 and result["unchecked"] == 1
    assert result["requests"] == 4 and result["status"] == "provider_cooldown"
    assert result["retry_at"] == clock.stamp(120) and "secret" not in str(result)
    restarted = DiscoveryService(service.workspace)
    deferred = restarted.preview_sitemap(SitemapTest(**BODY))
    assert deferred["status"] == "provider_cooldown" and deferred["requests"] == 0
    runtime = restarted.providers.get("sitemap")["runtime"]
    assert deferred["retry_at"] == runtime["cooldown_until"] == result["retry_at"]
    assert len(paths) == runtime["total_requests"] == 4 and "secret" not in str(runtime)


@pytest.mark.parametrize("enabled", [False, True])
def test_paused_or_long_spacing_defers_without_retry(service, site, enabled):
    """A test never schedules itself or sleeps through a long provider interval."""
    replies, paths, clock = site
    service.update_provider(
        "sitemap",
        policy.ProviderPatch(expected_version=1, enabled=enabled, min_interval_seconds=60),
    )
    replies.append(httpx.Response(404))
    result = service.preview_sitemap(SitemapTest(**BODY))
    assert result["status"] == ("provider_interval" if enabled else "provider_paused")
    assert result["retry_at"] == (clock.stamp(60) if enabled else None)
    assert result["requests"] == len(paths) == int(enabled)
    assert clock.elapsed == 0 and not service.db.all("SELECT * FROM tasks")


def test_cooldown_does_not_shorten_provider_spacing(service, site):
    """A short Retry-After leaves the longer interval in force."""
    replies, paths, clock = site
    service.update_provider(
        "sitemap", policy.ProviderPatch(expected_version=1, min_interval_seconds=60)
    )
    replies.append(httpx.Response(429, headers={"Retry-After": "1"}))
    result = service.preview_sitemap(SitemapTest(**BODY))
    assert result["status"] == "provider_cooldown"
    assert result["retry_at"] == clock.stamp(60)
    assert result["requests"] == 1 and paths == ["/robots.txt"] and clock.elapsed == 0
