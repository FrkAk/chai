"""The background of the person for a program: what it counts, and which fields stay out of it."""

from datetime import date

import pytest

from chai.actors import OWNER, acting_as, token_actor
from chai.career import (
    CareerImport,
    EntryCreate,
    EntryUpdate,
    HighlightCreate,
    HighlightUpdate,
    ProfileUpdate,
)
from chai.career.background import background, take_out, versions, view
from chai.career.counted import counted
from chai.career.preferences import SettingsUpdate
from chai.errors import DomainError
from preparation_fixtures import review

TODAY = date(2026, 12, 26)
AGENT = token_actor("a", "helper", "agent", "interactive")


def job(title, start=None, end=None, *, at="Example Works", skills=(), kind="experience", text=""):
    """An entry as an import brings it. Without an end it goes on until now."""
    dates = start and {"kind": "period", "start": start, "end": end, "current": end is None}
    return {
        "kind": kind,
        "title": title,
        "organization": at,
        "dates": dates,
        "skills": list(skills),
        "narrative": text,
    }


def bring(app, *entries):
    """The owner imports entries, as from an old CV, and they are returned."""
    with acting_as(OWNER):
        return app.state.career.import_entries(CareerImport(entries=list(entries)))["items"]


def count(app, today=TODAY):
    """What Profile adds up to on a day."""
    with app.state.workspace.db.connect() as conn:
        return counted(conn, today)


def shown(app):
    """All that would go, as one text."""
    with app.state.workspace.db.connect() as conn:
        return "\n".join(line.text for line in background(conn, TODAY).lines if line.goes)


STACK = ["Python", "TypeScript", "FastAPI", "PostgreSQL", "LangGraph", "AWS"]
WEB = ["Python", "TypeScript", "React", "Docker", "PostgreSQL"]
MARA = [
    job(
        "Senior Software Engineer, AI Tools",
        "2026-01",
        at="Lindkranz Fabriksoftware",
        skills=STACK,
        text="Leads the design of the agents that draft repair plans, together with two colleagues.",
    ),
    job(
        "Software Engineer, AI Tools",
        "2024-03",
        "2025-12",
        at="Lindkranz Fabriksoftware",
        skills=STACK,
        text="Builds agents that read fault reports of machines and draft the repair plan. "
        "Runs them for 14 customers together with the support team.",
    ),
    job(
        "Software Engineer",
        "2021-12",
        "2024-02",
        at="Oberfeld Messtechnik",
        skills=WEB,
        text="Built the web application and the services for test benches. Wrote the simulation "
        "of a test bench that replaced most trials on the real one.",
    ),
    job(
        "Software Engineering Intern",
        "2020-10",
        "2021-03",
        at="Rotmain Robotik",
        skills=["Java", "Python", "ROS 2", "Gazebo"],
        text="Tested the navigation of a delivery robot in Gazebo. "
        "Wrote a small Java service that shows the position of the robots.",
    ),
    job(
        "Working Student, Software Development",
        "2019-04",
        "2020-09",
        at="Hollerbusch IT",
        skills=["Python", "Git"],
        text="Automated tests for a time tracking program.",
    ),
    job(
        "M.Sc. Informatics",
        "2019-04",
        "2021-11",
        at="Technical university in Farnau",
        skills=["PyTorch"],
        kind="education",
        text="Thesis: learning to grasp in simulation.",
    ),
    job(
        "B.Sc. Computer Science",
        "2015-10",
        "2019-03",
        at="University in Franconia",
        kind="education",
    ),
    job("English, C1", at="", kind="language"),
    job("German, B1", at="", kind="language"),
]


TOLD = """\
Totals, counted from the dates below
Lives in: Germany
Regular work, without internships and student jobs: 5.1 years
Internships and student jobs, not counted above: 2.0 years
Studies: ended 2021
Skills used in regular work: Python (5.1 years, now; internships 0.5 years, until 2021; \
student jobs 1.5 years, until 2020), TypeScript (5.1 years, now), PostgreSQL \
(5.1 years, now), FastAPI (2.8 years, now), LangGraph (2.8 years, now), AWS (2.8 years, now), \
React (2.3 years, until 2024), Docker (2.3 years, until 2024)
Skills used in internships, not in regular work: Java (0.5 years, until 2021), ROS 2 (0.5 years, until 2021), \
Gazebo (0.5 years, until 2021)
Skills used in student jobs, not in regular work: Git (1.5 years, until 2020)
Skills only from studies: PyTorch (until 2021)
Languages: English, C1; German, B1

Positions, the newest first

Senior Software Engineer, AI Tools
regular work, 2026-01 until now, 1.0 years
- Leads the design of the agents that draft repair plans, together with two colleagues.
Skills: Python, TypeScript, FastAPI, PostgreSQL, LangGraph, AWS

Software Engineer, AI Tools
regular work, 2024-03 until 2025-12, 1.8 years
- Builds agents that read fault reports of machines and draft the repair plan. Runs them for 14 \
customers together with the support team.
Skills: Python, TypeScript, FastAPI, PostgreSQL, LangGraph, AWS

Software Engineer
regular work, 2021-12 until 2024-02, 2.3 years
- Built the web application and the services for test benches. Wrote the simulation of a test \
bench that replaced most trials on the real one.
Skills: Python, TypeScript, React, Docker, PostgreSQL

Software Engineering Intern
internship, 2020-10 until 2021-03, 0.5 years
- Tested the navigation of a delivery robot in Gazebo. Wrote a small Java service that shows \
the position of the robots.
Skills: Java, Python, ROS 2, Gazebo

Working Student, Software Development
student job, 2019-04 until 2020-09, 1.5 years
- Automated tests for a time tracking program.
Skills: Python, Git

Studies

M.Sc. Informatics
2019-04 until 2021-11
- Thesis: learning to grasp in simulation.
Skills: PyTorch

B.Sc. Computer Science
2015-10 until 2019-03"""


def test_a_software_engineer_with_five_years(app):
    """The whole text: overlaps count once, a job of today until today, and studies apart."""
    bring(app, *MARA)
    app.state.workspace.preferences.update_settings(
        SettingsUpdate(expected_version=0, country="de", spoken_languages=["en"])
    )
    assert shown(app) == TOLD


def test_overlapping_jobs_count_once_and_future_months_do_not(app):
    """Two jobs in the same year are one year, and a contract until next year ends today."""
    bring(
        app,
        job("Developer", "2025-01", "2025-12"),
        job("Tester", "2025-07", "2027-06"),
        job("Architect", "2027-02"),
    )
    facts = count(app)
    assert (facts.work.months, facts.work.now, facts.work.at_least) == (24, True, False)
    assert [entry.row["title"] for entry in facts.entries] == ["Tester", "Developer"]


@pytest.mark.parametrize(
    ("start", "end", "said"),
    [
        (None, None, "dates unknown"),
        ("2019", "2021", "2019 until 2021, at least 1.2 years"),
        ("2020", "2020", "2020 until 2020"),
        ("2019-06", "2021", "2019-06 until 2021, at least 1.7 years"),
        ("2026", None, "2026 until now, at least 0.1 years"),
        ("2026-01", "2027-06", "2026-01 until now, 1.0 years"),
    ],
)
def test_a_missing_date_is_never_guessed(app, start, end, said):
    """Without its month a year counts only as far as it is sure."""
    bring(app, job("Developer", start, end))
    assert f"Developer\nregular work, {said}\n" in shown(app) + "\n"


def test_a_job_without_dates_makes_the_sum_a_least(app):
    """The person may have worked longer than the dates say."""
    bring(app, job("Developer", "2024-01", "2024-12"), job("Tester"))
    assert "student jobs: at least 1.0 years" in shown(app)


@pytest.mark.parametrize(
    ("title", "employment"),
    [
        ("Praktikantin Softwareentwicklung", "internship"),
        ("Data Science Internship", "internship"),
        ("Internal Tools Engineer", "work"),
        ("Werkstudentin Backend", "student_job"),
        ("Studentische Hilfskraft", "student_job"),
        ("Master's Thesis Student", "student_job"),
        ("Masterand Computer Vision", "student_job"),
        ("PhD Student", "work"),
        ("Head of Student Affairs", "work"),
        ("Student Success Engineer", "work"),
    ],
)
def test_the_title_tells_an_internship_and_a_student_job_apart(app, title, employment):
    """What the title says counts, and the entry shows it."""
    (entry,) = bring(app, job(title, "2024-01"))
    assert entry["employment"] == employment
    assert count(app).entries[0].use == employment


def test_the_person_corrects_what_a_job_was(app):
    """An unchecked job still counts afterwards, and no program can say it for them."""
    career = app.state.career
    (entry,) = bring(app, job("Research Assistant", "2024-01", skills=["C++"]))
    change = {"expected_version": 1, "metadata": {"employment_kind": "student_job"}}
    with acting_as(AGENT), pytest.raises(DomainError) as refused:
        career.update_entry(entry["id"], EntryUpdate(**change))
    assert refused.value.status == 403
    with acting_as(OWNER):
        assert (
            career.update_entry(entry["id"], EntryUpdate(**change))["employment"] == "student_job"
        )
    facts = count(app)
    assert (facts.early.now, [*facts.skills[0].used]) == (True, ["student_job"])
    assert "Regular work" not in shown(app)
    with acting_as(AGENT):
        with pytest.raises(DomainError):
            career.create_entry(EntryCreate(**job("Intern"), metadata={"employment_kind": "work"}))
        # Other metadata of a program takes nothing back that the person said.
        change = {"expected_version": 2, "metadata": {"source": "CV of May"}}
        kept = career.update_entry(entry["id"], EntryUpdate(**change))
    assert kept["metadata"] == {"source": "CV of May", "employment_kind": "student_job"}
    with pytest.raises(ValueError, match="employment_kind is"):
        EntryUpdate(expected_version=2, metadata={"employment_kind": "Lindkranz"})


DEGREE = job("Computer science", "2018-10", "2022-09", at="Example University", kind="education")
MASTER = job("Robotics", "2022-10", "2024-09", at="Example University", kind="education")


@pytest.mark.parametrize(
    ("start", "end", "studies", "use"),
    [
        ("2019-04", "2022-03", [DEGREE], "beside_study"),
        ("2018-10", "2022-09", [DEGREE], "beside_study"),
        ("2021-04", "2023-09", [DEGREE, MASTER], "beside_study"),
        ("2022-10", None, [DEGREE], "work"),
        ("2021-04", "2023-09", [DEGREE], "work"),
        ("2017-10", "2019-09", [DEGREE], "work"),
        # A year alone can lie inside.
        ("2018", "2022", [DEGREE], "beside_study"),
        (
            "2020-01",
            "2022-12",
            [DEGREE | {"dates": MASTER["dates"] | {"start": "2019", "end": "2022"}}],
            "beside_study",
        ),
        # A study that goes on.
        ("2025-01", None, [job("Medicine", "2024-10", kind="education")], "beside_study"),
        ("2020-01", "2021-01", [DEGREE | {"kind": "course"}], "work"),
        ("2020-01", "2021-01", [DEGREE | {"dates": None}], "work"),
    ],
    ids=[
        "inside",
        "as-long",
        "two-studies",
        "after",
        "ends-later",
        "began-earlier",
        "years-of-the-job",
        "years-of-the-study",
        "still-studying",
        "course",
        "study-without-dates",
    ],
)
def test_a_job_beside_a_study_is_no_regular_work_by_itself(app, start, end, studies, use):
    """Its title does not say so. The person can."""
    entry, *_ = bring(app, job("Research Assistant", start, end), *studies)
    found = next(one for one in count(app).entries if one.row["id"] == entry["id"])
    assert (found.use, entry["employment"]) == (use, "work")
    assert ("regular work" if use == "work" else "job beside studies, 20") in shown(app)
    with acting_as(OWNER):
        said = EntryUpdate(expected_version=1, metadata={"employment_kind": "work"})
        app.state.career.update_entry(entry["id"], said)
    assert "beside studies" not in shown(app)


def test_the_years_beside_a_study_are_not_added(app):
    """Four years of studies with a job and four years of work are four years of work."""
    later = job("Software Engineer", "2023-01")
    bring(app, job("Barista", "2019-01", "2021-12", skills=["Latte art"]), DEGREE, later)
    text = shown(app)
    assert "Regular work, without internships and student jobs: 4.0 years\n" in text
    assert "student jobs and jobs beside studies, not counted above: 3.0 years\n" in text
    assert "Skills used in jobs beside studies, not in regular work: Latte art" in text


@pytest.mark.parametrize("visibility", ["ask", "hidden"])
def test_a_study_kept_back_changes_no_number(app, visibility):
    """The years would tell the AI of it: the text is the one without the study."""
    beside = job("Barista", "2019-01", "2021-12", skills=["Latte art"])
    *_, study = bring(app, beside, job("Software Engineer", "2023-01"), DEGREE)
    db = app.state.workspace.db
    db.execute("UPDATE knowledge SET visibility=? WHERE id=?", (visibility, study["id"]))
    kept_back = shown(app)
    assert "Regular work, without internships and student jobs: 7.0 years\n" in kept_back
    db.execute("DELETE FROM knowledge WHERE id=?", (study["id"],))
    assert shown(app) == kept_back


def test_old_free_text_is_no_choice_of_the_person(app):
    """Before chai knew these two fields, a program could write anything there."""
    (entry,) = bring(app, job("Senior Developer", "2024-01"))
    words = '{"job_level":"Mira Grünwald","employment_kind":"Birkensteg"}'
    app.state.workspace.db.execute("UPDATE knowledge SET metadata=?", (words,))
    assert (count(app).entries[0].use, count(app).entries[0].level) == ("work", None)
    assert app.state.career.get_entry(entry["id"])["employment"] == "work"
    assert "Grünwald" not in shown(app) and "Birkensteg" not in shown(app)


@pytest.mark.parametrize(
    ("title", "use"),
    [
        ("Backend Engineer at Student Lab", "work"),
        ("Student Lab, Backend Engineer", "work"),
        ("Engineer at Student Lab (Intern)", "internship"),
        ("Working Student, Student Lab", "student_job"),
    ],
)
def test_an_employer_says_nothing_of_the_kind_of_job(app, title, use):
    (entry,) = bring(app, job(title, "2024-01", at="Student Lab GmbH"))
    assert (entry["employment"], count(app).entries[0].use) == (use, use)


def describe(app):
    """Who the invented person is and where they live."""
    with acting_as(OWNER):
        version = app.state.career.get_profile()["version"]
        app.state.career.update_profile(
            ProfileUpdate(
                expected_version=version,
                name="Mara Vogtland",
                email="mara@example.org",
                location="Lindenhof 4, 80331 Munich, Germany",
            )
        )


def test_a_skill_counts_only_where_an_entry_has_it(app):
    """A sentence that names it proves nothing, and each kind of work with it is named."""
    bring(
        app,
        job("Engineer", "2022-07", skills=["C++"], text="Go live in June. No Java needed."),
        job("Intern", "2021-07", "2021-12", skills=["Java", "Go"]),
        job("Working Student", "2022-01", "2023-06", skills=["Java"]),
        job("Tool", "2023-01", "2023-06", kind="project", skills=["Java"]),
        job("Skills", at="", kind="skill", skills=["Kubernetes", "Go"]),
    )
    told = shown(app)
    assert "Skills used in regular work: C++ (4.5 years, now)\n" in told
    assert (
        "Skills used in internships, not in regular work: Java (0.5 years, until 2021; student "
        "jobs 1.5 years, until 2023; own projects 0.5 years, until 2023), Go (0.5 years, "
        "until 2021)\n" in told
    )
    assert "Skills named without a job or project: Kubernetes\n" in told


def test_only_what_the_person_has_seen_counts(app):
    """What a program adds waits for the owner, as an entry and as a line."""
    career = app.state.career
    (entry,) = bring(app, job("Engineer", "2024-01", skills=["Python", "Kafka"]))
    with acting_as(AGENT):
        career.create_entry(EntryCreate(**job("Architect", "2010-01")))
        career.create_highlight(HighlightCreate(career_id=entry["id"], text="Runs Terraform"))
    bring(app, job("Skills", at="", kind="skill", skills=["Terraform"]))
    facts = count(app)
    assert [entry.row["title"] for entry in facts.entries] == ["Engineer", "Skills"]
    assert facts.unchecked == 1
    assert not next(s for s in facts.skills if s.name == "Terraform").used
    assert "Runs Terraform" not in shown(app)


def test_studies_that_go_on_are_not_finished(app):
    bring(
        app,
        job("M.Sc. Informatics, TU Farnau", "2025-10", kind="education"),
        job("B.Sc.", kind="education"),
    )
    told = shown(app)
    assert "Studies: going on now" in told
    assert "M.Sc. Informatics, TU Farnau\n2025-10 until now\n\nB.Sc.\n" in told


def test_the_totals_say_nothing_of_a_degree(app):
    """Only a line of the person can, and what a total repeats they could not take out."""
    text = "Ended without a degree"
    bring(app, job("B.Sc. Informatics", "2018-10", "2021-03", kind="education", text=text))
    assert "Studies: ended 2021\n" in shown(app) and shown(app).count(text) == 1


def test_the_person_says_the_level_that_a_title_leaves_open(app):
    """A title says none, and no program can say it for them."""
    career = app.state.career
    _, plain = bring(
        app, job("Senior Developer", "2026-01"), job("Developer", "2022-01", "2025-12")
    )
    said = EntryUpdate(expected_version=1, metadata={"job_level": "mid"})
    with acting_as(AGENT), pytest.raises(DomainError) as refused:
        career.update_entry(plain["id"], said)
    assert refused.value.status == 403
    with acting_as(OWNER):
        career.update_entry(plain["id"], said)
    told = shown(app)
    assert "level senior" not in told
    assert "regular work, level mid, 2022-01 until 2025-12" in told
    with acting_as(OWNER):
        none = EntryUpdate(expected_version=1, metadata={"job_level": "none"})
        career.update_entry(plain["id"], none.model_copy(update={"expected_version": 2}))
    assert "level" not in shown(app)
    with pytest.raises(ValueError, match="job_level is"):
        EntryUpdate(expected_version=2, metadata={"job_level": "wizard"})


def test_every_line_has_a_number(app):
    """Counted without the empty lines, and the same each time."""
    bring(app, *MARA)
    with app.state.workspace.db.connect() as conn:
        first, again = view(conn)["text"], view(conn)["text"]
    assert first == again
    lines = [line for line in first.split("\n") if line]
    assert [int(line.split(" ", 1)[0]) for line in lines] == list(range(1, len(lines) + 1))
    assert "\n\n10 Positions, the newest first\n\n11 Senior Software Engineer" in first


def test_name_fields_stay_out_and_the_words_of_the_person_go(app):
    """No sentence is searched for an employer: the person reads the text before it goes."""
    describe(app)
    bring(
        app,
        job(
            "Nurse at Lindkranz",
            "2024-01",
            at="Lindkranz Klinik GmbH",
            skills=["Wound care", "mara@example.org"],
            text="Runs the ward at Lindkranz. Led by Mara Vogtland, +49 89 5550198.",
        ),
        job("Fenchel, a shift planner", "2022", at="Oberfeld eV", kind="project"),
        job("First aid", "2021", at="Mondkern Academy", kind="course"),
        job("B.Sc. Nursing", "2015", "2018", at="University of Farnau", kind="education"),
    )
    told = shown(app)
    for line in ("Nurse at Lindkranz", "Fenchel, a shift planner", "First aid", "B.Sc. Nursing"):
        assert f"\n{line}\n" in told
    assert "\n- Runs the ward at Lindkranz. Led by , .\nSkills: Wound care\n" in told
    for private in ("Klinik", "Oberfeld", "Mondkern", "Farnau", "Vogtland", "mara@", "5550198"):
        assert private not in told


def test_languages_stand_as_the_person_wrote_them(app):
    """No level is read out of the words, and a ticked language is named once."""
    with acting_as(OWNER):
        app.state.preferences.update_settings(
            SettingsUpdate(expected_version=0, spoken_languages=["de", "fr"])
        )
    bring(
        app,
        job("German", at="", kind="language", text="Enough for a night shift"),
        job("Swiss dialects", at="", kind="language"),
    )
    assert "Languages: German, Enough for a night shift; Swiss dialects; French" in shown(app)


def test_an_empty_cv_says_nothing(app):
    assert shown(app) == ""


def test_the_same_cv_gives_the_same_text(app):
    """Only a new month changes it, so that a provider can keep what it has read."""
    bring(app, *MARA)
    with app.state.workspace.db.connect() as conn:
        first, last, next_month = (
            background(conn, day).lines
            for day in (date(2026, 12, 1), date(2026, 12, 31), date(2027, 1, 1))
        )
    assert first == last != next_month


def test_a_line_that_the_person_takes_out_stays_out(app):
    """Also after it changed, and Profile keeps it. The numbers of the others stay."""
    entry = job("Engineer", "2024-01", text="Runs the platform.")
    entry["highlights"] = ["Moved the data of Oberfeld", "Wrote the guide"]
    bring(app, entry)
    db, career = app.state.workspace.db, app.state.career
    with acting_as(OWNER), db.transaction() as conn:
        before = view(conn)
        line = next(line for line in before["lines"] if "Oberfeld" in line["text"])
        assert take_out(conn, {line["id"]})
        after = view(conn)
        assert not take_out(conn, {line["id"]})
    assert after["text"] == before["text"].replace(line["text"] + "\n", "")
    assert "Oberfeld" in career.get_highlight(line["id"])["text"]
    with acting_as(OWNER):
        career.update_highlight(
            line["id"], HighlightUpdate(expected_version=1, text="Moved Oberfeld", approved=True)
        )
    assert "Oberfeld" not in shown(app)
    with db.transaction() as conn:
        assert take_out(conn, set())
        assert "Moved Oberfeld" in view(conn)["text"]


def test_the_same_words_brought_in_again_are_another_version(app):
    """They are other lines, and their ticks are open again."""
    entry = job("Engineer", "2024-01", text="Runs the platform.")
    (first,) = bring(app, entry)
    db = app.state.workspace.db
    with db.connect() as conn:
        _, read = versions(conn)
    db.execute("DELETE FROM knowledge")
    (second,) = bring(app, entry)
    with acting_as(OWNER), db.transaction() as conn:
        assert versions(conn)[1] != read
        with pytest.raises(DomainError) as refused:
            take_out(conn, {first["id"]})
        assert refused.value.code == "unknown_line"
        assert take_out(conn, {second["id"]})


def test_only_the_owner_sees_which_jobs_need_a_check_before_they_count(app, client):
    """An import counts until it is edited, then again after the owner checks it."""
    career = app.state.career
    past, senior = bring(
        app, job("Engineer", "2018-01", "2020-12"), job("Senior engineer", "2021-01", "2021-12")
    )

    def waiting():
        """The names in Profile and on the permission sheet must agree."""
        entries = career.list_entries(summary=False)["items"]
        jobs = [item["id"] for item in entries if item["needs_check"]]
        sheet = client.get("/api/v1/career/background").json()
        assert jobs == [item["entry"]["id"] for item in sheet["waiting"]]
        return sheet

    assert "4.0 years" in waiting()["text"]
    with acting_as(AGENT):
        edited = career.update_entry(
            senior["id"], EntryUpdate(expected_version=senior["version"], narrative="Led a team.")
        )
        assert "needs_check" not in career.list_entries(summary=False)["items"][0]
    sheet = waiting()
    assert "3.0 years" in sheet["text"] and "senior" not in sheet["text"].lower()
    assert "Led a team." not in sheet["text"] and "Example Works" not in sheet["text"]
    missing = sheet["waiting"][0]["entry"]
    assert missing["version"] == edited["version"] and missing["narrative"] == "Led a team."
    review(career, "entry", edited, "visible", True)
    assert "4.0 years" in waiting()["text"]
    review(career, "entry", career.get_entry(senior["id"]), "visible", False)
    assert waiting()["waiting"][0]["entry"]["id"] == senior["id"]
    review(career, "entry", past, "hidden", False)
    assert len(waiting()["waiting"]) == 1


def left_out(client):
    """What Profile marks as waiting for a check, which has to be what the sheet names."""
    entries, lines = (
        [
            item["id"]
            for item in client.get(f"/api/v1/career/{path}?summary=false").json()["items"]
            if item["needs_check"]
        ]
        for path in ("entries", "highlights")
    )
    waiting = client.get("/api/v1/career/background").json()["waiting"]
    assert entries == [one["entry"]["id"] for one in waiting if one["entry"]["needs_check"]]
    assert sorted(lines) == sorted(line["id"] for one in waiting for line in one["lines"])
    return {*entries, *lines}


WAYS = {
    "changed": lambda career, entry: career.update_entry(
        entry["id"], EntryUpdate(expected_version=entry["version"], narrative="B1")
    ),
    "other skills": lambda career, entry: career.update_entry(
        entry["id"], EntryUpdate(expected_version=entry["version"], skills=["Welding"])
    ),
    "check taken back": lambda career, entry: (
        review(career, "entry", entry, "visible", True),
        review(career, "entry", career.get_entry(entry["id"]), "visible", False),
    ),
    "from a program": None,
}


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize(
    "kind", ["experience", "project", "education", "course", "skill", "language", "award"]
)
def test_an_entry_that_waits_for_a_check_is_named_and_goes_after_it(app, client, kind, way):
    """Whatever kind it is and however it fell out, one yes brings it back."""
    career = app.state.career
    new = job("Welding, Dutch", "2024-01", kind=kind, skills=["Welding"])
    if way == "from a program":
        with acting_as(AGENT):
            entry = career.create_entry(EntryCreate(**new))
    else:
        (entry,) = bring(app, new | {"skills": ["Turning"]})
        assert not left_out(client) and "Turning" in shown(app)
        with acting_as(OWNER):
            WAYS[way](career, entry)
    assert left_out(client) == {entry["id"]}
    assert not shown(app)
    with acting_as(OWNER):
        entry = career.get_entry(entry["id"])
        assert entry["needs_check"]
        review(career, "entry", entry, "visible", True)
    assert not left_out(client)
    assert shown(app)


LINE_WAYS = {
    "changed": {"text": "Cut the time by 60 percent"},
    "moved": {"position": 5},
    "always in a CV": {"always_include": True},
    "metadata": {"metadata": {"source": "paper"}},
}


@pytest.mark.parametrize("way", [*LINE_WAYS, "check taken back", "from a program"])
@pytest.mark.parametrize("kind", ["experience", "project", "education", "course"])
def test_a_line_that_waits_for_a_check_is_named_and_needs_its_own_yes(app, client, kind, way):
    """Its entry goes without it, and a yes for the entry alone does not bring it back."""
    career = app.state.career
    (entry,) = bring(app, job("Fitter", "2024-01", kind=kind) | {"highlights": ["Cut the time"]})
    (line,) = career.list_highlights(summary=False)["items"]
    assert not left_out(client) and "Cut the time" in shown(app)
    with acting_as(OWNER):
        if way == "check taken back":
            review(career, "highlight", line, "visible", True)
            assert not left_out(client)
            line = career.get_highlight(line["id"])
            review(career, "highlight", line, "visible", False)
        elif way in LINE_WAYS:
            change = HighlightUpdate(expected_version=line["version"], **LINE_WAYS[way])
            line = career.update_highlight(line["id"], change)
    if way == "from a program":
        with acting_as(AGENT):
            line = career.create_highlight(
                HighlightCreate(career_id=entry["id"], text="Trained two people")
            )
            assert "needs_check" not in career.list_highlights(summary=False)["items"][0]
    assert left_out(client) == {line["id"]}
    text = "Trained two people" if way == "from a program" else "Cut the time"
    assert text not in shown(app)
    with acting_as(OWNER):
        review(career, "entry", career.get_entry(entry["id"]), "visible", True)
        assert left_out(client) == {line["id"]} and text not in shown(app)
        review(career, "highlight", career.get_highlight(line["id"]), "visible", True)
    assert not left_out(client) and text in shown(app)


def test_what_no_check_would_bring_back_is_not_said_to_wait_for_one(app, client):
    """Hidden, ask first, a kind that never goes, and an owner's change to a checked fact."""
    career = app.state.career
    entries = bring(
        app,
        job("Award", "2020", kind="award"),
        job("Hidden", "2020-01") | {"highlights": ["Never shown"]},
        job("Asked", "2020-01") | {"highlights": ["Ask before"]},
        job("Checked", "2020-01"),
    )
    with acting_as(OWNER):
        for entry, visibility, checked in zip(
            entries,
            ("visible", "hidden", "ask", "visible"),
            (False, False, False, True),
            strict=True,
        ):
            if checked:
                review(career, "entry", entry, visibility, True)
            else:
                review(career, "entry", entry, visibility, False)
            entry = career.get_entry(entry["id"])
            change = EntryUpdate(expected_version=entry["version"], narrative="Other words")
            career.update_entry(entry["id"], change)
        for line in career.list_highlights(summary=False)["items"]:
            change = HighlightUpdate(expected_version=line["version"], text="Other words")
            career.update_highlight(line["id"], change)
    assert not left_out(client)
    assert "Other words" in shown(app)


def test_volunteering_has_its_own_time_skills_and_no_level(app):
    """The kind chosen for a job takes precedence over its title."""
    bring(
        app,
        job("Engineer", "2018-01", "2024-12", skills=["Python"]),
        job("Intern", "2025-01", "2025-06"),
        job("Senior instructor", "2025-10", skills=["Python", "Welding"])
        | {"metadata": {"employment_kind": "volunteer"}},
    )
    facts = count(app)
    assert facts.work.months == 84
    assert facts.early.months == 6
    assert next(entry for entry in facts.entries if entry.use == "volunteer").level is None
    text = shown(app)
    assert "Volunteering: 1.3 years" in text
    assert "volunteer, 2025-10 until now" in text
    assert "Senior instructor, at a company" not in text
    assert "volunteering 1.3 years, now" in text
    assert "Skills used in volunteering, not in regular work: Welding" in text


@pytest.mark.parametrize("kind", ["work", "internship"])
def test_job_project_skills_follow_the_checked_job_but_keep_their_dates(app, kind):
    """The project adds skill evidence without adding a job or revealing a withheld job."""
    career = app.state.career
    with acting_as(OWNER):
        parent = career.create_entry(
            EntryCreate(
                **job("Designer", "2022-01", "2024-12", skills=["Drawing"]),
                metadata={"employment_kind": kind},
            )
        )
        project = career.create_entry(
            EntryCreate(
                **job(
                    "Transit map", "2023-01", "2023-12", kind="project", skills=["Drawing", "QGIS"]
                ),
                job_id=parent["id"],
            )
        )
        review(career, "entry", project, "visible", True)
        assert "Skills used" not in shown(app)
        review(career, "entry", parent, "visible", True)
        facts = count(app)
        assert (facts.work if kind == "work" else facts.early).months == 36
        assert {s.name: s.used[kind].months for s in facts.skills} == {"Drawing": 36, "QGIS": 12}
        text = shown(app)
        assert "QGIS (1.0 years, until 2023)" in text and "own projects" not in text
        review(career, "entry", career.get_entry(parent["id"]), "hidden", True)
        text = shown(app)
        assert "Skills: Drawing, QGIS" in text
        assert "Designer" not in text and "Skills used" not in text
