"""Shortlisting a job starts its application; undoing it removes only an empty one."""

import sqlite3
import threading
from datetime import UTC, datetime, timedelta

import pytest

from chai.desk.documents import DocumentService
from chai.errors import DomainError
from chai.workspace import Workspace


def add(workspace, title="Synthetic engineer"):
    return workspace.ingest_job({"title": title, "company": "Example", "posting": "Build APIs."})


def open_applications(workspace, job_id):
    return workspace.db.all(
        "SELECT * FROM applications WHERE job_id=? AND status<>'closed'", (job_id,)
    )


def test_shortlisting_and_starting_an_application_are_one_act(workspace):
    job = add(workspace)
    job = workspace.set_triage(job["id"], "shortlisted", job["version"])
    [application] = open_applications(workspace, job["id"])
    assert (application["status"], application["from_shortlist"]) == ("shortlisted", 1)
    assert job["application"]["id"] == application["id"]
    read = workspace.get_application(application["id"])
    assert read["required_documents"] == ["cv"] and read["from_shortlist"] is True
    created = workspace.db.all(
        "SELECT payload FROM events WHERE kind='application_created' AND application_id=?",
        (application["id"],),
    )
    assert len(created) == 1
    # Shortlisting again is no change; a second application is refused by the service.
    again = workspace.set_triage(job["id"], "shortlisted", job["version"])
    assert len(open_applications(workspace, job["id"])) == 1 and again["version"] == job["version"]
    with pytest.raises(DomainError) as refused:
        workspace.create_application({"job_id": job["id"]})
    assert refused.value.code == "application_in_progress"
    # ... and by SQLite.
    with pytest.raises(sqlite3.IntegrityError), workspace.db.transaction() as conn:
        conn.execute(
            "INSERT INTO applications(id,job_id,created_at,updated_at,building) "
            "VALUES('x',?,'t','t','office')",
            (job["id"],),
        )
    # Bulk shortlisting starts one per job.
    others = [add(workspace, f"Role {number}") for number in range(3)]
    result = workspace.bulk_jobs(
        {
            "action": "shortlisted",
            "items": [{"id": item["id"], "expected_version": item["version"]} for item in others],
        }
    )
    assert result["succeeded"] == 3
    # ... and names it, so that the dashboard can lead there.
    for item in result["items"]:
        [application] = open_applications(workspace, item["id"])
        assert item["result"]["application_id"] == application["id"]
    # The reverse: starting an application shortlists its job.
    job = add(workspace, "Started")
    application = workspace.create_application(
        {"job_id": job["id"], "required_documents": ["letter"]}
    )
    assert workspace.get_job(job["id"])["triage"] == "shortlisted"
    assert application["required_documents"] == ["letter"]
    assert application["from_shortlist"] is False


def test_an_application_that_started_with_a_letter_keeps_it_and_can_still_be_undone(workspace):
    """Before the CV alone was enough, a circled job started with both papers."""
    kept, undone = (add(workspace, title) for title in ("Welder", "Glazier"))
    for job in (kept, undone):
        job.update(workspace.set_triage(job["id"], "shortlisted", job["version"]))
    with workspace.db.transaction() as conn:
        conn.execute('UPDATE applications SET required_documents=\'["cv","letter"]\'')
    read = workspace.get_application(kept["application"]["id"])
    assert (read["missing"], read["empty"]) == (["cv", "letter"], True)
    workspace.set_triage(undone["id"], "new", undone["version"])
    assert open_applications(workspace, undone["id"]) == []


@pytest.mark.parametrize("offset", [-1, 0, 1])
def test_shortlist_copies_only_current_deadlines_and_remains_reversible(workspace, offset):
    """Yesterday stays on the job, while today and tomorrow also go on the application."""
    day = (datetime.now(UTC).date() + timedelta(days=offset)).isoformat()
    job = workspace.ingest_job(
        {"posting": "Wire control panels.", "metadata": {"application_deadline": day}}
    )
    saved = workspace.set_triage(job["id"], "shortlisted", job["version"])
    [application] = open_applications(workspace, job["id"])
    [listed] = workspace.list_applications()["items"]
    assert workspace.get_application(application["id"])["empty"] is listed["empty"] is True
    assert application["deadline"] == (day if offset >= 0 else None)
    workspace.set_triage(job["id"], "new", saved["version"])
    assert not open_applications(workspace, job["id"])


def test_a_new_closing_day_never_replaces_a_personal_deadline(workspace):
    """A refresh and a repeated shortlist leave a separately set deadline alone."""
    posting = {"url": "https://example.org/jobs/1", "posting": "Wire control panels."}
    job = workspace.ingest_job(posting)
    saved = workspace.set_triage(job["id"], "shortlisted", job["version"])
    application = workspace.get_application(saved["application"]["id"])
    assert application["deadline"] is None
    workspace.update_application(
        application["id"], {"expected_version": application["version"], "deadline": "2026-03-01"}
    )
    today = datetime.now(UTC).date().isoformat()
    refreshed = workspace.ingest_job({**posting, "metadata": {"application_deadline": today}})
    workspace.set_triage(job["id"], "shortlisted", refreshed["version"])
    assert workspace.get_application(application["id"])["deadline"] == "2026-03-01"


def test_concurrent_shortlist_and_start_leave_one_application(tmp_path):
    """Each race reserves exactly one building for its job."""
    path = tmp_path / "concurrent.sqlite"
    workspace = Workspace(path)
    for building in ("twintowers", "townhall", "bakery", "citygate", "stonetower"):
        job = add(workspace)
        barrier, results = threading.Barrier(3), []

        def shortlist(job=job, barrier=barrier, results=results):
            barrier.wait()
            try:
                results.append(Workspace(path).set_triage(job["id"], "shortlisted", job["version"]))
            except DomainError as error:
                results.append(error)

        def start(job=job, barrier=barrier, results=results):
            barrier.wait()
            try:
                results.append(Workspace(path).create_application({"job_id": job["id"]}))
            except DomainError as error:
                results.append(error)

        threads = [threading.Thread(target=target) for target in (shortlist, start, start)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        [app] = open_applications(workspace, job["id"])
        assert app["building"] == building
        assert workspace.get_job(job["id"])["triage"] == "shortlisted"
        assert all(isinstance(result, dict) or result.status == 409 for result in results), results


def test_undoing_a_shortlist_deletes_only_an_empty_application(workspace):
    for target in ("new", "dismissed"):
        job = add(workspace, f"Undone to {target}")
        job = workspace.set_triage(job["id"], "shortlisted", job["version"])
        application_id = job["application"]["id"]
        job = workspace.set_triage(job["id"], target, job["version"])
        assert job["triage"] == target and job["application"] is None
        assert workspace.db.one("SELECT count(*) n FROM applications")["n"] == 0
        deleted = workspace.db.all(
            "SELECT kind FROM events WHERE subject_type='application' AND subject_id=? "
            "ORDER BY rowid",
            (application_id,),
        )
        # The application's own events go with it; its deletion stays recorded.
        assert [row["kind"] for row in deleted] == ["application_deleted"]


WORK = {
    "note": ["notes"],
    "requirement": ["requirements"],
    "applied": ["stage"],
    "reply": ["stage", "replies"],
    "document": ["documents"],
    "started": ["started_separately"],
}


def test_undoing_a_shortlist_with_work_is_refused(workspace):
    documents = DocumentService(workspace)
    for work, names in WORK.items():
        job = add(workspace, f"With {work}")
        if work == "started":
            workspace.create_application({"job_id": job["id"]})
        else:
            job = workspace.set_triage(job["id"], "shortlisted", job["version"])
        job = workspace.get_job(job["id"])
        application = workspace.get_application(job["application"]["id"])
        version = application["version"]
        if work == "note":
            workspace.add_note(
                job["id"], {"body": "Synthetic.", "application_id": application["id"]}
            )
        elif work == "requirement":
            workspace.update_application(
                application["id"],
                {"expected_version": version, "requirements": [{"text": "Portfolio"}]},
            )
        elif work in {"applied", "reply"}:
            applied = workspace.update_application(
                application["id"], {"expected_version": version, "stage": "applied"}
            )
            if work == "reply":
                workspace.update_application(
                    application["id"],
                    {"expected_version": applied["version"], "reply": {"kind": "other"}},
                )
        elif work == "document":
            documents.create_document(
                {"application_id": application["id"], "kind": "answers", "content": {"a": 1}}
            )
        with pytest.raises(DomainError) as refused:
            workspace.set_triage(job["id"], "new", job["version"])
        [listed] = workspace.list_applications(job_id=job["id"])["items"]
        assert workspace.get_application(application["id"])["empty"] is listed["empty"] is False
        assert (refused.value.status, refused.value.code) == (409, "application_has_work"), work
        assert "or the owner deletes it in the dashboard" in refused.value.message
        assert refused.value.details["work"] == names
        assert refused.value.details["application_id"] == application["id"]
        assert workspace.get_job(job["id"])["triage"] == "shortlisted"
        assert len(open_applications(workspace, job["id"])) == 1


def test_closing_never_changes_triage_and_a_closed_application_is_kept(workspace):
    job = add(workspace)
    job = workspace.set_triage(job["id"], "shortlisted", job["version"])
    application = workspace.get_application(job["application"]["id"])
    workspace.update_application(
        application["id"],
        {"expected_version": application["version"], "stage": "closed", "outcome": "not_pursued"},
    )
    job = workspace.get_job(job["id"])
    assert job["triage"] == "shortlisted"
    dismissed = workspace.set_triage(job["id"], "dismissed", job["version"])
    assert dismissed["application"]["id"] == application["id"]
    counts = workspace.list_jobs(include_counts=True)["counts"]
    assert {key: counts[key] for key in ("all", "new", "shortlisted", "dismissed")} == {
        "all": 1,
        "new": 0,
        "shortlisted": 0,
        "dismissed": 1,
    }


def test_reopening_a_closed_application_follows_the_rules_of_a_start(workspace):
    job = add(workspace)
    job = workspace.set_triage(job["id"], "shortlisted", job["version"])
    application = workspace.update_application(
        job["application"]["id"],
        {
            "expected_version": workspace.get_application(job["application"]["id"])["version"],
            "stage": "closed",
            "outcome": "not_pursued",
        },
    )
    job = workspace.set_triage(job["id"], "dismissed", workspace.get_job(job["id"])["version"])
    reopen = {"expected_version": application["version"], "stage": "shortlisted"}
    with pytest.raises(DomainError, match="Take the job back"):
        workspace.update_application(application["id"], reopen)
    assert workspace.get_application(application["id"])["stage"] == "closed"
    # Restored to New, reopening shortlists the job again.
    workspace.set_triage(job["id"], "new", workspace.get_job(job["id"])["version"])
    workspace.update_application(application["id"], reopen)
    assert workspace.get_job(job["id"])["triage"] == "shortlisted"


def test_merging_two_shortlisted_jobs_keeps_the_application_with_work(workspace):
    first, second = add(workspace, "First"), add(workspace, "Second")
    first = workspace.set_triage(first["id"], "shortlisted", first["version"])
    second = workspace.set_triage(second["id"], "shortlisted", second["version"])
    kept = workspace.get_application(second["application"]["id"])
    workspace.add_note(second["id"], {"body": "Synthetic.", "application_id": kept["id"]})
    merged = workspace.merge_jobs(second["id"], first["id"], second["version"], first["version"])
    assert merged["triage"] == "shortlisted"
    [application] = open_applications(workspace, first["id"])
    assert application["id"] == kept["id"]
    assert application["building"] == kept["building"]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("priority", 2),
        ("salary", "40,000"),
        ("deadline", "2027-01-02"),
        ("applied_at", "2026-01-02"),
        ("required_documents", []),
        ("required_documents", ["cv", "letter"]),
        ("questions", [{"id": "q", "label": "When can you start?"}]),
    ],
)
def test_planning_prevents_undo_and_merge_loss(workspace, field, value):
    """The list, detail, undo and merge agree on work in a shortlisted application."""
    job = add(workspace, "Carpenter")
    job = workspace.set_triage(job["id"], "shortlisted", job["version"])
    application = workspace.update_application(
        job["application"]["id"], {"expected_version": 1, field: value}
    )
    [row] = workspace.list_applications()["items"]
    assert row["empty"] is application["empty"] is False
    assert row["ready"] is (value == [])
    with pytest.raises(DomainError) as refused:
        workspace.set_triage(job["id"], "new", job["version"])
    assert refused.value.details["work"] == [field]
    other = add(workspace, "Cabinetmaker")
    workspace.create_application({"job_id": other["id"]})
    with pytest.raises(DomainError, match="Close one active application"):
        workspace.merge_jobs(
            job["id"], other["id"], job["version"], workspace.get_job(other["id"])["version"]
        )
