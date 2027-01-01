"""Practical acquisition invariants: real transport seams, shared gates and queue fairness."""

import asyncio
import json
import re
import threading
import tracemalloc
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import httpx
import pytest

from chai.common import now
from chai.errors import DomainError
from chai.jobs.collectors import company
from chai.jobs.collectors.policy import (
    MAX_RETRY_AFTER,
    ProviderDeferred,
    ProviderPatch,
    deferred_message,
    retry_after,
)
from chai.jobs.collectors.sites import SitesConfig
from chai.jobs.discovery import (
    CollectionWrite,
    DiscoveryService,
    Filters,
    SourceBulk,
    SourceCreate,
    SourcePreview,
    SourceTest,
    SourceVersion,
    feeds,
)
from chai.jobs.discovery.feeds import fetch_postings
from chai.jobs.posting import matches_filters
from chai.workspace import Workspace
from conftest import BASE_URL
from discovery_fixtures import mock_http, patch_discovery


@pytest.fixture
def collection(collection, monkeypatch):
    # Provider sessions connect only to checked addresses; every host is the local test server.
    patch_discovery(monkeypatch, "public_addresses", lambda host, port: ["127.0.0.1"])
    return collection


def policy(service, provider, **changes):
    return service.update_provider(
        provider,
        ProviderPatch(expected_version=service.providers.get(provider)["version"], **changes),
    )


def test_only_complete_postings_supply_preserved_body_metadata(collection, monkeypatch):
    workspace, service = collection
    source = service.create_source(
        SourceCreate(name="Example board", kind="greenhouse", config={"board": "example"})
    )
    for key, text, metadata in (
        ("full", "Build APIs.", {}),
        ("partial", "Python, SQL", {"description_complete": False}),
        ("placeholder", "-", {}),
    ):
        workspace.ingest_job(
            {
                "source_id": source["id"],
                "source_key": "greenhouse:example:" + key,
                "posting": text,
                "metadata": metadata,
            }
        )
    observed = {}
    patch_discovery(
        monkeypatch, "fetch_postings", lambda value: observed.update(value["known"]) or []
    )
    service.queue_collection(source["id"])
    task = service.claim_task("test-collector", kind="collect")
    service.run_task(task, "test-collector")
    assert set(observed) == {"greenhouse:example:full"}


def test_every_http_attempt_obeys_persisted_cooldown(collection, monkeypatch):
    workspace, service = collection
    policy(service, "manual", min_interval_seconds=0)
    calls = []
    # An HTTP-date Retry-After is parsed by retry_after (tested below).
    retry = "120"

    def send(request):
        calls.append(str(request.url))
        if len(calls) == 1:
            return httpx.Response(302, headers={"location": "https://example.org/final"})
        return httpx.Response(429, headers={"Retry-After": retry})

    mock_http(monkeypatch, send)
    with pytest.raises(ProviderDeferred):
        service.fetch_bytes("https://example.org/start")
    assert len(calls) == 2
    runtime = service.providers.get("manual")["runtime"]
    assert runtime["requests_hour"] == 2 and runtime["last_status"] == 429
    assert runtime["cooldown_until"] > now()
    restarted = DiscoveryService(Workspace(workspace.db.path))
    with pytest.raises(ProviderDeferred) as caught:
        restarted.fetch_bytes("https://example.org/next")
    assert caught.value.next_run_at > now()
    assert len(calls) == 2
    assert restarted.providers.get("manual")["runtime"]["total_requests"] == 2
    with pytest.raises(DomainError) as conflict:
        restarted.update_provider("manual", ProviderPatch(expected_version=1, enabled=False))
    assert conflict.value.status == 409


def test_sites_uses_explicit_instance_transport_for_all_three_providers(collection, monkeypatch):
    from chai._vendor.sites import util
    from chai.jobs.collectors.sites import collect

    _, service = collection
    calls = []

    class Response:
        status_code = 429
        headers = {"Retry-After": "90"}  # noqa: RUF012 - read-only test double

        def close(self):
            pass

    def attempted(self, method, url, **kwargs):
        calls.append((method, url, kwargs["allow_redirects"]))
        return Response()

    # Test the underlying send boundary. Provider constructors receive the hook;
    # unrelated requests and curl sessions keep their own production classes.
    monkeypatch.setattr(util.requests.Session, "request", attempted)
    monkeypatch.setattr(util.curl_requests.Session, "request", attempted)
    for provider in ("linkedin", "indeed", "glassdoor"):
        budget = service.http_budget(provider)
        rows, diagnostic = collect(
            {
                "query": "software engineer",
                "location": "New York",
                "country": "usa",
                "providers": [provider],
                "results_wanted": 2,
            },
            provider,
            budget,
            html_text=feeds.html_text,
        )
        assert not rows
        assert diagnostic["requests"] == 1
        assert diagnostic["responses"] == [{"status": 429, "retry_after": "90"}]
        assert diagnostic["state"] == "deferred"
    assert len(calls) == 3 and not any(follows for _, _, follows in calls)


def test_sites_filters_on_the_full_place(collection, monkeypatch):
    """Keep the job whose matching country follows the archived place."""
    from chai._vendor.sites.linkedin import LinkedIn
    from chai._vendor.sites.model import JobPost, Location

    workspace, service = collection
    city = "Example City " * 45 + "Center"
    row = JobPost(
        job_url="https://example.org/jobs/1",
        title="Engineer",
        location=Location(city=city, country="germany"),
        description="Build synthetic logistics software.",
    )
    monkeypatch.setattr(LinkedIn, "scrape", lambda self, scraper_input: [row])
    source = service.create_source(
        SourceCreate(
            name="Example search",
            kind="sites",
            config={"query": "engineer", "providers": ["linkedin"]},
            filters=Filters(locations=["Germany"]),
        )
    )
    queued = service.queue_collection(source["id"])
    service.run_task(service.claim_task("test", kind="collect"), "test")
    task = service.get_task(queued["task_ids"][0])
    assert task["state"] == "succeeded"
    assert task["result"]["created"] == 1
    assert workspace.list_jobs()["items"][0]["location"] == city[:500]


def test_provider_split_bulk_pause_and_explicit_manual_run(collection, monkeypatch):
    workspace, service = collection
    source = service.create_source(
        SourceCreate(
            name="One explicit query",
            kind="sites",
            enabled=True,
            config={
                "query": "engineer",
                "location": "Zurich",
                "country": "switzerland",
                "providers": ["linkedin", "indeed", "glassdoor"],
            },
        )
    )
    scheduled = service.queue_collection(source["id"], manual=False)
    assert len(scheduled["task_ids"]) == 3
    assert service.queue_collection(source["id"], manual=False)["task_ids"] == scheduled["task_ids"]
    service.update_collection(CollectionWrite(enabled=False, expected_version=0))
    assert all(service.get_task(task)["state"] == "queued" for task in scheduled["task_ids"])
    service.cancel_run(scheduled["run_id"])
    service.schedule_due()
    assert not service.list_tasks(state="queued")["items"]
    manual = service.queue_collection(source["id"])
    assert len(manual["task_ids"]) == 3
    service.update_collection(CollectionWrite(enabled=False, expected_version=1))
    assert all(service.get_task(task)["state"] == "queued" for task in manual["task_ids"])
    result = service.bulk_sources(
        SourceBulk(
            action="pause",
            items=[
                SourceVersion(id=source["id"], expected_version=source["version"]),
                SourceVersion(id="missing", expected_version=1),
            ],
        )
    )
    assert result["succeeded"] == result["failed"] == 1
    assert not service.get_source(source["id"])["enabled"]
    assert all(service.get_task(task)["state"] == "queued" for task in manual["task_ids"])
    assert service.list_tasks(kind="collect", source_id=source["id"])["total"] == 6
    assert service.get_task(manual["id"])["source_name"] == "One explicit query"
    assert workspace.list_jobs()["total"] == 0


def test_preview_manual_and_worker_share_provider_gate(collection, monkeypatch):
    workspace, service = collection
    policy(service, "greenhouse", min_interval_seconds=0)
    calls = []

    def send(request):
        calls.append(str(request.url))
        return httpx.Response(429, headers={"Retry-After": "120"})

    mock_http(monkeypatch, send)
    preview = service.preview_source(
        SourcePreview(name="Example", kind="greenhouse", config={"board": "example"})
    )
    assert preview["total"] == 0 and preview["diagnostics"][0]["requests"] == 1
    assert preview["diagnostics"][0]["state"] == "deferred"
    assert workspace.list_jobs()["total"] == 0
    source = service.create_source(
        SourceCreate(name="Example", kind="greenhouse", config={"board": "example"})
    )
    task = service.queue_collection(source["id"])
    claimed = service.claim_task("owner", "collect")
    service.run_task(claimed, "owner")
    deferred = service.get_task(task["id"])
    assert deferred["state"] == "queued" and deferred["next_run_at"] > now()
    assert deferred["result"]["diagnostics"][0]["state"] == "deferred"
    assert service.get_source(source["id"])["next_run_at"] == deferred["next_run_at"]
    assert len(calls) == 1


def test_a_test_lists_a_large_board_first_then_fetches_its_text(collection, monkeypatch):
    _, service = collection
    policy(service, "greenhouse", min_interval_seconds=0)
    calls = []
    listing = {"jobs": [{"id": n, "title": f"Engineer {n}", "location": {}} for n in range(1, 255)]}

    def send(request):
        calls.append(request.url.path)
        if request.url.path.endswith("/jobs"):
            return httpx.Response(200, json=listing)
        if request.url.path.endswith("/offices"):
            return httpx.Response(200, json={"offices": []})
        return httpx.Response(200, json={"content": "<p>Build reliable services.</p>"})

    mock_http(monkeypatch, send)
    board = {"name": "Example", "kind": "greenhouse", "config": {"board": "example"}}
    # The listing alone: one request, its titles and how many jobs it lists.
    first = service.preview_source(SourceTest(**board, details=False))
    assert len(calls) == 1 and first["listed"] == 254
    assert [item["title"] for item in first["items"]] == ["Engineer 1", "Engineer 2", "Engineer 3"]
    # Then the posting text of the first few, one at a time ("Fetched N of M"): the
    # board's listing is read once, and each call costs one posting's request.
    keys = [item["source_key"] for item in first["items"]]
    for count, key in enumerate(keys, start=1):
        answer = service.preview_source(SourceTest(**board, only=[key]))
        assert len(calls) == 1 + 1 + count and answer["listed"] == 254
        assert [bool(item["posting"]) for item in answer["items"]] == [
            item["source_key"] in keys[:count] for item in answer["items"]
        ]
    # Everything is then known: a full Test asks for nothing more.
    full = service.preview_source(SourceTest(**board))
    assert len(calls) == 5 and all(item["posting"] for item in full["items"])


def test_a_check_counts_what_it_fetched_of_what_the_board_lists(collection, monkeypatch):
    _, service = collection
    policy(service, "greenhouse", min_interval_seconds=0)
    listing = {"jobs": [{"id": n, "title": f"Engineer {n}", "location": {}} for n in range(1, 6)]}
    mock_http(
        monkeypatch,
        lambda request: httpx.Response(
            200,
            json=listing
            if request.url.path.endswith("/jobs")
            else {"offices": []}
            if request.url.path.endswith("/offices")
            else {"content": "<p>Build reliable services.</p>"},
        ),
    )
    source = service.create_source(
        SourceCreate(name="Example", kind="greenhouse", config={"board": "example"})
    )
    task = service.queue_collection(source["id"])
    service.run_task(service.claim_task("owner", "collect"), "owner")
    counts = service.get_run(task["run_id"])["counts"]
    assert counts["listed"] == 5 and counts["received"] == 5


def test_a_refused_request_is_explained_with_its_time(collection, monkeypatch):
    _, service = collection
    policy(service, "greenhouse", min_interval_seconds=0)
    mock_http(monkeypatch, lambda request: httpx.Response(429, headers={"Retry-After": "600"}))
    preview = service.preview_source(
        SourceTest(name="Example", kind="greenhouse", config={"board": "example"})
    )
    [diagnostic] = preview["diagnostics"]
    until = datetime.fromisoformat(diagnostic["next_run_at"]).astimezone(UTC)
    assert diagnostic["message"] == (
        f"Greenhouse asked chai to slow down; it waits until {until:%H:%M} UTC and tries again."
    )
    stamp = "2026-11-16T14:05:00+00:00"
    assert deferred_message("linkedin", "provider_cooldown", stamp) == (
        "LinkedIn refused this request from your network; chai waits until 14:05 UTC "
        "and tries again. Careers pages are not affected."
    )


def test_scheduled_feed_keeps_matches_beyond_a_single_checks_limit(monkeypatch):
    """Keep the one-off limit without dropping the rest from the same feed each day."""
    items = "".join(
        f"<item><guid>{i}</guid><title>Role {i}</title><description>Build APIs</description></item>"
        for i in range(150)
    )
    patch_discovery(
        monkeypatch, "fetch_bytes", lambda *args, **kwargs: f"<rss>{items}</rss>".encode()
    )
    source = {"kind": "rss", "config": {"url": "https://example.org/feed", "max_results": 100}}
    assert len(fetch_postings(source)) == 100
    assert len(fetch_postings({**source, "scheduled": True})) == 150


def test_feed_unknown_location_is_retained_when_location_filters_are_set(monkeypatch):
    patch_discovery(
        monkeypatch,
        "fetch_bytes",
        lambda *args, **kwargs: (
            b"<rss><channel><item><guid>1</guid><title>API Engineer</title><link>https://example.org/1</link><description>Build APIs</description></item></channel></rss>"
        ),
    )
    rows = fetch_postings(
        {
            "kind": "rss",
            "name": "Example",
            "config": {
                "url": "https://example.org/feed",
                "filters": Filters(locations=["Zurich"]).model_dump(),
            },
        }
    )
    assert len(rows) == 1 and rows[0]["location"] == ""


@pytest.mark.parametrize(
    "countries",
    [
        None,
        [],
        True,
        "Germany",
        {"Germany": False},
        [12],
        [12, "Germany"],
        ["Germany", 12],
        ["Germany", "  "],
    ],
)
def test_malformed_eligible_countries_supply_no_remote_evidence(countries):
    """Neither a partial country match nor a malformed value makes an onsite role remote."""
    item = {"location": "France", "metadata": {"eligible_countries": countries}}
    assert not matches_filters(item, {"locations": ["Remote", "Germany", "G"]})
    assert not matches_filters(item, {"locations": ["Remote"]})


def test_eligible_countries_match_only_with_a_remote_filter():
    """The office in France stands beside them, and its country is not one for work from home."""
    item = {"location": "France", "metadata": {"eligible_countries": [" Canada ", "GERMANY"]}}
    for place in ("Germany", "Canada"):
        assert matches_filters(item, {"locations": ["Remote", place]})
        assert not matches_filters(item, {"locations": [place]})
    assert matches_filters(item, {"locations": ["Remote"]})
    assert not matches_filters(item, {"locations": ["Remote", "Norway"]})


@pytest.mark.parametrize(
    "names",
    [
        ("Munich", "München", "Muenchen", "Monaco di Baviera"),
        ("Tübingen", "Tuebingen", "Tubingen"),
        ("Neuötting", "Neuoetting"),
        ("Zürich", "Zuerich", "Zurich", "Zurigo"),
        ("Baden-Württemberg", "Baden Wuerttemberg"),
        ("Rome", "Roma", "Rom"),
    ],
)
def test_a_place_filter_finds_each_name_of_a_city(names):
    """Whichever name the person writes, an ad with any other is found."""
    for term in names:
        for name in names:
            for place in (name, name.upper(), f"Remote / {name}, Europe", f"Bern · {name}"):
                assert matches_filters({"location": place}, {"locations": [term]}), (term, place)


@pytest.mark.parametrize(
    "term,place",
    [
        ("Rome", "Bucharest, Romania"),
        ("Vienna", "Wiener Neustadt"),
        ("Aue", "Passau"),
        ("Oelde", "Oldenburg"),
        ("Neunkirchen", "Neuenkirchen"),
        ("Neuenkirchen", "Neunkirchen"),
        ("Ulm", "Kassel"),
        ("Москва", "Київ"),
        ("東京", "大阪"),
        ("東京", "Ulm"),
    ],
)
def test_a_place_filter_does_not_take_another_town(term, place):
    """Another name counts as whole words, and not every "ue" is an ü."""
    assert not matches_filters({"location": place}, {"locations": [term]})


def test_a_part_of_a_place_still_fits():
    """A term the person chose is found inside a word, as in "Neu-Ulm" or "Münchenstein"."""
    for term, place in (("Ulm", "Neu-Ulm"), ("München", "Münchenstein"), ("東京", "東京都")):
        assert matches_filters({"location": place}, {"locations": [term]})


NEAR_MUNICH = """
    Garching; Garching bei München; Garching b. München; Garching b.München; 85748 Garching
    Munich-Garching; GARCHING; Garching, Bayern, Germany; Garching, BY, DE; Garching (Munich)
    Ottobrunn; Ottobrunn, Bavaria; D-85521 Ottobrunn; Unterföhring (Munich); Unterfoehring
    Unterfohring; 85774 Unterföhring, Deutschland; Ismaning, Germany; Oberpfaffenhofen
    Weßling-Oberpfaffenhofen; DE-82234 Wessling; Planegg/Martinsried; Martinsried (Hybrid)
    Taufkirchen; 82024 Taufkirchen; Taufkirchen bei München; Taufkirchen, Landkreis München
    Kirchheim b. München; 85551 Kirchheim; Haar; Gilching, Oberbayern; Neubiberg; Freising
    Neufahrn bei Freising; Hallbergmoos (Munich Airport); Höhenkirchen-Siegertsbrunn
    Oberschleissheim; Remote (Germany) / Garching; Office Aschheim; Feldkirchen (bei München)
"""
NOT_NEAR_MUNICH = """
    Taufkirchen (Vils); 84416 Taufkirchen; Taufkirchen a.d. Vils; Garching an der Alz
    84518 Garching a.d. Alz; Kirchheim unter Teck; 73230 Kirchheim; Kirchheim, Hessen
    Neuried, Baden-Württemberg; Neuried (Baden); 77743 Neuried; Neufahrn in Niederbayern
    Eching (Landshut); Feldkirchen, Austria; Feldkirchen in Kärnten; Seefeld in Tirol
    Dornach (CH); Haarlem; Augsburg; Germany; Remote
"""


def places_in(table):
    """The places of a table that is written with ";" and lines between them."""
    return [place.strip() for place in re.split(r"[;\n]", table) if place.strip()]


@pytest.mark.parametrize("term", ["Munich", "München, Germany", "Munich and surroundings"])
def test_a_large_city_takes_the_towns_around_it(term):
    """Not towns of the same name elsewhere, where the ad says which one it means."""
    near, other = places_in(NEAR_MUNICH), places_in(NOT_NEAR_MUNICH)
    assert len(near) >= 40 and len(other) >= 15
    chosen = ({"locations": [term]}, {"cities": ["Munich"], "locations": ["Hof"]})
    for filters in chosen:
        assert [p for p in near if not matches_filters({"location": p}, filters)] == []
        assert [p for p in other if matches_filters({"location": p}, filters)] == []


@pytest.mark.parametrize(
    "term,near,other",
    [
        (
            "Berlin",
            ["Potsdam", "14482 Potsdam", "Schönefeld"],
            ["Potsdam, NY", "Bernau am Chiemsee"],
        ),
        ("Hamburg", ["Norderstedt", "Winsen (Luhe)"], ["Winsen (Aller)", "Stelle", "Bremen"]),
        ("Köln", ["Leverkusen", "Brühl, NRW"], ["Brühl, Baden-Württemberg", "Bonn"]),
        (
            "Frankfurt am Main",
            ["Eschborn", "Offenbach am Main"],
            ["Offenbach (Queich)", "Walldorf"],
        ),
        ("Frankfurt/Main", ["Bad Homburg v. d. Höhe"], ["Langen (Emsland)"]),
        ("Stuttgart", ["Böblingen", "Freiberg am Neckar"], ["Freiberg", "Freiberg, Sachsen"]),
        ("Düsseldorf", ["Neuss", "Ratingen"], ["Hilden, USA", "Wuppertal"]),
        ("Leipzig", ["Schkeuditz", "04435 Schkeuditz"], ["Halle (Saale)", "06917 Brandis"]),
        ("Dortmund", ["Bochum", "Hagen"], ["Copenhagen", "Hagen im Bremischen"]),
        ("Essen", ["Mülheim an der Ruhr", "Velbert"], ["Mülheim-Kärlich", "Mülheim (Mosel)"]),
        ("Dresden", ["Radebeul", "Coswig, Sachsen"], ["Coswig (Anhalt)", "Leipzig"]),
        ("Nürnberg", ["Erlangen", "Fürth"], ["Fürth (Odenwald)", "Herzogenaurach"]),
        # Whoever names no large city alone gets what they wrote.
        ("Garching", ["Garching bei München"], ["Munich", "Ottobrunn"]),
        ("Garching bei München", ["Garching bei München"], ["Ottobrunn", "Munich"]),
        ("Berlin-Mitte", ["Berlin-Mitte"], ["Potsdam", "Berlin-Buch"]),
        ("Frankfurt (Oder)", ["Frankfurt (Oder)"], ["Eschborn", "Potsdam"]),
        ("Berlin, Connecticut, USA", ["Berlin, Connecticut, USA"], ["Potsdam"]),
        ("Germany", ["Garching, Germany"], ["Garching", "Potsdam"]),
        ("Bavaria", ["Munich, Bavaria"], ["Garching"]),
        ("Remote", ["Remote"], ["Garching", "Potsdam"]),
    ],
)
def test_the_towns_around_other_places(term, near, other):
    """Each of the large cities has its own towns, and no other wish grows."""
    for place in near + other:
        found = matches_filters({"location": place}, {"locations": [term]})
        assert found == (place in near), (term, place)


@pytest.mark.parametrize(
    "term,near,other",
    [
        # A postcode behind the town, also behind its state or country.
        ("Munich", "Garching, DE, 85748; Kirchheim, BY, DE, 85551", "Kirchheim, DE, 73230"),
        ("Munich", "Garching, 85748, Germany", "Neuried, DE, 77743; Neuried, 77743 Deutschland"),
        ("Munich", "Garching, 10115 Berlin", "Taufkirchen, BY, DE, 84416; Taufkirchen, (Vils)"),
        ("Berlin", "Potsdam, BB, DE, 14482", "Schönefeld, DE, 04347"),
        ("Frankfurt", "Eschborn, DE, 60311", "Friedberg, DE, 86316"),
        # A part of another large city.
        (
            "Munich",
            "Zürich / Garching; Zürich, Seefeld; Seefeld",
            "Zürich Seefeld; Zuerich-Seefeld",
        ),
        (
            "Munich",
            "Berlin - Garching; Munich-Garching",
            "Heidelberg-Kirchheim; Konstanz-Petershausen",
        ),
        ("Berlin", "Schönefeld; Potsdam-Babelsberg", "Leipzig-Schönefeld; Leipzig Schönefeld"),
        ("Cologne", "Bornheim", "Frankfurt-Bornheim; Frankfurt am Main-Bornheim"),
        ("Stuttgart", "Neuhausen auf den Fildern", "München-Neuhausen; Munich Neuhausen"),
        ("Essen", "Mülheim an der Ruhr; Köln, Mülheim", "Köln-Mülheim"),
        # The ends of the S-Bahn, and parts of a town that ads name alone.
        (
            "Munich",
            "Stockdorf; Baldham; Höllriegelskreuth; Garching-Hochbrück; Lohhof",
            "Geltendorf",
        ),
        (
            "Munich",
            "Feldafing; Vierkirchen; Erdweg; Mammendorf; Gronsdorf",
            "Vierkirchen, Sachsen",
        ),
        ("Berlin", "Mühlenbecker Land; Mühlenbeck; Wandlitz; Adlershof; Golm", "Grünheide (Mark)"),
        # The state or country of the wish.
        ("Munich, BY, DE", "Garching; Munich", "Potsdam"),
        ("Berlin, BE", "Potsdam", "Garching"),
        ("Munich, ND", "Munich, ND", "Garching; Munich, Germany"),
        ("Berlin, CT", "Berlin, CT", "Potsdam; Berlin, Germany"),
    ],
)
def test_what_an_ad_says_beside_the_town_counts(term, near, other):
    """Postcode, state and city tell towns of the same name apart."""
    for table, expected in ((near, True), (other, False)):
        for place in places_in(table):
            found = matches_filters({"location": place}, {"locations": [term]})
            assert found == expected, (term, place)


def test_a_very_long_place_does_not_fill_the_memory():
    """One letter can become eighteen when it is folded, and an answer may have 64 MB."""
    filters = {"locations": ["Munich"]}
    tracemalloc.start()
    try:
        for start in "abc":
            place = start + "\ufdfa" * 1_000_000
            assert not matches_filters({"location": place}, filters)
            assert matches_filters({"location": f"{place} Munich"}, filters)
        del place
        kept, highest = tracemalloc.get_traced_memory()
        assert kept < 1_000_000
        assert highest < 50_000_000
    finally:
        tracemalloc.stop()


def test_location_and_title_filters_match_whole_terms():
    # Remote does not widen a specific geography, unless the ad does not say where.
    filters = {"locations": ["Canada", "Remote"]}
    for place in ("Remote - USA", "Remote EMEA"):
        assert not matches_filters({"title": "Engineer", "location": place}, filters)
    for place in ("Toronto, Canada", "Remote Worldwide", "Remote"):
        assert matches_filters({"title": "Engineer", "location": place}, filters)
    abroad = {"location": "Remote", "metadata": {"eligible_countries": ["Italy"]}}
    assert not matches_filters(abroad, filters)
    assert matches_filters(
        {"title": "Engineer", "location": "Remote", "metadata": {"eligible_countries": ["Canada"]}},
        filters,
    )
    # Excluded title terms match whole words before the role filters.
    filters = {"titles": ["engineer", "analyst"], "exclude_titles": ["sales", "SAP"]}
    assert not matches_filters({"title": "Senior Sales Engineer"}, filters)
    assert not matches_filters({"title": "SAP CRM Analyst"}, filters)
    assert matches_filters({"title": "Wholesales Data Engineer"}, filters)
    assert matches_filters({"title": "Sapling Research Engineer"}, filters)
    assert not matches_filters({"title": "Sales Director"}, {"exclude_titles": ["sales"]})
    assert matches_filters({"title": "Backend Engineer"}, {"exclude_titles": []})
    # Excluded companies (aggregators, agencies) match whole words of the company name.
    agencies = {"exclude_companies": ["Jobgether", "Rocken"]}
    assert not matches_filters({"title": "Engineer", "company": "Jobgether"}, agencies)
    assert not matches_filters({"title": "Engineer", "company": "ROCKEN AG"}, agencies)
    assert matches_filters({"title": "Engineer", "company": "Rockenfeller GmbH"}, agencies)
    assert matches_filters({"title": "Engineer"}, agencies)


def test_company_clients_fetch_all_details_and_reuse_complete_cached_bodies():
    calls = []

    def request(url, **kwargs):
        calls.append((url, kwargs))
        if url.endswith("/careers/list"):
            return json.dumps(
                {
                    "result": [
                        {"id": 1, "jobOpeningName": "API Engineer"},
                        {"id": 2, "jobOpeningName": "Analyst"},
                    ]
                }
            ).encode()
        return json.dumps({"result": {"jobOpening": {"description": "Build APIs"}}}).encode()

    source = {
        "name": "Example",
        "kind": "bamboohr",
        "config": {"board": "example"},
    }
    rows = company.collect(source, request, feeds.html_text)
    assert len(calls) == 3
    assert len(rows) == 2 and all(row["posting"] == "Build APIs" for row in rows)
    calls.clear()
    source["detail_checked"] = {key: now() for key in ("bamboohr:example:1", "bamboohr:example:2")}
    company.collect(
        source, request, feeds.html_text, known={"bamboohr:example:1", "bamboohr:example:2"}
    )
    assert len(calls) == 1


def test_the_gate_refuses_cancelled_work_unknown_providers_and_guessed_retry_after(collection):
    _, service = collection
    active = True
    budget = service.http_budget("greenhouse", active=lambda: active)
    active = False
    with pytest.raises(DomainError) as error:
        budget.before("GET", "https://example.org")
    assert error.value.code == "task_cancelled"
    assert service.providers.get("greenhouse")["runtime"]["total_requests"] == 0

    assert "google" not in {row["id"] for row in service.providers.list()["items"]}
    with pytest.raises(DomainError) as caught:
        service.update_provider("google", ProviderPatch(expected_version=1, enabled=True))
    assert caught.value.code == "not_found"
    assert retry_after("not a date", 1) is None
    assert retry_after("3", 1) == 4
    later = datetime.now(UTC).replace(microsecond=0) + timedelta(seconds=120)
    moment = later.timestamp() - 120
    assert retry_after(format_datetime(later, usegmt=True), moment) == later.timestamp()


def test_a_not_modified_answer_ends_a_throttle_backoff(collection):
    _, service = collection
    budget = service.http_budget("greenhouse")
    budget.after(429)
    budget.after(304)
    budget.after(429)
    runtime = service.providers.get("greenhouse")["runtime"]
    # The first step of the backoff again (60 s), not the second (120 s).
    until = datetime.fromisoformat(runtime["cooldown_until"])
    assert until <= datetime.now(UTC) + timedelta(seconds=61)


def test_a_server_pause_is_at_most_a_day_and_the_owner_can_lift_it(collection):
    _, service = collection
    day = MAX_RETRY_AFTER
    assert retry_after("99999999999", 1) == retry_after("1e300", 1) == 1 + day
    assert retry_after("nan", 1) is retry_after("-5", 1) is None
    assert retry_after("Fri, 31 Dec 9999 23:59:59 GMT", 1) == 1 + day
    budget = service.http_budget("greenhouse")
    budget.after(429, {"Retry-After": "1e300"})
    paused = service.providers.get("greenhouse")
    until = datetime.fromisoformat(paused["runtime"]["cooldown_until"])
    assert until <= datetime.now(UTC) + timedelta(seconds=day)
    lifted = service.update_provider(
        "greenhouse", ProviderPatch(expected_version=paused["version"]), clear_cooldown=True
    )
    assert lifted["runtime"]["cooldown_until"] is None
    service.http_budget("greenhouse").before("GET", "https://boards.greenhouse.io/example")


def test_actual_requests_and_curl_transports_bound_bodies_and_record_integer_status(
    collection, local_server
):
    from chai._vendor.sites.util import RequestsRotating, TLSRotating

    _, service = collection
    policy(service, "manual", min_interval_seconds=0)
    local_server.bodies = {"/small": b'{"ok":true}', "/large": b"x" * (8 * 1024 * 1024 + 1)}
    base = f"http://127.0.0.1:{local_server.server_address[1]}"
    for session_class in (RequestsRotating, TLSRotating):
        budget = service.http_budget("manual")
        session = session_class()
        session.transport = budget
        try:
            response = session.get(base + "/small")
            assert response.json() == {"ok": True}
            assert type(response.status_code) is int and response.status_code == 200
            with pytest.raises(DomainError) as caught:
                session.get(base + "/large")
            assert caught.value.code == "source_too_large"
            assert budget.requests == 2
            assert [row["status"] for row in budget.responses] == [200, 200]
        finally:
            session.close()
    assert service.providers.get("manual")["runtime"]["total_requests"] == 4


def test_company_partial_rows_survive_detail_failure_and_keep_prior_metadata(
    collection, monkeypatch
):
    workspace, service = collection
    policy(service, "bamboohr", min_interval_seconds=0)
    source = service.create_source(
        SourceCreate(name="Example", kind="bamboohr", config={"board": "example"})
    )
    calls = []

    def send(request):
        calls.append(str(request.url))
        if request.url.path.endswith("/list"):
            return httpx.Response(
                200,
                json={
                    "result": [
                        {"id": 1, "jobOpeningName": "API Engineer"},
                        {"id": 2, "jobOpeningName": "Analyst"},
                    ]
                },
            )
        if "/1/" in request.url.path:
            return httpx.Response(
                200,
                json={
                    "result": {
                        "jobOpening": {"description": "Build APIs", "datePosted": "2026-10-29"}
                    }
                },
            )
        return httpx.Response(429, headers={"Retry-After": "90"})

    mock_http(monkeypatch, send)
    queued = service.queue_collection(source["id"])
    task = service.claim_task("worker", "collect")
    service.run_task(task, "worker")
    assert service.get_task(queued["id"])["state"] == "queued"
    assert service.get_task(queued["id"])["result"]["created"] == 1
    job = workspace.list_jobs()["items"][0]
    assert job["date_posted"] == "2026-10-29"
    assert workspace.get_job(job["id"])["posting"] == "Build APIs"
    # Known-detail omission must not clear the previous date or body on refresh.
    old = {"bamboohr:example:1": workspace.get_job(job["id"])["metadata"]}
    rows = company.collect(
        {
            "name": "Example",
            "kind": "bamboohr",
            "config": {"board": "example", "max_results": 1},
            "detail_checked": {"bamboohr:example:1": now()},
        },
        lambda *args, **kwargs: json.dumps(
            {"result": [{"id": 1, "jobOpeningName": "API Engineer"}]}
        ).encode(),
        feeds.html_text,
        known=old,
    )
    refreshed = feeds.normalize_posting(rows[0])
    assert refreshed["metadata"]["date_posted"] == "2026-10-29"
    updated = workspace.ingest_job(refreshed)
    assert updated["content_version"] == job["content_version"]


def test_all_sources_use_canonical_filter_metadata_and_reject_invalid_query_counts(collection):
    from pydantic import ValidationError

    from chai.jobs.collectors.sites import SitesConfig

    _, service = collection
    row = feeds.normalize_posting(
        {
            "metadata": {
                "remote": True,
                "published_at": 1793270300000,
                "job_type": ["full-time", "contract"],
            }
        }
    )
    assert row["metadata"]["is_remote"] is True
    assert row["metadata"]["date_posted"] == "2026-10-29"
    assert row["metadata"]["job_type"] == "fulltime"
    assert row["metadata"]["job_types"] == ["fulltime", "contract"]
    for count in (True, 1.2, "20", 100):
        with pytest.raises(ValidationError):
            SitesConfig(query="engineer", results_wanted=count)
    auto = service.create_source(
        SourceCreate(name="Example", url="https://jobs.ashbyhq.com/example")
    )
    assert auto["kind"] == "ashby" and auto["config"]["max_results"] == 100


def test_run_now_promotes_scheduled_work_and_long_provider_pause_keeps_a_valid_next_run(collection):
    workspace, service = collection
    source = service.create_source(
        SourceCreate(name="Example", kind="greenhouse", enabled=True, config={"board": "example"})
    )
    scheduled = service.queue_collection(source["id"], manual=False)
    manual = service.queue_collection(source["id"])
    assert manual["id"] == scheduled["id"] and manual["payload"]["manual"] is True
    service.update_collection(CollectionWrite(expected_version=0, enabled=False))
    assert service.get_task(manual["id"])["state"] == "queued"
    policy(service, "greenhouse", enabled=False)
    workspace.db.execute("UPDATE tasks SET attempts=999 WHERE id=?", (manual["id"],))
    task = service.claim_task("worker", "collect")
    service.run_task(task, "worker")
    paused = service.get_task(manual["id"])
    assert paused["state"] == "queued" and paused["next_run_at"] > now()
    assert paused["attempts"] == 1000
    assert service.providers.get("greenhouse")["runtime"]["total_requests"] == 0
    policy(service, "greenhouse", enabled=True)
    assert service.get_task(manual["id"])["next_run_at"] <= now()


@pytest.mark.asyncio
async def test_slow_mcp_preview_keeps_health_and_other_tools_responsive(app, monkeypatch):
    entered, release = threading.Event(), threading.Event()

    def slow_preview(value):
        entered.set()
        assert release.wait(3), "The event loop could not release the blocking preview."
        return {"items": [], "total": 0, "preview_limit": 20, "diagnostics": []}

    monkeypatch.setattr(app.state.discovery, "preview_source", slow_preview)
    task = asyncio.create_task(
        app.state.mcp.call_tool(
            "sources_run", {"preview": True, "kind": "rss", "url": "https://example.org/feed"}
        )
    )
    try:
        assert await asyncio.wait_for(asyncio.to_thread(entered.wait, 1), timeout=2)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=BASE_URL
        ) as client:
            response = await asyncio.wait_for(client.get("/health"), timeout=0.5)
        assert response.status_code == 200
        await asyncio.wait_for(app.state.mcp.call_tool("collection_get", {}), timeout=0.5)
        assert not task.done()
    finally:
        release.set()
        await task


def test_a_search_has_no_country_unless_one_is_chosen():
    linkedin = SitesConfig.model_validate({"query": "engineer", "providers": ["linkedin"]})
    assert linkedin.country == ""
    chosen = SitesConfig.model_validate(
        {"query": "engineer", "country": "switzerland", "providers": ["indeed"]}
    )
    assert chosen.country == "switzerland"
    for providers in (["indeed"], ["linkedin", "glassdoor"]):
        with pytest.raises(ValueError, match="Choose a country for"):
            SitesConfig.model_validate({"query": "engineer", "providers": providers})


def test_glassdoor_asks_for_the_window_it_keeps():
    """fromAge N lists jobs younger than N days, and the newest have ageInDays 1."""
    from chai._vendor.sites.glassdoor import Glassdoor
    from chai._vendor.sites.model import Country, ScraperInput, Site

    def scraper(hours):
        glassdoor = Glassdoor()
        glassdoor.base_url = "https://www.glassdoor.example.test"
        glassdoor.scraper_input = ScraperInput(
            site_name=[Site("glassdoor")],
            search_term="engineer",
            country_indeed=Country("switzerland"),
            hours_old=hours,
        )
        return glassdoor

    def view(age):
        return {
            "header": {
                "locationName": "Zürich",
                "locationType": "S",
                "payCurrency": None,
                "payPeriod": None,
                "payPeriodAdjustedPay": None,
                "adOrderSponsorshipLevel": "Organic",
                "ageInDays": age,
                "employer": {"id": 1},
                "employerNameFromSearch": "Example",
            },
            "job": {"jobTitleText": "Engineer", "listingId": age},
            "map": {"country": "Switzerland"},
            "overview": {},
        }

    for hours, from_age, kept in ((12, "2", [1]), (24, "2", [1]), (72, "4", [1, 2, 3])):
        glassdoor = scraper(hours)
        assert {"filterKey": "fromAge", "values": from_age} in glassdoor._filters()
        assert [age for age in (1, 2, 3, 4) if glassdoor._process_job(view(age))] == kept


def test_title_filters_ignore_the_dot_on_i():
    """Both the wanted and the excluded titles accept the same spellings."""
    item = {"title": "Yazılım İşleri"}
    assert matches_filters(item, {"titles": ["YAZILIM İŞLERI"]})
    assert not matches_filters(item, {"exclude_titles": ["Yazilim"]})
