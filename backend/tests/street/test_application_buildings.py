"""Applications keep the building chosen at their start."""

import json
import sqlite3

import pytest

from chai.actors import OWNER, acting_as
from chai.desk.documents import DocumentCreate, DocumentService
from chai.store.backups import run_backup
from chai.store.operations import restore_database
from chai.store.snapshots import export_records


def test_starts_share_one_order_and_keep_their_buildings(workspace):
    """Plots and closed attempts count, and a deletion never renumbers survivors."""
    jobs = [
        workspace.ingest_job({"title": title, "posting": f"Opening {index}"})
        for index, title in enumerate(["Baker", "Nurse", "Surveyor", "Florist"] * 4)
    ]
    first = workspace.set_triage(jobs[0]["id"], "shortlisted", jobs[0]["version"])
    plot = workspace.get_application(first["application"]["id"])
    assert plot["building"] == "twintowers" and plot["empty"] is True
    closed = workspace.update_application(
        plot["id"],
        {"expected_version": plot["version"], "stage": "closed", "outcome": "not_pursued"},
    )
    assert closed["building"] == plot["building"] and closed["empty"] is False
    start = {"job_id": jobs[1]["id"], "idempotency_key": "nurse"}
    second = workspace.create_application(start)
    assert workspace.create_application(start) == second
    for job in jobs[2:14]:
        workspace.set_triage(job["id"], "shortlisted", job["version"])
    rows = workspace.list_applications(sort="oldest")["items"]
    assert [row["building"] for row in rows] == [
        "twintowers",
        "townhall",
        "bakery",
        "citygate",
        "stonetower",
        "bayhouse",
        "lighthouse",
        "windworks",
        "kiln",
        "clocktower",
        "gable",
        "office",
        "observatory",
        "twintowers",
    ]
    workspace.delete_application(closed["id"], closed["version"])
    # The first type is tied for least used but was just assigned.
    assert workspace.create_application({"job_id": jobs[14]["id"]})["building"] == "townhall"
    assert workspace.create_application({"job_id": jobs[15]["id"]})["building"] == "twintowers"
    assert workspace.get_application(second["id"])["building"] == "townhall"


def test_building_is_read_only(workspace):
    """Neither a request nor a direct update can replace a building."""
    job = workspace.ingest_job({"title": "Baker", "posting": "Bake bread."})
    with pytest.raises(ValueError, match="building"):
        workspace.create_application({"job_id": job["id"], "building": "office"})
    app = workspace.create_application({"job_id": job["id"]})
    with pytest.raises(ValueError, match="building"):
        workspace.update_application(app["id"], {"expected_version": 1, "building": "office"})
    with pytest.raises(sqlite3.IntegrityError, match="building"):
        workspace.db.execute("UPDATE applications SET building='office'")


def test_building_survives_backup_restore_and_export(workspace, tmp_path):
    """A surviving application keeps its type even when it is now first."""
    for title in ("Florist", "Teacher"):
        job = workspace.ingest_job({"title": title, "posting": title})
        workspace.create_application({"job_id": job["id"]})
    first, second = workspace.list_applications(sort="oldest")["items"]
    workspace.delete_application(first["id"], first["version"])
    directory = tmp_path / "copies"
    backup = run_backup(workspace.db, directory, 1)
    workspace.delete_application(second["id"], second["version"])
    restore_database(workspace, directory / backup["name"])
    assert workspace.get_application(second["id"])["building"] == "townhall"
    [record] = json.loads("".join(export_records(workspace.db)))["applications"]
    assert record["building"] == "townhall"


def test_activity_counts_papers_and_notes_but_not_reads_or_background_work(workspace):
    """The most recent action leads, even if it did not edit the application."""

    def first():
        """Read just the first building."""
        return workspace.list_applications(sort="activity", limit=1)["items"][0]["id"]

    with acting_as(OWNER):
        jobs = [
            workspace.ingest_job({"title": title, "posting": title}) for title in ("Cook", "Baker")
        ]
        a, b = [workspace.create_application({"job_id": job["id"]}) for job in jobs]
        workspace.get_application(a["id"])
        assert first() == b["id"]
        workspace.add_note(a["job_id"], {"application_id": a["id"], "body": "Call on Friday."})
        assert first() == a["id"]
        DocumentService(workspace).create_document(
            DocumentCreate(application_id=b["id"], kind="cv", pdf={"name": "cv.pdf", "size": 1})
        )
        assert first() == b["id"]
        workspace.update_application(a["id"], {"expected_version": 1, "stage": "applied"})
    workspace.add_note(b["job_id"], {"application_id": b["id"], "body": "Background note."})
    assert first() == a["id"]
