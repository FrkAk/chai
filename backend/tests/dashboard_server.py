"""Synthetic, isolated server for browser workflows; no acquisition workers.

Two steps, so that every Playwright worker serves its own copy of one seeded
workspace:

    dashboard_server.py --seed SNAPSHOT
        builds the synthetic workspace into SNAPSHOT, a file in an empty
        directory that also receives the workspace's backups, and prints one
        JSON line with an owner session cookie valid in every copy of it;
    dashboard_server.py --snapshot SNAPSHOT [--port 0]
        serves a private copy of SNAPSHOT's directory and prints
        "Synthetic workspace at http://127.0.0.1:<port>" once it listens.

With --demo the seed uses the curated workspace of one fictional person's job
search (chai.demo) for the screenshots, and with --empty it sets only the
owner password. All modes use the same fixed directory when seeding and serving.

Without --snapshot the server seeds a temporary workspace first. Only this
server answers `POST /__e2e__/reset`, which restores its copy (the database and
the backup files beside it) to the snapshot between tests, and `POST
/__e2e__/collect`, which runs the queued checks against a fake provider: each
board lists one synthetic job, and nothing leaves the machine. `POST
/__e2e__/failed-check` records a refused answer for the newest job. `POST
/__e2e__/harness` saves or ends the yes to a harness that the page only pretends to find.
None of these routes exist in the product.

$CHAI_E2E_JOBS and $CHAI_E2E_APPLICATIONS set the size of the default workspace
(60 jobs and 53 applications by default). Above 500 jobs they are written in
bulk (large_fixtures.py), so 5,000 jobs and 500 applications take seconds.
"""

import argparse
import asyncio
import json
import os
import shutil
import signal
import socket
import sqlite3
from contextlib import closing, suppress
from datetime import date
from pathlib import Path
from time import time
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs

import uvicorn
from fastapi.testclient import TestClient

from chai import updates
from chai.actors import OWNER, acting_as
from chai.assistant import detection
from chai.career import EntryCreate, HighlightCreate, ProfileUpdate, TemplateCreate
from chai.career.models import CareerReview
from chai.demo import seed_demo
from chai.jobs.discovery import sources, tasks
from chai.jobs.discovery.directory import checked_directory, site_terms
from chai.jobs.judging import permission
from chai.jobs.judging.person import still_so
from chai.store import backups, events
from chai.store.db import LOCK_NAME
from chai.web import awake, installation, phone
from chai.web.app import create_app
from chai.workspace import Workspace
from isolated_folders import temporary_directory
from jobs_fixtures import seed_jobs
from large_fixtures import seed_large
from street_fixtures import seed_street

RESET_PATH = "/__e2e__/reset"
COLLECT_PATH = "/__e2e__/collect"
FAILED_CHECK_PATH = "/__e2e__/failed-check"
HARNESS_PATH = "/__e2e__/harness"
PASSWORD = "synthetic-browser-password"
PHONE_URL = "https://192.168.50.20:24240"
# Above this many jobs the workspace is seeded in bulk (large_fixtures.py).
LARGE = 500
ROOT = Path(__file__).resolve().parents[2]
TEST_DIRECTORY = checked_directory(
    revision=1,
    items=[
        {
            "key": "arbeitnow-de",
            "name": "Arbeitnow Germany",
            "kind": "arbeitnow",
            "config": {"max_pages": 2},
            "country": "DE",
            "industries": [],
            "schedule": {"minutes": 60},
            "reviewed_on": date(2026, 12, 21),
            "provenance": "Offline review of chai's Arbeitnow collector and site policy.",
            "terms": next(row for row in site_terms() if row["site"] == "arbeitnow"),
            "limitations": (
                "Only the newest two pages are checked. Older jobs can be missed. "
                "Remote jobs and jobs with an unknown location may be outside Germany."
            ),
        },
    ],
)


def copy_side_files(snapshot, live):
    """Make the files beside `live` (backups, pre-upgrade copies) those beside `snapshot`."""
    for item in live.parent.iterdir():
        if item.name != LOCK_NAME and not item.name.startswith(live.name):
            shutil.rmtree(item) if item.is_dir() else item.unlink()
    for item in snapshot.parent.iterdir():
        if item.name != LOCK_NAME and not item.name.startswith(snapshot.name):
            target = live.parent / item.name
            shutil.copytree(item, target) if item.is_dir() else shutil.copy2(item, target)


def fake_postings(source):
    """The fake provider: one synthetic job for any board or search."""
    board = source["config"].get("board") or source["config"].get("query") or "example"
    return [
        {
            "title": "Synthetic platform engineer",
            "company": source["name"],
            "location": "Remote",
            "url": f"https://jobs.example.test/{source['kind']}/{board}/1",
            "source_key": f"{source['kind']}:{board}:1",
            "posting": "Build reliable services.\n\nResponsibilities\nDesign practical APIs.",
        }
    ]


def collect_queued(app):
    """Run every queued check now, with the fake provider in place of the network."""
    service = app.state.discovery
    original = tasks.fetch_postings
    tasks.fetch_postings = fake_postings
    try:
        while task := service.claim_task("e2e", "collect"):
            service.run_task(task, "e2e")
    finally:
        tasks.fetch_postings = original


def resettable(app, snapshot):
    """Wrap the application so that RESET_PATH restores its workspace to the snapshot.

    The database is restored with SQLite's backup API and the backup files
    beside it are copied again; the in-memory state that depends on them (the
    duplicate index, sign-in limits and used operation grants) is cleared.
    """
    workspace, auth = app.state.workspace, app.state.auth

    def reset():
        with (
            workspace.db.lock,
            workspace.db.connect() as live,
            closing(sqlite3.connect(snapshot)) as origin,
        ):
            origin.backup(live)
            copy_side_files(snapshot, workspace.db.path)
        workspace.start_at_login = False
        workspace.reset_duplicates()
        for guard in (app.state.login_guard, app.state.device_guard):
            guard.clients.clear()
            guard.succeeded()
        with auth.used_operations.lock:
            auth.used_operations.expiries.clear()

    def failed_check():
        """Record a refused check with the same inputs the queue sees."""
        with acting_as(OWNER), workspace.db.transaction() as conn:
            job, version = conn.execute(
                "SELECT id,content_version FROM jobs ORDER BY rowid DESC LIMIT 1"
            ).fetchone()
            events.record(
                conn,
                "job_check_refused",
                job_id=job,
                payload={
                    "refusal": "validation",
                    "content_version": version,
                    "background": still_so(conn),
                },
            )

    async def serve(scope, receive, send):
        routes = {
            RESET_PATH: reset,
            COLLECT_PATH: lambda: collect_queued(app),
            FAILED_CHECK_PATH: failed_check,
            HARNESS_PATH: lambda: allow_harness(app, parse_qs(scope["query_string"].decode())),
        }
        if scope["type"] != "http" or scope["path"] not in routes:
            return await app(scope, receive, send)
        status = 405
        if scope["method"] == "POST":
            await asyncio.to_thread(routes[scope["path"]])
            status = 204
        await send({"type": "http.response.start", "status": status, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    return serve


def allow_harness(app, query):
    """Let the service save what the owner answered about a sign-in that it cannot see here."""
    ws, fields = app.state.workspace, {key: value for key, (value,) in query.items()}
    fields["allowed"] = fields["allowed"] == "true"
    body = permission.HarnessPermission(**{"account": None, "login_version": None} | fields)
    login = {"account_unanswered": False}
    with (
        patch.object(permission, "check_owner"),
        patch.object(ws.ai, "read"),
        patch.object(ws.ai, "check_login", return_value=login),
    ):
        permission.update(ws, None, body)


def seed_library(app, agent):
    """A Profile, typed claims, template limits and the example Preferences."""
    career, preferences = app.state.career, app.state.preferences
    career.update_profile(
        ProfileUpdate(
            expected_version=career.get_profile()["version"],
            name="Alex Morgan",
            headline="Senior data engineer",
            location="Zurich, Switzerland",
            email="alex@example.test",
            summary="Data engineer with seven years of Python in production.",
            links=[{"label": "Website", "url": "https://example.test/alex"}],
            metadata={
                "pronouns": "they/them",
                "newsletter": False,
                "interview_availability": {
                    "days": ["Tue", "Thu"],
                    "from": "16:00",
                    "timezone": "Europe/Zurich",
                },
            },
        )
    )
    for kind, title, organization, dates, skills in (
        (
            "experience",
            "Senior data engineer",
            "Example Labs",
            {"kind": "period", "start": "2022-02", "current": True},
            ["Python", "PostgreSQL", "Kafka", "Airflow", "Terraform"],
        ),
        (
            "experience",
            "Software engineer",
            "Sample Grid",
            {"kind": "period", "start": "2019-09", "end": "2022-01"},
            ["Python", "REST APIs", "Docker"],
        ),
        (
            "education",
            "MSc Computer Science",
            "Example University",
            {"kind": "period", "start": "2017", "end": "2019"},
            [],
        ),
    ):
        entry = career.create_entry(
            EntryCreate(
                kind=kind,
                title=title,
                organization=organization,
                dates=dates,
                skills=skills,
                narrative="Platform team for grid measurement data. Six engineers.",
                metadata={
                    "team_size": 6,
                    "employment": "Permanent, full time",
                    "may_name_customers": False,
                    "customers": ["Operator A", "Operator B"],
                    "references": {"manager": {"name": "Sam Example"}, "years": [2022, 2023]},
                }
                if title == "Senior data engineer"
                else {},
            )
        )
        if kind == "experience":
            facts = [{"type": "entry", "id": entry["id"]}]
            for text, approved, always in (
                ("Built Python pipelines that process 40 million measurements a day.", 1, 1),
                ("Moved reporting queries to PostgreSQL and cut their time by 70%.", 1, 1),
                ("Introduced on-call handbooks used by all three platform teams.", 1, 0),
                ("Led the migration of 14 pipelines to a new scheduler.", 0, 0),
            ):
                highlight = career.create_highlight(
                    HighlightCreate(
                        career_id=entry["id"],
                        text=text,
                        approved=bool(approved),
                        always_include=bool(always),
                    )
                )
                if approved:
                    facts.append({"type": "highlight", "id": highlight["id"]})
            # The current role is verified, the one before it as an import leaves it.
            if title == "Senior data engineer":
                review = {"expected_version": 1, "verified": True}
                career.review_facts(CareerReview(items=[{**fact, **review} for fact in facts]))
    career.create_template(
        TemplateCreate(
            name="Synthetic letter",
            kind="letter",
            tex="Synthetic letter TeX",
            guidance="Three short paragraphs.",
            rules={
                "max_pages": 1,
                "engine": "lualatex",
                "date_format": "MMM YYYY",
            },
        )
    )
    example = json.loads((ROOT / "examples/preferences.json").read_text())
    with acting_as(OWNER):
        for section, items in example["sections"].items():
            preferences.update_preferences(section, {"expected_version": 0, "items": items})
        preferences.update_settings({"expected_version": 0, **example["settings"]})
    # One statement an agent added.
    with acting_as(agent):
        current = preferences.get_preferences()["sections"][2]
        preferences.update_preferences(
            "facts",
            {
                "expected_version": current["version"],
                "items": [
                    *current["items"],
                    {"text": "Interviews on Tuesday or Thursday after 16:00."},
                ],
            },
        )


def seed(path, jobs=60, applications=53):
    """Build the synthetic workspace at `path`; return the owner's session cookie.

    The cookie is signed with the workspace's own secret, so it stays valid in
    every copy of the file and after every reset.
    """
    app = create_app(path, start_worker=False)
    career = app.state.career
    # One client for setup and seeding: an application starts its MCP sessions once.
    with TestClient(app, base_url="http://127.0.0.1") as client:
        client.post(
            "/api/v1/auth/setup",
            json={"password": PASSWORD, "setup_code": app.state.auth.setup_code},
        )
        # The populated workspace predates the first Start.
        app.state.workspace.db.execute("DELETE FROM settings WHERE key='matching'")
        for index in range(35):
            evidence = career.create_entry(
                EntryCreate(
                    kind="project",
                    title=f"Synthetic project {index:02d}",
                    organization="Example Labs",
                    narrative="Built reliable Python services.",
                    skills=["Python"],
                )
            )
            career.create_highlight(
                HighlightCreate(
                    career_id=evidence["id"],
                    text=f"Synthetic claim {index:02d}",
                    approved=True,
                )
            )
            career.create_template(
                TemplateCreate(
                    name=f"Synthetic CV {index:02d}", tex="Synthetic TeX", is_default=index == 0
                )
            )
        # Before the numbered jobs, so those stay the newest records of every list.
        seed_street(app, client, lambda agent: seed_library(app, agent))
        seed_jobs(app)
        name = app.state.auth.cookie
        cookie = client.post("/api/v1/auth/login", json={"password": PASSWORD}).cookies[name]
    # The app closed its workspace when it stopped.
    workspace = Workspace(path)
    # A large workspace (the performance budget) is written in one transaction.
    if jobs > LARGE:
        seed_large(workspace, jobs, applications)
        # Its signals, as a started workspace computes them in the background.
        workspace.signals.backfill()
    for index in range(0 if jobs > LARGE else jobs):
        job = workspace.ingest_job(
            {
                "title": f"Synthetic engineer {index:02d}",
                "company": "Example Labs",
                "location": "Zurich / Remote",
                "posting": "Build reliable services.\n\nResponsibilities\nDesign practical APIs and work with a small team.",
                "url": f"https://example.test/jobs/{index}",
            }
        )
        if index < applications:
            application = workspace.create_application(
                {
                    "job_id": job["id"],
                    "questions": [{"id": "motivation", "label": "Why this role?", "type": "text"}],
                }
            )
            application = workspace.update_application(
                application["id"],
                {
                    "expected_version": application["version"],
                    "answers": {"motivation": "Synthetic motivation."},
                },
            )
            stage = ["shortlisted", "applied", "interview", "offer", "closed"][index % 5]
            if stage != "shortlisted":
                workspace.update_application(
                    application["id"],
                    {
                        "expected_version": application["version"],
                        "stage": stage,
                        **({"outcome": "rejected"} if stage == "closed" else {}),
                    },
                )
        elif index < applications + 3:
            workspace.set_triage(job["id"], "shortlisted", job["version"])
    # One daily backup, and copies kept before earlier upgrades for the
    # browser tests to download and delete.
    daily = backups.run_backup(workspace.db, backups.backup_dir(workspace.db), 3)
    for day in range(1, 9):
        shutil.copyfile(
            backups.backup_dir(workspace.db) / daily["name"],
            path.parent / f"{path.stem}.pre-schema13-202601{day:02d}T080000Z.sqlite",
        )
    # One self-contained file: copies and resets read it without its WAL.
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    return f"{name}={cookie}"


def seed_other(path, demo):
    """Build the demo workspace (``demo``) or a first run at `path`; return the session cookie."""
    app = create_app(path, start_worker=False)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        client.post(
            "/api/v1/auth/setup",
            json={"password": PASSWORD, "setup_code": app.state.auth.setup_code},
        )
        if demo:
            app.state.workspace.db.execute("DELETE FROM settings WHERE key='matching'")
            seed_demo(app)
        name = app.state.auth.cookie
        cookie = client.post("/api/v1/auth/login", json={"password": PASSWORD}).cookies[name]
    if demo:
        workspace = Workspace(path)
        backups.run_backup(workspace.db, backups.backup_dir(workspace.db), 3)
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    return f"{name}={cookie}"


def serve(snapshot, directory, port=0):
    """Serve a private copy of `snapshot` and its side files from `directory` until interrupted."""
    live = Path(directory) / "live" / snapshot.name
    live.parent.mkdir()
    with closing(sqlite3.connect(snapshot)) as origin, closing(sqlite3.connect(live)) as copy:
        origin.backup(copy)
    copy_side_files(snapshot, live)
    app = create_app(live, start_worker=False)
    # The switch works, and no program of this computer starts.
    app.state.workspace.awake = SimpleNamespace(failed=False, look=lambda: None)
    # asyncio sends an answer without waiting only on a socket that names TCP. On another
    # one, each answer after the first of a connection takes 40 ms longer.
    listener = socket.socket(proto=socket.IPPROTO_TCP)
    listener.bind(("127.0.0.1", port))
    # Listening before the line below: a connection made right after it waits
    # in the backlog until uvicorn has started, instead of being refused.
    listener.listen(128)
    # The worker that started this process reads the address from this line.
    print(f"Synthetic workspace at http://127.0.0.1:{listener.getsockname()[1]}", flush=True)
    # Playwright keeps its connections. One that ends here as it is used again fails the test.
    config = uvicorn.Config(resettable(app, snapshot), log_level="error", timeout_keep_alive=3600)
    server = uvicorn.Server(config)
    server.run(sockets=[listener])


def fake_login_entry(ws, url, on):
    """A browser test can press every switch without changing any desktop files."""
    if on is not None:
        ws.start_at_login = on
    return {"on": getattr(ws, "start_at_login", False)}


def fake_qr_codes(ws, code, draw=phone.qr_codes):
    """The codes that a door open at PHONE_URL draws."""
    door = SimpleNamespace(listeners=[()], url=lambda: PHONE_URL)
    return draw(SimpleNamespace(phone=door), code) if phone.confirmed(ws) else {}


def fake_phone(ws, request):
    """One invented home network. The switch works, and nothing listens."""
    on = bool(phone.confirmed(ws))
    return {
        "on": on,
        "problem": None,
        "networks": [
            {
                "network": "192.168.50.0/24 02:00:5e:10:00:01",
                "address": "192.168.50.20",
                "interface": None,
                "confirmed": on,
                "url": PHONE_URL if on else None,
                "problem": None,
            }
        ],
    }


def fake_release(check):
    """A new version on the first look, then a request to wait. Never reach GitHub."""
    if check.get("latest"):
        check["retry_at"] = time() + 3600
        return False
    check["latest"] = "99.0.0"
    return True


# This server never starts, or asks for an account, the AI programs of the computer it runs on.
@patch.object(installation, "login_entry", fake_login_entry)
@patch.object(phone, "status", fake_phone)
@patch.object(phone, "qr_codes", fake_qr_codes)
@patch.object(awake, "unavailable", lambda: None)
@patch.object(updates, "_fetch", fake_release)
@patch.object(detection, "find_cli", lambda name: None)
@patch.object(sources, "DIRECTORY", TEST_DIRECTORY)
def main():
    """Seed and serve browser workspaces against the same directory revision."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--seed", type=Path, help="build the workspace into this file and exit")
    parser.add_argument("--snapshot", type=Path, help="serve a copy of this seeded workspace")
    parser.add_argument("--port", type=int, default=int(os.environ.get("CHAI_E2E_PORT") or 0))
    kind = parser.add_mutually_exclusive_group()
    kind.add_argument("--demo", action="store_true", help="seed the curated demo workspace")
    kind.add_argument("--empty", action="store_true", help="seed a first run: only a password")
    args = parser.parse_args()
    # The default workspace is small; a performance check sets a large one, for
    # example CHAI_E2E_JOBS=5000 CHAI_E2E_APPLICATIONS=500.
    size = (
        int(os.environ.get("CHAI_E2E_JOBS") or 60),
        int(os.environ.get("CHAI_E2E_APPLICATIONS") or 53),
    )

    def build(path):
        if args.demo or args.empty:
            return seed_other(path, args.demo)
        return seed(path, *size)

    if args.empty and os.environ.get("CHAI_E2E_SIGNED_IN"):

        def probe(name, *, details):
            """Let the server check the same invented sign-in it showed before Start."""
            if name == "claude":
                return detection._empty("signed_in") | {"account": "deniz@example.org"}
            return detection._empty("not_installed")

        detection.probe = probe

    # Uvicorn raises SIGTERM again after shutdown. Unwind the workspace like Ctrl+C.
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    with (
        suppress(KeyboardInterrupt),
        temporary_directory("chai-dashboard-") as directory,
        patch.dict(
            os.environ,
            HOME=directory,
            XDG_CONFIG_HOME=str(Path(directory) / "config"),
            CHAI_HOME=str(Path(directory) / "chai"),
        ),
    ):
        if args.seed:
            print(json.dumps({"session": build(args.seed.resolve())}), flush=True)
            return
        os.environ["PATH"] = directory
        snapshot = args.snapshot and args.snapshot.resolve()
        if snapshot is None:
            snapshot = Path(directory) / "seed" / "snapshot.sqlite"
            snapshot.parent.mkdir()
            build(snapshot)
        serve(snapshot, directory, args.port)


if __name__ == "__main__":
    with temporary_directory("chai-browser-home-") as home:
        os.environ.update(
            HOME=home, XDG_CONFIG_HOME=str(Path(home) / "config"), CHAI_HOME=home, PATH=home
        )
        main()
