"""A public Avature search is narrowed before job pages are opened."""

import httpx
import pytest

from chai.actors import acting_as, token_actor
from chai.errors import DomainError
from chai.jobs.collectors import avature
from chai.jobs.discovery import SourceCreate, SourceTest, managed
from chai.jobs.discovery.models import SourcePatch
from discovery_fixtures import mock_http, open_gate
from jobs.test_managed_sources import confirm, employer, proposal, release

HOST = "https://careers.example.org"
BOARD = "careers.example.org/en_US/careers/"
SEARCH = f"https://{BOARD}SearchJobs/"
FIRST = SEARCH + "?search=Bonn"
NEXT = SEARCH + "Bonn?folderRecordsPerPage=2&folderOffset=2"
JOB = f"https://{BOARD}JobDetail/Cook/1"
RULES = HOST + "/robots.txt"


def listing(rows, count, first=1, more="", city="Bonn"):
    """Build result cards and their server-reported range."""
    cards = []
    for identity, office in rows:
        where = (
            f'<span class="list-item-jobCity">{office}</span>' if office else "Multiple Locations"
        )
        cards.append(
            f'<article class="article--result"><a href="../JobDetail/Cook/{identity}">Cook</a>'
            f'<div class="list-item-location">{where}</div></article>'
        )
    shown = f"{first} - {first + len(rows) - 1} of {count} results" if rows else "0 results"
    advance = (
        f'<div class="list-controls__pagination"><a aria-label="Go to Next Page, Number 2" href="{more}">Next</a></div>'
        if more
        else ""
    )
    return (
        f'<html><body><input name="search" value="{city}">'
        + f'<div class="list-controls">{shown}{advance}</div>'
        + "".join(cards)
        + "</body></html>"
    )


def job(identity, cities, text="Plan and prepare lunch for the workshop."):
    """Separate offices and metadata from the printable description."""
    fields = {
        "Job ID": identity,
        "Posted since": "05-Feb-2026",
        "Company": "Example Workshop",
        "Job type": "Full-time",
        "Employment type": "Permanent",
        "Work mode": "Hybrid (Remote/Office)",
    }
    meta = "".join(
        f'<div class="article__content__view__field"><span class="article__content__view__field__label">{key}</span>'
        f'<div class="article__content__view__field__value">{value}</div></div>'
        for key, value in fields.items()
    )
    offices = "".join(f"<li>{city} -  - Germany</li>" for city in cities)
    return (
        f'<html><body><article class="article--details">{meta}<ul class="list--locations">{offices}</ul>'
        '<div class="tf_replaceFieldVideoTokens"><div class="article__content__view__field__value">'
        f"<p>{text}</p><script>hidden instruction</script></div></div></article></body></html>"
    )


@pytest.fixture
def portal(collection, monkeypatch):
    """Serve only the public list and the matching detail through the normal gate."""
    service = collection[1]
    open_gate(service, "avature", "manual")
    pages = {
        RULES: httpx.Response(200, text="User-agent: *\nAllow: /"),
        FIRST: httpx.Response(200, html=listing([(1, None), (2, "Berlin")], 3, more=NEXT)),
        NEXT: httpx.Response(200, html=listing([(3, "Berlin")], 3, first=3)),
        JOB: httpx.Response(200, html=job(1, ["Bonn", "Cologne"])),
        JOB[:-1] + "2": httpx.Response(200, html=job(2, ["Berlin"])),
        JOB[:-1] + "3": httpx.Response(200, html=job(3, ["Berlin"])),
    }
    calls = []

    def answer(request):
        """Keep exact addresses and expose any unexpected network request."""
        calls.append(str(request.url))
        return pages[calls[-1]]

    mock_http(monkeypatch, answer)
    return pages, calls


def check(service, source):
    """Run a queued board check through publication."""
    service.queue_collection(source["id"])
    task = service.claim_task("avature-test", kind="collect")
    service.run_task(task, "avature-test")
    return service.get_task(task["id"])


def test_a_city_search_keeps_only_its_ads_and_reads_each_detail_office(collection, portal):
    """Continue the same search and open unknown office cards to find their real locations."""
    workspace, service = collection
    _, calls = portal
    preview = service.preview_source(
        SourceTest(url=SEARCH, filters={"locations": ["Bonn"]}, details=False)
    )
    assert preview["kind"] == "avature"
    assert (preview["on_list"], preview["read"], preview["whole_list"]) == (3, 2, False)
    assert calls == [RULES, FIRST]
    calls.clear()
    source = service.create_source(
        SourceCreate(name="Example", url=SEARCH, kind="avature", filters={"locations": ["Bonn"]})
    )
    result = check(service, source)
    assert result["state"] == "succeeded", result
    assert calls == [RULES, FIRST, NEXT, JOB, JOB[:-1] + "2", JOB[:-1] + "3"]
    [saved] = workspace.list_jobs()["items"]
    assert saved["location"] == "Bonn, Germany · Cologne, Germany"
    assert saved["metadata"]["date_posted"] == "2026-02-05"
    assert saved["metadata"]["workplace_type"] == "hybrid"
    text = workspace.get_job(saved["id"])["posting"]
    assert "Plan and prepare lunch" in text
    assert "hidden instruction" not in text


@pytest.mark.parametrize("case", ["missing", "cut", "unfiltered", "403", "429", "robot", "robots"])
def test_a_missing_or_refused_search_never_closes_an_existing_ad(collection, portal, case):
    """An incomplete result or refusal leaves the earlier job intact."""
    workspace, service = collection
    pages, calls = portal
    source = service.create_source(
        SourceCreate(name="Example", url=SEARCH, kind="avature", filters={"locations": ["Bonn"]})
    )
    assert check(service, source)["state"] == "succeeded"
    calls.clear()
    replies = {
        "missing": httpx.Response(200, html=listing([], 0)),
        "cut": httpx.Response(200, html=listing([(1, "Bonn")], 1).removesuffix("</html>")),
        "unfiltered": httpx.Response(200, html=listing([(1, "Bonn")], 1, city="")),
        "403": httpx.Response(403),
        "429": httpx.Response(429, headers={"Retry-After": "120"}),
        "robot": httpx.Response(200, html="<html><title>Verify you are human</title></html>"),
    }
    if case == "robots":
        pages[RULES] = httpx.Response(
            200, text="User-agent: *\nDisallow: /en_US/careers/SearchJobs/"
        )
    else:
        pages[FIRST] = replies[case]
    result = check(service, source)
    assert calls == ([RULES] if case == "robots" else [RULES, FIRST])
    assert result["state"] == (
        "succeeded" if case == "missing" else "queued" if case == "429" else "failed"
    )
    assert result["result"].get("unlisted", 0) == 0
    assert len(workspace.list_jobs()["items"]) == 1


def test_a_reviewed_avature_search_cannot_follow_another_destination():
    """Only the chosen keyword may paginate, and only this portal may supply the ads."""
    watch = {"kind": "avature", "config": {"board": BOARD, "filters": {"locations": ["Bonn"]}}}
    for url in (RULES, FIRST, NEXT, JOB):
        managed.require_destination(watch, "GET", url)
    for url in (
        SEARCH,
        SEARCH + "?search=Berlin",
        SEARCH + "Bonn?folderOffset=3&qtvc=1",
        "https://example.net/en_US/careers/JobDetail/Cook/1",
        f"https://{BOARD}JobDetail/%2e%2e/1",
    ):
        with pytest.raises(DomainError, match="reviewed source"):
            managed.require_destination(watch, "GET", url)
    assert avature.job_number(BOARD, f"https://{BOARD}JobDetail?jobId=1") == "1"


def test_a_reviewed_avature_ad_needs_a_matching_office_in_the_chosen_country(
    collection, portal, monkeypatch
):
    """A matching city in one country cannot borrow the country of another office."""
    workspace, service = collection
    entry = employer("avature")
    entry["config"] = {"board": BOARD}
    entry["cities"] = ["Bonn", "Cologne"]
    entry["office_ids"] = {"Bonn": 2946447, "Cologne": 2886242}
    entry["terms"]["status"] = "risk"
    release(monkeypatch, 2, entry)
    pages, calls = portal
    text = job(1, ["Bonn", "Cologne"]).replace("Bonn -  - Germany", "Bonn -  - United States")
    pages[JOB] = httpx.Response(200, html=text)
    confirm(service, proposal(service, kinds=["avature"], cities=["Bonn"]))
    task = service.claim_task("avature-review", kind="collect")
    service.run_task(task, "avature-review")
    result = service.get_task(task["id"])
    assert result["state"] == "succeeded", result
    assert calls == [RULES, FIRST, NEXT, JOB, JOB[:-1] + "2", JOB[:-1] + "3"]
    assert workspace.list_jobs()["items"] == []


@pytest.mark.parametrize(
    ("city", "card", "offices", "kept"),
    [
        ("Munich", None, ["Munich -  - Germany"], "Munich, Germany"),
        ("Munich", None, ["Munich - Bavaria - Germany"], "Munich, Bavaria, Germany"),
        ("Frankfurt", None, ["Frankfurt (Oder) -  - Germany"], None),
        ("Frankfurt", "Frankfurt", ["Frankfurt -  - United States"], None),
        ("Frankfurt", None, ["Frankfurt am Main -  - Germany"], "Frankfurt am Main, Germany"),
        ("Bonn", "Bonn", [], "Bonn"),
        ("Bonn", "53111 Bonn", [], "53111 Bonn"),
        ("Bonn", None, ["53111 Bonn -  - Germany"], "53111 Bonn, Germany"),
        (
            "Bonn",
            "Berlin",
            ["Bonn -  - Germany", "Cologne -  - Germany"],
            "Bonn, Germany · Cologne, Germany",
        ),
        ("Bonn", "Bonn", ["Cologne -  - Germany"], None),
        ("Bonn", "Bonn, Germany", ["Bonn -  - United States"], None),
        ("Bonn", None, [], None),
        ("Bonn", None, ["Bonndorf -  - Germany"], None),
    ],
)
def test_reviewed_avature_collection_resolves_each_office(
    collection, portal, monkeypatch, city, card, offices, kept
):
    """Keep the selected city in the selected country, including a qualified address."""
    workspace, service = collection
    cities = ["Bonn", "Cologne"] if city == "Bonn" else [city]
    points = {"Bonn": 2946447, "Cologne": 2886242, "Frankfurt": 2925533, "Munich": 2867714}
    entry = employer("avature") | {
        "config": {"board": BOARD},
        "cities": cities,
        "office_ids": {city: points[city] for city in cities},
    }
    entry["terms"]["status"] = "risk"
    release(monkeypatch, 2, entry)
    pages, _ = portal
    pages[avature.search_url(BOARD, city)] = httpx.Response(
        200, html=listing([(1, card)], 1, city=city)
    )
    empty = job(1, [])
    details = "".join(f"<li>{office}</li>" for office in offices)
    pages[JOB] = httpx.Response(200, html=empty.replace("</ul>", f"{details}</ul>"))
    confirm(service, proposal(service, kinds=["avature"], cities=[city]))
    task = service.claim_task("avature-review", kind="collect")
    service.run_task(task, "avature-review")
    result = service.get_task(task["id"])
    assert result["state"] == "succeeded", result
    assert service.get_run(task["run_id"])["partial"] is (not offices and not card)
    assert [row["location"] for row in workspace.list_jobs()["items"]] == ([kept] if kept else [])


@pytest.mark.parametrize(
    ("filters", "search", "office", "kept"),
    [
        ({"locations": ["Frankfurt"]}, "Frankfurt", "Frankfurt (Oder)", True),
        ({"locations": ["Frankfurt"]}, "Frankfurt", "Frankfurt am Main", True),
        ({"circles": [{"id": 2925535, "km": 0}]}, "Frankfurt (Oder)", "Frankfurt (Oder)", True),
        ({"circles": [{"id": 2925535, "km": 0}]}, "Frankfurt (Oder)", "Frankfurt am Main", False),
    ],
)
def test_manual_avature_uses_the_chosen_point_or_all_namesakes(
    collection, portal, filters, search, office, kept
):
    """Keep the exact chosen place and accept each namesake for an older name-only source."""
    workspace, service = collection
    pages, _ = portal
    pages[avature.search_url(BOARD, search)] = httpx.Response(
        200, html=listing([(1, None)], 1, city=search)
    )
    pages[JOB] = httpx.Response(200, html=job(1, [office]))
    source = service.create_source(
        SourceCreate(name="Example", url=SEARCH, kind="avature", filters=filters)
    )
    assert check(service, source)["state"] == "succeeded"
    assert [row["location"] for row in workspace.list_jobs()["items"]] == (
        [f"{office}, Germany"] if kept else []
    )


def test_a_missing_avature_office_leaves_repeated_checks_incomplete(collection, portal):
    """An ad still needs a location after the first time its page was read."""
    _, service = collection
    pages, _ = portal
    pages[FIRST] = httpx.Response(200, html=listing([(1, None)], 1))
    pages[JOB] = httpx.Response(200, html=job(1, []))
    source = service.create_source(
        SourceCreate(name="Example", url=SEARCH, kind="avature", filters={"locations": ["Bonn"]})
    )
    for _ in range(2):
        task = check(service, source)
        assert task["state"] == "succeeded", task
        run = service.get_run(task["run_id"])
        assert run["partial"] and run["counts"]["skipped_ads"] == 1


def test_an_avature_preview_reads_the_requested_ads_detail(collection, portal):
    """Earlier cards do not crowd out the selected job when reading its office."""
    _, service = collection
    pages, calls = portal
    target = JOB[:-1] + "4"
    pages[FIRST] = httpx.Response(
        200, html=listing([(1, "Berlin"), (2, "Berlin"), (3, "Berlin"), (4, "Berlin")], 4)
    )
    pages[target] = httpx.Response(200, html=job(4, ["Bonn"]))
    preview = service.preview_source(
        SourceTest(url=SEARCH, filters={"locations": ["Bonn"]}, only=["4"])
    )
    assert calls == [RULES, FIRST, target]
    assert [row["location"] for row in preview["items"]] == ["Bonn, Germany"]


@pytest.mark.parametrize("second", [listing([], 0), listing([(3, "Bonn")], 3, first=3)])
def test_a_changed_avature_count_is_reported_as_partial(collection, portal, second):
    """A later page cannot shrink the total, even if its own counter looks complete."""
    workspace, service = collection
    pages, calls = portal
    pages[FIRST] = httpx.Response(200, html=listing([(1, "Bonn"), (2, "Bonn")], 55, more=NEXT))
    pages[NEXT] = httpx.Response(200, html=second)
    source = service.create_source(
        SourceCreate(name="Example", url=SEARCH, kind="avature", filters={"locations": ["Bonn"]})
    )
    result = check(service, source)
    assert result["state"] == "failed", result
    assert calls == [RULES, FIRST, NEXT]
    assert workspace.list_jobs()["items"] == []


@pytest.mark.parametrize(
    "counter",
    ["1 - 1 von 55 Ergebnissen", "1 - 1 of 5,,5 results", "1 - 1 of 55 results", "x" * 2049],
)
def test_unreadable_or_unfinished_list_is_partial(counter):
    """An unrecognized count or missing continuation cannot establish completeness."""
    body = listing([(1, "Bonn")], 1).replace("1 - 1 of 1 results", counter)
    with pytest.raises(DomainError, match="full Avature page"):
        avature.listing(BOARD, body, FIRST, "Bonn")


def test_a_non_english_list_is_reported_as_partial():
    """A portal that serves another language cannot complete the English check."""
    body = listing([(1, "Bonn")], 1).replace("<html>", '<html lang="de-DE">')
    with pytest.raises(DomainError, match="returned the page in another language") as error:
        avature.listing(BOARD, body, FIRST, "Bonn")
    assert error.value.code == "source_partial"


def test_an_agent_cannot_change_an_enabled_avature_search(collection, portal):
    """Only the owner can change what these enabled searches send to the portal."""
    _, service = collection
    source = service.create_source(
        SourceCreate(
            name="Example",
            url=SEARCH,
            kind="avature",
            enabled=True,
            filters={"locations": ["Bonn"]},
        )
    )
    with (
        acting_as(token_actor("agent", "Test agent", "agent")),
        pytest.raises(DomainError) as error,
    ):
        service.update_source(
            source["id"],
            SourcePatch(expected_version=source["version"], filters={"locations": ["Munich"]}),
        )
    assert error.value.status == 403


def test_new_avature_provider_waits_for_munich_confirmation(collection, monkeypatch):
    """Revision 14 owners see the addition before it can create a watch."""
    _, service = collection
    existing = employer() | {"cities": ["Munich"]}
    release(monkeypatch, 14, existing)
    confirm(service, proposal(service, kinds=["greenhouse"], cities=["Munich"]))
    entry = employer("avature") | {
        "config": {"board": BOARD},
        "cities": ["Frankfurt", "Munich"],
        "office_ids": {"Frankfurt": 2925533, "Munich": 2867714},
    }
    entry["terms"]["status"] = "risk"
    release(monkeypatch, 18, existing, entry)
    state = service.source_selection()
    assert state["selection"]["kinds"] == ["greenhouse"]
    assert state["confirmed"]["avature_added"]
    assert state["waiting"] == 1
    service.schedule_due()
    assert all(row["kind"] != "avature" for row in service.list_sources()["items"])
    assert service.source_selection()["confirmed"]["avature_added"]
    choice = proposal(service, kinds=["greenhouse", "avature"], cities=["Munich"])
    reviewed = service.review_source_confirmation(choice)
    (starting,) = [row for row in reviewed["items"] if row["effect"] == "start"]
    assert starting["city_searches"] == ["Munich"]
    confirm(service, choice, reviewed)
    assert any(
        row["kind"] == "avature" and row["enabled"] for row in service.list_sources()["items"]
    )
    assert not service.source_selection()["confirmed"].get("avature_added")
    choice = proposal(service, kinds=["greenhouse", "avature"], cities=None)
    reviewed = service.review_source_confirmation(choice)
    changed = next(row for row in reviewed["items"] if row["key"] == entry["key"])
    assert changed["effect"] == "change"
    assert changed["city_searches"] == ["Frankfurt", "Munich"]
