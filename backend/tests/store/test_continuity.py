"""Only a matching workspace resumes and only one server serves its file."""

import hashlib
import json
import os
import shutil
import socket
import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from answers import say_yes
from chai.errors import DomainError
from chai.jobs.collectors.policy import ProviderPatch
from chai.jobs.discovery import SourceCreate
from chai.store import backups, operations
from chai.web import app as app_module
from chai.web.app import create_app
from chai.web.background import update_backup
from chai.workspace import Workspace
from conftest import BASE_URL, PASSWORD, McpClient
from jobs.test_managed_sources import confirm, confirmed_board, employer, proposal, release
from jobs.test_matching_settings import GRANT, PATH
from store.test_backups import kill_restore


class Killed(BaseException):
    """A process stopped from outside: no cleanup code runs."""


@pytest.fixture
def path(tmp_path, owned_database):
    """A workspace file with the owner's password, never served yet."""
    path = tmp_path / "data" / "chai.sqlite"
    path.parent.mkdir()
    shutil.copyfile(owned_database, path)
    return path


def serve(path):
    """The served application of ``path``: entering starts it, leaving stops it."""
    return TestClient(create_app(path, start_worker=False), base_url=BASE_URL)


def marker(path):
    """The continuity marker beside the database."""
    return path.with_suffix(".continuity")


def killed(monkeypatch):
    """Make the next stop end before its seal, as a killed process does."""

    def stop(db):
        """Stop where a killed process stops: before the seal."""
        raise Killed

    monkeypatch.setattr(app_module, "seal_continuity", stop)


def bearer(token):
    """The Authorization header of a token."""
    return {"Authorization": "Bearer " + token["token"]}


def held(client):
    """What the gate answers to collection and to other work, and the recovery cause."""
    providers = client.app.state.discovery.providers
    recovery = client.app.state.workspace.get_settings("recovery")["data"]
    return providers.hold(collection=True), providers.hold(), recovery.get("cause")


def started(client):
    """The kinds of recovery events so far."""
    rows = client.app.state.workspace.db.all(
        "SELECT kind FROM events WHERE subject_type='recovery' ORDER BY created_at"
    )
    return [row["kind"] for row in rows]


def a_source(client):
    """An enabled source, whose first check is queued."""
    return client.app.state.discovery.create_source(
        SourceCreate(name="Example", kind="greenhouse", config={"board": "example"}, enabled=True)
    )


def test_a_clean_stop_lets_the_next_start_open(path):
    """The stop seals a private marker whose digest the database keeps; the next start
    replaces it and keeps every credential."""
    with serve(path) as client:
        token = client.app.state.auth.create_token("Synthetic agent", "agent", "interactive")
        running = marker(path).read_bytes()
    secret = marker(path).read_bytes()
    assert marker(path).stat().st_mode & 0o777 == 0o600
    record = Workspace(path).get_settings("continuity")["data"]
    assert record == {"digest": hashlib.sha256(secret).hexdigest()}
    with serve(path) as client:
        assert held(client) == (None, None, None)
        assert running != secret != marker(path).read_bytes()
        assert client.get("/api/v1/jobs", headers=bearer(token)).status_code == 200
        assert started(client) == []


def test_nothing_is_written_after_the_server_stopped(path):
    """A thread that outlives the server leaves the file and its marker to the next one."""
    with serve(path) as client:
        db = client.app.state.workspace.db
    before = marker(path).read_bytes()
    with pytest.raises(sqlite3.OperationalError, match="stopped"):
        db.execute("DELETE FROM settings")
    with pytest.raises(sqlite3.OperationalError), operations.withdrawal(db):
        pass
    assert marker(path).read_bytes() == before
    with serve(path) as client:
        assert held(client) == (None, None, None)


def interrupt(path, how, monkeypatch, tmp_path):
    """Serve the workspace at ``path`` and stop it in the way ``how`` names."""
    client = serve(path).__enter__()
    if how == "copied while serving":
        client.app.state.workspace.db.backup(tmp_path / "copy.sqlite")
    if how == "killed":
        killed(monkeypatch)
    if how == "killed before the marker":

        def replace(source, target):
            """Stop before the marker takes its name, as a kill there does."""
            if str(target).endswith(".continuity"):
                raise Killed
            return shutil.move(source, target)

        monkeypatch.setattr(operations.os, "replace", replace)
    if how.startswith("killed"):
        with pytest.raises(Killed):
            client.__exit__(None, None, None)
        monkeypatch.undo()
        return
    client.__exit__(None, None, None)
    if how == "marker deleted":
        marker(path).unlink()
    if how == "marker of another stop":
        earlier = marker(path).read_bytes()
        with serve(path):
            pass
        marker(path).write_bytes(earlier)
    if how in ("older copy", "copied while serving"):
        if how == "older copy":
            Workspace(path).db.backup(tmp_path / "copy.sqlite")
            with serve(path):
                pass
        with (
            closing(sqlite3.connect(tmp_path / "copy.sqlite")) as copy,
            closing(sqlite3.connect(path)) as live,
        ):
            copy.backup(live)


@pytest.mark.parametrize("phase", ["initial", "start", "stop"])
@pytest.mark.parametrize("before", [1, 2, 3])
def test_interrupted_rotation(path, monkeypatch, phase, before):
    """Death before either rename or the SQLite commit leaves a value the next start recognizes."""
    db = Workspace(path).db
    if phase != "initial":
        operations.open_continuity(db)
    replace = os.replace
    calls = 0

    def interrupt_rename(source, target):
        """Keep the original file when the process dies before a rename."""
        nonlocal calls
        calls += 1
        if calls == before:
            raise Killed
        replace(source, target)
        if calls == 1 and before == 3:
            raise Killed

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", interrupt_rename)
        with pytest.raises(Killed):
            (operations.seal_continuity if phase == "stop" else operations.open_continuity)(db)
    operations.open_continuity(db)
    assert not db.one("SELECT * FROM settings WHERE key='recovery'")


def test_failed_withdrawal_marker_requires_recovery(path, monkeypatch):
    """A marker write failure cannot roll back a withdrawal or leave a clean seal."""
    with serve(path) as client:
        auth = client.app.state.auth
        token = auth.create_token("Synthetic")
        with monkeypatch.context() as patch:

            def full(*_):
                """Simulate a full disk."""
                raise OSError("full")

            patch.setattr(operations, "_write_marker", full)
            with pytest.raises(OSError):
                auth.revoke_token(token["id"])
        assert auth.list_tokens()["total"] == 0
    with serve(path) as client:
        assert held(client)[1] == "recovery_required"


@pytest.mark.parametrize("write", [1, 2])
def test_failed_clean_stop_resumes(path, monkeypatch, write):
    """A full disk at a clean stop withdraws nothing, so the pair in place still matches."""
    original, calls = operations._write_marker, []

    def full(*args):
        """Fail before staging the new value, or before retiring the old one."""
        calls.append(args)
        if len(calls) == write:
            raise OSError("full")
        original(*args)

    client = serve(path).__enter__()
    token = client.app.state.auth.create_token("Synthetic")
    with monkeypatch.context() as patch:
        patch.setattr(operations, "_write_marker", full)
        with pytest.raises(OSError):
            client.__exit__(None, None, None)
    with serve(path) as client:
        assert held(client) == (None, None, None)
        assert client.get("/api/v1/jobs", headers=bearer(token)).status_code == 200


def test_switching_a_provider_off_retires_earlier_copies(path):
    """An earlier raw copy must not turn requests to a job site on again."""
    with serve(path) as client:
        service = client.app.state.discovery
        before = marker(path).read_bytes()
        version = service.providers.get("linkedin")["version"]
        service.update_provider("linkedin", ProviderPatch(expected_version=version, enabled=False))
        assert marker(path).read_bytes() != before


@pytest.mark.parametrize("how", ["killed", "killed before the marker"])
def test_crash_preserves_access(path, monkeypatch, tmp_path, how):
    """The last serving database resumes without asking the owner to set it up again."""
    with serve(path) as client:
        token = client.app.state.auth.create_token("Synthetic")
        source = a_source(client)
    interrupt(path, how, monkeypatch, tmp_path)
    with serve(path) as client:
        assert held(client) == (None, None, None)
        assert client.get("/api/v1/jobs", headers=bearer(token)).status_code == 200
        assert client.app.state.discovery.get_source(source["id"])["enabled"]


@pytest.mark.parametrize("withdraw", ["token", "permission", "neither"])
def test_raw_snapshot_before_crash(path, monkeypatch, tmp_path, withdraw):
    """Only snapshots from before a confirmed withdrawal lose their proof."""
    client = serve(path).__enter__()
    auth = client.app.state.auth
    cookie, session = auth.login(PASSWORD)
    client.cookies.set(auth.cookie, cookie)
    client.headers["X-CSRF-Token"] = session["csrf"]
    token = auth.create_token("Synthetic")
    say_yes(client.app.state.workspace)
    assert client.patch(PATH, json=GRANT | {"expected_version": 0}).status_code == 200
    copy = tmp_path / "copy.sqlite"
    client.app.state.workspace.db.backup(copy)
    if withdraw == "token":
        auth.revoke_token(token["id"])
    if withdraw == "permission":
        body = {"provider": "claude", "allowed": False}
        assert client.patch("/api/v1/ai", json=body).status_code == 200
    killed(monkeypatch)
    with pytest.raises(Killed):
        client.__exit__(None, None, None)
    monkeypatch.undo()
    with closing(sqlite3.connect(copy)) as source, closing(sqlite3.connect(path)) as target:
        source.backup(target)
    with serve(path) as client:
        kept = withdraw == "neither"
        assert held(client)[2] == (None if kept else "marker_mismatch")
        assert (client.get("/api/v1/jobs", headers=bearer(token)).status_code == 200) == kept
        assert bool(client.app.state.workspace.get_settings("harnesses")["data"]) == kept


def test_an_unproven_stop_holds_all_but_collection(path, monkeypatch, tmp_path):
    """A lost marker ends every credential and holds the workers that ask
    ``hold()`` without collection (the preparation claim), while collection carries on:
    sources stay on and queued checks stay queued."""
    with serve(path) as client:
        token = client.app.state.auth.create_token("Synthetic agent", "agent", "interactive")
        source = a_source(client)
    interrupt(path, "marker deleted", monkeypatch, tmp_path)
    with serve(path) as client:
        assert held(client) == (None, "recovery_required", "marker_missing")
        assert client.get("/api/v1/jobs", headers=bearer(token)).json()["error"]["code"] == (
            "token_ended"
        )
        assert client.app.state.discovery.get_source(source["id"])["enabled"]
        assert client.app.state.discovery.claim_task("synthetic-worker")
        assert client.app.state.workspace.get_settings("recovery")["data"]["sources"] == []
        assert started(client) == ["recovery_started"]


@pytest.mark.parametrize(
    ("how", "cause"),
    [
        ("marker of another stop", "marker_mismatch"),
        ("older copy", "marker_mismatch"),
        ("copied while serving", "marker_mismatch"),
    ],
)
def test_a_replaced_database_holds_everything(path, monkeypatch, tmp_path, how, cause):
    """A database that is not the one the marker sealed (rolled back, replaced by an
    older copy or by one made while serving) holds collection too."""
    with serve(path) as client:
        source = a_source(client)
    interrupt(path, how, monkeypatch, tmp_path)
    with serve(path) as client:
        assert held(client) == ("recovery_required", "recovery_required", cause)
        assert not client.app.state.discovery.get_source(source["id"])["enabled"]
        assert client.app.state.discovery.claim_task("synthetic-worker") is None
        recovery = client.app.state.workspace.get_settings("recovery")["data"]
        assert recovery["sources"] == [source["id"]]


@pytest.mark.parametrize("unsafe", ["symlink", "readable", "hard link", "directory", "unreadable"])
def test_an_unsafe_marker_is_removed_unfollowed(path, tmp_path, unsafe):
    """A marker that is not a private regular file (a link, a directory, one others may
    read or this user may not) proves nothing: it is removed without touching what it
    links to, and the start enters recovery."""
    with serve(path):
        pass
    elsewhere = tmp_path / "elsewhere"
    secret = marker(path).read_bytes()
    if unsafe == "symlink":
        marker(path).rename(elsewhere)
        marker(path).symlink_to(elsewhere)
    if unsafe == "readable":
        marker(path).chmod(0o644)
    if unsafe == "hard link":
        elsewhere.hardlink_to(marker(path))
    if unsafe == "directory":
        marker(path).unlink()
        marker(path).mkdir()
        (marker(path) / "inside").write_bytes(secret)
    if unsafe == "unreadable":
        marker(path).chmod(0)
    with serve(path) as client:
        assert held(client) == ("recovery_required", "recovery_required", "marker_unsafe")
        assert marker(path).is_file() and not marker(path).is_symlink()
    if unsafe in ("symlink", "hard link"):
        assert elsewhere.read_bytes() == secret


def test_opening_a_backup_keeps_starts_without_the_daily_grant(path, tmp_path):
    """Opening a stamped backup revokes the extra allowance like restoring it."""
    stamp = "2026-03-02T08:00:00.000000+00:00"
    with serve(path) as client:
        workspace = client.app.state.workspace
        started = [[stamp, "synthetic"]]
        workspace.set_settings(
            "matching_runtime", {"started": started, "daily_grant": [stamp, 150]}
        )
        written = backups.run_backup(workspace.db, tmp_path / "backups", 1)
    backup = tmp_path / "backups" / written["name"]
    with serve(backup) as client:
        assert held(client) == ("recovery_required", "recovery_required", "marker_mismatch")
        history = client.app.state.workspace.get_settings("matching_runtime")["data"]
        assert history["started"] == started and "daily_grant" not in history


@pytest.mark.parametrize("made", ["scheduled", "downloaded", "update"])
def test_a_backup_copied_over_after_a_crash_holds_everything(path, monkeypatch, tmp_path, made):
    """A backup made while serving and copied over the database after a crash reads as a
    replaced database, never as the crash alone."""
    client = serve(path).__enter__()
    source = a_source(client)
    workspace = client.app.state.workspace
    if made == "scheduled":
        written = backups.run_backup(workspace.db, tmp_path / "backups", 1)
        backup = tmp_path / "backups" / written["name"]
    elif made == "update":
        backup = update_backup(workspace.db)
    else:
        backup = operations.backup_file_for(workspace)
    killed(monkeypatch)
    with pytest.raises(Killed):
        client.__exit__(None, None, None)
    monkeypatch.undo()
    with closing(sqlite3.connect(backup)) as copy, closing(sqlite3.connect(path)) as live:
        copy.backup(live)
    with serve(path) as client:
        assert held(client) == ("recovery_required", "recovery_required", "marker_mismatch")
        assert not client.app.state.discovery.get_source(source["id"])["enabled"]
        login = client.post("/api/v1/auth/login", json={"password": PASSWORD})
        assert login.json()["authenticated"]


@pytest.mark.parametrize(
    ("how", "owner"), [("marker deleted", None), ("marker of another stop", "recovery_required")]
)
def test_recovery_holds_an_agents_requests_to_job_sites(path, monkeypatch, tmp_path, how, owner):
    """An agent token's own requests to job sites during recovery are refused: running or
    previewing a source, before any lookup, over REST and MCP. A job it adds by its link is
    saved without a request.
    The owner's own run of a source is public collection, which an unproven stop leaves
    running and a replaced database holds."""
    with serve(path) as client:
        source = a_source(client)
        client.app.state.workspace.db.execute("UPDATE tasks SET state='cancelled'")
    interrupt(path, how, monkeypatch, tmp_path)

    def network(*args, **kwargs):
        """Fail any name lookup or connection."""
        raise AssertionError("The network was used.")

    monkeypatch.setattr(socket, "getaddrinfo", network)
    monkeypatch.setattr(socket.socket, "connect", network)
    with serve(path) as client:
        token = client.app.state.auth.create_token("Synthetic agent", "agent", "interactive")
        version = client.app.state.discovery.get_source(source["id"])["version"]
        run = {"source_id": source["id"], "expected_version": version}
        preview = {"preview": True, "kind": "greenhouse", "config": {"board": "example"}}
        link = {"url": "https://jobs.example.org/1"}
        for url, body in (
            ("/api/v1/sources/run", run),
            ("/api/v1/sources/run", preview),
        ):
            answer = client.post(url, json=body, headers=bearer(token))
            assert answer.json()["error"]["code"] == "recovery_required", url
        agent = McpClient(client, {"headers": bearer(token)})
        for arguments in (run, preview):
            assert agent.call("sources_run", arguments)[1]["code"] == "recovery_required"
        assert agent.call("jobs_create", link)[0]["needs_text"]
        cookie, session = client.app.state.auth.login(PASSWORD)
        client.cookies.set(client.app.state.auth.cookie, cookie)
        client.headers["X-CSRF-Token"] = session["csrf"]
        answer = client.post("/api/v1/sources/run", json=run).json()
        assert (answer["error"] or {}).get("code") == owner


def test_a_second_server_on_the_file_is_refused(path):
    """While one server holds the workspace lock, another start fails; after it stops,
    the file can be served again."""
    with serve(path):
        with pytest.raises(DomainError) as refused, serve(path):
            pass
        assert refused.value.code == "workspace_in_use"
    with serve(path) as client:
        assert held(client) == (None, None, None)


def test_recovery_outlives_a_clean_restart(path, monkeypatch, tmp_path):
    """A clean stop during recovery does not complete it and starts no new recovery;
    completing it is the owner's."""
    interrupt(path, "marker deleted", monkeypatch, tmp_path)
    with serve(path) as client:
        generation = client.app.state.workspace.get_settings("generation")["data"]
    with serve(path) as client:
        assert held(client) == (None, "recovery_required", "marker_missing")
        assert client.app.state.workspace.get_settings("generation")["data"] == generation
        assert started(client) == ["recovery_started"]
        cookie, session = client.app.state.auth.login(PASSWORD)
        client.cookies.set(client.app.state.auth.cookie, cookie)
        client.headers["X-CSRF-Token"] = session["csrf"]
        assert client.post("/api/v1/recovery/complete").json()["recovery"] is None
        assert held(client) == (None, None, None)


def test_a_crash_keeps_the_full_hold_of_a_restore(path, monkeypatch, tmp_path):
    """A crash while a restore's recovery is open keeps holding collection, even after a
    backup without a continuity record, and keeps what the owner allowed since."""
    client = serve(path).__enter__()
    source = a_source(client)
    workspace = client.app.state.workspace
    backup = tmp_path / "backup.sqlite"
    workspace.db.backup(backup)
    with closing(sqlite3.connect(backup)) as conn:
        conn.execute("DELETE FROM settings WHERE key='continuity'")
        conn.commit()
    operations.restore_database(workspace, backup)
    workspace.db.execute("UPDATE sources SET enabled=1 WHERE id=?", (source["id"],))
    token = client.app.state.auth.create_token("Synthetic")
    killed(monkeypatch)
    with pytest.raises(Killed):
        client.__exit__(None, None, None)
    monkeypatch.undo()
    with serve(path) as client:
        assert held(client) == ("recovery_required", "recovery_required", "restore")
        assert client.app.state.discovery.get_source(source["id"])["enabled"]
        assert client.get("/api/v1/jobs", headers=bearer(token)).status_code == 200
        recovery = client.app.state.workspace.get_settings("recovery")["data"]
        assert recovery["sources"] == [source["id"]]
        events = client.app.state.workspace.db.all(
            "SELECT payload FROM events WHERE kind='recovery_started' ORDER BY created_at"
        )
        assert [json.loads(row["payload"])["cause"] for row in events] == ["restore"]


def test_an_interrupted_restore_holds_everything_after_an_unclean_stop(path, monkeypatch, tmp_path):
    """A restore killed after its page copy leaves the backup's continuity record, which
    alone reads as an unclean stop; its restore marker still holds collection too."""
    with serve(path) as client:
        source = a_source(client)
        client.app.state.workspace.db.backup(tmp_path / "backup.sqlite")
    interrupt(path, "killed", monkeypatch, tmp_path)
    with (
        closing(sqlite3.connect(tmp_path / "backup.sqlite")) as copy,
        closing(sqlite3.connect(path)) as live,
    ):
        copy.backup(live)
    (path.parent / f"{path.name}.restoring").touch()
    with serve(path) as client:
        assert held(client) == ("recovery_required", "recovery_required", "restore_interrupted")
        assert not client.app.state.discovery.get_source(source["id"])["enabled"]
        assert not (path.parent / f"{path.name}.restoring").exists()


def test_a_restore_widens_the_hold_of_an_unproven_stop(path, monkeypatch, tmp_path):
    """A restore during the partial hold of an unproven stop holds collection too and
    turns the restored sources off."""
    backup = tmp_path / "backup.sqlite"
    with serve(path) as client:
        source = a_source(client)
        client.app.state.workspace.db.backup(backup)
    interrupt(path, "marker deleted", monkeypatch, tmp_path)
    with serve(path) as client:
        assert held(client) == (None, "recovery_required", "marker_missing")
        operations.restore_database(client.app.state.workspace, backup)
        assert held(client) == ("recovery_required", "recovery_required", "restore")
        assert not client.app.state.discovery.get_source(source["id"])["enabled"]
        assert client.app.state.discovery.claim_task("synthetic-worker") is None
        recovery = client.app.state.workspace.get_settings("recovery")["data"]
        assert recovery["sources"] == [source["id"]]


def test_a_restore_counts_only_the_installations_own_recovery(path, monkeypatch, tmp_path):
    """A backup made during recovery carries that recovery's record; a restore replaces
    it with the installation's own, so after that recovery was completed the hold is the
    restore's."""
    with serve(path) as client:
        a_source(client)
    interrupt(path, "marker of another stop", monkeypatch, tmp_path)
    with serve(path) as client:
        workspace = client.app.state.workspace
        backup = operations.backup_file_for(workspace)
        client.app.state.discovery.complete_recovery()
        operations.restore_database(workspace, backup)
        assert held(client) == ("recovery_required", "recovery_required", "restore")


@pytest.mark.parametrize("record", ["{}", '{"cause":"restore"}', "[]", '{"cause":"x","sources":5}'])
def test_a_malformed_recovery_record_counts_as_absent(path, tmp_path, record):
    """A recovery record this version does not write, in a backup or in the database
    itself, breaks neither a restore nor the start after a killed one."""
    backup = tmp_path / "backup.sqlite"
    Workspace(path).db.backup(backup)
    with closing(sqlite3.connect(backup)) as conn:
        conn.execute(
            "INSERT INTO settings(key,data,updated_at) VALUES('recovery',?,?)",
            (record, "2026-01-01T00:00:00+00:00"),
        )
        conn.commit()
    kill_restore(path, backup)
    with serve(path) as client:
        assert held(client)[2] == "restore_interrupted"
        workspace = client.app.state.workspace
        client.app.state.discovery.complete_recovery()
        operations.restore_database(workspace, backup)
        assert held(client)[2] == "restore"
        workspace.db.execute("UPDATE settings SET data=? WHERE key='recovery'", (record,))
        operations.restore_database(workspace, backup)
        assert held(client)[2] == "restore"


def test_a_marker_that_cannot_be_removed_refuses_the_start(path):
    """A marker directory this user cannot empty refuses the start with the path to
    remove, instead of failing on it at every start; once it can be removed, the start
    enters recovery."""
    with serve(path):
        pass
    marker(path).unlink()
    locked = marker(path) / "locked"
    locked.mkdir(parents=True)
    (locked / "inside").write_bytes(b"synthetic")
    locked.chmod(0)
    try:
        with pytest.raises(DomainError) as refused, serve(path):
            pass
    finally:
        locked.chmod(0o700)
    assert refused.value.code == "marker_unremovable"
    assert str(marker(path)) in refused.value.message
    with serve(path) as client:
        assert held(client) == ("recovery_required", "recovery_required", "marker_unsafe")


@pytest.mark.parametrize("interrupted", [False, True])
@pytest.mark.parametrize("existing", [None, "marker_mismatch"])
def test_restore_revokes_managed_authority_at_equal_selection_version(
    collection, monkeypatch, tmp_path, interrupted, existing
):
    """A prior hold may keep its cause. Clearing it cannot resume a restored watch."""
    workspace, service = collection
    source_id = confirmed_board(service, monkeypatch)
    body = proposal(service, kinds=["greenhouse"])
    review = service.review_source_confirmation(body)
    backup = tmp_path / "copy.sqlite"
    workspace.db.backup(backup)
    if existing:
        with workspace.db.transaction() as conn:
            operations.enter_recovery(conn, existing)
    if interrupted:
        kill_restore(workspace.db.path, backup)
        operations.recover_interrupted_restore(workspace.db)
    else:
        operations.restore_database(workspace, backup)
    assert workspace.get_settings("recovery")["data"]["cause"] == (
        existing or ("restore_interrupted" if interrupted else "restore")
    )
    current = proposal(service, kinds=["greenhouse"])
    assert current.expected_version == body.expected_version
    assert current.expected_generation > body.expected_generation
    with pytest.raises(DomainError) as refused:
        confirm(service, current)
    assert refused.value.code == "recovery_required"
    service.complete_recovery()
    service.schedule_due()
    assert not service.get_source(source_id)["enabled"]
    assert service.claim_task("owner") is None
    with pytest.raises(DomainError):
        confirm(service, body, review)
    confirm(service, current)
    assert service.claim_task("owner")["source_id"] == source_id


def test_unproven_stop_preserves_confirmed_collection(collection, monkeypatch):
    """A lost marker leaves the confirmed watch intact."""
    workspace, service = collection
    operations.open_continuity(workspace.db)
    source_id = confirmed_board(service, monkeypatch)
    marker(workspace.db.path).unlink()
    operations.open_continuity(workspace.db)
    assert service.providers.hold() == "recovery_required"
    assert service.claim_task("worker")["source_id"] == source_id


@pytest.mark.parametrize("confirmed", [False, True])
@pytest.mark.parametrize("empty_marker", [False, True])
def test_interrupted_restore_cannot_repeat_a_review(collection, tmp_path, confirmed, empty_marker):
    """The interrupted restore and continuity check can repeat both the old editor's versions.
    Without the kept settings the start finds a mismatch, which is one more recovery."""
    workspace, service = collection
    db = workspace.db
    operations.open_continuity(db)
    if confirmed:
        confirm(service, proposal(service, kinds=["arbeitnow"]))
    backup = tmp_path / "earlier.sqlite"
    db.backup(backup)
    recoveries = 2 if empty_marker else 1
    for _ in range(recoveries):
        marker(db.path).unlink()
        operations.open_continuity(db)
        service.complete_recovery()
    if confirmed:
        manual = service.create_source(SourceCreate(name="Manual", kind="arbeitnow"))
        service.delete_source(manual["id"], manual["version"])
    body = proposal(service, kinds=["arbeitnow"])
    old = service.review_source_confirmation(body)
    kill_restore(db.path, backup)
    if empty_marker:
        operations.restoring_marker(db).write_bytes(b"")
    operations.recover_interrupted_restore(db)
    operations.open_continuity(db)
    service.complete_recovery()
    fresh = service.review_source_confirmation(body)
    assert fresh["generation"] == old["generation"] == recoveries
    assert fresh["expected_confirmation_version"] == old["expected_confirmation_version"]
    with pytest.raises(DomainError, match="review"):
        confirm(service, body, old)
    assert service.claim_task("owner") is None
    assert fresh["review_digest"] != old["review_digest"]
    operations.seal_continuity(db)
    operations.open_continuity(db)
    confirm(service, body, fresh)
    assert service.claim_task("owner")["payload"]["provider"] == "arbeitnow"


@pytest.mark.parametrize("interrupted", [False, True])
@pytest.mark.parametrize("held", [False, True])
def test_post_restore_manual_change_needs_a_new_destination_review(
    collection, monkeypatch, tmp_path, interrupted, held
):
    """A manual watch after restore invalidates reviews even without a current grant."""
    workspace, service = collection
    db = workspace.db
    care = confirmed_board(service, monkeypatch)
    operations.open_continuity(db)
    manual = SourceCreate(name="Manual", kind="greenhouse", config={"board": "example-care"})
    if held:
        prior = service.create_source(manual)
        service.delete_source(prior["id"], prior["version"])
    copy = tmp_path / "earlier.sqlite"
    db.backup(copy)
    if interrupted:
        kill_restore(db.path, copy)
        operations.recover_interrupted_restore(db)
        operations.open_continuity(db)
    else:
        operations.restore_database(workspace, copy)
    service.complete_recovery()
    body = proposal(service, kinds=["greenhouse"])
    before = service.review_source_confirmation(body)
    paused = service.create_source(manual)
    bakery = employer() | {"name": "Bakery", "key": "bakery", "config": {"board": "bakery"}}
    if not held:
        release(monkeypatch, 3, bakery)
    service.delete_source(paused["id"], paused["version"])
    if held:
        with pytest.raises(DomainError, match="review"):
            confirm(service, body, before)
    else:
        confirm(service, proposal(service, kinds=["greenhouse"]))
        release(monkeypatch, 4, bakery, employer())
        assert service.claim_task("owner")["source_name"] == "Bakery"
    assert service.claim_task("owner") is None
    assert not service.get_source(care)["enabled"]
    confirm(service, proposal(service, kinds=["greenhouse"]))
    assert service.claim_task("owner")["source_id"] == care
