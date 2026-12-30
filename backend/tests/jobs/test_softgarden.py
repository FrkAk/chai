"""Softgarden boards list locations before the first ad is opened."""

import gzip
import json

import httpx
import pytest

from chai.jobs.discovery import SourceCreate, SourceTest
from discovery_fixtures import mock_http, open_gate

PRO = "https://example.career.softgarden.de"
FEED = PRO + "/jobs.feed.json"
HOME = "https://example.softgarden.io"
LIST = HOME + "/en/vacancies"
FIRST = HOME + "/job/1/Cook?l=en"
SECOND = HOME + "/job/2/Cook?l=en"


def listing(ids=(1, 2)):
    """Two translations share a posting number."""
    rows = ""
    for number in ids:
        city = "Bonn" if number == 1 else "Berlin"
        for language in ("en", "de"):
            rows += (
                '<div class="matchElement"><div class="title">'
                f'<a href="../job/{number}/Cook?l={language}">Cook</a></div>'
                f'<span class="location-view-item">{city}</span></div>'
            )
    return (
        f"<ul>{rows}</ul><script>complete_job_id_list = jobs_selected = {json.dumps(ids)}</script>"
    )


def page(city, date=None):
    """An ad has text even if its date is missing."""
    data = {
        "@type": "JobPosting",
        "title": "Cook",
        "jobLocation": city,
        "datePosted": date,
        "description": "Prepare lunch for the team in our kitchen and plan the weekly menu.",
    }
    return httpx.Response(
        200, html=f'<script type="application/ld+json">{json.dumps(data)}</script>'
    )


@pytest.fixture
def site(collection, monkeypatch):
    """Answer only the public list and the ads named in it."""
    open_gate(collection[1], "softgarden")
    answers = {
        HOME + "/robots.txt": httpx.Response(200, text="User-agent: *\nAllow: /"),
        LIST: httpx.Response(200, html=listing()),
        FIRST: page("Bonn", "2026-02-05"),
        SECOND: page("Berlin"),
    }
    calls = []

    def send(request):
        """Keep the request order for assertions."""
        calls.append(str(request.url))
        return answers[calls[-1]]

    mock_http(monkeypatch, send)
    return answers, calls


def check(service, source):
    """Run one queued company check."""
    service.queue_collection(source["id"])
    task = service.claim_task("test", kind="collect")
    service.run_task(task, "test")
    return service.get_task(task["id"])


def test_softgarden_ad_selects_the_board_and_filters_before_details(collection, site):
    """The preview opens only matching jobs, once per number."""
    answers, calls = site
    answers[LIST] = httpx.Response(
        200, headers={"content-encoding": "gzip"}, content=iter([gzip.compress(listing().encode())])
    )
    result = collection[1].preview_source(SourceTest(url=FIRST, filters={"locations": ["Berlin"]}))
    assert calls == [HOME + "/robots.txt", LIST, SECOND], result["diagnostics"]
    assert result["kind"] == "softgarden" and result["on_list"] == 2
    assert result["items"][0]["posting"].startswith("Prepare lunch")
    assert result["items"][0]["metadata"]["date_posted"] is None


def test_a_complete_list_reuses_recent_text_and_tracks_missing_jobs(collection, site):
    """Only a complete nonempty listing establishes that a posting disappeared."""
    ws, service = collection
    answers, calls = site
    source = service.create_source(SourceCreate(url=LIST, name="Example"))
    assert check(service, source)["result"]["created"] == 2
    assert any(item["metadata"]["date_posted"] == "2026-02-05" for item in ws.list_jobs()["items"])
    answers[LIST] = httpx.Response(200, html=listing([1]))
    assert check(service, source)["result"]["unlisted"] == 1
    assert calls.count(FIRST) == 1 and calls.count(SECOND) == 1


@pytest.mark.parametrize(
    "body",
    [
        listing([]),
        listing().replace("/job/2/", "/job//"),
        listing().split("<script>")[0],
        "<title>Sign in</title>",
    ],
)
def test_a_partial_or_restricted_list_stops_before_details(collection, site, body):
    """A missing number, count or page cannot close jobs."""
    workspace, service = collection
    answers, calls = site
    source = service.create_source(SourceCreate(name="Example", url=LIST))
    assert check(service, source)["result"]["created"] == 2
    calls.clear()
    answers[LIST] = httpx.Response(200, html=body)
    assert check(service, source)["state"] == "failed"
    assert calls == [HOME + "/robots.txt", LIST]
    assert workspace.list_jobs()["total"] == 2
    assert workspace.list_jobs(signal="no_longer_listed")["total"] == 0
    calls.clear()
    result = service.preview_source(SourceTest(url=LIST))
    assert result["diagnostics"][0]["state"] == "error"
    assert calls == [HOME + "/robots.txt", LIST]


@pytest.mark.parametrize("stop", ["robots", "captcha", 403, 429])
def test_the_first_refusal_stops_the_check(collection, site, stop):
    """Never open the next posting after a refusal."""
    answers, calls = site
    if stop == "robots":
        answers[HOME + "/robots.txt"] = httpx.Response(200, text="User-agent: *\nDisallow: /job/")
    elif stop == "captcha":
        answers[FIRST] = httpx.Response(200, html="<title>Captcha</title>")
    else:
        answers[FIRST] = httpx.Response(stop)
    result = collection[1].preview_source(SourceTest(url=LIST))
    assert result["diagnostics"][0]["state"] in ("error", "deferred")
    assert calls == [HOME + "/robots.txt", LIST] + ([] if stop == "robots" else [FIRST])


def test_a_check_continues_after_a_pause(collection, site, discovery_clock):
    """Resume at the outstanding detail without repeating the listing or first ad."""
    _, service = collection
    answers, calls = site
    answers[SECOND] = httpx.Response(429, headers={"retry-after": "70"})
    source = service.create_source(SourceCreate(url=LIST, name="Example"))
    task = check(service, source)
    assert task["state"] == "queued" and task["result"]["created"] == 1
    discovery_clock.advance(90)
    answers[SECOND] = page("Berlin")
    service.run_task(service.claim_task("test", kind="collect"), "test")
    assert service.get_task(task["id"])["state"] == "succeeded"
    assert calls == [HOME + "/robots.txt", LIST, FIRST, SECOND, SECOND]


def test_a_city_behind_the_count_matches_before_opening_the_ad(collection, site):
    """The location data names the offices hidden behind the list's +1."""
    answers, calls = site
    markers = r"""<script>SG.allJobLocations.push({postingId: 1, geoName: 'Bonn'});
    SG.allJobLocations.push({postingId: 1, geoName: '12\x20K\u00f6l\x6e'});</script>"""
    answers[LIST] = httpx.Response(200, html=listing().replace("Bonn", "Bonn,") + markers)
    result = collection[1].preview_source(SourceTest(url=LIST, filters={"locations": ["Köln"]}))
    assert calls == [HOME + "/robots.txt", LIST, FIRST]
    assert "Köln" in result["items"][0]["location"]


async def test_single_ad_uses_the_same_rules(collection, site):
    """The owner can still import one job without reading its board."""
    from chai.jobs.fetching import read_posting

    answers, calls = site
    result = await read_posting(FIRST, collection[1])
    assert result["metadata"]["date_posted"] == "2026-02-05"
    assert calls == [HOME + "/robots.txt", FIRST]
    answers[HOME + "/robots.txt"] = httpx.Response(200, text="User-agent: *\nDisallow: /job/")
    assert not (await read_posting(SECOND, collection[1])).get("posting")
    assert SECOND not in calls


@pytest.mark.parametrize(
    ("base", "board", "allowed", "refused"),
    [
        (
            HOME,
            "example",
            ["/robots.txt", "/de/vacancies", "/job/1/Cook?l=de"],
            ["https://other.softgarden.io/job/1/Cook"],
        ),
        (
            PRO,
            "example.career.softgarden.de",
            ["/robots.txt", "/jobs.feed.json"],
            [FIRST, PRO + "/jobs/1/Cook/", "https://other.career.softgarden.de/jobs.feed.json"],
        ),
    ],
)
def test_reviewed_board_stays_on_public_jobs_of_one_employer(base, board, allowed, refused):
    """Only the employer's public list, rules and ad pages belong to this selection."""
    from chai.errors import DomainError
    from chai.jobs.discovery.directory import checked_directory, read_boards
    from chai.jobs.discovery.managed import require_destination

    item = {
        "kind": "softgarden",
        "board": board,
        "name": "Example",
        "cities": ["Berlin"],
        "industries": ["cooking"],
        "provenance": "https://example.org/careers",
        "reviewed_on": "2026-12-30",
        "limitations": "A posting can name several offices.",
    }
    directory = checked_directory(revision=1, items=read_boards(json.dumps([item])))
    source = directory.items[0].resolve({"DE": ["Berlin"]})
    for path in allowed:
        require_destination(source, "GET", base + path)
    for url in (base + "/apply/1", base + "/de/widgets/list", base + "/api/jobs", *refused):
        with pytest.raises(DomainError):
            require_destination(source, "GET", url)


def feed(numbers=(1, 2)):
    """Each feed entry contains one complete JobPosting."""
    entries = []
    for number in numbers:
        item = {
            "@type": "JobPosting",
            "identifier": {"value": number},
            "url": f"{PRO}/jobs/{number}/Cook/",
            "title": "Cook",
            "jobLocation": {"address": {"addressLocality": "Berlin" if number == 1 else "Bonn"}},
            "description": "<p>Plan the weekly menu and prepare lunch.</p>",
            "hiringOrganization": {"name": "Example Kitchen"},
            "datePosted": "2026-03-04" if number == 1 else None,
        }
        entries.append({"@type": "DataFeedItem", "item": item})
    return {"@type": "DataFeed", "numberOfItems": len(entries), "dataFeedElement": entries}


def test_pro_preview_and_collection_use_only_the_feed(collection, site):
    """The ad URL identifies the board. No detail page is needed."""
    _, service = collection
    answers, calls = site
    answers[PRO + "/robots.txt"] = httpx.Response(200, text="User-agent: *\nAllow: /")
    answers[FEED] = httpx.Response(
        200,
        headers={"content-encoding": "gzip"},
        content=iter([gzip.compress(json.dumps(feed()).encode())]),
    )
    result = service.preview_source(
        SourceTest(url=PRO + "/jobs/1/Cook/", filters={"locations": ["Berlin"]})
    )
    assert calls == [PRO + "/robots.txt", FEED]
    assert result["kind"] == "softgarden" and result["listed"] == 1
    assert result["full_request_estimate"]["total"] == 2
    (job,) = result["items"]
    assert job["company"] == "Example Kitchen" and job["location"] == "Berlin"
    assert job["posting"] == "Plan the weekly menu and prepare lunch."
    assert job["metadata"]["date_posted"] == "2026-03-04"
    answers[FEED] = httpx.Response(200, json=feed())
    source = service.create_source(SourceCreate(name="Example", url=PRO))
    assert check(service, source)["result"]["created"] == 2
    answers[FEED] = httpx.Response(200, json=feed([1]))
    assert check(service, source)["result"]["unlisted"] == 1
    assert calls == [PRO + "/robots.txt", FEED] * 3


@pytest.mark.parametrize(
    "damage", ["cut", "empty", "duplicate", "missing", "foreign", "tenant", "robots", "blocked"]
)
def test_a_partial_pro_feed_cannot_close_a_job(collection, site, damage):
    """Stop when the rules refuse reading or the feed cannot account for every job."""
    workspace, service = collection
    answers, calls = site
    rules = PRO + "/robots.txt"
    answers[rules] = httpx.Response(200, text="User-agent: *\nAllow: /")
    answers[FEED] = httpx.Response(200, json=feed())
    source = service.create_source(SourceCreate(name="Example", url=PRO))
    assert check(service, source)["result"]["created"] == 2
    calls.clear()
    data = feed([1])
    if damage == "cut":
        data["numberOfItems"] = 2
    elif damage == "empty":
        data = feed([])
    elif damage == "duplicate":
        data = feed([1, 1])
    elif damage == "missing":
        del data["dataFeedElement"][0]["item"]["identifier"]
    elif damage == "foreign":
        data["dataFeedElement"][0]["item"]["url"] = "https://example.org/jobs/1/Cook/"
    elif damage == "tenant":
        data["dataFeedElement"][0]["item"]["url"] = "https://other.softgarden.io/job/1/Cook"
    elif damage == "robots":
        answers[rules] = httpx.Response(200, text="User-agent: *\nDisallow: /jobs.feed.json")
    answers[FEED] = httpx.Response(429) if damage == "blocked" else httpx.Response(200, json=data)
    result = check(service, source)
    assert result["state"] != "succeeded"
    assert workspace.list_jobs(signal="no_longer_listed")["total"] == 0
    assert calls == ([rules] if damage == "robots" else [rules, FEED])


def test_pro_feed_can_name_the_same_employers_classic_ads(collection, site):
    """The feed supplies the whole ad even if the public link uses the older address."""
    answers, calls = site
    answers[PRO + "/robots.txt"] = httpx.Response(200, text="User-agent: *\nAllow: /")
    data = feed([1])
    data["dataFeedElement"][0]["item"]["url"] = FIRST
    answers[FEED] = httpx.Response(200, json=data)
    result = collection[1].preview_source(SourceTest(url=PRO))
    assert [row["url"] for row in result["items"]] == [FIRST]
    assert calls == [PRO + "/robots.txt", FEED]


@pytest.mark.parametrize("damaged", [LIST, FIRST, FEED], ids=["list", "ad", "feed"])
@pytest.mark.parametrize("preview", [True, False])
def test_unreadable_text_gives_the_same_explanation_as_a_short_list(
    collection, site, damaged, preview
):
    """Retrying reads a fresh answer after the site repairs its text."""
    _, service = collection
    answers, calls = site
    url = PRO if damaged == FEED else LIST
    answers[PRO + "/robots.txt"] = httpx.Response(200, text="User-agent: *\nAllow: /")
    answers[FEED] = httpx.Response(200, json=feed())
    good = answers[damaged]
    answers[damaged] = httpx.Response(200, content=good.content + b"\xff")
    expected = "Chai could not read the full Softgarden list. Check the address."
    if preview:
        result = service.preview_source(SourceTest(url=url))
        assert result["diagnostics"][0]["message"] == expected
    else:
        source = service.create_source(SourceCreate(name="Example", url=url))
        task = check(service, source)
        assert task["error"] == expected
        assert task["state"] == "failed"
    answers[damaged] = good
    if preview:
        assert service.preview_source(SourceTest(url=url))["total"] == 2
    else:
        assert check(service, source)["result"]["created"] == 2
    assert calls.count(damaged) == 2
