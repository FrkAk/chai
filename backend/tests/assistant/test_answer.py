"""One private text run through the service, chai child and supervised stand-ins."""

import asyncio
import json
import sys
from types import SimpleNamespace

import pytest

from assistant.test_cv_run import ACCOUNT, LOGIN, stopped
from assistant.test_helper import until
from assistant.test_preparation_harness import result, stream, tool_call
from chai.actors import OWNER, acting_as
from chai.ai_runs import AiRun
from chai.assistant import detection, execution, harness
from chai.assistant.answer import Answer, preview
from chai.assistant.helper import Helper
from chai.errors import DomainError
from chai.home import chai_home
from chai.jobs.judging import account_digest
from cli import test_match
from cli.test_match import clis, counted  # noqa: F401
from processes import running

QUESTION = "Describe my work at Fir. $fir-private @/example/private"
TEXT = "Grüße\nfrom Fir."
APPROVED = {
    "email": ACCOUNT,
    "workspace": "Fir",
    "user_digest": account_digest("codex-user", "user-1"),
    "workspace_digest": account_digest("codex-workspace", "workspace-1"),
}


def say_yes(ws, claude=ACCOUNT):
    """The owner allowed each harness with the account its stand-in shows."""
    at = "2027-01-01T08:00:00.000000+00:00"
    accounts = {
        "claude": (claude, None),
        "codex": (ACCOUNT, APPROVED["workspace_digest"]),
        "antigravity": (test_match.ACCOUNT, None),
    }
    yes = {
        name: {"account": account, "workspace": workspace, "at": at}
        for name, (account, workspace) in accounts.items()
    }
    ws.set_settings("harnesses", yes)


def delta(text):
    """Claude Code's partial text inside the stream-json envelope."""
    return {
        "type": "stream_event",
        "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": text}},
    }


def final(text):
    """An ordinary Claude Code answer has no structured proposal."""
    event = result(result=text, usage={"input_tokens": 12, "output_tokens": 8})
    del event["structured_output"]
    return event


@pytest.fixture
def page(app, owner_session, clis):  # noqa: F811
    """A local owner, with a connection the test can close and a real count of one run."""
    ws = app.state.workspace
    ws.helper = Helper(ws)
    closed = asyncio.Event()
    request = SimpleNamespace(
        scope={},
        client=SimpleNamespace(host="127.0.0.1"),
        url=SimpleNamespace(hostname="localhost"),
        headers={},
        cookies={app.state.auth.cookie: owner_session[0]},
        receive=closed.wait,
    )

    async def ask(answer, program="claude", *, account=ACCOUNT, check=None):
        """Stand in for an operation that already has permission for one prompt."""
        run = AiRun(purpose="make_cv", program=program, model="sample", effort="low")
        if program == "codex" and account == ACCOUNT:
            account = APPROVED
        with acting_as(OWNER):
            async with asyncio.timeout(12):
                await answer.run(
                    ws,
                    request,
                    run,
                    account=account,
                    sent=QUESTION,
                    check=check or (lambda *_: None),
                )

    return SimpleNamespace(ask=ask, closed=closed, ws=ws, clis=clis, request=request)


async def latest(answer):
    """A new reader takes the whole snapshot even if no reader was there at the time."""
    async with asyncio.timeout(3):
        return json.loads(await anext(answer.events()))


def pause_after_fragment(page):
    """A real pipe that splits a character and waits for the reader before finishing."""
    program = f"""#!{sys.executable}
import json, os, sys, time
from pathlib import Path
if "status" in sys.argv:
    print({LOGIN["stdout"][0]!r})
    sys.exit()
assert sys.stdin.read() == {QUESTION!r}
assert not list(Path.cwd().iterdir())
here = Path(sys.argv[0])
raw = {json.dumps(delta("Grü"), ensure_ascii=False).encode()!r}
cut = raw.index(b'\\xc3') + 1
os.write(1, raw[:cut])
os.write(1, raw[cut:] + b'\\n')
while not here.with_suffix(".go").exists():
    time.sleep(.01)
print({json.dumps(delta("ße"))!r})
print({json.dumps(final(TEXT))!r})
"""
    (page.clis.folder / "claude").write_text(program)


async def first_words(answer):
    """Wait for a change after the initial waiting snapshot."""
    async with asyncio.timeout(8):
        return json.loads(await anext(answer.events(after=1)))


async def test_live_text_reloads_and_the_final_answer_replaces_it(page):
    """The first fragment is readable before exit. Two readers never duplicate a word."""
    pause_after_fragment(page)
    answer = Answer()
    task = asyncio.create_task(page.ask(answer))
    try:
        first = await first_words(answer)
        assert first["state"] == "writing" and first["text"] == "Grü"
        assert not task.done()
        assert await latest(answer) == first
        (page.clis.folder / "claude.go").touch()
        await task
        [last] = [json.loads(line) async for line in answer.events(first["number"])]
        assert last["id"] == first["id"] == answer.id and last["number"] > first["number"]
        assert last["state"] == "complete" and last["text"] == TEXT
        assert [line async for line in answer.events(last["number"])] == []
        assert counted(page.ws, "make_cv")["claude"]["output_tokens"] == 8
        with pytest.raises(RuntimeError):
            await page.ask(answer)
    finally:
        answer.stop()
        await asyncio.gather(task, return_exceptions=True)


async def test_no_tools_files_or_extra_program_settings(page, monkeypatch):
    """Claude has no tools and emits only answer text."""
    name = "claude"
    for key in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "CHAI_TOKEN"):
        monkeypatch.setenv(key, "synthetic-key")
    thinking = delta("private")
    thinking["event"]["delta"]["type"] = "thinking_delta"
    page.clis(name, {"stdout": stream(thinking, delta("Grü"), final(TEXT))}, login=LOGIN)
    answer = Answer()
    await page.ask(answer)
    snapshot = await latest(answer)
    assert snapshot["state"] == "complete" and snapshot["text"] == TEXT
    assert snapshot["number"] == 3
    [seen] = page.clis.runs(name)
    args = seen["argv"]
    assert seen["prompt"].endswith(QUESTION)
    assert QUESTION not in str(args) and "synthetic-key" not in str(seen["env"])
    assert seen["cwd"] == str(chai_home() / "runs/answer")
    assert not (chai_home() / "runs/answer").exists()
    assert "sample" in args and "low" in args
    assert args[args.index("--tools") + 1] == ""
    assert {
        "--restricted",
        "--safe-mode",
        "--strict-mcp-config",
        "--no-session-persistence",
        "--include-partial-messages",
    } <= set(args)
    assert not {"--json-schema", "--allowedTools"}.intersection(args)
    assert seen["env"]["CLAUDE_CODE_DISABLE_ATTACHMENTS"] == "1"


@pytest.mark.parametrize("stop", ["stop", "disconnect", "shutdown", "cancel"])
async def test_stop_reaps_a_stubborn_program_and_its_child(page, stop):
    """A second press is busy until this run and all its children end."""
    page.clis("claude", {"stubborn": True}, login=LOGIN)
    answer = Answer()
    task = asyncio.create_task(page.ask(answer))
    try:
        async with asyncio.timeout(8):
            while not (page.clis.folder / "claude.pids").exists():
                await asyncio.sleep(0.02)
        other = Answer()
        await page.ask(other)
        busy = await latest(other)
        assert busy["code"] == "busy"
        assert "another request" in busy["message"]
        assert len(page.clis.runs("claude")) == 1
        if stop == "stop":
            answer.stop()
        elif stop == "disconnect":
            page.closed.set()
        elif stop == "shutdown":
            page.ws.helper.stop()
        else:
            task.cancel()
        await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), 4)
        await asyncio.to_thread(stopped, page.clis)
        assert (await latest(answer))["state"] == "stopped"
        assert counted(page.ws, "make_cv")["claude"]["unreported"] == 1
    finally:
        answer.stop()
        await asyncio.gather(task, return_exceptions=True)


@pytest.mark.parametrize(
    "failure", ["changed", "late", "signed_out", "api_key", "revoked", "remote"]
)
async def test_no_prompt_until_account_and_permission_match(page, failure):
    """A press releases nothing if a check fails, including at the ready handshake."""
    login = {
        "signed_out": {"stdout": ['{"authMethod":"none"}']},
        "api_key": {"stdout": ['{"authMethod":"api_key"}']},
    }.get(failure, LOGIN)
    page.clis("claude", {"stdout": stream(final(TEXT))}, login=login)
    if failure == "remote":
        page.request.client.host = "192.0.2.1"

    def check(conn, ready):
        """Revoke just after the program reported the correct account."""
        if failure == "late" and ready:
            page.clis(
                "claude",
                {},
                login={"stdout": [LOGIN["stdout"][0].replace(ACCOUNT, "other@example.org")]},
            )
        if failure == "revoked" and ready:
            raise DomainError(409, "revoked", "Permission changed.")

    answer = Answer()
    await page.ask(
        answer, account="other@example.org" if failure == "changed" else ACCOUNT, check=check
    )
    assert (await latest(answer))["code"] == {
        "changed": "account_changed",
        "late": "account_changed",
        "revoked": "revoked",
        "remote": "unavailable",
        "api_key": "signed_out",
        "signed_out": "signed_out",
    }[failure]
    assert not page.clis.runs("claude") and not counted(page.ws, "make_cv")


@pytest.mark.parametrize(
    ("lines", "exit_code", "code"),
    [
        (
            stream(delta("Only"), result(is_error=True, api_error_status=429)),
            1,
            "pending_quota",
        ),
        (stream(delta("Only")), 0, "unusable_answer"),
        (stream(delta("Only"), final(TEXT)), 1, "unusable_answer"),
        (stream(tool_call("WebSearch"), final(TEXT)), 0, "unusable_answer"),
    ],
)
async def test_only_a_clean_finish_completes_an_answer(page, lines, exit_code, code):
    """A partial answer stays visible on failure, with no diagnostics or final text."""
    page.clis("claude", {"stdout": lines, "exit": exit_code}, login=LOGIN)
    answer = Answer()
    await page.ask(answer)
    snapshot = await latest(answer)
    assert snapshot["code"] == code and snapshot["state"] == "failed"
    assert snapshot["text"] == ("Only" if "Only" in lines[0] else "")


async def test_stopped_answer_replays_only_the_received_part(page):
    """Stop keeps what the person saw and never publishes a complete answer."""
    pause_after_fragment(page)
    answer = Answer()
    task = asyncio.create_task(page.ask(answer))
    try:
        first = await first_words(answer)
        answer.stop()
        await task
        last = await latest(answer)
        assert last["text"] == "Grü" and last["state"] == "stopped"
        assert last["number"] > first["number"]
    finally:
        answer.stop()
        await asyncio.gather(task, return_exceptions=True)


@pytest.mark.parametrize("where", ["delta", "final", "size"])
def test_a_partial_character_or_oversized_text_is_not_an_answer(tmp_path, clis, where):  # noqa: F811
    """A JSON escape can represent half a character even on a valid UTF-8 line."""
    half = chr(0xD800)
    part = delta(half if where == "delta" else "Fine")
    end = final(half if where == "final" else TEXT)
    if where == "size":
        part = delta("ü" * (execution.ANSWER_BYTES // 2 + 1))
    clis("claude", {"stdout": [json.dumps(part), json.dumps(end)]}, login=LOGIN)
    work = tmp_path / "empty"
    work.mkdir()
    seen = []
    reply = harness.run(
        "claude", run_dir=work, prompt=QUESTION, schema_path=None, on_text=seen.append, timeout=5
    )
    assert reply.outcome == "failed"
    assert seen == (["Fine"] if where == "final" else [])


def server(page, scenario):
    """Stand in for Codex 0.180.0 stdio. Record everything the server receives."""
    program = r'''
import json, os, sys, time
from pathlib import Path
here = Path(sys.argv[0])
args = sys.argv[1:]
assert args[0] == "app-server"
assert not list(Path.cwd().iterdir())
assert "synthetic-key" not in str(os.environ)
if scenario=="notices":
    assert os.environ["HTTPS_PROXY"] == "http://user:proxy-secret@proxy.example.org:82"
    assert os.environ["no_proxy"] == "localhost"
    assert "proxy-secret" not in str(args)
config = dict(args[i+1].split("=",1) for i,x in enumerate(args) if x=="-c")
assert "--strict-config" in args and args[args.index("--forced-login-method")+1] == "chatgpt"
assert {args[i+1] for i,x in enumerate(args) if x=="--disable"} >= {"plugins","hooks","apps","memories"}
assert config["model_provider"] == '"openai"' and config["openai_base_url"] == '""'
assert config["chatgpt_base_url"] == '"https://chatgpt.com/backend-api"'
assert config["history.persistence"] == '"none"' and config["web_search"] == '"disabled"'
assert config["analytics.enabled"] == "false" and config["cli_auth_credentials_store"] == '"keyring"'
for key in ["exporter","metrics_exporter","trace_exporter"]:
    assert config["otel."+key] == '"none"'
for key in ["log_sse_deltas","log_user_prompt","log_agent_responses"]:
    assert config["otel."+key] == "false"
assert "sqlite_home" not in config
logs = Path(json.loads(config["log_dir"]))
assert logs == Path.cwd().parent / "logs"

def emit(**event):
    """Write one complete JSON-RPC line."""
    print(json.dumps(event), flush=True)

def notify(method, **params):
    """Associate an event with this thread."""
    emit(method=method, params={"threadId":"T", **params})

reads = 0
notice = {"method":"account/updated","params":{"reason":"workspaceRoutingReady"}}
for line in sys.stdin:
    with here.with_suffix(".received").open("a") as out:
        out.write(line)
    msg=json.loads(line)
    method=msg["method"]
    p=msg.get("params", {})
    if method=="initialize":
        if scenario=="startup_notice":
            emit(**notice)
        if scenario=="dead_start":
            sys.exit(1)
        if scenario=="notices":
            emit(method="configWarning",params={"summary":"Using bundled bubblewrap"})
            emit(method="remoteControl/status/changed",params={"status":"offline"})
        assert p["capabilities"]["experimentalApi"]
        response={"userAgent":"chai/0.179.0" if scenario=="old" else "chai/0.180.0 (Linux)"}
        if scenario=="malformed":
            response={}
    elif method=="initialized":
        continue
    elif method=="configRequirements/read":
        requirements={"allowLocal":True,"allowedLoginMethods":["chatgpt"]}
        if scenario=="notices":
            requirements["workspaceAnnouncements"]=[{"id":"notice","message":"Hello"}]
        if scenario=="sqliteHome":
            requirements["sqliteHome"]="file:///managed/state"
        if scenario=="nonlocal":
            requirements["allowLocal"]=False
        if scenario in ("hooks","otel","modelProviders","unknown"):
            requirements[scenario]={"required":True}
        response={"requirements":requirements}
    elif method=="thread/start":
        assert p["isolatedDynamicTools"] and p["ephemeral"]
        assert p["dynamicTools"]==p["environments"]==[] and "selectedCapabilityRoots" not in p
        assert p["baseInstructions"] and p["developerInstructions"]
        assert p["approvalPolicy"]=="never" and p["sandbox"]=="read-only" and p["modelProvider"]=="openai"
        thread={"id":"T","ephemeral":scenario!="saved","environments":[],"modelProvider":"openai","model":"sample"}
        response={"thread":thread,"modelProvider":"other" if scenario=="provider" else "openai",
                  "model":"other" if scenario=="model" else "sample",
                  "approvalPolicy":"never","sandbox":{"type":"readOnly","networkAccess":False},
                  "instructionSources":["AGENTS.md"] if scenario=="instructions" else [],
                  "isolatedDynamicTools":True}
        if scenario=="ignored":
            del response["isolatedDynamicTools"]
    elif method=="account/read":
        reads += 1
        if scenario=="offline":
            emit(id=msg["id"],error={"code":-32603,"message":"offline"})
            continue
        if scenario=="early_tool":
            notify("item/started",item={"id":"tool","type":"mcpToolCall"})
        if scenario=="early_hook":
            notify("hook/started",run={})
        account={"type":"chatgpt","email":"other@example.org" if scenario=="account" else "lea@example.org"}
        account["workspaceName"]="Fir"
        if scenario=="missing_email":
            account["email"]=None
        routing={"backendOrigin":"https://chatgpt.com","accountRoutingOverride":"NO_CONSTRAINT","chatgptAccountId":"workspace-1"}
        response={"account":None if scenario=="logout" else account,"requiresOpenaiAuth":True,
                  "userId":"user-1","workspaceRouting":routing}
        if scenario=="other_user":
            response["userId"]="user-2"
        if scenario=="missing_workspace":
            response["workspaceRouting"]=None
        if scenario=="other_workspace" or (scenario=="switch" and reads==2) or (scenario=="late" and reads==3):
            routing["chatgptAccountId"]="workspace-2"
        if scenario=="late":
            if reads==1:
                emit(id=msg["id"],result=response)
                sys.stdout.write('{"method":"account/updated","params":{}}')
                sys.stdout.flush()
                continue
            if reads==2:
                print(flush=True)
        if scenario=="us":
            routing["accountRoutingOverride"]="us"
        if scenario=="routing":
            response["workspaceRouting"]={"backendOrigin":"https://other.example.org"}
        if reads==2 and scenario in ("beside", "beside_changed", "split_beside"):
            reply = json.dumps({"id":msg["id"], "result":response})
            batch = (reply+"\n"+json.dumps(notice)+"\n").encode()
            if scenario=="split_beside":
                os.write(1,batch[:-1])
                time.sleep(.05)
                batch = batch[-1:]
            os.write(1, batch)
            continue
        if reads==2 and scenario=="closed_pipe":
            os.close(0)
            emit(id=msg["id"],result=response)
            time.sleep(.1)
            break
        if reads==2 and "/" in scenario:
            emit(method=scenario,params={})
        if reads==3 and scenario=="beside_changed":
            routing["chatgptAccountId"]="workspace-2"
    elif method=="turn/start":
        assert p["threadId"]=="T" and p["effort"]=="low"
        if scenario=="profile":
            assert p["outputSchema"]["required"]==["changes","organization","reply","question"]
            assert "organization" in p["outputSchema"]["properties"]
            assert "Group my skills." in p["input"][0]["text"]
        elif scenario=="draft" and "outputSchema" in p:
            assert p["outputSchema"]["required"]==["sentences"]
            assert "1 My draft." in p["input"][0]["text"]
        else:
            assert p["input"]==[{"type":"text","text":question}]
        if scenario=="no_id":
            sys.exit(1)
        started = {"turn":{"id":"U","status":"inProgress","items":[]}}
        if scenario in ("before_id","before_id_changed"):
            emit(**notice)
        if scenario!="early":
            emit(id=msg["id"],result=started)
        item={"type":"agentMessage","id":"M","text":"","phase":"final_answer"}
        if scenario=="notices":
            del item["phase"]
        notify("item/started",turnId="U",item=item)
        for t,u,m in [("X","U","M"),("T","X","M"),("T","U","X")]:
            notify("item/agentMessage/delta",threadId=t,turnId=u,itemId=m,delta="WRONG")
        logs.mkdir(exist_ok=True)
        (logs / "diagnostic").write_text(question + "Grü")
        notify("item/agentMessage/delta",turnId="U",itemId="M",delta="Grü")
        if scenario=="early":
            emit(id=msg["id"],result=started)
        if scenario in ("recheck","before_id","before_id_changed"):
            if scenario=="recheck":
                emit(**notice)
            again=json.loads(input())
            assert again["method"]=="account/read"
            if scenario!="recheck":
                with here.with_suffix(".received").open("a") as out:
                    out.write(json.dumps(again)+"\n")
            if scenario=="before_id_changed":
                response["workspaceRouting"]["chatgptAccountId"]="workspace-2"
            if scenario!="recheck":
                emit(id=again["id"],result=response)
        if scenario in ("pause","stop","disconnect","early","recheck"):
            here.with_suffix(".pid").write_text(str(os.getpid()))
            while not here.with_suffix(".go").exists():
                time.sleep(.01)
        if scenario=="died":
            sys.exit(0)
        if scenario=="tool":
            notify("item/started",turnId="U",item={"id":"tool","type":"webSearch"})
        text = "x"*65537 if scenario=="oversized" else "Final"
        if scenario=="profile":
            text = json.dumps({"changes": [], "organization": None, "reply": "Which project?", "question": None})
        if scenario=="draft":
            text = "<draft>My draft.</draft>"
            if "outputSchema" in p:
                text = json.dumps({"sentences":[]})
        if scenario in ("commentary","partial_answer"):
            item["phase"]=scenario
        notify("item/completed",turnId="U",item={**item,"text":text})
        notify("thread/tokenUsage/updated",turnId="U",tokenUsage={"total":{"inputTokens":12,"cachedInputTokens":9,"outputTokens":8}})
        fault=scenario in ("usageLimitExceeded","unauthorized","failed")
        notify("turn/completed",turn={"id":"U","status":"failed" if fault else "completed","items":[],
               "error":{"message":"private","codexErrorInfo":scenario} if fault else None})
        if scenario=="recheck":
            emit(id=again["id"],result=response)
        assert sys.stdin.read()==""
        break
    else:
        raise AssertionError(method)
    emit(id=msg["id"], result=response)
'''
    fake = page.clis.folder / "codex"
    fake.write_text(f"#!{sys.executable}\nscenario={scenario!r}\nquestion={QUESTION!r}\n" + program)
    return fake.with_suffix(".received")


@pytest.mark.parametrize(
    "scenario",
    [
        "beside",
        "beside_changed",
        "before_id",
        "before_id_changed",
        "split_beside",
        "startup_notice",
        "account/gatewayOAuth/changed",
        "modelProvider/authRecoveryStarted",
        "modelProvider/authRecoveryCompleted",
        "skills/changed",
        "mcpServer/startupStatus/updated",
    ],
)
async def test_routing_notice_rechecks_before_sending_or_showing_words(page, scenario):
    """A notice can share the last reply or arrive after submission but before its ID."""
    received = server(page, scenario)
    answer = Answer()
    await page.ask(answer, "codex")
    snapshot = await latest(answer)
    methods = [json.loads(line)["method"] for line in received.read_text().splitlines()]
    runs = counted(page.ws, "make_cv").get("codex", {}).get("runs", 0)
    assert runs == methods.count("turn/start") == int(scenario != "beside_changed")
    assert methods.count("account/read") == (2 if scenario == "startup_notice" else 3)
    if scenario in ("beside_changed", "before_id_changed"):
        assert snapshot["code"] == "account_changed" and snapshot["text"] == ""
    else:
        assert snapshot["state"] == "complete" and snapshot["text"] == "Final"
        assert counted(page.ws, "make_cv")["codex"]["cached_input_tokens"] == 9


@pytest.mark.parametrize("scenario", ["closed_pipe", "no_id"])
async def test_count_only_a_turn_written_in_full(page, scenario):
    """A closed input takes no question. A lost acknowledgment still costs one turn."""
    received = server(page, scenario)
    answer = Answer()
    await page.ask(answer, "codex")
    assert (await latest(answer))["state"] == "failed"
    sent = scenario == "no_id"
    assert ("turn/start" in received.read_text()) == sent
    assert counted(page.ws, "make_cv").get("codex", {}).get("runs", 0) == int(sent)


@pytest.mark.parametrize(
    "scenario",
    [
        "ignored",
        "instructions",
        "other_workspace",
        "provider",
        "model",
        "account",
        "saved",
        "old",
        "hooks",
        "otel",
        "modelProviders",
        "sqliteHome",
        "unknown",
        "routing",
        "nonlocal",
        "us",
        "missing_email",
        "missing_workspace",
        "other_user",
        "switch",
        "late",
        "offline",
        "dead_start",
        "malformed",
        "early_tool",
        "early_hook",
        "logout",
    ],
)
async def test_codex_requires_proof_before_releasing_any_text(page, scenario):
    """No rejected handshake receives the question or consumes a run."""
    received = server(page, scenario)
    answer = Answer()
    await page.ask(answer, "codex")
    snapshot = await latest(answer)
    assert snapshot["state"] == "failed"
    expected = "isolation_failed"
    if scenario in ("other_workspace", "other_user", "account", "switch", "late"):
        expected = "account_changed"
    elif scenario in ("missing_email", "missing_workspace", "offline"):
        expected = "login_check_failed"
    elif scenario == "old":
        expected = "update_required"
    elif scenario == "logout":
        expected = "signed_out"
    assert snapshot["code"] == expected
    assert snapshot["message"]
    assert ("too old" in snapshot["message"]) == (scenario == "old")
    if scenario == "late":
        assert received.read_text().count('"account/read"') == 3
    assert "turn/start" not in received.read_text() and QUESTION not in received.read_text()
    assert not counted(page.ws, "make_cv")


@pytest.mark.parametrize("scenario", ["pause", "stop", "disconnect", "early", "recheck"])
async def test_codex_shows_only_this_items_draft_before_the_final_text(page, scenario, monkeypatch):
    """Only turn/start sees the question. Neither a skill body nor another turn appears."""
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-key")
    skill = page.clis.folder.parent / "codex" / "skills" / "fir-private" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("---\nname: fir-private\ndescription: private\n---\nPrivateMarker")
    received = server(page, scenario)
    answer = Answer()
    task = asyncio.create_task(page.ask(answer, "codex"))
    try:
        first = await first_words(answer)
        assert not task.done() and first["text"] == "Grü" and first["state"] == "writing"
        assert await latest(answer) == first
        assert (chai_home() / "runs/answer/logs/diagnostic").read_text() == QUESTION + "Grü"
        raw = received.read_text()
        assert "PrivateMarker" not in raw and raw.count("$fir-private") == 1
        assert [json.loads(line)["method"] for line in raw.splitlines()] == [
            "initialize",
            "initialized",
            "configRequirements/read",
            "thread/start",
            "account/read",
            "account/read",
            "turn/start",
        ]
        if scenario == "stop":
            answer.stop()
        elif scenario == "disconnect":
            page.closed.set()
        else:
            received.with_suffix(".go").touch()
        await task
        last = await latest(answer)
        if scenario in ("stop", "disconnect"):
            assert last["text"] == "Grü" and last["state"] == "stopped"
        else:
            assert last["text"] == "Final" and last["state"] == "complete"
            assert counted(page.ws, "make_cv")["codex"]["cached_input_tokens"] == 9
        pid = received.with_suffix(".pid").read_text()
        await asyncio.to_thread(until, lambda: not running(pid), 3)
        assert not (chai_home() / "runs/answer").exists()
    finally:
        answer.stop()
        await asyncio.gather(task, return_exceptions=True)


@pytest.mark.parametrize(
    ("scenario", "code"),
    [
        ("failed", "unusable_answer"),
        ("died", "unusable_answer"),
        ("commentary", "unusable_answer"),
        ("partial_answer", "unusable_answer"),
        ("oversized", "unusable_answer"),
        ("tool", "unusable_answer"),
        ("usageLimitExceeded", "pending_quota"),
        ("unauthorized", "signed_out"),
    ],
)
async def test_codex_rejects_an_unfinished_or_unsafe_answer(page, scenario, code):
    """Even a completed item is only provisional until the whole turn succeeds."""
    server(page, scenario)
    answer = Answer()
    await page.ask(answer, "codex")
    last = await latest(answer)
    assert last["text"] == "Grü" and last["state"] == "failed" and last["code"] == code


async def test_codex_rechecks_permission_after_isolation(page):
    """Withdrawing permission while Codex starts leaves the server without a turn."""
    received = server(page, "pause")

    def check(conn, ready):
        """Refuse the last release check only."""
        if ready:
            raise DomainError(409, "revoked", "Permission changed.")

    answer = Answer()
    await page.ask(answer, "codex", check=check)
    assert (await latest(answer))["code"] == "revoked"
    assert "turn/start" not in received.read_text() and not counted(page.ws, "make_cv")


async def test_codex_previews_the_workspace_without_a_turn_and_keeps_proxies_private(
    page, monkeypatch, caplog
):
    """The owner sees the selected workspace. Only the two chat starts get proxy settings."""
    monkeypatch.setenv("HTTPS_PROXY", "http://user:proxy-secret@proxy.example.org:82")
    monkeypatch.setenv("no_proxy", "localhost")
    received = server(page, "notices")
    with acting_as(OWNER):
        approved = await preview(page.ws, page.request, "codex")
    assert approved == APPROVED
    assert "thread/start" not in received.read_text()
    assert "turn/start" not in received.read_text()
    assert not counted(page.ws, "make_cv")
    assert "HTTPS_PROXY" not in detection.environment("codex")
    answer = Answer()
    await page.ask(answer, "codex", account=approved)
    snapshot = await latest(answer)
    assert snapshot["state"] == "complete" and snapshot["text"] == "Final"
    public = str((snapshot, counted(page.ws, "make_cv"), caplog.text))
    for value in ("workspace-1", "user-1", "Fir", ACCOUNT, "proxy-secret"):
        assert value not in public
    assert "proxy-secret" not in received.read_text()


@pytest.mark.parametrize("reason", ["remote", "unsigned", "offline"])
async def test_only_a_local_owner_can_preview_a_readable_account(page, reason):
    """No login details reach a remote reader or a signed-out page."""
    received = server(page, reason)
    if reason == "remote":
        page.request.client.host = "192.0.2.1"
    if reason == "unsigned":
        page.request.cookies.clear()
    with acting_as(OWNER), pytest.raises(DomainError) as fault:
        await preview(page.ws, page.request, "codex")
    assert (
        fault.value.code
        == {
            "remote": "unavailable",
            "unsigned": "unauthorized",
            "offline": "login_check_failed",
        }[reason]
    )
    assert "CV" not in str(fault.value) and ACCOUNT not in str(fault.value)
    assert received.exists() == (reason == "offline")
    assert not counted(page.ws, "make_cv")


async def test_exact_workspace_does_not_select_codex_chat(page, monkeypatch, capsys):
    """An ordinary adapter can require a workspace comparison without using Codex."""
    from chai.assistant import answer
    from chai.assistant.adapters import SERVICES
    from chai.cli import answer as child

    def unexpected(*args, **kwargs):
        """Neither the Codex preview nor its turn belongs to this provider."""
        pytest.fail("unexpected Codex handler")

    def probe(name, *, details):
        """Only the chosen program may be probed."""
        assert name == "third" and details
        return {"state": "signed_in", "account": ACCOUNT}

    def ask(body, ready, folder, prompt, schema, timeout, *, on_text):
        """Only the ordinary turn may receive the question."""
        assert body["provider"] == "third" and prompt == QUESTION
        return {"proposal": {"text": TEXT}}

    monkeypatch.setitem(SERVICES, "third", SimpleNamespace(EXACT_WORKSPACE=True))
    monkeypatch.setitem(harness.RUNNERS, "third", SimpleNamespace())
    monkeypatch.setattr(SERVICES["codex"], "preview", unexpected)
    monkeypatch.setattr(harness.RUNNERS["codex"], "chat", unexpected)
    monkeypatch.setattr(detection, "probe", probe)
    monkeypatch.setattr(child, "ask", ask)
    monkeypatch.setattr(child, "receive", lambda: ({"provider": "third", "sent": QUESTION}, None))
    with acting_as(OWNER):
        assert await answer.preview(page.ws, page.request, "third") == ACCOUNT
        await answer.check_workspace(page.ws, page.request, "third", ACCOUNT)
    child.main()
    assert json.loads(capsys.readouterr().out) == {"proposal": {"text": TEXT}}
