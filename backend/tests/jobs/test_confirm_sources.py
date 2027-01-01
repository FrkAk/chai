"""The owner looks over the reviewed sources once and confirms exactly what was shown."""

import pytest

from chai.errors import DomainError
from chai.jobs.discovery import SourceCreate
from chai.store.operations import enter_recovery, restore_database
from conftest import PASSWORD
from discovery_fixtures import mock_http, open_gate, patch_discovery
from jobs.test_arbeitnow import ROWS, board
from jobs.test_managed_sources import (
    REVIEW,
    SELECTION,
    confirm,
    confirmed_board,
    employer,
    proposal,
    release,
    selection_body,
    selection_without_reservations,
)

CONFIRM = "/api/v1/sources/directory/confirm"


def reviewed_body(client, **changes):
    """Review a proposal over REST and return the body that confirms it."""
    body = selection_body(client.get(SELECTION).json(), **changes)
    review = client.post(REVIEW, json=body)
    assert review.status_code == 200, review.text
    proof = {key: review.json()[key] for key in ("expected_confirmation_version", "review_digest")}
    return body | proof


def test_one_confirmation_leads_from_an_empty_workspace_to_a_job(app, client, monkeypatch):
    """Without career facts, a CV or a model, the first check starts from one confirmation."""
    discovery = app.state.discovery
    patch_discovery(monkeypatch, "public_url", lambda url: url)
    open_gate(discovery, "arbeitnow")
    calls = []
    mock_http(monkeypatch, board([ROWS], calls))

    body = reviewed_body(client, kinds=["arbeitnow"])
    assert client.get("/api/v1/sources").json()["total"] == 0
    confirmed = client.post(CONFIRM, json=body)
    assert confirmed.status_code == 200, confirmed.text
    state = confirmed.json()
    assert state["version"] == state["confirmation_version"] == 1
    assert state["selection"] == body["selection"]
    assert state["confirmed"] == {
        "revision": body["expected_directory_revision"],
        "selection_version": 1,
        "kinds": ["arbeitnow"],
        "omitted": sorted(
            {
                item["kind"]
                for item in discovery.source_directory()["items"]
                if "DE" in {item["country"], *item.get("other_countries", {})}
            }
            - {"arbeitnow"}
        ),
        "cities": None,
        "excluded_keys": [],
    }
    # A lost response can be recovered from the ordinary read.
    assert client.get(SELECTION).json() == state
    (source,) = client.get("/api/v1/sources").json()["items"]
    assert source["managed"] and source["enabled"] and source["last_outcome"] == "queued"

    assert not calls
    discovery.run_task(discovery.claim_task("worker"), "worker")
    (run,) = client.get("/api/v1/collection/runs").json()["items"]
    assert run["managed"] and run["state"] == "succeeded" and run["counts"]["created"]
    titles = {job["title"] for job in client.get("/api/v1/jobs").json()["items"]}
    assert "Platform Engineer (m/w/d)" in titles


def authority(db):
    """Read everything a confirmation may write."""
    tables = ("settings", "sources", "collection_runs", "tasks", "events")
    return [db.all(f"SELECT * FROM {table}") for table in tables]


@pytest.mark.parametrize(
    ("change", "status"),
    [
        ({"expected_version": 1}, 409),
        ({"expected_generation": 1}, 409),
        ({"expected_directory_revision": 1}, 409),
        ({"expected_confirmation_version": 1}, 409),
        ({"review_digest": "0" * 64}, 409),
        ({"selection": {"country": "DE", "cities": None, "kinds": [], "excluded_keys": []}}, 409),
        ({"expected_confirmation_version": False}, 422),
        ({"expected_confirmation_version": "0"}, 422),
        ({"expected_confirmation_version": -1}, 422),
        ({"expected_confirmation_version": None}, 422),
        ({"expected_version": False}, 422),
        ({"review_digest": None}, 422),
        ({"items": []}, 422),
    ],
)
def test_a_confirmation_that_differs_from_its_review_changes_nothing(app, client, change, status):
    """Stale versions conflict and loosely typed ones are invalid, all without a write."""
    body = reviewed_body(client, kinds=["arbeitnow"])
    before = authority(app.state.workspace.db)
    response = client.post(CONFIRM, json=body | change)
    assert response.status_code == status, response.text
    assert authority(app.state.workspace.db) == before


def test_a_confirmation_cannot_be_replayed(app, client):
    """A second submission of the same review conflicts instead of queueing more work."""
    body = reviewed_body(client, kinds=["arbeitnow"])
    assert client.post(CONFIRM, json=body).status_code == 200
    before = authority(app.state.workspace.db)
    replayed = client.post(CONFIRM, json=body)
    assert (replayed.status_code, replayed.json()["error"]["code"]) == (409, "conflict")
    assert authority(app.state.workspace.db) == before


@pytest.mark.parametrize("scope", ["interactive", "discovery", "matching"])
def test_no_agent_scope_can_review_or_confirm(app, client, token, scope):
    """Neither the discovery agent nor the matching runner can grant itself collection."""
    body, bearer = reviewed_body(client, kinds=["arbeitnow"]), token(scope=scope)["headers"]
    before = authority(app.state.workspace.db)
    client.cookies.clear()
    for path in (REVIEW, CONFIRM):
        denied = client.post(path, json=body, headers=bearer)
        assert (denied.status_code, denied.json()["error"]["code"]) == (403, "forbidden")
    assert authority(app.state.workspace.db) == before


def test_recovery_refuses_a_confirmation_until_it_is_complete(app, client):
    """A restored workspace grants nothing before the owner completes recovery."""
    db = app.state.workspace.db
    with db.transaction() as conn:
        enter_recovery(conn, "restore")
    auth = app.state.auth
    cookie, session = auth.login(PASSWORD)
    client.cookies.set(auth.cookie, cookie)
    client.headers["X-CSRF-Token"] = session["csrf"]
    body = reviewed_body(client, kinds=["arbeitnow"])
    before = authority(db)
    refused = client.post(CONFIRM, json=body)
    assert (refused.status_code, refused.json()["error"]["code"]) == (409, "recovery_required")
    assert authority(db) == before
    client.post("/api/v1/recovery/complete").raise_for_status()
    assert client.post(CONFIRM, json=body).status_code == 200


def test_a_restore_reports_the_withdrawn_confirmation(collection, monkeypatch, tmp_path):
    """The saved choice survives a restore while its confirmed scope reads as null."""
    workspace, service = collection
    confirmed_board(service, monkeypatch)
    before = service.source_selection()
    copy = tmp_path / "copy.sqlite"
    workspace.db.backup(copy)
    restore_database(workspace, copy)
    after = service.source_selection()
    assert before["confirmed"] and after["confirmed"] is None
    assert after["selection"] == before["selection"]
    assert after["confirmation_version"] == before["confirmation_version"] + 1


HOLDS = {
    "collection": (
        lambda client: client.patch(
            "/api/v1/collection", json={"expected_version": 0, "enabled": False}
        ),
        lambda client: client.get("/api/v1/collection").json()["enabled"] is False,
        lambda client: client.patch(
            "/api/v1/collection", json={"expected_version": 1, "enabled": True}
        ),
    ),
    "automation": (
        lambda client: client.patch("/api/v1/automation", json={"paused": True}),
        lambda client: client.get("/api/v1/automation").json()["paused"] is True,
        lambda client: client.patch("/api/v1/automation", json={"paused": False}),
    ),
    "provider": (
        lambda client: provider_switch(client, False),
        lambda client: provider(client)["policy"]["enabled"] is False,
        lambda client: provider_switch(client, True),
    ),
}


def provider(client):
    """Read the feed's provider as the page Where jobs come from lists it."""
    items = client.get("/api/v1/providers").json()["items"]
    return next(item for item in items if item["id"] == "arbeitnow")


def provider_switch(client, enabled):
    """Allow or hold every request to the feed."""
    body = {"expected_version": provider(client)["version"], "enabled": enabled}
    return client.patch("/api/v1/providers/arbeitnow", json=body)


@pytest.mark.parametrize("name", HOLDS)
def test_a_confirmation_under_a_hold_waits_and_existing_reads_say_why(app, client, name):
    """The choice is confirmed, its check stays queued and starts once the hold is lifted."""
    hold, shown, lift = HOLDS[name]
    hold(client).raise_for_status()
    assert client.post(CONFIRM, json=reviewed_body(client, kinds=["arbeitnow"])).is_success
    discovery = app.state.discovery
    assert discovery.claim_task("worker") is None
    (source,) = client.get("/api/v1/sources").json()["items"]
    assert source["last_run"]["state"] == "queued" and shown(client)
    lift(client).raise_for_status()
    assert discovery.claim_task("worker")["source_id"] == source["id"]


def watches(service):
    """Read the managed rows and how many checks each one has had."""
    rows = service.db.all(
        "SELECT s.*,(SELECT count(*) FROM collection_runs r WHERE r.source_id=s.id) AS runs "
        "FROM sources s WHERE s.id GLOB 'managed_*'"
    )
    return {row["id"]: row for row in rows}


def confirmed_effects(service, **choice):
    """Confirm a proposal and check every row against the effects its review announced."""
    body = proposal(service, **choice)
    before, review = watches(service), service.review_source_confirmation(body)
    assert watches(service) == before
    confirm(service, body, review)
    after = watches(service)

    announced = {row["watch"]["id"]: row["effect"] for row in review["items"] if row["watch"]}
    announced |= {row["id"]: "stop" for row in review["stopping"]}
    for source_id, old in before.items():
        new = after[source_id]
        if new["version"] == old["version"]:
            effect = "none"
        elif not new["enabled"]:
            effect = "stop"
        else:
            effect = "change" if old["enabled"] else "start"
        assert announced.get(source_id, "none") == effect
        assert new["runs"] - old["runs"] == (effect in ("start", "change"))
    created = [after[source_id] for source_id in after.keys() - before.keys()]
    assert all(row["enabled"] and row["runs"] == 1 for row in created)
    starting = [row for row in review["items"] if row["effect"] == "start" and not row["watch"]]
    assert len(created) == len(starting)

    # The same choice then has nothing left to do.
    again = service.review_source_confirmation(proposal(service, **choice))
    assert {row["effect"] for row in again["items"]} <= {"none"} and not again["stopping"]
    return {row["key"]: row["effect"] for row in review["items"]}, [
        row["name"] for row in review["stopping"]
    ]


@pytest.fixture
def care(collection, monkeypatch):
    """Confirm a fictional clinic's board in Bremen and offer a bakery in Hamburg."""
    _, service = collection
    clinic = employer() | {"name": "Clinic"}
    bakery = employer("personio") | {"key": "bakery", "name": "Bakery", "cities": ["Hamburg"]}
    release(monkeypatch, 2, clinic, bakery)
    assert confirmed_effects(service, kinds=["greenhouse"], cities=["Bremen"]) == (
        {"greenhouse-care": "start"},
        [],
    )
    return service


@pytest.mark.parametrize(
    ("choice", "items", "stopping"),
    [
        ({"kinds": ["greenhouse"], "cities": ["Bremen"]}, {"greenhouse-care": "none"}, []),
        (
            {"kinds": ["greenhouse", "personio"]},
            {"greenhouse-care": "none", "bakery": "start"},
            [],
        ),
        ({"kinds": ["personio"], "cities": ["Hamburg"]}, {"bakery": "start"}, ["Clinic"]),
        ({"kinds": []}, {}, ["Clinic"]),
        (
            {"kinds": ["greenhouse"], "excluded_keys": ["greenhouse-care"]},
            {"greenhouse-care": "stop"},
            [],
        ),
    ],
)
def test_confirming_does_what_the_review_announced(care, choice, items, stopping):
    """Region, provider and exclusion changes start and stop exactly the announced watches."""
    assert confirmed_effects(care, **choice) == (items, stopping)


def test_a_release_not_yet_applied_is_announced_before_it_changes_a_watch(care, monkeypatch):
    """A new release's settings and removals appear in a review that precedes the worker."""
    slower = employer() | {"name": "Clinic", "schedule": {"minutes": 240}}
    release(monkeypatch, 3, slower)
    choice = {"kinds": ["greenhouse"], "cities": ["Bremen"]}
    assert confirmed_effects(care, **choice) == ({"greenhouse-care": "change"}, [])
    release(monkeypatch, 4, employer("personio"))
    assert confirmed_effects(care, kinds=["personio"]) == ({"personio-care": "start"}, ["Clinic"])


def test_a_saved_provider_that_a_release_drops_must_be_removed_first(collection):
    """An unchanged review conflicts, and one without the dropped provider can be confirmed."""
    _, service = collection
    selection_without_reservations(service, kinds=["arbeitnow", "retired"])
    with pytest.raises(DomainError) as dropped:
        service.review_source_confirmation(proposal(service, kinds=["arbeitnow", "retired"]))
    assert (dropped.value.status, dropped.value.code) == (409, "directory_conflict")
    assert confirmed_effects(service, kinds=["arbeitnow"]) == ({"arbeitnow-de": "start"}, [])


def test_manual_sources_keep_precedence_and_their_removal_needs_a_review(care):
    """A manual watch stops the directory's. Confirming after its removal restarts it."""
    choice = {"kinds": ["greenhouse"], "cities": ["Bremen"]}
    manual = care.create_source(
        SourceCreate(name="Mine", kind="greenhouse", config={"board": "example-care"})
    )
    (item,) = care.review_source_confirmation(proposal(care, **choice))["items"]
    assert item["status"] == "manual" and not item["watch"]["enabled"]
    assert confirmed_effects(care, **choice) == ({"greenhouse-care": "none"}, [])
    care.delete_source(manual["id"], manual["version"])
    # The board stays held until this review is confirmed.
    care.schedule_due()
    assert not care.list_tasks(state="queued")["items"]
    assert confirmed_effects(care, **choice) == ({"greenhouse-care": "start"}, [])


def test_only_directory_sources_and_their_checks_are_marked_managed(app, client, monkeypatch):
    """Clients learn who controls a source without reading its ID."""
    discovery = app.state.discovery
    source_id = confirmed_board(discovery, monkeypatch)
    manual = client.post(
        "/api/v1/sources", json={"name": "Mine", "kind": "arbeitnow", "enabled": True}
    ).json()
    assert manual["managed"] is manual["last_run"]["managed"] is False
    listed = client.get("/api/v1/sources").json()["items"]
    assert {row["id"]: row["managed"] for row in listed} == {source_id: True, manual["id"]: False}
    detail = client.get(f"/api/v1/sources/{source_id}").json()
    assert detail["managed"] and detail["last_run"]["managed"]
    assert [run["managed"] for run in detail["recent_runs"]] == [True]
    client.delete(
        f"/api/v1/sources/{manual['id']}", params={"expected_version": manual["version"]}
    ).raise_for_status()
    runs = client.get("/api/v1/collection/runs").json()["items"]
    assert {run["source_name"]: run["managed"] for run in runs} == {
        "Example Care": True,
        "Mine": False,
    }
    assert all("source_snapshot" not in run for run in runs)
    (task,) = discovery.list_tasks(source_id=source_id)["items"]
    cancelled = client.post(f"/api/v1/collection/runs/{task['run_id']}/cancel").json()
    assert cancelled["managed"] and cancelled["state"] == "cancelled"


def test_only_owner_places_and_words_can_start_the_list_on_upgrade(app, client, token, monkeypatch):
    """An agent's wishes grant neither a place nor words to send to the Map."""
    from chai.jobs.discovery.directory import DIRECTORY

    release(monkeypatch, 21, employer(), DIRECTORY.items[1])
    service = app.state.discovery
    service.schedule_due()
    assert not service.list_sources()["total"]
    agent = token()["headers"]
    city = {"expected_version": 0, "city": {"id": 2944388, "km": 10}}
    assert client.patch("/api/v1/settings", json=city, headers=agent).status_code == 403
    client.put(
        "/api/v1/preferences/looking_for",
        headers=agent,
        json={
            "expected_version": 0,
            "items": [{"text": "Where: Bremen"}, {"text": "Roles: Baker"}],
        },
    ).raise_for_status()
    service.schedule_due()
    assert not service.list_sources()["total"]
    client.patch("/api/v1/settings", json=city).raise_for_status()
    service.schedule_due()
    assert [s["kind"] for s in service.list_sources()["items"]] == ["greenhouse"]
    assert service.source_selection()["confirmed"]["added"] == 1


def test_upgrade_keeps_unticked_providers_and_boards_off_while_paused(app, client, monkeypatch):
    """A new board in the same city starts only after the owner lifts the pause."""
    service = app.state.discovery
    clinic = employer()
    bakery = employer("personio")
    release(monkeypatch, 20, clinic, bakery)
    confirm(service, proposal(service, kinds=["greenhouse"], excluded_keys=[clinic["key"]]))
    service.set_automation(True)
    release(
        monkeypatch, 21, clinic, bakery, clinic | {"key": "other", "config": {"board": "other"}}
    )
    service.schedule_due()
    assert service.claim_task("owner") is None
    (added,) = service.list_sources()["items"]
    assert added["config"]["board"] == "other" and added["enabled"]
    assert service.source_selection()["confirmed"]["added"] == 1
    service.set_automation(False)
    assert service.claim_task("owner")["source_id"] == added["id"]


def test_a_restore_before_any_choice_does_not_grant_the_defaults(
    app, client, monkeypatch, tmp_path
):
    """A backed-up city alone gives no authority after recovery."""
    release(monkeypatch, 21, employer())
    client.patch(
        "/api/v1/settings", json={"expected_version": 0, "city": {"id": 2944388, "km": 10}}
    ).raise_for_status()
    ws = app.state.workspace
    copy = tmp_path / "copy.sqlite"
    ws.db.backup(copy)
    restore_database(ws, copy)
    ws.discovery.schedule_due()
    assert not ws.discovery.list_sources()["total"]
    ws.discovery.complete_recovery()
    ws.discovery.schedule_due()
    assert not ws.discovery.claim_task("owner")
    assert not ws.discovery.list_sources()["total"]
