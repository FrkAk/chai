"""One yes for a harness and its account covers all that chai asks it."""

from answers import agreed
from assistant.test_answer import APPROVED
from assistant.test_cv_run import ACCOUNT, CODEX, LOGIN
from chai.assistant import answer
from chai.jobs.judging import login_version
from chai.store.operations import enter_recovery
from cli.test_match import UNSEEN, clis  # noqa: F401
from jobs.test_verdicts import LOOKING_FOR, add_job, describe

PATH = "/api/v1/ai"
TOOLS = '{"mcpServers":{"notes":{}}}'


def see(client, program, refresh=True):
    """The sign-in and the yes as the dashboard reads them."""
    return client.get(PATH, params={"refresh": refresh}).raise_for_status().json()[program]


def change(client, program, allowed=True, **fields):
    """Press the button under the question, with the sign-in that stands in it."""
    body = {"provider": program, "allowed": allowed}
    if allowed:
        login = see(client, program, refresh=False)
        body |= {key: login.get(key) for key in ("account", "login_version")}
    return client.patch(PATH, json=body | fields)


def other(login):
    """The same harness with another person signed in."""
    return {"stdout": [login["stdout"][0].replace(ACCOUNT, "ben@example.org")]}


def allowed(client, program, account):
    """Whether a chat may send with the account of its preview."""
    with client.app.state.workspace.db.connect() as conn:
        return answer.allowed(conn, program, account)


def test_the_yes_holds_for_its_account_until_it_is_taken_back(client, clis):  # noqa: F811
    """One account at a time: a yes for the next one ends the yes for the one before."""
    clis("claude", {}, login=LOGIN)
    assert see(client, "claude")["permission"] is None
    assert not allowed(client, "claude", ACCOUNT)
    saved = change(client, "claude").raise_for_status().json()
    assert saved["claude"]["permission"]["account"] == ACCOUNT and not saved["codex"]["permission"]
    assert allowed(client, "claude", ACCOUNT) and not allowed(client, "codex", APPROVED)
    clis("claude", {}, login=other(LOGIN))
    seen = see(client, "claude")["permission"]
    assert seen["account"] == ACCOUNT and not seen["current"]
    assert not allowed(client, "claude", "ben@example.org")
    change(client, "claude").raise_for_status()
    assert allowed(client, "claude", "ben@example.org") and not allowed(client, "claude", ACCOUNT)
    change(client, "claude", allowed=False).raise_for_status()
    assert see(client, "claude")["permission"] is None
    records = client.app.state.workspace.db.all("SELECT kind,payload FROM events")
    assert [row["kind"] for row in records] == ["harness_allowed"] * 2 + ["harness_taken_back"]
    assert "example.org" not in str(records)


def test_a_codex_workspace_counts_as_an_account(client, clis):  # noqa: F811
    """A private and a work workspace can have the same address."""
    clis("codex", {}, login=CODEX | {"workspace": "workspace-1"})
    see(client, "codex")
    change(client, "codex").raise_for_status()
    assert allowed(client, "codex", APPROVED)
    assert not allowed(client, "codex", APPROVED | {"workspace_digest": "another"})
    clis("codex", {}, login=CODEX | {"workspace": "workspace-2"})
    assert not see(client, "codex")["permission"]["current"]


def test_new_antigravity_tools_keep_the_yes(client, clis, tmp_path):  # noqa: F811
    """The question names what starts with it. A tool added later does not ask again."""
    clis("antigravity", {})
    see(client, "antigravity")
    change(client, "antigravity").raise_for_status()
    root = tmp_path / ".gemini/config"
    root.mkdir(parents=True)
    (root / "mcp_config.json").write_text(TOOLS)
    login = see(client, "antigravity")
    assert login["startup"]["servers"] == ["notes"] and login["permission"]["current"]


def test_a_yes_to_job_checks_covers_the_rest(client, clis, token):  # noqa: F811
    """Nobody who allowed job checks is asked again. Taking the yes back ends them too."""
    clis("claude", {}, login=LOGIN)
    ws = client.app.state.workspace
    describe(ws.preferences, "looking_for", 0, LOOKING_FOR)
    job = add_job(ws)["id"]
    checks = {"provider": "claude", "enabled": True, "allowed": True, "daily_limit": 150}
    checks |= {"expected_version": 0, "account": ACCOUNT, "agreed": agreed(client)}
    client.patch("/api/v1/matching", json=checks).raise_for_status()
    seen = see(client, "claude")["permission"]
    assert seen["account"] == ACCOUNT and seen["current"] and seen["at"]
    ready = {"ready": ws.get_settings("matching")["data"]["allowed"]["id"]}
    runner = token(scope="matching")["headers"]
    taken = client.post("/api/v1/matching/next", headers=runner, json=ready).raise_for_status()
    assert taken.json()["job"]["id"] == job
    clis("claude", {}, login=other(LOGIN))
    assert not see(client, "claude")["permission"]["current"]
    change(client, "claude", allowed=False).raise_for_status()
    assert see(client, "claude")["permission"] is None
    view = client.get("/api/v1/matching").json()
    assert view["harness"] is None and not view["enabled"]
    assert not ws.get_settings("matching_runtime")["data"]["pending"]


def test_a_yes_to_company_searches_is_none_for_the_harness(client, clis):  # noqa: F811
    """Its page names a company and its address, and a chat sends the checked facts."""
    clis("claude", {}, login=LOGIN)
    grant = {"provider": "claude", "permission": "one"}
    grant["account"] = login_version("one", {"account": ACCOUNT})
    ws = client.app.state.workspace
    ws.set_settings("lookups", {"grant": grant})
    assert see(client, "claude")["permission"] is None
    assert not allowed(client, "claude", ACCOUNT)
    change(client, "claude").raise_for_status()
    change(client, "claude", allowed=False).raise_for_status()
    assert ws.get_settings("lookups")["data"] == {}


def test_only_the_owner_can_say_yes_and_only_to_the_sign_in_shown(client, clis, agent_token):  # noqa: F811
    """A changed sign-in, a missing answer, an agent and a pause all leave it as it was."""
    clis("claude", {}, login=LOGIN)
    see(client, "claude")
    wrong = change(client, "claude", account="ben@example.org")
    assert wrong.status_code == 409 and wrong.json()["error"]["code"] == "account_changed"
    assert client.patch(PATH, json={"provider": "claude", "allowed": True}).status_code == 422
    body = {"provider": "claude", "allowed": False}
    assert client.patch(PATH, json=body, headers=agent_token["headers"]).status_code == 403
    client.patch("/api/v1/automation", json={"paused": True}).raise_for_status()
    assert change(client, "claude").json()["error"]["code"] == "automation_paused"
    assert see(client, "claude")["permission"] is None


def test_a_login_that_did_not_say_who_it_is_cannot_be_allowed(client, clis):  # noqa: F811
    """An account missing this one time is no account to remember."""
    clis("codex", {}, login=UNSEEN | {"silent": True})
    login = see(client, "codex")
    assert login["state"] == "signed_in" and login["account_unanswered"]
    assert change(client, "codex").json()["error"]["code"] == "login_check_failed"


def test_a_restore_ends_the_yes(client, clis):  # noqa: F811
    """A backup on another computer allows nothing there."""
    clis("claude", {}, login=LOGIN)
    see(client, "claude")
    change(client, "claude").raise_for_status()
    with client.app.state.workspace.db.transaction() as conn:
        enter_recovery(conn, "restore")
    assert not allowed(client, "claude", ACCOUNT)
