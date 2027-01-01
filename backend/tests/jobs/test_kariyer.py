"""Public Kariyer searches through the shared gate, with invented replies."""

import json

import httpx
import pytest

from chai.errors import DomainError
from chai.jobs.collectors import eleman, kariyer
from chai.jobs.discovery import SourcePreview
from discovery_fixtures import mock_http, open_gate

SEARCH = {
    "query": "Yazılım Mühendisi",
    "location": "İzmir",
    "country": "türkiye",
    "providers": ["kariyer"],
}
PATH = "/is-ilanlari/izmir-yazilim+muhendisi"
AD = "/is-ilani/ornek-yazilim-muhendisi-12345"
ROBOTS = "User-agent: *\nDisallow: /filtre\n"
LIST = f"""<html><head><link rel="canonical" href="{kariyer.ROOT}{PATH}"></head><body>
<h1 class="search-result">İzmir Yazılım Mühendisi İş İlanları</h1>
<a class="k-ad-card radius" href="{AD}">İzmir · 3 days since last update</a>
</body></html>"""
DETAIL = f"""<html><head><link rel="canonical" href="{kariyer.ROOT}{AD}">
<script type="application/ld+json">{{"@type":"JobPosting","dateModified":"2026-03-19"}}</script>
</head><body><h1 class="title"><div class="job-title">Yazılım Mühendisi</div></h1>
<a class="company-name-hover">Örnek</a><div class="company-location">İzmir</div>
<span class="date-text">3 gün önce güncellendi</span>
<div class="job-detail-container-description">Maintain the public reports service.</div>
</body></html>"""


@pytest.mark.parametrize(
    ("response", "error"),
    [
        (LIST.replace("İzmir Yazılım Mühendisi", "İzmir"), "did not show the words"),
        (LIST.replace("İzmir Yazılım Mühendisi", "Yazılım Mühendisi"), "did not show the words"),
        (LIST.replace(PATH, "/is-ilanlari/izmir"), "did not show the words"),
        (
            LIST.replace("İzmir Yazılım", "<span hidden>İzmir </span>Yazılım"),
            "did not show the words",
        ),
        (
            LIST.replace(
                '<h1 class="search-result">', '<section hidden><h1 class="search-result">'
            ).replace("</h1>", "</h1></section>"),
            "did not show the words",
        ),
        (LIST.removesuffix("</body></html>"), "could not read the full page"),
        (LIST.replace("k-ad-card radius", "k-ad-card sponsored"), "no ads it could read"),
    ],
)
def test_missing_scope_or_partial_list_never_opens_details(
    collection, monkeypatch, response, error
):
    """Stop when the site stops proving the requested city and words."""
    _, service = collection
    open_gate(service, "kariyer")
    calls = []

    def send(request):
        """Keep the request list to prove that no detail was opened."""
        calls.append(request.url.path)
        return httpx.Response(200, text=ROBOTS if request.url.path == "/robots.txt" else response)

    mock_http(monkeypatch, send)
    result = service.preview_source(SourcePreview(kind="sites", config=SEARCH))
    assert calls == ["/robots.txt", PATH]
    assert not result["items"]
    assert error in str(result["diagnostics"])


def test_open_scoped_full_ad_without_inventing_publication(collection, monkeypatch):
    """Use the verified city route and read the complete detail through the gate."""
    _, service = collection
    open_gate(service, "kariyer")
    pages = {"/robots.txt": ROBOTS, PATH: LIST, AD: DETAIL}
    calls = []

    def send(request):
        """Serve precisely the public fixtures through the real request gate."""
        calls.append(request.url.path)
        return httpx.Response(200, text=pages[request.url.path])

    mock_http(monkeypatch, send)
    result = service.preview_source(SourcePreview(kind="sites", config=SEARCH))
    assert calls == ["/robots.txt", PATH, AD]
    assert len(result["items"]) == 1
    item = kariyer.detail(DETAIL, kariyer.ROOT + AD)
    assert item["posting"] == "Maintain the public reports service."
    assert not item["metadata"].get("date_posted")
    date = kariyer.detail(DETAIL.replace("dateModified", "datePosted"), kariyer.ROOT + AD)
    assert date["metadata"]["date_posted"] == "2026-03-19"


@pytest.mark.parametrize("target", ["/robots.txt", AD])
def test_access_check_persists_across_preview_retries(collection, monkeypatch, target):
    """Keep the provider stopped after either a robot check or a login redirect."""
    _, service = collection
    open_gate(service, "kariyer")
    calls = []

    def send(request):
        """Return the access check and refuse any later requests."""
        path = request.url.path
        calls.append(path)
        if path == target == "/robots.txt":
            return httpx.Response(200, text='<div class="g-recaptcha"></div>')
        if path == target:
            return httpx.Response(302, headers={"Location": "/login"})
        return httpx.Response(200, text=ROBOTS if path == "/robots.txt" else LIST)

    mock_http(monkeypatch, send)
    preview = SourcePreview(kind="sites", config=SEARCH)
    assert not service.preview_source(preview)["items"]
    assert not service.providers.get("kariyer")["policy"]["enabled"]
    assert not service.preview_source(preview)["items"]
    assert calls == (["/robots.txt"] if target == "/robots.txt" else ["/robots.txt", PATH, AD])


@pytest.mark.parametrize(
    ("records", "expected"),
    [
        ([{"url": "/is-ilani/other-456"}], None),
        ([{"identifier": {"value": "12345"}}], "2026-03-19"),
        ([{"url": AD}], "2026-03-19"),
        ([{"mainEntityOfPage": {"@id": AD}}], "2026-03-19"),
        ([{"mainEntityOfPage": {"@id": "/is-ilani/other-456"}}], None),
        ([{"url": AD, "identifier": "456"}], None),
        ([{}, {"identifier": "456"}], None),
        ([{}, {"identifier": "12345"}], "2026-03-19"),
        ([{"url": AD}, {"identifier": "12345"}], None),
    ],
)
def test_publication_date_belongs_to_the_ad(records, expected):
    """Use a matching record or a sole anonymous record, never a conflicting date."""
    data = [{"@type": "JobPosting", "datePosted": "2026-03-19"} | row for row in records]
    body = DETAIL.replace(
        '{"@type":"JobPosting","dateModified":"2026-03-19"}', json.dumps({"@graph": data})
    )
    assert kariyer.detail(body, kariyer.ROOT + AD)["metadata"].get("date_posted") == expected


@pytest.mark.parametrize("portal", [eleman, kariyer])
@pytest.mark.parametrize("search", [False, True])
def test_robots_denial_stops_only_a_search(collection, monkeypatch, portal, search):
    """Persist a search refusal without pausing a portal for a pasted ad."""
    _, service = collection
    provider = portal.__name__.rsplit(".", 1)[-1]
    open_gate(service, provider)
    calls = []

    def send(request):
        """Supply the disallow rule and reject any attempt to open the ad."""
        calls.append(request.url.path)
        assert request.url.path == "/robots.txt"
        return httpx.Response(200, text="User-agent: *\nDisallow: /is-ilani/\n")

    mock_http(monkeypatch, send)
    with pytest.raises(DomainError) as refusal:
        portal.read_page(portal.ROOT + AD, service.http_budget(provider), search=search)
    assert refusal.value.code == ("provider_access" if search else "robots_denied")
    assert service.providers.get(provider)["policy"]["enabled"] is not search
    assert calls == ["/robots.txt"]
