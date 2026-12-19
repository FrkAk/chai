"""Places and countries in the location field."""

import csv
import json
from pathlib import Path

import pytest

from chai.jobs.collectors import company
from chai.jobs.duplicate_signals import location_parts
from chai.jobs.evidence import extract
from jobs.test_evidence_store import collect


def test_caller_place_has_the_same_name_used_for_matching():
    """Read the location even without any trusted metadata."""
    found = extract("Köln", {})
    assert [(item["fact"], item["value"]) for item in found] == [
        ("place", {"name": "koln", "alias_of": "cologne"}),
        ("country", "DE"),
    ]


def phrases():
    """Load invented whole-field examples and their near misses."""
    path = Path(__file__).parents[1] / "evidence" / "location.tsv"
    with path.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            yield pytest.param(
                row["phrase"],
                row["expected"],
                id=f"{row['frame']}-{row['source']}-{row['phrase']}",
            )


@pytest.mark.parametrize(("phrase", "expected"), list(phrases()))
def test_whole_parts(phrase, expected):
    """The field gives exactly the facts named, each with a matching quote."""
    found = extract(phrase, {})
    want = {} if expected == "-" else json.loads(expected)
    assert len(found) == len(want)
    for item in found:
        assert item["value"] == want[item["fact"]]
        assert item["origin"] == "text" and item["field"] == "location"
        assert item["negated"] is False and item["disputed"] is False
        start, end = item["span"]
        assert 0 <= start < end <= len(phrase)
        assert item["excerpt"] == phrase[start:end]


@pytest.mark.parametrize(
    ("location", "places", "countries"),
    [
        ("München", [("munchen", "munich")], ["DE"]),
        ("80331 München, Deutschland", [("munchen", "munich")], ["DE"]),
        ("Muenchen", [("muenchen", "munich")], ["DE"]),
        ("Greater Munich Area", [("munich", None)], ["DE"]),
        ("Düsseldorf", [("dusseldorf", None)], ["DE"]),
        ("Duesseldorf", [("duesseldorf", "dusseldorf")], ["DE"]),
        ("Nürnberg", [("nurnberg", "nuremberg")], ["DE"]),
        ("Hannover", [("hannover", "hanover")], ["DE"]),
        ("Frankfurt am Main", [("frankfurt am main", None)], ["DE"]),
        ("Frankfurt a.M.", [("frankfurt a m", "frankfurt am main")], ["DE"]),
        ("Frankfurt (Main)", [("frankfurt main", "frankfurt am main")], ["DE"]),
        ("Frankfurt/Main", [("frankfurt main", "frankfurt am main")], ["DE"]),
        ("Frankfurt (Oder)", [("frankfurt oder", None)], ["DE"]),
        ("Frankfurt an der Oder", [("frankfurt an der oder", "frankfurt oder")], ["DE"]),
        ("Frankfurt oder München", [("munchen", "munich")], ["DE"]),
        ("Frankfurt, Deutschland", [], ["DE"]),
        ("Halle (Saale)", [("halle saale", None)], []),
        ("Wien, Österreich", [("wien", "vienna")], ["AT"]),
        ("Vienna, United States", [("vienna", None)], ["US"]),
        ("Vienna (VA)", [("vienna", None)], []),
        ("Berlin Office", [("berlin", None)], ["DE"]),
        ("Berlin, Hamburg, Germany", [("berlin", None), ("hamburg", None)], ["DE"]),
        ("Remote, Berlin, Germany", [("berlin", None)], ["DE"]),
        ("Remote, Paris, France", [("paris", None)], ["FR"]),
        ("Hybrid, San Diego, United States", [("san diego", None)], ["US"]),
        ("Onsite, Gilching, Germany", [("gilching", None)], ["DE"]),
        ("CA", [], ["CA"]),
        ("CA · United States", [], ["CA", "US"]),
        ("CA and US", [], ["CA", "US"]),
        ("Canada, United States", [], ["CA", "US"]),
        ("DE, AT", [], ["DE", "AT"]),
        ("Paris · Zurich", [("paris", None), ("zurich", None)], ["CH"]),
        ("Example Town, BY", [("example town", None)], []),
        ("Wilmington, DE", [("wilmington", None)], []),
        ("Gilching, Bayern", [("gilching", None)], []),
        ("Buchholz in der Nordheide", [("buchholz in der nordheide", None)], []),
        ("Neustadt an der Weinstraße", [("neustadt an der weinstrasse", None)], []),
        (
            "Berlin · Vienna, United States; Basel",
            [("berlin", None), ("vienna", None), ("basel", None)],
            ["DE", "US", "CH"],
        ),
    ],
)
def test_places_and_countries(location, places, countries):
    """Names, spelling aliases and countries stay distinct across locations."""
    found = extract(location, {})
    assert [item["value"] for item in found if item["fact"] == "place"] == [
        {"name": name, "alias_of": alias} for name, alias in places
    ]
    assert [item["value"] for item in found if item["fact"] == "country"] == countries


def test_spelling_aliases_do_not_change_board_country_detection():
    """Duplicate suggestions use spelling aliases even for unresolved geography."""
    assert location_parts("Duesseldorf, Hannover, Muenster, Nuernberg") == (
        {"dusseldorf", "hanover", "munster", "nuremberg"},
        set(),
        False,
    )
    assert location_parts("Wilmington, DE")[1] == set()
    assert location_parts("Join us in Berlin")[1] == set()


def test_spans_and_deduplication_use_the_stored_strings():
    """Expansions, combining marks and repeated values never move an excerpt."""
    location = "  Gießen · Ko\u0308ln ; Remote (O\u0308sterreich) · Köln · Remote"
    found = extract(location, {})
    assert [(item["field"], item["fact"], item["excerpt"]) for item in found] == [
        ("location", "place", "Gießen"),
        ("location", "place", "Ko\u0308ln"),
        ("location", "country", "Ko\u0308ln"),
        ("location", "country", "O\u0308sterreich"),
    ]
    assert found[0]["value"]["name"] == "giessen"
    assert found[1]["value"]["alias_of"] == "cologne"
    assert found[-1]["value"] == "AT"
    for item in found:
        start = location.index(item["excerpt"])
        assert item["span"] == [start, start + len(item["excerpt"])]


@pytest.mark.parametrize(
    ("city", "state", "country", "place", "code"),
    [
        ("Vienna", "VA", "", "vienna", None),
        ("Hanover", "NH", "", "hanover", None),
        ("Wilmington", "DE", "", "wilmington", None),
        ("Paris", "", "FR", "paris", "FR"),
        ("Zurich", "ZH", "CH", "zurich", "CH"),
        ("San Diego", "California", "United States", "san diego", "US"),
        ("Hartford", "Connecticut", "US", "hartford", "US"),
        ("Bielefeld", "Nordrhein-Westfalen", "DE", "bielefeld", "DE"),
        ("Remote", "CA", "United States", None, "US"),
        ("Remote", "IN", "US", None, "US"),
        ("Remote", "New York", "United States", None, "US"),
        ("New York", "NY", "United States", "new york", "US"),
        ("", "CA", "United States", None, "US"),
        ("", "IN", "US", None, "US"),
        ("", "DE", "USA", None, "US"),
        ("", "California", "United States", None, "US"),
        ("Hybrid", "Connecticut", "US", None, "US"),
    ],
)
def test_company_address_distinguishes_regions_from_countries(city, state, country, place, code):
    """A board's region cannot supply a city, country or remote eligibility."""
    location = company.location({"city": city, "state": state, "country": country})
    found = extract(location, {})
    assert [item["value"]["name"] for item in found if item["fact"] == "place"] == (
        [place] if place else []
    )
    assert [item["value"] for item in found if item["fact"] == "country"] == (
        [code] if code else []
    )


def test_recruitee_state_without_a_city_does_not_add_a_second_country(monkeypatch):
    """The collector omits missing address components without a placeholder."""
    offer = {
        "id": 7,
        "title": "Translator",
        "description": "Translate reports",
        "locations": [{"state": "CA", "country": "United States"}],
        "remote": True,
    }
    job = collect(monkeypatch, "recruitee", {"offers": [offer]})
    assert job["location"] == "CA, United States"
    found = extract(job["location"], job["metadata"], metadata_origin="provider")
    assert [(item["fact"], item["value"]) for item in found] == [
        ("work_mode", "remote"),
        ("country", "US"),
        ("remote_countries", "unknown"),
    ]
    assert found[1]["excerpt"] == "United States" and found[1]["span"] == [4, 17]
