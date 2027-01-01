"""Public sitemap addresses and the structured offices behind them."""

import json

import httpx
import pytest

from chai.errors import DomainError
from chai.jobs.collectors import career_sitemap, company
from chai.jobs.discovery.network import HTTP_BUDGET
from discovery_fixtures import mock_http, open_gate

ORIGIN = "https://careers.example.org"


@pytest.mark.parametrize("kind", ["suxess", "typo3"])
@pytest.mark.parametrize("days, first", [(1, [3, 4]), (6, [2, 3])])
def test_city_hints_across_sitemap_visits(
    collection, monkeypatch, discovery_clock, kind, days, first
):
    """A new local link beats a waiting one until its seventh day. Finish both in turns."""
    from chai.jobs.discovery import DiscoveryService
    from chai.jobs.discovery.directory import read_boards
    from jobs.test_collection_runs import run_next
    from jobs.test_managed_sources import confirm, proposal, release

    workspace, service = collection
    monkeypatch.setattr(company, "now", discovery_clock.stamp)
    open_gate(service, kind, "manual")
    board = {
        "kind": kind,
        "name": "Example",
        "cities": ["Bonn"],
        "industries": ["engineering"],
        "board": "careers.example.org/de",
        "provenance": ORIGIN + "/de",
        "reviewed_on": "2027-01-01",
        "limitations": "The sitemap can omit jobs.",
        "max_results": 2,
    }
    if kind == "typo3":
        board.update(sitemap="/sitemap.xml?sitemap=jobs&cHash=" + "a" * 32, sections=["duties"])
    [entry] = read_boards(json.dumps([board]))
    release(monkeypatch, 2, entry)
    confirm(service, proposal(service, kinds=[kind], cities=["Bonn"]))
    cities = ["Bonn", "Bonn", "Essen"]
    separator = "-" if kind == "typo3" else "/"
    opened, lists = [], []

    def serve(request):
        """Even the link naming Essen has a second office in Bonn."""
        path = request.url.path
        if path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /api/\n")
        if path == "/sitemap.xml":
            lists.append(path)
            links = "".join(
                f"<url><loc>{ORIGIN}/de/job/Lead-{city}{separator}{n}</loc></url>"
                for n, city in enumerate(cities)
            )
            return httpx.Response(
                200,
                headers={"content-type": "application/xml"},
                text=f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{links}</urlset>',
            )
        opened.append(int(path.rsplit(separator, 1)[1]))
        return httpx.Response(
            200,
            text="""<script type="application/ld+json">
            {"@type":"JobPosting","title":"Team lead","hiringOrganization":{"name":"Example North"},
             "jobLocation":{"address":{"addressLocality":"Bonn","addressCountry":"DE"}},
             "description":"Lead the design team, plan its work and take responsibility for the workshop budget."}
            </script><section class="duties"><p>Plan the work and lead the team.</p></section>""",
        )

    mock_http(monkeypatch, serve)
    old = run_next(service)
    assert opened == [0, 1]
    discovery_clock.advance(days * 86400)
    cities.extend(["Bonn", "Bonn"])
    service = DiscoveryService(workspace)
    service.schedule_due()
    current = run_next(service)
    assert current["run_id"] != old["run_id"] and opened[2:] == first
    discovery_clock.advance(1)
    done = run_next(service)
    assert done["id"] == current["id"] and done["state"] == "succeeded"
    assert sorted(opened) == list(range(5)) and len(lists) == 2
    assert workspace.list_jobs()["total"] == 5


@pytest.mark.parametrize(
    "route",
    [
        "/api/jobs",
        "/de/newsletter/x",
        "/admin/x",
        "/de/job/%2e%2e/1",
        "/de/job/a%2Fb/1",
        "/de/job/x/1?next=y",
        "/en/job/x/1",
    ],
)
def test_only_public_job_routes_belong_to_the_board(route):
    """Neither an alternate language nor an encoded path changes the reviewed scope."""
    config = {"board": "careers.example.org/de"}
    assert not career_sitemap.allowed(config, ORIGIN + route)
    assert not career_sitemap.allowed(config, "https://other.example.org/de/job/x/1")


@pytest.mark.parametrize("stop", ["robots", "login", "refused", None])
def test_sitemap_hints_never_replace_the_offices(collection, monkeypatch, stop):
    """Prioritize a local slug, then use the real employer and all offices from the ad."""
    _, service = collection
    open_gate(service, "suxess", "manual")
    calls = []
    first = "/de/job/Team-Bonn/2"
    second = "/de/job/Team/1"

    def serve(request):
        """Return a sitemap with one misleading link and one secondary office."""
        path = request.url.path
        calls.append(path)
        if path == "/robots.txt":
            return httpx.Response(
                200, text="User-agent: *\nDisallow: " + (first if stop == "robots" else "/api/")
            )
        if path == "/sitemap.xml":
            links = "".join(
                f"<url><loc>{ORIGIN}{link}</loc></url>" for link in (second, first, "/de/job/X/3")
            )
            return httpx.Response(
                200,
                headers={"content-type": "application/xml"},
                text=f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{links}</urlset>',
            )
        if stop == "login":
            return httpx.Response(200, text='<input type="password">')
        if stop == "refused":
            return httpx.Response(403, headers={"content-encoding": "br"})
        job = {
            "@type": "JobPosting",
            "title": "Team lead",
            "hiringOrganization": {"name": "Example West"},
            "datePosted": "2026-10-12",
            "description": "Lead a team of designers and plan the work for the coming year. " * 5,
            "jobLocation": [
                {"address": {"addressLocality": city, "addressCountry": "DE"}}
                for city in (["Essen"] if path == first else ["Essen", "Bonn"])
            ],
        }
        return httpx.Response(
            200, text=f'<script type="application/ld+json">{json.dumps(job)}</script>'
        )

    mock_http(monkeypatch, serve)
    source = {
        "kind": "suxess",
        "name": "Example Group",
        "config": {
            "board": "careers.example.org/de",
            "max_results": 2,
            "filters": {"only_cities": ["Bonn"]},
        },
        "checkpoint": {},
        "opened": {},
    }
    token = HTTP_BUDGET.set(service.http_budget("suxess"))
    try:
        if stop:
            with pytest.raises(DomainError) as caught:
                company.collect(source, None, str)
            assert caught.value.code == ("robots_denied" if stop == "robots" else "provider_access")
            assert calls == ["/robots.txt", "/sitemap.xml"] + ([] if stop == "robots" else [first])
            return
        [job] = company.collect(source, None, str)
    finally:
        HTTP_BUDGET.reset(token)
    assert calls == ["/robots.txt", "/sitemap.xml", first, second]
    assert job["company"] == "Example West"
    assert job["location"] == "Essen, DE; Bonn, DE"
    assert job["metadata"]["date_posted"] == "2026-10-12"
    assert source["listed_keys"] is None
    assert source["checkpoint"]["postponed_descriptions"] == 1


@pytest.mark.parametrize(
    "redirect",
    [
        None,
        "/login",
        "https://other.example.org/login",
        "https://sso.example.org/",
        "/access/OAuth/",
        "https://other.example.org/?screen=oauth2",
        "/openid",
        "/start?SAML=true",
        "/%61uth",
    ],
)
def test_reviewed_sections_replace_the_teaser_across_batches(collection, monkeypatch, redirect):
    """Resume at the next ad, keeping only pages with every required section."""
    from chai.jobs.collectors import policy

    _, service = collection
    open_gate(service, "typo3", "manual")
    if not redirect:
        monkeypatch.setattr(policy, "REQUEST_BATCH_SIZE", 3)
    sitemap = "/sitemap.xml?sitemap=jobs&cHash=" + "a" * 32
    config = {
        "board": "careers.example.org/open/roles",
        "sitemap": sitemap,
        "sections": ["intro", "duties"],
        "filters": {"only_cities": ["Bonn"]},
        "max_results": 150,
    }
    source = {"kind": "typo3", "name": "Example", "config": config, "checkpoint": {}, "opened": {}}
    assert not career_sitemap.allowed(config, ORIGIN + sitemap + "&page=2")
    assert not career_sitemap.allowed(config, ORIGIN + "/open/roles/job/../apply-2")
    calls = []

    def serve(request):
        """Leave out a section, both bodies or one body before serving a complete ad."""
        path = request.url.raw_path.decode()
        calls.append(path)
        if path == "/robots.txt":
            return httpx.Response(
                200,
                text="User-agent: *\nDisallow: /*cHash\nAllow: /sitemap.xml?sitemap=*&cHash=*\n",
            )
        if path == sitemap:
            links = "".join(
                f"<url><loc>{ORIGIN}/open/roles/job/shop-lead-{n}</loc></url>" for n in [1, 2, 3, 4]
            )
            return httpx.Response(
                200,
                headers={"content-type": "application/xml"},
                text=f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{links}</urlset>',
            )
        if redirect:
            return httpx.Response(302, headers={"Location": redirect})
        number = path.rsplit("-", 1)[1]
        intro = "" if number == "2" else "<p>Run the shop.</p>"
        duties = "<p>Plan the work.</p>" if number == "4" else ""
        if number != "1":
            duties = f'<section class="duties"><h3>Tasks</h3>{duties}</section>'
        return httpx.Response(
            200,
            text="""<script type="application/ld+json">
             {"@type":"JobPosting","title":"Shop &amp; team lead","description":"An introduction...",
             "hiringOrganization":{"name":"Example North"},"datePosted":"2026-11-02",
             "jobLocation":{"address":{"addressLocality":"Bonn","addressCountry":"DE"}}}
             </script>"""
            + f'<div class="intro"><h2><strong>Role</strong></h2>{intro}</div>'
            + duties
            + "<footer>More jobs</footer>",
        )

    mock_http(monkeypatch, serve)
    with HTTP_BUDGET.set(service.http_budget("typo3")):
        assert company.collect(source, None, str) == []
    if redirect:
        assert source["collection_error"].code == "provider_redirect"
        assert calls == ["/robots.txt", sitemap, "/open/roles/job/shop-lead-1"]
        assert list(source["opened"]) == ["typo3:careers.example.org/open/roles:1"]
        return
    assert source["collection_error"].code == "collection_batch"
    assert not source["checkpoint"]["complete"]
    with HTTP_BUDGET.set(service.http_budget("typo3")):
        jobs = company.collect(source, None, str)
    assert source["checkpoint"]["complete"]
    assert source["checkpoint"]["unavailable_descriptions"] == 3
    [job] = jobs
    assert calls == [
        "/robots.txt",
        sitemap,
        "/open/roles/job/shop-lead-1",
        "/open/roles/job/shop-lead-2",
        "/open/roles/job/shop-lead-3",
        "/open/roles/job/shop-lead-4",
    ]
    assert job["title"] == "Shop & team lead"
    assert job["posting"] == "Role\n\nRun the shop.\n\nTasks\n\nPlan the work."
    assert job["metadata"]["external_id"] == "4"
    assert job["metadata"]["date_posted"] == "2026-11-02"


@pytest.mark.parametrize("kind", ["suxess", "typo3"])
@pytest.mark.parametrize("first_redirect, saved", [(False, False), (True, False), (True, True)])
def test_sitemap_resume_keeps_good_ads_without_counting_them_as_missing(
    collection, monkeypatch, kind, first_redirect, saved
):
    """Both readers resume across batches and never fetch another host."""
    from chai.jobs.collectors import policy

    _, service = collection
    open_gate(service, kind, "manual")
    monkeypatch.setattr(policy, "REQUEST_BATCH_SIZE", 3)
    board = "careers.example.org/de"
    paths = [f"/de/job/workshop{'-' if kind == 'typo3' else '/'}{n}" for n in (1, 2)]
    config = {"board": board, "filters": {"only_cities": ["Bonn"]}, "max_results": 150}
    if kind == "typo3":
        config.update(sitemap="/sitemap.xml?sitemap=jobs&cHash=" + "a" * 32, sections=["duties"])
    listing = career_sitemap.listing_url(config)
    calls = []

    def serve(request):
        """Two ad links, of which the first may have moved."""
        assert request.url.host == "careers.example.org"
        url = str(request.url)
        calls.append(url)
        if url.endswith("/robots.txt"):
            return httpx.Response(200, text="User-agent: *\nDisallow: /apply\n")
        if url == listing:
            links = "".join(f"<url><loc>{ORIGIN}{path}</loc></url>" for path in paths)
            return httpx.Response(
                200,
                headers={"content-type": "application/xml"},
                text=f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{links}</urlset>',
            )
        if first_redirect and request.url.path == paths[0]:
            return httpx.Response(
                308, headers={"Location": "https://other.example.org/de/job/accounts-author/1"}
            )
        assert request.url.path in paths
        return httpx.Response(
            200,
            text="""
            <title>Accounts manager</title><script type="application/ld+json">
            {"@type":"JobPosting","title":"Workshop lead","description":"Run the workshop.",
             "hiringOrganization":{"name":"Example Group"},
             "jobLocation":{"address":{"addressLocality":"Bonn","addressCountry":"DE"}}}
            </script><section class="duties"><p>Run the workshop.</p></section>
        """,
        )

    mock_http(monkeypatch, serve)
    source = {"kind": kind, "name": "Example", "config": config, "checkpoint": {}, "opened": {}}
    known = {f"{kind}:{board}:{n}": {} for n in (1, 2)} if saved else {}
    with HTTP_BUDGET.set(service.http_budget(kind)):
        first = company.collect(source, None, str, known=known)
    assert source["collection_error"].code == "collection_batch"
    assert len(first) == int(not first_redirect)
    assert source["skipped_ads"] == int(first_redirect)
    known.update({ad["source_key"]: {} for ad in first})
    with HTTP_BUDGET.set(service.http_budget(kind)):
        [second] = company.collect(source, None, str, known=known)
    assert second["url"] == ORIGIN + paths[1]
    assert source["checkpoint"]["complete"]
    assert source["checkpoint"]["unavailable_descriptions"] == int(first_redirect)
    assert calls == [ORIGIN + "/robots.txt", listing, *(ORIGIN + path for path in paths)]
