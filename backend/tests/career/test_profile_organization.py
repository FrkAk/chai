"""One private rehearsal of an owner's decision, without a model or a route."""

from pathlib import Path

import pytest

from chai.actors import acting_as, token_actor
from chai.career import EntryUpdate
from chai.career.profile_chat import preview
from chai.career.profile_decisions import compare
from chai.career.profile_organization import checked, decide, undo
from chai.desk import profile_chat
from chai.errors import DomainError
from chai.store import chats
from chai.store.operations import backup_file_for
from preparation_fixtures import career_entry, highlight

from .test_profile_chat import shown, turn
from .test_profile_decisions import TEMPLATE, owner  # noqa: F401


def propose(ws, **changes):
    """Keep an invented answer with the exact labels the service gave it."""
    with ws.db.transaction() as conn:
        material = preview(conn, "I joined River Works.", template=TEMPLATE, demands="")
        proposal = {"quotes": [], "entries": [], "facts": [], "skills": [], "hide": []} | changes
        parts = [material.sources | {"generation": 0}, checked(proposal, material, [])]
        chats.save_settings(conn, None, {"turn": 1})
        chats.reserve(
            conn, None, "a", text="Help.", as_sent="Help.", provider="claude", model="sonnet"
        )
        chats.release(conn, None, "a")
        chats.delivered(conn, None, "a")
        chats.save(
            conn, None, "a", state="complete", text="Here.", as_sent="Here.", code=None, parts=parts
        )


def test_one_press_splits_a_project_into_jobs_and_undo_keeps_the_evidence(owner):  # noqa: F811
    """Preview is reversible, and the original fact keeps its id, star and CV lines."""
    ws, request = owner
    career = ws.career
    old = career_entry(
        career,
        "Support",
        kind="project",
        skills=["SQL", "Go"],
        metadata={"note": "Local", "location": {"city": "Bonn"}},
    )
    fact = highlight(
        career, old, "Repaired pumps.", always_include=True, cv_source={"1": "Repaired pumps."}
    )
    propose(
        ws,
        quotes=[{"message": 1, "text": "River Works"}],
        entries=[
            {
                "ref": "E1",
                "kind": "experience",
                "organization": "River Works",
                "title": "Technician",
                "employment_kind": "internship",
                "job_level": "junior",
                "place": "Bonn",
                "narrative": "Repaired motors.",
                "dates": {"kind": "period", "start": "2021", "end": "2022"},
            },
            {
                "ref": "new:lead",
                "kind": "experience",
                "title": "Lead",
                "organization": "River Works",
            },
        ],
        skills=[{"source": "S2", "to": "new:lead"}, {"to": "E1", "text": "Linux"}],
        facts=[{"source": "F1", "to": "new:lead"}, {"to": "E1", "text": "Inspected motors."}],
    )
    events = ws.db.all("SELECT * FROM events")
    plan = decide(ws, request, "a")
    assert len(plan["before"]) == 1 and len(plan["after"]) == 2
    assert plan["after"][old]["skills"] == ["SQL", "Linux"]
    assert ws.db.all("SELECT * FROM events") == events
    assert career.get_entry(old)["kind"] == "project"
    with pytest.raises(DomainError, match="not found"):
        compare(ws, request, "a", 0)
    assert decide(ws, request, "a", plan["digest"]) == {"saved": True}
    job = career.get_entry(old)
    assert job["title"] == "Technician" and job["kind"] == "experience"
    assert job["dates"]["start"] == "2021" and job["narrative"] == "Repaired motors."
    assert job["metadata"] == {
        "note": "Local",
        "location": "Bonn",
        "employment_kind": "internship",
        "job_level": "junior",
    }
    moved = career.get_highlight(fact)
    assert moved["always_include"] and moved["cv_source"] == {"1": "Repaired pumps."}
    lead = moved["career_id"]
    assert career.get_entry(lead)["skills"] == ["Go"]
    with pytest.raises(DomainError):
        decide(ws, request, "a", plan["digest"])
    undo(ws, request, "a")
    assert career.get_entry(lead)["visibility"] == "hidden"
    restored = career.get_entry(old)
    assert restored["kind"] == "project" and restored["title"] == "Support"
    assert restored["metadata"] == {"note": "Local", "location": {"city": "Bonn"}}
    assert restored["skills"] == ["SQL", "Go"] and restored["dates"] is None
    assert career.get_highlight(fact)["career_id"] == old
    with pytest.raises(DomainError):
        undo(ws, request, "a")


def test_a_join_moves_only_the_selected_facts_and_undo_restores_both_jobs(app, owner):  # noqa: F811
    """A join is a transfer and a hide, never a permanent deletion."""
    ws, request = owner
    first = career_entry(ws.career, "Mechanic", skills=["Brazing"])
    second = career_entry(ws.career, "Foreman")
    line = highlight(ws.career, first, "Fixed pumps.")
    other = highlight(ws.career, second, "Checked valves.")
    propose(
        ws,
        facts=[{"source": "F1", "to": "E2", "text": "Repaired pumps."}],
        skills=[{"source": "S1", "to": "E2"}],
        hide=["E1", "F2"],
    )
    plan = decide(ws, request, "a")
    decide(ws, request, "a", plan["digest"])
    assert ws.career.get_entry(first)["visibility"] == "hidden"
    assert ws.career.get_entry(second)["skills"] == ["Brazing"]
    assert ws.career.get_highlight(line)["career_id"] == second
    assert ws.career.get_highlight(other)["visibility"] == "hidden"
    assert "Here." in shown(app).sent
    undo(ws, request, "a")
    assert ws.career.get_entry(first)["visibility"] == "visible"
    assert ws.career.get_highlight(line)["text"] == "Fixed pumps."
    assert ws.career.get_highlight(other)["visibility"] == "visible"


def test_another_window_and_a_scoped_token_cannot_accept_or_undo(owner):  # noqa: F811
    """Adding a child invalidates the displayed comparison even if the entry version stands."""
    ws, request = owner
    key = career_entry(ws.career, "Developer", skills=["SQL"])
    propose(
        ws,
        entries=[{"ref": "new:tools", "kind": "skill", "title": "Tools"}],
        skills=[{"source": "S1", "to": "new:tools"}],
    )
    plan = decide(ws, request, "a")
    highlight(ws.career, key, "Maintained tools.")
    with pytest.raises(DomainError) as stale:
        decide(ws, request, "a", plan["digest"])
    assert stale.value.status == 409
    current = decide(ws, request, "a")
    with acting_as(token_actor("t", "Example", "agent")), pytest.raises(DomainError) as denied:
        decide(ws, request, "a", current["digest"])
    assert denied.value.status == 403
    decide(ws, request, "a", current["digest"])
    assert ws.career.get_entry(key)["skills"] == ["SQL"]
    ws.career.update_entry(key, EntryUpdate(expected_version=2, title="Programmer"))
    with pytest.raises(DomainError) as stale:
        undo(ws, request, "a")
    assert stale.value.status == 409
    assert ws.career.get_entry(key)["title"] == "Programmer"


@pytest.mark.parametrize(
    "changes",
    [
        {"entries": [{"ref": "E9", "title": "Missing"}]},
        {"entries": [{"ref": "E1", "title": "lee@example.org"}]},
        {"entries": [{"ref": "E1", "metadata": {"origin": "other"}}]},
        {"facts": [{"to": "E1", "text": "More."}, {"to": "new:unknown", "text": "No."}]},
        {"facts": [{"source": "F1", "to": "E1"}], "hide": ["F1"]},
        {"skills": [{"source": "S1", "to": "E1"}, {"source": "S1", "to": "E1"}]},
        {"quotes": [{"message": 1, "text": "No evidence"}], "hide": ["E1"]},
        {"hide": ["S1"]},
    ],
)
def test_bad_answers_do_not_reach_comparison(owner, changes):  # noqa: F811
    """Only supplied labels and exact quotes are eligible."""
    ws, _ = owner
    key = career_entry(ws.career, "Developer", skills=["SQL"])
    highlight(ws.career, key, "Built tools.")
    with pytest.raises(ValueError):
        propose(ws, **changes)


def test_a_late_error_leaves_no_partial_entry_or_history(owner):  # noqa: F811
    """A refused fact rolls back the new entry and its approval."""
    ws, request = owner
    propose(
        ws,
        entries=[{"ref": "new:list", "kind": "skill", "title": "Tools"}],
        facts=[{"to": "new:list", "text": "Built tools."}],
    )
    events = ws.db.all("SELECT * FROM events")
    with pytest.raises(DomainError, match="visible entry"):
        decide(ws, request, "a")
    assert not ws.db.one("SELECT 1 FROM knowledge")
    assert ws.db.all("SELECT * FROM events") == events


def test_undo_restores_review_and_visibility_without_touching_unrelated_metadata(app, owner):  # noqa: F811
    """A deliberate withdrawal only lasts until the owner takes the proposal back."""
    ws, request = owner
    key = career_entry(ws.career, "Teacher", metadata={"job_level": "lead", "note": "Local"})
    line = highlight(ws.career, key, "Taught classes.")
    propose(
        ws,
        entries=[{"ref": "E1", "kind": "course", "verified": False, "visibility": "ask"}],
        facts=[{"source": "F1", "to": "E1", "approved": False}],
    )
    plan = decide(ws, request, "a")
    decide(ws, request, "a", plan["digest"])
    assert not ws.career.get_entry(key)["verified"]
    assert ws.career.get_entry(key)["metadata"] == {"note": "Local"}
    assert not ws.career.get_highlight(line)["approved"]
    assert "Here." in shown(app).sent
    undo(ws, request, "a")
    restored = ws.career.get_entry(key)
    assert restored["verified"] and restored["visibility"] == "visible"
    assert restored["metadata"] == {"job_level": "lead", "note": "Local"}
    assert ws.career.get_highlight(line)["approved"]


@pytest.mark.parametrize("keep", ["both", "job", "lines"])
def test_profile_orders_entries_and_each_choice_keeps_its_line_order(owner, keep):  # noqa: F811
    """Unrelated edits leave the comparison usable. Only linked lines move together."""
    ws, request = owner
    job = career_entry(ws.career, "Designer", position=10)
    other = career_entry(ws.career, "Surveyor", position=30)
    highlight(ws.career, job, "Sketch plans", position=10)
    highlight(ws.career, other, "Draw maps", position=3)
    highlight(ws.career, job, "Check roads", position=20)
    school = career_entry(ws.career, "College", kind="education", visibility="hidden")
    propose(
        ws,
        entries=[{"ref": "new:job", "kind": "experience", "title": "Painter"}],
        facts=[
            {"source": "F3", "to": "E1", "position": 2},
            {"to": "E1", "text": "Color maps", "position": 15},
        ],
    )
    plan = decide(ws, request, "a")
    group = next(row["group"] for row in plan["rows"] if row["key"] == job)
    destination = plan["after"][job]
    shown = [f["text"] for f in destination["facts"].values()]
    assert shown == ["Draw maps", "Sketch plans", "Color maps", "Check roads"]
    ws.career.update_entry(school, EntryUpdate(expected_version=2, title="Academy"))
    highlight(ws.career, school, "Studied surveying.")
    career_entry(ws.career, "Engineer", dates={"kind": "single", "start": "2020"})
    omit = {"both": [], "lines": ["new:job"], "job": [group, "fact:1"]}[keep]
    decide(ws, request, "a", plan["digest"], omit)
    jobs = ws.career.list_entries(kind="experience")["items"]
    assert [e["title"] for e in jobs] == ["Engineer", "Designer", "Surveyor"] + (
        ["Painter"] if keep != "lines" else []
    )
    assert [ws.career.get_entry(key)["position"] for key in (job, other)] == [10, 30]
    lines = ws.career.list_highlights(career_id=job, summary=False)["items"]
    assert [line["text"] for line in lines] == (
        ["Sketch plans", "Check roads"] if keep == "job" else shown
    )


def test_project_cannot_point_to_another_project(owner):  # noqa: F811
    """A local reference has to name a job, even when both entries are new."""
    ws, request = owner
    propose(
        ws,
        entries=[
            {"ref": "new:p", "kind": "project", "title": "Maps", "job_id": "new:q"},
            {"ref": "new:q", "kind": "project", "title": "Paths"},
        ],
    )
    with pytest.raises(DomainError, match="Choose a job"):
        decide(ws, request, "a")
    assert not ws.db.one("SELECT 1 FROM knowledge")


def test_moving_the_last_skill_hides_the_group_and_undo_restores_it(app, owner):  # noqa: F811
    """A heading never becomes a new skill by accident."""
    ws, request = owner
    group = career_entry(ws.career, "Tools", kind="skill", skills=["Go"])
    job = career_entry(ws.career, "Developer")
    propose(ws, skills=[{"source": "S1", "to": "E2"}])
    plan = decide(ws, request, "a")
    assert plan["after"][group]["visibility"] == "hidden"
    decide(ws, request, "a", plan["digest"])
    assert ws.career.get_entry(job)["skills"] == ["Go"]
    assert "Here." in shown(app).sent
    turn(app, "moved")
    undo(ws, request, "a")
    assert "Answer moved" in shown(app).sent
    assert ws.career.get_entry(group)["visibility"] == "visible"
    assert ws.career.get_entry(group)["skills"] == ["Go"]
    assert ws.career.get_entry(job)["skills"] == []


def test_two_titles_can_stand_apart_and_undo_joins_them_again(owner):  # noqa: F811
    """Separate the two roles, then undo and check the original block."""
    ws, request = owner
    company = "River Works"
    career_entry(
        ws.career,
        "Developer",
        organization=company,
        dates={"kind": "period", "start": "2021", "end": "2022"},
    )
    b = career_entry(
        ws.career,
        "Lead",
        organization=company,
        dates={"kind": "period", "start": "2023", "current": True},
    )

    def grouped():
        """Count linked titles."""
        return [r.get("employer_block") for r in ws.career.list_entries(summary=False)["items"]]

    propose(ws, entries=[{"ref": "E1", "separate": True}])
    if "separate" not in EntryUpdate.model_fields:
        with pytest.raises(DomainError, match="Some fields need attention"):
            decide(ws, request, "a")
        return
    assert grouped() == [b, b]
    plan = decide(ws, request, "a")
    decide(ws, request, "a", plan["digest"])
    assert grouped() == [None, None]
    undo(ws, request, "a")
    assert grouped() == [b, b]


def test_a_project_can_follow_a_new_title_and_undo_detaches_it(owner):  # noqa: F811
    """An existing project can be linked to a new title and unlinked on undo."""
    ws, request = owner
    p = career_entry(ws.career, "Map", kind="project")
    propose(
        ws,
        entries=[
            {"ref": "E1", "job_id": "new:job"},
            {"ref": "new:job", "kind": "experience", "title": "Developer"},
        ],
    )
    if "job_id" not in EntryUpdate.model_fields:
        with pytest.raises(DomainError, match="Some fields need attention"):
            decide(ws, request, "a")
        assert ws.career.list_entries()["total"] == 1
        return
    plan = decide(ws, request, "a")
    decide(ws, request, "a", plan["digest"])
    job = ws.career.get_entry(p)["job_id"]
    assert ws.career.get_entry(job)["title"] == "Developer"
    undo(ws, request, "a")
    assert ws.career.get_entry(p)["job_id"] is None


def test_undo_detaches_new_projects_before_reverting_a_job_to_studies(owner):  # noqa: F811
    """A project made in the same decision must not prevent restoring its parent."""
    ws, request = owner
    course = career_entry(ws.career, "Training", kind="course")
    propose(
        ws,
        entries=[
            {"ref": "new:project", "kind": "project", "title": "Mapping", "job_id": "E1"},
            {"ref": "E1", "kind": "experience"},
        ],
    )
    if "job_id" not in EntryUpdate.model_fields:
        with pytest.raises(DomainError, match="Some fields need attention"):
            decide(ws, request, "a")
        return
    plan = decide(ws, request, "a")
    decide(ws, request, "a", plan["digest"])
    undo(ws, request, "a")
    assert ws.career.get_entry(course)["kind"] == "course"
    assert not ws.db.one("SELECT 1 FROM knowledge WHERE job_id IS NOT NULL")


def test_a_project_can_move_before_its_old_job_changes_kind(owner):  # noqa: F811
    """Reassign the project, even when the answer lists its old parent first."""
    ws, request = owner
    original = career_entry(ws.career, "Library")
    project = career_entry(ws.career, "Archive", kind="project")
    if "job_id" in EntryUpdate.model_fields:
        ws.career.update_entry(project, EntryUpdate(expected_version=2, job_id=original))
    propose(
        ws,
        entries=[
            {"ref": "E1", "kind": "course"},
            {"ref": "E2", "job_id": "new:next"},
            {"ref": "new:next", "kind": "experience", "title": "Curator"},
        ],
    )
    if "job_id" not in EntryUpdate.model_fields:
        with pytest.raises(DomainError, match="Some fields need attention"):
            decide(ws, request, "a")
        assert ws.career.get_entry(original)["kind"] == "experience"
        return
    plan = decide(ws, request, "a")
    decide(ws, request, "a", plan["digest"])
    assert ws.career.get_entry(original)["kind"] == "course"
    assert ws.career.get_entry(project)["job_id"] != original
    undo(ws, request, "a")
    assert ws.career.get_entry(original)["kind"] == "experience"
    assert ws.career.get_entry(project)["job_id"] == original


def test_moving_a_last_tag_cannot_hide_other_evidence(owner):  # noqa: F811
    """A checked line from an old CV is not part of moving a tag."""
    ws, request = owner
    group = career_entry(ws.career, "Tools", kind="skill", skills=["Go"])
    line = highlight(ws.career, group, "C++", cv_source={"1": "C++"})
    career_entry(ws.career, "Planner")
    propose(ws, skills=[{"source": "S1", "to": "E2"}])
    with pytest.raises(DomainError, match="group"):
        decide(ws, request, "a")
    assert ws.career.get_entry(group)["visibility"] == "visible"
    assert ws.career.get_highlight(line)["cv_source"] == {"1": "C++"}


def test_a_standalone_skill_cannot_receive_a_tag(owner):  # noqa: F811
    """SQL stays a skill, rather than becoming the heading of a group containing Go."""
    ws, _ = owner
    career_entry(ws.career, "SQL", kind="skill")
    with pytest.raises(ValueError):
        propose(ws, skills=[{"to": "S1", "text": "Go"}])


def test_a_new_link_blocks_hiding_a_job_even_for_undo(owner):  # noqa: F811
    """Undo may not hide the job another window just chose for a project."""
    ws, request = owner
    project = career_entry(ws.career, "Maps", kind="project")
    propose(ws, entries=[{"ref": "new:j", "kind": "experience", "title": "Planner"}])
    plan = decide(ws, request, "a")
    decide(ws, request, "a", plan["digest"])
    job = ws.db.one("SELECT id FROM knowledge WHERE title='Planner'")["id"]
    ws.career.update_entry(project, EntryUpdate(expected_version=2, job_id=job))
    with pytest.raises(DomainError) as stale:
        undo(ws, request, "a")
    assert stale.value.status == 409
    assert ws.career.get_entry(job)["visibility"] == "visible"


def test_a_job_comparison_includes_new_hidden_projects_locally(owner):  # noqa: F811
    """A new link invalidates the comparison without exposing the project to the program."""
    ws, request = owner
    job = career_entry(ws.career, "Planner")
    propose(ws, hide=["E1"])
    plan = decide(ws, request, "a")
    project = career_entry(ws.career, "Maps", kind="project", job_id=job, visibility="hidden")
    with pytest.raises(DomainError) as stale:
        decide(ws, request, "a", plan["digest"])
    assert stale.value.status == 409
    current = decide(ws, request, "a")
    assert current["before"][project]["job_id"] == current["after"][project]["job_id"] == job
    with ws.db.transaction() as conn:
        assert "Maps" not in preview(conn, "Help.", template=TEMPLATE, demands="").sent


def test_a_detach_includes_the_previous_job(owner):  # noqa: F811
    """The owner sees which job the project leaves, even after the link is gone."""
    ws, request = owner
    job = career_entry(ws.career, "Planner")
    project = career_entry(ws.career, "Maps", kind="project", job_id=job)
    propose(ws, entries=[{"ref": "E2", "job_id": None}])
    plan = decide(ws, request, "a")
    assert plan["before"][job] == plan["after"][job]
    assert plan["after"][project]["job_id"] is None
    ws.career.update_entry(job, EntryUpdate(expected_version=2, title="Lead"))
    with pytest.raises(DomainError) as stale:
        decide(ws, request, "a", plan["digest"])
    assert stale.value.status == 409


def test_nulls_keep_required_values_and_empty_text_clears(owner):  # noqa: F811
    """An optional null cannot reach a required field in the save operation."""
    ws, request = owner
    job = career_entry(ws.career, "Planner", organization="River Works", narrative="Maps")
    propose(
        ws,
        entries=[
            {
                "ref": "E1",
                "kind": None,
                "title": None,
                "separate": None,
                "organization": None,
                "narrative": "",
            }
        ],
    )
    plan = decide(ws, request, "a")
    decide(ws, request, "a", plan["digest"])
    saved = ws.career.get_entry(job)
    assert (saved["title"], saved["organization"], saved["narrative"]) == (
        "Planner",
        "River Works",
        "",
    )


@pytest.mark.parametrize("explicit", [False, True])
def test_a_group_with_a_file_needs_an_explicit_hide(owner, explicit):  # noqa: F811
    """Only a separate choice to hide the group can take its file out of sight."""
    ws, request = owner
    group = career_entry(ws.career, "Tools", kind="skill", skills=["Go"])
    career_entry(ws.career, "Planner")
    ws.db.execute("INSERT INTO blobs VALUES ('sample',x'00',1)")
    ws.db.execute(
        "INSERT INTO files(id,sha256,name,size,knowledge_id,created_at) "
        "VALUES ('f','sample','tools.pdf',1,?,'now')",
        (group,),
    )
    propose(ws, skills=[{"source": "S1", "to": "E2"}], hide=["E1"] if explicit else [])
    if not explicit:
        with pytest.raises(DomainError, match="group"):
            decide(ws, request, "a")
        return
    plan = decide(ws, request, "a")
    assert plan["after"][group]["files"] == {"f": "tools.pdf"}
    assert plan["after"][group]["visibility"] == "hidden"
    decide(ws, request, "a", plan["digest"])
    undo(ws, request, "a")
    assert ws.career.get_entry(group)["visibility"] == "visible"


def test_only_facts_accept_a_bounded_position(owner):  # noqa: F811
    """Entry order belongs to Profile, but a proposal can still place a fact."""
    ws, _ = owner
    career_entry(ws.career, "Planner")
    with pytest.raises(ValueError, match="Extra inputs are not permitted"):
        propose(ws, entries=[{"ref": "E1", "position": 90}])
    with pytest.raises(ValueError, match="less than or equal to 1000000"):
        propose(ws, facts=[{"to": "E1", "text": "Drew maps.", "position": 2**63 - 1}])


def test_hidden_positions_after_undo_do_not_block_additions(owner):  # noqa: F811
    """Old workspaces can have hidden entries and facts at SQLite's largest integer."""
    ws, request = owner
    job = career_entry(ws.career, "Planner", position=1_000_000)
    propose(
        ws,
        entries=[{"ref": "new:job", "kind": "experience", "title": "Lead"}],
        facts=[{"to": "E1", "text": "Drew maps.", "position": 1_000_000}],
    )
    plan = decide(ws, request, "a")
    decide(ws, request, "a", plan["digest"])
    undo(ws, request, "a")
    designer = career_entry(ws.career, "Designer")
    measured = highlight(ws.career, job, "Measured sites.")
    assert ws.career.get_entry(designer)["position"] == 1_000_002
    assert ws.career.get_highlight(measured)["position"] == 1_000_001
    ws.db.execute("UPDATE knowledge SET position=? WHERE visibility='hidden'", (2**63 - 1,))
    ws.db.execute("UPDATE claims SET position=? WHERE visibility='hidden'", (2**63 - 1,))
    career_entry(ws.career, "Surveyor")
    highlight(ws.career, job, "Checked drawings.")
    entries = ws.career.list_entries()["items"]
    facts = ws.career.list_highlights(summary=False)["items"]
    assert [row["title"] for row in entries] == ["Planner", "Designer", "Lead", "Surveyor"]
    assert [row["text"] for row in facts] == ["Measured sites.", "Drew maps.", "Checked drawings."]
    assert entries[-1]["position"] == facts[-1]["position"] == 2**63 - 1


def test_undo_restores_the_stored_position_without_the_proposal_limit(owner):  # noqa: F811
    """A previous position is the owner's even when it exceeds the model's limit."""
    ws, request = owner
    job = career_entry(ws.career, "Planner")
    fact = highlight(ws.career, job, "Checked drawings.")
    last = 2**63 - 1
    ws.db.execute("UPDATE knowledge SET position=?", (last,))
    ws.db.execute("UPDATE claims SET position=?", (last,))
    propose(ws, facts=[{"source": "F1", "to": "E1", "text": "Drew maps."}])
    plan = decide(ws, request, "a")
    decide(ws, request, "a", plan["digest"])
    undo(ws, request, "a")
    assert ws.career.get_entry(job)["position"] == last
    restored = ws.career.get_highlight(fact)
    assert restored["position"] == last and restored["text"] == "Checked drawings."


def test_edits_to_an_existing_job_and_project_can_be_kept_apart(owner):  # noqa: F811
    """An existing link does not tie unrelated wording changes together."""
    ws, request = owner
    job = career_entry(ws.career, "Planner")
    project = career_entry(ws.career, "Maps", kind="project", job_id=job)
    propose(ws, entries=[{"ref": "E1", "title": "Lead"}, {"ref": "E2", "title": "Atlas"}])
    plan = decide(ws, request, "a")
    assert not any(row["linked"] for row in plan["rows"])
    decide(ws, request, "a", plan["digest"], [job])
    assert ws.career.get_entry(job)["title"] == "Planner"
    assert ws.career.get_entry(project)["title"] == "Atlas"
    undo(ws, request, "a")
    assert ws.career.get_entry(project)["title"] == "Maps"


def test_one_choice_covers_a_chain_of_moves_but_not_another_edit(owner):  # noqa: F811
    """A group can stay out as a whole. A submitted fragment still fails."""
    ws, request = owner
    job = career_entry(ws.career, "Workshop")
    fact = highlight(ws.career, job, "Maintained pumps.")
    separate = career_entry(ws.career, "Lab")
    propose(
        ws,
        entries=[
            {"ref": "new:job", "kind": "experience", "title": "Engineer"},
            {"ref": "new:project", "kind": "project", "title": "Water", "job_id": "new:job"},
            {"ref": "E2", "title": "Materials lab"},
        ],
        facts=[{"source": "F1", "to": "new:project"}],
    )
    plan = decide(ws, request, "a")
    linked = [row for row in plan["rows"] if row["linked"]]
    assert len(linked) == 3
    group = linked[0]["group"]
    assert group and all(row["group"] == group for row in linked)
    for omit in ([job], [group, separate], ["group:unknown"]):
        with pytest.raises(DomainError):
            decide(ws, request, "a", plan["digest"], omit)
    decide(ws, request, "a", plan["digest"], [group])
    assert ws.career.get_highlight(fact)["career_id"] == job
    assert ws.career.get_entry(separate)["title"] == "Materials lab"
    assert ws.db.one("SELECT count(*) AS n FROM knowledge")["n"] == 2
    undo(ws, request, "a")
    assert ws.career.get_entry(separate)["title"] == "Lab"


def test_comparison_distinguishes_jobs(owner):  # noqa: F811
    """Include unchanged namesakes in the owner's comparison."""
    ws, request = owner
    berlin, munich = [
        career_entry(
            ws.career,
            "Designer",
            organization="Elm",
            metadata={"location": {"city": city}},
            position=pos,
        )
        for city, pos in [("Berlin", 10), ("Munich", 60)]
    ]
    career_entry(ws.career, "Map", kind="project", job_id=berlin)
    propose(ws, entries=[{"ref": "E3", "job_id": "E2"}])
    plan = decide(ws, request, "a")
    project = next(r for r in plan["rows"] if r["after"]["kind"] == "project")
    assert project["before"]["job"]["detail"] == "Berlin"
    assert project["after"]["job"]["detail"] == "Munich"
    assert project["after"]["job"]["id"] == munich


def test_every_organization_field_has_a_comparison(owner):  # noqa: F811
    """Exercise each answer field and check its effect in the owner response."""
    import json
    from pathlib import Path

    from chai.web.interfaces.profile_chat import OrganizationPlan

    ws, request = owner
    job = career_entry(ws.career, "Draft", position=10, skills=["CAD"])
    highlight(ws.career, job, "Draw plans.")
    other = career_entry(ws.career, "Planner", position=20)
    project = career_entry(ws.career, "Map", kind="project")
    dates = {"kind": "period", "start": "2021", "end": "2022", "current": False}
    edit = {
        "ref": "E1",
        "kind": "experience",
        "title": "Designer",
        "organization": "Elm",
        "place": "Berlin",
        "dates": dates,
        "narrative": "Maps.",
        "employment_kind": "work",
        "job_level": "senior",
        "separate": True,
        "verified": False,
        "visibility": "ask",
    }
    form = {
        "quotes": [{"message": 1, "text": "River Works"}],
        "entries": [edit, {"ref": "E3", "job_id": "E1"}],
        "facts": [
            {
                "source": "F1",
                "to": "E3",
                "text": "Draw roads.",
                "proof": None,
                "position": 2,
                "always_include": True,
                "approved": False,
            }
        ],
        "skills": [{"source": "S1", "to": "E3", "text": "Design", "keep_source": True}],
        "hide": ["E2"],
    }
    schema = json.loads(
        (Path(__file__).parents[2] / "chai/cli/profile_chat.schema.json").read_text()
    )
    block = schema["properties"]["organization"]["anyOf"][0]
    assert set(form) == set(block["properties"])
    for part, field in block["properties"].items():
        if ref := field["items"].get("$ref"):
            expected = schema["$defs"][ref.split("/")[-1]]["properties"]
            assert {k for item in form[part] for k in item} == set(expected)
    assert set(dates) == set(schema["$defs"]["CareerDates"]["properties"])
    propose(ws, **form)
    plan = OrganizationPlan.model_validate(decide(ws, request, "a"))
    rows = {r.key: r for r in plan.rows}
    proposed = rows[job].after
    for field in (
        "kind",
        "title",
        "organization",
        "place",
        "narrative",
        "separate",
        "verified",
        "visibility",
    ):
        assert getattr(proposed, field) == edit[field]
    assert proposed.dates.model_dump() == dates
    assert proposed.work == {"employment_kind": "work", "job_level": "senior"}
    assert proposed.skills == ["CAD"] and rows[project].after.skills == ["Design"]
    assert rows[other].after.visibility == "hidden"
    assert rows[project].after.job.id == job
    assert not proposed.facts
    (line,) = rows[project].after.facts.values()
    assert (
        line.text == "Draw roads."
        and line.position == 2
        and line.always_include
        and not line.approved
    )


def test_clearing_profile_erases_the_comparison_and_undo_but_keeps_saved_work(owner):  # noqa: F811
    """Only the old title in the conversation should disappear."""
    ws, request = owner
    marker = "quartzcloudworkshop"
    job = career_entry(ws.career, marker)
    propose(ws, entries=[{"ref": "E1", "title": "Lead"}])
    plan = decide(ws, request, "a")
    assert plan["before"][job]["title"] == marker
    decide(ws, request, "a", plan["digest"])
    with ws.db.connect() as idle:
        idle.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        path = ws.db.path
        assert marker.encode() in path.read_bytes()
        profile_chat.clear(ws, profile_chat.read(ws, request)["version"], request)
        assert not profile_chat.read(ws, request)["messages"]
        assert ws.career.get_entry(job)["title"] == "Lead"
        for file in (
            path,
            path.with_name(path.name + "-wal"),
            path.with_name(path.name + "-shm"),
            Path(backup_file_for(ws)),
        ):
            assert marker.encode() not in file.read_bytes()


def test_moving_a_duplicate_skill_changes_only_its_source(owner):  # noqa: F811
    """A join keeps the destination spelling and never writes an unchanged list."""
    ws, request = owner
    source = career_entry(ws.career, "Design", skills=["sql", "Go"])
    destination = career_entry(ws.career, "Support", skills=["SQL"])
    propose(ws, skills=[{"source": "S1", "to": "E2"}])
    plan = decide(ws, request, "a")
    assert [row["key"] for row in plan["rows"]] == [source]
    decide(ws, request, "a", plan["digest"])
    assert ws.career.get_entry(source)["skills"] == ["Go"]
    assert ws.career.get_entry(destination)["skills"] == ["SQL"]


@pytest.mark.parametrize(
    "change,start,end",
    [({"start": "2019"}, "2019", "2021"), ({"end": "2022"}, "2018", "2022")],
)
def test_a_partial_period_keeps_the_other_end(owner, change, start, end):  # noqa: F811
    """A date edit may omit either endpoint of the existing period."""
    ws, request = owner
    job = career_entry(
        ws.career, "Intern", dates={"kind": "period", "start": "2018", "end": "2021"}
    )
    propose(ws, entries=[{"ref": "E1", "dates": {"kind": "period", **change}}])
    plan = decide(ws, request, "a")
    decide(ws, request, "a", plan["digest"])
    dates = ws.career.get_entry(job)["dates"]
    assert (dates["start"], dates["end"]) == (start, end)


def test_no_period_to_inherit_for_a_new_entry(owner):  # noqa: F811
    """A missing endpoint cannot be invented from another job."""
    ws, _ = owner
    career_entry(ws.career, "Intern", dates={"kind": "period", "start": "2018", "end": "2021"})
    with pytest.raises(ValueError):
        propose(
            ws,
            entries=[
                {
                    "ref": "new:job",
                    "kind": "experience",
                    "title": "New",
                    "dates": {"kind": "period", "start": "2020"},
                }
            ],
        )


def test_each_addition_can_stay_out_of_a_save(owner):  # noqa: F811
    """A local warning and proof travel with the right fact, even on the same job."""
    ws, request = owner
    job = career_entry(ws.career, "Planner")
    highlight(ws.career, job, "Led a team.", visibility="hidden")
    highlight(ws.career, job, "Drew maps.", verified=False)
    proof = {"message": 1, "text": "River Works"}
    propose(
        ws,
        facts=[
            {"to": "E1", "text": text, "proof": proof}
            for text in ("LED  a team.", "Drew maps.", "Joined River Works.")
        ],
        skills=[{"to": "E1", "text": "SQL"}, {"to": "E1", "text": "Go"}],
    )
    plan = decide(ws, request, "a")
    rows = plan["rows"]
    assert len(rows) == 5
    facts = [next(iter(row["after"]["facts"].values())) for row in rows[:3]]
    assert [f["proof"] for f in facts] == [proof] * 3
    assert [f["warning"] for f in facts] == [
        "You hid this fact before",
        "This fact hasn’t been checked yet",
        None,
    ]
    decide(ws, request, "a", plan["digest"], [rows[i]["key"] for i in (0, 1, 3)])
    assert ws.career.get_entry(job)["skills"] == ["Go"]
    assert len(ws.db.all("SELECT id FROM claims WHERE visibility='visible' AND approved")) == 1
    undo(ws, request, "a")
    assert ws.career.get_entry(job)["skills"] == []


def test_standalone_skill_and_its_destination_are_one_choice(owner):  # noqa: F811
    """Omitting the new group must keep the original standalone skill visible."""
    ws, request = owner
    skill = career_entry(ws.career, "Go", kind="skill")
    propose(
        ws,
        entries=[
            {"ref": "new:tools", "kind": "skill", "title": "Tools"},
            {"ref": "new:other", "kind": "skill", "title": "Languages"},
        ],
        skills=[{"to": "new:tools", "text": "Go"}, {"to": "new:other", "text": "SQL"}],
        hide=["S1"],
    )
    plan = decide(ws, request, "a")
    groups = {r["key"]: r["group"] for r in plan["rows"]}
    assert groups[skill] and groups[skill] == groups["new:tools"]
    decide(ws, request, "a", plan["digest"], [groups[skill]])
    assert ws.career.get_entry(skill)["visibility"] == "visible"


def test_an_existing_group_can_take_another_skill_without_the_transfer(owner):  # noqa: F811
    """Only the transferred word depends on hiding its standalone copy."""
    ws, request = owner
    skill = career_entry(ws.career, "Go", kind="skill")
    group = career_entry(ws.career, "Tools", kind="skill", skills=["SQL"])
    propose(
        ws,
        skills=[{"to": "E1", "text": "Go"}, {"to": "E1", "text": "Rust"}],
        hide=["S1"],
    )
    plan = decide(ws, request, "a")
    choices = {r["key"]: r.get("group") for r in plan["rows"]}
    assert choices[skill] == choices[group] and choices[group]
    assert set(choices) == {skill, group, "skill:1"}
    decide(ws, request, "a", plan["digest"], [choices[group]])
    assert ws.career.get_entry(skill)["visibility"] == "visible"
    assert ws.career.get_entry(group)["skills"] == ["SQL", "Rust"]


@pytest.mark.parametrize("keep_move", [True, False])
def test_additions_are_independent_of_a_move_on_the_same_job(owner, keep_move):  # noqa: F811
    """Either end of a move may receive unrelated additions without joining its choice."""
    ws, request = owner
    job = career_entry(ws.career, "Planner")
    other = career_entry(ws.career, "Surveyor")
    line = highlight(ws.career, job, "Measured roads.")
    highlight(ws.career, job, "Worked in Bonn.", visibility="hidden")
    proof = {"message": 1, "text": "River Works"}
    propose(
        ws,
        facts=[
            {"source": "F1", "to": "E2"},
            {"to": "E1", "text": "Made maps.", "proof": proof},
            {"to": "E1", "text": "Worked in Bonn.", "proof": proof},
        ],
        skills=[{"to": "E2", "text": "Go"}],
    )
    plan = decide(ws, request, "a")
    rows = {r["key"]: r for r in plan["rows"]}
    assert set(rows) == {job, other, "fact:1", "fact:2", "skill:0"}
    group = rows[job]["group"]
    assert group and rows[other]["group"] == group
    assert not rows["fact:2"]["linked"]
    omit = ["fact:2", "skill:0"] if keep_move else [group, "fact:2"]
    decide(ws, request, "a", plan["digest"], omit)
    assert ws.career.get_highlight(line)["career_id"] == (other if keep_move else job)
    assert ws.career.get_entry(other)["skills"] == ([] if keep_move else ["Go"])
    assert [
        r["text"]
        for r in ws.db.all("SELECT text FROM claims WHERE visibility='visible' AND id!=?", (line,))
    ] == ["Made maps."]
    undo(ws, request, "a")
    assert ws.career.get_highlight(line)["career_id"] == job
    assert ws.career.get_entry(other)["skills"] == []
