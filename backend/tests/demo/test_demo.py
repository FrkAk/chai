"""The demo workspace: seeded from the package, dated back only in a file the demo created,
and served by `python -m chai demo` from a temporary file with a closed provider gate."""

import re
import sys
import tempfile
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from chai import __main__ as cli
from chai.demo import NotADemo, is_demo, mark_demo, seed_demo, stamp
from chai.demo.postings import COMPANIES, FICTIONAL_DOMAINS, REVIEWED
from chai.street import profiles
from chai.web import build

MCP_HEADERS = {"Accept": "application/json, text/event-stream"}
URL = re.compile(r"https?://([^/\s\"'\\)<>{}]+)")


def test_each_answer_of_the_demo_shows_what_it_rests_on(app, client):
    """Every point of a demo answer has the note the person should see."""
    seed_demo(app)
    for spec, *_, points, _broken in REVIEWED:
        found = client.get("/api/v1/jobs", params={"q": spec[2], "limit": 20}).json()["items"]
        job = next(job["id"] for job in found if job["title"] == spec[1])
        rows = client.get(f"/api/v1/jobs/{job}").json()["verdict"]["rows"]
        assert [row["note"] for row in rows] == [point[2] for point in points], spec[0]


def test_the_demo_fills_every_stage_with_fictional_names_only(app, client):
    seed_demo(app)
    workspace = app.state.workspace
    db = workspace.db
    jobs = db.all("SELECT company,triage FROM jobs")
    assert len(jobs) == 86
    assert sum(job["triage"] == "new" for job in jobs) >= 25
    applications = workspace.list_applications(limit=1)
    stages = applications["stage_counts"]
    assert stages["ready"] >= 3 and stages["shortlisted"] > stages["ready"]
    assert all(stages[stage] for stage in ("applied", "interview", "offer", "closed"))
    assert applications["no_reply"]["overdue"]
    # The agent's dismissal names its reason.
    reasons = [
        row["reason"]
        for row in db.all(
            "SELECT json_extract(payload,'$.reason') AS reason FROM events "
            "WHERE kind='triage_changed' AND actor='agent:Claude Code'"
        )
    ]
    assert "The ad asks for fluent German. You wrote B2." in reasons
    # Ready: priorities 1 to 3, deadlines, the agent's CV and letter, a salary basis.
    ready = workspace.list_applications(stage="ready", limit=50)["items"]
    assert {item["priority"] for item in ready} >= {1, 2, 3}
    assert all(item["deadline"] for item in ready)
    for item in ready:
        authors = db.all(
            "SELECT d.kind,e.actor FROM documents d JOIN events e ON e.subject_id=d.id "
            "AND e.kind='document_created' WHERE d.application_id=?",
            (item["id"],),
        )
        assert {(row["kind"], row["actor"]) for row in authors} >= {
            ("cv", "agent:Claude Code"),
            ("letter", "agent:Claude Code"),
        }
        notes = db.all("SELECT body FROM notes WHERE application_id=?", (item["id"],))
        assert any(note["body"].startswith(("Salary basis:", "Salary range:")) for note in notes)
    # The stored talk points to the exact words on the sent form, with no permission.
    talk = db.one("SELECT application_id,permission FROM chats")
    assert talk["permission"] is None
    result = client.get(f"/api/v1/applications/{talk['application_id']}/chat").json()
    assert result["read_only"]
    assert result["messages"][0]["delivered"]
    assert result["kept"]["notice"]["looked"]
    answer = result["messages"][1]
    assert result["kept"]["notice"]["message_id"] == answer["id"]
    assert answer["parts"][0]["text"] == "One month to the end of a month."
    # Only invented companies and reserved example domains.
    assert {job["company"] for job in jobs} <= COMPANIES
    with db.connect() as conn:
        dump = "\n".join(conn.iterdump())
    hosts = {host.split(":")[0].lower() for host in URL.findall(dump)}
    assert hosts and all(
        any(host == domain or host.endswith("." + domain) for domain in FICTIONAL_DOMAINS)
        for host in hosts
    ), hosts


def test_chai_demo_serves_a_temporary_workspace_and_removes_it(tmp_path, monkeypatch, capsys):
    real = tmp_path / "data" / "chai.sqlite"
    monkeypatch.setenv("CHAI_DATABASE", str(real))
    monkeypatch.delenv("CHAI_PUBLIC_URL", raising=False)
    monkeypatch.delenv("CHAI_PORT", raising=False)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["chai", "demo"])
    served = {}
    monkeypatch.setattr(cli, "prepare", lambda: served.update(prepared=True))
    monkeypatch.setenv("CHAI_FRONTEND", str(tmp_path))

    def run(app, **options):
        assert build.served(tmp_path)
        served["files"] = sorted(path.name for path in tmp_path.glob("chai-demo-*/*"))
        notice = capsys.readouterr().out
        served["notice"] = notice
        link = re.search(r"http://chai\.localhost:24240(/api/v1/auth/demo\?ticket=\S+)", notice)[1]
        token = re.search(r"export CHAI_TOKEN=(\S+)", notice)[1]
        bearer = {"Authorization": "Bearer " + token}
        with TestClient(app, base_url="http://chai.localhost:24240") as client:
            assert client.get("/health").json()["demo"] is True
            assert client.get("/api/v1/auth/session").json()["authenticated"] is False
            signed = client.get(link, follow_redirects=False)
            assert signed.status_code == 303 and signed.headers["location"] == "/"
            assert app.state.auth.cookie in signed.cookies
            session = client.get("/api/v1/auth/session").json()
            assert session["authenticated"] and session["demo"] is True
            client.cookies.clear()
            again = client.get(link, follow_redirects=False)
            assert again.status_code == 401 and again.json()["error"]["code"] == "link_used"
            # The printed agent token works over MCP.
            initialize = {"protocolVersion": "2025-06-18", "capabilities": {}}
            initialize["clientInfo"] = {"name": "synthetic", "version": "1"}
            for method, params in (("initialize", initialize), ("tools/list", {})):
                response = client.post(
                    "/mcp/",
                    headers={**MCP_HEADERS, **bearer},
                    json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
                )
                assert response.status_code == 200, response.text
            assert len(response.json()["result"]["tools"]) == 38
            context = client.get("/api/v1/workspace/context", headers=bearer).json()
            assert context["workspace"]["demo"] is True and context["counts"]["jobs"]
            assert client.get("/api/v1/workspace", headers=bearer).json()["demo"] is True

    monkeypatch.setattr(cli.uvicorn, "run", run)
    cli.main()
    assert served["prepared"] and "demo.sqlite" in served["files"]
    assert (
        "claude mcp add --transport http chai-mcp http://127.0.0.1:24240/mcp/ " in served["notice"]
    )
    assert "codex mcp add chai-mcp --url http://127.0.0.1:24240/mcp/" in served["notice"]
    assert "--header 'Authorization: Bearer ${CHAI_TOKEN}'" in served["notice"]
    # The temporary workspace is gone, and $CHAI_DATABASE was never opened.
    assert not list(tmp_path.glob("chai-demo-*"))
    assert not real.exists() and not real.parent.exists()
    assert not build.served(tmp_path)


def test_the_sign_in_link_exists_only_in_a_demo(client):
    response = client.get("/api/v1/auth/demo?ticket=synthetic", follow_redirects=False)
    assert response.status_code == 404
    assert client.get("/api/v1/auth/session").json()["demo"] is False
    assert "demo" not in client.get("/api/v1/workspace/context").json()["workspace"]


def test_dates_are_rewritten_only_in_a_file_with_the_demo_marker(workspace):
    job = workspace.ingest_job({"title": "Synthetic engineer", "posting": "Build."})
    before = workspace.get_job(job["id"])["created_at"]
    with pytest.raises(NotADemo):
        stamp(workspace.db, "", datetime.now(UTC) - timedelta(days=30))
    assert workspace.get_job(job["id"])["created_at"] == before
    # A workspace with records never becomes a demo, so it can never be stamped.
    with pytest.raises(NotADemo):
        mark_demo(workspace)
    assert not is_demo(workspace.db)


def test_the_demo_seeds_a_new_workspace_with_dates_relative_to_now(app):
    token = seed_demo(app)
    workspace = app.state.workspace
    assert is_demo(workspace.db) and token["name"] == "Claude Code" and token["token"]
    oldest = workspace.db.one("SELECT min(created_at) AS at FROM jobs")["at"]
    age = datetime.now(UTC) - datetime.fromisoformat(oldest)
    assert timedelta(days=30) < age < timedelta(days=90)
    # Every CV and letter is a complete revision: a finished PDF, without a source.
    papers = workspace.db.all("SELECT media_type FROM files WHERE document_id IS NOT NULL")
    assert papers and {row["media_type"] for row in papers} == {"application/pdf"}
    # Each template has one sample PDF for its Preview.
    templates = app.state.career.list_templates()["items"]
    assert {template["name"] for template in templates} == {"Main CV", "Cover letter", "Compact CV"}
    for template in templates:
        files = app.state.documents.list_files(owner_type="template", owner_id=template["id"])
        assert [file["media_type"] for file in files["items"]] == ["application/pdf"]


def test_demo_search_and_applications(app):
    """The search, evidence and application queue all belong to one candidate."""
    seed_demo(app)
    profile = app.state.career.get_profile()
    assert (profile["name"], profile["location"], profile["email"]) == (
        "Deniz Kaya",
        "Munich",
        "deniz@example.org",
    )
    workspace = app.state.workspace
    new = workspace.list_jobs(triage="new", limit=100)["items"]
    assert len(new) == 44
    assert len(workspace.list_jobs(triage="dismissed", limit=100)["items"]) == 31
    relevant = workspace.list_jobs(verdict="relevant", sort="best")["items"]
    assert {job["company"]: job["verdict"]["verdict"] for job in relevant} == {
        "Sundial Scheduling": "fits",
        "Kestrel Health Data": "fits",
        "Oakhaven Public Data": "fits",
        "Gullwing Travel": "maybe",
        "Lumen & Lark": "maybe",
        "Spreeland Energie GmbH": "maybe",
        "Halcyon Satellite Data": "maybe",
        "Kiln Data": "maybe",
    }
    sundial = next(job for job in relevant if job["company"] == "Sundial Scheduling")
    lines = profiles.profile(workspace.db, sundial["id"])["lines"]
    assert len(lines) == 5 and all(line["site"] == "example.org" for line in lines)
    assert len({line["url"] for line in lines}) == 4
    hidden = workspace.list_jobs(verdict="hidden")["items"]
    assert len(hidden) == 2
    for job in relevant + hidden:
        detail = workspace.get_job(job["id"])
        verdict = detail["verdict"]
        assert verdict["reason"] and not verdict["outdated"]
        assert verdict["quotes"] and all(q in detail["posting"] for q in verdict["quotes"])
    # One ad came twice, and one was taken down before anybody checked it.
    assert {job["company"] for job in relevant if job["signals"]["duplicate"]} == {
        "Spreeland Energie GmbH"
    }
    gone = workspace.list_jobs(verdict="unlisted")["items"]
    assert [job["company"] for job in gone] == ["Redwing Aviation Systems"]
    sources = app.state.discovery.list_sources()["items"]
    assert len(sources) == 12
    # A source cannot have found a job without a check.
    assert all(source["last_run_at"] for source in sources if source["counts"]["found"])
    sent = workspace.db.all("SELECT applied_at FROM applications WHERE applied_at IS NOT NULL")
    assert sorted(
        (datetime.now(UTC) - datetime.fromisoformat(row["applied_at"])).days for row in sent
    ) == [6, 12, 23, 34, 38, 52]
    # The interview has its time and the offer its last day, both still ahead.
    rows = {row["job"]["company"]: row for row in workspace.list_applications(limit=50)["items"]}
    interview = rows["Freightwise"]["next_interview"]
    today = datetime.now(UTC).date()
    assert (interview["time"], interview["timezone"]) == ("16:00", "Europe/Berlin")
    assert date.fromisoformat(interview["day"]).weekday() == 3
    assert interview["day"] > today.isoformat()
    assert rows["Saltmarsh Analytics"]["answer_by"] > today.isoformat()
