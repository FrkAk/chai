"""The release directory is an offline choice for the owner."""

import hashlib
import json
import socket
from collections import Counter
from datetime import date
from pathlib import Path

import httpx
import pytest

from chai.actors import acting_as, token_actor
from chai.career.preferences import PreferencesService, PreferencesUpdate
from chai.common import encode
from chai.errors import DomainError
from chai.jobs import places
from chai.jobs.collectors import company, phenom
from chai.jobs.discovery import SourceBulk, SourceCreate, SourcePatch, feeds, managed, selection
from chai.jobs.discovery.directory import (
    DIRECTORY,
    SourceDirectory,
    checked_directory,
    read_boards,
)
from chai.jobs.discovery.models import SourceRunInput
from chai.jobs.discovery.robots import LISTINGS
from chai.jobs.discovery.selection import SelectionUpdate
from chai.jobs.posting import CITIES, matches_filters, place_names
from chai.models import JobInput
from chai.store.operations import open_continuity, restore_database
from chai.store.snapshots import export_records
from chai.web.interfaces.core import jobs_create
from conftest import PASSWORD
from discovery_fixtures import mock_http, open_gate
from jobs.test_company_boards import greenhouse_board, greenhouse_post


@pytest.fixture
def offline(collection, monkeypatch):
    """Close collection and fail on any attempt to contact a site."""
    _, service = collection
    service.providers.closed = True

    def unexpected(*args, **kwargs):
        """Catch lookups and connections before any side effect."""
        pytest.fail("The directory touched the network.")

    monkeypatch.setattr(socket, "getaddrinfo", unexpected)
    monkeypatch.setattr(socket.socket, "connect", unexpected)
    monkeypatch.setattr(socket.socket, "connect_ex", unexpected)
    return service


def test_directory_is_offline_and_leaves_the_workspace_untouched(offline, monkeypatch):
    """Even with collection closed, reading the release needs no workspace data or network."""
    service = offline
    monkeypatch.setattr(service.db, "connect", lambda: pytest.fail("Unexpected database access."))
    directory = service.source_directory()
    assert SourceDirectory.model_validate(directory).revision == 21
    item, search, *employers = directory["items"]
    assert search["kind"] == "career_ops" and search["key"] == "career-ops"
    assert search["schedule"] == {"kind": "interval", "minutes": 1440}
    assert search["config"] == {
        "destination": "https://mcp.career-ops.org/mcp",
        "days": 14,
        "searches": [],
    }
    assert {"DE", *search["other_countries"]} == DIRECTORY.cities().keys()
    assert Counter(entry["kind"] for entry in employers) == {
        "greenhouse": 38,
        "personio": 64,
        "phenom": 1,
        "radancy": 1,
        "suxess": 1,
        "typo3": 1,
        "ashby": 62,
        "lever": 17,
        "dvinci": 13,
        "successfactors": 20,
        "workday": 3,
        "softgarden": 7,
        "workable": 4,
        "avature": 1,
    }
    assert Counter(entry["country"] for entry in employers) == {
        "DE": 187,
        "GB": 5,
        "NL": 13,
        "IE": 11,
        "TR": 17,
    }
    terms_by_site = {row["site"]: row for row in service.source_schemas()["terms"]}
    assert Counter(
        (entry["schedule"]["kind"], entry["schedule"]["minutes"])
        for entry in employers
        if entry["kind"] in LISTINGS
    ) == {("interval", 30): 20, ("interval", 1440): 13}
    for entry in employers:
        assert entry["industries"]
        if entry["kind"] in ("avature", "softgarden", "workable"):
            assert entry["terms"] == terms_by_site[entry["kind"]]
            assert entry["schedule"] == {"kind": "interval", "minutes": 60}
        elif entry["kind"] in ("workday", "typo3"):
            assert entry["terms"]["status"] == "risk"
            assert entry["schedule"] == {"kind": "interval", "minutes": 1440}
        elif entry["kind"] in ("phenom", "radancy", "suxess"):
            assert entry["config"]["board"] in entry["provenance"]
            assert entry["terms"]["status"] == "unverified"
            assert entry["schedule"] == {"kind": "interval", "minutes": 1440}
        else:
            assert entry["config"]["board"] in entry["provenance"]
            if entry["kind"] not in LISTINGS:
                assert entry["schedule"] == {"kind": "interval", "minutes": 30}
    assert (item["key"], item["kind"], item["country"]) == ("arbeitnow-de", "arbeitnow", "DE")
    assert item["config"] == {"max_pages": 2, "visa_sponsorship": False}
    assert item["schedule"] == {"kind": "interval", "minutes": 60}
    terms = terms_by_site["arbeitnow"]
    assert item["terms"] == terms
    assert "location" in item["limitations"] and "pages" in item["limitations"]
    item["terms"].clear()
    item["config"]["max_pages"] = 3
    again = service.source_directory()["items"][0]
    assert again["terms"] == terms and again["config"]["max_pages"] == 2


def test_the_reviewed_libri_feed_filters_each_office_by_distance():
    """The directory covers both offices and keeps only the one in the chosen circle."""
    (entry,) = [item for item in DIRECTORY.items if item.name == "Libri"]
    assert entry.identity == ("softgarden", "libri.career.softgarden.de")
    assert entry.coverage == {"DE": ["Bad Hersfeld", "Hamburg"]}
    for selected, other, centre in (
        ("36251 Bad Hersfeld", "Hamburg, DE", 2953439),
        ("Hamburg, DE", "36251 Bad Hersfeld", 2911298),
    ):
        source = entry.resolve({"DE": None}, [selection.Circle(id=centre, km=30)])
        filters = source["config"]["filters"]
        assert matches_filters({"location": selected}, filters, require_near=True)
        assert not matches_filters({"location": other}, filters)


def test_siemens_starts_with_only_the_reviewed_cities():
    """The reviewed choice exposes the terms and confines searches to the chosen cities."""
    (entry,) = [item for item in DIRECTORY.items if item.name == "Siemens"]
    assert entry.identity == ("avature", "jobs.siemens.com/en_US/externaljobs/")
    assert entry.coverage == {"DE": ["Berlin", "Frankfurt", "Munich"]}
    assert entry.terms.status == "risk"
    selected = {"DE": ["Munich"]}
    config = entry.resolve(selected)["config"]
    assert config["filters"] == {
        "countries": ["DE"],
        "locations": ["Munich"],
        "office_ids": [2867714],
    }
    assert config["max_results"] == 20
    berlin = {"DE": ["Berlin"]}
    assert entry.resolve(berlin)["config"]["filters"]["locations"] == ["Berlin"]
    assert entry.selected({"DE": ["Hamburg"]}) == {}


def scope(cities):
    """What the owner confirmed, with these cities."""
    return managed.ConfirmedScope(
        revision=1, selection_version=1, kinds=["greenhouse"], cities=cities, excluded_keys=[]
    )


def test_a_change_of_the_list_needs_a_new_revision():
    """A running source that differs from the list in one word is not checked any more.

    Only a new revision brings the running sources up to date. Put its number here, with the
    new sum.
    """
    compared = sorted(
        [item.key, item.kind, item.country, item.cities]
        + [managed._settings(item, scope(cities)) for cities in (None, ["Munich"])]
        for item in DIRECTORY.items
        if item.country == "DE"
    )
    found = hashlib.sha256(encode(compared).encode()).hexdigest()
    assert found == "23522ef81dd2b1b58276b886220e79c4279596a41b9c7dbb6570cd689ad8ddd6"
    settings = sorted(
        [item.key, item.kind, item.coverage, item.resolve(dict.fromkeys(item.coverage))["config"]]
        for item in DIRECTORY.items
    )
    assert (DIRECTORY.revision, hashlib.sha256(encode(settings).encode()).hexdigest()) == (
        21,
        "ecc277f59d6f84268907ae3eafedc92b48bbcd393bd60689e30ae6f7c86f65ac",
    )


def test_each_board_has_one_line_in_the_order_of_the_page():
    """So a review shows the change of one source as one line."""
    path = Path(managed.__file__).with_name("directory.json")
    text = path.read_text(encoding="utf-8")
    boards = json.loads(text)
    lines = ",\n".join("  " + json.dumps(board, ensure_ascii=False) for board in boards)
    assert text == f"[\n{lines}\n]\n"
    assert boards == sorted(boards, key=lambda board: (board["kind"], board["name"].casefold()))
    for item in DIRECTORY.items:
        filters = item.resolve({item.country: None})["config"]["filters"]
        for place in item.also:
            assert place in filters["locations"]
            assert matches_filters({"location": place}, filters)


def test_octopus_energy_keeps_office_jobs_when_all_uk_cities_are_selected():
    """Keep the named offices and leave offices in other countries out of the UK selection."""
    board = next(item for item in DIRECTORY.items if item.name == "Octopus Energy")
    filters = board.resolve({"GB": None})["config"]["filters"]
    for location in ("London (GB), GB", "Manchester (GB), GB", "Newcastle (GB), GB"):
        assert matches_filters({"location": location}, filters)
    assert not matches_filters({"location": "Milan (IT), IT"}, filters)


LINE = {
    "kind": "personio",
    "board": "example-care",
    "name": "Example Care",
    "cities": ["Bremen"],
    "abroad": True,
    "also": ["Talent Pool"],
    "industries": ["health care"],
    "provenance": "https://www.example.org/careers",
    "reviewed_on": "2026-12-21",
    "limitations": "Some roles need shift work.",
}


def test_a_line_is_joined_with_what_its_provider_shares():
    """A line says only what is special about its board."""
    [board] = read_boards(json.dumps([LINE]))
    assert (board.key, board.identity) == (
        "personio-example-care",
        ("personio", "example-care"),
    )
    assert (board.country, board.cities) == ("DE", ["Bremen"])
    assert board.reviewed_on == date(2026, 12, 21)
    assert (board.config.max_results, board.schedule.minutes) == (100, 30)
    assert board.terms.site == "personio"
    [board] = read_boards(json.dumps([{**LINE, "max_results": 500}]))
    assert board.config.max_results == 500


@pytest.mark.parametrize(
    "change",
    [
        {"kind": "lever"},
        {"kind": "dvinci", "board": None},
        {"kind": "successfactors", "board": "example-care"},
        {"kind": "successfactors", "board": "jobs.example.org/portal/Care/"},
        {"kind": "dvinci", "board": "jobs.example.org/portal/Care/", "cities": []},
        {"city": "Bremen"},
        {"schedule": {"minutes": 60}},
        {"key": "care"},
        {"limitations": ""},
        {"reviewed_on": "21 December"},
        {"board": "Example Care"},
        {"also": "Bonn"},
        {"also": [28195]},
        {"cities": "Bremen"},
        {"region": "Bremen"},
        {"abroad": "false"},
        {"abroad": 0},
    ],
)
def test_a_wrong_line_is_named(change):
    """An unknown provider or field, or a value that cannot be, stops the release."""
    with pytest.raises(ValueError, match=r"directory\.json: .*Example Care"):
        read_boards(json.dumps([LINE | change]))


@pytest.mark.parametrize(
    ("cities", "here", "other"),
    [
        (None, ["Munich", "Köln", "Dusseldorf", "Berlin, Germany", "Passau"], ["Hessen"]),
        (
            ["Munich"],
            [
                "München",
                "Munich, Germany",
                "Garching bei München",
                "Berlin · Munich",
                "Köln (Remote, Germany)",
            ],
            [
                "Berlin",
                "Berlin, Germany",
                "Remote - Hamburg",
                # chai reads only the start of a place that never ends.
                " · ".join(["Berlin"] * 250 + ["Remote, Germany"]),
            ],
        ),
        (["Hanover", "Munich"], ["Hannover", "München"], ["Berlin"]),
        (["Frankfurt"], ["Frankfurt am Main"], ["Frankfurt (Oder)", "Frankfurt an der Oder"]),
        (["Essen"], ["Essen, Germany"], ["Kassel, Hessen", "Wiesbaden, Hessen, Germany"]),
        (["Hagen", "Hamm"], ["Hagen", "Hamm (Westf.)"], ["Copenhagen, Denmark", "Hammersmith"]),
        ([], [], ["Munich", "Berlin, Germany"]),
    ],
)
def test_a_board_keeps_the_jobs_of_the_chosen_cities(cities, here, other):
    """Keep the chosen cities, and national openings on boards with location filters."""
    open_to_all = ["Germany", "Remote, Germany", "Remote - EU", "Global", "Ilmenau, Germany", ""]
    abroad = ["London", "New York", "Remote, US", "Essendon", "Eugene", "Remote", "Anywhere"]
    boards = [item for item in DIRECTORY.items if item.abroad and item.country == "DE"]
    assert boards
    for item in boards:
        filters = item.resolve({"DE": cities})["config"]["filters"]
        if item.kind in LISTINGS or item.kind in (
            "workday",
            "phenom",
            "radancy",
            "suxess",
            "typo3",
        ):
            selected = [city for city in item.cities if cities is None or city in cities]
            assert filters["only_cities"] == selected
            for city in item.cities:
                assert matches_filters({"location": city}, filters) == (city in selected)
            for place in open_to_all + abroad:
                assert not matches_filters({"location": place}, filters), (item.key, place)
            continue
        for place in here + open_to_all:
            assert matches_filters({"location": place}, filters), (item.key, place)
        for place in other + abroad:
            assert not matches_filters({"location": place}, filters), (item.key, place)


@pytest.mark.parametrize(
    "place,expected",
    [
        ("Berlin, US · Bonn, DE", {"Berlin", "Bonn"}),
        ("Berlin, Connecticut, United States", {"Berlin"}),
        ("Berlin (Germany) / Vienna (Austria)", {"Berlin"}),
        ("Berlin, Germany, Vienna, Austria", {"Berlin"}),
        ("Berlin, BE, Germany", {"Berlin"}),
        ("Berlin, Germany (EU)", {"Berlin"}),
        ("Berlin, BE, 10115", {"Berlin"}),
        ("Berlin (BE)", {"Berlin"}),
        ("Berlin, DE, Remote (US)", {"Berlin"}),
        ("Frankfurt am Main (DE) - Zurich (CH)", {"Frankfurt"}),
        ("Frankfurt am Main – Frankfurt (Oder)", {"Frankfurt", "Frankfurt (Oder)"}),
        ("Frankfurt am Main, Frankfurt (Oder)", {"Frankfurt", "Frankfurt (Oder)"}),
        ("Frankfurt oder München", {"Frankfurt", "Munich"}),
        ("Frankfurt (Oder)", {"Frankfurt (Oder)"}),
        ("Frankfurt an der Oder", {"Frankfurt (Oder)"}),
        ("Frankfurt/Oder", {"Frankfurt (Oder)"}),
        ("Frankfurt Oder", {"Frankfurt (Oder)"}),
        ("Frankfurt Oder 15230", {"Frankfurt (Oder)"}),
        ("Frankfurt Oder, DE", {"Frankfurt (Oder)"}),
        ("Frankfurt Oder; Berlin", {"Frankfurt (Oder)", "Berlin"}),
        ("[Frankfurt Oder]", {"Frankfurt (Oder)"}),
        ("Frankfurt oder (nach Absprache) München", {"Frankfurt", "Munich"}),
    ],
)
def test_named_cities_on_reviewed_boards(place, expected):
    """The checker and each board keep every named city, including both Frankfurts."""
    from chai.jobs.posting import CITIES, names_city

    assert {city for city in CITIES if names_city(place, city)} == expected
    # DE opens the remote job to other cities without naming them.
    germany_wide = place == "Berlin, DE, Remote (US)"
    choices = sorted(expected | {"Frankfurt", "Frankfurt (Oder)"})
    for kind in ("greenhouse", "personio", "dvinci", "successfactors", "ashby", "lever"):
        listing = kind in ("dvinci", "successfactors")
        board = "jobs.example.org/" if listing else "example"
        row = LINE | {"kind": kind, "board": board, "cities": choices}
        if kind == "lever":
            row["region"] = "eu"
        [entry] = read_boards(json.dumps([row]))
        for city in choices:
            filters = entry.resolve({"DE": [city]})["config"]["filters"]
            keep = city in expected or (germany_wide and not listing)
            assert matches_filters({"location": place}, filters) == keep


def test_a_remote_job_stays_although_the_employer_has_an_office_elsewhere():
    """Greenhouse gives the offices beside the place of a job: "Remote, Germany · Berlin"."""
    jobs = {
        "Nurse": ("Remote, Germany", "Berlin"),
        "Buyer": ("Hybrid", "Munich"),
        "Tutor": ("Germany", "Berlin"),
        "Baker": ("Berlin, Germany", None),
        "Coach": ("Köln (Remote, Germany)", "Berlin"),
        "Clerk": ("Remote, US", "Berlin"),
    }
    posts = [
        greenhouse_post(number, number, title, place)
        for number, (title, (place, _)) in enumerate(jobs.items(), 1)
    ]
    offices = [
        {"id": number, "name": office, "departments": [{"jobs": [{"id": number}]}]}
        for number, (_, office) in enumerate(jobs.values(), 1)
        if office
    ]

    def request(url, **_):
        """The offices or the listing of the board."""
        answer = {"offices": offices} if url.endswith("/offices") else {"jobs": posts}
        return json.dumps(answer).encode()

    [board] = checked_directory(1, [employer() | {"abroad": True}]).items
    source = {"name": board.name} | board.resolve({"DE": ["Munich"]})
    kept = company.collect(source, request, feeds.html_text)
    assert {(job["title"], job["location"]) for job in kept} == {
        ("Nurse", "Remote, Germany · Berlin"),
        ("Buyer", "Hybrid · Munich"),
        ("Coach", "Köln (Remote, Germany) · Berlin"),
    }


def test_a_german_board_is_cut_only_if_it_has_more_cities_than_the_chosen_ones():
    """Its places need no country, and what it writes without a city can be anywhere."""

    def kept(cities, chosen):
        """Which jobs stay of an employer in these cities."""
        [item] = checked_directory(1, [employer() | {"cities": cities}]).items
        filters = item.resolve({"DE": chosen})["config"].get("filters") or {}
        places = ("Bremen", "Kiel", "Ilmenau")
        return [place for place in places if matches_filters({"location": place}, filters)]

    everything = ["Bremen", "Kiel", "Ilmenau"]
    assert kept(["Bremen", "Kiel"], None) == everything
    assert kept(["Bremen", "Kiel"], ["Kiel"]) == ["Kiel", "Ilmenau"]
    assert kept(["Bremen"], ["Bremen"]) == kept([], ["Kiel"]) == everything


def test_a_small_town_chosen_by_name_brings_no_jobs_of_the_other_towns():
    """The list of large cities does not know the towns of such an employer."""
    item = next(item for item in DIRECTORY.items if item.name == "Scheidt")
    filters = item.resolve({"DE": ["Rinteln"]})["config"]["filters"]
    kept = [town for town in item.cities if matches_filters({"location": town}, filters)]
    assert kept == ["Rinteln"]


def test_every_city_is_written_in_one_way():
    """A choice of "Munich" would miss an employer in "München"."""
    german = {city for item in DIRECTORY.items for city in item.coverage.get("DE", [])}
    towns = {city for city in german - set(CITIES) if places.suggest(city)[0]["name"] == city}
    assert german <= set(CITIES) | towns
    cities = [city for names in DIRECTORY.cities().values() for city in names]
    assert len({place_names(city) for city in cities}) == len(cities)


def test_directory_requires_owner_authority(collection):
    """A scoped agent cannot read the directory even through the shared service."""
    agent = token_actor("t", "Synthetic", "agent", "discovery")
    with acting_as(agent), pytest.raises(DomainError) as denied:
        collection[1].source_directory()
    assert denied.value.status == 403 and denied.value.code == "forbidden"


def test_owner_can_read_the_directory_over_rest(app, client):
    """The literal route takes precedence over a lookup by source id."""
    response = client.get("/api/v1/sources/directory")
    assert response.status_code == 200
    directory = SourceDirectory.model_validate(app.state.discovery.source_directory())
    assert response.json() == directory.model_dump(mode="json")


def employer(kind="greenhouse"):
    """Build a reviewed, fictional employer option with its own terms."""
    return {
        "key": f"{kind}-care",
        "name": "Example Care",
        "kind": kind,
        "config": {"board": "example-care"},
        "country": "DE",
        "cities": ["Bremen"],
        "industries": ["health care"],
        "schedule": {"minutes": 120},
        "reviewed_on": date(2026, 12, 21),
        "provenance": "Example Care public careers page",
        "terms": {
            "site": kind,
            "name": "Example Care",
            "status": "ok",
            "note": "The employer allows personal use.",
            "url": "https://example.org/terms",
        },
        "limitations": "The board includes jobs outside Bremen.",
    }


def test_employer_identity_is_scoped_to_the_provider():
    """Two providers can use the same board identifier."""
    items = [employer(), employer("personio")]
    directory = checked_directory(1, items)
    assert [row.kind for row in directory.items] == ["greenhouse", "personio"]
    assert all(row.config.board == "example-care" for row in directory.items)
    assert all(row.terms.name == "Example Care" for row in directory.items)


@pytest.mark.parametrize("change", [{"key": "other"}, {"config": {"board": "other"}}])
def test_repeated_keys_and_boards_are_refused(change):
    """Neither a renamed board nor a key reused for another board is unambiguous."""
    with pytest.raises(ValueError, match="Duplicate"):
        checked_directory(1, [employer(), employer() | change])


@pytest.mark.parametrize(
    "change",
    [
        {"kind": "auto", "url": "https://example.org"},
        {"kind": "sites"},
        {"kind": "breezy"},
        {"kind": "rss"},
        {"kind": "lever"},
        {"url": "https://example.org"},
        {"config": {"board": "care", "url": "https://example.org"}},
        {"config": {"board": "care", "filters": {}}},
        {"config": {"board": "care", "max_results": 2001}},
        {"config": {"board": "care", "max_results": 0}},
        {"filters": {"locations": ["Berlin"]}},
        {"cities": [28195]},
        {"config": {}},
        {"schedule": {"minutes": 14}},
        {"schedule": {"minutes": 43201}},
        {"terms": employer("personio")["terms"]},
        {"terms": employer()["terms"] | {"status": "blocked"}},
        {"terms": employer()["terms"] | {"url": "https://example.org/terms?token=private"}},
        {"terms": employer()["terms"] | {"url": "https://owner@example.org/terms"}},
        *(
            {"config": {"board": board}}
            for board in (
                ".",
                "..",
                "a/../b",
                "example.org",
                "-care",
                "care-",
                "Care",
                "care%2f",
                "xn--care",
                "a" * 64,
            )
        ),
    ],
)
def test_invalid_release_entries_fail_before_resolution(change, monkeypatch):
    """No malformed release entry can reach URL detection or a provider."""

    def unexpected(*args, **kwargs):
        """Fail even if resolution would silently drop an invalid field."""
        pytest.fail("Invalid configuration reached the resolver.")

    monkeypatch.setattr("chai.jobs.discovery.directory.resolve_source", unexpected)
    with pytest.raises(ValueError):
        checked_directory(1, [employer() | change])


def test_blocked_terms_link_is_refused():
    """A local review cannot override the shared block list."""
    item = employer()
    item["terms"]["url"] = "https://www.stepstone.de/terms"
    with pytest.raises(DomainError) as denied:
        checked_directory(1, [item])
    assert denied.value.code == "blocked_site"


UNCONFIRMED = {"confirmed": None, "confirmation_version": 0, "yours": None, "waiting": 0}


def selection_body(state, **changes):
    """Build a full replacement from the versions the owner read."""
    return {
        "expected_version": state["version"],
        "expected_generation": state["generation"],
        "expected_directory_revision": state["directory_revision"],
        "selection": {"country": "DE", "cities": None, "kinds": [], "excluded_keys": []} | changes,
    }


@pytest.mark.parametrize("kinds", [[], ["arbeitnow"]])
def test_selection_is_saved_offline_without_touching_collection(offline, kinds):
    """Selecting none or a paused manual provider leaves all collection rows alone."""
    offline.create_source(SourceCreate(name="Manual", kind="arbeitnow"))
    db = offline.db

    def untouched():
        """Compare every collection row and all unrelated settings."""
        return [
            db.all(f"SELECT * FROM {table}")
            for table in ("sources", "tasks", "collection_runs", "providers", "jobs")
        ] + [
            db.all(
                "SELECT * FROM settings WHERE key NOT IN "
                "('source_selection','source_directory:arbeitnow-de')"
            )
        ]

    before = untouched()
    initial = offline.source_selection()
    unsaved = {
        "version": 0,
        "generation": 0,
        "directory_revision": DIRECTORY.revision,
        "selection": None,
    }
    assert initial == unsaved | UNCONFIRMED
    body = selection_body(initial, kinds=kinds)
    saved = offline.save_source_selection(SelectionUpdate(**body))
    assert saved == unsaved | {"version": 1, "selection": body["selection"]}
    assert offline.source_selection() == saved | UNCONFIRMED
    assert untouched() == before
    record = db.one("SELECT data,version FROM settings WHERE key='source_directory:arbeitnow-de'")
    if kinds:
        assert record["version"] == 1
        assert json.loads(record["data"]) == {
            "kind": "arbeitnow",
            "board": None,
            "revision": DIRECTORY.revision,
        }
    else:
        assert record is None
    exported = json.loads("".join(export_records(db)))["settings"]
    assert "source_selection" not in exported and "source_directory:arbeitnow-de" not in exported


def test_unproven_stop_invalidates_a_first_selection(offline):
    """Losing continuity invalidates an open editor even before a setting exists."""
    open_continuity(offline.db)
    initial = offline.source_selection()
    offline.db.path.with_suffix(".continuity").unlink()
    open_continuity(offline.db)
    assert offline.source_selection() == initial | {"generation": initial["generation"] + 1}
    body = SelectionUpdate(**selection_body(initial))
    with pytest.raises(DomainError) as stale:
        offline.save_source_selection(body)
    assert stale.value.status == 409
    with pytest.raises(DomainError) as stale:
        offline.review_source_confirmation(body)
    assert stale.value.status == 409


def test_new_selection_requires_country_coverage(offline, monkeypatch):
    """A directory with no German options cannot offer a new German selection."""
    monkeypatch.setattr("chai.jobs.discovery.sources.DIRECTORY", checked_directory(2, []))
    body = selection_body(offline.source_selection())
    with pytest.raises(DomainError) as missing:
        offline.save_source_selection(SelectionUpdate(**body))
    assert missing.value.status == 422


def test_selection_requires_owner_authority(collection):
    """Reading, reviewing and saving choices enforce access below the REST layer."""
    _, service = collection
    body = SelectionUpdate(**selection_body(service.source_selection()))
    agent = token_actor("t", "Synthetic", "agent", "discovery")
    with acting_as(agent):
        with pytest.raises(DomainError) as read:
            service.source_selection()
        with pytest.raises(DomainError) as write:
            service.save_source_selection(body)
        with pytest.raises(DomainError) as review:
            service.review_source_confirmation(body)
    assert read.value.status == write.value.status == review.value.status == 403
    assert service.source_selection()["selection"] is None


def release(monkeypatch, revision, *items):
    """Replace the release without changing the saved workspace."""
    directory = checked_directory(revision, list(items))
    monkeypatch.setattr("chai.jobs.discovery.sources.DIRECTORY", directory)


def proposal(offline, **changes):
    """Build a proposal from the versions in the current release and workspace."""
    return SelectionUpdate(**selection_body(offline.source_selection(), **changes))


@pytest.mark.parametrize(
    "change",
    [
        {"key": "other"},
        {"config": {"board": "other"}},
        employer("personio") | {"key": "greenhouse-care"},
    ],
)
def test_exclusion_survives_a_gap_in_the_directory(offline, monkeypatch, change):
    """Neither side of an excluded key and board can be reassigned in a later release."""
    release(monkeypatch, 2, employer())
    choice = {"kinds": ["greenhouse"], "excluded_keys": ["greenhouse-care"]}
    saved = offline.save_source_selection(proposal(offline, **choice))
    release(monkeypatch, 3)
    body = proposal(offline, **choice)
    assert offline.review_source_confirmation(body)["items"] == []

    release(monkeypatch, 4, employer() | change)
    body = proposal(offline, **choice)
    for operation in (offline.review_source_confirmation, offline.save_source_selection):
        with pytest.raises(DomainError) as conflict:
            operation(body)
        assert conflict.value.status == 409 and conflict.value.code == "directory_conflict"
    assert offline.source_selection() == saved | UNCONFIRMED | {"directory_revision": 4}


@pytest.mark.parametrize("change", [{"key": "other"}, {"config": {"board": "other"}}])
def test_selection_remembers_watches_and_out_of_scope_exclusions(offline, monkeypatch, change):
    """Keep distinct providers and remember both boards after clearing the search."""
    release(monkeypatch, 2, employer(), employer("personio"))
    choice = {"kinds": ["personio"], "excluded_keys": ["greenhouse-care"], "cities": ["Bremen"]}
    offline.save_source_selection(proposal(offline, **choice))
    records = offline.db.all("SELECT * FROM settings WHERE key GLOB 'source_directory:*'")
    assert {row["key"]: json.loads(row["data"]) for row in records} == {
        f"source_directory:{kind}-care": {"kind": kind, "board": "example-care", "revision": 2}
        for kind in ("personio", "greenhouse")
    }

    renamed = employer() | {"name": "Care Center", "schedule": {"minutes": 180}}
    release(monkeypatch, 3, renamed, employer("personio"))
    choice["kinds"] = ["greenhouse"]
    edit = proposal(offline, **choice)
    assert offline.review_source_confirmation(edit)["items"][0]["status"] == "excluded"
    offline.save_source_selection(edit)

    moved = renamed | {"cities": ["Hamburg"]} | change
    release(monkeypatch, 4, moved, employer("personio"))
    choice["kinds"] = []
    empty = proposal(offline, **choice)
    for operation in (offline.review_source_confirmation, offline.save_source_selection):
        with pytest.raises(DomainError) as conflict:
            operation(empty)
        assert conflict.value.code == "directory_conflict"

    unrelated = proposal(offline, kinds=["personio"])
    assert offline.review_source_confirmation(unrelated)["items"][0]["status"] == "proposed"
    offline.save_source_selection(proposal(offline))
    other = employer("personio") | {"key": "other"}
    release(monkeypatch, 5, other)
    with pytest.raises(DomainError) as conflict:
        offline.review_source_confirmation(proposal(offline, kinds=["personio"]))
    assert conflict.value.code == "directory_conflict"
    assert offline.db.all("SELECT * FROM settings WHERE key GLOB 'source_directory:*'") == records


def selection_without_reservations(offline, **changes):
    """Simulate a saved selection whose directory history is missing."""
    choice = selection_body(offline.source_selection(), **changes)["selection"]
    offline.db.execute(
        "INSERT INTO settings(key,data,updated_at) VALUES('source_selection',?,'2026-01-01')",
        (json.dumps(choice),),
    )


@pytest.mark.parametrize("removal", [{"kinds": ["personio"], "cities": ["Bremen"]}, {}])
def test_unknown_old_exclusion_requires_separate_removal(offline, monkeypatch, removal):
    """Do not assign a replacement board to an old exclusion or expand through it."""
    choice = {"kinds": ["personio"], "cities": ["Bremen"]}
    selection_without_reservations(offline, **choice, excluded_keys=["greenhouse-care"])
    release(monkeypatch, 2, employer(), employer("personio"))
    current = offline.source_selection()
    for change in (
        {"excluded_keys": ["greenhouse-care"]},
        {"cities": None},
        {"kinds": ["greenhouse"]},
    ):
        body = SelectionUpdate(**selection_body(current, **(choice | change)))
        for operation in (offline.review_source_confirmation, offline.save_source_selection):
            with pytest.raises(DomainError) as conflict:
                operation(body)
            assert conflict.value.code == "unknown_exclusion"
    removed = offline.save_source_selection(SelectionUpdate(**selection_body(current, **removal)))
    assert removed["selection"]["excluded_keys"] == []
    assert not offline.db.one("SELECT * FROM settings WHERE key='source_directory:greenhouse-care'")
    expanded = SelectionUpdate(**selection_body(removed, kinds=["greenhouse"]))
    assert offline.review_source_confirmation(expanded)["items"][0]["status"] == "proposed"


@pytest.mark.parametrize(
    ("suffix", "change"),
    [
        ("bad_key", {}),
        ("other", {"kind": "unknown"}),
        ("other", {"board": "xn--private"}),
        ("other", {"board": "Private"}),
        ("other", {"board": None}),
        ("other", {"kind": "arbeitnow"}),
        ("other", {"revision": True}),
        ("other", {"revision": 0}),
        ("other", {"extra": "private"}),
        ("other", {"kind": "arbeitnow", "board": None}),
    ],
)
def test_invalid_or_duplicate_history_fails_after_version_checks(offline, suffix, change):
    """Reject inconsistent private rows without returning their contents."""
    initial = offline.source_selection()
    current = offline.save_source_selection(
        SelectionUpdate(**selection_body(initial, kinds=["arbeitnow"]))
    )
    data = {"kind": "personio", "board": "private", "revision": 2} | change
    offline.db.execute(
        "INSERT INTO settings(key,data,updated_at) VALUES(?,?,'2026-01-01')",
        ("source_directory:" + suffix, json.dumps(data)),
    )
    for operation in (offline.review_source_confirmation, offline.save_source_selection):
        with pytest.raises(DomainError) as stale:
            operation(SelectionUpdate(**selection_body(initial)))
        assert stale.value.code == "conflict"
        with pytest.raises(DomainError) as invalid:
            operation(SelectionUpdate(**selection_body(current)))
        assert invalid.value.status == 409 and invalid.value.code == "directory_history"
        assert "private" not in invalid.value.message and invalid.value.details is None
    assert offline.source_selection() == current | UNCONFIRMED


@pytest.mark.parametrize(
    "data",
    [
        '{"kind":"greenhouse","board":"example-care","board":"other","revision":2}',
        '{"kind":"greenhouse","kind":"personio","board":"example-care","revision":2}',
        r'{"kind":"greenhouse","board":"example-care","revision":2,"revisi\u006fn":2}',
    ],
)
def test_duplicate_reservation_fields_block_review_and_unchanged_save(offline, monkeypatch, data):
    """A competing field cannot detach an excluded board from its original key."""
    release(monkeypatch, 2, employer())
    choice = {"kinds": ["greenhouse"], "excluded_keys": ["greenhouse-care"]}
    offline.save_source_selection(proposal(offline, **choice))
    offline.db.execute(
        "UPDATE settings SET data=? WHERE key='source_directory:greenhouse-care'", (data,)
    )
    release(monkeypatch, 3, employer() | {"key": "other"})
    body = proposal(offline, **choice)
    for operation in (offline.review_source_confirmation, offline.save_source_selection):
        with pytest.raises(DomainError) as invalid:
            operation(body)
        assert invalid.value.status == 409 and invalid.value.code == "directory_history"


def test_failed_selection_rolls_back_the_destination(offline, monkeypatch):
    """A failed event cannot leave the choice or its private history behind."""
    body = proposal(offline, kinds=["arbeitnow"])

    def fail(*args, **kwargs):
        """Stop the save at its last step."""
        raise RuntimeError("event failed")

    monkeypatch.setattr(selection.events, "record", fail)
    with pytest.raises(RuntimeError, match="event failed"):
        offline.save_source_selection(body)
    assert offline.source_selection()["selection"] is None
    assert not offline.db.all("SELECT * FROM settings WHERE key GLOB 'source_directory:*'")


def test_a_choice_of_cities_survives_directory_changes(offline, monkeypatch):
    """National options still apply locally. Removed options stay until the owner drops them."""
    feed = offline.source_directory()["items"][0]
    local = [employer(), employer("personio") | {"cities": ["Hamburg"]}]
    release(monkeypatch, 2, feed, *local)

    def save(state, **changes):
        """Use the last read versions to save the complete Bremen selection."""
        choice = {
            "cities": ["Bremen"],
            "kinds": ["greenhouse", "arbeitnow"],
            "excluded_keys": ["greenhouse-care", "arbeitnow-de"],
        }
        return offline.save_source_selection(
            SelectionUpdate(**selection_body(state, **(choice | changes)))
        )

    initial = offline.source_selection()
    for change in ({"kinds": ["personio"]}, {"excluded_keys": ["personio-care"]}):
        with pytest.raises(DomainError) as invalid:
            save(initial, **change)
        assert invalid.value.status == 422

    saved = save(initial)
    assert saved["selection"]["kinds"] == ["arbeitnow", "greenhouse"]
    assert saved["selection"]["excluded_keys"] == ["arbeitnow-de", "greenhouse-care"]
    assert save(saved, kinds=["arbeitnow", "greenhouse"]) == saved
    with pytest.raises(DomainError) as stale:
        save(initial)
    assert stale.value.status == 409 and stale.value.details["current_version"] == 1
    (event,) = offline.db.all(
        "SELECT kind, payload FROM events WHERE subject_id='source_selection'"
    )
    assert event["kind"] == "source_selection_updated"
    assert json.loads(event["payload"]) == {"version": 1}

    release(monkeypatch, 3, feed)
    with pytest.raises(DomainError) as stale:
        save(saved, kinds=["personio"])
    assert stale.value.status == 409
    current = offline.source_selection()
    assert current == saved | UNCONFIRMED | {"directory_revision": 3}
    review = offline.review_source_confirmation(
        SelectionUpdate(**selection_body(current, **current["selection"]))
    )
    assert review["selection"] == current["selection"]
    assert [(row["key"], row["status"]) for row in review["items"]] == [
        ("arbeitnow-de", "excluded")
    ]
    unavailable = SelectionUpdate(
        **selection_body(current, cities=["Bremen"], kinds=["greenhouse"])
    )
    assert offline.review_source_confirmation(unavailable)["items"] == []
    changed = save(current, kinds=["greenhouse"])
    assert changed["version"] == 2 and changed["selection"]["cities"] == ["Bremen"]
    assert changed["selection"]["excluded_keys"] == saved["selection"]["excluded_keys"]
    monkeypatch.setattr("chai.jobs.discovery.sources.DIRECTORY", checked_directory(4, []))
    assert save(offline.source_selection(), kinds=["greenhouse"]) == changed | {
        "directory_revision": 4
    }
    cleared = save(offline.source_selection(), cities=None, kinds=[], excluded_keys=[])
    with pytest.raises(DomainError) as missing:
        save(cleared)
    assert missing.value.status == 422 and offline.source_selection() == cleared | UNCONFIRMED


def test_a_city_can_be_chosen_where_only_national_employers_hire(offline, monkeypatch):
    """Not one that nobody knows. A saved one stays, also after a release without it."""
    release(monkeypatch, 2, employer() | {"cities": ["Bremen", "Ilmenau"]})
    for cities in (["Atlantis"], ["München"], ["Bremen", ""]):
        with pytest.raises(DomainError) as refused:
            offline.save_source_selection(proposal(offline, cities=cities))
        assert (refused.value.status, refused.value.code) == (422, "city")
    saved = offline.save_source_selection(
        proposal(offline, cities=["Passau", "Ilmenau", "Bremen", "Passau"])
    )
    assert saved["selection"]["cities"] == ["Bremen", "Ilmenau", "Passau"]
    release(monkeypatch, 3, employer())
    offline.save_source_selection(proposal(offline, cities=["Ilmenau"]))
    offline.save_source_selection(proposal(offline, cities=["Bremen"]))
    with pytest.raises(DomainError):
        offline.save_source_selection(proposal(offline, cities=["Ilmenau"]))


@pytest.mark.parametrize(
    ("line", "yours"),
    [
        ("Where: München or remote", ["Munich"]),
        ("Where: Frankfurt oder München", ["Frankfurt", "Munich"]),
        ("Where: Frankfurt (Oder) und Frankfurt am Main", ["Frankfurt", "Frankfurt (Oder)"]),
        ("Where: Frankfurt (Oder)", ["Frankfurt (Oder)"]),
        ("Where: Frankfurt am Main, Koeln", ["Cologne", "Frankfurt"]),
        ("Where: Passau", ["Passau"]),
        ("Where: Bayern", None),
        ("Where: Hessen", None),
        ("Where: Ilmenau", None),
        ("I like Munich", None),
    ],
)
def test_the_choice_names_the_cities_the_owner_looks_in(collection, line, yours):
    """None, where the owner has named no city, says nothing about where to look."""
    workspace, service = collection
    PreferencesService(workspace).update_preferences(
        "looking_for", PreferencesUpdate(expected_version=0, items=[{"text": line}])
    )
    assert service.source_selection()["yours"] == yours


SELECTION = "/api/v1/sources/directory/selection"
REVIEW = "/api/v1/sources/directory/review"


@pytest.mark.parametrize("kinds", [[], ["arbeitnow"]])
def test_review_during_pause_leaves_the_proposal_unsaved(client, kinds):
    """The owner can review a first proposal locally with automation paused."""
    client.patch("/api/v1/automation", json={"paused": True}).raise_for_status()
    current = client.get(SELECTION).json()
    body = selection_body(current, kinds=kinds)
    response = client.post(REVIEW, json=body)
    assert response.status_code == 200
    review = response.json()
    assert review["selection"] == body["selection"] and review["stopping"] == []
    proposed = {"key": "arbeitnow-de", "status": "proposed", "manual_sources": []}
    assert review["items"] == ([proposed | {"effect": "start", "watch": None}] if kinds else [])
    assert client.get(SELECTION).json() == current


def test_owner_can_only_select_directory_options(client):
    """REST refuses unreviewed sources, duplicate choices and implicit broadening."""
    initial = client.get(SELECTION).json()
    assert initial["selection"] is None
    for change in (
        {"country": "IS"},
        {"cities": ["Unknown"]},
        {"kinds": ["rss"]},
        {"excluded_keys": ["other"]},
        {"kinds": ["arbeitnow", "arbeitnow"]},
        {"excluded_keys": ["arbeitnow-de", "arbeitnow-de"]},
        {"config": {"max_pages": 3}},
        {"url": "https://example.org"},
    ):
        body = selection_body(initial, **change)
        assert client.put(SELECTION, json=body).status_code == 422
        assert client.post(REVIEW, json=body).status_code == 422
    incomplete = selection_body(initial)
    del incomplete["selection"]["cities"]
    assert client.put(SELECTION, json=incomplete).status_code == 422
    assert client.post(REVIEW, json=incomplete).status_code == 422
    assert client.get(SELECTION).json() == initial


def test_restore_preserves_selection_but_invalidates_an_open_edit(
    app, client, tmp_path, monkeypatch
):
    """A fresh session in recovery cannot replay an edit at the same version."""
    release(monkeypatch, 2, employer())
    initial = client.get(SELECTION).json()
    saved = client.put(SELECTION, json=selection_body(initial, kinds=["greenhouse"])).json()
    assert saved["version"] == 1
    backup = tmp_path / "backup.sqlite"
    app.state.workspace.db.backup(backup)
    edit = selection_body(saved)
    assert client.put(SELECTION, json=edit).json()["version"] == 2
    restored = client.post(
        "/api/v1/backup/restore",
        content=backup.read_bytes(),
        headers={"Content-Type": "application/vnd.sqlite3"},
    )
    assert restored.json()["sign_in_required"]
    assert client.get(SELECTION).status_code == 401
    auth = app.state.auth
    cookie, session = auth.login(PASSWORD)
    client.cookies.set(auth.cookie, cookie)
    client.headers["X-CSRF-Token"] = session["csrf"]
    current = client.get(SELECTION).json()
    assert current == saved | UNCONFIRMED | {"generation": saved["generation"] + 1}
    assert client.post(REVIEW, json=edit).status_code == 409
    assert client.post(REVIEW, json=selection_body(current)).status_code == 200
    assert client.put(SELECTION, json=edit).status_code == 409
    assert client.get(SELECTION).json() == current
    assert client.put(SELECTION, json=selection_body(current)).json()["version"] == 2
    release(monkeypatch, 3, employer() | {"key": "other"})
    body = selection_body(client.get(SELECTION).json(), kinds=["greenhouse"])
    assert client.post(REVIEW, json=body).status_code == 409
    assert app.state.discovery.providers.hold() == "recovery_required"
    assert not app.state.workspace.db.all("SELECT * FROM sources")


def test_review_checks_versions_before_unavailable_choices(offline, monkeypatch):
    """Stale proposals require a reload before validating kinds or inferring coverage."""
    current = offline.source_selection()
    stale = SelectionUpdate(**selection_body(current, kinds=["unknown"]))
    saved = offline.save_source_selection(SelectionUpdate(**selection_body(current)))
    with pytest.raises(DomainError) as conflict:
        offline.review_source_confirmation(stale)
    assert conflict.value.status == 409 and conflict.value.details["current_version"] == 1

    next_revision = current["directory_revision"] + 1
    release(monkeypatch, next_revision)
    body = SelectionUpdate(**selection_body(saved, kinds=["arbeitnow"]))
    with pytest.raises(DomainError) as conflict:
        offline.review_source_confirmation(body)
    assert conflict.value.status == 409
    assert offline.source_selection() == saved | UNCONFIRMED | {"directory_revision": next_revision}


def test_review_reports_possible_manual_matches_without_writing(offline, monkeypatch):
    """Report all matching rows in scope, even paused, filtered or beyond the first page."""
    local = [
        employer("personio"),
        employer(),
        employer() | {"key": "port", "cities": ["Hamburg"], "config": {"board": "port"}},
        employer() | {"key": "abroad", "country": "AT", "config": {"board": "abroad"}},
    ]
    feed = offline.source_directory()["items"][0]
    release(monkeypatch, 2, *local, feed)
    with offline.db.transaction() as conn:
        conn.executemany(
            "INSERT INTO sources(id,name,kind,config,created_at,updated_at) "
            """VALUES(?, 'A', 'personio', '{"board":"other"}', '2026-01-01', '2026-01-01')""",
            [(str(n),) for n in range(501)],
        )
    manual = offline.create_source(
        SourceCreate(
            name="Private",
            kind="personio",
            config={"board": "Example-Care"},
            url="https://example.org/care",
            filters={"titles": ["Nurse"]},
        )
    )
    second = offline.create_source(
        SourceCreate(
            name="Different", kind="personio", config={"board": "example-care"}, enabled=True
        )
    )
    feed = offline.create_source(
        SourceCreate(
            name="Filtered", kind="arbeitnow", config={"max_pages": 1, "visa_sponsorship": True}
        )
    )
    current = offline.source_selection()
    body = selection_body(
        current,
        cities=["Bremen"],
        kinds=["personio", "arbeitnow", "greenhouse"],
        excluded_keys=["arbeitnow-de"],
    )
    monkeypatch.setattr(offline, "providers", None)
    with offline.db.connect() as conn:
        before = list(conn.iterdump())
        result = offline.review_source_confirmation(SelectionUpdate(**body))
        assert list(conn.iterdump()) == before
    matches = [{"id": manual["id"], "enabled": False}, {"id": second["id"], "enabled": True}]
    kinds = {"kinds": ["arbeitnow", "greenhouse", "personio"]}
    assert result["selection"] == body["selection"] | kinds
    assert result["items"] == [
        {
            "key": "personio-care",
            "status": "manual",
            "manual_sources": sorted(matches, key=lambda row: row["id"]),
            "effect": "none",
            "watch": None,
        },
        {
            "key": "greenhouse-care",
            "status": "proposed",
            "manual_sources": [],
            "effect": "start",
            "watch": None,
        },
        {
            "key": "arbeitnow-de",
            "status": "excluded",
            "manual_sources": [{"id": feed["id"], "enabled": False}],
            "effect": "none",
            "watch": None,
        },
    ]


def test_review_uses_one_snapshot_for_versions_and_manual_sources(offline, monkeypatch):
    """A source committed after the version read appears only in the next review."""
    body = SelectionUpdate(**selection_body(offline.source_selection(), kinds=["arbeitnow"]))
    read = selection.read

    def add_source_after_read(conn, directory):
        """Simulate a different request writing between the two reads."""
        current = read(conn, directory)
        offline.create_source(SourceCreate(name="New", kind="arbeitnow"))
        return current

    with monkeypatch.context() as patch:
        patch.setattr(selection, "read", add_source_after_read)
        assert offline.review_source_confirmation(body)["items"][0]["status"] == "proposed"
    assert offline.review_source_confirmation(body)["items"][0]["status"] == "manual"


def confirm(service, body, reviewed=None):
    """Submit exactly the service's review of this proposal."""
    reviewed = reviewed or service.review_source_confirmation(body)
    return service.confirm_source_selection(
        body,
        expected_confirmation_version=reviewed["expected_confirmation_version"],
        review_digest=reviewed["review_digest"],
    )


def confirmed_board(service, monkeypatch):
    """Set up a fictional confirmed watch with an immediate scheduled check."""
    release(monkeypatch, 2, employer())
    service.providers.closed = False
    open_gate(service, "greenhouse")
    confirm(service, proposal(service, kinds=["greenhouse"]))
    return service.db.one("SELECT id FROM sources")["id"]


@pytest.mark.parametrize("delay", [1, 90])
def test_own_sources_and_directory_take_turns(offline, monkeypatch, discovery_clock, delay):
    """Alternate due groups, keeping due-time order and continuing after one empties."""
    second = employer() | {"key": "second-board", "config": {"board": "bakery"}}
    release(monkeypatch, 2, employer(), second)
    offline.providers.closed = False
    confirm(offline, proposal(offline, kinds=["greenhouse"]))
    boards = offline.db.all("SELECT source_id FROM tasks ORDER BY next_run_at,created_at,id")
    discovery_clock.advance(delay)
    own = []
    for kind, config in (
        ("sites", {"query": "writer", "providers": ["linkedin"]}),
        ("greenhouse", {"board": "bookshop"}),
        ("rss", {"url": "https://example.org/feed"}),
    ):
        source = offline.create_source(
            SourceCreate(name=kind, kind=kind, enabled=True, config=config)
        )
        own.append(source["id"])
        discovery_clock.advance(1)

    for expected in [own[0], boards[0]["source_id"], own[1], boards[1]["source_id"], own[2]]:
        assert offline.claim_task("owner")["source_id"] == expected
    assert offline.claim_task("owner") is None


def test_managed_board_uses_reviewed_places_before_details_and_limit(offline, monkeypatch):
    """Keep local and unknown places, then apply a new release to the same watch."""
    board = employer() | {
        "config": {"board": "example-care", "max_results": 3},
        "abroad": True,
    }
    release(monkeypatch, 2, board)
    offline.providers.closed = False
    open_gate(offline, "greenhouse")
    confirm(offline, proposal(offline, kinds=["greenhouse"], cities=["Bremen"]))
    (source,) = offline.list_sources()["items"]
    assert "Germany" in source["filters"]["locations"]
    assert source["filters"]["cities"] == ["Bremen"]
    assert source["config"]["max_results"] == 3
    jobs = [
        greenhouse_post(1, 1, "Analyst", "London", text=""),
        greenhouse_post(2, 2, "Developer", "Bremen"),
        greenhouse_post(5, 5, "Buyer", "Berlin, Germany"),
        greenhouse_post(3, 3, "Engineer", ""),
        greenhouse_post(4, 4, "Architect", "Remote, Germany"),
    ]
    calls = greenhouse_board(monkeypatch, {"jobs": {"jobs": jobs}, "etag": None})
    offline.run_task(offline.claim_task("worker"), "worker")
    assert [path.rsplit("/", 1)[-1] for path, _ in calls] == ["jobs", "offices"]
    assert {job["title"] for job in offline.workspace.list_jobs()["items"]} == {
        "Architect",
        "Developer",
        "Engineer",
    }

    release(monkeypatch, 3, board | {"also": ["Talent Pool"]})
    offline.schedule_due()
    updated = offline.get_source(source["id"])
    assert "Talent Pool" in updated["filters"]["locations"]
    assert updated["version"] == source["version"] + 1


def test_a_saved_choice_of_fewer_cities_stops_and_changes_what_runs(offline, monkeypatch):
    """More cities only wait. The jobs of a source follow the cities that are confirmed."""
    port = {"key": "port", "name": "Port", "config": {"board": "port"}}
    both = employer() | {"cities": ["Bremen", "Hamburg"]}
    release(monkeypatch, 2, both, employer() | port | {"cities": ["Hamburg"]})
    confirm(offline, proposal(offline, kinds=["greenhouse"], cities=["Hamburg", "Bremen"]))

    def running():
        """The cities each running source keeps jobs of."""
        return {
            row["name"]: row["filters"].get("cities")
            for row in offline.list_sources()["items"]
            if row["enabled"]
        }

    # An employer in one city has no jobs to leave out.
    before = {"Example Care": ["Bremen", "Hamburg"], "Port": None}
    assert running() == before
    for cities in (["Bremen"], None):
        offline.save_source_selection(proposal(offline, kinds=["greenhouse"], cities=cities))
        offline.schedule_due()
        assert running() == {"Example Care": ["Bremen"]}
        assert offline.source_selection()["confirmed"]["cities"] == ["Bremen"]
    offline.providers.closed = False
    assert offline.claim_task("worker")["source_name"] == "Example Care"
    confirm(offline, proposal(offline, kinds=["greenhouse"], cities=["Bremen", "Hamburg"]))
    assert running() == before


def test_managed_retry_never_promotes_a_scheduled_check(offline, monkeypatch):
    """Even a cancelled task cannot become an explicit manual check."""
    confirmed_board(offline, monkeypatch)
    (task,) = offline.list_tasks()["items"]
    offline.cancel_task(task["id"])
    with pytest.raises(DomainError, match="Reviewed sources"):
        offline.retry_task(task["id"])
    assert offline.get_task(task["id"])["state"] == "cancelled"


def test_managed_redirect_cannot_switch_tenant(offline, monkeypatch):
    """A same-provider redirect must stop before reservation and DNS for a second board."""
    confirmed_board(offline, monkeypatch)
    seen = []

    def redirect(request):
        """Return a different tenant at the same provider."""
        seen.append(str(request.url))
        return httpx.Response(302, headers={"Location": "/v1/boards/other/jobs?content=true"})

    mock_http(monkeypatch, redirect)
    claimed = offline.claim_task("worker")
    offline.run_task(claimed, "worker")
    assert seen == ["https://boards-api.greenhouse.io/v1/boards/example-care/jobs?content=true"]
    assert offline.providers.get("greenhouse")["runtime"]["total_requests"] == 1


def test_a_paste_cannot_claim_a_managed_source(offline, monkeypatch):
    """Only the authorized collector can supply a managed ID."""
    source_id = confirmed_board(offline, monkeypatch)
    with pytest.raises(DomainError, match="Reviewed sources"):
        offline.workspace.ingest_job({"posting": "Support patients.", "source_id": source_id})
    assert not offline.db.one("SELECT 1 FROM jobs")


def test_confirmation_requires_owner_before_any_reads(offline, monkeypatch):
    """Both the review proof and the grant are private to the owner."""
    body = proposal(offline, kinds=["arbeitnow"])
    reviewed = offline.review_source_confirmation(body)
    monkeypatch.setattr(offline.db, "connect", lambda: pytest.fail("Read before owner check"))
    with acting_as(token_actor("t", "Example", "agent", "discovery")):
        with pytest.raises(DomainError) as denied:
            offline.review_source_confirmation(body)
        assert denied.value.status == 403
        with pytest.raises(DomainError) as denied:
            confirm(offline, body, reviewed)
        assert denied.value.status == 403


def test_confirmation_checks_first_manual_overlap_and_does_not_adopt_it(offline):
    """A paused, edited or removed watch changes the proposal even before the first save."""
    body = proposal(offline, kinds=["arbeitnow"])
    initial = offline.review_source_confirmation(body)
    manual = offline.create_source(
        SourceCreate(name="Filtered", kind="arbeitnow", config={"max_pages": 1})
    )
    with pytest.raises(DomainError, match="review"):
        confirm(offline, body, initial)
    paused = offline.review_source_confirmation(body)
    manual = offline.update_source(manual["id"], SourcePatch(expected_version=1, name="Renamed"))
    with pytest.raises(DomainError, match="review"):
        confirm(offline, body, paused)
    edited = offline.review_source_confirmation(body)
    assert edited["version"] == 0
    assert confirm(offline, body, edited)["confirmation_version"] == 1
    assert offline.get_source(manual["id"]) == manual
    body = proposal(offline, kinds=["arbeitnow"])
    reviewed = offline.review_source_confirmation(body)
    offline.delete_source(manual["id"], manual["version"])
    with pytest.raises(DomainError, match="review"):
        confirm(offline, body, reviewed)
    offline.schedule_due()
    assert not offline.db.one("SELECT 1 FROM sources")
    reviewed = offline.review_source_confirmation(body)
    assert confirm(offline, body, reviewed)["confirmation_version"] == 2
    with pytest.raises(DomainError, match="review"):
        confirm(offline, body, reviewed)
    assert offline.list_runs()["total"] == 1


def test_confirmation_rolls_back_and_repeats_without_writing(offline, monkeypatch):
    """Failure after queue insertion rolls back reservations, consent, source and work."""
    selection_without_reservations(offline, kinds=["arbeitnow"])
    body = proposal(offline, kinds=["arbeitnow"])
    original = offline._queue_run

    def fail(*args):
        """Interrupt the operation after its final insert."""
        original(*args)
        raise RuntimeError("queue failed")

    with offline.db.connect() as conn:
        before = list(conn.iterdump())
        with monkeypatch.context() as patch:
            patch.setattr(offline, "_queue_run", fail)
            with pytest.raises(RuntimeError, match="queue failed"):
                confirm(offline, body)
        assert list(conn.iterdump()) == before
        saved = confirm(offline, body)
        assert saved["version"] == saved["confirmation_version"] == 1
        assert offline.db.one("SELECT 1 FROM settings WHERE key='source_directory:arbeitnow-de'")
        assert offline.review_source_confirmation(body)["items"][0]["status"] == "proposed"
        after = list(conn.iterdump())
        assert confirm(offline, body) == saved
        assert list(conn.iterdump()) == after
    exported = json.loads("".join(export_records(offline.db)))["settings"]
    assert not any(key.startswith("source_") for key in exported)


def test_save_only_withdraws_work_and_reconfirmation_never_retries_old_snapshots(
    offline, monkeypatch
):
    """Narrowing revokes in flight, broadening needs confirmation, old work stays dead."""
    source_id = confirmed_board(offline, monkeypatch)
    task = offline.claim_task("owner")
    offline.save_source_selection(
        proposal(offline, kinds=["greenhouse"], excluded_keys=["greenhouse-care"])
    )
    cancelled = offline.get_task(task["id"])
    assert (
        cancelled["state"] == "cancelled"
        and not cancelled["lease_owner"]
        and not cancelled["lease_until"]
    )
    offline.save_source_selection(proposal(offline, kinds=["greenhouse"]))
    offline.schedule_due()
    assert offline.claim_task("owner") is None
    assert not offline.get_source(source_id)["enabled"]
    confirm(offline, proposal(offline, kinds=["greenhouse"]))
    assert offline.get_source(source_id)["version"] == 3
    with pytest.raises(DomainError, match="Reviewed sources"):
        offline.retry_task(task["id"])
    assert offline.claim_task("new")["id"] != task["id"]


def test_manual_move_suppresses_watch_across_release_changes(offline, monkeypatch):
    """Manual work wins even when paused. Removing it cannot silently restore the watch."""
    source_id = confirmed_board(offline, monkeypatch)
    manual = offline.create_source(
        SourceCreate(name="Other", kind="greenhouse", config={"board": "other"})
    )
    assert offline.get_source(source_id)["enabled"]
    moved = offline.update_source(
        manual["id"], SourcePatch(expected_version=1, config={"board": "EXAMPLE-CARE"})
    )
    assert not offline.get_source(source_id)["enabled"]
    assert offline.claim_task("worker") is None
    offline.delete_source(manual["id"], moved["version"])
    release(monkeypatch, 3, employer())
    offline.schedule_due()
    assert offline.claim_task("worker") is None
    confirm(offline, proposal(offline, kinds=["greenhouse"]))
    assert offline.claim_task("worker")["source_id"] == source_id


def test_all_new_german_boards_wait_for_confirmation_after_upgrade(offline, monkeypatch):
    """The owner who confirmed the previous release sees every addition together."""
    old_kinds = ["softgarden", "successfactors"]
    new_names = {
        "Allianz",
        "Atos",
        "Deutsche Börse",
        "NTT DATA Business Solutions",
        "Vonovia",
        "Libri",
        "Airbus",
        "GEA",
        "ING",
        "Siemens",
    }
    previous = [
        item for item in DIRECTORY.items if item.kind in old_kinds and item.name not in new_names
    ]
    release(monkeypatch, 14, *previous)
    confirm(offline, proposal(offline, kinds=old_kinds))
    monkeypatch.setattr("chai.jobs.discovery.sources.DIRECTORY", DIRECTORY)
    assert offline.source_selection()["waiting"] == len(new_names)
    offline.schedule_due()
    state = offline.source_selection()
    assert state["waiting"] == len(new_names)
    assert state["confirmed"]["phenom_added"]
    assert state["confirmed"]["workday_added"] and state["confirmed"]["avature_added"]
    assert state["selection"]["kinds"] == old_kinds
    kinds = [*old_kinds, "workday", "avature", "phenom"]
    choice = proposal(offline, kinds=kinds)
    review = offline.review_source_confirmation(choice)
    names = {item.key: item.name for item in DIRECTORY.items}
    starts = [row for row in review["items"] if row["effect"] == "start"]
    assert {names[row["key"]] for row in starts} == new_names
    assert {
        names[row["key"]]: row["city_searches"] for row in starts if row.get("city_searches")
    } == {
        "Siemens": ["Berlin", "Frankfurt", "Munich"],
        "Allianz": ["Berlin", "Frankfurt", "München", "Unterföhring (bei München)"],
    }
    assert confirm(offline, choice, review)["waiting"] == 0
    narrower = proposal(offline, kinds=kinds, cities=["Munich"])
    changed = offline.review_source_confirmation(narrower)
    assert {
        names[row["key"]]: row["city_searches"]
        for row in changed["items"]
        if row.get("city_searches") and row["effect"] == "change"
    } == {
        "Siemens": ["Munich"],
        "Allianz": ["München", "Unterföhring (bei München)"],
    }


def test_release_additions_removals_and_rollback_before_claim(offline, monkeypatch):
    """Reconcile before a claim. What a release adds or brings back waits for the owner."""
    release(monkeypatch, 2, employer())
    confirm(offline, proposal(offline, kinds=["greenhouse"], cities=["Bremen"]))
    new = employer() | {"key": "bakery", "config": {"board": "bakery"}, "name": "Bakery"}
    away = employer() | {"key": "other", "config": {"board": "other"}, "cities": ["Hamburg"]}
    release(monkeypatch, 3, new, away, employer("personio"))
    assert offline.claim_task("worker") is None
    (source,) = offline.db.all("SELECT * FROM sources")
    assert (source["name"], source["enabled"]) == ("Example Care", 0)
    assert not offline.list_tasks(state="queued")["total"]
    assert offline.source_selection()["waiting"] == 1  # The bakery, and not the one in Hamburg.
    offline.providers.closed = False
    release(monkeypatch, 2, employer())
    assert offline.claim_task("worker") is None
    assert offline.source_selection()["waiting"] == 1
    body = proposal(offline, kinds=["greenhouse"], cities=["Bremen"])
    assert confirm(offline, body)["waiting"] == 0
    current = offline.claim_task("worker")
    assert current["source_name"] == "Example Care" and current["payload"]["source_version"] == 3
    release(monkeypatch, 4, employer(), new, away)
    offline.schedule_due()
    assert offline.list_tasks(state="running")["total"] == 1
    assert not offline.list_tasks(state="queued")["total"]
    review = offline.review_source_confirmation(
        proposal(offline, kinds=["greenhouse"], cities=["Bremen"])
    )
    assert {row["key"]: row["effect"] for row in review["items"]} == {
        "greenhouse-care": "none",
        "bakery": "start",
    }


@pytest.mark.parametrize(
    "damage",
    [
        "DELETE FROM settings WHERE key GLOB 'source_watch:*'",
        "UPDATE settings SET version=version+1 WHERE key GLOB 'source_watch:*'",
        "UPDATE settings SET data=json_set(data,'$.board','other') WHERE key GLOB 'source_watch:*'",
        "INSERT INTO settings SELECT 'source_watch:managed_greenhouse-care_other',data,version,updated_at FROM settings WHERE key GLOB 'source_watch:*'",
    ],
)
def test_broken_bindings_cannot_be_reviewed_or_run(offline, monkeypatch, damage):
    """An incomplete or ambiguous private mapping cannot turn into a manual watch."""
    source_id = confirmed_board(offline, monkeypatch)
    offline.db.execute(damage)
    body = proposal(offline, kinds=["greenhouse"])
    with pytest.raises(DomainError, match="verify"):
        offline.review_source_confirmation(body)
    with pytest.raises(DomainError, match="Reviewed sources"):
        offline.delete_source(source_id)
    assert offline.claim_task("worker") is None


def test_manual_escape_paths_are_closed_before_resolution(offline, monkeypatch):
    """Reject saved previews, edits, promotion, overrides and deletion without probing."""
    source_id = confirmed_board(offline, monkeypatch)
    monkeypatch.setattr(offline, "_resolve_source", lambda *_: pytest.fail("Unexpected resolution"))
    with pytest.raises(DomainError, match="Reviewed sources"):
        offline.run_source(SourceRunInput(source_id=source_id, preview=True))
    with pytest.raises(DomainError, match="Reviewed sources"):
        offline.update_source(source_id, SourcePatch(expected_version=1, config={"board": "other"}))
    with pytest.raises(DomainError, match="Reviewed sources"):
        offline.queue_collection(source_id, manual=False, overrides={"max_results": 10})
    for action in ("enable", "pause", "run", "delete"):
        result = offline.bulk_sources(
            SourceBulk(action=action, items=[{"id": source_id, "expected_version": 1}])
        )
        assert result["failed"] == 1
    assert offline.get_source(source_id)["version"] == 1
    assert offline.list_tasks()["items"][0]["payload"]["manual"] is False


async def test_managed_attribution_stops_before_replay_or_url_reads(offline, monkeypatch):
    """Neither an idempotency key nor a provider-origin hint lends collector authority."""
    source_id = confirmed_board(offline, monkeypatch)
    body = JobInput(source_id=source_id, url="https://example.org/care", idempotency_key="paste")
    workspace = offline.workspace
    monkeypatch.setattr(
        workspace, "replayed_job", lambda *_: pytest.fail("Replayed before attribution")
    )
    monkeypatch.setattr("chai.jobs.fetching.complete_input", lambda *_: pytest.fail("Read URL"))
    with pytest.raises(DomainError, match="Reviewed sources"):
        await jobs_create(workspace, body)
    monkeypatch.setattr("chai.jobs.job_changes.replay", lambda *_: pytest.fail("Replayed"))
    with pytest.raises(DomainError, match="Reviewed sources"):
        workspace.ingest_job(body, metadata_origin="provider")


def test_a_reused_release_destination_cannot_block_other_manual_work(offline, monkeypatch):
    """A broken release withdraws the affected watch and leaves manual checks alone."""
    source_id = confirmed_board(offline, monkeypatch)
    manual = offline.create_source(SourceCreate(name="Manual", kind="arbeitnow", enabled=True))
    release(monkeypatch, 3, employer() | {"key": "other"})
    assert offline.claim_task("owner")["source_id"] == manual["id"]
    assert not offline.get_source(source_id)["enabled"]
    assert not offline.list_tasks(source_id=source_id, state="queued")["items"]
    release(monkeypatch, 2, employer())
    assert offline.claim_task("owner") is None
    assert offline.source_selection()["waiting"] == 1
    confirm(offline, proposal(offline, kinds=["greenhouse"]))
    assert offline.claim_task("owner")["source_id"] == source_id


@pytest.mark.parametrize("after_claim", [False, True])
def test_ambiguous_watch_stops_even_after_claim(offline, monkeypatch, after_claim):
    """Replacing a second binding keeps the counts equal but breaks uniqueness."""
    second = employer() | {"key": "second-board", "config": {"board": "bakery"}}
    release(monkeypatch, 2, employer(), second)
    offline.providers.closed = False
    confirm(offline, proposal(offline, kinds=["greenhouse"]))
    first, other = offline.db.all("SELECT id FROM sources ORDER BY id")
    offline.cancel_task(offline.list_tasks(source_id=other["id"])["items"][0]["id"])
    if after_claim:
        task = offline.claim_task("owner")
        assert task["source_id"] == first["id"]
    binding, replaced = offline.db.all(
        "SELECT key,data FROM settings WHERE key GLOB 'source_watch:*' ORDER BY key"
    )
    assert binding["key"] == "source_watch:" + first["id"]
    assert "id" not in json.loads(binding["data"])
    alias = first["id"].rsplit("_", 1)[0] + "_" + other["id"].rsplit("_", 1)[1]
    with offline.db.transaction() as conn:
        conn.execute("DELETE FROM sources WHERE id=?", (other["id"],))
        conn.execute(
            "INSERT INTO sources(id,name,kind,config,enabled,schedule,created_at,updated_at) "
            "SELECT ?,name,kind,config,enabled,schedule,created_at,updated_at FROM sources WHERE id=?",
            (alias, first["id"]),
        )
        conn.execute(
            "UPDATE settings SET key=?,data=? WHERE key=?",
            ("source_watch:" + alias, binding["data"], replaced["key"]),
        )
    manual = offline.create_source(SourceCreate(name="Other", kind="arbeitnow", enabled=True))
    mock_http(monkeypatch, lambda *_: pytest.fail("Sent a request for an ambiguous watch."))
    if after_claim:
        offline.run_task(task, "owner")
    assert offline.claim_task("owner")["source_id"] == manual["id"]
    # The personal source has the first turn. The invalid watch must fail on its own turn.
    assert offline.claim_task("owner") is None
    assert offline.providers.get("greenhouse")["runtime"]["total_requests"] == 0
    assert (
        offline.db.one("SELECT state FROM tasks WHERE source_id=?", (first["id"],))["state"]
        == "cancelled"
    )


@pytest.mark.parametrize("history", ["bound", "new", "reused_key"])
def test_manual_overlap_follows_the_destination_across_a_broken_release(
    offline, monkeypatch, history
):
    """Keep earlier reservations and suppress new overlaps before the next release."""
    changed = employer() | {"key": "substitute"}
    if history == "bound":
        confirmed_board(offline, monkeypatch)
        release(monkeypatch, 3, changed)
        offline.schedule_due()
    else:
        original = employer() | {"key": "bakery", "config": {"board": "bakery"}}
        release(monkeypatch, 2, original)
        confirm(offline, proposal(offline, kinds=["greenhouse"]))
        overlap = employer() if history == "new" else employer() | {"key": "bakery"}
        release(monkeypatch, 3, overlap)
    manual = offline.create_source(
        SourceCreate(name="Manual", kind="greenhouse", config={"board": "example-care"})
    )
    offline.delete_source(manual["id"], manual["version"])
    release(monkeypatch, 4, employer() if history == "bound" else changed)
    offline.providers.closed = False
    assert offline.claim_task("owner") is None
    if history == "new":
        # A fresh overlap reserved its original key before the scheduler ran.
        release(monkeypatch, 5, employer())
        assert offline.claim_task("owner") is None
    confirm(offline, proposal(offline, kinds=["greenhouse"]))
    assert offline.claim_task("owner")["source_name"] == "Example Care"


@pytest.mark.parametrize("removal", ["before", "after", "before_restore"])
def test_an_unseen_destination_needs_its_own_fresh_review(offline, monkeypatch, removal, tmp_path):
    """Confirming a release without a suppressed watch cannot reactivate it later."""
    care = confirmed_board(offline, monkeypatch)
    manual = offline.create_source(
        SourceCreate(name="Manual", kind="greenhouse", config={"board": "example-care"})
    )
    bakery = employer() | {"name": "Bakery", "key": "bakery", "config": {"board": "bakery"}}
    release(monkeypatch, 3, bakery)
    offline.schedule_due()
    if removal != "after":
        offline.delete_source(manual["id"], manual["version"])
    if removal == "before_restore":
        backup = tmp_path / "earlier.sqlite"
        offline.db.backup(backup)
        restore_database(offline.workspace, backup)
        offline.complete_recovery()
    body = proposal(offline, kinds=["greenhouse"])
    review = offline.review_source_confirmation(body)
    assert [row["key"] for row in review["items"]] == ["bakery"]
    confirm(offline, body, review)
    if removal == "after":
        offline.delete_source(manual["id"], manual["version"])
    release(monkeypatch, 4, bakery, employer())
    offline.schedule_due()
    assert not offline.get_source(care)["enabled"]
    assert offline.claim_task("worker")["source_name"] == "Bakery"
    assert offline.claim_task("worker") is None
    confirm(offline, proposal(offline, kinds=["greenhouse"]))
    assert offline.claim_task("worker")["source_id"] == care


@pytest.mark.parametrize("action", ["move", "delete"])
def test_manual_watch_leaving_a_new_board_before_reconciliation(offline, monkeypatch, action):
    """A manual edit can remove the only visible overlap before the next worker tick."""
    confirmed_board(offline, monkeypatch)
    manual = offline.create_source(
        SourceCreate(name="Manual", kind="greenhouse", config={"board": "bakery"})
    )
    bakery = employer() | {"name": "Bakery", "key": "bakery", "config": {"board": "bakery"}}
    release(monkeypatch, 3, employer(), bakery)
    if action == "move":
        offline.update_source(
            manual["id"], SourcePatch(expected_version=manual["version"], config={"board": "other"})
        )
    else:
        offline.delete_source(manual["id"], manual["version"])
    offline.schedule_due()
    assert not offline.db.one("SELECT 1 FROM sources WHERE name='Bakery' AND enabled=1")
    assert offline.claim_task("owner")["source_name"] == "Example Care"
    assert offline.claim_task("owner") is None
    confirm(offline, proposal(offline, kinds=["greenhouse"]))
    assert offline.claim_task("owner")["source_name"] == "Bakery"


def test_another_manual_overlap_invalidates_a_pending_takeover(offline, monkeypatch):
    """A review after one removal cannot authorize a later takeover of the same board."""
    source = confirmed_board(offline, monkeypatch)
    body = proposal(offline, kinds=["greenhouse"])
    for _ in range(2):
        before = offline.review_source_confirmation(body)
        manual = offline.create_source(
            SourceCreate(name="Care", kind="greenhouse", config={"board": "example-care"})
        )
        offline.delete_source(manual["id"], manual["version"])
        with pytest.raises(DomainError, match="review"):
            confirm(offline, body, before)
    assert not offline.get_source(source)["enabled"]
    confirm(offline, body)
    assert offline.get_source(source)["enabled"]


@pytest.mark.parametrize("phase", ["initial", "saved", "narrowed", "excluded"])
def test_manual_cycles_without_current_authority_need_a_new_review(offline, phase):
    """Neither an empty grant nor the absence of one can hide a transient manual watch."""
    first = proposal(offline, kinds=["arbeitnow"])
    if phase == "saved":
        offline.save_source_selection(first)
    elif phase == "narrowed":
        confirm(offline, first)
        offline.save_source_selection(proposal(offline))
    elif phase == "excluded":
        confirm(offline, proposal(offline, kinds=["arbeitnow"], excluded_keys=["arbeitnow-de"]))
    saved = offline.source_selection()
    authority = offline.db.one("SELECT * FROM settings WHERE key='source_confirmation'")
    body = proposal(offline, kinds=["arbeitnow"])
    for _ in range(2):
        before = offline.review_source_confirmation(body)
        paused = offline.create_source(SourceCreate(name="Manual", kind="arbeitnow"))
        offline.delete_source(paused["id"], paused["version"])
        with pytest.raises(DomainError, match="review"):
            confirm(offline, body, before)
        assert offline.source_selection() == saved
        assert offline.db.one("SELECT * FROM settings WHERE key='source_confirmation'") == authority
        assert not offline.db.one("SELECT 1 FROM sources WHERE enabled=1")
        assert not offline.list_tasks(state="queued")["items"]
    confirm(offline, body)
    assert offline.list_tasks(state="queued")["total"] == 1


@pytest.mark.parametrize("first_approval", [False, True])
def test_manual_board_removed_before_first_release_needs_explicit_review(
    offline, monkeypatch, first_approval
):
    """A later directory entry cannot silently take over a former manual destination."""
    bakery = employer() | {"name": "Bakery", "key": "bakery", "config": {"board": "bakery"}}
    release(monkeypatch, 2, bakery)
    body = proposal(offline, kinds=["greenhouse"])
    review = offline.review_source_confirmation(body)
    if not first_approval:
        confirm(offline, body, review)
    manual = offline.create_source(
        SourceCreate(name="Care", kind="greenhouse", config={"board": "Example-Care"})
    )
    offline.delete_source(manual["id"], manual["version"])
    if first_approval:
        # The unrelated Bakery review is still current.
        confirm(offline, body, review)
    release(monkeypatch, 3, bakery, employer())
    offline.providers.closed = False
    assert offline.claim_task("owner")["source_name"] == "Bakery"
    assert offline.claim_task("owner") is None
    confirm(offline, proposal(offline, kinds=["greenhouse"]))
    assert offline.claim_task("owner")["source_name"] == "Example Care"


@pytest.mark.parametrize("kind", ["dvinci", "successfactors"])
def test_reviewed_feed_only_reads_its_rules_and_keeps_jobs_in_chosen_cities(
    collection, monkeypatch, kind
):
    """Confirmation binds the host and portal. A town outside the city list stays out too."""
    from jobs import test_dvinci_boards as dv, test_successfactors as sf

    workspace, service = collection
    home = dv.HOME + "portal/Care/" if kind == "dvinci" else sf.HOME
    board = home.removeprefix("https://")
    [entry] = read_boards(
        json.dumps([LINE | {"kind": kind, "board": board, "cities": ["Bonn", "Berlin"]}])
    )
    release(monkeypatch, 4, entry)
    open_gate(service, kind, "manual")
    confirm(service, proposal(service, kinds=[kind], cities=["Bonn"]))
    places = ["Berlin", "Bad Honnef, Germany", "Bonn"]
    if kind == "dvinci":
        listing = home + "jobPublication/list.json"
        answer = httpx.Response(
            200, json=[dv.job(i, p, home=home) for i, p in enumerate(places, 1)]
        )
    else:
        listing = sf.FEED
        answer = sf.feed(*(sf.item(i, p) for i, p in enumerate(places, 1)))
    calls = []

    def send(request):
        """Refuse an unexpected page or detail request."""
        calls.append(str(request.url))
        return {
            (dv.RULES if kind == "dvinci" else sf.RULES): httpx.Response(404),
            listing: answer,
        }[calls[-1]]

    mock_http(monkeypatch, send)
    service.run_task(service.claim_task("owner"), "owner")
    assert len(calls) == 2 and calls[-1] == listing
    assert [row["location"] for row in workspace.list_jobs()["items"]] == ["Bonn"]
    source = entry.resolve({"DE": ["Bonn"]})
    for url in (home + "apply", listing + "?page=2", "https://other.example.org/robots.txt"):
        with pytest.raises(DomainError, match="reviewed source"):
            managed.require_destination(source, "GET", url)
    with pytest.raises(DomainError, match="reviewed source"):
        managed.require_destination(source, "POST", listing)
    assert not matches_filters(
        {"location": "Hamburg"}, entry.resolve({"DE": None})["config"]["filters"]
    )


def test_reviewed_workable_reads_only_its_account(collection, monkeypatch):
    """Keep the Workable terms visible and collect only the selected account and city."""
    workspace, service = collection
    [entry] = read_boards(
        json.dumps(
            [LINE | {"kind": "workable", "board": "example", "cities": ["Berlin", "Munich"]}]
        )
    )
    release(monkeypatch, 4, entry)
    [published] = service.source_directory()["items"]
    assert published["terms"]["status"] == "unverified"
    assert published["terms"]["url"] == "https://jobs.workable.com/terms"
    assert published["terms"]["note"] == (
        "Workable lets applicants read ads, but its terms do not say whether automatic checks are allowed."
    )

    open_gate(service, "workable")
    confirm(service, proposal(service, kinds=["workable"], cities=["Berlin"]))
    listing = "https://apply.workable.com/api/v1/widget/accounts/example?details=true"
    calls = []

    def answer(request):
        """Return synthetic ads only for the selected account."""
        calls.append(str(request.url))
        assert request.method == "GET" and str(request.url) == listing
        return httpx.Response(
            200,
            json={
                "jobs": [
                    {
                        "shortcode": code,
                        "title": "Engineer",
                        "city": city,
                        "country": "Germany",
                        "url": f"https://apply.workable.com/j/{code}",
                        "description": "Build and maintain the synthetic company's software.",
                    }
                    for code, city in (("AA11", "Berlin"), ("BB22", "Munich"))
                ]
            },
        )

    mock_http(monkeypatch, answer)
    service.run_task(service.claim_task("owner"), "owner")
    assert calls == [listing]
    assert [row["location"] for row in workspace.list_jobs()["items"]] == ["Berlin, Germany"]
    source = entry.resolve({"DE": ["Berlin"]})
    for method, url in (
        ("GET", listing.replace("accounts/example", "accounts/other")),
        ("GET", listing + "&page=2"),
        ("GET", "https://apply.workable.com/j/AA11"),
        ("POST", listing),
    ):
        with pytest.raises(DomainError, match="reviewed source"):
            managed.require_destination(source, method, url)


def test_manual_portal_keeps_its_case_in_the_review(collection, monkeypatch):
    """The owner can already have a paused watch for this specific d.vinci portal."""
    _, service = collection
    board = "care.example.org/portal/Care/"
    [entry] = read_boards(json.dumps([LINE | {"kind": "dvinci", "board": board}]))
    release(monkeypatch, 4, entry)
    manual = service.create_source(
        SourceCreate(name="Care", kind="dvinci", config={"board": board})
    )
    review = service.review_source_confirmation(proposal(service, kinds=["dvinci"]))
    assert review["items"][0]["manual_sources"] == [{"id": manual["id"], "enabled": False}]


def test_feed_keys_keep_the_whole_case_sensitive_destination():
    """Two releases can reserve a new portal without disturbing the old one."""
    portals = ["Care", "care", "C-are", "C_are", "c" * 120]
    entries = [LINE | {"kind": "dvinci", "board": f"jobs.example.org/portal/{p}/"} for p in portals]
    keys = [row.key for row in read_boards(json.dumps(entries))]
    assert len(set(keys)) == len(entries) and max(map(len, keys)) <= 80
    assert keys == [
        row.key for row in read_boards(json.dumps([e | {"name": "Changed"} for e in entries]))
    ]


@pytest.mark.parametrize("kind", ["dvinci", "successfactors"])
@pytest.mark.parametrize(
    "local_board,choice,keep_unclear",
    [
        (True, {"cities": ["Berlin", "Frankfurt"]}, True),
        (True, {"circles": [{"id": 2950159, "km": 30}, {"id": 2925533, "km": 30}]}, True),
        (True, {"cities": ["Frankfurt"]}, False),
        (False, {"cities": ["Berlin", "Frankfurt"]}, False),
    ],
)
def test_unclear_places_stay_only_when_all_offices_of_a_local_board_are_chosen(
    collection, monkeypatch, kind, local_board, choice, keep_unclear
):
    """Keep the original label without admitting a known branch elsewhere."""
    from jobs import test_dvinci_boards as dv, test_successfactors as sf

    workspace, service = collection
    home = dv.HOME if kind == "dvinci" else sf.HOME
    row = LINE | {
        "kind": kind,
        "board": home[8:],
        "cities": ["Berlin", "Frankfurt"],
        "abroad": False,
    }
    if local_board:
        row["local_board"] = True
    [entry] = read_boards(json.dumps([row]))
    release(monkeypatch, 2, entry)
    open_gate(service, kind, "manual")
    confirm(service, proposal(service, kinds=[kind], **choice))
    unclear = ["Example Lane 12", "Example Gardens 1, 12345 Berli", "Remote"]
    labels = ["Frankfurt", *unclear, "Bonn, DE", "London, UK", "Frankfurt (Oder)"]

    def answer(request):
        """Return the same offices in both formats."""
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        if kind == "dvinci":
            return httpx.Response(200, json=[dv.job(i, p) for i, p in enumerate(labels, 1)])
        return sf.feed(*(sf.item(i, p) for i, p in enumerate(labels, 1)))

    mock_http(monkeypatch, answer)
    service.run_task(service.claim_task("owner"), "owner")
    kept = {job["location"] for job in workspace.list_jobs()["items"]}
    assert kept == ({"Frankfurt", *unclear} if keep_unclear else {"Frankfurt"})


@pytest.mark.parametrize("kind", ["dvinci", "successfactors"])
def test_reviewed_feed_limit_follows_city_filter_and_preserves_every_id(
    collection, monkeypatch, kind
):
    """The last ad on a full list is still present even when it is beyond the cut."""
    from chai.jobs.discovery.network import HTTP_BUDGET
    from jobs import test_dvinci_boards as dv, test_successfactors as sf

    _, service = collection
    home = dv.HOME if kind == "dvinci" else sf.HOME
    open_gate(service, kind, "manual")
    [entry] = read_boards(
        json.dumps([LINE | {"kind": kind, "board": home[8:], "cities": ["Bonn"], "max_results": 1}])
    )
    source = entry.resolve({"DE": ["Bonn"]}) | {"name": "Care"}
    places = ["Berlin, DE", "Bonn, US · Berlin, DE", "Bonn"]

    def send(request):
        """Return the same offices in both formats."""
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        if kind == "dvinci":
            return httpx.Response(200, json=[dv.job(i, p) for i, p in enumerate(places, 1)])
        return sf.feed(*(sf.item(i, p) for i, p in enumerate(places, 1)))

    mock_http(monkeypatch, send)
    with HTTP_BUDGET.set(service.http_budget(kind)):
        kept = feeds.fetch_postings(source)
    assert [row["location"] for row in kept] == ["Bonn, US · Berlin, DE"]
    assert source["listed"] == 2 and source["result_capped"]
    assert len(source["listed_keys"]) == 3
    scheduled = entry.resolve({"DE": ["Bonn"]}) | {"name": "Care", "scheduled": True}
    with HTTP_BUDGET.set(service.http_budget(kind)):
        kept = feeds.fetch_postings(scheduled)
    assert [row["location"] for row in kept] == ["Bonn, US · Berlin, DE", "Bonn"]
    assert not scheduled.get("result_capped")


def reviewed_workday(service, monkeypatch, host):
    """Offer two reviewed offices with separate Workday identifiers."""
    [entry] = read_boards(
        json.dumps(
            [
                LINE
                | {
                    "kind": "workday",
                    "board": f"{host}/Careers",
                    "cities": ["Berlin", "Munich"],
                    "facet": "locations",
                    "offices": {"Berlin": "berlin", "Munich": "munich"},
                }
            ]
        )
    )
    release(monkeypatch, 2, entry)
    open_gate(service, "workday")


@pytest.mark.parametrize("denied", ["", "/jobs", "/job/one", "403", "429", "html", "redirect"])
def test_reviewed_workday_sends_only_allowed_scoped_requests(collection, monkeypatch, denied):
    """Confirm a city and apply the same robots policy to the listing and the ad."""
    _, service = collection
    host = "example.wd7.myworkdayjobs.com"
    api = "/wday/cxs/example/Careers"
    reviewed_workday(service, monkeypatch, host)
    asked = []

    def send(request):
        """Refuse unexpected locations, URLs and request shapes."""
        assert request.url.host == host
        path = request.url.path
        asked.append(path)
        if path == "/robots.txt":
            assert request.method == "GET"
            return httpx.Response(
                200,
                text=f"User-agent: *\nDisallow: {api + denied if denied.startswith('/') else ''}",
            )
        if path == api + "/jobs":
            assert request.method == "POST"
            assert json.loads(request.content) == {
                "appliedFacets": {"locations": ["munich"]},
                "limit": 20,
                "offset": 0,
                "searchText": "",
            }
            return httpx.Response(
                200,
                json={
                    "total": 1,
                    "jobPostings": [
                        {
                            "externalPath": "/job/one",
                            "title": "Project manager",
                            "locationsText": "Munich",
                        }
                    ],
                },
            )
        assert path == api + "/job/one" and request.method == "GET"
        if denied in ("403", "429"):
            return httpx.Response(int(denied))
        if denied == "html":
            return httpx.Response(200, html="<title>Sign in</title>")
        if denied == "redirect":
            return httpx.Response(307, headers={"Location": str(request.url)})
        return httpx.Response(
            200,
            json={
                "jobPostingInfo": {
                    "location": "Munich",
                    "jobDescription": "<p>Lead a software rollout.</p>",
                }
            },
        )

    mock_http(monkeypatch, send)
    confirm(service, proposal(service, kinds=["workday"], cities=["Munich"]))
    assert not asked
    task = service.claim_task("owner")
    service.run_task(task, "owner")
    result = service.get_task(task["id"])
    if denied.startswith("/"):
        assert asked == ["/robots.txt"] + ([] if denied == "/jobs" else [api + "/jobs"])
        assert result["state"] != "succeeded"
    elif denied:
        assert asked == ["/robots.txt", api + "/jobs", api + "/job/one"]
        assert result["state"] != "succeeded"
        provider = service.providers.get("workday")
        if denied == "429":
            assert provider["runtime"]["cooldown_until"]
        elif denied != "redirect":
            assert not provider["policy"]["enabled"]
    else:
        assert asked == ["/robots.txt", api + "/jobs", api + "/job/one"]
        assert result["state"] == "succeeded" and result["result"]["created"] == 1


@pytest.mark.parametrize(
    ("offices", "listed", "notice"),
    [
        (None, "Munich", None),
        ([], None, None),
        ([("berlin", "Berlin")], "Berlin", None),
        ([("munich", "Munich"), ("second", "München Area")], None, None),
        ([("other", "Ottobrunn")], None, None),
        ([("new", "München Area")], "Munich", "The Munich office may have changed on Workday."),
        (
            [("a", "Berlin"), ("b", "Munich")],
            None,
            "The Berlin and Munich offices may have changed on Workday.",
        ),
    ],
    ids=[
        "no facet",
        "empty facet",
        "empty second office",
        "two offices in one city",
        "nearby town",
        "changed number with skipped ad",
        "both changed",
    ],
)
def test_workday_office_notice_uses_only_the_office_list(
    collection, monkeypatch, discovery_clock, offices, listed, notice
):
    """The same office list gives the same answer when yesterday's detail is skipped."""
    _, service = collection
    reviewed_workday(service, monkeypatch, "example.wd7.myworkdayjobs.com")
    monkeypatch.setattr(company, "now", discovery_clock.stamp)
    details = []

    def send(request):
        """Return the chosen offices and an optional ad whose detail arrives later."""
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /refreshFacet/")
        if request.method == "POST":
            assert json.loads(request.content)["appliedFacets"] == {
                "locations": ["berlin", "munich"]
            }
            rows = (
                [{"title": "Pilot", "locationsText": listed, "externalPath": "/job/a"}]
                if listed
                else []
            )
            payload = {"total": len(rows), "jobPostings": rows}
            if offices is not None:
                payload["facets"] = [
                    {
                        "facetParameter": "locations",
                        "values": [{"descriptor": label, "id": key} for key, label in offices],
                    }
                ]
            return httpx.Response(200, json=payload)
        assert listed and request.url.path.endswith("/job/a")
        details.append(request.url.path)
        discovery_clock.advance(15)
        location = "Hamburg" if listed == "Munich" else listed
        return httpx.Response(
            200, json={"jobPostingInfo": {"location": location, "jobDescription": "Fly planes."}}
        )

    mock_http(monkeypatch, send)
    confirm(service, proposal(service, kinds=["workday"], cities=["Berlin", "Munich"]))
    for day in range(2):
        if day:
            discovery_clock.advance(86401 - (15 if listed else 0))
            service.schedule_due()
        task = service.claim_task("owner")
        service.run_task(task, "owner")
        run = service.list_runs()["items"][0]
        assert run["state"] == "succeeded"
        assert not run["partial"]
        assert run["counts"]["received"] == int(listed == "Berlin")
        assert run["tasks"][0]["error"] == notice
        result = service.get_task(task["id"])["result"]
        assert result["diagnostics"][0].get("warnings", []) == ([notice] if notice else [])
        assert not result.get("listing_empty")
        assert len(details) == int(bool(listed))


def test_workday_review_rejects_other_routes_and_unconfirmed_facet_bodies():
    """Only this tenant's public ad routes can receive the approved search payload."""
    host = "example.wd7.myworkdayjobs.com"
    api = f"https://{host}/wday/cxs/example/Careers"
    source = {
        "kind": "workday",
        "config": {"board": f"{host}/Careers", "facets": {"locations": ["munich"]}},
    }
    body = {"appliedFacets": {"locations": ["munich"]}, "offset": 20, "limit": 20, "searchText": ""}
    managed.require_destination(source, "POST", api + "/jobs", body=body)
    managed.require_destination(source, "GET", api + "/job/Munich/Manager_1")
    for method, url, payload in (
        ("POST", api + "/jobs", body | {"appliedFacets": {}}),
        ("POST", api + "/jobs", body | {"searchText": "other"}),
        ("POST", api + "/jobs", body | {"offset": 2000}),
        ("POST", api + "/refreshFacet/", body),
        ("GET", api + "/job/%2e%2e/apply", None),
        ("GET", api + "/job/role%2fother", None),
        ("GET", api + "/job/one?redirect=other", None),
        ("GET", "/job/one", None),
        ("GET", api.replace("/Careers", "/Other") + "/job/one", None),
        ("GET", api.replace(host, "other.wd7.myworkdayjobs.com") + "/job/one", None),
    ):
        with pytest.raises(DomainError, match="reviewed source"):
            managed.require_destination(source, method, url, body=payload)


@pytest.mark.parametrize(
    ("kind", "region"), [("lever", "eu"), ("lever", "global"), ("ashby", None)]
)
def test_inline_review_only_opens_the_reserved_board(collection, monkeypatch, kind, region):
    """All IDs count before filtering, including a second match beyond the limit."""
    from chai.jobs.discovery.feeds import inline_url
    from chai.jobs.discovery.network import HTTP_BUDGET

    _, service = collection
    row = LINE | {
        "kind": kind,
        "board": "Example.org",
        "max_results": 1,
        "cities": ["Berlin", "Munich"],
    }
    if region:
        row["region"] = region
    [entry] = read_boards(json.dumps([row]))
    release(monkeypatch, 5, entry)
    open_gate(service, kind)
    confirm(service, proposal(service, kinds=[kind], cities=["Berlin"]))
    source = entry.resolve({"DE": ["Berlin"]}) | {"name": "Example"}
    url = inline_url(kind, source["config"])
    calls = []

    def answer(request):
        """Return three vacancies, two of which fit."""
        calls.append(str(request.url))
        places = ["Munich", "Berlin", "Berlin"]
        if region:
            return httpx.Response(
                200,
                json=[
                    {"id": str(i), "text": "Engineer", "categories": {"location": p}}
                    for i, p in enumerate(places)
                ],
            )
        return httpx.Response(
            200,
            json={
                "jobs": [
                    {"id": str(i), "title": "Engineer", "location": p} for i, p in enumerate(places)
                ]
            },
        )

    mock_http(monkeypatch, answer)
    with HTTP_BUDGET.set(service.http_budget(kind)):
        kept = feeds.fetch_postings(source)
    assert [r["location"] for r in kept] == ["Berlin"]
    assert len(source["listed_keys"]) == 3 and source["result_capped"]
    service.run_task(service.claim_task("owner"), "owner")
    assert calls == [url, url]
    for denied in [
        url + "x",
        url.replace("Example.org", "Example"),
        url.replace("api.eu.", "api.") if region == "eu" else url.replace("api.", "api.eu."),
    ]:
        with pytest.raises(DomainError, match="reviewed source"):
            managed.require_destination(source, "GET", denied)


def test_lever_regions_have_distinct_permanent_keys_and_manual_holds(collection, monkeypatch):
    """Saving a watch in Europe leaves a global watch for the same name available."""
    _, service = collection
    lines = [LINE | {"kind": "lever", "region": region} for region in ("eu", "global")]
    entries = read_boards(json.dumps(lines))
    assert entries[0].key != entries[1].key
    release(monkeypatch, 5, *entries)
    service.create_source(SourceCreate(name="Example", url="https://jobs.eu.lever.co/example-care"))
    review = service.review_source_confirmation(proposal(service, kinds=["lever"]))
    assert [row["status"] for row in review["items"]] == ["manual", "proposed"]


def test_one_lever_region_cannot_close_a_posting_from_the_other(collection, monkeypatch):
    """Two employers can share the same name on different Lever hosts."""
    from provider_fixtures import TEXT

    workspace, service = collection
    entries = read_boards(
        json.dumps([LINE | {"kind": "lever", "region": region} for region in ("eu", "global")])
    )
    release(monkeypatch, 5, *entries)
    open_gate(service, "lever")
    confirm(service, proposal(service, kinds=["lever"]))

    def send(request):
        """One distinct job per region."""
        code = "eu" if request.url.host == "api.eu.lever.co" else "global"
        return httpx.Response(
            200,
            json=[
                {
                    "id": code,
                    "text": code,
                    "categories": {"location": "Bremen"},
                    "descriptionPlain": TEXT,
                    "hostedUrl": f"https://{request.url.host.replace('api.', 'jobs.')}/example-care/{code}",
                }
            ],
        )

    mock_http(monkeypatch, send)
    for _ in entries:
        service.run_task(service.claim_task("owner"), "owner")
    assert workspace.list_jobs()["total"] == 2
    assert workspace.list_jobs(signal="no_longer_listed")["total"] == 0


@pytest.mark.parametrize("kind", ["ashby", "lever"])
def test_reviewed_board_keeps_the_place_of_a_manual_watch(collection, monkeypatch, kind):
    """Adding a country for filtering does not change an archived vacancy."""
    from jobs.test_company_boards import run
    from jobs.test_remote_countries import ashby, lever
    from provider_fixtures import TEXT

    workspace, service = collection
    open_gate(service, kind)
    line = LINE | {"kind": kind, "cities": ["Munich"]}
    if kind == "lever":
        line["region"] = "eu"
    [entry] = read_boards(json.dumps([line]))
    release(monkeypatch, 5, entry)

    def send(request):
        """The country is separate from the city in both formats."""
        row = (lever if kind == "lever" else ashby)("2", "Munich", "Germany")
        row["descriptionPlain"] = TEXT
        return httpx.Response(200, json=[row] if kind == "lever" else {"jobs": [row]})

    mock_http(monkeypatch, send)
    manual = service.create_source(
        SourceCreate(name=entry.name, kind=kind, config=entry.config.model_dump())
    )
    assert run(service, manual)["result"]["created"] == 1
    [job] = workspace.list_jobs()["items"]
    service.delete_source(manual["id"], manual["version"])
    confirm(service, proposal(service, kinds=[kind], cities=["Munich"]))
    task = service.claim_task("owner")
    service.run_task(task, "owner")
    assert service.get_task(task["id"])["result"]["received"] == 1
    saved = workspace.get_job(job["id"])
    assert saved["location"] == job["location"] == "Munich"
    assert (
        workspace.db.one("SELECT json_extract(payload,'$.board_location') AS place FROM postings")[
            "place"
        ]
        == "Munich, Germany"
    )
    assert saved["content_version"] == job["content_version"]
    assert workspace.list_jobs()["total"] == 1
    assert not workspace.db.one("SELECT 1 FROM events WHERE kind='job_refreshed'")


def test_shared_board_keeps_the_old_grant_until_confirmation(offline, monkeypatch):
    """A second office neither starts a watch nor changes a German watch on upgrade."""
    board = employer() | {"abroad": True}
    release(monkeypatch, 7, board)
    choice = {"kinds": ["greenhouse"]}
    confirm(offline, proposal(offline, **choice))
    before = offline.db.all("SELECT * FROM sources")
    runs = offline.db.all("SELECT * FROM collection_runs")
    release(monkeypatch, 8, board | {"other_countries": {"NL": ["Amsterdam"]}})
    with offline.db.transaction() as conn:
        managed.reconcile(offline, conn, offline._directory[0])
    assert offline.db.all("SELECT * FROM sources") == before
    assert offline.db.all("SELECT * FROM collection_runs") == runs
    assert offline.source_selection()["waiting"] == 0
    mixed = proposal(offline, **choice, other_countries={"NL": None})
    review = offline.review_source_confirmation(mixed)
    assert [row["effect"] for row in review["items"]] == ["change"]
    confirm(offline, mixed, review)
    [watch] = offline.db.all("SELECT config FROM sources")
    filters = json.loads(watch["config"])["filters"]
    assert all(matches_filters({"location": city}, filters) for city in ["Bremen", "Amsterdam"])
    offline.save_source_selection(proposal(offline, **choice, country="NL"))
    offline.save_source_selection(proposal(offline, **choice, other_countries={"NL": None}))
    assert offline.source_selection()["confirmed"]["country"] == "NL"
    [watch] = offline.db.all("SELECT config FROM sources")
    filters = json.loads(watch["config"])["filters"]
    assert matches_filters({"location": "Amsterdam"}, filters)
    assert not matches_filters({"location": "Remote, Germany"}, filters)


def test_country_limits_the_cities_and_remote_jobs(offline, monkeypatch):
    """A national German feed does not cover a selected city in another country."""
    [board] = read_boards(json.dumps([LINE | {"country": "TR", "cities": ["İstanbul"]}]))
    release(monkeypatch, 8, board, employer() | {"cities": []})
    choice = {"cities": ["İstanbul"], "kinds": [board.kind]}
    with pytest.raises(DomainError, match="cities"):
        proposal_de = proposal(offline, **choice)
        offline.review_source_confirmation(proposal_de)
    confirm(offline, proposal(offline, **choice, country="TR"))
    [watch] = offline.db.all("SELECT config FROM sources")
    filters = json.loads(watch["config"])["filters"]
    for place in ["Istanbul", "Remote, Türkiye", "Remote, TR", "Europe", "Worldwide", ""]:
        assert matches_filters({"location": place}, filters)
    for place in ["Remote", "Remote, EU", "Berlin", "İzmir, Türkiye", "Germany", "Remote, US"]:
        assert not matches_filters({"location": place}, filters)
    for country in ("TR", "DE"):
        ad = {"location": "Remote", "metadata": {"eligible_countries": [country]}}
        assert matches_filters(ad, filters) == (country == "TR")


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("Where: München, Istanbul, IZMIR", ["Munich", "İstanbul", "İzmir"]),
        ("Where: Ankara", ["Ankara"]),
        ("Where: Remote", None),
        ("Where: Unknown", None),
    ],
)
def test_wishes_across_countries(collection, monkeypatch, line, expected):
    """Distinguish a known city without boards from a wish with no recognized city."""
    workspace, service = collection
    board = employer() | {"other_countries": {"TR": ["İstanbul", "İzmir"]}}
    directory = checked_directory(8, [board], uncovered={"TR": ["Ankara"]})
    monkeypatch.setattr("chai.jobs.discovery.sources.DIRECTORY", directory)
    PreferencesService(workspace).update_preferences(
        "looking_for", PreferencesUpdate(expected_version=0, items=[{"text": line}])
    )
    assert service.source_selection()["yours"] == expected
    if expected == ["Ankara"]:
        review = service.review_source_confirmation(
            proposal(service, country="TR", cities=expected)
        )
        assert not review["items"]


def test_a_mixed_choice_is_bound_to_the_review(offline, monkeypatch):
    """The same board has one exclusion, and changing country needs another review."""
    release(monkeypatch, 8, employer() | {"other_countries": {"NL": ["Amsterdam"]}})
    choice = {"kinds": ["greenhouse"], "other_countries": {"NL": ["Amsterdam"]}}
    body = proposal(offline, **choice)
    review = offline.review_source_confirmation(body)
    with pytest.raises(DomainError) as stale:
        confirm(offline, proposal(offline, kinds=["greenhouse"]), review)
    assert stale.value.status == 409
    excluded = proposal(offline, **choice, excluded_keys=["greenhouse-care"])
    [item] = offline.review_source_confirmation(excluded)["items"]
    assert item["status"] == "excluded"
    for extra in ({"DE": None}, {"NL": ["Bremen"]}, {"NL": ["Amsterdam"] * 20}):
        with pytest.raises(DomainError) as refused:
            offline.review_source_confirmation(
                proposal(offline, cities=["Bremen"], other_countries=extra)
            )
        assert refused.value.status == 422


@pytest.mark.parametrize("cities", [["Munich"], None])
@pytest.mark.parametrize("details", [{"abroad": True}, {}])
def test_shared_board_collects_the_union_until_narrowed(offline, monkeypatch, cities, details):
    """Adding a country keeps each country's jobs and withdrawing one removes its jobs."""
    board = employer() | {"cities": ["Munich"], "other_countries": {"NL": ["Amsterdam"]}}
    release(monkeypatch, 8, board | details)
    german = {"Munich", "Ilmenau, Germany", "Germany - Hybrid", "Remote, Germany", ""}
    if cities is None:
        german.add("Berlin")
    dutch = {"Amsterdam", "Remote, Netherlands", ""}
    places = sorted(german | dutch | {"Remote", "Berlin", "London"})
    posts = [greenhouse_post(i, i, f"Nurse {i}", place) for i, place in enumerate(places, 1)]

    def request(url, **_):
        """Serve the same jobs for every choice."""
        return json.dumps({"offices": []} if url.endswith("/offices") else {"jobs": posts}).encode()

    def collected():
        """Run the collector with the single saved watch."""
        [source] = offline.list_sources()["items"]
        return {job["location"] for job in company.collect(source, request, feeds.html_text)}

    choice = {"kinds": ["greenhouse"], "cities": cities}
    confirm(offline, proposal(offline, **choice, other_countries={"NL": ["Amsterdam"]}))
    mixed = collected()
    offline.save_source_selection(proposal(offline, **choice))
    assert collected() == german
    assert mixed == german | dutch
    confirm(offline, proposal(offline, kinds=["greenhouse"], country="NL", cities=["Amsterdam"]))
    assert collected() == dutch


@pytest.mark.parametrize("kind", ["lever", "ashby"])
@pytest.mark.parametrize("mixed", [False, True])
@pytest.mark.parametrize("limit", [10, 1])
def test_scheduled_inline_board_keeps_all_selected_countries(
    collection, monkeypatch, kind, mixed, limit
):
    """Keep all matching ads from the download even with a small page limit."""
    from jobs.test_remote_countries import ashby, lever
    from provider_fixtures import TEXT

    workspace, service = collection
    line = LINE | {
        "kind": kind,
        "max_results": limit,
        "cities": ["Munich"],
        "other_countries": {"NL": ["Amsterdam"]},
    }
    if kind == "lever":
        line["region"] = "global"
    [entry] = read_boards(json.dumps([line]))
    release(monkeypatch, 8, entry)
    open_gate(service, kind)
    other = {"NL": ["Amsterdam"]} if mixed else {}
    confirm(service, proposal(service, kinds=[kind], cities=["Munich"], other_countries=other))

    def answer(request):
        """The first German job needs the country beside the city to match."""
        jobs = []
        for city, country in [
            ("Berlin", "Germany"),
            ("Ilmenau", "Germany"),
            ("Munich", "Germany"),
            ("Amsterdam", "Netherlands"),
        ]:
            row = (
                lever(city, city, country, "on-site")
                if kind == "lever"
                else ashby(city, city, country, "OnSite")
            )
            jobs.append(row | {"descriptionPlain": TEXT})
        return httpx.Response(200, json=jobs if kind == "lever" else {"jobs": jobs})

    mock_http(monkeypatch, answer)
    task = service.claim_task("owner")
    service.run_task(task, "owner")
    result = service.get_task(task["id"])["result"]
    expected = ["Ilmenau", "Munich"] + (["Amsterdam"] if mixed else [])
    assert {job["location"] for job in workspace.list_jobs()["items"]} == set(expected)
    assert not result.get("result_capped")


def test_reviewed_distances_bind_the_radius_even_with_the_same_offices(offline, monkeypatch):
    """Only the distance shown at review may start the watch."""
    release(monkeypatch, 2, employer())
    centre = {"id": 2944388, "km": 10}
    area = offline.directory_places([selection.Circle(**centre)])
    assert area["country"] == "DE" and "Bremen" in area["cities"]
    assert area["centres"][0]["name"] == "Bremen"
    body = proposal(offline, kinds=["greenhouse"], circles=[centre])
    checked = offline.review_source_confirmation(body)
    assert [row["key"] for row in checked["items"]] == ["greenhouse-care"]
    bigger = proposal(offline, kinds=["greenhouse"], circles=[centre | {"km": 11}])
    with pytest.raises(DomainError, match="reviewed sources changed"):
        confirm(offline, bigger, checked)
    assert not offline.db.one("SELECT 1 FROM sources")
    result = confirm(offline, body, checked)
    assert result["confirmed"]["circles"] == [centre]
    filters = json.loads(offline.db.one("SELECT config FROM sources")["config"])["filters"]
    assert filters["circles"] == [centre]
    assert matches_filters({"location": "Bremen"}, filters)
    assert not matches_filters({"location": "Berlin, DE"}, filters)
    offline.save_source_selection(
        proposal(offline, kinds=["greenhouse"], circles=[centre | {"km": 11}])
    )
    assert not offline.db.one("SELECT 1 FROM sources WHERE enabled")


@pytest.mark.parametrize("local_board", [True, False])
def test_a_wider_radius_keeps_the_same_places_in_review_and_collection(
    collection, monkeypatch, local_board
):
    """Keep cut labels on local boards in both the collector and the change review."""
    from jobs import test_successfactors as sf

    workspace, service = collection
    row = LINE | {
        "kind": "successfactors",
        "board": sf.HOME[8:],
        "cities": ["Munich"],
    }
    if local_board:
        row["local_board"] = True
    [entry] = read_boards(json.dumps([row]))
    release(monkeypatch, 2, entry)
    open_gate(service, "successfactors", "manual")
    centre = {"id": 2867714, "km": 30}
    confirm(service, proposal(service, kinds=["successfactors"], circles=[centre]))
    cut = "Example Way 40, 81671 Münche"

    def answer(request):
        """Return one clear city and one cut address."""
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        assert str(request.url) == sf.FEED
        return sf.feed(sf.item(1, "Munich"), sf.item(2, cut))

    mock_http(monkeypatch, answer)
    service.run_task(service.claim_task("owner"), "owner")
    kept = {job["location"] for job in workspace.list_jobs()["items"]}
    assert kept == ({"Munich", cut} if local_board else {"Munich"})

    body = proposal(service, kinds=["successfactors"], circles=[centre | {"km": 31}])
    review = service.review_source_confirmation(body)
    assert review["items"][0]["effect"] == "change"
    assert review["lost"] == []


def test_circle_review_shows_lost_jobs_and_rechecks_data(collection, monkeypatch):
    """The cached ad stays, but the owner sees which watches would miss it."""
    ws, service = collection
    release(
        monkeypatch,
        2,
        employer() | {"cities": ["Munich", "Berlin"], "other_countries": {"NL": ["Amsterdam"]}},
    )
    open_gate(service, "greenhouse")
    confirm(service, proposal(service, kinds=["greenhouse"]))
    ads = [
        greenhouse_post(i, i, f"Nurse {i}", city) for i, city in enumerate(["Berlin", "Munich"], 1)
    ]
    greenhouse_board(monkeypatch, {"jobs": {"jobs": ads}, "etag": None})
    service.run_task(service.claim_task("worker"), "worker")
    body = proposal(
        service,
        kinds=["greenhouse"],
        circles=[{"id": 2867714, "km": 30}, {"id": 2759794, "km": 30}],
    )
    review = service.review_source_confirmation(body)
    assert len(review["items"]) == 1
    assert review["lost"] == [{"title": "Nurse 1", "location": "Berlin"}]
    original = selection.geography.REVISION
    monkeypatch.setattr(selection.geography, "REVISION", "new")
    with pytest.raises(DomainError, match="reviewed sources changed"):
        confirm(service, body, review)
    monkeypatch.setattr(selection.geography, "REVISION", original)
    result = confirm(service, body, review)
    assert result["confirmed"]["other_countries"] == {"NL": ["Amsterdam"]}
    assert (
        ws.db.one("SELECT count(*) n FROM postings WHERE payload->>'place_match'='away'")["n"] == 1
    )
    before = ws.db.all("SELECT * FROM sources")
    monkeypatch.setattr(selection.geography, "REVISION", "new")
    monkeypatch.setattr(selection.geography, "judge", lambda *args: "near")
    with service.db.transaction() as conn:
        managed.reconcile(service, conn, service._directory[0])
    state = service.source_selection()
    assert state["confirmed"]["place_revision"] == "new"
    assert state["waiting"] == 0
    assert ws.db.all("SELECT * FROM sources") == before
    assert (
        ws.db.one("SELECT count(*) n FROM postings WHERE payload->>'place_match'='near'")["n"] == 2
    )
    assert [
        row["effect"]
        for row in service.review_source_confirmation(proposal(service, **state["selection"]))[
            "items"
        ]
    ] == ["none"]


def test_new_town_data_keeps_existing_requests_and_only_new_boards_wait(offline, monkeypatch):
    """No new release of the directory, just a town now recognized inside the radius."""
    other = employer() | {"key": "bakery", "cities": ["Hamburg"], "config": {"board": "bakery"}}
    release(monkeypatch, 2, employer(), other)
    choice = {"circles": [{"id": 2944388, "km": 10}], "kinds": ["greenhouse"]}
    confirm(offline, proposal(offline, **choice))
    before = offline.db.all("SELECT id,version,enabled,config,schedule FROM sources")
    monkeypatch.setattr(selection.geography, "REVISION", "new")
    monkeypatch.setattr(
        selection.geography,
        "judge",
        lambda text, *args: "near" if text == "Hamburg, DE" else "away",
    )
    offline.providers.closed = False
    assert offline.claim_task("owner")["source_id"] == before[0]["id"]
    assert offline.db.all("SELECT id,version,enabled,config,schedule FROM sources") == before
    assert offline.source_selection()["waiting"] == 1
    body = proposal(offline, **choice)
    review = offline.review_source_confirmation(body)
    assert [(row["key"], row["effect"]) for row in review["items"]] == [
        ("greenhouse-care", "none"),
        ("bakery", "start"),
    ]
    confirm(offline, body, review)
    assert offline.source_selection()["waiting"] == 0


def test_new_office_needs_confirmation_before_a_distance_watch_expands(offline, monkeypatch):
    """A later release adding a Dutch office cannot widen a shared German watch."""
    board = employer() | {"cities": ["Munich"]}
    release(monkeypatch, 7, board)
    choice = {
        "circles": [{"id": 2867714, "km": 30}, {"id": 2759794, "km": 30}],
        "kinds": ["greenhouse"],
    }
    confirm(offline, proposal(offline, **choice))
    offline.providers.closed = False
    open_gate(offline, "greenhouse")
    [before] = offline.list_sources()["items"]
    release(monkeypatch, 8, board | {"other_countries": {"NL": ["Amsterdam"]}})
    task = offline.claim_task("worker")
    assert task and task["source_id"] == before["id"]
    [running] = offline.list_sources()["items"]
    assert running["enabled"] and running["version"] == before["version"]
    assert running["filters"]["circles"] == choice["circles"][:1]
    assert offline.source_selection()["waiting"] == 1
    review = offline.review_source_confirmation(proposal(offline, **choice))
    assert [row["effect"] for row in review["items"]] == ["change"]
    confirm(offline, proposal(offline, **choice), review)
    [expanded] = offline.list_sources()["items"]
    assert expanded["id"] == before["id"] and expanded["enabled"]
    assert expanded["filters"]["circles"] == choice["circles"]
    assert offline.source_selection()["waiting"] == 0


def test_a_higher_request_limit_still_needs_confirmation(offline, monkeypatch):
    """A changed provider request is not a local addition of places."""
    board = employer()
    release(monkeypatch, 2, board)
    choice = {"circles": [{"id": 2944388, "km": 10}], "kinds": ["greenhouse"]}
    confirm(offline, proposal(offline, **choice))
    release(monkeypatch, 3, board | {"config": {**board["config"], "max_results": 200}})
    offline.schedule_due()
    assert not offline.db.one("SELECT 1 FROM sources WHERE enabled")
    assert offline.source_selection()["waiting"] == 1
    confirm(offline, proposal(offline, **choice))
    [source] = offline.list_sources()["items"]
    assert source["enabled"] and source["config"]["max_results"] == 200


def test_withdrawing_the_last_confirmed_place_does_not_start_a_pending_one(offline, monkeypatch):
    """Narrowing a selection can only take away authority on a partially running board."""
    board = employer() | {"cities": ["Munich"]}
    release(monkeypatch, 7, board)
    munich = {"id": 2867714, "km": 30}
    amsterdam = {"id": 2759794, "km": 30}
    confirm(offline, proposal(offline, circles=[munich, amsterdam], kinds=["greenhouse"]))
    release(monkeypatch, 8, board | {"other_countries": {"NL": ["Amsterdam"]}})
    offline.schedule_due()
    offline.save_source_selection(proposal(offline, circles=[amsterdam], kinds=["greenhouse"]))
    assert not offline.db.one("SELECT 1 FROM sources WHERE enabled")
    assert offline.source_selection()["waiting"] == 1
    assert offline.claim_task("worker") is None


def test_new_office_on_a_full_feed_waits_without_stopping_the_previous_office(offline, monkeypatch):
    """The confirmed German office still runs before another listed city is approved."""
    from jobs import test_dvinci_boards as dv

    [entry] = read_boards(
        json.dumps([LINE | {"kind": "dvinci", "board": dv.HOME[8:], "cities": ["Bremen"]}])
    )
    release(monkeypatch, 2, entry)
    choice = {"circles": [{"id": 2944388, "km": 150}], "kinds": ["dvinci"]}
    confirm(offline, proposal(offline, **choice))
    release(monkeypatch, 3, entry.model_copy(update={"cities": ["Bremen", "Hamburg"]}))
    offline.schedule_due()
    [running] = offline.list_sources()["items"]
    assert running["enabled"] and running["filters"]["only_cities"] == ["Bremen"]
    assert offline.source_selection()["waiting"] == 1
    confirm(offline, proposal(offline, **choice))
    [expanded] = offline.list_sources()["items"]
    assert expanded["filters"]["only_cities"] == ["Bremen", "Hamburg"]
    assert offline.source_selection()["waiting"] == 0


def test_town_update_recomputes_local_offices_on_the_same_feed(offline, monkeypatch):
    """The same full feed needs no new approval when a second listed office comes within reach."""
    from jobs import test_dvinci_boards as dv

    [entry] = read_boards(
        json.dumps(
            [LINE | {"kind": "dvinci", "board": dv.HOME[8:], "cities": ["Bremen", "Hamburg"]}]
        )
    )
    release(monkeypatch, 2, entry)
    confirm(offline, proposal(offline, circles=[{"id": 2944388, "km": 10}], kinds=["dvinci"]))
    monkeypatch.setattr(selection.geography, "REVISION", "new")
    monkeypatch.setattr(selection.geography, "judge", lambda *args: "near")
    with offline.db.transaction() as conn:
        managed.reconcile(offline, conn, offline._directory[0])
    [source] = offline.list_sources()["items"]
    assert source["enabled"] and source["filters"]["only_cities"] == ["Bremen", "Hamburg"]
    assert offline.source_selection()["waiting"] == 0


def phenom_entry():
    """One invented Phenom board with two local offices."""
    row = {
        "kind": "phenom",
        "board": "careers.example.org/de/de",
        "name": "Example Industry",
        "cities": ["Bonn", "Cologne"],
        "abroad": True,
        "industries": ["engineering"],
        "provenance": "https://careers.example.org/de/de",
        "reviewed_on": "2026-12-30",
        "limitations": "The board lists several offices.",
        "max_results": 1,
        "offices": {"Bonn": ["Bonn"], "Cologne": ["Köln"]},
    }
    [board] = read_boards(json.dumps([row]))
    return board


def phenom_release(service, monkeypatch):
    """Offer the invented Phenom board and confirm Bonn only."""
    board = phenom_entry()
    release(monkeypatch, 2, board)
    service.providers.closed = False
    open_gate(service, "phenom", "manual")
    before = service.source_selection()
    assert before["confirmed"] is None
    reviewed = service.review_source_confirmation(
        proposal(service, kinds=["phenom"], cities=["Bonn"])
    )
    assert service.source_directory()["items"][0]["terms"]["status"] == "unverified"
    confirm(service, proposal(service, kinds=["phenom"], cities=["Bonn"]), reviewed)
    return board.config.board


def phenom_page(node, data, **counts):
    """Make a bounded mock career page with the embedded board result."""
    block = {node: {"status": 200, "data": data, **counts}}
    return '<html lang="de"><script>phApp.ddo = ' + json.dumps(block) + ";</script></html>"


def phenom_job(number, title, *offices):
    """A job with explicit cities and countries as a listing or detail would give it."""
    return {
        "jobId": str(number),
        "title": title,
        "postedDate": f"2026-12-{number:02}T00:00:00Z",
        "type": "Full-time",
        "multi_location_array": [
            {"city": city, "country": country, "location": f"{city}, {country}"}
            for city, country in offices
        ],
    }


def test_phenom_finishes_unread_ads_before_the_next_daily_check(
    offline, monkeypatch, discovery_clock
):
    """Resume the city list between turns, then catch a new arrival the next day."""
    discovery_clock.moment = discovery_clock.moment.replace(month=12, day=13)
    monkeypatch.setattr(company, "now", discovery_clock.stamp)
    board = phenom_release(offline, monkeypatch)
    current = phenom_job(3, "Workshop manager", ("Bonn", "Germany"), ("Paris", "France"))
    older = phenom_job(1, "Design manager", ("Bonn", "Germany"))
    wrong = phenom_job(2, "Unrelated manager", ("Bonn", "France"), ("Cologne", "Germany"))
    unknown = phenom_job(4, "Unknown manager")
    first = phenom.search_url(board, "Bonn", 0)
    second = phenom.search_url(board, "Bonn", 10)
    other_offices = [phenom_job(n, "Other team", ("Cologne", "Germany")) for n in range(5, 12)]
    fixtures = {
        first: phenom_page(
            "eagerLoadRefineSearch",
            {
                "jobs": [current, wrong, unknown, *other_offices],
                "ui_selections": {"city": ["Bonn"]},
            },
            totalHits=11,
        ),
        second: phenom_page(
            "eagerLoadRefineSearch",
            {"jobs": [older], "ui_selections": {"city": ["Bonn"]}},
            totalHits=11,
        ),
    }
    arriving = phenom_job(12, "New manager", ("Bonn", "Germany"))
    for row in (current, older, arriving):
        fixtures[f"https://{board}/job/{row['jobId']}"] = phenom_page(
            "jobDetail", {"job": row | {"description": "<p>Support the team and run the shop.</p>"}}
        )
    calls = []

    def serve(request):
        """Check that the gated reads stay on the confirmed city's public pages."""
        url = str(request.url)
        calls.append(url)
        if url.endswith("/robots.txt"):
            return httpx.Response(
                200,
                text="User-agent: *\nDisallow: /apply\n",
                headers={"Content-Type": "text/plain"},
            )
        assert url in fixtures
        return httpx.Response(200, text=fixtures[url])

    mock_http(monkeypatch, serve)
    for expected in [older, current, arriving]:
        if expected is arriving:
            discovery_clock.advance(24 * 3600 + 1)
            offline.schedule_due()
            fixtures[first] = phenom_page(
                "eagerLoadRefineSearch",
                {
                    "jobs": [arriving, current, unknown, *other_offices],
                    "ui_selections": {"city": ["Bonn"]},
                },
                totalHits=11,
            )
        calls.clear()
        task = offline.claim_task("board-reader")
        offline.run_task(task, "board-reader")
        assert calls, offline.get_task(task["id"])
        listing = (
            [] if expected is current else ["https://careers.example.org/robots.txt", first, second]
        )
        assert calls == [*listing, f"https://{board}/job/{expected['jobId']}"]
        discovery_clock.advance(1)
        if expected is current:
            assert offline.claim_task("board-reader") is None
    jobs = {job["title"]: job for job in offline.workspace.list_jobs()["items"]}
    assert set(jobs) == {"Workshop manager", "Design manager", "New manager"}
    assert jobs["Workshop manager"]["location"] == "Bonn, Germany · Paris, France"
    saved = offline.workspace.get_job(jobs["Workshop manager"]["id"])
    assert "Support the team and run the shop." in saved["posting"]


@pytest.mark.parametrize(
    "failure", ["robots", "lost_filter", "wrong_language", "cut", "blocked", "paced", "captcha"]
)
def test_phenom_stops_at_a_denial_or_an_unreliable_page(offline, monkeypatch, failure):
    """Stop the public board without reading another page or saving an incomplete ad."""
    board = phenom_release(offline, monkeypatch)
    current = phenom_job(3, "Workshop manager", ("Bonn", "Germany"))
    first = phenom.search_url(board, "Bonn", 0)
    url = f"https://{board}/job/3"
    calls = []

    def serve(request):
        """Return a real gate stop or a list that no longer proves its city."""
        address = str(request.url)
        calls.append(address)
        if address.endswith("/robots.txt"):
            path = "/de/de/job/" if failure == "robots" else "/apply"
            return httpx.Response(
                200,
                text=f"User-agent: *\nDisallow: {path}\n",
                headers={"Content-Type": "text/plain"},
            )
        if address == first:
            city = "Cologne" if failure == "lost_filter" else "Bonn"
            empty = failure in ("wrong_language", "cut")
            content = phenom_page(
                "eagerLoadRefineSearch",
                {"jobs": [] if empty else [current], "ui_selections": {"city": [city]}},
                totalHits=0 if empty else 1,
            )
            if failure == "wrong_language":
                content = content.replace('lang="de"', 'lang="fr"')
            if failure == "cut":
                content = content.removesuffix("</html>")
            return httpx.Response(200, text=content)
        assert address == url
        if failure == "blocked":
            return httpx.Response(403)
        if failure == "paced":
            return httpx.Response(429, headers={"Retry-After": "600"})
        assert failure == "captcha"
        return httpx.Response(200, text="<title>Verify you are human</title>")

    mock_http(monkeypatch, serve)
    claimed = offline.claim_task("board-reader")
    offline.run_task(claimed, "board-reader")
    assert calls == ["https://careers.example.org/robots.txt", first] + (
        [] if failure in ("robots", "lost_filter", "wrong_language", "cut") else [url]
    )
    assert offline.workspace.list_jobs()["items"] == []
    status = offline.get_task(claimed["id"])["state"]
    assert status == (
        "failed" if failure in ("robots", "lost_filter", "wrong_language", "cut") else "queued"
    )
    if failure in ("blocked", "captcha"):
        assert not offline.providers.get("phenom")["policy"]["enabled"]


def test_phenom_requests_require_the_reviewed_destination():
    """Only the fixed URL form, locale and confirmed city may be sent."""
    config = {
        "board": "careers.example.org/de/de",
        "offices": {"Bonn": ["Bonn"], "Cologne": ["Köln"]},
        "filters": {"only_cities": ["Bonn"]},
    }
    watch = {"kind": "phenom", "config": config}
    first = phenom.search_url(config["board"], "Bonn", 10)
    managed.require_destination(watch, "GET", first)
    for method, url in [
        ("POST", first),
        ("GET", first + "&keywords=private"),
        ("GET", first.replace("Bonn", "K%C3%B6ln")),
        ("GET", first.replace("/de/de/", "/global/en/")),
        ("GET", first + "&s=1"),
        ("GET", "https://other.example.org/de/de/job/1"),
    ]:
        with pytest.raises(DomainError, match="reviewed source"):
            managed.require_destination(watch, method, url)


def test_an_agent_cannot_create_a_manual_phenom_search(offline):
    """The owner chooses these board searches on Reviewed sources."""
    with acting_as(token_actor("t", "Synthetic", "agent", "discovery")):  # noqa: SIM117
        with pytest.raises(DomainError, match="Reviewed sources"):
            offline.create_source(
                SourceCreate(
                    name="Example Works",
                    kind="phenom",
                    config={"board": "careers.example.org/de/de"},
                )
            )


def test_new_reviewed_phenom_board_waits_for_existing_owners(offline, monkeypatch):
    """An existing confirmation sees the addition before sending any Phenom request."""
    release(monkeypatch, 14, employer() | {"cities": ["Bonn"]})
    confirm(offline, proposal(offline, kinds=["greenhouse"], cities=["Bonn"]))
    release(monkeypatch, 19, employer() | {"cities": ["Bonn"]}, phenom_entry())
    offline.schedule_due()
    assert offline.source_selection()["waiting"] == 1
    assert {item["kind"] for item in offline.list_sources()["items"]} == {"greenhouse"}


@pytest.mark.parametrize("ad_read_first", [False, True])
def test_sitemap_redirects_finish_one_visit_and_leave_unread_links_first(
    collection, monkeypatch, discovery_clock, ad_read_first
):
    """Stop only a moved board, and remember moved ads when the next visit starts."""
    from chai.jobs.collectors import policy
    from chai.jobs.discovery.directory import read_boards

    workspace, service = collection
    open_gate(service, "suxess", "manual")
    monkeypatch.setattr(policy, "REQUEST_BATCH_SIZE", 10)
    monkeypatch.setattr(company, "now", discovery_clock.stamp)
    [entry] = read_boards(
        json.dumps(
            [
                {
                    "kind": "suxess",
                    "board": "careers.example.org/de",
                    "name": "Example Group",
                    "cities": ["Bonn"],
                    "industries": ["engineering"],
                    "provenance": "https://careers.example.org/de",
                    "reviewed_on": "2027-01-01",
                    "limitations": "The sitemap can omit jobs.",
                    "max_results": 150,
                }
            ]
        )
    )
    release(monkeypatch, 2, entry)
    confirm(service, proposal(service, kinds=["suxess"], cities=["Bonn"]))
    # The first 294 in the long case have the observed live totals but an invented order.
    statuses = (
        [200] + [308] * 96 + [200] * 93 + [308] * 96 + [404] * 8 + [200] * 105
        if ad_read_first
        else [308] * 20 + [200, 308, 200]
    )
    opened = []

    def serve(request):
        """Return the sitemap and an invented status for each ad."""
        assert request.url.host == "careers.example.org"
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /apply\n")
        if request.url.path == "/sitemap.xml":
            links = "".join(
                f"<url><loc>https://careers.example.org/de/job/Workshop/{n}</loc></url>"
                for n in range(1, len(statuses) + 1)
            )
            return httpx.Response(
                200,
                headers={"content-type": "application/xml"},
                text=f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{links}</urlset>',
            )
        number = int(request.url.path.rsplit("/", 1)[1])
        opened.append(number)
        status = statuses[number - 1]
        if status == 308:
            return httpx.Response(
                status, headers={"Location": "https://other.example.org/de/job/1"}
            )
        if status == 404:
            return httpx.Response(status)
        return httpx.Response(
            200,
            text=f"""
            <script type="application/ld+json">
            {{"@type":"JobPosting","title":"Workshop lead {number}","description":"Run the workshop.",
             "hiringOrganization":{{"name":"Example Group"}},
             "jobLocation":{{"address":{{"addressLocality":"Bonn","addressCountry":"DE"}}}}}}
            </script>
        """,
        )

    def visit():
        """Advance only enough for queued batches of the same scheduled visit."""
        first, *_ = service.list_tasks()["items"]
        for _ in range(70):
            task = service.claim_task("board-reader")
            assert task and task["id"] == first["id"]
            service.run_task(task, "board-reader")
            result = service.get_task(task["id"])
            if result["state"] != "queued":
                return service.get_run(task["run_id"])
            discovery_clock.advance(3)
        pytest.fail("The scheduled visit did not finish.")

    mock_http(monkeypatch, serve)
    run = visit()
    first_count = 399 if ad_read_first else 20
    assert run["state"] == "succeeded", run["tasks"]
    assert run["partial"]
    assert run["counts"]["skipped_ads"] == (200 if ad_read_first else 20)
    assert opened == list(range(1, first_count + 1))
    assert workspace.list_jobs()["total"] == (199 if ad_read_first else 0)

    if ad_read_first:
        statuses.append(200)
    opened.clear()
    discovery_clock.advance(24 * 3600 + 1)
    service.schedule_due()
    run = visit()
    assert run["state"] == "succeeded", run["tasks"]
    assert opened[0] == first_count + 1


@pytest.mark.parametrize(
    "target", ["/apply", "/de", "/de/login", "/de/sign-in", "//other.example.org/login"]
)
def test_suxess_rotates_unseen_ads_after_a_redirect(offline, monkeypatch, discovery_clock, target):
    """A redirected ad stays closed and does not starve other offices of the group."""
    monkeypatch.setattr(company, "now", discovery_clock.stamp)
    [board] = read_boards(
        json.dumps(
            [
                {
                    "kind": "suxess",
                    "board": "careers.example.org/de",
                    "name": "Example Group",
                    "cities": ["Bonn"],
                    "industries": ["engineering"],
                    "provenance": "https://careers.example.org/de",
                    "reviewed_on": "2027-01-01",
                    "limitations": "The sitemap can omit jobs.",
                    "max_results": 1 if target == "/apply" else 2,
                }
            ]
        )
    )
    release(monkeypatch, 2, board)
    offline.providers.closed = False
    open_gate(offline, "suxess", "manual")
    confirm(offline, proposal(offline, kinds=["suxess"], cities=["Bonn"]))
    calls = []

    def serve(request):
        """One stale link precedes a job with the name of its subsidiary."""
        path = request.url.path
        calls.append(path)
        if path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /api/\n")
        if path == "/sitemap.xml":
            return httpx.Response(
                200,
                headers={"content-type": "application/xml"},
                text="""
                <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
                <url><loc>https://careers.example.org/de/job/Lead-Bonn/1</loc></url>
                <url><loc>https://careers.example.org/de/job/Lead/2</loc></url>
                </urlset>""",
            )
        if path == "/de/job/Lead-Bonn/1":
            return httpx.Response(302, headers={"location": target})
        assert path == "/de/job/Lead/2"
        return httpx.Response(
            200,
            text="""<script type="application/ld+json">
            {"@type":"JobPosting","title":"Team lead","hiringOrganization":{"name":"Example North"},
             "jobLocation":{"address":{"addressLocality":"Bonn","addressCountry":"DE"}},
             "description":"Lead the design team, plan its work and take responsibility for the workshop budget."}
            </script>""",
        )

    mock_http(monkeypatch, serve)
    for expected in ["/de/job/Lead-Bonn/1", "/de/job/Lead/2"]:
        task = offline.claim_task("board-reader")
        offline.run_task(task, "board-reader")
        wanted = ["/robots.txt", "/sitemap.xml", expected]
        if target == "/de":
            assert calls == [*wanted, "/de/job/Lead/2"]
            assert offline.get_task(task["id"])["state"] == "succeeded"
            break
        if target != "/apply":
            assert offline.get_task(task["id"])["state"] == "failed"
            if expected.endswith("/2"):
                wanted.append("/de/job/Lead-Bonn/1")
        assert calls == wanted, offline.get_task(task["id"])
        calls.clear()
        discovery_clock.advance(24 * 3600 + 1)
        offline.schedule_due()
    [job] = offline.workspace.list_jobs()["items"]
    assert job["company"] == "Example North"


def test_reviewed_sitemaps_keep_separate_terms_and_destinations():
    """Each warning belongs to one source and only its exact listing can be opened."""
    entries = {item.kind: item for item in DIRECTORY.items if item.kind in ("suxess", "typo3")}
    assert {item.terms.site: item.terms.status for item in entries.values()} == {
        "suxess": "unverified",
        "typo3": "risk",
    }
    assert all(item.config.max_results == 150 for item in entries.values())
    source = entries["typo3"].resolve({"DE": ["Berlin"]})
    config = source["config"]
    origin = "https://" + config["board"].partition("/")[0]
    listing = origin + config["sitemap"]
    managed.require_destination(source, "GET", listing)
    for path in ("/sitemap.xml", "/job_loader?cHash=1", "/apply", config["sitemap"] + "&page=2"):
        with pytest.raises(DomainError, match="reviewed source"):
            managed.require_destination(source, "GET", origin + path)
