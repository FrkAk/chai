"""The same private words and work history through every request."""

import re
from dataclasses import replace

import pytest

from chai.assistant.cv_contacts import CVSource, approved, prepare
from chai.assistant.cv_run import CVRead
from chai.career import ProfileUpdate
from chai.career.cv_read import numbered
from chai.career.outgoing import ad_text, private_words
from chai.cli.match_prompt import build
from chai.desk import chat, chat_run, second_look
from chai.desk.inputs import preview
from chai.errors import DomainError
from chai.jobs import search_proposal
from chai.web.responses import MatchingInput
from chat_fixtures import CASES, talk
from jobs.test_matching_queue import add, clock, runner, take, ws  # noqa: F401
from preparation_fixtures import career_entry, highlight


def requests(app, ws, runner, name, line):  # noqa: F811
    """Put the same words in preferences, CV facts, the wish and the old CV."""
    career = app.state.career
    career.update_profile(
        ProfileUpdate(
            expected_version=1,
            name=name,
            location="Kieselweg 8, 80331 München",
            links=[
                {"label": "Profile", "url": "https://example.net/in/fixture-fern-42"},
                {"label": "Project", "url": "https://github.com/fixture-fern-42/fixture-dockloop"},
            ],
        )
    )
    text = "Ward shifts " + line
    ws.preferences.update_preferences(
        "looking_for",
        {
            "expected_version": 1,
            "items": [{"text": text}, {"text": "fern@example.org"}],
        },
    )
    entry = career_entry(
        career,
        "Ward nurse",
        organization="Farn School | " + line,
        dates={"kind": "single", "start": "2021"},
    )
    highlight(career, entry, text)
    application = ws.create_application({"job_id": add(ws, "Nurse"), "required_documents": ["cv"]})
    add(ws, "Ward lead")
    task = MatchingInput.model_validate(take(ws, runner))
    assert len(task.looking_for) == 1
    with ws.db.transaction() as conn:
        searches = search_proposal.preview(conn)["sent"]
        selection = preview(conn, application["id"], "en", [], text)[0]["sent"]
    assert "Farn School" in selection
    share, _, _ = prepare(ws, CVSource(text=text))
    return (
        searches,
        selection,
        build(task),
        numbered(share.sent, prepared=True),
    )


@pytest.mark.parametrize(
    "name,line,hidden",
    [
        ("Lena Voss", "Kieselweg 8, 80331 München", ("kieselweg", "80331")),
        (
            "Jürgen Groß-Müller",
            "JÜRGEN GROSS-MÜLLER, Juergen Gross-Mueller, Groß Müller, Herr Müller",
            ("jürgen", "juergen", "gross", "mueller", "müller", "groß"),
        ),
        ("José García", "Jose Garcia", ("jose", "garcia")),
        ("Anna-Lena Weiß", "ANNA-LENA WEISS, Anna Lena Weiss", ("anna", "lena", "weiss")),
        ("Lena Voss", "CV_Lena_Voss.pdf", ("lena", "voss")),
        (
            "Lena Voss",
            "Voss, Lena; L. Voss; LinkedIn: fixturevoss; Tel. 5550199; tom@example,org",
            ("lena", "voss", "fixturevoss", "5550199", "tom@example"),
        ),
        (
            "Ivy Lake",
            "Tel. 5550199, Mobil 151 23456789, +49 · 341 · 5550199, +49•341•5550199, 0341 | 5550199",
            ("5550199", "23456789", "0341", "341 ·"),
        ),
        (
            "Ivy Lake",
            "LinkedIn: fixturevoss, GitHub @fixturevoss, /in/fixturevoss, fixture-fern-42",
            ("fixturevoss", "fixture-fern-42"),
        ),
        (
            "Ivy Lake",
            "fern at example punkt org, forest [at] example.org, valley (at) example.org",
            ("fern", "forest", "valley", "example.org"),
        ),
        ("Ayşe Yıldız", "AYŞE YILDIZ", ("ayşe", "yildiz")),
        ("Işıl Kılıç", "IŞIL KILIÇ", ("işil", "kiliç")),
        ("Paweł Łukasik", "Pawel Lukasik", ("pawel", "lukasik")),
        ("Søren Kjær", "Soeren Kjaer", ("soeren", "kjaer")),
        ("Joerg Mueller", "Jörg Müller", ("jörg", "müller")),
        ("Michael Sauer", "M I C H A E L  S A U E R", ("m i c h", "s a u e r")),
        ("Jürgen Müller", "J U E R G E N  M U E L L E R", ("j u e r", "m u e l")),
        ("Tim Bauer", "T I M  B A U E R", ("t i m", "b a u e r")),
        ("Noé García", "no night shifts", ()),
        ("John Doe", "I do not", ()),
        ("Tim Bauer", "Bauern", ()),
        (
            "Ivy Lake",
            "GitHub fixturevoss77, GitHub @fixture-voss, GitHub fixture_voss, GitHub: fixture-voss",
            ("fixturevoss77", "fixture-voss", "fixture_voss"),
        ),
        ("Ivy Lake", "Telefonnummer: 5550199, Mobilnummer 5550199, Fax 5550199", ("5550199",)),
        ("Ivy Lake", "Telephone: 5550199, ☎ 5550199, Mob.: 5550199", ("5550199",)),
        ("Jan Groß", "Jan 2019 - Mrz 2020", ()),
        ("Mai Tran", "Mai 2019 - heute", ()),
        ("April May", "April 2019 - May 2021", ()),
        ("Anna von Berg", "Pflege von 30 Patienten", ()),
        ("Bauer Müller", "Müllerei, Bauerhof, neue Bauten", ()),
        *[("Jürgen Groß-Müller", line, ()) for line in (
            "Software Engineer at Farn.Werk", "uptime at 99.9 percent", "Graduated at 1.3",
            "Nurse at St.Farn", "04109 Leipzig", "24/7", "ISO 9001",
            "09/98 - 06/02", "Course 01234567", "GitHub Actions", "GitLab CI", "GitHub Copilot",
            "LinkedIn Ads", "Git, GitHub and Jira", "Managed our LinkedIn page", "GitHub: CI pipelines",
            "Used XING 2015 - 2018", "Used GitHub 2019-2022", "GitLab CI-Pipelines",
            "LinkedIn Social-Media-Marketing",
            "QF-Mobile 2019 - 2022", "QF-Mobile 03/2019 - 05/2021", "Farnweg Mobil 01.2018 - 12.2020",
        )],
    ],
)  # fmt: skip
def test_contacts_and_evidence_in_every_copy(app, ws, runner, name, line, hidden):  # noqa: F811
    """If there is nothing to hide, the whole line has to survive in every request."""
    for sent in requests(app, ws, runner, name, line):
        assert "Ward shifts" in sent
        if not hidden:
            assert line in sent
        for word in hidden:
            assert word not in sent.lower()


def test_a_project_name_stays_in_facts_but_the_link_does_not(app, ws, runner):  # noqa: F811
    """A project link in Profile does not make the project name a contact."""
    line = (
        "Built Fixture-Dockloop with fixture-fern-42 at "
        "https://github.com/fixture-fern-42/fixture-dockloop"
    )
    for sent in requests(app, ws, runner, "Ivy Lake", line):
        assert "Built Fixture-Dockloop" in sent
        assert "fixture-fern-42" not in sent and "github.com" not in sent


@pytest.mark.parametrize(
    "url",
    [
        "github.com/fixture-fern-42/fixture-dockloop",
        "GitLab.com/fixture-fern-42/fixture-dockloop",
    ],
)
def test_the_end_of_a_project_link_stays(url):
    """Only the link goes from an ad and a talk."""
    for sent in (ad_text, chat.as_sent):
        assert sent(f"Fixture-Dockloop {url}", [("link", url)]) == "Fixture-Dockloop"


@pytest.mark.parametrize(
    "url",
    [
        "github.com/fixture-dockloop",
        "//github.com/fixture-dockloop",
        "github.com//fixture-dockloop",
        "de.linkedin.com/IN/fixture-dockloop",
        "xing.com/profile/fixture-dockloop",
        "reddit.com/user/fixture-dockloop",
        "youtube.com/c/fixture-dockloop",
        "stackoverflow.com/users/42/fixture-dockloop",
        "github.com/orgs/fixture-dockloop",
        "linkedin.com/in /fixture-dockloop",
        "xing.com/pro file/fixture-dockloop",
        "github.com/fixture-fern-42/fixture-dockloop?tab=code",
    ],
)
def test_any_other_link_hides_its_last_part(url):
    """An account, or a spelling that could hold one."""
    assert ad_text("Work fixture-dockloop", [("link", url)]) == "Work"


def test_a_profile_address_uses_the_same_omission_as_a_withheld_line(app):
    """Keep CV evidence numbered and the old address out of extracted profile fields."""
    app.state.career.update_profile(
        ProfileUpdate(expected_version=1, name="Ivy Lake", location="Kieselweg 8, 80331 München")
    )
    share, values, _ = prepare(
        app.state.workspace, CVSource(text="Ivy Lake\nKieselweg 8\n80331 München\nWard shifts")
    )
    assert share.sent == "[name]\n[removed]\n[removed]\nWard shifts"
    assert values == {"name": "Ivy Lake"} and share.review == [1, 2, 3]


def test_employment_history_cannot_displace_the_real_phone_and_email(app):
    """The first actual contacts stay local, including a split domain with its hyphen."""
    job = "QF-Mobile 2019 - 2022\nEngineer @ Farn.Werk"
    text = f"Tom Berg\n{job}\ntom.berg@exam-\nple.example.org\nTel. 5550199 2019-2024"
    shown, values, _ = prepare(app.state.workspace, CVSource(text=text))
    assert values == {
        "name": "Tom Berg",
        "email": "tom.berg@exam-ple.example.org",
        "phone": "5550199",
    }
    assert shown.sent == f"[name]\n{job}\n[email]\n\nTel. [phone] 2019-2024"


@pytest.mark.parametrize(
    "header,name",
    [
        ("Dr. med. Lena Voss", "Lena Voss"),
        ("Prof. Dr.-Ing. Lena Voss", "Lena Voss"),
        ("LENA\nVOSS", "LENA VOSS"),
        ("lena voss", "lena voss"),
        ("O’Brien, Pat", "O'Brien, Pat"),
        ("Pflegefachfrau\nLena Voss", "Lena Voss"),
        ("Senior Software Engineer\nLena Voss", "Lena Voss"),
        ("Data Analysis\nLena Voss", "Lena Voss"),
    ],
)
def test_a_heading_and_a_wrapped_email_are_read_locally(app, header, name):
    """A title, job, or wrapped address cannot displace the name or create a new email."""
    text = header + "\nManager at Farn.Werk\nlena.voss@\nexample.org\nSenior Software Engineer"
    share, values, _ = prepare(app.state.workspace, CVSource(text=text))
    assert values == {"name": name, "email": "lena.voss@example.org"}
    assert "Manager at Farn.Werk" in share.sent
    assert "lena" not in share.sent.lower()
    assert share.sent.endswith("[email]\n\nSenior Software Engineer")
    assert text.count("\n") == share.sent.count("\n")


@pytest.mark.parametrize(
    "heading,email",
    [
        ("Leipziger Pflegeheim", ""),
        ("Beruflicher Werdegang", ""),
        ("Examinierte Krankenschwester", ""),
        ("Data Analysis", "lvoss@example.org"),
    ],
)
def test_a_heading_above_the_name_can_be_a_workplace(app, heading, email):
    """An initial and surname together also support a candidate name."""
    text = f"{heading}\nLena Voss\n{email}"
    share, values, _ = prepare(app.state.workspace, CVSource(text=text))
    assert values["name"] == "Lena Voss"
    assert share.sent.startswith(heading + "\n[name]\n")


def test_a_missing_name_requires_an_explicit_answer(app):
    """The owner can explicitly confirm a CV without a name."""
    text = "Senior Software Engineer\nHerr Fink\nBorn in spring\nMain Street\nUnit 3"
    source = CVSource(text=text)
    share, _, _ = prepare(app.state.workspace, source)
    assert share.name == "" and share.review == [1, 2, 3, 4, 5]
    body = CVRead(
        text=text,
        sent=text,
        provider="codex",
        model=None,
        effort=None,
        account=None,
        login_version=None,
        allow_once=True,
    )
    with pytest.raises(DomainError, match="Check the name"):
        approved(app.state.workspace, body)
    body.name = ""
    assert approved(app.state.workspace, body) == ({}, set())


@pytest.mark.parametrize(
    "contact",
    [
        "+49 151 234\n56789",
        "(+49) (0)151–234-56789",
        "0049 (151) 234 56 789",
        "0 (151) 234\n56789",
        "0151-234-56789",
        "M a r a\nG r o s s",
        "Mara-Groß",
        "Lea\nKlein",
        "Lea K l e i n",
        "L e a K l e i n",
        "Lea Kl-ein",
        "Lea Kl-e-in",
        "mara.gross@exa(mple).org",
        "mara.gross@exam-\nple.org",
        "Fiktiver Strasse 12",
        "80-331",
        "mara.gross@\nexample.org",
        "mara.gross @ example . org",
        "https://example.org/\nmy-profile",
        "example.org/my-\nprofile",
        "Fiktiver Strasse (12)",
        "Fiktiver\nStraße 12",
        "Fiktiver-Straße 12",
        "80331",
    ],
)
def test_known_contacts_have_the_same_range_in_all_chat_text_and_the_cv(app, contact):
    """Known contacts keep their entire range across line breaks and competing guesses."""
    career = app.state.career
    career.update_profile(ProfileUpdate(expected_version=1, name="Lea Klein"))
    career.update_profile(
        ProfileUpdate(
            expected_version=2,
            name="Mara Groß",
            location="Fiktiver Straße 12, 80331 München",
            phone="+4915123456789",
            email="mara.gross@example.org",
            links=[{"label": "Profile", "url": "https://example.org/my-profile"}],
        )
    )
    workspace = app.state.workspace
    with workspace.db.connect() as conn:
        private = private_words(conn)
    text = f"Work: {contact} Work"
    assert chat.as_sent(text, private).split() == ["Work:", "Work"]
    case = replace(
        talk(CASES["taken back"]), private=private, messages=[chat.Message("person", text)]
    )
    assert chat_run._look(case, text, "marker") == (None, "The draft contains contact details.")
    for prompt in (
        chat.question(case, "marker").text,
        second_look.question(case, "Draft.", "marker"),
    ):
        assert "Work: Work" in " ".join(prompt.split())
    share, _, _ = prepare(workspace, CVSource(text=text))
    assert share.sent.count("\n") == text.count("\n")
    assert re.sub(r"\[\w+\]|\s", "", share.sent) == "Work:Work"


def test_an_unknown_street_needs_a_house_number_and_a_count_is_not_an_address(app):
    """A detached street suffix counts. Years and unrelated quantities stay useful."""
    workspace = app.state.workspace
    for street in ("Fiktiver Straße 12", "Fiktiver Strasse 12", "Fiktiver\nStraße 12"):
        address = f"{street}, 80331 Munich"
        assert chat.as_sent(address, []) == "Munich"
        assert (
            prepare(workspace, CVSource(text=address, name=""))[0]
            .sent.replace("[removed]", "")
            .strip()
            == "Munich"
        )
    evidence = "Siemensstraße 2019, Arbeitsplatz 2019, 80331 records"
    assert chat.as_sent(evidence, []) == evidence
    assert prepare(workspace, CVSource(text=evidence, name=""))[0].sent == evidence


def test_profile_spelling_in_reverse_and_a_long_house_number(app):
    """Match the international number from its local form and earlier names after a rename."""
    app.state.career.update_profile(ProfileUpdate(expected_version=1, name="Jürgen Groß"))
    app.state.career.update_profile(
        ProfileUpdate(expected_version=2, name="Lea Klein", phone="0151 23456789")
    )
    with app.state.workspace.db.connect() as conn:
        private = private_words(conn)
    text = "J u e r g e n G r o s s\n+49 (0)151 234\n56789 Work\nFiktiver Straße 4711"
    assert chat.as_sent(text, private) == "Work"
    assert (
        chat.as_sent("Siemensstraße 2019, Arbeitsplatz 2019, 80331 records", private)
        == "Siemensstraße 2019, Arbeitsplatz 2019, 80331 records"
    )


def test_numbered_work_is_not_a_street_address(app):
    """Quantities in technical evidence survive both CV import and chat checks."""
    lines = [
        "Built 30 fps lane detection for test vehicles.",
        "Used 5000 km road data.",
        "Built a ROS 2 based lane planner.",
        "Classified 40 different street signs.",
        "Processed 300 parallel road segments.",
        "Erkannte 12 neue Fahrspuren.",
        "Analysierte 80331 Datensätze.",
        "Betreute 8 Dienste in 2 Rechenzentren.",
        "Entwickelte 5 ROS 2 Komponenten.",
        "Testete 12 km road mapping im Simulator.",
    ]
    text = "\n".join(lines)
    assert chat.as_sent(text, []) == text
    assert prepare(app.state.workspace, CVSource(text=text, name=""))[0].sent == text
    for street in (
        "Baker Street 12",
        "12 Baker street",
        "12 baker Street",
        "12 baker street, 80331",
        "baker street 12, 80331",
        "12 Willow Lane",
        "Oak Road 7a",
        "Fiktiver Straße 12",
        "Karlsplatz 2",
    ):
        assert not chat.as_sent(street, [])
    assert not chat.as_sent("12 baker street", [("address", "12 Baker Street")])
