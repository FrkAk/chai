"""The offline place index ships with the service."""

import sqlite3
import struct
from contextlib import closing
from hashlib import file_digest
from importlib.resources import files

from chai.jobs import places


def test_the_place_index_is_complete_and_readable():
    """Check the packaged snapshot and the link from a name to its place."""
    path = files("chai.jobs").joinpath("places.sqlite")
    with path.open("rb") as file:
        assert (
            file_digest(file, "sha256").hexdigest()
            == places.REVISION
            == ("df5cb31bf39cb10f9e47543327334524a2a0445c5e6328d8c184e43767393689")
        )
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert db.execute("SELECT count(*) FROM place").fetchone() == (238200,)
        assert db.execute("SELECT code FROM area_alias WHERE name='日本'").fetchone() == ("JP",)
        (ids,) = db.execute("SELECT ids FROM alias WHERE name='muenchen'").fetchone()
        assert db.execute(
            "SELECT p.name, a.name, c.name FROM place p "
            "JOIN area a ON a.code=p.region JOIN area c ON c.code=substr(p.region,1,2) "
            "WHERE p.id=?",
            struct.unpack("<I", ids),
        ).fetchone() == ("Munich", "Bavaria", "Germany")


def test_suggestions_find_local_names_and_distinguish_namesakes():
    """Common spellings lead to the same ID, with labels for the choice."""
    from chai.jobs.places import suggest

    for spelling in ("München", "Munich", "Muenchen", "Münch"):
        assert suggest(spelling)[0] == {
            "id": 2867714,
            "name": "Munich",
            "state": "Bavaria",
            "country": "Germany",
        }
    assert suggest("Istanbul") == suggest("İstanbul")
    assert 2867714 in {row["id"] for row in suggest("Mu")}
    assert suggest("İstanbul")[0]["id"] == 745044
    options = suggest("Paris", limit=3)
    assert options[0]["country"] == "France"
    assert options[2]["state"] == "Texas"
    assert suggest("  ") == []


def test_a_circle_uses_the_confirmed_city_and_the_whole_alternative():
    """Check namesakes, missing districts, conflicting qualifiers and several places."""
    from chai.jobs.places import judge

    assert judge("Paris, Texas", 2988507) == "away"
    assert judge("Paris, TX, US", 4717560) == "near"
    assert judge("Paris, TX, France", 2988507) == "unclear"
    assert judge("Paris, FR · Somewhere", 2950159) == "unclear"
    assert judge("Paris, FR · Somewhere / Potsdam, DE", 2950159) == "near"
    assert judge("Paris, FR; Dublin, IE", 2950159) == "away"
    assert judge("Frankfurt (Oder), DE", 2925533) == "away"
    assert judge("Frankfurt, Brandenburg, DE", 2925533) == "away"
    assert judge("Frankfurt am Main, DE", 2925535) == "away"
    assert judge("Kadıköy, İstanbul, TR", 745044) == "near"
    assert judge("Kadıköy, İstanbul, DE", 745044) == "unclear"
    assert judge("Kadıköy, DE, İstanbul", 745044) == "unclear"
    assert judge("Kadıköy, unknown, İstanbul", 745044) == "unclear"
    assert judge("Kadıköy", 745044) == "unclear"
    assert judge("Poole, United Kingdom", 2950159) == "away"
    assert judge("Berlin, unknown", 2950159) == "unclear"
    assert judge("???", 2950159) == "unclear"
    assert judge("", 2950159) == "unclear"
    assert judge(None, 2950159) == "unclear"


def test_an_area_is_unclear_when_it_touches_the_circle():
    """Countries and states are broader than individual towns."""
    from chai.jobs.places import judge

    assert judge("Germany", 2950159) == "unclear"
    assert judge("Portugal", 2950159) == "away"
    assert judge("Brandenburg, DE", 2950159) == "unclear"
    assert judge("Bavaria", 2950159) == "away"
    assert judge("Bavaria, Germany", 2867714) == "unclear"
    assert judge("Hessen", 2928810) == "unclear"


def test_distance_in_kilometres_and_translated_names():
    """The same rule applies on either side of the chosen radius."""
    from chai.jobs.places import judge

    assert judge("Potsdam, DE", 2950159, 20) == "away"
    assert judge("Potsdam, DE", 2950159) == "near"
    assert judge("Gebze, TR", 745044) == "away"
    assert judge("Gebze, TR", 745044, 50) == "near"
    for centre, town in [
        (745044, "Maslak, TR"),
        (2759794, "Amstelveen, NL"),
        (2988507, "Courbevoie, FR"),
        (756135, "Piaseczno, PL"),
        (3448439, "Osasco, BR"),
        (2964574, "Dún Laoghaire, IE"),
        (2867714, "Garching, DE"),
        (756135, "Warszawa"),
        (3448439, "Sao Paulo"),
    ]:
        assert judge(town, centre) == "near", town


def test_a_city_can_come_anywhere_in_a_list_of_offices():
    """Commas can separate offices, and one field may include a postal address."""
    from chai.jobs.places import judge

    for text, munich, stuttgart in [
        (
            (
                "Karlsruhe, Stuttgart, Köln, Frankfurt am Main, München, "
                "76131 Karlsruhe, Deutschland, 68163 Mannheim"
            ),
            "near",
            "near",
        ),
        ("Frankfurt am Main, Stuttgart, Köln, München, Mannheim", "near", "near"),
        ("Munich, Berlin, Germany", "near", "away"),
        ("London, Munich HQ", "near", "unclear"),
        ("Munich, Berlin (Remote)", "near", "unclear"),
        ("Munich or Berlin · München (Remote)", "near", "unclear"),
        ("Munich or Berlin", "near", "unclear"),
        ("München (Remote)", "near", "unclear"),
        ("Berlin, Hamburg", "away", "away"),
        ("70563 Stuttgart · Stuttgart-Vaihingen", "unclear", "near"),
        ("70563 Stuttgart", "away", "near"),
        ("Stuttgart-Vaihingen", "unclear", "near"),
    ]:
        assert judge(text, 2867714) == munich, text
        assert judge(text, 2825297) == stuttgart, text


def test_a_whole_word_can_still_belong_to_another_place():
    """A complete name or a subdivision can rule out a matching word."""
    from chai.jobs.places import judge

    assert judge("Berlin, New Hampshire", 2950159) == "away"
    assert judge("Berlin, New Hampshire USA", 2950159) != "near"
    assert judge("Paris, Texas (hybrid)", 2988507) != "near"
    assert judge("New Berlin office", 2950159) == "unclear"
    assert judge("Berlin, Berlin, New Hampshire", 2950159) == "away"
    assert judge("London, Paris, Paris, TX", 2988507) == "away"
    assert judge("New Berlin", 2950159) == "away"
    assert judge("Munich, Paris, Texas", 2988507) == "away"
    assert judge("Frankfurt (Oder), Berlin", 2925533) == "away"
    assert judge("Parisian office", 2988507) == "unclear"


def test_a_region_alone_cannot_rule_out_an_ad():
    """An unexplained initialism is insufficient evidence for a distant town."""
    from chai.jobs.places import judge

    assert judge("APAC", 2147714) == "unclear"
    assert judge("LATAM", 3448439) == "unclear"
    assert judge("LATAM, Mexico City", 3448439) == "unclear"
    assert judge("APAC, London", 2147714) == "unclear"
    assert judge("BERLIN", 2950159) == "near"
    for label in ("EU", "European Union", "DACH", "EMEA"):
        assert judge(label, 2867714) == "unclear"
    assert judge("Apac, Uganda", 2147714) == "away"
    assert judge("APAC, Uganda", 235130) == "near"


def test_a_state_qualifies_its_town_before_it_names_a_city():
    """A state capital is not the location of every job in that state."""
    from chai.jobs.places import judge

    assert judge("Amherst, New York, United States", 5128581) == "away"
    assert judge("Watkins Glen, New York, United States", 5128581) == "unclear"
    assert judge("Elmira, NY · Chemung, New York, United States", 5128581) == "unclear"
    assert judge("Campinas, São Paulo", 3448439) == "away"
    assert judge("Amherst, New York, United States", 5107129) == "near"


def test_a_short_name_can_identify_a_city():
    """Local names survive both the suggestions and the distance check."""
    from chai.jobs.places import judge, suggest

    for name, city in [("東京", 1850147), ("巴黎", 2988507), ("悉尼", 2147714), ("北京", 1816670)]:
        assert city in {item["id"] for item in suggest(name)}
        assert judge(name, city) == "near"


def test_an_unknown_subdivision_does_not_contradict_a_city_and_country():
    """Local spellings and abbreviations can be missing from the subdivision data."""
    from chai.jobs.places import judge

    assert judge("München, Bayern, Germany", 2867714) == "near"
    assert judge("Toronto, ON, Canada", 6167865) == "near"
    assert judge("Toronto, ON, Canada", 5174095) != "near"


def test_only_identical_labels_get_a_landmark_that_survives_the_choice():
    """A short answer may have only one of the namesakes."""
    from chai.jobs.places import place, suggest

    choices = suggest("San Antonio")
    luzon = [row for row in choices if row["state"] == "Central Luzon"]
    assert [row["id"] for row in luzon] == [1690321, 1690313]
    assert "Subic" in luzon[0]["hint"] and "Papaya" in luzon[1]["hint"]
    assert all(place(row["id"]) == row for row in luzon)
    assert all("hint" not in row for row in suggest("San Antonio", limit=7))
    for name in ("Zelenikovo", "Hanjishart"):
        labels = suggest(name)
        assert len(
            {(row["name"], row["state"], row["country"], row.get("hint")) for row in labels}
        ) == len(labels)


def test_subdivision_names_and_codes_qualify_towns_across_borders():
    """Only the office in the named subdivision counts, however it is separated."""
    from chai.jobs.places import judge

    for name in (
        "Friedberg (Hessen)",
        "Friedberg / Hesse",
        "Friedberg – DE-HE",
        "Friedberg, Hessen",
    ):
        assert judge(name, 2924802) == "near", name
        assert judge(name, 2924803) == "away", name
        assert judge(name, 2779243) == "away", name
    for name in ("Paris (Texas)", "Paris/US-TX", "Paris - US", "Paris, Texas"):
        assert judge(name, 4717560) == "near", name
        assert judge(name, 2988507) == "away", name
    assert judge("Bad Hersfeld, Hessen, DE", 2911298) == "away"
    assert judge("Bad Hersfeld, DE-HE, DE", 2953439) == "near"
    assert judge("Friedberg, unknown", 2924802) == "unclear"
    for label in ("Klettgau", "Hohe Börde"):
        assert judge(label, 2911298) == "unclear"
    for label in ("Munich/Hamburg", "Munich, Hamburg", "Munich, DE / Hamburg, DE"):
        assert judge(label, 2867714) == judge(label, 2911298) == "near"


def test_each_qualified_office_can_start_or_end_a_list():
    """A second city can also be the name of a state."""
    for first, second, centres in [
        ("Munich, DE", "Hamburg, DE", (2867714, 2911298)),
        ("London, United Kingdom", "New York, United States", (2643743, 5128581)),
        ("Munich, Bavaria, Germany", "Hamburg, Hamburg, Germany", (2867714, 2911298)),
        ("Amherst, NY", "New York, NY", (5107129, 5128581)),
        ("Amherst, New York, United States", "New York, United States", (5107129, 5128581)),
    ]:
        for separator in (", ", " / ", " · ", "; ", " | "):
            for pair in ((first, second), (second, first)):
                label = separator.join(pair)
                for centre in centres:
                    assert places.judge(label, centre) == "near", (label, centre)


def test_a_town_named_like_its_state_can_follow_the_country():
    """The country name can itself be another town in the same state."""
    for label in ("Mozambique, Nampula, Nampula", "Nampula, Nampula, Mozambique"):
        assert places.judge(label, 1033356) == "near"


def test_a_country_named_like_its_capital_still_qualifies_the_town():
    """The address names one office, even when the town and state names coincide."""
    for label, town, capital in [
        ("Cobán, Alta Verapaz, Guatemala", 3598119, 3598132),
        ("David, Chiriquí Province, Panama", 3711668, 3703443),
        ("Colón, Colón, Panamá", 3712076, 3703443),
        ("Monterrey, Nuevo León, Mexico", 3995465, 3530597),
        ("Diekirch, Diekirch, Luxembourg", 2960657, 2960316),
        ("Woodlands, Singapore", 1882316, 1880252),
        ("Amherst, US, New York", 5107129, 5128581),
        ("Amherst, US, New York, London, UK", 5107129, 5128581),
    ]:
        assert places.judge(label, town, 0) == "near", label
        assert places.judge(label, capital, 0) != "near", label


def test_a_postcode_prefix_leaves_the_town_and_its_qualifiers():
    """A postal prefix works across countries and between offices."""
    for label, near, away in (
        ("85748 Garching", 2867714, 2950159),
        ("97070 Würzburg", 2805615, 2950159),
        ("36251 Bad Hersfeld", 2953439, 2911298),
        ("01000-000 São Paulo, BR", 3448439, 2988507),
        ("75000 Paris, FR", 2988507, 4717560),
    ):
        assert places.judge(label, near) == "near", label
        assert places.judge(label, away) == "away", label
        assert places.judge(f"{label} · Somewhere", away) == "unclear", label
    assert places.judge("Paris, TX, US, 75000 Paris, FR", 2988507) == "near"
    assert places.judge("100 Mile House", 5881639, 0) == "near"


def test_a_country_before_a_dash_qualifies_the_town():
    """Read the leading country as part of this office, including for namesakes."""
    for label, near, away in (
        ("DE - Berlin", 2950159, 2867714),
        ("Germany – Berlin", 2950159, 2867714),
        ("France — Paris", 2988507, 4717560),
        ("GB - London", 2643743, 5128581),
    ):
        assert places.judge(label, near) == "near", label
        assert places.judge(label, away) == "away", label
        assert places.judge(f"Munich, DE / {label}", near) == "near", label
    assert places.judge("Germany - Berlin, US", 2950159) == "unclear"
    assert places.judge("Germany - Remote", 2867714) == "unclear"


def test_short_additions_preserve_whole_names_and_explicit_qualifiers():
    """A compact office label can name a city while longer phrases remain uncertain."""
    for label, centre in (
        ("Berlin HQ", 2950159),
        ("HQ Berlin", 2950159),
        ("Berlin - HQ", 2950159),
        ("Berlin-Süd", 2950159),
        ("Berlin-süd", 2950159),
        ("東京 営業所", 1850147),
        ("東京-南", 1850147),
    ):
        assert places.judge(label, centre) == "near", label
        assert places.judge(label, 2867714) == "unclear", label
    assert places.judge("Berlin HQ, DE", 2950159) == "near"
    assert places.judge("Berlin HQ, New Hampshire", 2950159) == "unclear"
    assert places.judge("Berlin HQ for several offices", 2867714) == "unclear"
    assert places.judge("Berlin (Texas)", 2950159) == "unclear"
    assert places.judge("Berlin-Wien", 2950159) == "unclear"
    assert places.judge("New Berlin HQ", 2950159) == "unclear"
    assert places.judge("New York", 5128581) == "near"
    assert places.judge("Saint-Étienne, FR", 2980291) == "near"


def test_unknown_additions_leave_room_for_other_offices():
    """Short names, small towns, and abbreviations can each name a second office."""
    for label, centre in (
        ("Berlin - MUC", 2867714),
        ("Paris - NYC", 5128581),
        ("London - AMS", 2759794),
        ("Paris - SF", 5391959),
        ("Berlin-Dahn", 2939370),
        ("Berlin-Vogt", 2816796),
        ("London, Ås HQ", 2725073),
        ("London, Cañada HQ", 2520397),
    ):
        assert places.judge(label, centre) in ("near", "unclear"), label
    assert places.judge("US-NYC · US", 5128581) == "near"


def test_a_dash_only_reverses_the_place_when_the_qualifier_fits():
    """A competing reading as a country cannot erase an applicable state or town."""
    for label, centre in (
        ("América - AR", 12035905),
        ("Sua - ID", 8389268),
        ("Sad - IN", 13645585),
        ("CA - Irvine", 5359777),
        ("MS - New York", 5128581),
        ("SG - Singapore", 1880252),
    ):
        assert places.judge(label, centre) == "near", label


def test_a_city_that_can_be_an_area_can_still_be_an_office():
    """The dash preserves separate offices as well as compatible qualifications."""
    for left, right, centres in (
        ("New York", "Boston", (5128581, 4930956)),
        ("New York", "BUF", (5128581, 5110629)),
        ("Washington", "Seattle", (4140963, 5809844)),
        ("New York", "Frankfurt", (5128581, 2925533)),
    ):
        for label in (f"{left} - {right}", f"{right} — {left}"):
            for centre in centres:
                assert places.judge(label, centre) == "near", (label, centre)
    assert places.judge("NEW YORK - BOSTON", 5128581) == "near"
    assert places.judge("Port - Washington", 4140963) == "near"
    assert places.judge("Port - Washington", 5132029) == "near"


def test_towns_sharing_a_region_name_survive_both_orders_and_case():
    """A town can be one of two offices even when it also names their region."""
    for first, second, centres in (
        ("Van", "Erciş", (298117, 315530)),
        ("Ica", "Pisco", (3938527, 3932145)),
        ("Oyo", "Ibadan", (2325200, 2339354)),
        ("Niš", "Boston", (787657, 4930956)),
        ("385", "Boston", (13131992, 4930956)),
    ):
        for pair in (f"{first} - {second}", f"{second} - {first}"):
            for label in (pair, pair.upper(), pair.lower()):
                for centre in centres:
                    assert places.judge(label, centre, 0) == "near", (label, centre)
    assert places.judge("VAN - ERCİŞ", 298117) == "near"


def test_a_code_does_not_add_an_unrelated_office():
    """The state abbreviation also names a town in another country."""
    for label in ("Springfield, IL", "Springfield - IL", "IL - Springfield"):
        assert places.judge(label, 4250542, 0) == "near"
        assert places.judge(label, 12718644, 0) != "near"
    for label in (
        "Frankfurt, France",
        "Frankfurt - US",
        "US - Frankfurt",
        "France - Frankfurt",
        "Frankfurt - UK",
        "Frankfurt - AT",
    ):
        assert places.judge(label, 2925533, 0) != "near"
    assert places.judge("Bonndorf", 2946447) != "near"


def test_a_country_named_like_its_own_town_can_be_an_office():
    """Singapore is an office beside London, and a country that is no town is not."""
    for label, centre in (
        ("Singapore - London, UK", 2643743),
        ("Hong Kong - London", 2643743),
        ("Hong Kong - Aberdeen, Scotland", 2657832),
        ("Luxembourg - Frankfurt am Main, DE", 2925533),
        ("London - Singapore", 1880252),
    ):
        assert places.judge(label, centre, 30) == "near", label
    assert places.judge("Frankfurt - USA", 2925533, 30) != "near"
