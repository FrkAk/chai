"""One job that was typed once for each of its projects."""

from datetime import date

import pytest

from chai.actors import OWNER, acting_as
from chai.career import EntryUpdate
from chai.career.counted import counted
from chai.career.models import JobProjects
from chai.career.profile_organization import join, undo_join
from chai.errors import DomainError
from preparation_fixtures import career_entry, highlight

TITLE = "Automation engineer"
PRESS = {"kind": "period", "start": "2022-09", "end": "2024-12"}
BOTTLES = {"kind": "period", "start": "2021-03", "end": "2022-08"}


def work(ws, dates, title=TITLE, *, at="Elm Works", **fields):
    """A checked job at the invented employer, unless ``fields`` say something else."""
    return career_entry(ws.career, title, organization=at, dates=dates, **fields)


def asked(ws):
    """The entries that may be one job, newest first in each group."""
    groups = {}
    for row in ws.career.list_entries(summary=False)["items"]:
        if job := row.get("same_job"):
            groups.setdefault(job, []).append(row["id"])
    return list(groups.values())


def answer(ws, names):
    """The press of the person, with the versions of the entries as they are now."""
    return JobProjects(
        items=[
            {
                "career_id": key,
                "expected_version": ws.career.get_entry(key)["version"],
                "title": name,
            }
            for key, name in names.items()
        ]
    )


def kept(ws, *tables):
    """Everything stored, without what each write counts up."""
    return {
        table: {
            row["id"]: {k: v for k, v in dict(row).items() if k not in ("version", "updated_at")}
            for row in ws.db.all(f"SELECT * FROM {table}")
        }
        for table in tables
    }


@pytest.fixture
def ws(app):
    """The owner's workspace."""
    with acting_as(OWNER):
        yield app.state.workspace


@pytest.fixture
def typed(ws):
    """Two entries with everything that can hang on one, and the project under the older."""
    press = work(ws, PRESS, skills=["Beckhoff"], narrative="Packing lines.", at="Elm Works GmbH")
    bottles = work(
        ws,
        BOTTLES,
        skills=["Siemens"],
        title=TITLE.upper(),
        metadata={"location": "Kassel", "job_level": "mid", "note": "Hall 2"},
    )
    under = career_entry(ws.career, "Label printer", kind="project", job_id=bottles)
    highlight(ws.career, press, "Put six packing lines on one control system.", always_include=True)
    highlight(
        ws.career,
        bottles,
        "Brought a bottling line into service.",
        verified=False,
        cv_source={"1": "Bottling line"},
    )
    ws.db.execute("INSERT INTO blobs VALUES ('sample',x'00',1)")
    ws.db.execute(
        "INSERT INTO files(id,sha256,name,size,knowledge_id,created_at) "
        "VALUES ('f','sample','line.pdf',1,?,'now')",
        (bottles,),
    )
    return press, bottles, under


def test_one_press_makes_one_job_and_undo_brings_every_entry_back(ws, typed):
    """Lines, skills, files, stars and checks never leave their entry, in either direction."""
    press, bottles, _ = typed
    before = kept(ws, "knowledge", "claims", "files")
    assert asked(ws) == [[press, bottles]]

    job = join(ws, answer(ws, {press: "One control system", bottles: "New bottling line"}))
    assert (job["kind"], job["title"], job["organization"]) == (
        "experience",
        TITLE,
        "Elm Works GmbH",
    )
    assert (job["dates"]["start"], job["dates"]["end"]) == ("2021-03", "2024-12")
    assert job["verified"] and job["metadata"] == {"location": "Kassel", "job_level": "mid"}
    assert kept(ws, "claims", "files") == {k: before[k] for k in ("claims", "files")}
    first, second, older = (ws.career.get_entry(key) for key in typed)
    assert [(row["kind"], row["title"], row["job_id"]) for row in (first, second, older)] == [
        ("project", "One control system", job["id"]),
        ("project", "New bottling line", job["id"]),
        ("project", "Label printer", job["id"]),
    ]
    assert first["skills"] == ["Beckhoff"] and first["narrative"] == "Packing lines."
    assert first["verified"] and first["organization"] == ""
    # The job has the newest spelling of the employer, so the other one stays where it was.
    assert second["organization"] == "Elm Works" and second["metadata"] == {"note": "Hall 2"}
    assert not asked(ws)

    assert undo_join(ws, job["id"]) == {"undone": True}
    assert kept(ws, "knowledge", "claims", "files") == before
    assert asked(ws) == [[press, bottles]]
    with pytest.raises(DomainError, match="changed"):
        undo_join(ws, job["id"])


def test_a_job_is_checked_only_if_all_its_entries_were(ws):
    """An unchecked entry stays unchecked and leaves its new job to be checked."""
    press, bottles = work(ws, PRESS), work(ws, BOTTLES, verified=False)
    job = join(ws, answer(ws, {press: "One control system", bottles: "New bottling line"}))
    assert not job["verified"]
    assert ws.career.get_entry(press)["verified"]
    assert not ws.career.get_entry(bottles)["verified"]
    undo_join(ws, job["id"])
    assert ws.career.get_entry(press)["verified"]
    assert not ws.career.get_entry(bottles)["verified"]


@pytest.mark.parametrize("newer", ["Kassel", {"city": "Kassel"}])
def test_places_that_differ_stay_with_their_projects(ws, newer):
    """Nobody said where the whole job was."""
    press = work(ws, PRESS, metadata={"location": newer})
    bottles = work(ws, BOTTLES, metadata={"location": "Bonn"})
    job = join(ws, answer(ws, {press: "One control system", bottles: "New bottling line"}))
    assert job["metadata"] == {}
    places = [ws.career.get_entry(key)["metadata"]["location"] for key in (press, bottles)]
    assert places == [newer, "Bonn"]


@pytest.mark.parametrize("meanwhile", ["changed", "added"])
def test_an_entry_changed_elsewhere_stops_the_whole_step(ws, typed, meanwhile):
    """Neither an old version nor a part of the entries moves anything."""
    press, bottles, _ = typed
    old = answer(ws, {press: "One control system", bottles: "New bottling line"})
    if meanwhile == "changed":
        version = ws.career.get_entry(bottles)["version"]
        edit = EntryUpdate(expected_version=version, narrative="Two lines.")
        ws.career.update_entry(bottles, edit)
    else:
        work(ws, {"kind": "period", "start": "2020", "end": "2021-02"})
    before = kept(ws, "knowledge", "claims", "files", "events")
    with pytest.raises(DomainError) as refused:
        join(ws, old)
    assert refused.value.status == 409
    assert kept(ws, "knowledge", "claims", "files", "events") == before


def test_undo_never_drops_what_came_after_the_press(ws, typed):
    """A line written under the new job would go with it, so the job stays."""
    press, bottles, _ = typed
    job = join(ws, answer(ws, {press: "One control system", bottles: "New bottling line"}))
    highlight(ws.career, job["id"], "Led both lines.")
    before = kept(ws, "knowledge", "claims", "files")
    with pytest.raises(DomainError, match="changed"):
        undo_join(ws, job["id"])
    assert kept(ws, "knowledge", "claims", "files") == before


def test_deleting_an_entry_for_good_also_forgets_the_way_back(ws, typed):
    """The way back holds words of the entries."""
    press, bottles, _ = typed
    join(ws, answer(ws, {press: "One control system", bottles: "New bottling line"}))
    assert ws.db.one("SELECT 1 FROM settings WHERE instr(data,?)", (TITLE.upper(),))
    ws.career.delete_entry(bottles, ws.career.get_entry(bottles)["version"])
    assert not ws.db.one("SELECT 1 FROM settings WHERE instr(data,?)", (TITLE.upper(),))


def test_the_years_of_one_job_count_once(ws):
    """The projects lie inside the job and add nothing to its time."""
    press = work(ws, PRESS, skills=["Siemens"])
    bottles = work(ws, BOTTLES, skills=["Siemens"])

    def count():
        """The time in regular work, and with the one skill."""
        with ws.db.connect() as conn:
            found = counted(conn, date(2026, 12, 26))
        return found.work, found.skills

    before = count()
    assert before[0].months == 46
    join(ws, answer(ws, {press: "One control system", bottles: "New bottling line"}))
    assert count() == before


@pytest.mark.parametrize(
    ("newer", "older", "question"),
    [
        ({}, {"title": f"  {TITLE.upper()} "}, True),
        ({"metadata": {"job_level": "senior"}}, {}, True),
        ({}, {"title": "Automation technician"}, False),
        ({}, {"at": "Birch Works"}, False),
        ({}, {"dates": {"kind": "period", "start": "2021-03", "end": "2022-06"}}, False),
        ({"separate": True}, {}, False),
        ({}, {"metadata": {"employment_kind": "internship"}}, False),
        (
            {"metadata": {"job_level": "senior"}},
            {"metadata": {"job_level": "junior"}},
            False,
        ),
        ({}, {"visibility": "ask"}, False),
        ({"visibility": "hidden"}, {"visibility": "hidden"}, False),
    ],
)
def test_only_one_title_without_a_break_may_be_one_job(ws, newer, older, question):
    """What the person already told apart is not asked about."""
    work(ws, **{"dates": PRESS} | newer)
    work(ws, **{"dates": BOTTLES} | older)
    assert len(asked(ws)) == question


def test_two_times_under_one_title_around_another_job_are_not_one(ws):
    """The employer's period has no break, but the title does."""
    work(ws, PRESS)
    work(ws, BOTTLES, title="Shift lead")
    work(ws, {"kind": "period", "start": "2019", "end": "2021-02"})
    rows = ws.career.list_entries(summary=False)["items"]
    assert len({row["employer_block"] for row in rows}) == 1
    assert not asked(ws)
