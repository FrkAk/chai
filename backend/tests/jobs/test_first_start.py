"""The first password holds automatic work until the owner starts it."""

from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient

from answers import say_yes
from chai.actors import OWNER, acting_as
from chai.career import CareerImport
from chai.jobs.discovery import SourceCreate, SourcePatch
from chai.jobs.judging import settings
from chai.store.operations import restore_database
from chai.web.app import create_app
from conftest import BASE_URL, PASSWORD
from discovery_fixtures import patch_discovery
from jobs.test_confirm_sources import CONFIRM, reviewed_body
from jobs.test_matching_queue import add
from jobs.test_matching_settings import BACKGROUND, GRANT, PATH


@contextmanager
def browser(path):
    """Claim a new workspace or sign back in after a restart."""
    app = create_app(path, start_worker=False)
    with TestClient(app, base_url=BASE_URL) as client:
        body = {"password": PASSWORD}
        code = app.state.auth.setup_code
        if code:
            session = client.post("/api/v1/auth/setup", json=body | {"setup_code": code})
        else:
            session = client.post("/api/v1/auth/login", json=body)
        client.headers["X-CSRF-Token"] = session.raise_for_status().json()["csrf_token"]
        yield client, app.state.workspace


@pytest.fixture
def fresh(database_path, monkeypatch):
    """Start with only the first password set."""
    monkeypatch.delenv("CHAI_PASSWORD", raising=False)
    with browser(database_path) as opened:
        yield opened


def review(client):
    """What the last step sends back, without AI."""
    checks = client.get(PATH).raise_for_status().json()
    return {"start": checks["before_start"], "expected_version": checks["version"]}


def site(ws, name="Old"):
    """Save a site that can run without resolving an address."""
    return ws.discovery.create_source(
        SourceCreate(name=name, enabled=True, kind="greenhouse", config={"board": "example"})
    )


def test_a_long_wait_starts_no_visit(discovery_clock, fresh, monkeypatch):
    """Both kinds of source wait, and only the last enabled choices run once."""
    client, ws = fresh
    service = ws.discovery
    visits = []
    patch_discovery(monkeypatch, "public_url", lambda url: url)
    patch_discovery(
        monkeypatch, "fetch_postings", lambda source: visits.append(source["name"]) or []
    )
    source = site(ws)
    stale = review(client)
    body = reviewed_body(client, kinds=["arbeitnow"])
    client.post(CONFIRM, json=body).raise_for_status()
    assert client.patch(PATH, json=stale).status_code == 409
    stale = review(client)
    service.update_source(source["id"], SourcePatch(expected_version=1, name="New"))
    assert client.patch(PATH, json=stale).status_code == 409
    off = site(ws, "Off")
    stale = review(client)
    service.update_source(off["id"], SourcePatch(expected_version=1, enabled=False))
    assert client.patch(PATH, json=stale).status_code == 409
    discovery_clock.advance(86400)
    service.schedule_due()
    assert service.claim_task("worker") is None
    assert service.list_runs()["total"] == 0
    start = review(client)
    assert len(start["start"]["sources"]) == 2
    assert start["start"]["sources"][source["id"]] == 2
    saved = client.patch(PATH, json=start).raise_for_status().json()
    assert not saved["enabled"] and saved["account"] is saved["before_start"] is None
    assert client.patch(PATH, json=start).status_code == 409
    assert not visits
    for _ in range(2):
        service.run_task(service.claim_task("worker"), "worker")
    assert len(visits) == 2 and "New" in visits and "Off" not in visits
    # A delayed first check from the save cannot repeat the visit or move the slot back.
    service._queue_first_check(source["id"], source["created_at"])
    service.schedule_due()
    assert not service.claim_task("worker")
    assert service.list_runs()["total"] == 2
    discovery_clock.advance(3600)
    service.schedule_due()
    assert service.claim_task("worker")


def test_restart_keeps_the_decision_even_after_removing_the_last_site(database_path, monkeypatch):
    """The password from the environment also starts nothing. A later Start lasts."""
    monkeypatch.setenv("CHAI_PASSWORD", PASSWORD)
    with browser(database_path) as (client, ws):
        source = site(ws)
        start = review(client)
    with browser(database_path) as (client, ws):
        assert review(client) == start
        assert not ws.discovery.claim_task("worker")
        client.patch(PATH, json=start).raise_for_status()
        ws.discovery.delete_source(source["id"], 1)
    with browser(database_path) as (client, ws):
        assert review(client)["start"] is None
        assert site(ws)["last_outcome"] == "queued"


def test_a_changed_switch_or_a_pause_stops_start(fresh):
    """A second tab must reread the choice even if the switch went off and on."""
    client, ws = fresh
    assert client.patch(PATH, json=review(client)).status_code == 409
    site(ws)
    start = review(client)
    ws.discovery.set_collection_switch(0, False)
    assert client.patch(PATH, json=review(client)).status_code == 409
    ws.discovery.set_collection_switch(1, True)
    assert client.patch(PATH, json=start).status_code == 409
    ws.discovery.set_automation(True)
    assert client.patch(PATH, json=review(client)).status_code == 409
    ws.discovery.set_automation(False)
    assert ws.discovery.claim_task("worker") is None
    assert review(client)["start"]["collection_version"] == 2


def test_a_requested_visit_stays_separate_from_start(fresh):
    """A manual check remains possible, and Start does not double it."""
    client, ws = fresh
    source = site(ws)
    task = ws.discovery.queue_collection(source["id"])
    assert task["payload"]["manual"]
    assert ws.discovery.claim_task("worker")["id"] == task["id"]
    client.patch(PATH, json=review(client)).raise_for_status()
    assert ws.discovery.list_runs()["total"] == 1


def test_only_the_owner_can_see_and_start_the_search(fresh):
    """Neither an agent key nor the change log gives access to Start."""
    client, ws = fresh
    site(ws)
    start = review(client)
    token = ws.auth.create_token("Test agent")
    headers = {"Authorization": "Bearer " + token["token"]}
    assert client.get(PATH, headers=headers).status_code == 403
    assert client.patch(PATH, headers=headers, json=start).status_code == 403
    client.patch(PATH, json=start).raise_for_status()
    changes = "/api/v1/changes?kind=matching_started"
    assert client.get(changes).json()["total"] == 1
    assert client.get(changes, headers=headers).json()["total"] == 0


def test_a_job_and_the_sites_start_together_after_the_yes_to_the_harness(fresh):
    """Even a matching key with a job waiting has nothing to take or spend before Start."""
    client, ws = fresh
    job = add(ws, "Teacher")
    site(ws)
    token = ws.auth.create_token("Fake runner", scope="matching")
    runner = {"Authorization": "Bearer " + token["token"]}
    start = review(client)
    grant = GRANT | {"daily_limit": 17}
    assert client.patch(PATH, json=start | grant).json()["error"]["code"] == "permission"
    say_yes(ws)
    assert client.patch(PATH, json=start | grant).json()["error"]["code"] == "search_not_described"
    ws.preferences.update_preferences(
        "ruled_out", {"expected_version": 0, "items": [{"text": "Night shifts"}]}
    )
    entry = {
        "kind": "experience",
        "title": "Teacher",
        "organization": "Example School",
        "narrative": "Taught chemistry",
    }
    with acting_as(OWNER):
        ws.career.import_entries(CareerImport(entries=[entry]))
    text = client.get(BACKGROUND).json()
    (line,) = [line["id"] for line in text["lines"] if line["id"]]
    grant["lines"] = {"without": [line]}
    assert (
        client.patch(PATH, json=grant | {"expected_version": start["expected_version"]}).status_code
        == 409
    )
    assert client.post(PATH + "/retry", json={"job_id": job}).status_code == 409
    assert not settings.helper_task(ws)
    for payload in ({}, {"ready": "a" * 32}):
        waiting = (
            client.post(PATH + "/next", headers=runner, json=payload).raise_for_status().json()
        )
        assert waiting["wait"] == "off" and not waiting["permission"] and "job" not in waiting
    assert review(client) == start
    assert client.get(PATH).json()["used_today"] == 0
    assert not ws.get_settings("ai_usage")["data"]
    assert not ws.discovery.claim_task("worker")
    saved = client.patch(PATH, json=start | grant).raise_for_status().json()
    assert saved["account"] == "owner@example.org" and saved["daily_limit"] == 17
    assert saved["before_start"] is None and saved["enabled"]
    assert ws.discovery.claim_task("worker")
    permission = ws.get_settings("matching")["data"]["allowed"]["id"]
    handout = (
        client.post(PATH + "/next", headers=runner, json={"ready": permission})
        .raise_for_status()
        .json()
    )
    assert handout["job"]["id"] == job
    assert "Taught chemistry" not in handout["background"]
    assert client.get(PATH).json()["used_today"] == 1


def test_start_with_only_a_pasted_ad_needs_the_current_settings_and_permission(fresh):
    """An eligible ad needs no site, but a model edit still invalidates an old Start."""
    client, ws = fresh
    ws.preferences.update_preferences(
        "looking_for", {"expected_version": 0, "items": [{"text": "Days"}]}
    )
    add(ws, "Teacher")
    start = review(client)
    say_yes(ws)
    assert client.patch(PATH, json=start).status_code == 409
    client.patch(
        PATH,
        json={
            "expected_version": start["expected_version"],
            "provider": "claude",
            "model": "haiku",
        },
    ).raise_for_status()
    assert client.patch(PATH, json=start | GRANT).status_code == 409
    saved = client.patch(PATH, json=review(client) | GRANT).raise_for_status().json()
    assert saved["enabled"] and saved["before_start"] is None


def test_an_existing_workspace_and_a_demo_do_not_wait(client, database_path):
    """No Start is added on upgrade or demo setup."""
    assert review(client)["start"] is None
    demo = create_app(database_path, start_worker=False, demo=True)
    demo.state.auth.setup(PASSWORD)
    assert not demo.state.workspace.get_settings("matching")["data"]


def test_company_searches_are_on_only_for_a_new_workspace(fresh):
    """A workspace that had its password before the switch keeps what its owner chose."""
    client, ws = fresh
    assert client.get("/api/v1/profiles").raise_for_status().json()["on"]
    ws.db.execute("DELETE FROM settings WHERE key IN ('auth','lookups')")
    ws.auth.setup(PASSWORD)
    assert not ws.get_settings("lookups")["data"]


def test_restoring_a_copy_from_before_start_keeps_the_recovery_rules(fresh, tmp_path):
    """After restore the sites stay off, and turning one on works without a second Start."""
    client, ws = fresh
    source = site(ws)
    copy = tmp_path / "copy.sqlite"
    ws.db.backup(copy)
    client.patch(PATH, json=review(client)).raise_for_status()
    restore_database(ws, copy)
    assert not ws.get_settings("matching")["data"].get("before_start")
    assert not ws.discovery.claim_task("worker")
    ws.discovery.complete_recovery()
    assert not ws.discovery.get_source(source["id"])["enabled"]
    assert not ws.discovery.claim_task("worker")
    ws.discovery.update_source(source["id"], SourcePatch(expected_version=2, enabled=True))
    assert ws.discovery.claim_task("worker")


def test_only_requested_times_are_shown_until_start(fresh):
    """The owner and an agent see a switch that is on but no invented next visit."""
    client, ws = fresh
    token = ws.auth.create_token("Test agent")
    headers = {"Authorization": "Bearer " + token["token"]}
    source = {
        "name": "Example",
        "kind": "greenhouse",
        "config": {"board": "example"},
        "enabled": True,
    }
    reply = (
        client.post("/api/v1/sources/batch", headers=headers, json={"items": [source]})
        .raise_for_status()
        .json()
    )
    saved = reply["items"][0]["result"]
    assert saved["enabled"] and saved["next_run_at"] is None
    for actor in ({}, headers):
        status = client.get("/api/v1/collection", headers=actor).json()
        assert status["enabled"] and status["next_run_at"] is None
        assert "before_start" not in status
        assert (
            client.get("/api/v1/sources", headers=actor).json()["items"][0]["next_run_at"] is None
        )
    manual = ws.discovery.queue_collection(saved["id"])
    assert ws.discovery.get_collection()["next_run_at"] == manual["next_run_at"]
    assert ws.discovery.get_source(saved["id"])["next_run_at"] == manual["next_run_at"]


@pytest.mark.parametrize("running", [False, True])
def test_an_old_manual_visit_does_not_take_the_first_visit(fresh, running, monkeypatch):
    """Only a visit to the approved version can take its first slot."""
    client, ws = fresh
    service = ws.discovery
    source = site(ws)
    visits = []
    patch_discovery(
        monkeypatch, "fetch_postings", lambda source: visits.append(source["config"]["board"]) or []
    )
    old = service.queue_collection(source["id"])
    if running:
        task = service.claim_task("worker")
    service.update_source(
        source["id"], SourcePatch(expected_version=1, config={"board": "different"})
    )
    client.patch(PATH, json=review(client)).raise_for_status()
    if running:
        service.run_task(task, "worker")
    else:
        assert service.get_task(old["id"])["state"] == "cancelled"
    service.run_task(service.claim_task("worker"), "worker")
    assert visits == (["example", "different"] if running else ["different"])
    assert not service.claim_task("worker")


def test_start_includes_reviewed_boards_and_the_exact_map_words(fresh, monkeypatch):
    """The owner can start without opening the list. A stale sheet grants nothing."""
    from chai.jobs.discovery.directory import DIRECTORY
    from jobs.test_managed_sources import employer, release
    from jobs.test_map import roles

    client, ws = fresh
    release(
        monkeypatch,
        21,
        employer(),
        DIRECTORY.items[1],
        employer("personio") | {"cities": ["Berlin"]},
    )
    client.patch(
        "/api/v1/settings", json={"expected_version": 0, "city": {"id": 2944388, "km": 10}}
    ).raise_for_status()
    roles(ws, "Baker")
    stale = review(client)
    ws.discovery.schedule_due()
    assert not ws.discovery.claim_task("owner")
    assert not ws.discovery.list_sources()["total"]
    assert stale["start"]["reviewed"]["names"] == ["Example Care", "career-ops Map"]
    assert stale["start"]["reviewed"]["searches"] == ["Baker Bremen"]
    roles(ws, "Teacher")
    assert client.patch(PATH, json=stale).status_code == 409
    assert not ws.discovery.list_sources()["total"]
    client.patch(PATH, json=review(client)).raise_for_status()
    assert ws.discovery.list_runs()["total"] == 2
    assert ws.discovery.source_selection()["confirmed"]["map_search"]["searches"] == [
        {"candidate_country": "DE", "query": "Teacher Bremen"}
    ]


@pytest.mark.parametrize("kind", ["greenhouse", "arbeitnow"])
@pytest.mark.parametrize("choice", ["start", "confirm", "upgrade"])
def test_national_sources_keep_the_chosen_city_and_open_or_unclear_places(
    discovery_clock, fresh, monkeypatch, kind, choice
):
    """The same scheduled check narrows a stored watch without losing its earlier ads."""
    from chai.jobs.discovery.directory import DIRECTORY, DirectoryEntry
    from discovery_fixtures import mock_http, open_gate
    from jobs.test_arbeitnow import board, posted
    from jobs.test_company_boards import greenhouse_board, greenhouse_post
    from jobs.test_managed_sources import employer, proposal, release

    client, ws = fresh
    service = ws.discovery
    entry = DIRECTORY.items[0] if kind == "arbeitnow" else employer() | {"cities": []}
    release(monkeypatch, DIRECTORY.revision, entry)
    open_gate(service, kind)
    patch_discovery(monkeypatch, "public_url", lambda url: url)

    def collect(ads):
        """Serve the listed jobs and run one scheduled task through the gate."""
        if kind == "arbeitnow":
            jobs = [posted(f"example-{n}", title, city, 1797613000) for n, title, city in ads]
            mock_http(monkeypatch, board([jobs], []))
        else:
            jobs = [greenhouse_post(n, n, title, city) for n, title, city in ads]
            greenhouse_board(monkeypatch, {"jobs": {"jobs": jobs}, "etag": None})
        service.schedule_due()
        task = service.claim_task("owner")
        assert task and not task["payload"]["manual"]
        service.run_task(task, "owner")
        assert service.get_task(task["id"])["state"] == "succeeded"

    selection = {"cities": ["Munich"], "kinds": [kind]}
    expected = {"Local", "National", "Unclear"}
    with monkeypatch.context() as old:
        if choice == "upgrade":
            release(old, 14, entry)
            old.setattr(DirectoryEntry, "_filters", lambda *_: {})
        if choice == "start":
            client.put(
                "/api/v1/preferences/looking_for",
                json={"expected_version": 0, "items": [{"text": "Where: Munich"}]},
            ).raise_for_status()
        else:
            client.post(CONFIRM, json=reviewed_body(client, **selection)).raise_for_status()
        client.patch(PATH, json=review(client)).raise_for_status()
        if choice == "upgrade":
            collect([(5, "Earlier", "Berlin")])
            expected.add("Earlier")
            discovery_clock.advance(86400)

    collect(
        [
            (1, "Local", "München"),
            (2, "Away", "Berlin, Germany"),
            (3, "National", "Germany"),
            (4, "Unclear", "To be decided"),
        ]
    )
    assert {job["title"] for job in ws.list_jobs()["items"]} == expected
    reviewed = service.review_source_confirmation(proposal(service, **selection))
    assert [row["effect"] for row in reviewed["items"]] == ["none"]
    assert not reviewed["stopping"]


def test_start_shows_the_city_sent_to_a_board_and_starts_the_local_sitemaps(fresh, monkeypatch):
    """The owner sees outgoing searches before starting all three new boards."""
    from chai.jobs.discovery.directory import DIRECTORY
    from jobs.test_managed_sources import release

    client, ws = fresh
    boards = [item for item in DIRECTORY.items if item.kind in ("radancy", "suxess", "typo3")]
    release(monkeypatch, DIRECTORY.revision, *boards)
    client.patch(
        "/api/v1/settings", json={"expected_version": 0, "city": {"id": 2867714, "km": 10}}
    ).raise_for_status()
    shown = review(client)
    assert set(shown["start"]["reviewed"]["names"]) == {
        "Munich Re",
        "BWI",
        "E.ON and Bayernwerk Netz",
    }
    assert shown["start"]["reviewed"]["searches"] == ["Munich"]
    client.patch(PATH, json=shown).raise_for_status()
    assert ws.discovery.list_runs()["total"] == 3


def test_review_shows_the_same_words_after_confirming_the_list(fresh, monkeypatch):
    """A later edit cannot change the confirmed words shown beside the outgoing city."""
    from chai.jobs.discovery.directory import DIRECTORY
    from jobs.test_managed_sources import release
    from jobs.test_map import roles, selection, suggest_titles

    client, ws = fresh
    boards = [item for item in DIRECTORY.items if item.kind in ("radancy", "career_ops")]
    release(monkeypatch, DIRECTORY.revision, *boards)
    city = {"id": 2867714, "km": 25}
    client.patch("/api/v1/settings", json={"expected_version": 0, "city": city}).raise_for_status()
    roles(ws, "Baker")
    suggest_titles(ws)
    expected = ["Baker Munich", "Pastry cook Munich", "Bäcker Munich", "Munich"]
    assert review(client)["start"]["reviewed"]["searches"] == expected
    body = selection(ws.discovery, kinds=["radancy", "career_ops"], circles=[city])
    client.post(CONFIRM, json=body.model_dump(mode="json")).raise_for_status()
    roles(ws, "Florist")
    shown = review(client)
    assert shown["start"]["reviewed"]["searches"] == expected
    client.patch(PATH, json=shown).raise_for_status()
    assert ws.discovery.list_runs()["total"] == 2
