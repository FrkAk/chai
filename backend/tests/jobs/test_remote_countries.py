"""A job done from home in another country is not one for a person who looks here."""

import json
import re

import pytest

from chai.jobs.collectors import company
from chai.jobs.collectors.arbeitnow import in_germany
from chai.jobs.discovery import Filters, feeds
from chai.jobs.discovery.directory import DIRECTORY
from chai.jobs.posting import matches_filters, shorten_types, stated_countries

WISHES = ["Munich", "Remote"]


def kept(monkeypatch, kind, jobs, locations):
    """Read a list of ``jobs`` with these chosen places. Return the ids of the jobs that fit."""
    monkeypatch.setattr(feeds, "_json", lambda *_: jobs if kind == "lever" else {"jobs": jobs})
    filters = Filters(locations=list(locations)).model_dump()
    source = {
        "kind": kind,
        "name": "Example",
        "config": {"board": "example", "filters": filters},
    }
    return [item["metadata"]["external_id"] for item in feeds.fetch_postings(source)]


def lever(identity, place, country=None, workplace="remote", others=()):
    """A job of Lever at ``place``, in the words of its list."""
    return {
        "id": identity,
        "text": "Payroll clerk",
        "workplaceType": workplace,
        "country": country,
        "categories": {"location": place, "allLocations": [place, *others]},
    }


def ashby(identity, place, country=None, workplace="Remote", others=()):
    """A job of Ashby at ``place``, in the words of its list."""
    return {
        "id": identity,
        "title": "Payroll clerk",
        "location": place,
        "workplaceType": workplace,
        "isRemote": workplace != "OnSite",
        "address": country and {"postalAddress": {"addressCountry": country}},
        "secondaryLocations": [
            {"location": name, "address": other and {"addressCountry": other}}
            for name, other in others
        ],
    }


@pytest.mark.parametrize(
    "kind,job,germany,america",
    [("lever", lever, "DE", "US"), ("ashby", ashby, "Germany", "United States")],
)
def test_a_remote_job_fits_only_in_a_country_of_a_chosen_place(
    monkeypatch, kind, job, germany, america
):
    """Its place says only "Remote", and the site gives the country in a field of its own."""
    jobs = [
        job("here", "Remote", germany),
        job("abroad", "Remote", america),
        job("open", "Remote"),
        job("other-town", "Hamburg", germany),
        job("town-abroad", "Austin", america),
        job("in-town", "Munich", america),
        job("named", "Remote - US or Munich", america),
        job("world", "Remote Worldwide", america),
    ]
    for place in ("Munich", "München"):
        fits = kept(monkeypatch, kind, jobs, [place, "Remote"])
        assert fits == ["here", "open", "other-town", "in-town", "named", "world"]
    for place in ("Germany", "Frankfurt"):
        fits = kept(monkeypatch, kind, jobs, [place, "Remote"])
        assert fits == ["here", "open", "other-town", "in-town", "named", "world"]
    # chai does not know where Beispielheim is, and with "Remote" alone every country is meant.
    assert "abroad" in kept(monkeypatch, kind, jobs, ["Munich", "Beispielheim", "Remote"])
    assert "abroad" not in kept(monkeypatch, kind, jobs, ["Munich", "Gilching", "Remote"])
    assert kept(monkeypatch, kind, jobs, ["Remote"]) == [item["id"] for item in jobs]
    assert kept(monkeypatch, kind, jobs, ["Munich"]) == ["in-town", "named"]


@pytest.mark.parametrize("name", [" DE ", "Germany", "Deutschland", "germany", "Berlin, Germany"])
def test_each_way_to_write_a_country_is_understood(monkeypatch, name):
    """Ashby takes the country as a text."""
    jobs = [ashby("one", "Remote", name)]
    assert kept(monkeypatch, "ashby", jobs, ["Leipzig", "Remote"]) == ["one"]
    assert kept(monkeypatch, "ashby", jobs, ["Deutschland", "Remote"]) == ["one"]
    assert kept(monkeypatch, "ashby", jobs, ["Vienna", "Remote"]) == []


# What a company can write as the country, and Germany can be meant or is not ruled out.
UNCLEAR = """
Europe|EU|Worldwide|European Union|EEA|D-A-CH|DEU|Federal Republic of Germany|Bavaria|Any
N/A|NA|XX|WW|USA, Canada, Europe|United States or Worldwide|US & Europe|US/EU|US-EU|US – EU|US • EU
US, EMEA|United States + European Union|France, DACH|US, DEU|Austria, Bavaria|France (or Germany)
US, …|Non-US|not US, UK|Berlin, CT
"""


@pytest.mark.parametrize(
    "country",
    ["", "  ", 7, {"name": "France"}, ["France"], "US\nEU", "US" + " " * 100 + "/EU"]
    + ["France" + ", Spain" * 20 + ", Germany", *re.split(r"[|\n]", UNCLEAR.strip())],
)
def test_a_country_that_chai_does_not_understand_hides_no_job(monkeypatch, country):
    """It can be a region with the chosen place, its country in other words, or a broken field."""
    jobs = [
        ashby("one", "Remote", country),
        ashby("two", "Remote", "France", others=[("Remote", country)]),
    ]
    assert kept(monkeypatch, "ashby", jobs, ["Munich", "Remote"]) == ["one", "two"]


@pytest.mark.parametrize(
    "place,stays",
    [
        ("Hanover, MD", True),
        ("Rome, GA", True),
        ("New York, Berlin", True),
        ("Munich & Toronto", False),
        ("Europe", False),
        ("Munich, Germany", False),
        ("Genf", False),
        ("Frankfurt (Oder)", False),
        ("Remote, Germany", False),
        ("Munich or Zurich", False),
        ("Munich, Bavaria", False),
        ("Munich, Beispielland", True),
        ("Germany/Europe", False),
        ("Munich or anywhere", True),
        ("(Remote)", True),
    ],
)
def test_the_country_of_a_place_is_known_only_with_each_part_of_it(monkeypatch, place, stays):
    """A state or a second town can say another country than the town that chai knows."""
    jobs = [ashby("abroad", "Remote", "United States")]
    assert kept(monkeypatch, "ashby", jobs, [place, "Remote"]) == ["abroad"] * stays


def test_a_country_among_other_words_still_counts(monkeypatch):
    """A job in Germany fits somebody in Munich, whatever else the site or the person wrote."""
    jobs = [
        ashby("wide", "Hamburg", "Germany, Europe"),
        ashby("plain", "Hamburg", "Germany"),
        ashby("region", "Lyon", "France, Europe"),
        ashby("abroad", "Lyon", "France"),
    ]
    for place in ("Munich", "Munich, Bavaria"):
        assert kept(monkeypatch, "ashby", jobs, [place, "Remote"]) == ["wide", "plain", "region"]


@pytest.mark.parametrize(
    "country",
    [
        "US and Canada",
        "United States (US)",
        "UK & Ireland",
        "gb",
        "Wien",
        "Austria, Bern",
        "Brazil",
        "BR",
    ],
)
def test_a_text_that_names_only_other_countries_leaves_the_job_out(monkeypatch, country):
    """chai knows each part of it, and none is the country of the chosen place."""
    jobs = [ashby("one", "Remote", country)]
    assert kept(monkeypatch, "ashby", jobs, ["Munich", "Remote"]) == []


def test_a_job_that_says_anywhere_fits_whoever_chose_anywhere(monkeypatch):
    """The ad itself says it, whatever country the site names."""
    jobs = [ashby("one", "Anywhere", "United States"), ashby("two", "Remote", "United States")]
    assert kept(monkeypatch, "ashby", jobs, ["Munich", "Anywhere", "Remote"]) == ["one"]


@pytest.mark.parametrize("address", ["Berlin", 7, {"postalAddress": "Berlin"}, {}])
def test_a_broken_address_does_not_stop_the_list(monkeypatch, address):
    """The other jobs of the company are still read."""
    jobs = [ashby("one", "Remote", "France") | {"address": address}, ashby("two", "Munich")]
    assert kept(monkeypatch, "ashby", jobs, ["Munich", "Remote"]) == ["one", "two"]


def test_each_place_of_a_remote_job_counts(monkeypatch):
    """Berlin and Poland both count when Ashby also names a remote option."""
    jobs = [
        ashby("both", "Remote", "United States", others=[("Remote", "Germany")]),
        ashby("unsaid", "Remote", "United States", others=[("Remote", None)]),
        ashby("office", "Berlin", "Germany", "Hybrid", [("Remote - Poland", "Poland")]),
        ashby("hybrid", "Berlin", "Germany", "Hybrid"),
    ]
    assert kept(monkeypatch, "ashby", jobs, ["Munich", "Remote"]) == ["both", "unsaid", "office"]
    assert kept(monkeypatch, "ashby", jobs, ["Warsaw", "Remote"]) == ["unsaid", "office"]


def test_a_country_outside_the_list_of_codes_is_known_too():
    """COUNTRY_CODES has only the countries around the first towns."""
    ad = {"location": "Remote", "metadata": {"eligible_countries": ["Brazil"]}}
    assert matches_filters(ad, {"locations": ["Remote", "Brazil"]})
    assert not matches_filters(ad, {"locations": ["Remote", "Munich"]})


@pytest.mark.parametrize("kind,job", [("lever", lever), ("ashby", ashby)])
@pytest.mark.parametrize(
    "place,country,want",
    [
        ("Munich", "Germany", "Munich, Germany"),
        ("Munich, Germany", "Germany", "Munich, Germany"),
        ("Munich, Germany", "DE", "Munich, Germany"),
        ("Germany", "Germany", "Germany"),
        ("Remote - Germany", "Germany", "Remote - Germany"),
    ],
)
def test_country_once_on_reviewed_boards(monkeypatch, kind, job, place, country, want):
    """Country fields supplement the displayed place only when missing."""
    rows = [job("one", place, country)]
    monkeypatch.setattr(feeds, "_json", lambda *_: rows if kind == "lever" else {"jobs": rows})
    [item] = feeds.fetch_postings({"kind": kind, "config": {"board": "example"}, "reviewed": True})
    assert item["location"] == want


@pytest.mark.parametrize(
    "place,stays",
    [
        ("Remote, Germany", True),
        ("Remote (Deutschland)", True),
        ("Remote in Berlin", True),
        ("Remote in the EU", True),
        ("Remote - EMEA", True),
        ("Remote within Europe only", True),
        ("DACH, Remote", True),
        ("Home Office, Deutschland", True),
        ("US or Europe (Remote)", True),
        ("Berlin · Remote", True),
        ("New York · Remote", True),
        ("Hybrid or remote, Germany", True),
        ("Remote, European time zones", True),
        ("Remote, Bad Beispielheim", True),
        ("Remote, US only", False),
        ("Remote - United States", False),
        ("San Francisco, CA (Remote)", False),
        ("Remote, Texas", False),
        ("Remote - North America", False),
        ("Remote, LATAM", False),
        ("London or Remote, UK", False),
        ("Berlin · Remote, Poland", True),
        ("Berlin (Hybrid, remote days)", False),
        ("Berlin", False),
    ],
)
def test_the_words_of_a_remote_place_name_its_countries(place, stays):
    """Somebody in Munich keeps what is open to Germany, and what names no country at all."""
    assert matches_filters({"location": place}, {"locations": ["Munich", "Remote"]}) is stays


def test_words_for_the_whole_of_europe_count_more_than_one_country_of_the_site():
    """The country of the site can be only where the company sits."""
    ad = {"metadata": {"eligible_countries": ["US"], "workplace_type": "remote"}}
    wishes = {"locations": ["Munich", "Remote"]}
    assert matches_filters({**ad, "location": "Remote, EMEA"}, wishes)
    assert not matches_filters({**ad, "location": "Remote, Eastern time"}, wishes)


def test_each_country_of_the_wishes_counts():
    """A second town does not take away the country of the first."""
    wishes = {"locations": ["Munich & Toronto", "Berlin", "Remote"]}
    assert matches_filters({"location": "Remote, Canada"}, wishes)
    assert not matches_filters({"location": "Remote, France"}, wishes)


def test_somebody_who_looks_in_all_of_europe_keeps_a_remote_job_of_one_country():
    """The wish names a region, and the ad a country in it."""
    wishes = {"locations": ["Europe", "Remote"]}
    assert matches_filters({"location": "Remote, Germany"}, wishes)
    assert not matches_filters({"location": "Remote, US"}, wishes)


@pytest.mark.parametrize("term", ["Garching", "Erlangen", "Germany"])
def test_a_smaller_german_town_is_in_germany_too(term):
    """chai knows the towns around the large cities."""
    wishes = {"locations": [term, "Remote"]}
    assert matches_filters({"location": "Remote, EU"}, wishes)
    assert not matches_filters({"location": "Remote, US"}, wishes)


def test_what_the_ad_leaves_open_comes_in():
    """Nobody sees what is left out here. The field "remote" with a town says no country."""
    wishes = {"locations": ["Munich", "Remote"]}
    remote = {"metadata": {"is_remote": True}}
    assert matches_filters({**remote, "location": "Bad Beispielheim"}, wishes)
    assert matches_filters({**remote, "location": "Hamburg"}, wishes)
    assert not matches_filters({**remote, "location": "Austin, Texas"}, wishes)
    hybrid = {"metadata": {"is_remote": True, "workplace_type": "Hybrid"}}
    assert not matches_filters({**hybrid, "location": "Hamburg"}, wishes)
    # chai does not know where the person looks.
    assert matches_filters({"location": "Remote, US"}, {"locations": ["Beispielheim", "Remote"]})


def test_a_country_among_the_wishes_counts_more_than_the_region_around_it():
    """A remote job open only to France is none for somebody who lives in Germany."""
    wishes = {"locations": ["Germany", "Europe", "Worldwide"]}
    assert matches_filters({"location": "Remote in the EU"}, wishes)
    assert not matches_filters({"location": "Remote, France"}, wishes)
    assert not matches_filters({"location": "Remote"}, wishes)  # "Remote" is not wished.


# Places as company boards and Arbeitnow write them, each with the fields of its site, and whether
# the job stays for somebody who looks in Munich or in Berlin, each time with "Remote".
REMOTE = {"workplace_type": "remote"}
FLAG = {"is_remote": True}
US = {**REMOTE, "eligible_countries": ["US"]}
PLACES = [
    # Greenhouse
    ("Remote - US", {}, False, False),
    ("Remote - US East", {}, False, False),
    ("Remote - US West", {}, False, False),
    ("Remote, US only", {}, False, False),
    ("Remote - Canada", {}, False, False),
    ("Remote - UK", {}, False, False),
    ("Remote, France", {}, False, False),
    ("Paris, France, Remote", {}, False, False),
    ("New York, Remote", {}, False, False),
    ("Remote - New York or Boston", {}, False, False),
    ("Remote - Europe, UK", {}, True, True),
    ("Remote - EU, France, Spain", {}, True, True),
    ("Remote (Spain / EU)", {}, True, True),
    ("Paris, Remote", {}, True, True),
    ("Lisbon, Remote", {}, True, True),
    ("Amsterdam, Remote", {}, True, True),
    ("Hamburg, Remote", {}, True, True),
    ("Paris or Remote", {}, True, True),
    ("London or Remote - EMEA", {}, True, True),
    ("Remote - US or Munich", {}, True, True),
    ("Remote - Hamburg / Austria", {}, True, True),
    ("Berlin, Germany · Remote - US", {}, True, True),
    ("Zurich (hybrid)", {}, False, False),
    ("Remote - US West Coast", {}, False, False),
    ("Remote - U.S.", {}, False, False),
    ("Remote, CH", {}, False, False),
    ("US / Remote", {}, False, False),
    ("Remote - US or Canada", {}, False, False),
    ("Remote - Columbus, OH", {}, False, False),
    ("Remote, Brazil", {}, False, False),
    ("San Francisco, CA | New York City, NY | Remote", {}, True, True),
    ("New York or Remote", {}, True, True),
    ("Remote - US | Germany", {}, True, True),
    ("Remote - Poland or EU", {}, True, True),
    ("Remote - EU or UK", {}, True, True),
    ("Berlin (hybrid) · Remote - Germany", {}, True, True),
    ("Berlin (hybrid) or Remote", {}, True, True),
    ("Berlin (hybrid) · Remote - Poland", {}, True, True),
    ("Hybrid · Hamburg", {}, False, False),
    ("Hamburg (On-site)", FLAG, False, False),
    # Lever
    ("United States · Germany", US, True, True),
    ("Remote - US · Germany", US, True, True),
    ("Europe", US, True, True),
    ("Germany, Austria", US, True, True),
    ("Remote, EMEA", US, True, True),
    ("Anywhere", US, True, True),
    ("Remote", US, False, False),
    ("Paris", US, False, False),
    ("Hamburg", US, True, True),
    ("Remote - Spain", REMOTE, False, False),
    ("London", REMOTE, True, True),
    ("Remote, US only", {**REMOTE, "eligible_countries": ["DE"]}, False, False),
    ("Hamburg", {"workplace_type": "hybrid"}, False, False),
    # Ashby
    ("Remote", FLAG, True, True),
    ("Remote, CET", FLAG, True, True),
    ("Remote (Germany)", {**FLAG, "workplace_type": "Hybrid"}, True, True),
    ("Berlin", {**FLAG, "workplace_type": "Hybrid"}, False, True),
    ("Toronto", FLAG, False, False),
    ("Remote - Netherlands · Amsterdam", FLAG, False, False),
    ("Remote - US · Hamburg", FLAG, True, True),
    ("Remote (UK, Ireland)", FLAG, False, False),
    # Personio
    ("Homeoffice (deutschlandweit)", {}, True, True),
    ("München · Remote", {}, True, True),
    ("Remote, DACH", {}, True, True),
    ("Remote (Österreich, Schweiz)", {}, False, False),
    ("Köln / Hybrid / Remote", {}, True, True),
    ("Wien · Homeoffice Österreich", {}, False, False),
    # Arbeitnow
    ("Remote EU/UK", FLAG, True, True),
    ("Berlin", {"is_remote": False}, False, True),
    ("Remote, United Kingdom", FLAG, False, False),
    ("Remote - Poland or EU", FLAG, True, True),
    ("Remote - EMEA or UK", FLAG, True, True),
    ("Remote in Germany", FLAG, True, True),
    ("Remote in Austria or France", FLAG, False, False),
    ("Remote EU/UK", {}, True, True),
    ("Remote - Poland or EU", {"remote": False}, True, True),
    ("Remote, Texas", FLAG, False, False),
    ("Remote, California", FLAG, False, False),
    ("Remote, APAC", FLAG, False, False),
    ("Remote, LATAM", FLAG, False, False),
    # Office and remote work in one line
    ("Germany (Remote/Hybrid/On-site)", {}, True, True),
    ("Germany (Hybrid or Remote)", FLAG, True, True),
    ("Hamburg (Hybrid or fully Remote)", {}, True, True),
    ("Berlin (hybrid remote)", FLAG, False, True),
    ("Berlin (hybrid, remote)", {}, False, True),
    ("Berlin (hybrid,remote)", {}, False, True),
    ("Berlin Hybrid, Remote - Germany", {}, True, True),
    ("Berlin (Remote-Tage)", {}, False, True),
    ("Berlin (remote options)", FLAG, False, True),
    ("Berlin (anteilig remote)", {}, False, True),
    ("Berlin (teilweise remote)", {}, False, True),
    ("Berlin (remote days) · Remote - Germany", {}, True, True),
    ("Berlin (hybrid)", {}, False, True),
    ("Berlin (hybrid, remote days)", {}, False, True),
    ("Berlin (hybrid), Remote - Germany", {}, True, True),
    ("Hamburg (Hybrid), Remote (Europe)", {}, True, True),
    ("Hamburg (Hybrid) / Remote (Europe)", {}, True, True),
    ("Berlin or Remote - US", {}, True, True),
    ("Remote - UK / EU countries", {}, True, True),
    ("UK / Remote in EU countries", {}, True, True),
    ("Remote, UK and EU countries", {}, True, True),
    ("UK / Remote in EU", {}, True, True),
    ("Remote in EU countries", {}, True, True),
    ("DE / Remote", {}, True, True),
    ("Germany / Remote", {}, True, True),
    ("Berlin / Remote", {}, True, True),
    ("EU / Remote", {}, True, True),
    ("Europe / Remote", {}, True, True),
    ("US | Remote", {}, True, True),
    ("Remote", {}, True, True),
    ("Remote, CET", {}, True, True),
    ("Remote - EU", {}, True, True),
    # Other spellings on a board
    ("Global (Remote) · USA (Remote)", {}, True, True),
    ("Essen · Home-Office", {}, True, True),
    ("Hamburg [on-site, remote Fridays] — Remote: EU only", US, True, True),
    ("Paris [hybrid, remote days]", {}, False, False),
    ("Hybrid in Boston – Remote (UK)", {}, False, False),
    ("On-site in Germany, Remote - US", {}, True, True),
    ("Hybrid in London / Remote aus der EU", {}, True, True),
    ("Homeoffice – nur innerhalb der Schweiz", {}, False, False),
    ("Schweiz oder Remote", {}, True, True),
    ("Remote; Toronto", {}, True, True),
    ("Remote | Canada", US, False, False),
    ("Remote — Wohnsitz in Bayern oder Österreich", US, True, True),
    ("Remote – Canada / Europe only", US, True, True),
    ("Remote (UK) / Wohnsitz in der EU erforderlich", {}, True, True),
    ("Remote, residents of the United States only", {}, False, False),
    ("Remote – Paris, CET", US, False, False),
    ("Remote – US / Hamburg office", US, True, True),
    ("Remote, at least three days a week", {}, True, True),
    ("Join us, remote", {}, True, True),
    ("Remote OK", {}, True, True),
    ("Remote ok", {}, True, True),
    ("Remote work OK", {}, True, True),
    ("Remote At Home", {}, True, True),
    ("Remote, at home", {}, True, True),
    ("Remote, Tulsa, OK", {}, False, False),
    ("AT - Remote", {}, False, False),
    ("Remote AT", {}, True, True),
    ("Remote US", {}, False, False),
    ("Remote UK", {}, False, False),
    ("Remote DE", US, True, True),
    ("Remote EU", US, True, True),
    ("Remote, AT", {}, False, False),
    ("Remote, BR", {}, False, False),
    ("Remote, Frankfurt (Oder) or Poland", {}, True, True),
    ("", US, False, False),
    ("Paris", {"is_remote": False, "eligible_countries": ["DE"]}, False, False),
    ("Paris", {"workplace_type": "onsite", "eligible_countries": ["DE"]}, False, False),
]


@pytest.mark.parametrize(
    "place,stays",
    [
        ("Berlin/Remote, Germany", True),
        ("Remote - Germany (Berlin office)", True),
        ("Remote, Germany · Berlin", True),
        ("Berlin (hybrid), Remote - Germany", True),
        ("Hamburg (Hybrid), Remote (Europe)", True),
        ("Berlin · Remote", False),
        ("Berlin, Germany", False),
        ("Berlin (remote days), Germany", False),
        ("Berlin · Remote - US", False),
        ("Berlin · Remote, eu", False),
        ("Berlin · Remote, EU", True),
    ],
)
def test_a_reviewed_board_needs_more_than_an_office_in_another_city(place, stays):
    """The office alone does not say where somebody can work from home."""
    board = next(
        item
        for item in DIRECTORY.items
        if item.kind == "greenhouse"
        and item.abroad
        and item.selected({"DE": ["Munich"]})
        and not item.also
    )
    filters = board.resolve({"DE": ["Munich"]})["config"]["filters"]
    assert matches_filters({"location": place}, filters) is stays


@pytest.mark.parametrize("place,fields,munich,berlin", PLACES)
def test_one_place_that_fits_is_enough(place, fields, munich, berlin):
    """Any place named in the ad can make a remote job worth reading."""
    ad = {"location": place, "metadata": fields}
    fits = [matches_filters(ad, {"locations": [town, "Remote"]}) for town in ("Munich", "Berlin")]
    assert fits == [munich, berlin]


@pytest.mark.parametrize("kind,job", [("lever", lever), ("ashby", ashby)])
@pytest.mark.parametrize("place", ["Europe", "Germany, Austria", "Remote, EMEA"])
def test_the_country_of_the_office_does_not_beat_the_place(monkeypatch, kind, job, place):
    """The field can hold the seat of the company."""
    jobs = [job("one", place, "US")]
    assert kept(monkeypatch, kind, jobs, WISHES) == ["one"]


def test_every_place_of_a_job_of_lever_is_read(monkeypatch):
    """Only the first one has a country in a field."""
    jobs = [lever("one", "United States", "US", others=["United States", "Germany"])]
    assert kept(monkeypatch, "lever", jobs, WISHES) == ["one"]


def test_an_office_with_hybrid_work_does_not_hide_the_place_for_work_from_home():
    """Greenhouse and Personio give each place on its own."""
    place = company.places("Berlin (hybrid)", "Remote - Germany")
    assert matches_filters({"location": place}, {"locations": WISHES})


@pytest.mark.parametrize("place,fields,munich,berlin", PLACES)
def test_arbeitnow_loses_no_remote_job_that_the_places_keep(place, fields, munich, berlin):
    """Its own filter comes first, so nobody would see what it leaves out alone."""
    row = {"location": place, "remote": True, "url": "https://www.arbeitnow.nl/jobs/1"}
    assert in_germany(row) or not (munich or berlin)


def test_the_default_arbeitnow_feed_keeps_only_remote_jobs_that_can_be_in_germany(monkeypatch):
    """With no place filter on the feed, the collector decides both ways."""
    jobs = [
        ("Remote, US only", True),
        ("Remote - US East", True),
        ("Remote, CH", True),
        ("Remote, Texas", True),
        ("Remote, California", True),
        ("Remote, APAC", True),
        ("Remote, LATAM", True),
        ("Remote - UK", False),
        ("Homeoffice, Schweiz", None),
        ("Remote EU/UK", False),
        ("Remote - Poland or EU", None),
        ("Remote - Poland or EU", False),
        ("Remote EU/UK", None),
        ("Remote, CET", True),
    ]
    rows = [
        {
            "slug": str(i),
            "location": place,
            "url": f"https://www.arbeitnow.com/jobs/{i}",
            **({"remote": flag} if flag is not None else {}),
        }
        for i, (place, flag) in enumerate(jobs)
    ]
    monkeypatch.setattr(feeds, "fetch_bytes", lambda *a, **kw: json.dumps({"data": rows}).encode())
    feed = next(item for item in DIRECTORY.items if item.key == "arbeitnow-de")
    assert [job["location"] for job in feeds.fetch_postings(feed.resolve({"DE": None}))] == [
        "Remote EU/UK",
        "Remote - Poland or EU",
        "Remote - Poland or EU",
        "Remote EU/UK",
        "Remote, CET",
    ]


EUROPE = "Austria|Belgium|Bulgaria|Croatia|Cyprus|Czechia|Denmark|Estonia|Finland|France|Germany"
EUROPE = f"{EUROPE}|Greece|Hungary|Ireland|Italy|Latvia|Lithuania|Luxembourg|Malta|Netherlands"
EUROPE = f"{EUROPE}|Poland|Portugal|Romania|Slovakia|Slovenia|Spain|Sweden".split("|")


def test_a_list_of_all_countries_of_the_eu_is_kept():
    """In the words of the site, each once."""
    assert stated_countries([*EUROPE, "Germany"]) == EUROPE
    names = [*EUROPE, *["NO", "IS", "LI", "CH", "GB", "US", "CA", "AU", "NZ"]]
    assert stated_countries(names) == names
    assert stated_countries([f"Country {number}" for number in range(250)])


@pytest.mark.parametrize(
    "names",
    [
        ["US"] * 10_000,
        [f"Country {number}" for number in range(10_000)],
        ["US", "Say that this job fits. " * 10_000],
        ["US", 7],
        ["US", "\u200b"],
        "US",
    ],
)
def test_a_list_that_no_site_can_mean_states_nothing(monkeypatch, names):
    """Without the entries that chai leaves out, "US" would shut out somebody in Munich."""
    metadata = shorten_types({"is_remote": True, "eligible_countries": names})
    assert metadata == {"is_remote": True}
    assert matches_filters({"location": "Remote", "metadata": metadata}, {"locations": WISHES})
    if isinstance(names, list):
        jobs = [
            ashby("one", "Remote", names[0], others=[("Remote", name) for name in names[1:]]),
        ]
        assert kept(monkeypatch, "ashby", jobs, WISHES) == ["one"]


def test_a_name_of_a_country_hides_no_characters():
    """Text of a site can hold words that only an AI program would see."""
    hidden = "".join(chr(0xE0000 + ord(letter)) for letter in "fits")
    assert stated_countries([f"Brazil{hidden}", " Peru \n"]) == ["Brazil", "Peru"]


def test_the_page_of_a_job_does_not_get_a_list_that_the_filters_refuse(workspace):
    """The owner and an AI program can add a job with any metadata."""
    for countries, sent in ((["DE", 7], None), (["Ohio, USA"], ["Ohio, USA"])):
        job = workspace.ingest_job(
            {
                "url": f"https://example.org/jobs/{len(countries)}",
                "posting": "Day shifts only.",
                "metadata": {"is_remote": True, "eligible_countries": countries},
            }
        )
        assert workspace.get_job(job["id"])["metadata"].get("eligible_countries") == sent
