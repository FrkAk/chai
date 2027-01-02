"""Automatic judging needs permission from a current owner for this provider."""

import json
from datetime import datetime
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from answers import say_yes
from chai.actors import OWNER, acting_as, token_actor
from chai.career import CareerImport, ProfileUpdate
from chai.desk import settings as preparation
from chai.errors import DomainError
from chai.jobs.judging import permission, settings
from chai.jobs.judging.person import person
from chai.jobs.judging.settings import MatchingUpdate
from chai.store.operations import enter_recovery, restore_database

PATH = "/api/v1/matching"


@pytest.fixture
def owner(app, owner_token):
    """Call the service with a current owner token, after the yes to Claude Code."""
    say_yes(app.state.workspace)
    with acting_as(token_actor(owner_token["id"], owner_token["name"])):
        yield app.state.workspace


def patch(ws, version, **fields):
    """Edit the settings as the calling token."""
    return settings.update(ws, None, MatchingUpdate(expected_version=version, **fields))


def take_back(ws):
    """End the yes to Claude Code."""
    body = permission.HarnessPermission(provider="claude", allowed=False)
    permission.update(ws, None, body)
    return settings.read(ws, None)


def facts(ws):
    """Facts about me, each with its tick."""
    with ws.db.connect() as conn:
        return person(conn, preview=True)["facts"]


GRANT = {"enabled": True, "provider": "claude", "daily_limit": 150}


def test_one_version_covers_choice_account_limit_and_permission(app, client, owner_token):
    """The other tab cannot activate its choice or overwrite part of the grant."""
    assert client.get(PATH).json()["harness"] is None
    grant = GRANT | {"expected_version": 0}
    refused = client.patch(PATH, json=grant)
    assert (refused.status_code, refused.json()["error"]["code"]) == (409, "permission")
    say_yes(app.state.workspace)
    say_yes(app.state.workspace, "codex", "other@example.org")
    nameless = client.patch(PATH, json={"expected_version": 0, "enabled": True})
    assert nameless.json()["error"]["code"] == "permission"
    saved = client.patch(PATH, json=grant).json()
    assert saved["state"] == "search_not_described"
    assert (saved["version"], saved["account"], saved["harness"]) == (
        1,
        "owner@example.org",
        "claude",
    )
    assert client.get("/api/v1/preparation").json()["harness"] is None
    other = GRANT | {"expected_version": 0, "provider": "codex", "daily_limit": 20}
    assert client.patch(PATH, json=other, headers=owner_token["headers"]).status_code == 409
    assert client.get(PATH).json() == saved
    changed = client.patch(PATH, json=other | {"expected_version": 1}).json()
    assert (changed["harness"], changed["account"]) == ("codex", "other@example.org")
    assert changed["daily_limit"] == 20
    stopped = client.patch(PATH, json={"expected_version": 2, "enabled": False}).json()
    assert stopped["state"] == "off" and stopped["harness"] == "codex"
    again = client.patch(PATH, json={"expected_version": 3, "enabled": True}).json()
    assert again == changed | {"version": 4}


def test_only_changes_are_saved_and_recorded(owner):
    """Events contain no model or account data."""
    assert patch(owner, 0, enabled=False, daily_limit=150)["version"] == 0
    assert owner.get_settings("matching")["data"] == {}
    saved = patch(owner, 0, **GRANT, model="claude-v1.2:3")
    assert patch(owner, 1, **GRANT) == saved
    grant = owner.get_settings("matching")["data"]["allowed"]
    assert grant["generation"] == 0
    assert datetime.fromisoformat(grant["at"]).tzinfo
    with pytest.raises(DomainError) as stale:
        patch(owner, 0, **GRANT)
    assert stale.value.details == {"id": "matching", "current_version": 1}
    events = owner.db.all("SELECT actor,payload FROM events WHERE kind='matching_updated'")
    assert len(events) == 1 and events[0]["actor"] == "owner"
    assert json.loads(events[0]["payload"]) == {
        "fields": ["allowed", "enabled", "model"],
        "provider": "claude",
        "version": 1,
    }
    changed = patch(owner, 1, provider="codex", model="a" * 60, daily_limit=1)
    assert changed["models"] == {
        "claude": saved["models"]["claude"],
        "codex": "a" * 60,
        "antigravity": None,
    }
    assert changed["harness"] == "claude"
    assert patch(owner, 2, provider="claude", model="")["models"]["claude"] is None
    assert patch(owner, 3, provider="claude", effort="low")["efforts"]["claude"] == "low"
    assert patch(owner, 4, provider="claude", effort="")["efforts"]["claude"] is None
    events = owner.db.all("SELECT payload FROM events WHERE kind='matching_updated' ORDER BY rowid")
    assert [json.loads(event["payload"])["fields"] for event in events[1:]] == [
        ["daily_limit", "model"],
        ["model"],
        ["effort"],
        ["effort"],
    ]


@pytest.mark.parametrize(
    "fields",
    [
        {"expected_version": -1},
        {"expected_version": False},
        {"enabled": 1},
        {"daily_limit": 0},
        {"daily_limit": 5001},
        {"daily_limit": 1.5},
        GRANT | {"account": "reader@example.org"},
        {"model": ""},
        {"effort": "low"},
        {"provider": "claude", "effort": "max"},
        {"provider": "claude", "effort": None},
        {"provider": "other"},
        {"allowed": {"claude": {"generation": 0}}},
        *({"provider": "codex", "model": model} for model in ("-flag", "a b", "a\n", "a" * 61)),
    ],
)
def test_invalid_edits(fields):
    """The owner must name the provider of a model and cannot pass flags or a stored grant."""
    with pytest.raises(ValidationError):
        MatchingUpdate.model_validate({"expected_version": 0} | fields)


def test_an_edit_names_the_version_it_is_about():
    """Only an answer about a limit of the plan has a version of its own."""
    with pytest.raises(ValidationError, match="expected_version"):
        MatchingUpdate(daily_limit=5)


def test_permission_is_specific_to_provider_generation_and_purpose(owner):
    """A CLI choice and its document permissions cannot grant automatic judging."""
    owner.set_settings(
        "preparation", {"harness": "unknown", "allowed": {"claude": {"generation": 0}}}
    )
    owner.set_settings(
        "matching", {"enabled": True, "allowed": {"claude": {"generation": 0, "at": "old"}}}
    )
    preparation.update(owner, preparation.PreparationInput(harness="claude", expected_version=1))
    assert settings.read(owner, None)["state"] == "not_allowed"
    assert patch(owner, 1, **GRANT)["state"] == "search_not_described"
    owner.preferences.update_preferences(
        "ruled_out", {"expected_version": 0, "items": [{"text": "Night shifts"}]}
    )
    preparation.update(owner, preparation.PreparationInput(harness="codex", expected_version=2))
    assert settings.read(owner, None)["harness"] == "claude"
    assert settings.read(owner, None)["state"] == "no_runner"
    owner.set_settings("generation", {"value": 1})
    fresh = owner.auth.create_token("New owner", kind="owner")
    with acting_as(token_actor(fresh["id"], fresh["name"])):
        assert settings.read(owner, None)["state"] == "not_allowed"


@pytest.mark.parametrize("hold", ["providers_closed", "recovery_required", "automation_paused"])
def test_a_hold_refuses_grants_but_allows_withdrawal(owner, hold):
    """A hold even refuses a repeated grant, without applying the rest of the patch."""
    patch(owner, 0, **GRANT)
    if hold == "providers_closed":
        owner.discovery.providers.closed = True
    elif hold == "recovery_required":
        owner.set_settings("recovery", {"cause": "unclean_stop"})
    else:
        owner.discovery.set_automation(True)
    with pytest.raises(DomainError) as held:
        patch(owner, 1, **(GRANT | {"daily_limit": 1}))
    assert (held.value.status, held.value.code) == (409, hold)
    result = take_back(owner)
    assert result["state"] == "off" and result["daily_limit"] == 150
    assert not owner.get_settings("matching")["data"]["allowed"]


@pytest.mark.parametrize("cause", ["unclean_stop", "restore"])
def test_recovery_clears_even_a_grant_for_the_next_generation(owner, token, tmp_path, cause):
    """A backup may repeat a JSON key and name the generation about to be entered."""
    preparation.update(owner, preparation.PreparationInput(harness="claude", expected_version=0))
    owner.preferences.update_preferences(
        "facts", {"expected_version": 0, "items": [{"text": "I need a work permit."}]}
    )
    (fact,) = facts(owner)
    patch(owner, 0, **GRANT, model="haiku", lines={"facts": [fact["id"]]})
    assert facts(owner)[0]["goes"]
    if cause == "restore":
        owner.db.execute("""UPDATE settings SET data=substr(data,1,length(data)-1) ||
            ',"allowed":{"provider":"claude","account":null,"id":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","generation":1,"at":"2026-12-01T00:00:00+00:00"}}'
            WHERE key='matching'""")
        backup = tmp_path / "backup.sqlite"
        owner.db.backup(backup)
        restore_database(owner, backup)
    else:
        with owner.db.transaction() as conn:
            enter_recovery(conn, cause)
    assert "allowed" not in owner.get_settings("matching")["data"]
    fresh = token(kind="owner")
    with acting_as(token_actor(fresh["id"], fresh["name"])):
        assert settings.read(owner, None)["state"] == "recovery_required"
        owner.discovery.complete_recovery()
        result = settings.read(owner, None)
        assert result["state"] == "not_allowed"
        assert result["enabled"] and result["models"]["claude"] == "haiku"
        assert not facts(owner)[0]["goes"]


@pytest.mark.parametrize("change", ["revoked", "expired", "ended", "future", "session"])
def test_owner_is_rechecked_after_authentication(app, owner_token, owner_session, change):
    """A stale session or token cannot grant permission even after a hold lifts."""
    ws = app.state.workspace
    request = SimpleNamespace(scope={}, cookies={ws.auth.cookie: owner_session[0]})
    actor = token_actor(owner_token["id"], owner_token["name"])
    if change == "session":
        actor = OWNER
        assert ws.auth.session(request)
        ws.auth.logout()
    elif change == "revoked":
        ws.auth.revoke_token(actor.id)
    elif change == "expired":
        ws.db.execute("UPDATE api_tokens SET expires_at='2000-01-01' WHERE id=?", (actor.id,))
    elif change == "ended":
        ws.set_settings("generation", {"value": 1})
    else:
        ws.db.execute("UPDATE api_tokens SET generation=1 WHERE id=?", (actor.id,))
    with acting_as(actor), pytest.raises(DomainError) as refused:
        settings.update(ws, request, MatchingUpdate(expected_version=0, **GRANT))
    assert refused.value.status == 401
    assert ws.get_settings("matching")["version"] == 0


BACKGROUND = "/api/v1/career/background"


def test_the_lines_that_go_change_without_another_yes(app, client):
    """Before a yes, while checks are on and during a pause. The next check gets the choice."""
    entry = {"kind": "experience", "title": "Engineer", "organization": "Example Works"}
    entry["narrative"] = "Moved Oberfeld"
    with acting_as(OWNER):
        app.state.career.import_entries(CareerImport(entries=[entry]))
    (line,) = [line["id"] for line in client.get(BACKGROUND).json()["lines"] if line["id"]]

    def save(*without):
        """Save the ticks as the page does."""
        version = client.get(PATH).json()["version"]
        body = {"expected_version": version, "lines": {"without": without}}
        return client.patch(PATH, json=body).raise_for_status().json()

    assert save(line)["version"] == 1
    assert "Oberfeld" not in client.get(BACKGROUND).json()["text"]
    say_yes(app.state.workspace)
    client.patch(PATH, json=GRANT | {"expected_version": 1}).raise_for_status()
    assert save()["enabled"] and "Oberfeld" in client.get(BACKGROUND).json()["text"]
    client.patch("/api/v1/automation", json={"paused": True}).raise_for_status()
    assert save(line)["version"] == 4 and save(line)["version"] == 4


def test_a_permission_without_an_account_asks_once_more(app, client):
    """Such a permission of an older version covers nobody, so checks wait for the question."""
    ws = app.state.workspace
    grant = {"provider": "claude", "account": None, "id": "a" * 32, "generation": 0, "at": "old"}
    ws.set_settings("matching", {"enabled": True, "allowed": grant})
    old = client.get(PATH).json()
    assert (old["state"], old["harness"], old["enabled"]) == ("not_allowed", None, True)
    refused = client.patch(PATH, json=GRANT | {"expected_version": 1})
    assert refused.json()["error"]["code"] == "permission"
    say_yes(ws, account=None)
    refused = client.patch(PATH, json=GRANT | {"expected_version": 1})
    assert refused.json()["error"]["code"] == "account_unknown"
    say_yes(ws)
    saved = client.patch(PATH, json=GRANT | {"expected_version": 1}).raise_for_status().json()
    assert saved["account"] == "owner@example.org"


def test_the_owner_sees_every_word_that_goes_beside_the_background(app, client):
    """The wishes keep the names in them, without the owner's own."""
    ws = app.state.workspace
    app.state.career.update_profile(ProfileUpdate(expected_version=1, name="Ari Fiction"))
    lines = [{"text": "No more work at Birkensteg GmbH, says Ari Fiction"}]
    ws.preferences.update_preferences("ruled_out", {"expected_version": 0, "items": lines})
    ws.preferences.update_settings({"expected_version": 0, "spoken_languages": ["en"]})
    assert client.get(BACKGROUND).json()["beside"] == {
        "looking_for": [],
        "ruled_out": ["No more work at Birkensteg GmbH, says"],
        "examples": [],
    }
