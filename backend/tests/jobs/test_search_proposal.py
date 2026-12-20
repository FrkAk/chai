"""What a request for searches sends, and which answers become a proposal."""

import json
import time

import pytest

from chai.actors import OWNER, SYSTEM, acting_as, token_actor
from chai.career import CareerImport, EntryCreate, EntryUpdate, ProfileUpdate, outgoing
from chai.career.preferences import PreferencesUpdate, SettingsUpdate
from chai.desk import inputs
from chai.jobs import search_proposal
from chai.store.operations import restore_database
from measure_proposals import score
from preparation_fixtures import career_entry, review
from proposal_fixtures import PEOPLE, describe, search, searches


def data(workspace):
    """The JSON object at the end of the text that would be sent."""
    with workspace.db.connect() as conn:
        return json.loads(search_proposal.preview(conn)["sent"].splitlines()[-1])


@pytest.mark.parametrize("name", PEOPLE)
def test_the_text_holds_the_wish_and_the_background_without_the_person(app, name):
    """Titles and skills go, the name, the address and every employer stay."""
    person = PEOPLE[name]
    describe(app, person)
    with app.state.workspace.db.connect() as conn:
        shown = search_proposal.preview(conn)
    assert shown["blocked"] is None
    facts = data(app.state.workspace)
    assert facts["looking_for"] == person["looking_for"]
    assert facts["ruled_out"] == person["ruled_out"]
    assert facts["titles"] and facts["skills"] and facts["languages"]
    for private in (person["name"], "example.org", *(e["organization"] for e in person["entries"])):
        assert not private or private not in shown["sent"]


JOB = {
    "title": "Cook",
    "organization": "Example Kitchen",
    "skills": ["Baking"],
    "idempotency_key": "cook",
}
AGENT = token_actor("a", "helper", "agent", "interactive")


def test_volunteering_does_not_suggest_work_to_look_for(app):
    """Leave volunteer roles out of the facts used to suggest searches."""
    with acting_as(OWNER):
        job = JOB | {"metadata": {"employment_kind": "volunteer"}}
        app.state.career.import_entries(CareerImport(entries=[job]))
    sent = data(app.state.workspace)
    assert not sent["titles"] and not sent["skills"]


def test_ticked_lines_inform_searches_before_they_can_go_into_a_cv(app):
    """The same privacy filters apply to the owner's unchecked import."""
    career, workspace = app.state.career, app.state.workspace
    with workspace.db.connect() as conn:
        before = search_proposal.preview(conn)
    with acting_as(OWNER):
        job = JOB | {
            "title": "Cook at Example Kitchen (2020)",
            "skills": ["Baking", "cook@example.org"],
        }
        entry = career.import_entries(CareerImport(entries=[job]))["items"][0]
        assert data(workspace)["titles"] == ["Cook"]
        review(career, "entry", entry, "visible", False)
    with workspace.db.connect() as conn:
        after = search_proposal.preview(conn)
        facts, *_ = inputs._facts(conn, "en", [])
    assert not facts.entries and not facts.skills
    assert after["basis"] != before["basis"]
    assert after["digest"] != before["digest"]
    sent = data(workspace)
    assert sent["titles"] == ["Cook"]
    assert sent["skills"] == ["Baking"]


def test_retrying_an_import_cannot_turn_a_typed_entry_into_an_import(app):
    """The first write decides the origin, even across operations sharing a key."""
    career = app.state.career
    with acting_as(OWNER):
        entry = career.create_entry(EntryCreate(**JOB))
        assert career.import_entries(CareerImport(entries=[JOB]))["items"] == [entry]
    sent = data(app.state.workspace)
    assert not sent["titles"] and not sent["skills"]


@pytest.mark.parametrize("actor", [AGENT, SYSTEM])
def test_an_import_by_a_program_needs_a_check(app, actor):
    """Only the owner's import counts, even when called directly."""
    career = app.state.career
    with acting_as(actor):
        entry = career.import_entries(CareerImport(entries=[JOB]))["items"][0]
    sent = data(app.state.workspace)
    assert not sent["titles"] and not sent["skills"]
    with acting_as(OWNER):
        review(career, "entry", entry, "visible", True)
    assert data(app.state.workspace)["titles"] == ["Cook"]


@pytest.mark.parametrize("actor", [OWNER, AGENT])
@pytest.mark.parametrize(
    "change",
    [
        {"kind": "course"},
        {"title": "Baker"},
        {"organization": "Example Bakery"},
        {"dates": {"kind": "single", "start": "2021"}},
        {"skills": ["Cooking"]},
        {"narrative": "Made bread."},
        {"metadata": {"location": "Munich"}},
    ],
)
def test_editing_an_import_requires_a_check_even_after_a_retry(app, actor, change):
    """An import retry must not erase the edit or renew the original permission."""
    career = app.state.career
    batch = CareerImport(entries=[JOB])
    with acting_as(OWNER):
        entry = career.import_entries(batch)["items"][0]
    with acting_as(actor):
        career.update_entry(entry["id"], EntryUpdate(expected_version=1, **change))
    with acting_as(OWNER):
        edited = career.get_entry(entry["id"])
        assert edited["version"] == 2 and edited["needs_check"]
        assert career.import_entries(batch)["items"] == [edited]
        sent = data(app.state.workspace)
        assert not sent["titles"] and not sent["skills"]
        review(career, "entry", edited, "visible", True)
    assert data(app.state.workspace)["titles"] == [edited["title"]]


def test_an_import_can_be_shown_again_but_a_withdrawn_check_stays_out(app):
    """Position and language do not change the words the person selected."""
    career = app.state.career
    batch = CareerImport(entries=[JOB])
    with acting_as(OWNER):
        entry = career.import_entries(batch)["items"][0]
        assert career.import_entries(batch)["items"] == [entry]
        assert len(career.db.all("SELECT id FROM events WHERE kind='career_created'")) == 1
    with acting_as(AGENT):
        entry = career.update_entry(entry["id"], EntryUpdate(expected_version=1, position=4))
    with acting_as(OWNER):
        for visibility, checked, included in [
            ("hidden", False, False),
            ("ask", False, False),
            ("visible", False, True),
            ("visible", True, True),
            ("visible", False, False),
        ]:
            key = review(career, "entry", entry, visibility, checked)
            entry = career.get_entry(key)
            sent = data(app.state.workspace)
            assert sent["titles"] == (["Cook"] if included else [])
            assert sent["skills"] == (["Baking"] if included else [])


def test_restoring_an_older_import_does_not_grant_permission(app, tmp_path):
    """Earlier creation events do not say whether the person imported the entry."""
    career, workspace = app.state.career, app.state.workspace
    with acting_as(OWNER):
        career.import_entries(CareerImport(entries=[JOB]))
        career_entry(career, "Baker")
    with workspace.db.transaction() as conn:
        conn.execute(
            "UPDATE events SET payload=json_remove(payload,'$.imported') WHERE kind='career_created'"
        )
    backup = tmp_path / "earlier.sqlite"
    workspace.db.backup(backup)
    restore_database(workspace, backup)
    assert data(workspace)["titles"] == ["Baker"]


def test_private_entries_and_system_drafts_stay_out(app):
    """System drafts, hidden entries and those to ask about first stay, also their skills."""
    career = app.state.career
    describe(app, PEOPLE["electrician"])
    career_entry(career, "Draft title", verified=False, skills=["Draft skill"])
    career_entry(career, "Hidden title", visibility="hidden", skills=["Hidden skill"])
    career_entry(career, "Asked title", visibility="ask", skills=["Asked skill"])
    career_entry(career, "Side project", kind="project", skills=["Welding"])
    career_entry(career, "Driving licence B", kind="skill")
    facts = data(app.state.workspace)
    assert facts == {
        "looking_for": PEOPLE["electrician"]["looking_for"],
        "ruled_out": ["Bundesweite Montage"],
        "languages": ["German"],
        "titles": ["Elektroniker für Energie- und Gebäudetechnik", "Elektroniker"],
        "skills": ["Schaltschrankbau", "Smart Home", "Welding", "Driving licence B"],
    }


@pytest.mark.parametrize(
    ("title", "sent"),
    [
        ("Nurse at Example Clinic (2019-2022)", "Nurse"),
        ("Example Clinic GmbH: Nurse", "Nurse"),
        ("Nurse – Example Clinic, 2019 – heute", "Nurse"),
        ("Night nurse bei Example Clinic GmbH", "Night nurse"),
        ("Nurse at Example Clinic Kassel as team lead", "Nurse Kassel as team lead"),
        ("Nurse (nights, Example Clinic)", "Nurse (nights)"),
        ("Nurse [Example Clinic GmbH, 2019]", "Nurse"),
        ("Nurse | Example Clinic | 03/2019 - 05/2022", "Nurse"),
        ("Nurse@Example Clinic", "Nurse"),
        ("Nurse, Example Clinic in Kassel", "Nurse in Kassel"),
        ("Infirmière chez Example Clinic", "Infirmière"),
        ("Erzieher(-in) bei Example Clinic", "Erzieher(-in)"),
        ("Kaufmann (-frau)", "Kaufmann (-frau)"),
        ("ExampleClinical nurse", "ExampleClinical nurse"),
        ("Example Clinic nurse", "Example Clinic nurse"),
    ],
)
def test_a_title_loses_the_employer_and_the_years(app, title, sent):
    """The employer goes with the word or mark that ties it to the title."""
    career_entry(app.state.career, title, organization="Example Clinic GmbH")
    assert data(app.state.workspace)["titles"] == [sent]


@pytest.mark.parametrize(
    "form",
    [
        "gGmbH", "UG", "UG (haftungsbeschränkt)", "GmbH & Co. KGaA", "e. V.", "LLC", "Corp.",
        "Pty Ltd", "S.p.A.", "S.à r.l.", "Sp. z o.o.", "s.r.o.", "S.A. de C.V.", "A.Ş.",
    ],
)  # fmt: skip
def test_an_employer_is_found_with_and_without_its_legal_form(form):
    """The entry has one of the two and the title the other."""
    for entry, title in (
        ("Studio 2000 " + form, "Studio 2000"),
        ("Studio 2000", "Studio 2000 " + form),
    ):
        employers = outgoing.tied_employers([entry])
        assert outgoing.title_without(f"Cook at {title}", employers, []) == "Cook"


@pytest.mark.parametrize(
    ("employer", "title"),
    [
        ("Systems AG", "Systems Engineer"),
        ("QXA", "QXA Consultant"),
        ("QXA SE", "QXA-Consultant"),
        ("Engineering GmbH", "Head of Engineering"),
        ("Data AG", "Data Scientist"),
        ("Data AG", "Lead, Data Science"),
        ("May", "Teacher in May"),
    ],
)
def test_an_employer_named_like_the_work_leaves_the_title_whole(employer, title):
    """Only an employer that is tied to a title is one, in the titles of every entry."""
    employers = outgoing.tied_employers([employer])
    assert outgoing.title_without(title, employers, []) == title


def test_a_name_full_of_legal_forms_takes_no_time():
    """The company of an ad is text from outside. Read in every way, this one took minutes."""
    name = "Studio" + " S A" * 32 + " x"
    started = time.perf_counter()
    assert outgoing.without_legal_form(name) == name
    employers = outgoing.tied_employers(["Studio"])
    outgoing.title_without(f"Cook at {name}", employers, [])
    assert time.perf_counter() - started < 5


@pytest.mark.parametrize(
    "forms", ["SA SAS", "S.A. S.A.S.", "GmbH & Co. KG", "Co., Ltd.", "S.p.A., e. V."]
)
def test_several_legal_forms_are_left_out_together(forms):
    assert outgoing.without_legal_form(f"Studio {forms}") == "Studio"


@pytest.mark.parametrize("address", ["joerg@example.org", "joerg (at) example dot org"])
def test_contact_details_in_a_wish_are_left_out(app, address):
    """The rest of the line is sent as the person wrote it."""
    profile = {
        "name": "Jörg Müller",
        "links": [{"label": "Page", "url": "https://joerg.example.com/"}],
    }
    app.state.career.update_profile(ProfileUpdate(expected_version=1, **profile))
    line = f"Kiel, mail Jo\u0308rg Mu\u0308ller {address} or joerg.example.com, 60.000-70.000 EUR"
    app.state.preferences.update_preferences(
        "looking_for", PreferencesUpdate(expected_version=0, items=[{"text": line}])
    )
    career_entry(app.state.career, "Nurse bei Klinik Mu\u0308ller", organization="Klinik Müller")
    facts = data(app.state.workspace)
    assert facts["looking_for"] == ["Kiel, mail or , 60.000-70.000 EUR"]
    assert facts["titles"] == ["Nurse"]


@pytest.mark.parametrize(
    "contact",
    [
        "example.org/in/joerg-mueller", "example.com/annam", "anna.mueller.example.test", "annamueller.example.org",
        "www.example.com", "a.b@example.org", "0431 5550 1234", "555-123-4567", "(555) 123-4567",
        "600 123 456", "+(49)170 1234567", "+49 (0)170 1234567", "0170\u20111234\u2011567",
        "0049 170 1234567", "01.42.68.53.00", "Example.com/AnnaM", "annam.example.net", "t.example.org/annam",
        "600.123.456", "612.345.678", "0170 1234567-max@example.org", "x.example.com/annam",
        "example.com/@annam", "www.example.net/profile/Anna", "example.test/annam",
    ],
)  # fmt: skip
def test_links_and_numbers_are_found_by_their_shape(contact):
    """With and without https, and in the ways people write a phone number."""
    assert outgoing.without(f"call {contact}, please", []) == "call , please"


@pytest.mark.parametrize(
    "line",
    [
        "60.000-70.000 EUR", "60 000 - 70 000 €", "100 000 - 120 000 €", "50.000 + 100.000 Bonus",
        "ab 01.09.2027 40 Stunden", "01.09.2027 - 31.12.2027", "2027-09-01", "2019-2022",
        "09/2019 - 12/2022", "06.00-14.00 Uhr", "34117 Kassel", "Node.js, ASP.NET, Vue.js/React",
        "Socket.io, C++/.NET", "kein Farn.Werk", "Booking.com integration", "z.B. Pflege.Es geht", "inkl.abends/nachts",
        "DIN VDE 0701-0702", "VDE 0105-100, VDE 0100-600", "DIN EN 60204-1", "ISO 27001:2022",
        "DIN VDE 0100-410:2018-10", "DIN VDE 0100-600:2017-06", "DIN VDE 0701-0702:2008-06",
        "VDE 0100-7-712", "VDE 0105-100 - 3 Jahre", "ISO 9001 2015",
        "DIN VDE 0100-410 (2018)", "VDE 0105-100 (2015)",
        "Budget 250.000.000 EUR", "250 000 000 €", "250.500.000 €", "ab 01.-15.09.2027", "01.09. - 15.09.2027",
        "VDE 0105-100", "DIN VDE 0701-0702 und 2 mehr", "linux.com/fedora", "VB.net/C#", "draw.io/Visio Zeichner", "monday.com/Jira admin",
    ],
)  # fmt: skip
def test_pay_dates_and_products_are_no_contact(line):
    """What decides about jobs stays in the line."""
    assert not outgoing.has_contact(line)
    assert outgoing.without(line, []) == line


def test_a_number_right_after_its_label_is_found():
    """People leave the space out after "Tel."."""
    assert outgoing.without("Tel.0170 1234567 bitte", []) == "Tel. bitte"
    assert outgoing.without("EN 0170 1234567", []) == "EN"
    assert outgoing.without("EN 600 123 456", []) == "EN"


@pytest.mark.parametrize(
    ("line", "kept"),
    [
        ("EN 01701234567", "EN"),
        ("DE/EN 0170-1234567", "DE/EN"),
        ("DIN 0170.1234567", "DIN"),
        ("ISO 0170/1234567", "ISO"),
        ("IEC 0170-123-4567", "IEC"),
        ("VDE 600.123.456", "VDE"),
        ("EN01701234567", "EN"),
        ("EN 0170 - 1234567", "EN"),
        ("EN 0170 - 12 34 567", "EN"),
        ("VDE 0100-410/0100-600", "VDE"),
        ("VDE 0105-100 - 230 V", "VDE V"),
    ],
)
def test_a_phone_number_after_a_standard_label_is_private(line, kept):
    """Keep the label when the digits after it could be a phone number."""
    assert outgoing.has_contact(line)
    assert outgoing.without(line, []) == kept


def test_parentheses_only_protect_a_year_after_a_standard():
    """A four-digit phone extension in parentheses is still private."""
    line = "EN 0170-123 (4567)"
    assert outgoing.has_contact(line)
    assert not any(char.isdigit() for char in outgoing.without(line, []))


def test_long_texts_take_no_time():
    """A small model can repeat itself for thousands of characters."""
    long = [
        search("ja" * 30_000),
        search("nurse", because="ja" * 30_000),
        search("nurse", place="Germany, " * 1_800),
    ]
    started = time.perf_counter()
    found, problems = search_proposal.check(searches(*GOOD, *long))
    for line in (
        "ja" * 30_000,
        "a." * 30_000,
        "0 " * 30_000,
        "- " * 30_000,
        "VDE 0100-7-712 " * 4000,
    ):
        outgoing.without(line, [])
    assert time.perf_counter() - started < 1
    assert problems == ["query", "place"]
    assert found[3]["because"] == ""


def test_languages_are_named(app):
    """The person reads this text too, so it holds no codes."""
    app.state.preferences.update_settings(
        SettingsUpdate(expected_version=0, spoken_languages=["en", "pl"])
    )
    assert data(app.state.workspace)["languages"] == ["English", "Polish"]


def test_without_a_wish_nothing_can_be_asked(app):
    """A CV alone does not say what the person wants next."""
    career_entry(app.state.career, "Nurse")
    with app.state.workspace.db.connect() as conn:
        assert search_proposal.preview(conn)["blocked"] == "search_not_described"


def test_a_good_answer_becomes_searches():
    """The country stays separate from the place."""
    answer = searches(
        search(" Case  Manager Pflege "),
        search("C++ / .NET developer", place="Frankfurt am Main"),
        search("AI engineer", place="", remote=True),
        search("AI engineer", place="", country="usa"),
        search("Buchhalter", place="Vienna", country="austria"),
    )
    kept, problems = search_proposal.check(answer)
    assert problems == []
    assert [(item["query"], item["place"], item["remote"]) for item in kept] == [
        ("Case  Manager Pflege", "Kassel", False),
        ("C++ / .NET developer", "Frankfurt am Main", False),
        ("AI engineer", "", True),
        ("AI engineer", "", False),
        ("Buchhalter", "Vienna", False),
    ]
    assert len({item["id"] for item in kept}) == 5


FAULTS = {
    "long-words": (search("nurse " * 14), "query"),
    "no-words": (search(" "), "query"),
    "quotes": (search('"case manager"'), "query"),
    "field": (search("title:nurse"), "query"),
    "brackets": (search("Pflegefachkraft (m/w/d)"), "query"),
    "or": (search("nurse OR carer"), "operator"),
    "minus": (search("nurse -night"), "operator"),
    "link": (search("nurse www.example.org"), "contact"),
    "phone": (search("nurse 0431 5550 12"), "contact"),
    "hidden-text": (search("nurse\u200b"), "characters"),
    "contact-place": (search("nurse", place="contact@example.org"), "contact"),
    "hidden-place": (search("nurse", place="Kassel\u200b"), "characters"),
    "long-place": (search("nurse", place="x" * 101), "place"),
}
GOOD = [search("Pflegefachkraft"), search("Pflegeberater"), search("Case Manager")]


@pytest.mark.parametrize("fault", FAULTS)
def test_a_bad_search_costs_only_itself(fault):
    """A single usable search still reaches the person."""
    bad, code = FAULTS[fault]
    kept, problems = search_proposal.check(searches(GOOD[0], bad))
    assert [item["query"] for item in kept] == [GOOD[0]["query"]]
    assert problems == [code]


def test_only_exact_repeats_drop_out():
    """Keep the words, order and places even when the answer goes past five."""
    items = [
        search("Nurse", place=place)
        for place in (
            "Kassel or Göttingen",
            "Kassel/Göttingen",
            "Kassel",
            "Kassel, Germany",
            "Kassel and surroundings",
            "Remote",
        )
    ]
    items.append(search("nurse"))
    kept, problems = search_proposal.check(searches(*items, items[0]))
    assert problems == ["double"]
    assert [{k: row[k] for k in items[0]} for row in kept] == items


def test_searches_with_the_same_title_and_place_are_kept_once():
    """Trim the fields and keep the first reason for each search."""
    first = search("Farrier", place="Graz", country="austria")
    whole = search("Farrier", place="", country="austria")
    kept, problems = search_proposal.check(
        searches(
            first | {"query": " Farrier ", "place": " Graz "},
            first | {"because": "another reason"},
            first,
            whole,
            whole | {"place": "Austria"},
        )
    )
    assert problems == ["double", "double", "double"]
    assert [{key: row[key] for key in first} for row in kept] == [first, whole]


@pytest.mark.parametrize(
    ("because", "kept"),
    [
        ("weil du 60.000-70.000 EUR möchtest", True),
        ("weil du ab 01.09.2027 suchst", True),
        ("because you nursed 2019-2022", True),
        ("Call 0431 5550 12", False),
        ("Ask lea@example.org", False),
        ("because " * 21, False),
        ("", False),
    ],
)
def test_a_bad_reason_costs_only_itself(because, kept):
    """The words of the search are still good, so the person gets it without a reason."""
    found, problems = search_proposal.check(searches(*GOOD, search("nurse", because=because)))
    assert (found[3]["because"], problems) == (because if kept else "", [])


@pytest.mark.parametrize(
    "answer",
    [
        {},
        searches(*GOOD) | {"note": "more"},
        searches(*GOOD, search("nurse", country="atlantis")),
        searches(*GOOD, {"query": "nurse"}),
    ],
    ids=["empty", "extra-field", "unknown-country", "missing-field"],
)
def test_an_answer_of_another_shape_is_refused(answer):
    """A search needs all its fields and a known country."""
    with pytest.raises(ValueError):
        search_proposal.check(answer)


def test_the_measurement_tells_a_good_proposal_from_a_narrow_one():
    """The set asks for broad words first, other names, a language they speak and remote."""
    person = PEOPLE["technical-illustrator"]
    good = [
        search("Technical illustrator", place="Bremen"),
        search("Technical artist", place="Bremen"),
        search("Technical illustrator", place="Germany", remote=True),
    ]
    assert set(score(person, good).values()) == {True}
    narrow = [search("Medizinischer Zeichner", place="Bremen")]
    assert score(person, narrow) == {
        "broad_first": False,
        "other_name": False,
        "nothing_ruled_out": False,
        "country": True,
        "remote": False,
        "city_on_site": True,
    }
    no_office = [search("Technical illustrator", place="Bremen", remote=True)]
    assert not score(person, no_office)["city_on_site"]


def test_contacts_beside_dates_courses_and_places():
    """A number in the next column or a sentence after an email stays intact."""
    for line, kept in (
        ("34117 0170 555 0189", "34117"),
        ("Course 01234567, ISO 9001, 24/7", "Course 01234567, ISO 9001, 24/7"),
        ("S a r a @ e x a m p l e . o r g", ""),
        ("Mail sara@example.org. Trained eight people.", "Mail . Trained eight people."),
    ):
        assert outgoing.without(line, []) == kept


def test_the_prompt_omits_contact_details_in_tags_and_both_preferences(app):
    """Search instructions and data are checked together, including unfamiliar contact details."""
    career = app.state.career
    career.update_profile(ProfileUpdate(expected_version=1, name="Inga Koch"))
    for section, line in (
        ("looking_for", "Nights, mail inga dot koch at example dot org"),
        ("ruled_out", "Berlin 0170 555 0189"),
    ):
        app.state.preferences.update_preferences(
            section, PreferencesUpdate(expected_version=0, items=[{"text": line}])
        )
    career_entry(career, "Nurse Inga Koch", skills=["First aid example.net/inga"])
    with app.state.workspace.db.connect() as conn:
        sent = search_proposal.preview(conn)["sent"]
    assert all(fact in sent for fact in ("Nights", "Berlin", "Nurse", "First aid"))
    assert not any(word in sent.lower() for word in ("inga", "koch", "0189", "example.net"))


def test_a_contact_column_does_not_eat_the_next_job():
    """A date, shift or postcode can stand beside a phone number in a PDF."""
    for next_column in ("10115 Berlin", "24/7", "2021-10-01 - 2023-04-30", "01.02.2020"):
        assert outgoing.without("0170 555 0198 " + next_column, []) == next_column
    assert outgoing.without("2019 - 2021 0170 555 2019", []) == "2019 - 2021"


@pytest.mark.parametrize(
    "name,line,kept,organization",
    [
        ("Jürgen Groß-Müller", "JÜRGEN GROSS-MÜLLER", "", False),
        ("Jürgen Groß-Müller", "Juergen Gross-Mueller", "", False),
        ("Jürgen Groß-Müller", "Groß Müller", "", False),
        ("Jürgen Groß-Müller", "Herr Müller in der Müllerei", "Herr in der Müllerei", False),
        ("José García", "Jose Garcia", "", False),
        ("Anna-Lena Weiß", "ANNA-LENA WEISS", "", False),
        ("Anna-Lena Weiß", "Anna Lena Weiss", "", False),
        ("Lena Voss", "CV_Lena_Voss.pdf", "CV_ .pdf", False),
        ("Ayşe Yıldız", "AYŞE YILDIZ", "", False),
        ("Işıl Kılıç", "IŞIL KILIÇ", "", False),
        ("Paweł Łukasik", "Pawel Lukasik", "", False),
        ("Søren Kjær", "Soeren Kjaer", "", False),
        ("Đorđe Šćepanović", "Dorde Scepanovic", "", False),
        ("Joerg Mueller", "Jörg Müller", "", False),
        ("Michael Sauer", "M I C H A E L  S A U E R", "", False),
        ("Jürgen Müller", "J U E R G E N  M U E L L E R", "", False),
        ("Tim Bauer", "T I M  B A U E R", "", False),
        ("Tim Bauer", "Bauern", None, False),
        ("Noé García", "no night shifts", None, False),
        ("Noé García", "Noe Garcia", "", False),
        ("John Doe", "I do not", None, False),
        ("John Doe", "Doe", "", False),
        ("Bauer Müller", "Müllerei, Bauerhof, neue Bauten", None, False),
        ("Anna von Berg", "Pflege von 30 Patienten", None, False),
        ("Anna von Berg", "Anna von Berg", "", False),
        *[(f"Anna {part} Berg", f"Team {part} Schule", None, False) for part in (
            "von", "van", "der", "de", "zu", "Dr", "Prof", "M.A.", "geb.",
        )],
        ("Jan Groß", "Jan 2019 - Mrz 2020", None, False),
        ("Mai Tran", "Mai 2019 - heute", None, False),
        ("April May", "April 2019 - May 2021", None, False),
        ("Tim Berg", "L. Berg GmbH", None, True),
        ("Tim Berg", "T. Berg", "", True),
        ("", "Tel. 5550199 2019-2024", "Tel. 2019-2024", False),
        ("", "Phone 5550199 04109 Leipzig", "Phone 04109 Leipzig", False),
        ("", "Mobil 151 23456789", "Mobil", False),
        *[("", label + " 5550199", label, False) for label in (
            "Tel.", "Telefonnummer:", "Mobilnummer", "Telephone:", "Fax", "☎", "Mob.:",
        )],
        *[("", line, "", False) for line in (
            "+49 · 341 · 5550199", "+49•341•5550199", "0341 | 5550199",
            "LinkedIn: fixturevoss", "GitHub @fixturevoss", "/in/fixturevoss", "fixture-fern-42",
            "GitLab fixturefern123", "Xing fixture_fern", "GitHub fixturevoss77", "GitHub @fixture-voss",
            "GitHub fixture_voss", "GitHub: fixture-voss",
            "voss at example punkt org", "voss (at) example.org", "voss[at]example.org",
            "tom.berg@exam-\nple.example.org", "juergen.gross-mueller@\nexample.org",
            "tom @ example dot org", "tom @ example . org", "t o m @ example.org",
        )],
        *[("", line, None, False) for line in (
            "Software Engineer at Farn.Werk", "Manager at Farn.Werk", "uptime at 99.9 percent",
            "Graduated at 1.3", "Nurse at St.Farn", "Engineer @ Farn.Werk",
            "GitHub Actions", "GitLab CI", "GitHub Copilot", "LinkedIn Ads",
            "Used XING 2015 - 2018", "Used GitHub 2019-2022", "GitLab CI-Pipelines",
            "LinkedIn Social-Media-Marketing", "GitHub fern-fox", "LinkedIn fern.fox",
            "Git, GitHub and Jira", "Managed our LinkedIn page", "GitHub: CI pipelines",
            "QF-Mobile 2019 - 2022", "QF-Mobile 03/2019 - 05/2021",
            "Farnweg Mobil 01.2018 - 12.2020", "04109 Leipzig", "ISO 9001", "24/7",
            "Course 01234567",
        )],
        *[("", domain, None, True) for domain in (
            "Campus.example.org", "School24.example.test", "Example.com", "fern.example.org", "Farn24.example.org", "Example.net",
        )],
        *[("", "https://" + domain, "", True) for domain in (
            "Campus.example.org", "School24.example.test", "Example.com",
        )],
    ],
)  # fmt: skip
def test_contacts_and_the_words_that_resemble_them(name, line, kept, organization):
    """None keeps the whole line. Otherwise compare every word that survives."""
    private = [("name", name), ("link", "example.net/in/fixture-fern-42")]
    result = outgoing.without(line, private, organization=organization)
    assert result == (line if kept is None else kept)


OWN = [
    ("name", "Ada Fern"),
    ("email", "af@fern.example.test"),
    ("email", "code.fern@users.noreply.example.com"),
    ("link", "pixel.example.net/about"),
    ("link", "HTTPS://github.com/fixture-lichtung-42"),
    ("link", "de.linkedin.com/in/fixture-lichtung-42"),
    ("link", "blog.example.test"),
]


@pytest.mark.parametrize(
    ("line", "kept"),
    [
        # A company can be called like a domain.
        ("No jobs at Example.org", None),
        ("Not Example.org, Example.com or jobs.example.org.", None),
        ("No C++ at Example.org", None),
        ("Until 2024 at Example.org", None),
        ("Robots etc. at Example.org", None),
        ("Use github.com, linkedin.com or not-pixel.example.net", None),
        ("I want a role in 3D at Example.org only", None),
        ("Prefer Node.js at Example.com", None),
        ("Vue.js/React, ASP.NET/C#, up to 60.000/year, B.Sc. or M.Sc.", None),
        ("no jobs that ask for an M.Sc/PhD", None),
        ("no jobs that ask for a B.Eng/M.Eng", None),
        ("no jobs that ask for a B.A./M.A.", None),
        ("Why not Example.org? Or Example.com: 3 days", None),
        ("Somebody else, tom.berg at example.org", None),
        # The hosts of the person's own links and email, with what stands before them.
        ("see fern.example.test", "see"),
        ("see Mail.Fern.example.test, please", "see , please"),
        ("see ...pixel.example.net.", "see ... ."),
        ("see x.pixel.example.net or blog.example.test", "see or"),
        # Their own address in words.
        ("write to af at fern.example.test", "write to"),
        ("write to AF at Fern.example.test now", "write to now"),
        ("write to code.fern at users.noreply.example.com", "write to"),
        # Any address with its @, with or without blanks.
        ("write to tom@example.org or github.com/fixture-lichtung-42", "write to or"),
        ("Kontakt über old.fern @ example.org", "Kontakt über"),
        ("Kontakt über old.fern @Example.ORG, bitte", "Kontakt über , bitte"),
        ("write to tom (at) fern.example.org", "write to"),
        # Profile keeps this one: there it is a job.
        ("Engineer @ Farn.Werk", ""),
        # What follows the name of a site directly.
        ("mein Kalender studio.example.org?user=cloudfox", "mein Kalender"),
        ("see art.example.test/cv, please", "see , please"),
        ("see x.example.com/name", "see"),
        ("see X.EXAMPLE.COM/name", "see"),
        ("see T.EXAMPLE.ORG/name", "see"),
        ("see J.Smith.example.test/cv", "see"),
        ("see example.org:8080 or example.org#team or example.org:80/a?b=c", "see or or"),
        ("see https://example.org or WWW.fern.example.org", "see or"),
        ("call 0341-5550199.no nights", "call .no nights"),
    ],
)
def test_a_company_called_like_a_domain_stays_and_an_address_goes(line, kept):
    assert outgoing.without(line, OWN, wishes=True) == (line if kept is None else kept)


def test_a_shared_host_stays_but_the_owners_email_in_words_goes():
    """GitHub names cannot contain a dot, so this address cannot belong to a user."""
    host = "users.noreply.github.com"
    private = [("email", f"code.fern@{host}")]
    assert outgoing.without(host, private, wishes=True) == host
    assert outgoing.without(f"write to code.fern at {host}", private, wishes=True) == "write to"


def test_an_employer_and_a_person_can_share_a_field():
    """Keep the school but remove contact information standing beside its name."""
    for school, owner, extra in [
        ("Müller Schule", "Jürgen Groß-Müller", "Groß Müller; Herr Müller"),
        ("North School", "Anna-Lena Weiß", "Anna Weiss; Frau Weiß"),
        ("Voss GmbH", "Lena Voss", "Voss, Lena; L. Voss"),
        ("Fern.example.org", "Lena Voss", "lvoss@example,org; lvoss.example.org"),
    ]:
        private = [("name", owner)]
        assert outgoing.without(school, private, organization=True) == school
        line = f"{school} | {extra} | 0341 5550199"
        assert outgoing.without(line, private, organization=True) == f"{school} | ; |"


@pytest.mark.parametrize("title", ["Nurse at Example Clinic", "Pflegekraft bei Beispielklinik"])
def test_work_without_a_listed_employer_waits_for_a_check(app, title):
    """An unknown employer can remain in the title. Leave the whole draft out."""
    career = app.state.career
    with acting_as(OWNER):
        batch = CareerImport(entries=[{"title": title, "skills": ["Care"]}])
        entry = career.import_entries(batch)["items"][0]
        sent = data(app.state.workspace)
        assert not sent["titles"] and not sent["skills"]
        review(career, "entry", entry, "visible", True)
    assert data(app.state.workspace)["titles"] == [title]
