"""The browser tests' reset route exists only in their synthetic server, and it restores everything."""

import os
import select
import shutil
import signal
import subprocess
import sys
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from chai.assistant.harness import inside_git
from chai.errors import DomainError
from chai.home import chai_home
from chai.store.operations import lock_workspace
from chai.web.app import create_app
from dashboard_server import RESET_PATH, resettable, seed, seed_other

PASSWORD = "synthetic-password"  # the owner of the `owned_database` fixture


def test_default_test_state_has_its_own_home_outside_git(tmp_path, monkeypatch):
    """The default test state stays away from the person's Chai and Git trees."""
    monkeypatch.setenv("HOME", str(tmp_path))
    home = chai_home(create=False)
    assert home != tmp_path / ".chai"
    assert not inside_git(home)


def test_stopping_the_browser_server_removes_its_workspace(tmp_path, owned_database):
    """Send SIGTERM to the server's process group as Playwright does in tests/server.ts."""
    script = Path(__file__).with_name("dashboard_server.py")
    with subprocess.Popen(
        [sys.executable, script, "--snapshot", owned_database, "--port", "0"],
        env={**os.environ, "TMPDIR": str(tmp_path)},
        start_new_session=True,
        stdout=subprocess.PIPE,
        text=True,
    ) as server:
        try:
            assert select.select([server.stdout], [], [], 20)[0]
            url = server.stdout.readline().strip().removeprefix("Synthetic workspace at ")
            assert url.startswith("http://127.0.0.1:")
            assert httpx.get(url + "/health", trust_env=False, timeout=10).is_success
            (workspace,) = tmp_path.glob("chai-dashboard-*")
            os.killpg(server.pid, signal.SIGTERM)
            server.wait(timeout=10)
            assert not workspace.exists()
            with pytest.raises(ProcessLookupError):
                os.killpg(server.pid, 0)
        finally:
            if server.poll() is None:
                server.kill()


def test_the_product_application_has_no_test_routes(app, client):
    paths = [getattr(route, "path", "") for route in app.routes]
    assert paths and not [path for path in paths if path.startswith("/__e2e__")]
    assert client.post(RESET_PATH).status_code != 204


@pytest.mark.parametrize("kind", ["default", "demo", "empty"])
def test_every_seed_is_a_whole_workspace(tmp_path, kind):
    """The snapshot opens signed in, with its jobs and the backup made last."""
    path = tmp_path / "snapshot.sqlite"
    if kind == "default":
        cookie = seed(path, jobs=2, applications=1)
    else:
        cookie = seed_other(path, demo=kind == "demo")
    backups = list((tmp_path / "backups").glob("*.sqlite"))
    assert len(backups) == (kind != "empty")
    app = create_app(path, start_worker=False)
    with TestClient(app, base_url="http://localhost:8080", headers={"Cookie": cookie}) as client:
        assert (client.get("/api/v1/jobs").json()["total"] > 0) is (kind != "empty")


def test_reset_restores_the_snapshot_and_keeps_its_sessions(tmp_path, owned_database):
    snapshot = tmp_path / "seed" / "workspace.sqlite"
    snapshot.parent.mkdir()
    shutil.copyfile(owned_database, snapshot)
    (snapshot.parent / "backups").mkdir()
    (snapshot.parent / "backups" / "daily.sqlite").write_bytes(b"seeded backup")
    live = tmp_path / "live" / "workspace.sqlite"
    live.parent.mkdir()
    shutil.copyfile(snapshot, live)
    app = create_app(live, start_worker=False)
    with TestClient(resettable(app, snapshot), base_url="http://localhost:8080") as client:
        assert client.post("/api/v1/auth/login", json={"password": PASSWORD}).status_code == 200
        csrf = {"X-CSRF-Token": client.get("/api/v1/auth/session").json()["csrf_token"]}
        job = client.post(
            "/api/v1/jobs",
            headers=csrf,
            json={"title": "Synthetic engineer", "company": "Example Labs", "posting": "Build."},
        )
        assert job.status_code == 200, job.text
        assert client.get("/api/v1/jobs").json()["total"] == 1

        (live.parent / "extra.sqlite").write_bytes(b"made by a test")
        assert client.get(RESET_PATH).status_code == 405
        assert client.post(RESET_PATH).status_code == 204
        # The session was signed with the snapshot's secret, so it survives the reset.
        assert client.get("/api/v1/jobs").json()["total"] == 0
        assert client.get(f"/api/v1/jobs/{job.json()['id']}").status_code == 404
        # The backup files beside the database are the snapshot's again.
        assert (live.parent / "backups" / "daily.sqlite").read_bytes() == b"seeded backup"
        assert not (live.parent / "extra.sqlite").exists()
        with pytest.raises(DomainError, match="Another chai is using"):
            lock_workspace(live)
        # The snapshot itself never changes.
        assert snapshot.read_bytes() == owned_database.read_bytes()
