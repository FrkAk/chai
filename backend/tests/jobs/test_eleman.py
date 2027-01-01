"""Public Eleman.net searches through the shared gate, with invented pages."""

import httpx
import pytest

from chai.jobs.collectors import eleman
from chai.jobs.collectors.sites import SitesConfig
from chai.jobs.discovery import DiscoveryService, SourceCreate, SourcePreview
from discovery_fixtures import mock_http, open_gate
from jobs.test_collection_runs import run_next
from jobs.test_fetching import job, page

SEARCH = {
    "query": "İş Güvenliği",
    "location": "İzmir",
    "country": "türkiye",
    "providers": ["eleman"],
}
ROBOTS = "User-agent: *\nDisallow: /*?t=*\n"
URL = "https://www.eleman.net/is-ilani/uzman-i"
LIST = f"""<html><body>
<input id="aranan-kelime" value="İş Güvenliği"><input id="sehir2_page" value="İzmir">
<span class="ysecim">İş Güvenliği</span><span class="ysecim">İzmir</span>
<div id="ilan_id_1"><a href="{URL}1">First</a></div>
<div id="ilan_id_1"><a href="{URL}1">Again</a></div>
<div id="ilan_id_2"><a href="{URL}2">Next</a></div></body></html>"""
VISIBLE = f"""<html><head><link rel="canonical" href="{URL}1">
<script type="application/ld+json">{{"@type":"JobPosting","description":"broken
json","dateModified":"2026-01-19"}}</script></head><body>
<h1><span class="u-text-ilan-baslik">Uzman</span>
<span class="u-text-ilan-altbaslik">Örnek</span></h1>
<div class="c-box__header"><div class="u-font-size-sm u-gap-right-medium">
<span class="notranslate">İzmir</span></div></div>
<div class="d-information"><div class="u-font-size-sm">Check equipment at the factory.</div></div>
</body></html>"""


def test_resume_at_second_detail(collection, monkeypatch, discovery_clock):
    """Keep the first ad, the site's rules and the wait across a restart."""
    workspace, service = collection
    open_gate(service, "eleman")
    calls = []

    def send(request):
        """Refuse the second ad once."""
        calls.append(request.url.path)
        if len(calls) == 1:
            return httpx.Response(200, text=ROBOTS)
        if len(calls) == 2:
            assert dict(request.url.params) == {"aranan": SEARCH["query"], "arandi": "e"}
            return httpx.Response(200, text=LIST)
        if len(calls) == 3:
            return httpx.Response(200, text=VISIBLE)
        if len(calls) == 4:
            return httpx.Response(429, headers={"Retry-After": "120"})
        return httpx.Response(
            200,
            text=page(job(), f'<link rel="canonical" href="{URL}2">').replace(
                "</html>", "<body></body></html>"
            ),
        )

    mock_http(monkeypatch, send)
    saved = service.create_source(SourceCreate(name="Uzman", kind="sites", config=SEARCH))
    service.queue_collection(saved["id"])
    interrupted = run_next(service)
    assert interrupted["state"] == "queued"
    assert interrupted["result"]["pending_descriptions"] == 1
    assert workspace.list_jobs()["total"] == 1
    service = DiscoveryService(workspace)
    assert service.claim_task("worker") is None
    discovery_clock.advance(121)
    done = run_next(service)
    assert done["state"] == "succeeded" and done["result"]["created"] == 2
    assert calls == [
        "/robots.txt",
        "/is-ilanlari/izmir",
        "/is-ilani/uzman-i1",
        "/is-ilani/uzman-i2",
        "/is-ilani/uzman-i2",
    ]


def test_visible_text_and_publication():
    """Only datePosted can supply a date when JSON contains a literal newline."""
    item = eleman._detail(VISIBLE, URL + "1")
    assert item["metadata"]["date_posted"] is None
    assert (item["title"], item["company"], item["location"]) == ("Uzman", "Örnek", "İzmir")
    assert item["posting"] == "Check equipment at the factory."
    dated = VISIBLE.replace("dateModified", "datePosted")
    assert eleman._detail(dated, URL + "1")["metadata"]["date_posted"] == "2026-01-19"


@pytest.mark.parametrize(
    ("status", "body", "paused"),
    [
        (403, "", True),
        (200, "<title>Sign in</title>", True),
        (200, '<div class="g-recaptcha"></div>', True),
        (200, '<div class="cf-turnstile"></div>', True),
        (206, LIST, False),
        (200, LIST[:-15], False),
        (200, LIST.replace("İzmir", "Ankara"), False),
        (200, LIST.replace("İş Güvenliği", ""), False),
        (200, LIST.replace("uzman-i2", "uzman-i3"), False),
    ],
)
def test_bad_list_stops_before_details(collection, monkeypatch, status, body, paused):
    """Do not visit any ad on a broken, refused or widened list."""
    _, service = collection
    open_gate(service, "eleman")
    replies = iter([httpx.Response(200, text=ROBOTS), httpx.Response(status, text=body)])
    mock_http(monkeypatch, lambda request: next(replies))
    result = service.preview_source(SourcePreview(kind="sites", config=SEARCH))
    assert not result["items"] and result["diagnostics"][0]["state"] == "error"
    assert service.providers.get("eleman")["runtime"]["requests_day"] == 2
    assert service.providers.get("eleman")["policy"]["enabled"] is not paused


@pytest.mark.parametrize("path", ["/is-ilanlari/", "/is-ilani/"])
def test_rules_cover_lists_and_details(collection, monkeypatch, path):
    """Never open the forbidden page, even from a cached search."""
    _, service = collection
    open_gate(service, "eleman")
    replies = iter(
        [httpx.Response(200, text=ROBOTS + "Disallow: " + path), httpx.Response(200, text=LIST)]
    )
    mock_http(monkeypatch, lambda request: next(replies))
    result = service.preview_source(SourcePreview(kind="sites", config=SEARCH))
    assert "does not allow" in result["diagnostics"][0]["message"]
    assert service.providers.get("eleman")["runtime"]["requests_day"] == (
        1 if path == "/is-ilanlari/" else 2
    )


@pytest.mark.parametrize(
    "changes", [{"country": "austria"}, {"location": ""}, {"location": "Türkiye"}]
)
def test_city_required(changes):
    """A search must name a city in Türkiye."""
    with pytest.raises(ValueError, match="city"):
        SitesConfig.model_validate({**SEARCH, **changes})


def test_cut_detail_keeps_the_saved_ad(collection, monkeypatch, discovery_clock):
    """Refresh expired rules and stop before a broken replacement can change a job."""
    workspace, service = collection
    open_gate(service, "eleman")
    replies = iter(
        httpx.Response(200, text=body)
        for body in (ROBOTS, LIST, VISIBLE, ROBOTS, LIST, VISIBLE[:-15])
    )
    mock_http(monkeypatch, lambda request: next(replies))
    saved = service.create_source(
        SourceCreate(name="Uzman", kind="sites", config={**SEARCH, "results_wanted": 1})
    )
    service.queue_collection(saved["id"])
    assert run_next(service)["state"] == "succeeded"
    before = workspace.get_job(workspace.list_jobs()["items"][0]["id"])
    # The gate clock moves separately from the wall clock used for publication dates.
    workspace.db.execute(
        "UPDATE posting_details SET checked_at='2000-01-01' WHERE identity='eleman:1'"
    )
    discovery_clock.advance(86401)
    service.queue_collection(saved["id"])
    assert run_next(service)["state"] == "failed"
    assert workspace.get_job(before["id"]) == before
    assert next(replies, None) is None


@pytest.mark.parametrize("robots", [True, False])
def test_access_stop_survives_restart(collection, monkeypatch, robots):
    """A challenge instead of rules or a redirected detail must stop future visits."""
    workspace, service = collection
    open_gate(service, "eleman")
    replies = iter(
        [httpx.Response(200, html='<div class="g-recaptcha"></div>')]
        if robots
        else [
            httpx.Response(200, text=ROBOTS),
            httpx.Response(200, text=LIST),
            httpx.Response(302, headers={"Location": "/login"}),
        ]
    )
    mock_http(monkeypatch, lambda request: next(replies))
    preview = SourcePreview(kind="sites", config=SEARCH)
    assert "Resume" in service.preview_source(preview)["diagnostics"][0]["message"]
    again = DiscoveryService(workspace)
    assert "Resume" in again.preview_source(preview)["diagnostics"][0]["message"]
    assert not again.providers.get("eleman")["policy"]["enabled"]


def test_complete_page_without_cards(collection, monkeypatch):
    """Do not claim a complete page was cut or treat it as an empty result."""
    _, service = collection
    open_gate(service, "eleman")
    body = LIST.partition("<div")[0] + "</body></html>"
    replies = iter([httpx.Response(200, text=ROBOTS), httpx.Response(200, text=body)])
    mock_http(monkeypatch, lambda request: next(replies))
    result = service.preview_source(SourcePreview(kind="sites", config=SEARCH))
    assert result["diagnostics"][0]["state"] == "error"
    assert (
        result["diagnostics"][0]["message"]
        == "Chai found no ads it could read. Check the search on Eleman.net."
    )
