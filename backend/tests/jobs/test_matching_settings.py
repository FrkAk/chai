"""Automatic judging needs permission from a current owner for this provider."""

import json
from datetime import datetime
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from answers import agreed, answered, person_version
from chai.actors import OWNER, acting_as, token_actor
from chai.assistant import detection
from chai.career import CareerImport, ProfileUpdate, background
from chai.desk import settings as preparation
from chai.errors import DomainError
from chai.jobs.judging import login_ids, settings
from chai.jobs.judging.settings import MatchingUpdate
from chai.models import JobJudge
from chai.store.operations import enter_recovery, restore_database
from jobs.test_matching_queue import add
from preparation_fixtures import career_entry

PATH = "/api/v1/matching"


@pytest.fixture
def owner(app, owner_token):
    """Call the service with a current owner token."""
    with acting_as(token_actor(owner_token["id"], owner_token["name"])):
        yield app.state.workspace


def patch(ws, version, **fields):
    """Edit the settings as the calling token."""
    return settings.update(ws, None, MatchingUpdate(expected_version=version, **fields))


GRANT = {
    "enabled": True,
    "provider": "claude",
    "allowed": True,
    "daily_limit": 150,
    "account": "reader@example.org",
}


def test_one_version_covers_choice_account_limit_and_permission(client, owner_token):
    """The other tab cannot activate its choice or overwrite part of the grant."""
    assert client.get(PATH).json()["harness"] is None
    grant = GRANT | {"expected_version": 0, "agreed": agreed(client)}
    assert client.patch(PATH, json={"expected_version": 0, "enabled": True}).status_code == 422
    saved = client.patch(PATH, json=grant).json()
    assert saved["state"] == "search_not_described"
    assert (saved["version"], saved["account"], saved["harness"]) == (1, GRANT["account"], "claude")
    assert client.get("/api/v1/preparation").json()["harness"] is None
    other = GRANT | {"expected_version": 0, "provider": "codex"}
    other |= {
        "account": "other@example.org",
        "daily_limit": 20,
        "agreed": agreed(client, provider="codex"),
    }
    assert client.patch(PATH, json=other, headers=owner_token["headers"]).status_code == 409
    assert client.get(PATH).json() == saved
    changed = client.patch(PATH, json=other | {"expected_version": 1}).json()
    assert (changed["harness"], changed["account"]) == ("codex", "other@example.org")
    assert changed["daily_limit"] == 20
    stopped = client.patch(PATH, json={"expected_version": 2, "enabled": False}).json()
    assert stopped["state"] == "off" and stopped["harness"] == "codex"
    ended = client.patch(PATH, json={"expected_version": 3, "allowed": False}).json()
    assert ended["harness"] is ended["account"] is None
    assert ended["state"] == "off"


def test_only_changes_are_saved_and_recorded(owner):
    """Events contain no model or account data."""
    assert patch(owner, 0, enabled=False, daily_limit=150, allowed=False)["version"] == 0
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
        *({k: v for k, v in GRANT.items() if k != missing} for missing in GRANT),
        GRANT | {"account": " "},
        GRANT | {"account": None},
        GRANT | {"enabled": False},
        {"allowed": False, "enabled": True},
        {"model": ""},
        {"effort": "low"},
        {"provider": "claude", "effort": "max"},
        {"provider": "claude", "effort": None},
        {"provider": "other"},
        {"provider": "codex", "allowed": "yes"},
        {"provider": "codex", "allowed": None},
        {"allowed": {"claude": {"generation": 0}}},
        *({"provider": "codex", "model": model} for model in ("-flag", "a b", "a\n", "a" * 61)),
    ],
)
def test_invalid_edits(fields):
    """The owner must name the provider and cannot pass flags or a stored grant."""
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
    assert patch(owner, 1, **GRANT)["state"] == "not_allowed"
    yes = {"person_version": person_version(owner), "model": "sonnet", "effort": "medium"}
    assert patch(owner, 2, **GRANT, agreed=yes)["state"] == "search_not_described"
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
    result = patch(owner, 1, allowed=False)
    assert result["state"] == "off" and result["daily_limit"] == 150
    assert "allowed" not in owner.get_settings("matching")["data"]


@pytest.mark.parametrize("cause", ["unclean_stop", "restore"])
def test_recovery_clears_even_a_grant_for_the_next_generation(owner, token, tmp_path, cause):
    """A backup may repeat a JSON key and name the generation about to be entered."""
    preparation.update(owner, preparation.PreparationInput(harness="claude", expected_version=0))
    patch(owner, 0, **GRANT, model="haiku")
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


@pytest.mark.parametrize("change", ["revoked", "expired", "ended", "future", "session"])
def test_owner_is_rechecked_after_authentication(app, owner_token, owner_session, change):
    """A stale session or token cannot grant permission even after a hold lifts."""
    ws = app.state.workspace
    request = SimpleNamespace(cookies={ws.auth.cookie: owner_session[0]})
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


def allow(client, version, read, *without):
    """Say yes to all that the owner read, without some lines of Profile."""
    yes = {"person_version": read, "without": without, "model": "sonnet", "effort": "medium"}
    return client.patch(PATH, json={"expected_version": version, "agreed": yes})


def test_checks_wait_for_the_yes_to_what_goes(app, client):
    """A permission without it covers no check, and the yes names what was on the screen."""
    seen = client.get(BACKGROUND).json()["person_version"]
    refused = allow(client, 0, seen)
    assert (refused.status_code, refused.json()["error"]["code"]) == (409, "not_allowed")
    ws = app.state.workspace
    ws.preferences.update_preferences(
        "ruled_out", {"expected_version": 0, "items": [{"text": "Night shifts"}]}
    )
    saved = client.patch(PATH, json=GRANT | {"expected_version": 0}).json()
    assert (saved["background"], saved["state"]) == (False, "not_allowed")
    entry = {"kind": "experience", "title": "Engineer", "organization": "Example Works"}
    entry["narrative"] = "Moved Oberfeld"
    with acting_as(OWNER):
        app.state.career.import_entries(CareerImport(entries=[entry]))
    refused = allow(client, 1, seen)
    assert (refused.status_code, refused.json()["error"]["code"]) == (409, "person_changed")
    text = client.get(BACKGROUND).json()
    saved = allow(client, 1, text["person_version"]).json()
    assert (saved["background"], saved["version"]) == (True, 2)
    assert saved["state"] != "not_allowed"
    # Neither turning checks off and on nor the same yes again asks twice.
    client.patch(PATH, json={"expected_version": 2, "enabled": False})
    assert client.patch(PATH, json=GRANT | {"expected_version": 3}).json()["background"] is True
    (line,) = [line["id"] for line in text["lines"] if line["id"]]
    text = client.get(BACKGROUND).json()
    assert allow(client, 4, text["person_version"], line).json()["version"] == 5
    assert "Oberfeld" not in client.get(BACKGROUND).json()["text"]


def test_one_yes_covers_the_checks_and_the_background(client):
    """What a person allows on one page is one call, and taking it back ends both."""
    whole = GRANT | {"agreed": agreed(client)}
    saved = client.patch(PATH, json=whole | {"expected_version": 0}).json()
    assert (saved["background"], saved["account"], saved["version"]) == (True, GRANT["account"], 1)
    ended = client.patch(PATH, json={"expected_version": 1, "allowed": False}).json()
    assert (ended["background"], ended["account"]) == (False, None)
    refused = client.patch(PATH, json={"expected_version": 2, "agreed": False})
    assert refused.status_code == 422


def test_a_country_goes_along_with_the_yes(client):
    """The yes names the country that was on the screen, and holds for a later one."""

    def live(version, country):
        change = {"expected_version": version, "country": country}
        assert client.patch("/api/v1/settings", json=change).status_code == 200

    client.patch(PATH, json=GRANT | {"expected_version": 0})
    seen = client.get(BACKGROUND).json()["person_version"]
    live(0, "DE")
    refused = allow(client, 1, seen)
    assert (refused.status_code, refused.json()["error"]["code"]) == (409, "person_changed")
    text = client.get(BACKGROUND).json()
    assert "Lives in: Germany" in text["text"]
    assert allow(client, 1, text["person_version"]).json()["background"] is True
    live(1, "AT")
    assert client.get(PATH).json()["background"] is True
    assert client.get(BACKGROUND).json()["person_version"] != text["person_version"]


@pytest.mark.parametrize("other", [{"account": "other@example.org"}, {"provider": "codex"}])
def test_the_background_goes_to_no_other_account(client, other):
    """Who allows another program or account reads it again."""
    client.patch(PATH, json=GRANT | {"expected_version": 0})
    assert allow(client, 1, client.get(BACKGROUND).json()["person_version"]).json()["background"]
    assert not client.patch(PATH, json=GRANT | other | {"expected_version": 2}).json()["background"]


def test_changing_accounts_ends_background_permission(app, client):
    """Refuse to send background after the account changes."""
    read = client.get(BACKGROUND).json()["person_version"]
    client.patch(PATH, json=GRANT | {"expected_version": 0})
    ws = app.state.workspace
    allowed = ws.get_settings("matching")["data"]["allowed"]["id"]
    ws.set_settings("matching_runtime", {"started": [], "changed_permission": allowed})
    refused = allow(client, 1, read)
    assert (refused.status_code, refused.json()["error"]["code"]) == (409, "account_changed")


def test_a_new_kind_of_fact_needs_a_new_yes(client, monkeypatch):
    """The yes of today does not hold for what a later chai counts."""
    client.patch(PATH, json=GRANT | {"expected_version": 0})
    allow(client, 1, client.get(BACKGROUND).json()["person_version"])
    monkeypatch.setattr(background, "FORM", background.FORM + 1)
    assert client.get(PATH).json()["background"] is False


def test_a_new_yes_sends_the_newly_included_line_only_to_the_workspace_shown(
    app, client, token, monkeypatch
):
    """A fresh permission under the same email ends the previous workspace's handouts."""
    ws = app.state.workspace
    runner = token(scope="matching")["headers"]
    place = "one"

    def probe(name, *, details):
        """Show the same invented address in either workspace."""
        return detection._empty("signed_in") | {"account": GRANT["account"], "workspace": place}

    def take(**body):
        """Ask for a challenge or present the permission checked by the runner."""
        return client.post(PATH + "/next", headers=runner, json=body).raise_for_status().json()

    monkeypatch.setattr(detection, "probe", probe)
    ws.preferences.update_preferences(
        "looking_for", {"expected_version": 0, "items": [{"text": "Teacher"}]}
    )
    with acting_as(OWNER):
        career_entry(ws.career, "Teacher", kind="experience", narrative="Taught chemistry")
    text = client.get(BACKGROUND).json()
    (line,) = [row["id"] for row in text["lines"] if row["id"]]
    grant = GRANT | {"provider": "codex"}
    first = grant | {
        "expected_version": 0,
        "login_version": client.get("/api/v1/ai").json()["codex"]["login_version"],
        "agreed": agreed(client, provider="codex") | {"without": [line]},
    }
    saved = client.patch(PATH, json=first).raise_for_status().json()
    add(ws, "Teacher")
    old = take()["permission"]
    assert "Taught chemistry" not in take(ready=old)["background"]

    place = "two"
    login = client.get("/api/v1/ai?refresh=true").json()["codex"]
    turn_on = grant | {
        "expected_version": saved["version"],
        "login_version": login["login_version"],
    }
    assert client.patch(PATH, json=turn_on).raise_for_status().json()["version"] == saved["version"]
    client.patch(
        PATH, json=turn_on | {"agreed": agreed(client, provider="codex")}
    ).raise_for_status()
    assert not ws.get_settings("matching_runtime")["data"]["pending"]
    job = add(ws, "Maths teacher")
    challenge = take(ready=old)
    assert challenge["wait"] == "check_cli" and "job" not in challenge
    permission = challenge["permission"]
    assert challenge["account_digest"] not in login_ids(GRANT["account"], "one", permission)
    assert challenge["account_digest"] in login_ids(GRANT["account"], "two", permission)
    handout = take(ready=permission)
    assert handout["job"]["id"] == job
    assert "Taught chemistry" in handout["background"]


def test_a_repeated_yes_cannot_drop_the_workspace_after_a_login_mismatch(
    app, client, token, monkeypatch
):
    """Only a new decision after the report can allow an address without a workspace."""
    ws = app.state.workspace
    runner = token(scope="matching")["headers"]
    place = "one"

    def probe(name, *, details):
        """Keep the same email when Codex stops naming the workspace."""
        return detection._empty("signed_in") | {"account": GRANT["account"], "workspace": place}

    def approval():
        """Read the current settings and sign-in before agreeing."""
        return GRANT | {
            "provider": "codex",
            "expected_version": client.get(PATH).json()["version"],
            "login_version": client.get("/api/v1/ai?refresh=true").json()["codex"]["login_version"],
            "agreed": agreed(client, provider="codex"),
        }

    monkeypatch.setattr(detection, "probe", probe)
    ws.preferences.update_preferences(
        "looking_for", {"expected_version": 0, "items": [{"text": "Teacher"}]}
    )
    client.patch(PATH, json=approval()).raise_for_status()
    add(ws, "Teacher")
    original = ws.get_settings("matching")
    grant = original["data"]["allowed"]
    assert grant["workspace"] == place
    place = None
    yes = approval()
    client.patch(PATH, json=yes).raise_for_status()
    assert ws.get_settings("matching") == original

    mismatch = {"harness": "codex", "state": "account_changed", "permission": grant["id"]}
    client.post(PATH + "/report", headers=runner, json=mismatch).raise_for_status()
    held = client.get(PATH).json()
    assert held["state"] == "account_changed"
    refused = client.patch(PATH, json=yes)
    assert refused.status_code == 409
    assert refused.json()["error"]["details"]["current_version"] == held["version"]
    assert held["version"] == original["version"] + 1
    assert ws.get_settings("matching")["data"] == original["data"]
    client.post(PATH + "/report", headers=runner, json=mismatch).raise_for_status()
    assert client.get(PATH).json() == held
    events = ws.db.all("SELECT payload FROM events WHERE kind='matching_updated' ORDER BY rowid")
    assert [json.loads(row["payload"])["version"] for row in events] == [1, 2]

    saved = client.patch(PATH, json=approval()).raise_for_status().json()
    assert saved["state"] == "judging"
    assert "workspace" not in ws.get_settings("matching")["data"]["allowed"]
    client.post(PATH + "/report", headers=runner, json=mismatch).raise_for_status()
    assert client.get(PATH).json() == saved


def test_a_permission_names_the_workspace_that_was_shown(owner):
    """An earlier one takes it along when checks are turned on. Another one needs a new yes."""

    def seen(workspace):
        """The last look at the programs found the account in this workspace."""
        owner.ai.programs = {"claude": {"account": GRANT["account"], "workspace": workspace}}

    def saved():
        """The workspace of the permission, and whether it covers the background."""
        grant = owner.get_settings("matching")["data"]["allowed"]
        return grant.get("workspace"), "background" in grant

    whole = GRANT | {
        "agreed": {"person_version": person_version(owner), "model": "sonnet", "effort": "medium"}
    }
    patch(owner, 0, **whole)
    assert saved() == (None, True)
    seen("one")
    patch(owner, 1, **GRANT)
    assert saved() == ("one", True)
    seen("two")
    patch(owner, 2, enabled=False)
    patch(owner, 3, **GRANT)
    assert saved() == ("one", True)
    permission = owner.get_settings("matching")["data"]["allowed"]["id"]
    owner.set_settings("matching_runtime", {"started": [], "changed_permission": permission})
    patch(owner, 4, **GRANT)
    assert saved() == ("two", False)
    seen(None)
    owner.set_settings(
        "matching_runtime",
        {
            "started": [],
            "changed_permission": owner.get_settings("matching")["data"]["allowed"]["id"],
        },
    )
    patch(owner, 5, **whole)
    assert saved() == (None, True)


@pytest.mark.parametrize("form", [background.FORM, None])
def test_a_yes_for_a_login_without_an_account_asks_once_more(app, client, form):
    """A missing account invalidates the permission, even with a matching background."""
    ws = app.state.workspace
    ws.preferences.update_preferences(
        "ruled_out", {"expected_version": 0, "items": [{"text": "Night shifts"}]}
    )
    whole = GRANT | {"agreed": agreed(client)}
    client.patch(PATH, json=whole | {"expected_version": 0})
    data = ws.get_settings("matching")["data"]
    data["allowed"] |= {"account": None, "background": form}
    version = ws.set_settings("matching", data)["version"]
    old = client.get(PATH).json()
    assert (old["state"], old["harness"], old["enabled"]) == ("not_allowed", None, True)
    assert (old["account"], old["background"]) == (None, False)
    yes = client.get(BACKGROUND).json()["person_version"]
    assert allow(client, version, yes).json()["error"]["code"] == "not_allowed"
    saved = client.patch(PATH, json=whole | {"expected_version": version}).json()
    assert saved["state"] == "no_runner"
    assert (saved["account"], saved["background"]) == (GRANT["account"], True)


def put_aside(ws):
    """The owner puts a job aside that a program judged as a fit."""
    job = ws.ingest_job({"title": "Baker", "posting": "Day shifts only."})
    item = answered("fits", ("Day shifts only", "yes"))
    item |= {"job_id": job["id"], "content_version": 1}
    judged = ws.judge_jobs(JobJudge(person_version=person_version(ws), items=[item]))
    assert judged["succeeded"] == 1
    ws.set_triage(job["id"], "dismissed", None, "No more work at Birkensteg GmbH")


def rule_out(ws):
    """The owner names an employer in I rule out."""
    ws.preferences.update_preferences(
        "ruled_out",
        {"expected_version": 1, "items": [{"text": "No more work at Birkensteg GmbH"}]},
    )


@pytest.mark.parametrize("change", [put_aside, rule_out])
def test_a_sheet_that_is_old_allows_nothing(app, client, change):
    """A line that was added while the owner read is one they have not seen."""
    ws = app.state.workspace
    ws.preferences.update_preferences(
        "ruled_out", {"expected_version": 0, "items": [{"text": "Night shifts"}]}
    )
    grant = GRANT | {"expected_version": 0}
    old = agreed(client)
    with acting_as(OWNER):
        change(ws)
    refused = client.patch(PATH, json=grant | {"agreed": old})
    assert (refused.status_code, refused.json()["error"]["code"]) == (409, "person_changed")
    assert client.get(PATH).json()["version"] == 0
    assert "Birkensteg" in json.dumps(client.get(BACKGROUND).json()["beside"])
    saved = client.patch(PATH, json=grant | {"agreed": agreed(client)}).json()
    assert saved["state"] != "not_allowed" and saved["background"]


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
