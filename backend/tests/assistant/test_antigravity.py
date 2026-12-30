"""One fake Antigravity installation in an isolated home, with no external requests."""

import json
import os
import signal
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from assistant.test_preparation_harness import places  # noqa: F401
from chai.assistant import detection, harness, plan
from chai.assistant.adapters import antigravity as agy
from chai.assistant.adapters.antigravity import conversations
from chai.home import chai_home
from chai.jobs.discovery import network
from chai.jobs.judging import login_version, settings

ID = "00000000-0000-4000-8000-000000000001"
OTHER = "00000000-0000-4000-8000-000000000002"
LINK = "https://vertexaisearch.cloud.google.com/grounding-api-redirect/AbC_9-X="
SITE = "https://news.example.org/story"
INIT = {
    "event": "init",
    "conversation_id": ID,
    "init": {"agent": "chai", "model": agy.DEFAULT_MODEL, "tools": ["run_command"]},
}
USAGE = {"input_tokens": 10, "output_tokens": 5, "cache_read_tokens": 3, "thinking_tokens": 2}
RESULT = {
    "event": "result",
    "result": {
        "status": "SUCCESS",
        "conversation_id": ID,
        "usage": USAGE,
        "structured_output": {"ok": True},
        "response": "Answer",
    },
}
FAKE = """
import json, os, signal, subprocess, sys, time
from pathlib import Path
home = Path.home()
data = json.loads((home/"scenario").read_text())
args = sys.argv[1:]
if args == ["--version"]:
    print("1.6.5")
elif args == ["login", "--status"]:
    account = "other" if (home/"switched").exists() else "person"
    print(f"Signed in as {account}@example.org (Google OAuth).")
elif args == ["models"]:
    (home/"listed").touch()
    if data.get("events"):
        print("retired\\tPreviously listed")
    if not (home/"retired").exists():
        print("gemini-4-hydrogen-low\\tGemini Hydrogen (Low)")
elif args == ["usage","--json"]:
    (home/"usage-read").touch()
    if data.get("switch"):
        (home/"switched").touch()
    print(json.dumps(data["usage"]))
elif args[:3] == ["conversations","clean","--yes"]:
    with (home/"cleaned").open("a") as out:
        print(args[3],file=out)
    sys.exit(data.get("failure",0))
else:
    brain = home/".gemini/antigravity-cli/brain"
    (home/"turn").rename(brain/"00000000-0000-4000-8000-000000000001")
    assert "GEMINI_API_KEY" not in os.environ
    (home/"request").write_text(json.dumps([args,sys.stdin.read()]))
    for event in data["events"]:
        print(json.dumps(event),flush=True)
    if data.get("hang"):
        child = subprocess.Popen([sys.executable,"-c","import time;time.sleep(60)"])
        (home/"pids").write_text(json.dumps([os.getpid(),child.pid]))
        if data["hang"]=="stop":
            deadline=time.monotonic()+3
            while not list((home/"chai").glob("antigravity-*.pending")) and time.monotonic()<deadline:
                time.sleep(.01)
            os.kill(data["parent"],signal.SIGTERM)
        time.sleep(60)
"""


@pytest.fixture
def local(places, tmp_path, monkeypatch):  # noqa: F811
    """Point discovery at the synthetic executable."""
    program = tmp_path / "agy"
    program.write_text(f"#!{sys.executable}\n{FAKE}")
    program.chmod(0o700)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setenv("GEMINI_API_KEY", "secret")
    brain = tmp_path / ".gemini/antigravity-cli/brain"
    for name in (ID, OTHER):
        (brain / name).mkdir(parents=True)
    (tmp_path / "scenario").write_text("{}")

    info = detection.probe("antigravity", details=True)
    places["login"] = harness.preflight(
        "antigravity", permission="antigravity", account_digest=login_version("antigravity", info)
    )

    def run(*events, hang=None, failure=0, **options):
        """Pass events through the real supervisor and harness."""
        (tmp_path / "scenario").write_text(
            json.dumps({"events": events, "hang": hang, "parent": os.getpid(), "failure": failure})
        )
        (brain / ID).rename(tmp_path / "turn")
        return harness.run("antigravity", prompt="One question", **(places | options))

    return run, brain


def step(index=1, name="search_web", state="DONE", **fields):
    """Report one tool transition."""
    return {
        "event": "step_update",
        "step_update": {
            "step_type": "tool",
            "step_index": index,
            "tool_name": name,
            "state": state,
            "conversation_id": ID,
            **fields,
        },
    }


def test_only_the_selected_group_supplies_a_limit(local, tmp_path, app, monkeypatch):
    """A changed choice bypasses the cached reading and a different group has its own reserve."""
    workspace = app.state.workspace
    info = detection.probe("antigravity", details=True)
    assert info["account"] == "person@example.org" and info["plan"] is None
    assert info["version"] == "1.6.5" and set(info["models"]) == {
        agy.DEFAULT_MODEL,
        "gemini-4-hydrogen-low",
    }
    reset = (datetime.now(UTC) + timedelta(days=2)).isoformat()
    groups = [
        {
            "name": name,
            "description": "Models within this group: Gemini " + name,
            "buckets": [
                {"window": "weekly", "remaining_fraction": left, "reset_time": reset},
                {"window": "other", "remaining_fraction": 0, "reset_time": reset},
            ],
        }
        for name, left in [("Helium", 0.9), ("Hydrogen", 0.25)]
    ]
    report = {"status": "SUCCESS", "command": {"name": "usage", "data": {"groups": groups}}}
    (tmp_path / "scenario").write_text(json.dumps({"usage": report}))
    grant = {
        "provider": "antigravity",
        "account": info["account"],
        "id": "grant",
        "model": agy.DEFAULT_MODEL,
    }
    monkeypatch.setattr(settings, "plan_grant", lambda *_: dict(grant))
    monkeypatch.setattr(settings, "end_answers", lambda *_: None)
    keys = []
    for model, percent in [(agy.DEFAULT_MODEL, 10), ("gemini-4-hydrogen-low", 75)]:
        grant["model"] = model
        reading = plan.read(workspace, "antigravity")
        assert [w.used_percent for w in reading.windows] == [percent]
        with workspace.db.transaction() as conn:
            current = settings.last_plan(workspace, conn, "antigravity")
            keys.append(settings.account_key(grant, current))
    assert keys[0] != keys[1]
    assert settings.account_key(grant | {"account": "new@example.org"}, current) != keys[1]
    groups.append(groups[-1])
    (tmp_path / "scenario").write_text(json.dumps({"usage": report}))
    assert agy.ask_plan(str(tmp_path / "agy"), grant, tmp_path, time.monotonic() + 4) == (
        None,
        False,
    )
    groups.pop()
    grant["model"] = agy.DEFAULT_MODEL
    (tmp_path / "scenario").write_text(json.dumps({"usage": report, "switch": True}))
    assert plan.read(workspace, "antigravity").state == "unknown"
    assert "last" not in workspace.get_settings("ai_plan")["data"]["antigravity"]


@pytest.mark.parametrize(
    "data",
    ["wrong", "-slug\tLabel", "one\tLabel\tMore", "one\tA\none\tB", "one\tA\ntwo\tA"],
)
def test_ambiguous_listings_are_rejected(data):
    """One exact label belongs to one exact slug."""
    with pytest.raises(ValueError):
        agy.models(data)


def test_stale_antigravity_models_cannot_be_chosen_or_sent(local, client, tmp_path):
    """Keep the saved choice visible if the next listing no longer offers it."""
    run, _ = local
    path = "/api/v1/preparation"
    choice = {"provider": "antigravity", "model": "gemini-4-hydrogen-low"}
    client.patch(path, json=choice).raise_for_status()
    (tmp_path / "retired").touch()
    assert client.patch(path, json=choice).json()["error"]["code"] == "model_unavailable"
    assert client.get(path).json()["models"]["antigravity"] == choice["model"]
    assert run(INIT, RESULT, model=choice["model"]).outcome == "model_unavailable"
    assert not (tmp_path / "request").exists()


def test_two_accounts_do_not_establish_a_login():
    """Never select an account from several lines."""
    text = "Signed in as one@example.org (Google OAuth)."
    assert agy.login(text + "\n" + text, "")[2] is None
    assert agy.login(text, text)[2] is None


def test_startup_is_private_and_detects_changes(local, tmp_path):
    """Configuration values change permission without reaching the disclosure."""
    root = tmp_path / ".gemini/config"
    root.mkdir(parents=True)
    config = root / "mcp_config.json"
    for content in ("", "{}"):
        config.write_text(content)
        assert detection.probe("antigravity", details=True)["startup"]["servers"] == []
    hooks = root / "hooks.json"
    hooks.write_text('{"check":{"enabled":false,"Start":[]}}')
    assert detection.probe("antigravity", details=True)["startup"]["hooks"] == ["check"]
    hooks.write_text('{"check":{"Start":[42]}}')
    first = detection.probe("antigravity", details=True)
    config.write_text('{"mcpServers":{"notes":{}}}')
    second = detection.probe("antigravity", details=True)
    assert first["startup"] is second["startup"] is None
    assert first["workspace"] != second["workspace"]
    config.unlink()
    plugin = root / "plugins/calendar"
    plugin.mkdir(parents=True)
    (root / "hooks.json").write_text('{"check":{"SessionStart":[{"command":"secret"}]}}')
    file = plugin / "mcp_config.json"
    file.write_text('{"mcpServers":{"schedule":{"headers":{"key":"secret"}}}}')
    seen, version = agy.startup()
    assert seen["hooks"] == ["check"] and seen["servers"] == ["schedule"]
    assert seen["plugins"] == ["calendar"] and "secret" not in str(seen)
    file.write_text(file.read_text().replace("secret", "changed"))
    assert version != agy.startup()[1]
    portable = plugin / "mcp.json"
    portable.write_text("{}")
    hidden, version = agy.startup()
    assert hidden is None
    file.write_text('{"mcpServers":{"other":{}}}')
    assert agy.startup()[1] != version
    portable.unlink()
    file.write_text("invalid")
    assert agy.startup()[0] is None
    file.unlink()
    file.symlink_to(tmp_path / "missing")
    hidden, version = agy.startup()
    assert hidden is None and version != agy.startup()[1]


def test_one_turn_cleans_only_its_own_id(local, tmp_path):
    """No login key, prompt argument, shared server, paid credit or unrelated cleanup."""
    run, brain = local
    with conversations.remember(OTHER):
        result = run(INIT, RESULT)
    assert result.proposal == {"ok": True}
    assert result.usage == {"input_tokens": 10, "output_tokens": 5, "cached_input_tokens": 3}
    args, message = json.loads((tmp_path / "request").read_text())
    assert args[:7] == [
        "--agent",
        "chai",
        "--no-server",
        "--disable-slash-commands",
        "--settings",
        '{"useG1Credits":false}',
        "--model",
    ]
    assert "--json-schema" in args and "One question" not in args
    assert json.loads(message) == {"event": "user", "message": {"content": "One question"}}
    agent = (tmp_path / "runs/run-1/.agents/agents/chai.md").read_text()
    assert "tools: [finish]" in agent and "excludeDefaultComponents: true" in agent
    assert (tmp_path / "cleaned").read_text().splitlines() == [ID]
    assert not (brain / ID).exists() and (brain / OTHER).exists()


def test_only_visible_text_streams(local, tmp_path):
    """Text answers do not expose reasoning or tool parameters."""
    run, _ = local
    seen = []
    events = [
        {"event": "step_update", "step_update": {"step_type": kind, "text_delta": kind}}
        for kind in ("thinking", "agent_response")
    ]
    result = run(
        INIT,
        *events,
        RESULT,
        schema_path=None,
        on_text=seen.append,
        on_sent=lambda: seen.append("sent"),
    )
    assert seen == ["sent", "agent_response"] and result.proposal == {"text": "Answer"}
    assert "--json-schema" not in json.loads((tmp_path / "request").read_text())[0]


@pytest.mark.parametrize(
    "events",
    [
        (RESULT,),
        (INIT | {"conversation_id": "../bad"}, RESULT),
        ({"event": "step_update", "step_update": {"conversation_id": ID}},),
        ({"event": "init", "init": {}},),
    ],
)
def test_no_trusted_id_deletes_nothing(local, tmp_path, events):
    """Even a result with an ID cannot authorize deletion."""
    run, brain = local
    assert run(*events).outcome != "success"
    assert not (tmp_path / "cleaned").exists()
    assert (brain / ID).exists() and (brain / OTHER).exists()
    assert (chai_home() / "antigravity-warning").exists()


@pytest.mark.parametrize(
    "events",
    [
        (RESULT, RESULT),
        (step(name="run_command"),),
        (step(),),
        (RESULT | {"conversation_id": OTHER},),
        (RESULT | {"model": "different"},),
        ({"event": "unexpected"},),
    ],
)
def test_rejection_still_cleans_the_first_id(local, tmp_path, events):
    """A second ID or model, a forbidden action or a malformed stream invalidates the run."""
    run, brain = local
    assert run(INIT, *events).outcome != "success"
    assert (tmp_path / "cleaned").read_text().splitlines() == [ID]
    assert not (brain / ID).exists() and (brain / OTHER).exists()


@pytest.mark.parametrize("hang", ["stop", "timeout"])
def test_stop_and_timeout_end_every_child(local, tmp_path, hang):
    """The same SIGTERM as pipe closure unwinds the supervisor and cleans the conversation."""
    run, brain = local
    if hang == "stop":
        previous = signal.signal(signal.SIGTERM, signal.default_int_handler)
        try:
            with pytest.raises(KeyboardInterrupt):
                run(INIT, hang=hang, timeout=6)
        finally:
            signal.signal(signal.SIGTERM, previous)
    else:
        assert run(INIT, hang=hang, timeout=1).outcome == "timeout"
    for pid in json.loads((tmp_path / "pids").read_text()):
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)
    assert not (brain / ID).exists() and (brain / OTHER).exists()


@pytest.mark.parametrize("when", ["after_create", "before_write"])
def test_stop_during_record_creation_still_cleans_its_conversation(
    local, tmp_path, monkeypatch, when
):
    """Stop at a precise point in the claim without leaving the conversation behind."""
    run, brain = local
    pending = f"antigravity-{ID}.pending"
    open_file = Path.open
    flock = conversations.fcntl.flock

    def stop_after_create(path, *args, **kwargs):
        """Stop after the file exists but before its handle reaches the caller."""
        file = open_file(path, *args, **kwargs)
        if path.name == pending and args == ("xb",):
            try:
                signal.raise_signal(signal.SIGTERM)
            except KeyboardInterrupt:
                file.close()
                raise
        return file

    def stop_before_write(file, operation):
        """Stop after locking the empty record, just before its content is written."""
        flock(file, operation)
        if getattr(file, "name", "").endswith(pending):
            signal.raise_signal(signal.SIGTERM)

    if when == "after_create":
        monkeypatch.setattr(Path, "open", stop_after_create)
    else:
        monkeypatch.setattr(conversations.fcntl, "flock", stop_before_write)
    previous = signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        with pytest.raises(KeyboardInterrupt):
            run(INIT, RESULT)
    finally:
        signal.signal(signal.SIGTERM, previous)
    assert (tmp_path / "cleaned").read_text().splitlines() == [ID]
    assert not (brain / ID).exists() and (brain / OTHER).exists()
    assert not (chai_home() / pending).exists()


@pytest.mark.parametrize("created", [False, True], ids=["missing", "empty"])
def test_failed_cleanup_after_stop_in_claim_is_retried(local, tmp_path, monkeypatch, created):
    """The next successful cleanup retries the interrupted ID before clearing the warning."""
    run, _ = local
    pending = chai_home() / f"antigravity-{ID}.pending"
    open_file = Path.open

    def stop_in_claim(path, *args, **kwargs):
        """Stop on either side of creating the empty pending file."""
        if path == pending and args == ("xb",):
            if created:
                open_file(path, *args, **kwargs).close()
            signal.raise_signal(signal.SIGTERM)
        return open_file(path, *args, **kwargs)

    with monkeypatch.context() as claim:
        claim.setattr(Path, "open", stop_in_claim)
        previous = signal.signal(signal.SIGTERM, signal.default_int_handler)
        try:
            with pytest.raises(KeyboardInterrupt):
                run(INIT, RESULT, failure=1)
        finally:
            signal.signal(signal.SIGTERM, previous)

    cleaned = tmp_path / "cleaned"
    assert cleaned.read_text().splitlines() == [ID]
    assert detection.probe("antigravity", details=True)["cleanup_warning"]
    (tmp_path / "scenario").write_text("{}")
    conversations.cleanup(
        OTHER,
        conversations.remember(OTHER),
        str(tmp_path / "agy"),
        detection.environment("antigravity"),
        tmp_path,
    )
    assert cleaned.read_text().splitlines() == [ID, OTHER, ID]
    assert not pending.exists()
    assert not detection.probe("antigravity", details=True)["cleanup_warning"]


def test_failed_retry_keeps_the_warning(local, tmp_path, monkeypatch):
    """The new run can be clean while an abandoned one still needs attention."""
    run, _ = local
    conversations.remember(OTHER).close()
    monkeypatch.setattr(conversations, "_clean", lambda key, *args: key == ID)
    run(INIT, RESULT)
    assert detection.probe("antigravity", details=True)["cleanup_warning"]


@pytest.mark.parametrize("state", ["failed", "timeout", "update_required"])
def test_failed_final_login_does_not_change_the_grant(local, monkeypatch, state):
    """Only a confirmed mismatch revokes the permission."""
    run, _ = local
    monkeypatch.setattr(detection, "probe", lambda *a, **kw: {"state": state})
    result = run(INIT, RESULT)
    assert result.outcome == state
    if state == "update_required":
        assert "Antigravity" in result.detail


def test_failed_listing_is_not_a_retired_model(local, monkeypatch, client):
    """An unavailable listing says nothing about the previous choice."""
    run, _ = local
    monkeypatch.setattr(agy, "_query", lambda *a: None)
    choice = {"provider": "antigravity", "model": "gemini-4-hydrogen-low"}
    response = client.patch("/api/v1/preparation", json=choice)
    assert response.json()["error"]["code"] == "listing_failed"
    assert run(INIT, RESULT, model=choice["model"]).outcome == "failed"


def test_failed_cleanup_is_retried_after_the_run(local, tmp_path):
    """Failure of the CLI does not prevent independent removal of its local files."""
    run, brain = local
    run(INIT, RESULT, failure=1)
    assert not (brain / ID).exists()
    assert detection.probe("antigravity", details=True)["cleanup_warning"]
    (tmp_path / "scenario").write_text("{}")
    record = conversations.remember(OTHER)
    conversations.cleanup(
        OTHER, record, str(tmp_path / "agy"), detection.environment("antigravity"), tmp_path
    )
    assert (tmp_path / "cleaned").read_text().splitlines() == [ID, OTHER, ID]
    assert not list(chai_home().glob("antigravity-*.pending"))
    assert not detection.probe("antigravity", details=True)["cleanup_warning"]


def output(brain, text):
    """Write a synthetic result under one exact step."""
    folder = brain / ID / ".system_generated/steps/1"
    folder.mkdir(parents=True)
    file = folder / "output.txt"
    file.write_text(text)
    return file


def test_search_uses_only_exact_step_sources(local, monkeypatch, tmp_path):
    """No address in the answer, excerpt or an unobserved file authorizes a request."""
    run, brain = local
    output(brain, f"{LINK}fake\nSources:\n[1] Example ({LINK})\n{LINK}?fake\n{LINK}/more")
    requests = []

    def head(request):
        """Return the destination without allowing any second hop."""
        requests.append(request)
        return httpx.Response(302, headers={"Location": SITE, "Set-Cookie": "token=secret"})

    monkeypatch.setattr(network, "PublicTransport", lambda: httpx.MockTransport(head))
    lines = [
        {"url": url, "text": "Fact", "date": "2026-01-01"} for url in (LINK, SITE, LINK + "fake")
    ]
    proposal = {"companies": [{"identity_url": LINK, "lines": lines}]}
    result = run(
        INIT,
        step(state="ACTIVE"),
        step(),
        step(),
        {"event": "result", "result": RESULT["result"] | {"structured_output": proposal}},
        web=True,
        searches=1,
    )
    assert result.searches_complete and result.urls == (SITE,)
    found = result.proposal["companies"][0]
    assert found["identity_url"] == SITE
    assert [line["url"] for line in found["lines"]] == [SITE, "", ""]
    assert all(line["date"] is None for line in found["lines"])
    assert [(r.method, str(r.url)) for r in requests] == [("HEAD", LINK)]
    assert "cookie" not in requests[0].headers
    assert (
        "tools: [search_web, finish]"
        in (tmp_path / "runs/run-1/.agents/agents/chai.md").read_text()
    )


@pytest.mark.parametrize(
    "bad", ["missing", "link", "hard link", "parent", "oversize", "no section", "active"]
)
def test_missing_or_untrusted_evidence_cannot_prove_an_empty_search(
    local, bad, tmp_path, monkeypatch
):
    """A missing step, link or incomplete search cannot supply a source."""
    run, brain = local
    monkeypatch.setattr(network, "grounding_location", lambda *_: pytest.fail("Unexpected request"))
    if bad != "missing":
        file = output(brain, "Sources:\n" + LINK)
        if bad in ("link", "parent"):
            source = file if bad == "link" else file.parent
            target = tmp_path / "unrelated"
            source.rename(target)
            source.symlink_to(target)
        elif bad == "hard link":
            (tmp_path / "copy").hardlink_to(file)
        elif bad == "oversize":
            file.write_text("a" * 262145 + "\nSources:\n" + LINK)
        elif bad == "no section":
            file.write_text(LINK)
    result = run(INIT, step(state="ACTIVE" if bad == "active" else "DONE"), RESULT, web=True)
    assert result.outcome == "schema_rejected" and not result.searches_complete
    if bad in ("link", "parent"):
        assert target.exists()


@pytest.mark.parametrize("count", [3, 5])
def test_one_extra_search_stops_the_turn(local, count):
    """Both the chat and company budgets count unique indices."""
    run, _ = local
    result = run(
        INIT,
        *(step(i) for i in range(count + 1)),
        RESULT,
        web=True,
        searches=3 if count == 3 else None,
    )
    assert result.outcome == "tool_violation"


@pytest.mark.parametrize(
    "token", ["", "../one", "//example.org", "user@host", "host:8443", "x?y", "x#y", "a" * 2049]
)
def test_only_tokens_can_reach_google(monkeypatch, token):
    """Reject alternate authorities, paths and parameters before opening transport."""
    monkeypatch.setattr(network, "PublicTransport", lambda: pytest.fail("Unexpected request"))
    assert network.grounding_location(token, 1) is None


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/x",
        "http://host.local",
        "https://name:password@example.org",
        "http://[::1]",
        "//example.org",
    ],
)
def test_unusable_redirects_are_discarded(monkeypatch, url):
    """No relative, private or credentialed target can become a citation."""
    monkeypatch.setattr(
        network,
        "PublicTransport",
        lambda: httpx.MockTransport(lambda _: httpx.Response(302, headers={"Location": url})),
    )
    assert network.grounding_location("abc", 1) is None


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        ("Quota limit reached", "pending_quota"),
        ("Run agy login", "pending_login"),
        ("invalid model selection", "model_unavailable"),
        ("unknown flag", "update_required"),
    ],
)
def test_startup_failures_without_a_conversation(local, error, expected):
    """An early failure can explain what to do without authorizing cleanup."""
    run, _ = local
    result = run(
        {"event": "result", "result": {"status": "ERROR", "conversation_id": "", "error": error}}
    )
    assert result.outcome == expected
    if expected == "update_required":
        assert "Antigravity" in result.detail


def test_a_substituted_brain_folder_cannot_remove_another_conversation(local, tmp_path):
    """Stop at a symlink even when the CLI reports success."""
    run, brain = local
    (brain / ID).rmdir()
    (brain / ID).symlink_to(brain / OTHER)
    (brain / OTHER / "kept").write_text("unrelated")
    run(INIT, RESULT)
    assert (brain / OTHER / "kept").read_text() == "unrelated"
    assert not (tmp_path / "cleaned").exists()
    assert (chai_home() / "antigravity-warning").exists()


def test_previous_conversation_is_never_cleaned(local, tmp_path):
    """An init can name an older conversation even when the result names the new one."""
    run, brain = local
    assert run(INIT | {"conversation_id": OTHER}, RESULT).outcome != "success"
    assert (brain / OTHER).exists() and not (tmp_path / "cleaned").exists()


def test_a_locked_pending_record_never_exposes_its_path(local, tmp_path):
    """A competing run gets neither the ID nor the private folder in its error."""
    run, brain = local
    with conversations.remember(ID):
        result = run(INIT, RESULT)
        assert (
            result.outcome != "success"
            and ID not in result.detail
            and str(tmp_path) not in result.detail
        )
        assert (brain / ID).exists() and not (tmp_path / "cleaned").exists()


def test_models_wait_for_permission_when_servers_may_start(local, tmp_path):
    """An unreadable list or a tool server permits sign-in checks alone."""
    root = tmp_path / ".gemini/config"
    root.mkdir(parents=True)
    (tmp_path / "listed").unlink()
    hooks = root / "hooks.json"
    hooks.write_text('{"local":{"Start":[42]}}')
    assert agy.startup()[0] is None
    login = detection.probe("antigravity", details=True)
    assert login["startup"] is None and not (tmp_path / "listed").exists()
    hooks.unlink()
    config = root / "mcp_config.json"
    config.write_text('{"mcpServers":{"notes":{}}}')
    login = detection.probe("antigravity", details=True)
    assert login["state"] == "signed_in" and list(login["models"]) == [agy.DEFAULT_MODEL]
    assert not (tmp_path / "listed").exists()
    login["model"] = agy.DEFAULT_MODEL
    (tmp_path / "scenario").write_text('{"usage":{"status":"ERROR"}}')
    agy.ask_plan(str(tmp_path / "agy"), login, tmp_path, time.monotonic() + 3)
    (tmp_path / "listed").unlink()
    (tmp_path / "usage-read").unlink()
    config.write_text('{"mcpServers":{"new":{}}}')
    agy.ask_plan(str(tmp_path / "agy"), login, tmp_path, time.monotonic() + 3)
    assert not (tmp_path / "listed").exists() and not (tmp_path / "usage-read").exists()


def test_slow_dns_cannot_hold_the_child_open(local, monkeypatch):
    """The thread that reaches DNS must not join at interpreter shutdown."""
    run, brain = local
    output(brain, "Sources:\n" + LINK)
    workers = []

    def address(*args):
        """Record the worker without connecting to a site."""
        workers.append(threading.current_thread())
        return SITE

    monkeypatch.setattr(network, "grounding_location", address)
    run(INIT, step(), RESULT, web=True)
    assert len(workers) == 1 and workers[0].daemon


def test_a_pending_id_needs_its_own_record(local, tmp_path):
    """A stray file, an invalid name or a mismatched ID never authorizes deletion."""
    run, brain = local
    (chai_home() / f"antigravity-{OTHER}.pending").write_text(ID)
    (chai_home() / "antigravity-unknown.pending").write_text(OTHER)
    run(INIT, RESULT)
    assert (tmp_path / "cleaned").read_text().splitlines() == [ID]
    assert (brain / OTHER).exists()


def test_a_source_cannot_change_the_redirect_host(local, monkeypatch):
    """Only Google's exact authority and path may supply tokens."""
    run, brain = local
    monkeypatch.setattr(network, "grounding_location", lambda *_: pytest.fail("Unexpected request"))
    output(
        brain,
        "Sources:\n"
        + "\n".join(
            LINK.replace("vertexaisearch.cloud.google.com", authority)
            for authority in (
                "vertexaisearch.cloud.google.com.example.org",
                "vertexaisearch.cloud.google.com:443",
                "person@vertexaisearch.cloud.google.com",
                "example.org/https://vertexaisearch.cloud.google.com",
            )
        ),
    )
    assert run(INIT, step(), RESULT, web=True).outcome == "schema_rejected"


def test_an_unwrapped_model_error_never_uses_another_model(local, tmp_path):
    """Failure before stream initialization can ask for a new selection."""
    run, _ = local
    failure = {"status": "ERROR", "conversation_id": "", "error": "invalid model selection"}
    assert run(failure, model="retired").outcome == "model_unavailable"
    args = json.loads((tmp_path / "request").read_text())[0]
    assert args[args.index("--model") + 1] == "retired"
    assert not (tmp_path / "cleaned").exists()
