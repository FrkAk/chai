"""Softgarden boards list locations before the first ad is opened."""

import gzip
import json

import httpx
import pytest

from chai.jobs.discovery import SourceCreate, SourcePatch, SourceTest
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
        listing([]).split("<script>")[0],
        listing().replace("[1, 2]", "[]"),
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
    "damage", ["invalid", "html", "missing", "foreign", "tenant", "robots", "blocked"]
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
    if damage == "invalid":
        data = {"@type": "JobPosting"}
    elif damage == "missing":
        del data["dataFeedElement"][0]["item"]["identifier"]
    elif damage == "foreign":
        data["dataFeedElement"][0]["item"]["url"] = "https://example.org/jobs/1/Cook/"
    elif damage == "tenant":
        data["dataFeedElement"][0]["item"]["url"] = "https://other.softgarden.io/job/1/Cook"
    elif damage == "robots":
        answers[rules] = httpx.Response(200, text="User-agent: *\nDisallow: /jobs.feed.json")
    answers[FEED] = httpx.Response(429) if damage == "blocked" else httpx.Response(200, json=data)
    if damage == "html":
        answers[FEED] = httpx.Response(200, html="<p>Back soon</p>")
    result = check(service, source)
    assert result["state"] != "succeeded"
    if damage in ("invalid", "html"):
        assert result["error"] == "Chai could not read the full Softgarden list. Check the address."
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
def test_unreadable_text_distinguishes_an_ad_from_its_list(
    collection, site, damaged, preview, discovery_clock
):
    """Retrying reads a fresh answer after the site repairs its text."""
    _, service = collection
    answers, calls = site
    url = PRO if damaged == FEED else LIST
    answers[PRO + "/robots.txt"] = httpx.Response(200, text="User-agent: *\nAllow: /")
    answers[FEED] = httpx.Response(200, json=feed())
    good = answers[damaged]
    answers[damaged] = httpx.Response(200, content=good.content + b"\xff")
    expected = (
        "Chai could not read the reply from Softgarden. Try again later."
        if damaged == FIRST
        else "Chai could not read the full Softgarden list. Check the address."
    )
    if preview:
        result = service.preview_source(SourceTest(url=url))
        assert result["diagnostics"][0]["message"] == expected
    else:
        source = service.create_source(SourceCreate(name="Example", url=url))
        task = check(service, source)
        assert task["error"] == expected
        assert task["state"] == ("queued" if damaged == FIRST else "failed")
    answers[damaged] = good
    if preview:
        assert service.preview_source(SourceTest(url=url))["total"] == 2
    else:
        if damaged == FIRST:
            discovery_clock.advance(600)
            service.run_task(service.claim_task("test", kind="collect"), "test")
            task = service.get_task(task["id"])
        else:
            task = check(service, source)
        assert task["result"]["created"] == 2
    assert calls.count(damaged) == 2


@pytest.mark.parametrize(
    "damage",
    [
        httpx.Response(200, content=b"\xff"),
        httpx.Response(200, headers={"content-range": "bytes 0-5/100"}, content=b"<html>"),
        httpx.Response(206),
        httpx.Response(500),
    ],
    ids=["utf8", "cut", "partial", "server"],
)
def test_one_damaged_ad_leaves_the_other_nine_in_the_archive(
    collection, site, discovery_clock, damage
):
    """A check retries the broken page without losing the jobs after it."""
    workspace, service = collection
    answers, calls = site
    answers[LIST] = httpx.Response(200, html=listing(list(range(1, 11))))
    for number in range(3, 11):
        answers[f"{HOME}/job/{number}/Cook?l=en"] = page("Berlin")
    broken = HOME + "/job/3/Cook?l=en"
    answers[broken] = damage
    source = service.create_source(SourceCreate(name="Example", url=LIST))
    task = check(service, source)
    for _ in range(2):
        assert task["state"] == "queued"
        assert task["error"] == "Chai could not read the reply from Softgarden. Try again later."
        discovery_clock.advance(600)
        service.run_task(service.claim_task("test", kind="collect"), "test")
        task = service.get_task(task["id"])
    assert task["state"] == "succeeded"
    assert calls.count(broken) == 3
    assert task["result"]["created"] == workspace.list_jobs()["total"] == 9
    assert task["result"]["unavailable_descriptions"] == 1


@pytest.mark.parametrize("damage", ["description", "duplicate", "short", "extra"])
def test_good_entries_survive_an_incomplete_feed(collection, site, damage):
    """Keep earlier jobs and read every usable new posting."""
    workspace, service = collection
    answers, _ = site
    answers[PRO + "/robots.txt"] = httpx.Response(200, text="User-agent: *\nAllow: /")
    answers[FEED] = httpx.Response(200, json=feed([11]))
    source = service.create_source(SourceCreate(name="Example", url=PRO))
    assert check(service, source)["result"]["created"] == 1
    data = feed(range(1, 6))
    if damage == "description":
        del data["dataFeedElement"][2]["item"]["description"]
    elif damage == "duplicate":
        data["dataFeedElement"][2] = data["dataFeedElement"][1]
    else:
        data["numberOfItems"] = 6 if damage == "short" else 4
    answers[FEED] = httpx.Response(200, json=data)
    task = check(service, source)
    assert task["state"] == "succeeded"
    skipped = 1 if damage in ("description", "duplicate") else 0
    assert task["result"]["created"] == 5 - skipped
    run = service.get_run(task["run_id"])
    assert run["partial"]
    assert run["counts"].get("skipped_ads", 0) == skipped
    assert workspace.list_jobs(signal="no_longer_listed")["total"] == 0
    preview = service.preview_source(SourceTest(url=PRO))
    assert preview["whole_list"] is False
    assert preview["on_list"] == (6 if damage == "short" else 5)
    assert preview["read"] == 5 - skipped
    diagnostic = preview["diagnostics"][0]
    assert diagnostic.get("skipped_ads", 0) == skipped
    if skipped:
        assert diagnostic["message"] == "Chai could not read 1 ad on this list."


@pytest.mark.parametrize("url", [PRO, LIST])
def test_two_explicitly_empty_lists_confirm_jobs_are_gone(collection, site, url):
    """A second empty board confirms the first observation."""
    workspace, service = collection
    answers, _ = site
    answers[PRO + "/robots.txt"] = httpx.Response(200, text="User-agent: *\nAllow: /")
    answers[FEED] = httpx.Response(200, json=feed())
    source = service.create_source(SourceCreate(name="Example", url=url))
    assert check(service, source)["result"]["created"] == 2
    answers[FEED] = httpx.Response(200, json=feed([]))
    answers[LIST] = httpx.Response(200, html=listing([]))
    for gone in (0, 2):
        task = check(service, source)
        assert task["state"] == "succeeded" and task["result"]["listing_empty"]
        assert workspace.list_jobs(signal="no_longer_listed")["total"] == gone


@pytest.mark.parametrize("classic_link", [False, True])
def test_a_board_move_keeps_the_same_job(collection, site, classic_link):
    """One employer and ad number identify the job across both board formats."""
    workspace, service = collection
    answers, _ = site
    source = service.create_source(SourceCreate(name="Example", url=LIST))
    assert check(service, source)["result"]["created"] == 2
    answers[PRO + "/robots.txt"] = httpx.Response(200, text="User-agent: *\nAllow: /")
    data = feed([1])
    if classic_link:
        data["dataFeedElement"][0]["item"]["url"] = FIRST
    answers[FEED] = httpx.Response(200, json=data)
    service.update_source(
        source["id"],
        SourcePatch(
            expected_version=source["version"],
            url=PRO,
            config={"board": "example.career.softgarden.de"},
        ),
    )
    result = check(service, source)["result"]
    assert result["created"] == 0 and workspace.list_jobs()["total"] == 2
    assert result["unlisted"] == 1


def test_a_detail_qualifies_the_listed_city(collection, site):
    """The ad specifies which Berlin the employer meant."""
    ws, service = collection
    answers, calls = site
    answers[SECOND] = page("Berlin, New Hampshire, US")
    source = service.create_source(
        SourceCreate(url=LIST, name="Example", filters={"circles": [{"id": 2950159, "km": 30}]})
    )
    assert check(service, source)["result"]["created"] == 0
    assert SECOND in calls
    assert not ws.list_jobs()["items"]
