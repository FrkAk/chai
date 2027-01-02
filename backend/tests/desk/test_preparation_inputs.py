"""The verified facts, local rendering data and posting a CV may use."""

import sys
from datetime import date
from typing import get_args

import pytest

from answers import answered
from chai.career import CareerService, ProfileUpdate
from chai.career.models import EntryKind
from chai.career.preferences import PreferencesService
from chai.common import encode
from chai.desk.chat import Talk, facts_of
from chai.desk.inputs import _facts, chat_facts, preview, remember
from chai.desk.snapshot import Facts
from chai.errors import DomainError
from corpus_fixtures import personas
from jobs.test_verdicts import LOOKING_FOR, add_job, describe, judge
from preparation_fixtures import CONTACT_MARKERS, PROFILE, career_entry as entry, highlight


@pytest.fixture
def career(workspace):
    """The career service on the same workspace as the applications."""
    return CareerService(workspace)


@pytest.fixture
def application(workspace):
    """An open application with a local posting."""
    job = workspace.ingest_job(
        {
            "title": "Station manager",
            "company": "Example Transit",
            "location": "Bonn",
            "posting": "Coordinate arrivals.",
            "metadata": {"source": "private job metadata"},
        }
    )
    return workspace.create_application({"job_id": job["id"]})


def raw_facts(conn, language, ask_ids):
    """Read candidates before filtering for dates and section."""
    facts, sources, *_ = _facts(conn, language, ask_ids)
    return {"facts": facts.model_dump(mode="json"), "sources": sources}


@pytest.mark.parametrize("kind", ["fact", "other"])
@pytest.mark.parametrize("language", ["en", "de"])
def test_a_talk_reaches_the_cv_writer_and_chat_whole(
    workspace, career, application, kind, language
):
    """Keep the title, venue, date and approved line in one numbered entry."""
    talk = entry(
        career,
        "Choosing the right tool",
        kind=kind,
        organization="Thistlebit Meetup",
        metadata={"location": "Munich"},
        dates={"kind": "single", "start": "2025-09"},
    )
    line = "Presented examples of tool selection errors."
    highlight(career, talk, line)
    highlight(career, talk, "Private speaker notes", verified=False)
    project = "Fahrplan-Prüfer" if language == "de" else "Timetable checker"
    entry(career, project, kind="project", position=1)
    with workspace.db.connect() as conn:
        shown, record = preview(conn, application["id"], language, [])
        chat = chat_facts(conn, [])
    cv = Facts.model_validate(record["facts"])
    assert shown["blocked"] is None
    for words in (
        shown["sent"],
        facts_of(Talk(record["job"], chat, [], [], [], date(2026, 12, 27))),
    ):
        assert "Choosing the right tool, Thistlebit Meetup, Munich" in words
        assert "other facts, 2025-09" in words
        assert line in words and "Private speaker notes" not in words
    assert cv.entries[0].id == talk and cv.entries[0].highlight_ids
    assert not cv.skills


@pytest.mark.parametrize("context", ["title", "venue", "place", "date", "line"])
def test_a_fact_without_shared_context_stays_a_skill(workspace, career, context):
    """Only shareable context moves a fact into the numbered entries."""
    fields = {
        "venue": {"organization": "Thistlebit Meetup"},
        "place": {"metadata": {"location": "Munich"}},
        "date": {"dates": {"kind": "single", "start": "2025-09"}},
    }
    key = entry(career, "Python", kind="fact", **fields.get(context, {}))
    highlight(career, key, "Private speaker notes", verified=False)
    highlight(career, key, "Hidden speaker notes", visibility="hidden")
    if context == "line":
        highlight(career, key, "Presented a sorting example.")
    with workspace.db.connect() as conn:
        cv, sources, *_ = _facts(conn, "en", [])
        chat = chat_facts(conn, [])
    assert sources[key] == key
    for facts in (cv, chat):
        if context == "title":
            assert [(skill.id, skill.name) for skill in facts.skills] == [(key, "Python")]
            assert not facts.entries
        else:
            assert [(item.id, item.kind) for item in facts.entries] == [(key, "other")]
            assert not facts.skills


def test_inputs_belong_to_the_application_and_see_uncommitted_changes(workspace, application):
    """Read the selected job in the caller's transaction, including closure."""
    with workspace.db.transaction() as conn:
        conn.execute("UPDATE jobs SET posting='New text' WHERE id=?", (application["job_id"],))
        conn.execute("UPDATE applications SET status='closed'")
        shown, _ = preview(conn, application["id"], "en", [])
        assert shown["job"]["text"] == "New text" and shown["blocked"] == "closed"
        with pytest.raises(DomainError) as missing:
            preview(conn, "missing", "en", [])
        assert missing.value.status == 404


def test_only_approved_parents_and_children_enter_the_record(workspace, career):
    """Keep unverified material and metadata out of the selected record."""
    career.update_profile(
        ProfileUpdate(
            expected_version=1,
            **PROFILE,
            summary="private summary",
            headline="Tram planner",
            metadata={"notes": "private"},
        )
    )
    parent = entry(
        career,
        "Dispatcher",
        visibility="ask",
        organization="Example Transit",
        narrative="private narrative",
        metadata={"location": "private place"},
        dates={"kind": "single", "start": "2022"},
    )
    selected = highlight(
        career, parent, "Planned routes", always_include=True, metadata={"x": "private"}
    )
    hidden = highlight(career, parent, "private note", visibility="hidden")
    draft = highlight(career, parent, "private draft", verified=False)
    visible = entry(career, "Traffic clerk")
    withheld = [
        entry(career, "private hidden", visibility="hidden"),
        entry(career, "private proposal", verified=False),
        entry(career, "private unverified ask", visibility="ask", verified=False),
        entry(career, "private ask", visibility="ask"),
    ]
    children = [highlight(career, item, "private child") for item in withheld]
    with workspace.db.transaction() as conn:
        default = raw_facts(conn, "en", [])
        approved = raw_facts(conn, "en", [parent])
        assert parent not in encode(default) and selected not in encode(default)
        assert "private" not in encode(approved)
        for excluded in [hidden, draft, *withheld, *children]:
            assert excluded not in encode(approved)
        assert approved["sources"] == {parent: parent, selected: parent, visible: visible}
        facts = Facts.model_validate(approved["facts"])
        assert facts.profile.model_dump() == PROFILE and facts.headline == "Tram planner"
        assert facts.page_budget.max_pages == 2
        assert facts.entries[0].organization == "Example Transit"
        assert facts.entries[0].location == ""
        assert facts.entries[0].dates.start == "2022"
        assert facts.entries[0].highlight_ids == [selected]
        assert facts.highlights[0].always_include
        for wrong in [hidden, selected, visible, *withheld[:3], "missing"]:
            with pytest.raises(DomainError) as error:
                raw_facts(conn, "en", [parent, wrong])
            assert error.value.status == 422 and wrong not in str(error.value)


def test_invalid_choices_and_unrenderable_text_never_echo_inputs(workspace, career, application):
    """Reject unsupported inputs and unsafe CV text with a domain error."""
    entry(career, "Station <!-- private marker -->")
    with workspace.db.transaction() as conn:
        with pytest.raises(DomainError) as error:
            preview(conn, application["id"], "en", [])
        assert error.value.status == 422 and "private" not in str(vars(error.value))
        with pytest.raises(DomainError):
            preview(conn, application["id"], "de", [])


def test_every_eligible_entry_highlight_and_skill_is_accounted_for(workspace, career):
    """Each checked fact of a nurse's career goes to the writer, whatever its kind."""
    items = {
        "experience": ("Ward nurse", "Wound care"),
        "project": ("Patient handover", "Shift scheduling"),
        "course": ("Emergency aid", "CPR"),
        "education": ("Nursing diploma", "Patient assessment"),
        "award": ("Mentoring award", "Teaching"),
        "publication": ("Ward handbook", "Technical writing"),
        "fact": ("Registered nurse", "Care planning"),
        "skill": ("Equipment", "Infusion pumps"),
        "language": ("German (C1)", "Medical German"),
        "other": ("Volunteer", "First aid"),
    }
    assert set(items) == set(get_args(EntryKind))
    skills, shown = {}, {}
    for kind, (title, tag) in items.items():
        parent = entry(career, title, kind=kind, skills=[tag])
        child = highlight(career, parent, f"Details about {title}")
        skills[tag] = parent
        if kind == "language":
            skills[title] = parent
        if kind in ("language", "skill"):
            skills[f"Details about {title}"] = parent
        else:
            shown.update({parent: parent, child: parent})

    with workspace.db.transaction() as conn:
        record = raw_facts(conn, "en", [])
    facts = Facts.model_validate(record["facts"])
    assert {s.name: record["sources"][s.id] for s in facts.skills} == skills
    assert {item.id for item in [*facts.entries, *facts.highlights]} == shown.keys()
    shown.update((s.id, skills[s.name]) for s in facts.skills)
    assert record["sources"] == shown


def test_untagged_skills_use_approved_lines_or_the_title(workspace, career):
    """Use each highlight's own verified wording and keep the original citation."""
    group = entry(career, "Languages", kind="skill")
    first = highlight(career, group, "Python, Go, SQL")
    second = highlight(career, group, "Rust")
    highlight(career, group, "Go <!-- private -->")
    driver = entry(career, "Forklift operation", kind="skill")
    highlight(career, driver, "private draft", verified=False)
    highlight(career, driver, "private note", visibility="hidden")
    with workspace.db.transaction() as conn:
        record = raw_facts(conn, "en", [])
        german = raw_facts(conn, "de", [])
    assert record["facts"]["skills"] == [
        {"id": first, "name": "Python, Go, SQL"},
        {"id": second, "name": "Rust"},
        {"id": driver, "name": "Forklift operation"},
    ]
    assert record["sources"] == {first: group, second: group, driver: driver}
    assert "private" not in encode(record)
    assert german["facts"]["skills"] == record["facts"]["skills"]
    assert german["sources"] == record["sources"]


def test_skill_ids_follow_the_parent_and_folded_name(workspace, career):
    """Keep punctuation, first spelling and display order, independent of skill identity."""
    first = entry(career, "Machines", kind="skill", skills=["A+B", "A-B", "Label  printing"])
    second = entry(career, "Warehouse driver", skills=["a+b", "Label printing"])
    entry(career, "German", kind="language")

    with workspace.db.transaction() as conn:
        original = raw_facts(conn, "de", [])
        conn.execute(
            "UPDATE knowledge SET skills=? WHERE id=?",
            (encode([" A-B ", "a-b", "A+B", "Label printing"]), first),
        )
        reordered = raw_facts(conn, "de", [])
        a, b, c, spoken = original["facts"]["skills"]
        assert spoken["name"] == "German"
        assert reordered["facts"]["skills"] == [b, a, c, spoken]
        assert [s["name"] for s in (a, b, c)] == ["A+B", "A-B", "Label printing"]
        assert [original["sources"][s["id"]] for s in (a, b, c)] == [first] * 3
        conn.execute("UPDATE knowledge SET skills=? WHERE id=?", (encode(["a+b"]), first))
        again = raw_facts(conn, "de", [])
        assert again["facts"]["skills"][0] == {"id": a["id"], "name": "a+b"}
        label = again["facts"]["skills"][1]
        assert label["name"] == c["name"] and label["id"] != c["id"]
        assert again["sources"][label["id"]] == second


def test_order_breaks_ties_by_creation_then_id(workspace, career):
    """Use the career order even for facts imported together."""
    ids = [entry(career, title, position=1) for title in ("Clerk", "Driver", "Conductor")]
    parent = entry(career, "Manager", position=0)
    children = [highlight(career, parent, text, position=1) for text in ("Hired", "Trained")]
    first = highlight(career, parent, "Scheduled", position=0)
    with workspace.db.transaction() as conn:
        conn.execute("UPDATE knowledge SET created_at='2025-03-01'")
        conn.execute("UPDATE knowledge SET created_at='2025-01-01' WHERE id=?", (ids[2],))
        conn.execute("UPDATE claims SET created_at='2025-03-01'")
        facts = raw_facts(conn, "en", [])["facts"]
        assert [e["id"] for e in facts["entries"]] == [parent, ids[2], *sorted(ids[:2])]
        assert facts["entries"][0]["highlight_ids"] == [first, *sorted(children)]
        assert [h["id"] for h in facts["highlights"]] == [first, *sorted(children)]


@pytest.mark.parametrize("persona_id", personas())
def test_verified_careers_across_the_corpus(workspace, career, persona_id):
    """Check the selected entries and highlights across the full corpus."""
    persona = personas()[persona_id]
    titles, skills, highlights = [], [], []
    for item in persona.entries:
        visibility = persona.visibility.get(item.key, "visible")
        parent = entry(
            career,
            item.title,
            kind=item.kind,
            visibility=visibility,
            organization=item.organization,
            dates=item.dates,
            skills=item.skills,
        )
        children = [highlight(career, parent, child.text) for child in item.highlights]
        if visibility != "visible":
            continue
        plain_fact = item.kind == "fact" and not (item.organization or item.dates or children)
        if item.kind in ("skill", "language") or plain_fact:
            skills.extend(item.skills if item.kind == "skill" else [item.title])
        else:
            titles.append(("other" if item.kind == "fact" else item.kind, item.title))
            highlights.extend(children)
    with workspace.db.transaction() as conn:
        record = raw_facts(conn, persona.language, [])
    facts = Facts.model_validate(record["facts"])
    assert [(e.kind, e.title) for e in facts.entries] == titles
    assert [s.name for s in facts.skills] == skills
    assert [i for e in facts.entries for i in e.highlight_ids] == highlights


@pytest.mark.parametrize("language", ["Türkçe", "Brazilian Portuguese", "es"])
def test_the_notes_use_the_chosen_cv_language(workspace, career, application, language):
    """The instruction names the CV language even when the ad is in another language."""
    entry(career, "Tram", kind="project")
    with workspace.db.connect() as conn:
        shown, record = preview(conn, application["id"], language, [])
    assert shown["sent"] == record["sent"]
    assert f"\nLanguage of the CV: {language}\n" in shown["sent"]


def test_a_course_alone_cannot_supply_a_cv_heading(workspace, career, application):
    """No writing request is needed to find out that a title cannot be printed."""
    entry(career, "Route planning", kind="course")
    with workspace.db.connect() as conn:
        assert preview(conn, application["id"], "en", [])[0]["blocked"] == "no_facts"


def test_an_ask_first_job_can_supply_a_cv_heading(workspace, career, application):
    """Keep the request blocked until the person ticks the dated job."""
    entry(career, "Route planning", kind="course")
    job = entry(career, "Dispatcher", visibility="ask", dates={"kind": "single", "start": "2022"})
    with workspace.db.connect() as conn:
        shown, _ = preview(conn, application["id"], "en", [])
        assert shown["blocked"] == "no_selected_heading"
        assert shown["ask"][0]["id"] == job
        assert "Dispatcher" not in shown["sent"]
        chosen, _ = preview(conn, application["id"], "en", [job])
        assert chosen["blocked"] is None
        assert "Dispatcher" in chosen["sent"]


@pytest.mark.parametrize("visibility", ["visible", "ask"])
def test_a_job_in_another_language_can_supply_a_cv_heading(
    workspace, career, application, visibility
):
    """Only an ask-first job needs a tick, regardless of language."""
    entry(career, "Route planning", kind="course")
    entry(career, "First aid", kind="course")
    job = entry(
        career,
        "Fahrdienstleiter",
        visibility=visibility,
        dates={"kind": "single", "start": "2022"},
    )
    with workspace.db.connect() as conn:
        shown, _ = preview(conn, application["id"], "en", [])
        assert shown["language"] == "en"
        assert shown["blocked"] == ("no_selected_heading" if visibility == "ask" else None)
        assert ("Fahrdienstleiter" in shown["sent"]) == (visibility == "visible")
        chosen, _ = preview(conn, application["id"], "de", [job] if visibility == "ask" else [])
        assert chosen["blocked"] is None


def test_preview_only_releases_checked_wording(workspace, career, application):
    """The preview is the entire disclosure. Ask-first permission names the whole entry."""

    career.update_profile(ProfileUpdate(expected_version=1, **PROFILE, summary="Private opening"))
    parent = entry(career, "Transit planning", kind="project")
    line = highlight(career, parent, "Planned routes")
    highlight(career, parent, "Private draft", verified=False)
    highlight(career, parent, "Private note", visibility="hidden")
    entry(career, "Private name", visibility="hidden")
    entry(career, "Private entry", verified=False)
    entry(career, "Fahrplan", kind="project")
    ask = entry(career, "Private training", kind="course", visibility="ask")
    with workspace.db.transaction() as conn:
        result, record = preview(conn, application["id"], "en", [])
        assert result["language"] == "en" and "opening" not in result
        assert result["blocked"] is None
        assert line not in result["sent"] and "1.1 Planned routes\n" in result["sent"]
        assert "Fahrplan" in result["sent"]
        for marker in ("Private", *CONTACT_MARKERS):
            assert marker not in result["sent"]
        assert result["ask"][0]["included"] is False
        assert result["left_out"] == {
            "hidden": 2,
            "unchecked": 2,
            "no_dates": 0,
        }
        allowed, _ = preview(conn, application["id"], "en", [ask])
        assert "Private training" in allowed["sent"] and allowed["ask"][0]["included"]
        assert result["digest"] != allowed["digest"]
        assert preview(conn, application["id"], "en", [])[0]["digest"] == result["digest"]
        conn.execute("UPDATE jobs SET company='Ki\u200bel\U000e0041'")
        assert "Company: Kiel\n" in preview(conn, application["id"], "en", [])[0]["sent"]
        assert result["digest"] != preview(conn, application["id"], "en", [])[0]["digest"]
        assert record["facts"]["profile"] == PROFILE


def test_what_stands_under_in_short_goes_only_after_a_yes_to_these_words(
    workspace, career, application
):
    """The yes is for the exact text that was shown. A yes to job checks does not count."""
    career.update_profile(ProfileUpdate(expected_version=1, **PROFILE))
    parent = entry(
        career, "Line map", kind="project", narrative="Labeled 900 photos.\nMail mail@example.org"
    )
    entry(career, "Private plan", kind="project", visibility="hidden", narrative="Private story")
    with workspace.db.transaction() as conn:
        conn.execute(
            "INSERT INTO settings(key,data,updated_at) VALUES('background',?,'2026-01-01')",
            (encode({"taken_out": [], "kept": {parent: "yes"}}),),
        )

        def look(said=None):
            """The permission screen with these answers, and what would be frozen."""
            shown, record = preview(conn, application["id"], "en", [], in_short=said)
            assert "Private story" not in encode([shown, record])
            return shown["in_short"], record

        [story], record = look()
        assert story["text"] == "Labeled 900 photos. Mail"
        assert not story["agreed"] and not story["goes"]
        assert "900 photos" not in encode(record)

        [yes], record = look({story["digest"]: True})
        assert yes["goes"] and not yes["agreed"]
        assert "Labeled 900 photos. Mail" in record["sent"]
        assert "900 photos" not in look()[1]["sent"]
        remember(conn, [yes])
        assert look()[0][0]["agreed"] and "900 photos" in look()[1]["sent"]

        [no], record = look({story["digest"]: False})
        assert no["agreed"] and not no["goes"] and "900 photos" not in encode(record)

        conn.execute("UPDATE knowledge SET narrative='Labeled 9 photos.' WHERE id=?", (parent,))
        [changed], record = look({story["digest"]: True})
        assert not changed["agreed"] and not changed["goes"]
        assert "9 photos" not in encode(record)

        conn.execute("UPDATE knowledge SET narrative='Labeled 900 photos. Mail'")
        remember(conn, [no])
        assert not look()[0][0]["agreed"]


def test_a_cv_begins_in_the_language_of_the_ad_the_last_cv_or_profile(
    workspace, career, application
):
    """The ad's counts only if Profile has it, and a hidden language is never proposed."""
    describe(PreferencesService(workspace), "looking_for", 0, LOOKING_FOR)
    job = add_job(workspace, posting="Coordinate arrivals.")
    answer = answered("fits", ("Coordinate arrivals.", "yes"))
    judge(workspace, answer | {"job_id": job["id"], "content_version": job["content_version"]})
    read = workspace.create_application({"job_id": job["id"]})

    def proposed(app=read):
        """The language that stands on the page before anybody chose one."""
        with workspace.db.connect() as conn:
            return preview(conn, app["id"], None, [])[0]["language"]

    def checked(*tags):
        """The check of the ad read these languages in it."""
        written = encode([{"tag": tag, "quote": "Coordinate arrivals."} for tag in tags])
        with workspace.db.transaction() as conn:
            conn.execute(
                "UPDATE job_verdicts SET basis=json_set(basis,'$.ad.written_in',json(?))",
                (written,),
            )

    entry(career, "Tram", kind="project")
    for title, visibility in (
        ("French", "hidden"),
        ("Türkisch", "visible"),
        ("English", "visible"),
        ("Deutsch C1", "visible"),
        ("Portuguese", "visible"),
    ):
        entry(career, title, kind="language", visibility=visibility)
    assert proposed(application) == proposed() == "Türkisch"
    checked("de-AT")
    assert proposed() == "Deutsch C1"
    checked("pt-BR")
    assert proposed() == "Portuguese"
    checked("nl", "en")
    assert proposed() == "English"
    checked("fr")
    assert proposed() == "Türkisch"
    with workspace.db.transaction() as conn:
        conn.execute(
            "INSERT INTO preparation_runs(id,application_id,provider,uses_ai,state,inputs_digest,"
            "snapshot,started_at) VALUES('1',?,'claude',1,'used','d',?,'2026-01-01')",
            (application["id"], encode({"facts": {"language": "Dutch"}})),
        )
    assert proposed(application) == proposed() == "Dutch"
    checked("de")
    assert proposed() == "Deutsch C1"
    with workspace.db.transaction() as conn:
        conn.execute("UPDATE jobs SET content_version='another'")
    assert proposed() == "Dutch"
    entry(career, "Dutch", kind="language", visibility="hidden")
    assert proposed() == "Türkisch"


def test_a_cv_without_any_language_asks_for_one(workspace, career, application):
    """An ad and checked facts cannot stand in for a language of the person."""
    ad = (
        "Wir suchen für unser Team in Bonn eine Person, die mit uns den Fahrplan plant. Du hast "
        "Erfahrung mit der Planung und sprichst mit den Kollegen in der Leitstelle. "
    ) * 2 + (
        "We are looking for a person who plans the timetable with us and talks to the people in "
        "the control room about it."
    )
    parent = entry(career, "Tram", kind="project", skills=["CE"])
    highlight(career, parent, "Planned routes")
    with workspace.db.transaction() as conn:
        conn.execute("UPDATE jobs SET posting=?", (ad,))
        with pytest.raises(DomainError, match="Choose a language for the CV."):
            preview(conn, application["id"], None, [])
        shown, record = preview(conn, application["id"], "de", [])
        assert shown["language"] == "de" and shown["blocked"] is None
        assert shown["sent"] == record["sent"]
        assert "1 Tram" in shown["sent"] and "1.1 Planned routes" in shown["sent"]
        chosen, _ = preview(conn, application["id"], "en", [])
        assert chosen["blocked"] is None
        assert "Language of the CV: en" in chosen["sent"]
        assert chosen["digest"] != shown["digest"]


def test_the_tools_and_the_kind_of_a_job_go_with_it(workspace, career, application):
    """What the person said a job was counts, else its title in any language."""
    dates = {"kind": "single", "start": "2022"}
    entry(career, "Werkstudent", dates=dates, skills=["Kotlin"])
    said = {"employment_kind": "internship"}
    entry(career, "Entwickler", dates=dates, metadata=said)
    with workspace.db.connect() as conn:
        shown, record = preview(conn, application["id"], "de", [])
    assert [one["employment"] for one in record["facts"]["entries"]] == [
        "student_job",
        "internship",
    ]
    assert (
        "\njob, student job, 2022\n1.1 no line yet, only its title and dates\ntools: Kotlin\n"
        in (shown["sent"])
    )
    assert "\nS1 Kotlin: 1\n" in shown["sent"]


def test_a_job_beside_a_study_counts_as_in_the_job_checks(workspace, career, application):
    """A study only explains a job when the person shares it."""

    def period(start, end=None):
        """Dates from one month to another, or until now."""
        return {"kind": "period", "start": start, "end": end, "current": end is None}

    entry(career, "Software engineer", dates=period("2023-01"))
    beside = entry(career, "Research assistant", dates=period("2019-01", "2021-12"))
    study = entry(career, "Informatics", kind="education", dates=period("2018-10", "2022-09"))

    def beside_studies(ask_ids=()):
        """Whether the writer is told the job was beside studies."""
        with workspace.db.connect() as conn:
            shown, _ = preview(conn, application["id"], "en", ask_ids)
        return "\njob beside studies, 2019-01" in shown["sent"]

    assert beside_studies()
    # The years would tell of a study that is kept back this time.
    workspace.db.execute("UPDATE knowledge SET visibility='ask' WHERE id=?", (study,))
    assert not beside_studies()
    assert beside_studies([study])
    said = """UPDATE knowledge SET metadata='{"employment_kind":"work"}' WHERE id=?"""
    workspace.db.execute(said, (beside,))
    assert not beside_studies()


def test_a_tag_with_a_languages_name_counts_as_that_language(workspace, career, application):
    """Equal names are sent once; the earlier skill is put back like the language itself."""
    entry(career, "Transit planning", kind="project", skills=["French"])
    entry(career, "french", kind="language")
    german = entry(career, "German C2", kind="language")
    with workspace.db.transaction() as conn:
        _, record = preview(conn, application["id"], "en", [])
    skills = {skill["id"]: skill["name"] for skill in record["facts"]["skills"]}
    assert [skills[key] for key in record["facts"]["languages"]] == ["French", "German C2"]
    assert record["facts"]["languages"][1] == german


def test_only_undated_work_stays_out_and_a_line_about_a_study_goes(workspace, career, application):
    """Count each missing job and its highlights. The writer reads what no list can print."""
    job = entry(career, "Night porter")
    highlight(career, job, "Checked guests in")
    school = entry(career, "Rail studies", kind="education")
    highlight(career, school, "Practical year")
    with workspace.db.connect() as conn:
        result, _ = preview(conn, application["id"], "en", [])
    assert result["left_out"]["no_dates"] == 2
    assert "1.1 Practical year\n" in result["sent"] and "Checked guests in" not in result["sent"]


def test_the_opening_of_an_old_cv_and_the_headline_go_to_the_writer(workspace, career, application):
    """Both are the person's own words. Names and contacts in them stay here."""
    entry(career, "Rail studies", kind="education")
    opening = entry(career, "From my old CV", kind="other")
    line = highlight(career, opening, "I write timetables for night trams.")
    paper = entry(career, "Night trams", kind="publication", visibility="ask")
    career.update_profile(
        ProfileUpdate(expected_version=1, **PROFILE, headline="Mara Grünwald, tram planner")
    )
    with workspace.db.connect() as conn:
        shown, record = preview(conn, application["id"], "en", [])
        assert "Headline: , tram planner\n" in shown["sent"] and "Mara" not in shown["sent"]
        assert "2 From my old CV\nother facts, dates unknown\n2.1 I write" in shown["sent"]
        assert record["sources"][line] == opening
        assert [item["id"] for item in shown["ask"]] == [paper]
        assert "Night trams" not in shown["sent"]
        allowed = preview(conn, application["id"], "en", [paper])[0]["sent"]
    assert "3 Night trams\neducation, publication, dates unknown\n" in allowed


def test_chai_prefers_its_own_browser_to_a_confined_launcher(tmp_path, monkeypatch):
    """Installing the small browser must work even when a system launcher exists."""
    from chai.assistant import browser

    monkeypatch.setenv("CHAI_HOME", str(tmp_path))
    monkeypatch.delenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH", raising=False)
    monkeypatch.delenv("PLAYWRIGHT_BROWSERS_PATH", raising=False)
    launcher = tmp_path / "chromium"
    launcher.touch(mode=0o755)
    monkeypatch.setitem(browser.INSTALLED, sys.platform, [str(launcher)])
    assert browser.browser_path() == str(launcher)

    shell = tmp_path / "browsers/chromium_headless_shell-1254/linux/chrome-headless-shell"
    shell.parent.mkdir(parents=True)
    shell.touch(mode=0o755)
    assert browser.browser_path() == str(shell)

    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path / "empty"))
    assert browser.browser_path() is None
    monkeypatch.setenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH", str(launcher))
    assert browser.browser_path() == str(launcher)


def test_explicit_browser_preserves_launcher_name(tmp_path, monkeypatch):
    """A snap launcher dispatches by the name that was invoked."""
    from chai.assistant.browser import browser_path

    binary = tmp_path / "snap"
    binary.touch(mode=0o755)
    link = tmp_path / "chromium"
    link.symlink_to(binary)
    key = "PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH"
    monkeypatch.setenv(key, str(link))
    assert browser_path() == str(link)


def test_unprintable_profile_name_blocks_before_consent(workspace, career, application):
    """Do not pay for a selection when the name alone would clip in the header."""
    entry(career, "Clinic", kind="project")
    career.update_profile(ProfileUpdate(expected_version=1, name="A" * 200))
    with workspace.db.connect() as conn:
        assert preview(conn, application["id"], "en", [])[0]["blocked"] == "unsupported_text"


def test_contact_removal_must_leave_the_cv_language_intact(workspace, career, application):
    """The person can choose a code when the language is also their surname."""
    career.update_profile(ProfileUpdate(expected_version=1, name="Alex English"))
    entry(career, "Routes", kind="project")
    with workspace.db.transaction() as conn:
        with pytest.raises(DomainError, match="language code"):
            preview(conn, application["id"], "English", [])
        shown, _ = preview(conn, application["id"], "en", [])
        assert "\nLanguage of the CV: en\n" in shown["sent"]


def test_a_decomposed_language_name_can_be_chosen(workspace, career, application):
    """A language from Profile with a combining accent reaches the writer."""
    name = "espan\u0303ol"
    key = entry(career, name, kind="language")
    choice = career.get_entry(key)["title"]
    assert choice == name
    entry(career, "Routes", kind="project")
    with workspace.db.transaction() as conn:
        shown, _ = preview(conn, application["id"], choice, [])
        assert "\nLanguage of the CV: español\n" in shown["sent"]


def test_a_spoken_language_keeps_its_checked_level(workspace, career, application):
    """A level travels with the language through permission, printing and Use."""
    from chai.desk.fresh import from_answer
    from chai.desk.inputs import recheck
    from chai.desk.proposal import compile_payload
    from desk.test_fresh import answer

    entry(career, "Routes", kind="project")
    key = entry(career, "español", kind="language", narrative="B2")
    with workspace.db.transaction() as conn:
        shown, record = preview(conn, application["id"], "Spanish", [])
        assert "\nL1 español B2\n" in shown["sent"]
        frozen = Facts.model_validate(record["facts"])
        data = answer() | {"jobs": [], "projects": [{"entry": "1", "lines": []}], "skills": ["L1"]}
        draft = from_answer(frozen, record["job"], data)
        assert compile_payload(frozen, draft.page)["skills"][-1]["items"] == ["español B2"]
        recheck(conn, application["id"], record, draft)
        conn.execute("UPDATE knowledge SET narrative='C1' WHERE id=?", (key,))
        assert preview(conn, application["id"], "Spanish", [])[0]["digest"] != shown["digest"]
        with pytest.raises(DomainError, match="changed"):
            recheck(conn, application["id"], record, draft)


def test_verified_work_place_only_enters_the_local_print_record(workspace, career, application):
    """The city in the CV heading stays out of the question to the harness."""
    entry(
        career,
        "Operator",
        metadata={"location": "Elm Town"},
        dates={"kind": "period", "start": "2020", "current": True},
    )
    with workspace.db.transaction() as conn:
        shown, record = preview(conn, application["id"], "en", [])
        assert "Elm Town" not in shown["sent"]
        assert record["facts"]["entries"][0]["location"] == "Elm Town"
