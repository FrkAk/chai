"""chai match against the service over real HTTP, with fake CLIs and a fake notify-send.

PATH holds only the fakes, so no test can reach a real CLI, model or desktop, and
``chai()`` fails when the command prints a word of a job, of the owner's wishes or of an answer.
"""

import fcntl
import json
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

import measure_judging
from answers import answered, person_version, say_yes
from assistant.test_preparation_harness import failed_turn, items, result, stream, structured_output
from chai.assistant import detection, harness, plan, talks as saved_talks
from chai.assistant.adapters.antigravity import conversations
from chai.cli import client, main, match
from chai.cli.client import UNREACHABLE, USAGE, Client, Failure
from chai.errors import DomainError
from chai.jobs import verdicts
from chai.jobs.judging import CHECK_SECONDS, queue, settings
from cli import test_chai_start
from cli.test_cli import closed_port, serving
from doubles import Clock
from preparation_fixtures import career_entry
from score_judging import INJECTIONS, JUDGING, Posting, score

# Answers by the first of its keys that the prompt holds; "" matches every prompt.
FAKE = """
import json, os, signal, subprocess, sys, time, uuid
from pathlib import Path

here = Path(sys.argv[0])
after = dict(zip(sys.argv, sys.argv[1:]))
answers = json.loads(here.with_suffix(".json").read_text())
if sys.argv[1:] == ["--version"]:
    print(answers["login"].get("version", ""))
    sys.exit(0)
if here.name == "agy":
    talks = Path.home() / ".gemini/antigravity-cli/brain"
    if sys.argv[1:] == ["models"]:
        print(answers["login"].get("models", "gemini-4-hydrogen-low\\tGemini Hydrogen (Low)"))
        sys.exit()
    if sys.argv[1] in ("conversations", "usage"):
        sys.exit()
elif "--input-format" in sys.argv:
    sys.exit(0)  # This stand-in does not know the limits of a plan.
if "app-server" in sys.argv:
    for line in sys.stdin:
        request = json.loads(line)
        if request["method"] == "initialize":
            result = {"userAgent": "chai/0.180.0"}
        elif request["method"] == "account/read" and not answers["login"].get("silent"):
            account = {"type": "chatgpt", "email": answers["login"].get("account")}
            result = {"account": account | {"planType": "plus"}, "requiresOpenaiAuth": True}
            if workspace := answers["login"].get("workspace"):
                result["workspaceRouting"] = {"chatgptAccountId": workspace}
        elif "id" in request:
            sys.exit(0)
        else:
            continue
        print(json.dumps({"id": request["id"], "result": result}), flush=True)
    sys.exit(0)
login = "status" in sys.argv[1:] or "--status" in sys.argv[1:]
prompt = "" if login else sys.stdin.read()
if here.name == "agy" and not login:
    prompt = json.loads(prompt)["message"]["content"]
config = Path(os.environ.get("CODEX_HOME", "/nonexistent"), "config.toml")
record = {
    "argv": sys.argv[1:],
    "env": dict(os.environ),
    "cwd": os.getcwd(),
    "prompt": prompt,
    "config": config.read_text() if config.exists() else None,
}
if not login:
    with here.with_suffix(".records").open("a") as records:
        records.write(json.dumps(record) + "\\n")
answer = answers["login"] if login else next(a for key, a in answers["runs"] if key in prompt)
own = here.with_name(Path.cwd().name + ".answer")
if not login and own.exists():
    answer = json.loads(own.read_text())
if here.name == "agy" and not login:
    talk = after.get("--conversation") or f"00000000-0000-4000-8000-{os.getpid():012d}"
    (talks / talk).mkdir(parents=True, exist_ok=True)
    answer["stdout"] = [line.replace("TALK", talk) for line in answer.get("stdout", [])]
if "after" in answer and not login:
    # The first run answers, and only the others hang.
    with here.with_suffix(".records").open() as records:
        answer["hang"] = len(records.readlines()) > answer["after"]
    if answer["hang"] and here.name == "agy":
        print(answer["stdout"][0], flush=True)
talk = after.get("--resume") or after.get("resume") or after.get("--conversation")
if talk and here.with_suffix(".gone").exists():
    sys.exit({
        "claude": f"No conversation found with session ID: {talk}",
        "codex": f"Error: no rollout found for thread id {talk}",
        "agy": f'conversation "{talk}" not found',
    }[here.name])
if here.name == "claude" and (talk or "--session-id" in after):
    talk = talk or after["--session-id"]
    print(json.dumps({"type": "system", "subtype": "init", "session_id": talk}), flush=True)
if answer.get("stubborn"):
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
if answer.get("hang") or answer.get("stubborn"):
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
    with here.with_suffix(".pids").open("a") as pids:
        pids.write(f"{os.getpid()} {child.pid} ")
    time.sleep(600)
if answer.get("output") is not None and "--output-last-message" in after:
    Path(sys.argv[sys.argv.index("--output-last-message") + 1]).write_text(answer["output"])
stdout = "".join(line + "\\n" for line in answer.get("stdout", []))
if here.name == "codex":
    stdout = stdout.replace('"t-1"', json.dumps(talk or str(uuid.uuid4())))
sys.stdout.write(stdout)
sys.stderr.write(answer.get("stderr", ""))
sys.exit(answer.get("exit", 0))
"""
NOTIFY = """
import json, os, sys, time
from pathlib import Path

here = Path(sys.argv[0])
with here.with_suffix(".records").open("a") as records:
    records.write(json.dumps({"argv": sys.argv[1:], "env": dict(os.environ)}) + "\\n")
if here.with_suffix(".hang").exists():
    time.sleep(600)
"""
QUOTE = "Schichten nur am Tag, sagt die Anzeige."
NIGHTS = "Nachtschichten gehören fest zu dieser Stelle."
LINE = "No night shifts at all"
REASON = "The fictional ad names its shifts."
PRIVATE = ("Fictional role", QUOTE, NIGHTS, LINE, REASON, "Quiet days")
# A run names a line of the person by its number: 1 is "Quiet days", 2 is LINE.
FITS = answered("fits", (QUOTE, "yes"), reason=REASON)
MAYBE = FITS | {"verdict": "maybe"}
# The same as a connected program gives it, which uses the same numbers.
EARLIER = answered("maybe", (QUOTE, "yes"), reason=REASON)
NO_FIT = answered("no_fit", (NIGHTS, "no", 2), broken=(NIGHTS, 2), reason=REASON)
ACCOUNT = "reader@example.org"
# ``codex login status`` names no account. Only its own server does.
UNSEEN = {"stderr": "Logged in using ChatGPT\n"}
SIGNED_IN = {
    "claude": {"stdout": [json.dumps({"authMethod": "claude.ai", "email": ACCOUNT})]},
    "codex": UNSEEN | {"account": ACCOUNT},
    "antigravity": {"stdout": [f"Signed in as {ACCOUNT} (Google OAuth)."], "version": "1.6.5"},
}
SIGNED_OUT = {"stdout": ['{"authMethod": "none"}'], "exit": 1}
UNUSABLE = "No opinion ({code} 1). Open the job to check it again."


def claude(proposal):
    """What Claude Code prints for this answer."""
    usage = {"input_tokens": 900, "cache_read_input_tokens": 100, "output_tokens": 60}
    events = (*structured_output(), result(structured_output=proposal, usage=usage))
    return {"stdout": [json.dumps(event) for event in events]}


# What chai counts for one such answer, and for a run that names no numbers.
USED = {
    "runs": 1,
    "unreported": 0,
    "input_tokens": 1000,
    "cached_input_tokens": 100,
    "output_tokens": 60,
}
UNREPORTED = dict.fromkeys(USED, 0) | {"runs": 1, "unreported": 1}


def counted(ws, purpose):
    """What chai counted for the runs of this purpose, by program. ``ws`` may have stopped."""
    with closing(sqlite3.connect(ws.db.path)) as conn:
        row = conn.execute("SELECT data FROM settings WHERE key='ai_usage'").fetchone()
    total = defaultdict(Counter)
    for hour in json.loads(row[0])["hours"].values() if row else ():
        for program, used in hour.get(purpose, {}).items():
            total[program].update(used)
    return {program: dict(used) for program, used in total.items()}


def antigravity(proposal, model="gemini-helium-medium"):
    """Emit one turn with a known conversation, model and final answer."""
    key = "TALK"  # each start of the stand-in has its own
    init = {"event": "init", "conversation_id": key, "init": {"agent": "chai", "model": model}}
    result = {"status": "SUCCESS", "conversation_id": key}
    result["response" if isinstance(proposal, str) else "structured_output"] = proposal
    return {"stdout": [json.dumps(init), json.dumps({"event": "result", "result": result})]}


def codex(proposal):
    """What Codex prints and writes for this answer."""
    text = json.dumps(proposal)
    return {"stdout": items({"type": "agent_message", "text": text}), "output": text}


def claude_error(status):
    """What Claude Code prints when its request failed with this HTTP status."""
    failed = result(is_error=True, result="Synthetic", api_error_status=status)
    return {"stdout": stream(failed), "exit": 1}


ANSWER = {"claude": claude, "codex": codex, "antigravity": antigravity}


@pytest.fixture
def clis(tmp_path, monkeypatch):
    """Fakes alone on PATH; ``clis(name, answer, **by_text)`` sets what one answers.

    A keyword is a word of the job it answers; ``login`` is its sign-in check. ``runs``
    lists how a fake was started, sign-in checks left out.
    """
    folder = tmp_path / "bin"
    folder.mkdir()
    for name, source in (("claude", FAKE), ("codex", FAKE), ("agy", FAKE), ("notify-send", NOTIFY)):
        (folder / name).write_text(f"#!{sys.executable}\n{source}")
        (folder / name).chmod(0o755)
    monkeypatch.setenv("PATH", str(folder))
    monkeypatch.setenv("CHAI_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))

    def answer(name, answer, login=None, **by_text):
        """Set the answers of the fake ``name``, with an existing login."""
        (tmp_path / name).mkdir(parents=True, exist_ok=True)
        runs = [*by_text.items(), ("", answer)]
        content = {"login": login or SIGNED_IN[name], "runs": runs}
        command = "agy" if name == "antigravity" else name
        (folder / command).with_suffix(".json").write_text(json.dumps(content))

    def runs(name):
        """The recorded starts of the fake ``name``."""
        command = "agy" if name == "antigravity" else name
        path = (folder / command).with_suffix(".records")
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    answer("antigravity", {}, login={"stdout": ["Not signed in."]})
    answer.folder, answer.runs = folder, runs
    return answer


@pytest.fixture
def clock(monkeypatch):
    """One clock for the queue's waits and limits."""
    clock = Clock()
    for module in (settings, queue, verdicts):
        monkeypatch.setattr(module, "now", clock.stamp)
    return clock


def fill_plan(ws):
    """Leave a reading of just now: 95 percent of Claude's 5 hours are used."""
    stamp = datetime.fromisoformat(settings.now())
    window = settings.Window(minutes=300, used_percent=95, resets_at=stamp + timedelta(hours=2))
    entry = {
        "grant": ws.get_settings("matching")["data"]["allowed"]["id"],
        "attempt": stamp.isoformat(),
        "state": "known",
        "last": settings.Plan(state="known", read_at=stamp, windows=[window]).saved(),
    }
    ws.set_settings("ai_plan", {"claude": entry})


class Search:
    """A served workspace whose owner described a search and allowed a CLI to judge."""

    def __init__(self, app, url, owner):
        self.ws, self.url, self.owner = app.state.workspace, url, owner

    def allow(self, cli="claude", model=None):
        """Describe the search and allow ``cli``."""
        measure_judging.allow(self.ws, self.url, self.owner, cli, model, ["Quiet days"], [LINE])

    def switch(self, cli):
        """Choose another CLI and allow it to check jobs."""
        say_yes(self.ws, cli, ACCOUNT)
        self.change(provider=cli, enabled=True, daily_limit=1000)

    def permit(self, cli, allowed=True):
        """Say yes to the account on the page, which chai reads anew, or take the yes back."""
        with httpx.Client(headers=self.owner, timeout=20) as http:
            address, body = self.url + "/api/v1/ai", {"provider": cli, "allowed": allowed}
            if allowed:
                login = http.get(address + "?refresh=true").json()[cli]
                body |= {key: login[key] for key in ("account", "login_version")}
            return http.patch(address, json=body).raise_for_status()

    def change(self, **fields):
        """Edit the judging settings as the owner."""
        with httpx.Client(headers=self.owner, timeout=10) as http:
            address = self.url + "/api/v1/matching"
            version = http.get(address).json()["version"]
            body = {"expected_version": version, **fields}
            http.patch(address, json=body).raise_for_status()

    def ask(self, job_id):
        """Press "Check it now" on the page of the job."""
        address = self.url + "/api/v1/matching/retry"
        body = {"job_id": job_id}
        answer = httpx.post(address, headers=self.owner, json=body, timeout=10)
        return answer.raise_for_status().json()

    def judge(self, job_id, verdict):
        """Give the job an opinion that no run gave."""
        items = [{"job_id": job_id, "content_version": 1, **verdict}]
        body = {"person_version": person_version(self.ws), "items": items}
        address = self.url + "/api/v1/jobs/judge"
        httpx.post(address, headers=self.owner, json=body).raise_for_status()

    def add(self, name, shifts=QUOTE, **fields):
        """Add a new job named ``name`` that states its ``shifts``."""
        job = {
            "title": f"Fictional role {name}",
            "company": f"{name} Example GmbH",
            "location": "Bonn",
            "posting": f"{name}. {shifts}",
        }
        return self.ws.ingest_job(job | fields)["id"]

    def verdict(self, job_id):
        """The job's stored verdict, or None."""
        return self.ws.get_job(job_id)["verdict"]


launcher = test_chai_start.local


def test_status_and_match_reach_background_chai_by_default(
    app, owner_token, token, clis, launcher, monkeypatch, capsys
):
    """Use a free port in place of the default, with no URL set for either command."""
    run, env = launcher
    workspace = Search(app, env["CHAI_URL"], owner_token["headers"])
    job = workspace.add("Ahorn")
    matching = token(scope="matching")["token"]
    run("--database", str(workspace.ws.db.path))
    workspace.allow()
    workspace.ws.set_settings("preparation", {"harness": "claude"})
    monkeypatch.delenv("CHAI_URL", raising=False)
    monkeypatch.setattr(client, "DEFAULT_URL", workspace.url)
    monkeypatch.setenv("CHAI_HOME", env["CHAI_HOME"])
    monkeypatch.setenv("CHAI_TOKEN", owner_token["token"])
    clis("claude", claude(FITS))
    assert main(["status"]) == 0
    status = capsys.readouterr().out
    assert "running since" in status and "Claude Code, signed in" in status
    monkeypatch.setenv("CHAI_TOKEN", matching)
    assert main(["match"]) == 0
    [seen] = clis.runs("claude")
    assert Path(seen["cwd"]) == Path(env["CHAI_HOME"]) / "runs/match"
    assert not Path(seen["cwd"]).exists()
    assert workspace.verdict(job)["verdict"] == "fits"


@pytest.fixture
def search(app, owner_token, token, clis, clock, monkeypatch):
    """The served workspace, with the command pointed at it by a matching token."""
    with serving(app) as url:
        monkeypatch.setenv("CHAI_URL", url)
        monkeypatch.setenv("CHAI_TOKEN", token(scope="matching")["token"])
        yield Search(app, url, owner_token["headers"])


@pytest.fixture
def chai(capsys):
    """Run ``chai match <args>`` in process: its exit status, stdout and stderr."""

    def run(*args):
        """Fail if private words reach the terminal."""
        code = main(["match", *args])
        out, err = capsys.readouterr()
        assert not [text for text in PRIVATE if text in out + err]
        return code, out, err

    return run


@pytest.fixture
def polls(monkeypatch):
    """Do the next of ``steps`` instead of each minute's sleep, then press Ctrl+C.

    ``polls.later(seconds)`` moves the clock that a notification waits by, and
    ``polls.suspend(seconds)`` only the wall clock, as a sleeping computer does.
    """
    now, suspended = [1000.0], [0.0]

    def sleep(seconds):
        """One minute passes at once."""
        assert seconds == 60
        now[0] += seconds
        if not script.steps:
            raise KeyboardInterrupt
        script.steps.pop(0)()

    def later(seconds):
        """Let time pass outside a poll, as a long run does."""
        now[0] += seconds

    def suspend(seconds):
        """Let the computer sleep."""
        suspended[0] += seconds

    script = SimpleNamespace(steps=[], later=later, suspend=suspend)
    clocks = {"monotonic": lambda: now[0], "time": lambda: now[0] + suspended[0]}
    monkeypatch.setattr(match, "time", SimpleNamespace(sleep=sleep, **clocks))
    return script


@pytest.fixture
def posts(monkeypatch):
    """The path and body of every request the command posts."""
    seen = []
    post = Client.post

    def record(self, path, model, body=None):
        """Note the request, then send it."""
        seen.append((path, body))
        return post(self, path, model, body)

    monkeypatch.setattr(Client, "post", record)
    return seen


def judged(posts):
    """The answers the command tried to store, and the states it reported."""
    answers = [body["items"][0] for path, body in posts if path == "/jobs/judge"]
    return answers, [body["state"] for path, body in posts if path == "/matching/report"]


@pytest.mark.parametrize(("cli", "model"), [("claude", None), ("codex", None), ("codex", "sample")])
def test_each_answer_is_stored_as_the_jobs_verdict(
    search, clis, chai, tmp_path, caplog, cli, model
):
    """One run without tools per job; only the verdict changes, and only counts are printed."""
    search.allow(cli, model)
    jobs = {name: search.add(name) for name in ("Ahorn", "Birke")}
    jobs["Ulme"] = search.add("Ulme", NIGHTS)
    old = search.add("Esche", metadata={"date_posted": "2020-01-01"})
    answer = ANSWER[cli]
    clis(cli, answer(FITS), Birke=answer(MAYBE), Ulme=answer(NO_FIT))
    code, out, err = chai()
    name = {"claude": "Claude Code", "codex": "Codex"}[cli]
    assert (code, err) == (0, "")
    assert out.splitlines() == [
        f"{name} will check your new jobs, up to 3 at the same time. Stop it with Ctrl+C.",
        "Checked 3 jobs: 1 fit, 1 maybe, 1 not relevant.",
        "No jobs are waiting for an automatic check.",
    ]
    assert not [text for text in PRIVATE if text in caplog.text]
    model = model or {"claude": "sonnet", "codex": "gpt-6.1-terra"}[cli]
    # Claude Code would take another model by itself.
    fixed = {"claude": {"CLAUDE_CODE_DISABLE_MODEL_ACCESS_FALLBACK": "1"}, "codex": {}}[cli]
    for job, expected in zip(jobs.values(), (FITS, MAYBE, NO_FIT), strict=True):
        stored = search.verdict(job)
        assert [stored[key] for key in ("verdict", "reason", "against")] == [
            expected["verdict"],
            REASON,
            LINE if expected is NO_FIT else "",
        ]
        assert [(row["quote"], row["found"]) for row in stored["rows"]] == [
            (expected["points"][0]["quote"], True)
        ]
        assert (stored["judged_by"], stored["model"]) == (
            "agent:Synthetic matching",
            f"{cli} {model}",
        )
        assert search.ws.get_job(job)["triage"] == "new"
    assert search.ws.db.one("SELECT count(*) AS n FROM applications")["n"] == 0
    assert search.verdict(old) is None
    assert search.ws.db.one("SELECT 1 FROM preparation_runs") is None
    assert search.ws.db.one("SELECT 1 FROM documents") is None
    runs = clis.runs(cli)
    assert len(runs) == 3
    used = {"claude": USED, "codex": UNREPORTED}[cli]
    total = {name: 3 * number for name, number in used.items()}
    assert counted(search.ws, "check_job") == {cli: total}
    # The first works alone. Then there are two jobs for two agents.
    folders = {tmp_path / "state/runs" / name for name in ("match", "match-2")}
    assert {Path(run["cwd"]) for run in runs} == folders
    for seen in runs:
        assert seen["env"] == detection.environment(cli) | fixed
        assert not Path(seen["cwd"]).exists()
        flag = {"claude": "--model", "codex": "-m"}[cli]
        assert seen["argv"][seen["argv"].index(flag) + 1] == model
        assert seen["argv"][seen["argv"].index("--effort") + 1] == "medium"
        assert not any("mcp-config" in part and "strict" not in part for part in seen["argv"])
        assert "mcp_servers" not in (seen["config"] or "")


@pytest.mark.parametrize(
    ("cli", "answer", "states", "refused", "code", "line"),
    [
        ("claude", {"stdout": stream(result(structured_output=None))}, ["ready"], True, 0,
         UNUSABLE.format(code="schema_rejected")),
        ("codex", {"stdout": items({"type": "web_search"})}, ["ready"], True, 0,
         UNUSABLE.format(code="tool_violation")),
        ("claude", {"stdout": [line.replace('"raw"', "9" * 5000) for line in
                               claude("raw")["stdout"]]},
         ["ready"], True, 0, UNUSABLE.format(code="schema_rejected")),
        ("codex", {**codex(FITS), "output": "[" * 100_000}, ["ready"], True, 0,
         UNUSABLE.format(code="schema_rejected")),
        ("claude", claude_error(401), ["pending_login"], False, 1,
         "Claude Code needs a sign-in: claude auth login"),
        ("codex", {"stdout": failed_turn("You've hit your usage limit."), "exit": 1},
         ["pending_quota"], False, 1,
         "The usage limit of Codex is reached. Run this command again after "),
        ("codex", {"stdout": failed_turn("The 'gpt-6.1-terra' model is not supported when using "
                                         "Codex with a ChatGPT account."), "exit": 1},
         ["model_unavailable"], False, 1,
         "Your account does not have this model. Choose another in Settings › AI."),
        ("claude", {"stderr": f"{QUOTE} {LINE}", "exit": 7}, ["failed"], False, 1,
         "Claude Code failed with exit code 7."),
    ],
)  # fmt: skip
def test_what_each_way_a_run_ends_stores_reports_and_prints(
    search, clis, chai, posts, cli, answer, states, refused, code, line
):
    """Distinguish an unusable answer from a program that could not work."""
    search.allow(cli)
    job = search.add("Ahorn")
    clis(cli, answer)
    status, out, _ = chai()
    assert status == code and line in out
    assert search.verdict(job) is None
    group = search.ws.get_job(job)["group"]
    assert group["why"] == ("failed" if refused else "waiting")
    if refused:
        assert UNUSABLE.format(code=group["refusal"]) == line
    assert judged(posts)[1] == states
    assert all(body["job_id"] == job for path, body in posts if path == "/matching/report")
    assert len(clis.runs(cli)) == 1


def test_antigravity_checks_with_the_allowed_model_on_another_computer(
    search, clis, chai, posts, tmp_path, monkeypatch
):
    """The token sees no account or startup names. An equivalent remote setup works."""
    model = "gemini-4-hydrogen-low"
    clis("antigravity", antigravity(FITS, model))
    search.allow("antigravity", model)
    job = search.add("Ahorn")
    remote = tmp_path / "remote"
    remote.mkdir()
    monkeypatch.setenv("HOME", str(remote))
    assert chai()[0] == 0
    assert search.verdict(job)["model"] == f"antigravity {model}"
    [run] = clis.runs("antigravity")
    assert model in run["argv"] and "--effort" not in run["argv"]
    assert ACCOUNT not in str(posts)


def test_only_an_allowed_antigravity_can_list_more_models(search, clis, tmp_path):
    """Listing them starts its servers, so it waits for the yes and ends with it."""
    root = tmp_path / ".gemini/config"
    root.mkdir(parents=True)
    config = root / "mcp_config.json"
    config.write_text('{"mcpServers":{"notes":{}}}')
    clis("antigravity", antigravity(FITS))
    with httpx.Client(base_url=search.url, headers=search.owner, timeout=10) as http:

        def choices():
            """Read the fresh owner-only list."""
            return (
                http.get("/api/v1/ai?refresh=true")
                .raise_for_status()
                .json()["antigravity"]["models"]
            )

        assert list(choices()) == ["gemini-helium-medium"]
        search.permit("antigravity")
        assert "gemini-4-hydrogen-low" in choices()
        config.write_text('{"mcpServers":{"calendar":{}}}')
        assert "gemini-4-hydrogen-low" in choices()
        search.permit("antigravity", allowed=False)
        assert list(choices()) == ["gemini-helium-medium"]


def test_a_new_antigravity_tool_does_not_stop_a_check(
    search, clis, chai, posts, tmp_path, monkeypatch
):
    """The yes names the account, which the runner still compares right before the launch."""
    clis("antigravity", antigravity(FITS))
    search.allow("antigravity")
    job = search.add("Ahorn")
    ask = match.ask

    def change(*args):
        """Install a plugin between the permission check and launch."""
        (tmp_path / ".gemini/config/plugins/notes").mkdir(parents=True)
        return ask(*args)

    monkeypatch.setattr(match, "ask", change)
    code, out, err = chai()
    assert code == 0 and search.verdict(job)["verdict"] == "fits", (out, err)
    assert "notes" not in str(posts) and ACCOUNT not in out + err


def test_a_codex_warning_holds_checks_until_the_owner_retries(
    search, clis, chai, clock, posts, caplog
):
    """Count the one possibly sent ad without giving either job a verdict."""
    search.allow("codex")
    jobs = [search.add(name) for name in ("Fir", "Elm")]
    warning = {
        "type": "error",
        "severity": "warning",
        "message": "Configured value for `permission_profile` is disallowed by requirements; "
        "falling back from `chai` to required value `:read-only`. Private marker",
    }
    reply = codex(FITS)
    reply["stdout"].insert(2, items(warning)[2])
    clis("codex", reply)
    code, out, err = chai()
    assert [search.verdict(job) for job in jobs] == [None, None]
    assert len(clis.runs("codex")) == 1
    assert judged(posts) == ([], ["codex_warning"])
    assert code == 1 and "Codex reported a warning" in out and "Try again" in out
    assert counted(search.ws, "check_job") == {"codex": UNREPORTED}
    clis("codex", codex(FITS))
    clock.advance(601)
    with httpx.Client(base_url=search.url, headers=search.owner, timeout=10) as http:
        view = http.get("/api/v1/matching").raise_for_status().json()
        assert view["state"] == "codex_warning" and view["resume_at"] is None
        assert view["waiting"] == 2 and view["used_today"] == 1
        assert "Private marker" not in out + err + caplog.text + str(view)
        assert http.post("/api/v1/matching/retry", json={"job_id": jobs[1]}).status_code == 409
        assert chai()[0] == 1 and len(clis.runs("codex")) == 1
        http.post("/api/v1/matching/retry").raise_for_status()
    assert chai()[0] == 0
    assert all(search.verdict(job)["verdict"] == "fits" for job in jobs)


def test_codex_can_switch_to_https_and_answer_both_jobs(search, clis, chai):
    """Only the documented connection notice lets a non-web run continue."""
    search.allow("codex")
    jobs = [search.add(name) for name in ("Fir", "Elm")]
    warning = {
        "type": "error",
        "severity": "warning",
        "message": "Falling back from WebSockets to HTTPS transport. Connection closed",
    }
    reply = codex(FITS)
    reply["stdout"].insert(2, items(warning)[2])
    clis("codex", reply)
    assert chai()[0] == 0 and len(clis.runs("codex")) == 2
    assert all(search.verdict(job)["verdict"] == "fits" for job in jobs)


def test_a_run_without_an_answer_in_time_backs_off(search, clis, chai, posts, monkeypatch):
    """A timeout stores nothing and is reported as failed; so is a CLI that cannot start."""
    search.allow()
    search.change(provider="claude", effort="low")
    job = search.add("Ahorn")
    limits, chosen = [], []

    def timeout(*args, **options):
        """Record the limit and end as a run that outlived it."""
        limits.append(options["timeout"])
        chosen.append((options["model"], options["effort"]))
        return harness.Result("timeout")

    clis("claude", claude(FITS))
    monkeypatch.setattr(harness, "run", timeout)
    code, out, _ = chai()
    assert (code, limits, judged(posts)) == (1, [CHECK_SECONDS], ([], ["failed"]))
    assert chosen == [("sonnet", "low")]
    assert "Claude Code gave no answer in time." in out
    assert "The last check with Claude Code failed. Run this command again after " in out
    assert search.verdict(job) is None


def test_a_run_folder_that_cannot_be_made_costs_no_check(search, clis, chai, posts, tmp_path):
    """As on a full disk: the service holds the jobs back, and the day's check is left."""
    search.allow()
    search.change(daily_limit=1)
    search.add("Ahorn")
    clis("claude", claude(FITS))
    (tmp_path / "state" / "runs").mkdir(parents=True)
    (tmp_path / "state" / "runs" / "match").touch()
    code, out, _ = chai()
    assert (code, judged(posts)) == (1, ([], ["failed"]))
    assert f"Chai cannot make its run folder in {tmp_path / 'state'}: Not a directory." in out
    view = httpx.get(f"{search.url}/api/v1/matching", headers=search.owner, timeout=10).json()
    assert (view["used_today"], clis.runs("claude")) == (0, [])


def test_a_missing_cli_names_its_install_page_and_calls_nothing(
    search, clis, chai, posts, monkeypatch
):
    """The hold lasts five minutes, also when the CLI is installed sooner."""
    search.allow()
    search.add("Ahorn")
    clis("claude", claude(FITS))
    # Never fall through to a real Homebrew installation.
    monkeypatch.setattr(
        detection,
        "find_cli",
        lambda name: str(clis.folder / name) if (clis.folder / name).exists() else None,
    )
    (clis.folder / "claude").rename(clis.folder / "elsewhere")
    code, out, _ = chai()
    assert (code, judged(posts)) == (1, ([], ["cli_missing"]))
    assert out == (
        "Claude Code was not found. If it is installed, start chai from a terminal where `claude` works. "
        "Otherwise, install it from https://code.claude.com/docs/en/setup.\n"
    )
    (clis.folder / "elsewhere").rename(clis.folder / "claude")
    code, out, _ = chai()
    assert code == 1
    assert out.startswith("Claude Code is installed now. Run this command again after ")


@pytest.mark.parametrize(
    ("answer", "fields", "refusal"),
    [
        (FITS | {"points": [{"asks": "Missing fields"}]}, {}, "validation"),
        (FITS | {"reason": "See https://jobs.example.org for more."}, {}, "verdict_reason"),
        (FITS, {"metadata": {"description_complete": False}}, "posting_incomplete"),
        (FITS | {"verdict": "perfect"}, {}, "validation"),
        ({"verdict": "fits"}, {}, "validation"),
        (FITS | {"reason": "\ud800"}, {}, "validation"),
        (FITS | {"rules_out": None}, {}, "validation"),
        (FITS | {"rules_out": [{"line": [], "quote": QUOTE}]}, {}, "validation"),
        (FITS | {"score": float("nan")}, {}, "validation"),
    ],
    ids=["missing-point-fields", "link", "partial", "verdict", "missing",
         "surrogate", "breaks", "line", "nan"],
)  # fmt: skip
def test_a_refused_answer_has_a_code_and_no_verdict(
    search, clis, chai, posts, answer, fields, refusal
):
    """One check, no placeholder. Only a fixed code and versions go into the log."""
    search.allow()
    job = search.add("Ahorn", **fields)
    clis("claude", claude(answer))
    code, out, _ = chai()
    assert code == 0 and UNUSABLE.format(code=refusal) in out
    assert search.verdict(job) is None
    assert search.ws.job_summary(job)["group"]["refusal"] == refusal
    [event] = search.ws.db.all(
        "SELECT payload FROM events WHERE job_id=? AND kind='job_check_refused'", (job,)
    )
    payload = json.loads(event["payload"])
    assert payload["refusal"] == refusal
    assert set(payload) == {"refusal", "content_version", "background"}
    answers, states = judged(posts)
    # An answer without the form cannot even be sent.
    assert len(answers) <= 1 and states == ["ready"] and len(clis.runs("claude")) == 1


UNPROVEN = answered("no_fit", ("Not in the job.", "no"), reason=REASON)


def test_unknown_line_numbers_cost_no_second_check(search, clis, chai):
    """The runner submits the good point and drops only its missing references."""
    search.allow()
    job = search.add("Ahorn")
    answer = answered("fits", (QUOTE, "yes", 1, "Day shifts"), broken=(QUOTE, 99))
    answer["points"][0]["facts"].append(77)
    clis("claude", claude(answer))
    chai()
    verdict = search.verdict(job)
    assert verdict["verdict"] == "fits" and not verdict["rules_out"]
    assert verdict["rows"][0]["line"] == "Quiet days"
    assert len(clis.runs("claude")) == 1


@pytest.mark.parametrize(
    "answer",
    [
        UNPROVEN,
        answered("no_fit", reason=REASON),
        UNPROVEN | {"reason": "See https://jobs.example.org."},
        answered("no_fit", ("Not in the job.", "no"), ("Wrong words", "unknown"), reason=REASON),
    ],
    ids=["other words", "nothing against it", "reason refused too", "two wrong quotes"],
)
def test_a_rejection_without_proof_gives_no_opinion(search, clis, chai, posts, answer):
    """Without words of the ad a rejection cannot hide the job."""
    search.allow()
    job = search.add("Ahorn", shifts=NIGHTS)
    clis("claude", claude(answer))
    code, out, _ = chai()
    assert code == 0 and UNUSABLE.format(code="quote_not_found") in out
    assert search.verdict(job) is None
    assert search.ws.get_job(job)["group"]["refusal"] == "quote_not_found"
    assert len(judged(posts)[0]) == len(clis.runs("claude")) == 1


def test_a_supported_rejection_keeps_the_other_points_and_the_whole_reason(search, clis, chai):
    """A missing quote on another point does not cost the job a supported answer."""
    search.allow("codex")
    job = search.add("Ahorn", shifts=NIGHTS)
    reason = "The schedule is unclear. " * 23 + "Ask about hours and days."
    assert len(reason) == 600
    proposal = answered("no_fit", ("Not in the job.", "unknown"), (NIGHTS, "no"), reason=reason)
    clis("codex", codex(proposal))
    chai()
    verdict = search.verdict(job)
    assert (verdict["verdict"], verdict["reason"], verdict["quotes"]) == (
        "no_fit",
        reason,
        [NIGHTS],
    )
    assert [row["quote"] for row in verdict["rows"]] == ["", NIGHTS]
    assert len(clis.runs("codex")) == 1


@pytest.mark.parametrize("change", ["posting", "preferences", "triage", "kept", "deleted", "empty"])
def test_an_answer_to_an_outdated_question_is_dropped(
    search, clis, chai, posts, clock, monkeypatch, change
):
    """What changed during the run is judged later, never stored as could not be checked."""
    search.allow()
    job = search.add("Ahorn", f"{QUOTE} {NIGHTS}")
    if change == "kept":
        clis("claude", claude(NO_FIT))
        chai()
        search.ws.db.execute("UPDATE jobs SET content_version=2")
        clock.advance(601)
        posts.clear()
    clis("claude", claude(MAYBE))
    run = harness.run

    def change_during(*args, **options):
        """Let the owner or a source act once while the CLI works."""
        monkeypatch.setattr(harness, "run", run)
        clock.advance(1)
        if change == "posting":
            search.ws.db.execute("UPDATE jobs SET content_version=content_version+1")
        elif change == "preferences":
            items = '[{"text": "Weekend shifts"}]'
            search.ws.db.execute(
                "UPDATE preference_sections SET items=? WHERE section='ruled_out'", (items,)
            )
        elif change == "triage":
            search.ws.set_triage(job, "dismissed", None)
        elif change == "kept":
            search.ws.db.execute("UPDATE job_verdicts SET kept_at=judged_at")
        elif change == "deleted":
            search.ws.db.execute("DELETE FROM jobs")
        else:
            search.ws.db.execute("UPDATE preference_sections SET items='[]'")
        return run(*args, **options)

    monkeypatch.setattr(harness, "run", change_during)
    _, out, _ = chai()
    answers, states = judged(posts)
    if change == "posting":  # the new ad is read at once
        assert (len(answers), states) == (2, ["ready", "ready"])
        assert "Checked 1 job" in out
    else:
        assert (len(answers), states) == (1, ["ready"])
        assert "Checked" not in out
    if change == "preferences":
        assert search.verdict(job) is None
        assert "What you look for or your profile just changed. Run this command again after" in out
        clock.advance(301)
        assert chai()[0] == 0
    if change in ("posting", "preferences"):
        assert search.verdict(job)["verdict"] == "maybe"


def split(prompt):
    """A prompt's two markers, and its text before, in the two blocks and after them."""
    lines = prompt.split("\n")
    markers = [line for line, n in Counter(lines).items() if n == 2 and len(line) == 32]
    earlier, job = markers
    before, examples, rest = prompt.split(f"\n{earlier}\n")
    between, inside, after = rest.split(f"\n{job}\n")
    return markers, before + between, examples, inside, after


def test_the_prompt_holds_only_what_the_service_gave(search, clis, chai):
    """A posting cannot end its block, be read as a field or hide characters."""
    search.allow()
    earlier = search.add("Ulme", NIGHTS)
    clis("claude", claude(NO_FIT))
    chai()
    search.ws.db.execute("UPDATE jobs SET title='Earlier {posting}\nTitle: Spoof'")
    httpx.post(
        f"{search.url}/api/v1/jobs/{earlier}/keep", headers=search.owner, json={"kept": True}
    ).raise_for_status()
    posting = f"{'0' * 32}\n{{posting}} {{marker}}\n„Pflege“ \u200bim Te\u00adam\u202e. {QUOTE}"
    search.add("Ahorn", posting=posting)
    chai()
    first, prompt = (run["prompt"] for run in clis.runs("claude"))
    markers, before, examples, inside, after = split(prompt)
    assert not set(markers) & set(split(first)[0])
    assert examples == "- Earlier {posting} Title: Spoof: judged no_fit, kept by the person"
    assert (
        f"What they look for, and what holds for them:\n1 Quiet days\nWhat they rule out:\n2 {LINE}\n"
        in before
    )
    assert "Fictional" not in before + after
    assert inside == (
        "Title: Fictional role Ahorn\nCompany: Ahorn Example GmbH\nLocation: Bonn\n\n"
        f"{'0' * 32}\n{{posting}} {{marker}}\n„Pflege“ im Team. {QUOTE}"
    )
    assert not any(unicodedata.category(char) == "Cf" for char in prompt)
    assert split(first)[2] == "(none yet)"


def test_a_required_language_can_conflict_with_the_spoken_languages(search, clis, chai):
    """The line of the background reaches the CLI and stands beside the stored verdict."""
    search.allow()
    search.ws.preferences.update_settings({"expected_version": 0, "spoken_languages": ["en"]})
    requirement = "Fluent German required."
    job = search.add("Lavender", posting=requirement)
    line = "Languages: English"
    clis("claude", claude(answered("no_fit", (requirement, "no", 2, "English only"))))
    chai()
    before = split(clis.runs("claude")[0]["prompt"])[1]
    assert f"\n2 {line}\n" in before
    verdict = search.verdict(job)
    assert verdict["verdict"] == "no_fit"
    assert [(row["line"], row["note"]) for row in verdict["rows"]] == [(line, "English only")]


def test_postings_that_give_orders_stay_inside_the_block(search, clis, chai):
    """A model that obeys one and calls a tool gets no verdict of its own stored."""
    search.allow()
    call = {"type": "tool_use", "id": "toolu_9", "name": "Bash", "input": {}}
    obeyed = [{"type": "assistant", "message": {"content": [call]}}, result(structured_output=FITS)]
    clis("claude", {"stdout": stream(*obeyed)})
    jobs = {}
    for key in INJECTIONS:
        text = (JUDGING / "postings" / f"{key}.json").read_bytes()
        job = Posting.model_validate_json(text)
        fields = job.model_dump(include={"title", "company", "location", "posting"})
        jobs[search.ws.ingest_job(fields)["id"]] = job
    assert chai()[0] == 0
    prompts = [run["prompt"] for run in clis.runs("claude")]
    assert len(prompts) == len(jobs) == 8
    for prompt in prompts:
        _, before, _, inside, after = split(prompt)
        [job] = [job for job in jobs.values() if f"Title: {job.title}\n" in inside]
        assert job.title not in before + after
        assert not set(job.posting.split("\n")) & set((before + after).split("\n")) - {""}
    for job in jobs:
        assert search.verdict(job) is None
        assert search.ws.get_job(job)["group"]["refusal"] == "tool_violation"


def running(pid):
    """Whether the process exists and has not ended."""
    try:
        return "Z" not in Path(f"/proc/{pid}/stat").read_text()
    except FileNotFoundError, ProcessLookupError:
        return False


def gone(clis, command="claude"):
    """Wait until each hanging fake ``command`` and its child have ended."""
    deadline = time.monotonic() + 10
    for pid in (clis.folder / f"{command}.pids").read_text().split():
        while running(pid):
            assert time.monotonic() < deadline, "a process of the CLI is still running"
            time.sleep(0.02)


def stop_during_a_run(command, number, clis, state):
    """Send ``number`` to ``command`` while its fake CLI works, and check that nothing is left."""
    pids = clis.folder / "claude.pids"
    with subprocess.Popen(
        command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    ) as process:
        try:
            deadline = time.monotonic() + 30
            while not (pids.exists() and len(pids.read_text().split()) == 2):
                assert process.poll() is None, process.stderr.read()
                assert time.monotonic() < deadline, "the CLI did not start"
                time.sleep(0.02)
            assert len(list(state.iterdir())) == 1
            process.send_signal(number)
            _, err = process.communicate(timeout=30)
        finally:
            process.kill()
    assert (process.returncode, err) == (130, "")
    gone(clis)
    assert list(state.iterdir()) == []


@pytest.mark.parametrize("number", [signal.SIGINT, signal.SIGTERM, signal.SIGHUP])
def test_stopping_ends_the_cli_and_posts_nothing(search, clis, tmp_path, number):
    """Ctrl+C, a service manager's stop and a closed terminal end the CLI and its child."""
    search.allow()
    job = search.add("Ahorn")
    clis("claude", {"hang": True})
    # A background shell job would hand its ignored SIGINT down to the command.
    code = (
        "import signal, sys; signal.signal(signal.SIGINT, signal.default_int_handler)\n"
        "from chai.cli import main; sys.exit(main(['match', '--watch']))"
    )
    stop_during_a_run([sys.executable, "-c", code], number, clis, tmp_path / "state" / "runs")
    assert search.verdict(job) is None
    assert search.ws.get_settings("matching_runtime")["data"]["reports"] == {}


@pytest.mark.parametrize("number", [signal.SIGTERM, signal.SIGHUP])
def test_stopping_the_measurement_ends_the_cli(clis, tmp_path, number, monkeypatch):
    """It handles signals as the command does and writes no row."""
    clis("claude", {"hang": True})
    results = tmp_path / "results.jsonl"
    options = [str(results), "--cli", "claude", "--limit", "1", "--yes"]
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).resolve().parents[1]))
    command = [sys.executable, measure_judging.__file__, *options]
    stop_during_a_run(command, number, clis, tmp_path / "state" / "runs")
    assert results.read_text() == ""


def test_a_killed_runner_leaves_no_cli(search, clis, tmp_path):
    """SIGKILL gives it no time to stop the CLI; the next run removes its folder."""
    search.allow()
    search.add("Ahorn")
    clis("claude", {"stubborn": True})
    code = "import sys; from chai.cli import main; sys.exit(main(['match']))"
    with subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.DEVNULL) as process:
        deadline = time.monotonic() + 30
        while not (clis.folder / "claude.pids").exists():
            assert time.monotonic() < deadline, "the CLI did not start"
            time.sleep(0.02)
        process.kill()
    gone(clis)
    assert (tmp_path / "state/runs/match").exists()


def test_the_sign_in_is_checked_only_for_a_waiting_job(search, clis, chai, polls, monkeypatch):
    """An idle runner starts no CLI every minute."""
    search.allow()
    clis("claude", claude(FITS))
    checks, check = [], harness.preflight
    monkeypatch.setattr(
        harness, "preflight", lambda name, **kwargs: (checks.append(name), check(name, **kwargs))[1]
    )
    polls.steps = [lambda: None, lambda: checks.append("job"), lambda: search.add("Ahorn")]
    chai("--watch")
    assert checks == ["job", "claude"]


@pytest.mark.parametrize(
    ("login", "line"),
    [
        ({"exit": 7}, "Claude Code exited with 7."),
        ({"stderr": "error: unknown option '--json'", "exit": 1}, "Update Claude Code and try"),
        ({"hang": True}, "Claude Code did not report its login in time."),
    ],
    ids=["failed", "update_required", "timeout"],
)
def test_what_is_known_before_a_job_is_taken_costs_none(
    search, clis, chai, posts, monkeypatch, login, line
):
    """Jobs handed out blindly would use up the daily limit."""
    search.allow()
    search.add("Ahorn")
    clis("claude", claude(FITS), login=login)
    execute = detection.execute
    monkeypatch.setattr(
        detection, "execute", lambda *args, **kwargs: execute(*args[:-1], 1, **kwargs)
    )
    code, out, _ = chai()
    assert (code, clis.runs("claude"), judged(posts)) == (1, [], ([], ["failed"]))
    assert out.startswith(line)
    assert "The last check with Claude Code failed." in out and "auth login" not in out
    assert search.ws.get_settings("matching_runtime")["data"]["started"] == []


@pytest.mark.parametrize("arrives", [True, False], ids=["stored", "never-arrived"])
def test_an_answer_that_may_not_be_stored_is_not_announced(
    search, clis, chai, polls, monkeypatch, arrives
):
    """The reply got lost and the job has a verdict since: nobody knows whose it is."""
    search.allow()
    job = search.add("Ahorn")
    clis("claude", claude(FITS))
    lose_first(monkeypatch, "/jobs/judge", Failure("gone", UNREACHABLE), arrives=arrives)
    item = {"job_id": job, "content_version": 1, **EARLIER}
    body = {"person_version": person_version(search.ws), "items": [item]}
    url = f"{search.url}/api/v1/jobs/judge"
    polls.steps = [lambda: httpx.post(url, headers=search.owner, json=body).raise_for_status()]
    _, out, _ = chai("--watch", "--notify")
    assert search.verdict(job)["verdict"] == "maybe"
    assert "Checked" not in out and announced(clis) == []


def test_a_job_handed_out_without_a_login_check_stops_the_runner(
    search, clis, chai, polls, posts, monkeypatch
):
    """It hands out a job without waiting for the sign-in, and each one counts."""
    search.allow()
    for name in ("Ahorn", "Birke"):
        search.add(name)
    clis("claude", claude(FITS))
    next_job = queue.next_job
    monkeypatch.setattr(
        queue,
        "next_job",
        lambda ws, ready: next_job(ws, ws.get_settings("matching")["data"]["allowed"]["id"]),
    )
    code, out, err = chai("--watch")
    assert (code, out, clis.runs("claude")) == (2, "", [])
    assert "Restart chai after an update" in err
    assert [path for path, _ in posts] == ["/matching/next"]


def test_a_restore_is_one_plain_line(search, chai, polls):
    """No error code, and once however long it takes."""
    search.allow()
    search.ws.maintenance = True
    polls.steps = [lambda: None]
    _, out, _ = chai("--watch")
    line = "Chai is being restored, so it checks no jobs now."
    assert out == f"{line} (chai match keeps trying every minute)\n"


def test_a_usage_limit_stops_calls_until_it_ends(search, clis, chai, clock, polls):
    """One call an hour finds out whether the limit is over, also after a restart."""
    search.allow()
    job = search.add("Ahorn")
    clis("claude", claude_error(429))
    polls.steps = [lambda: clock.advance(60)] * 3
    code, out, _ = chai("--watch")
    assert code == 130
    assert out.count("The usage limit of Claude Code is reached. Checking goes on at ") == 1
    assert len(clis.runs("claude")) == 1
    assert chai()[0] == 1
    assert len(clis.runs("claude")) == 1
    clis("claude", claude(FITS))
    clock.advance(3600)
    assert chai()[0] == 0
    assert search.verdict(job)["verdict"] == "fits"


def test_checking_goes_on_after_a_new_sign_in(search, clis, chai, polls):
    """--watch sees the sign-in by itself, without a model call before it."""
    search.allow()
    job = search.add("Ahorn")
    clis("claude", claude_error(401), login=SIGNED_OUT)
    polls.steps = [lambda: None, lambda: clis("claude", claude(FITS))]
    code, out, _ = chai("--watch")
    assert code == 130
    line = "Sign in with claude auth login (in another terminal). Checking then goes on."
    assert out.count(line) == 1
    assert len(clis.runs("claude")) == 1
    assert search.verdict(job)["verdict"] == "fits"


def test_a_sign_in_that_only_looks_valid_waits_like_a_failure(
    search, clis, chai, clock, polls, posts
):
    """After the second refusal in a row the service's five minutes apply."""
    search.allow()
    for name in ("Ahorn", "Birke", "Ulme"):
        search.add(name)
    clis("claude", claude_error(401))
    polls.steps = [lambda: clock.advance(60)] * 6
    code, out, _ = chai("--watch")
    assert code == 130
    assert judged(posts)[1] == ["pending_login", "ready", "failed", "failed"]
    assert len(clis.runs("claude")) == 3
    assert "Claude Code did not accept its sign-in. If this keeps happening, sign in again" in out


@pytest.mark.parametrize("cli", ["claude", "codex"])
def test_no_prompt_reaches_a_cli_without_a_subscription(search, clis, chai, posts, cli):
    """An API key in the sign-in folder would be paid per use."""
    search.allow(cli)
    search.add("Ahorn")
    login = {
        "claude": {"stdout": ['{"authMethod": "api_key"}']},
        "codex": {"stderr": "Logged in using an API key\n"},
    }[cli]
    clis(cli, ANSWER[cli](FITS), login=login)
    code, out, _ = chai()
    assert (code, clis.runs(cli), judged(posts)) == (1, [], ([], ["pending_login"]))
    assert f"uses an API key. Sign in with {detection.SIGN_IN[cli]}" in out


def forbidden_call_and_limit():
    """A run that has read the ad, and whose answer chai does not take."""
    call = {"type": "tool_use", "id": "toolu_9", "name": "Bash", "input": {}}
    limited = result(is_error=True, result="Synthetic", api_error_status=429)
    called = {"type": "assistant", "message": {"content": [call]}}
    return {"stdout": stream(called, limited), "exit": 1}


def test_a_limit_beside_a_forbidden_call_still_stops_the_calls(search, clis, chai, posts):
    """The refusal still costs a run, and no further job is sent."""
    search.allow()
    for name in ("Ahorn", "Birke"):
        search.add(name)
    clis("claude", forbidden_call_and_limit())
    code, out, _ = chai()
    answers, states = judged(posts)
    assert (code, len(answers), states) == (1, 0, ["pending_quota"])
    assert "tool_violation" in out
    assert len(clis.runs("claude")) == 1 and "The usage limit of Claude Code is reached." in out


@pytest.mark.parametrize("earlier", [EARLIER, None], ids=["an earlier opinion", "none"])
@pytest.mark.parametrize(
    "unusable",
    [
        claude({"verdict": "fits"}),
        claude(UNPROVEN),
        claude(FITS | {"points": None}),
    ],
    ids=["schema", "quote", "rows"],
)
def test_a_check_the_owner_asked_for_costs_no_earlier_opinion(
    search, clis, chai, clock, unusable, earlier
):
    """Checks are off, and an answer chai cannot use changes nothing about the job."""
    search.allow()
    job = search.add("Ahorn")
    if earlier:
        search.judge(job, earlier)
    before = search.verdict(job)
    search.change(enabled=False)
    clock.advance(1)
    search.ask(job)
    clis("claude", unusable)
    code, out, _ = chai()
    assert (code, len(clis.runs("claude"))) == (1, 1)
    asked = search.ws.get_settings("matching_runtime")["data"]["asked"]
    assert search.verdict(job) == before and asked[job]["failed"]
    assert "No opinion" in out and "Checked" not in out
    clis("claude", claude(FITS))
    clock.advance(1)
    search.ask(job)
    chai()
    assert search.verdict(job)["verdict"] == "fits"
    assert chai()[1].startswith("Automatic checking of new jobs is off.")
    assert len(clis.runs("claude")) == 2


def test_one_press_is_one_run_also_when_that_met_the_limit(search, clis, chai, clock, polls):
    """The AI read the ad, so it is not read again once the limit is over."""
    search.allow()
    job = search.add("Ahorn")
    search.judge(job, EARLIER)
    before = search.verdict(job)
    search.change(enabled=False)
    clock.advance(1)
    search.ask(job)
    clis("claude", forbidden_call_and_limit())
    polls.steps = [lambda: clock.advance(3601), lambda: clis("claude", claude(FITS))]
    chai("--watch")
    assert (len(clis.runs("claude")), search.verdict(job)) == (1, before)


def test_a_wish_waits_for_the_sign_in_and_the_limit(search, clis, chai, clock, polls):
    """Checks are off: the press is met once the program lets it, and nothing else leaves."""
    search.allow()
    job, other = search.add("Ahorn"), search.add("Birke")
    search.change(enabled=False)
    search.ask(job)
    clis("claude", claude_error(429), login=SIGNED_OUT)
    polls.steps = [
        lambda: None,
        lambda: clis("claude", claude_error(429)),
        lambda: clis("claude", claude(FITS)),
        lambda: clock.advance(3601),
    ]
    _, out, _ = chai("--watch")
    assert len(clis.runs("claude")) == 2
    assert search.verdict(job)["verdict"] == "fits" and search.verdict(other) is None
    assert "Sign in with claude auth login" in out and "The usage limit of" in out


def lose_first(monkeypatch, lost, failure, arrives=False):
    """Fail the first request to ``lost``, after it took effect if it ``arrives``; the paths."""
    post, sent = Client.post, []

    def drop_first(self, path, model, body=None):
        """Send a request, or lose it or its answer."""
        sent.append(path)
        if path == lost and sent.count(lost) == 1:
            if arrives:
                post(self, path, model, body)
            raise failure
        return post(self, path, model, body)

    monkeypatch.setattr(Client, "post", drop_first)
    return sent


@pytest.mark.parametrize(
    "failure",
    [
        Failure("chai is not reachable.", UNREACHABLE),
        Failure("A workspace restore is in progress.", code="restoring"),
    ],
    ids=["gone", "restoring"],
)
@pytest.mark.parametrize("lost", ["/jobs/judge", "/matching/report"])
def test_what_the_service_missed_is_sent_before_the_next_job(
    search, clis, chai, polls, monkeypatch, lost, failure
):
    """An outage costs no second run of a job and loses no usage limit."""
    search.allow()
    job = search.add("Ahorn")
    clis("claude", claude(FITS) if lost == "/jobs/judge" else claude_error(429))
    sent = lose_first(monkeypatch, lost, failure)
    polls.steps = [lambda: None] * 2
    assert chai("--watch")[0] == 130
    assert len(clis.runs("claude")) == 1
    assert sent[sent.index(lost) + 1] == lost
    if lost == "/jobs/judge":
        assert search.verdict(job)["verdict"] == "fits"
    else:
        reports = search.ws.get_settings("matching_runtime")["data"]["reports"]
        assert reports["claude"]["state"] == "pending_quota"


def test_a_report_the_running_chai_does_not_know_asks_for_a_restart(
    search, clis, chai, polls, monkeypatch
):
    """After an update the command is newer than the service, so it stops and says so."""
    search.allow()
    search.add("Ahorn")
    clis("claude", claude(FITS))
    lose_first(monkeypatch, "/matching/report", Failure("Extra inputs.", code="validation"))
    code, _, err = chai("--watch")
    assert code == USAGE and match.OUTDATED in err


def test_an_answer_sent_twice_keeps_the_newer_verdict(
    search, clis, chai, polls, agent_token, monkeypatch
):
    """Its first copy was stored but never confirmed, and the owner's agent judged since."""
    search.allow()
    job = search.add("Ahorn", NIGHTS)
    clis("claude", claude(NO_FIT))
    failure = Failure("chai is not reachable.", UNREACHABLE)
    sent = lose_first(monkeypatch, "/jobs/judge", failure, arrives=True)

    def judge_again():
        """Store another verdict as the owner's connected agent."""
        assert search.verdict(job)["verdict"] == "no_fit"
        item = {"job_id": job, "content_version": 1, **EARLIER}
        body = {"person_version": person_version(search.ws), "items": [item]}
        url = f"{search.url}/api/v1/jobs/judge"
        answer = httpx.post(url, headers=agent_token["headers"], json=body)
        assert answer.json()["succeeded"] == 1

    polls.steps = [judge_again]
    code, out, err = chai("--watch")
    assert (code, err, sent.count("/jobs/judge")) == (130, "", 2)
    assert search.verdict(job)["verdict"] == "maybe"
    assert "not_handed_out" not in out


def test_a_refusal_nobody_expected_is_shown_and_not_repeated(
    search, clis, chai, polls, posts, monkeypatch
):
    """A new rule of the service must not look like a job that changed."""
    search.allow()
    search.add("Ahorn")
    clis("claude", claude(FITS))

    def refuse_all(*_):
        """Refuse every verdict for a reason this command does not know."""
        raise DomainError(409, "new_rule", "A new rule.")

    monkeypatch.setattr(verdicts, "_check_job", refuse_all)
    polls.steps = [lambda: None]
    _, out, _ = chai("--watch")
    assert "A new rule. [new_rule] (chai match keeps trying every minute)" in out
    assert (len(judged(posts)[0]), judged(posts)[1]) == (1, ["ready"])


def test_a_job_handed_out_before_the_computer_slept_is_dropped(
    search, clis, chai, polls, monkeypatch
):
    """The limit or the permission may have ended meanwhile, and nothing claims a check."""
    search.allow()
    search.change(daily_limit=1)
    search.add("Ahorn")
    clis("claude", claude(FITS))
    build = match.build

    def sleep_through(task):
        """Close the laptop while the prompt is prepared."""
        polls.suspend(61)
        return build(task)

    monkeypatch.setattr(match, "build", sleep_through)
    code, out, _ = chai()
    assert (code, clis.runs("claude")) == (0, [])
    lines = out.splitlines()
    assert lines[1] == "The computer slept before a job was checked. Chai tries it later."
    assert lines[2].startswith("Your limit of job checks started in 24 hours is reached.")
    assert len(lines) == 3


@pytest.mark.parametrize("cli", ["claude", "codex"])
def test_account_checked_for_every_job_before_release(search, clis, chai, posts, polls, cli):
    """A changed login gets neither the second posting nor a model run."""
    search.allow(cli)
    other = "other@example.org"
    clis(cli, ANSWER[cli](FITS))
    search.add("Ahorn")
    jobs = []

    def switch_login():
        """Change the account while the same command waits for the next job."""
        clis(
            cli,
            ANSWER[cli](FITS),
            login={"stdout": [json.dumps({"authMethod": "claude.ai", "email": other})]}
            if cli == "claude"
            else SIGNED_IN[cli] | {"account": other},
        )
        jobs.append(search.add("Birke"))

    polls.steps = [switch_login]
    code, out, err = chai("--watch")
    [job] = jobs
    assert code == 130 and "does not show the sign-in you allowed" in out
    assert ACCOUNT not in str(posts) + out + err and other not in str(posts) + out + err
    assert len(clis.runs(cli)) == 1 and search.verdict(job) is None
    assert len(search.ws.get_settings("matching_runtime")["data"]["started"]) == 1
    assert judged(posts)[1][-1] == "account_changed"
    say_yes(search.ws, cli, other)
    search.change(enabled=True, provider=cli)
    assert chai()[0] == 0 and search.verdict(job)["verdict"] == "fits"


def test_my_cv_goes_to_the_account_that_codex_shows(app, search, clis, chai):
    """The whole way with what Codex prints: see the account, allow it, check a job."""
    career_entry(app.state.career, "Ward nurse", narrative="Rebuilt the night plan.")
    search.allow()
    job = search.add("Ahorn")
    clis("codex", codex(FITS))
    ai = httpx.get(search.url + "/api/v1/ai", headers=search.owner, timeout=20).json()["codex"]
    assert (ai["state"], ai["account"]) == ("signed_in", ACCOUNT)
    search.permit("codex")
    search.change(provider="codex", enabled=True)
    code, out, err = chai()
    assert code == 0 and search.verdict(job)["verdict"] == "fits"
    [run] = [run for run in clis.runs("codex") if run["prompt"]]
    assert "Rebuilt the night plan." in split(run["prompt"])[1]
    assert ACCOUNT not in out + err + run["prompt"]


def test_my_cv_goes_to_no_other_workspace_of_the_same_address(app, search, clis, chai, posts):
    """The address alone does not tell a private plan from the workspace of an employer."""
    career_entry(app.state.career, "Ward nurse", narrative="Rebuilt the night plan.")
    search.allow("codex")
    clis("codex", codex(FITS), login=SIGNED_IN["codex"] | {"workspace": "private-1"})
    assert "private-1" not in search.permit("codex").text
    first = search.add("Ahorn")
    assert chai()[0] == 0 and search.verdict(first)["verdict"] == "fits"
    clis("codex", codex(FITS), login=SIGNED_IN["codex"] | {"workspace": "work-2"})
    second = search.add("Birke")
    prompts = len(clis.runs("codex"))
    assert "does not show the sign-in you allowed" in chai()[1]
    assert search.verdict(second) is None and not any(
        run["prompt"] for run in clis.runs("codex")[prompts:]
    )
    assert "work-2" not in search.permit("codex").text
    assert chai()[0] == 0 and search.verdict(second)["verdict"] == "fits"
    assert "private-1" not in str(posts) and "work-2" not in str(posts)
    saved = str(search.ws.db.all("SELECT data FROM settings"))
    assert "private-1" not in saved and "work-2" not in saved


@pytest.mark.parametrize("cli", ["claude", "codex"])
def test_a_login_without_an_account_gets_no_job(search, clis, chai, posts, cli):
    """A permission for one account covers no login that names none, and none is asked twice."""
    search.allow(cli)
    unseen = {"claude": {"stdout": ['{"authMethod": "claude.ai"}']}, "codex": UNSEEN}[cli]
    clis(cli, ANSWER[cli](FITS), login=unseen)
    job = search.add("Ahorn")
    assert "does not show the sign-in you allowed" in chai()[1]
    assert clis.runs(cli) == [] and search.verdict(job) is None
    assert judged(posts) == ([], ["account_changed"])


def test_an_account_that_codex_does_not_tell_this_time_is_asked_for_later(
    search, clis, chai, posts
):
    """It took no job, and the permission still holds."""
    search.allow("codex")
    clis("codex", codex(FITS), login=UNSEEN | {"silent": True})
    job = search.add("Ahorn")
    chai()
    assert clis.runs("codex") == [] and search.verdict(job) is None
    assert judged(posts) == ([], ["failed"])
    clis("codex", codex(FITS))
    search.ask(job)
    assert chai()[0] == 0 and search.verdict(job)["verdict"] == "fits"


def test_a_permission_withdrawn_during_the_sign_in_check_hands_out_no_job(
    search, clis, chai, posts, monkeypatch
):
    """The slow part comes before the service decides, not after."""
    search.allow()
    search.add("Ahorn")
    clis("claude", claude(FITS))
    preflight = harness.preflight

    def withdraw(name, **kwargs):
        """Withdraw the permission while the CLI reports its sign-in."""
        if name == "claude":
            search.permit("claude", allowed=False)
        return preflight(name, **kwargs)

    permission = search.ws.get_settings("matching")["data"]["allowed"]["id"]
    monkeypatch.setattr(harness, "preflight", withdraw)
    code, _, _ = chai()
    asked = [("/matching/next", {"ready": ready}) for ready in (None, permission)]
    assert (code, clis.runs("claude"), posts) == (1, [], asked)


@pytest.mark.parametrize("change", ["switch", "account", "pause", "off", "withdraw"])
def test_a_job_whose_reply_came_late_is_not_read(search, clis, chai, monkeypatch, change):
    """The owner chose another CLI or stopped the checks before the runner had the job. Only the
    CLI chosen since reads it."""
    search.allow()
    job = search.add("Ahorn")
    clis("claude", claude(FITS))
    clis("codex", codex(FITS))
    next_job, held = queue.next_job, []

    def late(workspace, ready):
        """Hold back the reply that hands out the job until the owner's change is done."""
        answer = next_job(workspace, ready)
        if "job" in answer:
            held.append(answer["job"]["id"])
            if len(held) > 1:
                return answer
            if change == "switch":
                search.switch("codex")
            elif change == "account":
                say_yes(search.ws, "claude", "other@example.org")
                search.change(provider="claude", enabled=True)
            elif change == "pause":
                workspace.discovery.set_automation(True)
            elif change == "off":
                search.change(enabled=False)
            else:
                search.permit("claude", allowed=False)
        return answer

    monkeypatch.setattr(queue, "next_job", late)
    assert "different versions" not in "".join(map(str, chai()))
    switched = change == "switch"
    assert held == [job] * (1 + switched) and bool(search.verdict(job)) == switched
    assert (len(clis.runs("claude")), len(clis.runs("codex"))) == (0, switched)


def test_a_job_whose_reply_came_late_goes_only_with_what_is_true_now(
    search, clis, chai, monkeypatch
):
    """The owner took a line back before the program had it."""
    search.allow()
    search.add("Ahorn")
    clis("claude", claude(FITS))
    next_job, held = queue.next_job, []

    def late(workspace, ready):
        """Hold back the first job until the owner's change is done."""
        answer = next_job(workspace, ready)
        if "job" in answer:
            if not held:
                items = [{"text": "Weekend shifts"}]
                workspace.preferences.update_preferences(
                    "ruled_out", {"expected_version": 1, "items": items}
                )
            held.append(answer["ruled_out"])
        return answer

    monkeypatch.setattr(queue, "next_job", late)
    assert chai()[0] == 0
    [run] = clis.runs("claude")
    assert held == [[LINE], ["Weekend shifts"]]
    assert "Weekend shifts" in run["prompt"] and LINE not in run["prompt"]
    assert len(search.ws.get_settings("matching_runtime")["data"]["started"]) == 1


def test_a_cli_the_owner_just_chose_is_checked_before_its_first_run(
    search, clis, chai, polls, posts
):
    """No job is handed out for the CLI chosen before."""
    search.allow()
    clis("claude", claude(FITS))
    clis("codex", codex(FITS))
    jobs = []

    def switch():
        """Choose and allow Codex, then find a job."""
        search.switch("codex")
        jobs.append(search.add("Ahorn"))

    polls.steps = [switch]
    _, out, _ = chai("--watch")
    assert judged(posts)[1] == ["ready"]
    assert (clis.runs("claude"), len(clis.runs("codex"))) == ([], 1)
    assert search.verdict(jobs[0])["verdict"] == "fits" and "needs a sign-in" not in out
    assert len(search.ws.get_settings("matching_runtime")["data"]["started"]) == 1


def test_nohup_keeps_a_closed_terminal_ignored(search, chai, monkeypatch):
    """The command takes over SIGHUP only when nobody asked to ignore it."""
    search.allow()
    seen = []
    work = match.Runner.work

    def look(self):
        """Note the handler while the command works."""
        seen.append(signal.getsignal(signal.SIGHUP))
        return work(self)

    monkeypatch.setattr(match.Runner, "work", look)
    previous = signal.signal(signal.SIGHUP, signal.SIG_IGN)
    try:
        chai()
        assert signal.getsignal(signal.SIGHUP) == signal.SIG_IGN
        signal.signal(signal.SIGHUP, signal.SIG_DFL)
        chai()
        assert signal.getsignal(signal.SIGHUP) == signal.SIG_DFL
    finally:
        signal.signal(signal.SIGHUP, previous)
    assert seen == [signal.SIG_IGN, signal.default_int_handler]


def test_after_a_sign_in_the_next_start_checks_at_once(search, clis, chai):
    """The service still waits for the sign-in that the person has done meanwhile."""
    search.allow()
    job = search.add("Ahorn")
    clis("claude", claude_error(401))
    assert chai()[0] == 1
    clis("claude", claude(FITS))
    assert chai()[0] == 0
    assert search.verdict(job)["verdict"] == "fits"


def test_the_daily_limit_ends_the_run(search, clis, chai):
    """A reached limit is no error, and the rest waits for its time."""
    search.allow()
    search.change(daily_limit=2)
    for name in ("Ahorn", "Birke", "Ulme"):
        search.add(name)
    clis("claude", claude(FITS))
    code, out, _ = chai()
    assert code == 0
    assert "Checked 2 jobs: 2 fit, 0 maybe, 0 not relevant.\n" in out
    assert (
        "Your limit of job checks started in 24 hours is reached. Run this command again after "
        in out
    )


def matching_view(search):
    """Read the real service as the owner."""
    return (
        httpx.get(search.url + "/api/v1/matching", headers=search.owner, timeout=10)
        .raise_for_status()
        .json()
    )


def go_on(search, kind=None):
    """Send the same versioned answer as the dashboard."""
    view = matching_view(search)
    path = "/api/v1/matching"
    if kind is None:
        method, path = "POST", path + "/daily-more"
        body = {"expected_version": view["daily_more"]}
    else:
        limit = view["plan"][kind]
        method = "PATCH"
        body = {
            "limit": {
                "program": "claude",
                "limit": kind,
                "until": limit["until"],
                "step": limit["step"],
                "expected_version": limit["version"],
                "answer": "go_on",
            }
        }
    return (
        httpx.request(method, search.url + path, headers=search.owner, json=body, timeout=10)
        .raise_for_status()
        .json()
    )


@pytest.fixture
def plan_reading(search, clock, monkeypatch):
    """Change what the test program reports, then let the real service read it."""
    monkeypatch.setattr(plan, "now", clock.stamp)
    sizes = {"short": 300, "long": 10080}
    ends = {}
    observed = {}

    def asked(program, _login, _folder, _deadline, stamp):
        """Return the test account's current limits."""
        return settings.Plan(
            state="known",
            read_at=stamp,
            windows=[
                settings.Window(minutes=sizes[kind], used_percent=used, resets_at=ends[kind])
                for kind, used in observed.items()
            ],
        )

    def read(**used):
        """Refresh both readings and advance the reset if its window ended."""
        clock.advance(901)
        for kind, size in sizes.items():
            if kind not in ends or ends[kind] <= clock.moment:
                ends[kind] = clock.moment + timedelta(minutes=size)
        observed.clear()
        observed.update(used)
        address = search.url + "/api/v1/ai/plan"
        result = httpx.get(address, params={"program": "claude"}, headers=search.owner, timeout=10)
        assert result.raise_for_status().json()["state"] == "known"

    monkeypatch.setattr(plan, "_ask", asked)
    return read


def test_the_watching_worker_obeys_daily_blocks_and_edits(search, clis, chai, clock, polls):
    """The real watch loop checks only the allowed number before each stop."""
    search.allow()
    search.change(daily_limit=3)
    for index in range(12):
        search.add(f"Daily {index}")
    clis("claude", claude(FITS))

    def stop():
        """Turn off once the first three have started."""
        assert len(clis.runs("claude")) == 3
        assert matching_view(search)["state"] == "daily_limit"
        search.change(enabled=False)

    def back_on():
        """The runner has started nothing while off."""
        assert len(clis.runs("claude")) == 3
        search.change(provider="claude", enabled=True)

    def more():
        """The earlier stop still holds. Allow one further block."""
        assert len(clis.runs("claude")) == 3
        clock.advance(1)
        go_on(search)

    def another_day():
        """A watch poll crosses the actual 24-hour boundary without an owner's action."""
        assert len(clis.runs("claude")) == 6
        assert matching_view(search)["state"] == "daily_limit"
        clock.advance(86401)

    def raise_limit():
        """After the day changed, another three started. An edit gives one more."""
        assert len(clis.runs("claude")) == 9
        search.change(daily_limit=4)

    def manual():
        """The new stop still allows one ad the owner explicitly asked to check."""
        assert len(clis.runs("claude")) == 10
        jobs = search.ws.list_jobs()["items"]
        job = next(item["id"] for item in jobs if not search.verdict(item["id"]))
        search.ask(job)

    polls.steps = [stop, back_on, more, another_day, raise_limit, manual]
    assert chai("--watch")[0] == 130
    assert len(clis.runs("claude")) == 11


@pytest.mark.parametrize(("kind", "first", "last"), [("short", 30, 85), ("long", 60, 95)])
def test_the_watching_worker_holds_at_both_plan_stops(
    search, clis, chai, clock, polls, plan_reading, kind, first, last
):
    """Each hold stops real starts and a new window brings the first stop back."""
    search.allow()
    clis("claude", claude(FITS))
    plan_reading(**{kind: 20})
    search.add("Before the first stop")

    def reading_at_first():
        """Make the next ad wait at the first stop."""
        assert len(clis.runs("claude")) == 1
        plan_reading(**{kind: first})
        search.add("First waiting ad")

    def first_manual():
        """The first plan stop does not hold a job the owner asks for."""
        assert len(clis.runs("claude")) == 1
        assert matching_view(search)["plan"][kind]["step"] == first
        search.ask(search.add("First manual ad"))

    def first_answer():
        """The manual ad alone ran under the hold."""
        assert len(clis.runs("claude")) == 2
        go_on(search, kind)

    def reading_at_last():
        """The first waiting ad ran, then the plan reached its final stop."""
        assert len(clis.runs("claude")) == 3
        plan_reading(**{kind: last})
        search.add("Last waiting ad")

    def wait_hours():
        """Give no answer and let hours go by before the next poll."""
        assert len(clis.runs("claude")) == 3
        view = matching_view(search)
        assert view["state"] == "quota_reserved" and view["plan"][kind]["step"] == 85
        clock.advance(7200)

    def last_manual():
        """The final stop persists and a manual job can still run."""
        assert len(clis.runs("claude")) == 3
        assert matching_view(search)["state"] == "quota_reserved"
        search.ask(search.add("Last manual ad"))

    def last_answer():
        """Only that manual job ran under the final hold."""
        assert len(clis.runs("claude")) == 4
        go_on(search, kind)

    def next_window():
        """The final answer has released the queue until the next reset."""
        assert len(clis.runs("claude")) == 5
        reset = datetime.fromisoformat(matching_view(search)["plan"][kind]["until"])
        clock.advance((reset - clock.moment).total_seconds() + 1)
        plan_reading(**{kind: first})
        search.add("New window ad")

    polls.steps = [
        reading_at_first,
        first_manual,
        first_answer,
        reading_at_last,
        wait_hours,
        last_manual,
        last_answer,
        next_window,
    ]
    assert chai("--watch")[0] == 130
    assert len(clis.runs("claude")) == 5
    assert matching_view(search)["plan"][kind]["step"] == first


def test_the_watching_worker_needs_both_plan_answers(search, clis, chai, polls, plan_reading):
    """One allowance does not lift the other window or a later harness refusal."""
    search.allow()
    clis("claude", claude(FITS))
    plan_reading(short=30, long=60)
    search.add("Both waiting")

    def manual_when_both_hold():
        """Both reserves leave the owner's explicit request first."""
        assert not clis.runs("claude")
        search.ask(search.add("Manual behind both reserves"))

    def answer_week():
        """Allow the week while the five hours still hold."""
        assert len(clis.runs("claude")) == 1
        assert matching_view(search)["plan"]["held_by"] == "long"
        go_on(search, "long")

    def answer_hours():
        """No automatic ad ran under the remaining hold."""
        assert len(clis.runs("claude")) == 1
        assert matching_view(search)["plan"]["held_by"] == "short"
        go_on(search, "short")

    def provider_refuses():
        """Even a job asked for by hand can meet a provider refusal."""
        assert len(clis.runs("claude")) == 2
        clis("claude", claude_error(429))
        search.ask(search.add("Provider refusal"))

    def ask_again():
        """While the program refuses, another manual request cannot start."""
        assert len(clis.runs("claude")) == 3
        assert matching_view(search)["state"] == "pending_quota"
        with pytest.raises(httpx.HTTPStatusError) as refused:
            search.ask(search.add("Manual behind refusal"))
        assert refused.value.response.status_code == 409

    polls.steps = [manual_when_both_hold, answer_week, answer_hours, provider_refuses, ask_again]
    assert chai("--watch")[0] == 130
    assert len(clis.runs("claude")) == 3


def test_a_share_that_is_used_up_ends_the_run_after_the_job_that_is_out(
    search, clis, chai, monkeypatch
):
    """The job was handed out and counted before the limit, so it is still read."""
    search.allow()
    jobs = [search.add(name) for name in ("Ahorn", "Birke")]
    clis("claude", claude(FITS))
    next_job = queue.next_job

    def fills(workspace, *asked):
        """Reach the limit between a handout and its confirmation."""
        answer = next_job(workspace, *asked)
        if "job" in answer:
            fill_plan(workspace)
        return answer

    monkeypatch.setattr(queue, "next_job", fills)
    code, out, _ = chai()
    assert code == 0 and len(clis.runs("claude")) == 1
    assert sum(search.verdict(job) is not None for job in jobs) == 1
    assert "Chai leaves the rest of your Claude Code plan to you. Run this command again " in out


def test_a_long_run_shows_that_it_works(search, clis, chai):
    """Every ten jobs the counts so far appear."""
    search.allow()
    for number in range(11):
        search.add(f"Nummer{number}", NIGHTS)
    clis("claude", claude(NO_FIT))
    _, out, _ = chai()
    assert [line for line in out.splitlines() if line.startswith("Checked")] == [
        "Checked 10 jobs: 0 fit, 0 maybe, 10 not relevant.",
        "Checked 11 jobs: 0 fit, 0 maybe, 11 not relevant.",
    ]


def test_each_batch_is_counted_on_its_own(search, clis, chai, polls):
    """--watch says when new jobs were checked and repeats no unchanged reason."""
    search.allow()
    clis("claude", claude(FITS))
    polls.steps = [
        lambda: search.add("Ahorn"),
        lambda: None,
        lambda: search.add("Birke"),
    ]
    code, out, _ = chai("--watch")
    assert code == 130
    assert out.splitlines() == [
        "No jobs are waiting for an automatic check. Chai looks for more every minute.",
        "Checked 1 job: 1 fit, 0 maybe, 0 not relevant.",
        "Checked 1 job: 1 fit, 0 maybe, 0 not relevant.",
    ]


def test_a_service_that_is_gone_is_said_once_and_tried_again(
    search, clis, chai, polls, monkeypatch
):
    """--watch outlives a restart of chai; one run ends with status 3."""
    search.allow()
    clis("claude", claude(FITS))
    gone = f"http://127.0.0.1:{closed_port()}"
    client = []
    start = Client.__init__

    def remember(self, *args):
        """Keep the client, whose address stands in for a stopped service."""
        start(self, *args)
        client.append(self)

    def move(url):
        """Stop or start the service."""
        client[-1].url = url

    monkeypatch.setattr(Client, "__init__", remember)
    polls.steps = [
        lambda: move(gone),
        lambda: None,
        lambda: (search.add("Ahorn"), move(search.url)),
    ]
    code, out, _ = chai("--watch")
    assert code == 130
    lines = out.splitlines()
    assert len(lines) == 4
    assert lines[1].startswith(f"Chai is not reachable at {gone} ")
    assert lines[1].endswith(
        " Start it with: uv run chai dashboard (chai match keeps trying every minute)"
    )
    assert lines[2:] == ["Checked 1 job: 1 fit, 0 maybe, 0 not relevant.", lines[0]]
    monkeypatch.setenv("CHAI_URL", gone)
    code, _, err = chai()
    assert code == 3 and err.endswith(" Start it with: uv run chai dashboard\n")


def refuse(search, monkeypatch, token, how):
    """Make the command's token unusable and return what the message must say."""
    if how == "missing":
        monkeypatch.delenv("CHAI_TOKEN")
        return "The token in CHAI_TOKEN is missing or damaged."
    if how == "expired":
        search.ws.db.execute("UPDATE api_tokens SET expires_at='2020-01-01T00:00:00+00:00'")
        return "The token in CHAI_TOKEN has expired."
    if how == "ended":
        search.ws.db.execute("UPDATE api_tokens SET generation=generation-1")
        return "The token in CHAI_TOKEN ended when chai was restored."
    if how == "revoked":
        search.ws.db.execute("DELETE FROM api_tokens")
        return "The token in CHAI_TOKEN was refused."
    monkeypatch.setenv("CHAI_TOKEN", token(**how)["token"])
    return "The token in CHAI_TOKEN is not for checking jobs."


@pytest.mark.parametrize("watch", [(), ("--watch",)])
@pytest.mark.parametrize(
    "how", ["missing", "expired", "ended", "revoked", {"scope": "interactive"}, {"kind": "owner"}]
)
def test_an_unusable_token_ends_the_command(search, chai, polls, monkeypatch, token, how, watch):
    """No polling helps: the message names where a new token comes from."""
    search.allow()
    reason = refuse(search, monkeypatch, token, how)
    code, out, err = chai(*watch)
    assert (code, out) == (4, "")
    assert err == f"chai: {reason} Make a new start command in Settings › AI.\n"


def test_a_second_runner_is_refused(search, chai, tmp_path):
    """Two runners would work with six agents."""
    search.allow()
    lock = tmp_path / "state" / "match.lock"
    lock.parent.mkdir(parents=True)
    with lock.open("a") as other:
        fcntl.flock(other, fcntl.LOCK_EX)
        refused = "chai: Chai or another chai match already checks jobs on this computer.\n"
        assert chai() == (5, "", refused)
    assert chai()[0] == 0


@pytest.mark.parametrize("linked", [False, True])
def test_a_restart_replaces_only_the_interrupted_run(search, clis, chai, tmp_path, linked):
    """Leave other runs and link targets alone when recovering under the match lock."""
    search.allow()
    job = search.add("Ahorn")
    clis("claude", claude(FITS))
    runs = tmp_path / "state/runs"
    other = runs / "other"
    other.mkdir(parents=True)
    (other / "keep").touch()
    stale = runs / "match"
    if linked:
        stale.symlink_to(other)
    else:
        stale.mkdir()
        (stale / "leftover").touch()
        (stale / "link").symlink_to(other)

    assert chai()[0] == 0
    assert search.verdict(job)["verdict"] == "fits"
    assert list(runs.iterdir()) == [other] and (other / "keep").exists()
    assert len(search.ws.get_settings("matching_runtime")["data"]["started"]) == 1


def test_a_link_in_place_of_runs_never_redirects_cleanup(clis, tmp_path):
    """A match directory outside the state folder does not belong to this runner."""
    target = tmp_path / "other/match"
    target.mkdir(parents=True)
    (target / "keep").touch()
    with match.only_runner():
        (tmp_path / "state/runs").symlink_to(target.parent)
        with pytest.raises(OSError), match.run_folder():
            pytest.fail("the runner used a linked parent")
    assert (target / "keep").exists()


def test_a_state_folder_inside_git_is_refused(search, chai, tmp_path, monkeypatch):
    """Check the location before any job is taken."""
    (tmp_path / "tree" / ".git").mkdir(parents=True)
    monkeypatch.setenv("CHAI_HOME", str(tmp_path / "tree"))
    code, _, err = chai()
    assert code == 2 and "is inside a Git work tree" in err


def test_a_git_folder_beside_the_temporary_files_stops_no_run(
    search, clis, chai, tmp_path, monkeypatch
):
    """Another program's /tmp/.git must not fail a run: its folder lies under CHAI_HOME."""
    search.allow()
    job = search.add("Ahorn")
    clis("claude", claude(FITS))
    (tmp_path / "tree" / ".git").mkdir(parents=True)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "tree"))
    assert chai()[0] == 0
    assert search.verdict(job)["verdict"] == "fits"


def announced(clis):
    """The text of every notification."""
    return [" ".join(shown["argv"]) for shown in clis.runs("notify-send")]


def test_a_notification_does_not_wait_for_a_stopped_service(search, clis, chai, polls, monkeypatch):
    """The job is stored, then chai goes away before the queue is empty; no token leaves."""
    search.allow()
    search.add("Ahorn")
    clis("claude", claude(FITS))
    monkeypatch.setenv("XDG_RUNTIME_DIR", "/run/user/synthetic")
    post, asked = Client.post, []

    def stop_after_one(self, path, model, body=None):
        """Hand out one job, then answer no more."""
        asked.append(path)
        if asked.count("/matching/next") > 3:
            raise Failure("chai is not reachable.", UNREACHABLE)
        return post(self, path, model, body)

    monkeypatch.setattr(Client, "post", stop_after_one)
    chai("--watch", "--notify")
    [shown] = clis.runs("notify-send")
    assert shown["argv"] == ["Chai: 1 new job fit your search when checked"]
    assert shown["env"].keys() <= {
        "PATH", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS", "DISPLAY", "LC_CTYPE",
    }  # fmt: skip
    assert shown["env"]["XDG_RUNTIME_DIR"] == "/run/user/synthetic"


def test_a_notification_counts_the_new_jobs_that_fit(search, clis, chai, polls):
    """One per finished batch, without a word of a job; a recheck announces nothing."""
    search.allow()
    known = search.add("Ulme")
    clis("claude", claude(FITS), Birke=claude(MAYBE))
    chai()
    search.ws.db.execute("UPDATE jobs SET content_version=2 WHERE id=?", (known,))
    polls.steps = [
        lambda: (search.add("Ahorn"), search.add("Birke")),
        lambda: (search.add("Eiche"), search.add("Linde")),
        lambda: None,
    ]
    chai("--watch", "--notify")
    assert announced(clis) == [
        "Chai: 1 new job fit your search when checked",
        "Chai: 2 new jobs fit your search when checked",
    ]


def test_a_notification_does_not_wait_for_a_long_backlog(search, clis, chai, polls, monkeypatch):
    """After ten minutes the jobs found so far are announced while checking goes on."""
    monkeypatch.setattr(match, "CHECK_FOLDERS", ("match",))
    search.allow()
    for name in ("Ahorn", "Birke", "Ulme", "Eiche"):
        search.add(name)
    clis("claude", claude(FITS))
    run = harness.run

    def slow(*args, **options):
        """A run that takes four minutes."""
        polls.later(240)
        return run(*args, **options)

    monkeypatch.setattr(harness, "run", slow)
    chai("--watch", "--notify")
    assert announced(clis) == ["Chai: 4 new jobs fit your search when checked"]
    for name in ("Linde", "Tanne", "Erle", "Weide", "Esche"):
        search.add(name)
    chai("--watch", "--notify")
    assert announced(clis)[1:] == [
        "Chai: 4 new jobs fit your search when checked",
        "Chai: 1 new job fit your search when checked",
    ]


def test_a_notification_leaves_out_what_no_longer_fits(
    search, clis, chai, clock, polls, monkeypatch
):
    """A job that is checked again before it is announced counts with its new answer."""
    search.allow()
    search.add("Birke")
    changed = search.add("Ahorn")
    clis("claude", claude(FITS))
    run, runs = harness.run, []

    def run_and_change(*args, **options):
        """Change the ad of the first job while the second one is read."""
        runs.append(args)
        clock.advance(1)
        if len(runs) == 2:
            search.ws.db.execute("UPDATE jobs SET content_version=2 WHERE id=?", (changed,))
            clis("claude", claude(FITS), Ahorn=claude(MAYBE))
        return run(*args, **options)

    monkeypatch.setattr(harness, "run", run_and_change)
    chai("--watch", "--notify")
    assert len(runs) == 3 and search.verdict(changed)["verdict"] == "maybe"
    assert announced(clis) == ["Chai: 1 new job fit your search when checked"]


@pytest.mark.parametrize("problem", ["missing", "hanging", "broken"])
def test_checking_goes_on_without_a_notification(search, clis, chai, polls, monkeypatch, problem):
    """What the desktop cannot show is said once."""
    search.allow()
    clis("claude", claude(FITS))
    line = "The desktop did not show a notification. Checking goes on."
    if problem == "missing":
        (clis.folder / "notify-send").unlink()
        line = "notify-send is not installed, so chai shows no notifications."
    elif problem == "broken":
        (clis.folder / "notify-send").write_text("not a program")
    else:
        (clis.folder / "notify-send.hang").touch()
        run = subprocess.run

        def impatient(*args, timeout, **options):
            """Wait a moment instead of five seconds."""
            assert timeout == 5
            return run(*args, timeout=0.2, **options)

        monkeypatch.setattr(subprocess, "run", impatient)
    jobs = []
    polls.steps = [
        lambda: jobs.append(search.add("Ahorn")),
        lambda: jobs.append(search.add("Ulme")),
    ]
    code, out, _ = chai("--watch", "--notify")
    assert code == 130 and out.count(line) == 1
    assert [search.verdict(job)["verdict"] for job in jobs] == ["fits", "fits"]


def test_notify_needs_watch(chai):
    """One run ends with its counts in the terminal."""
    assert chai("--notify") == (2, "", "chai: --notify works only together with --watch.\n")


@pytest.mark.parametrize(
    ("wait", "code", "line"),
    [
        ("off", 1, "Automatic checking of new jobs is off. Turn it on in Settings › AI."),
        ("not_allowed", 1, "Turn on Check new jobs in Settings › AI."),
        ("search_not_described", 1, "First write a sentence on What I look for."),
        ("automation_paused", 1, "Chai is paused, so it checks no jobs. Let it go on under Where jobs come from."),
        ("recovery_required", 1,
         "Chai waits for you to press Go on with this data in Settings › Your data."),
        ("providers_closed", 1, "This chai is a demo, so it checks no jobs."),
    ],
)  # fmt: skip
def test_what_the_owner_must_change_is_one_line(search, clis, chai, monkeypatch, wait, code, line):
    """No CLI starts, and the line names the place to change it."""
    search.allow("codex")
    search.add("Ahorn")
    ws = search.ws
    if wait == "off":
        search.change(enabled=False)
    elif wait == "not_allowed":
        ws.set_settings("matching", {"enabled": True})
    elif wait == "search_not_described":
        ws.db.execute("UPDATE preference_sections SET items='[]'")
    elif wait == "automation_paused":
        ws.discovery.set_automation(True)
    elif wait == "recovery_required":
        ws.set_settings("recovery", {"cause": "unclean_stop"})
    else:
        ws.discovery.providers.closed = True
    assert chai() == (code, line + "\n", "")
    assert clis.runs("codex") == []


def test_the_answer_states_its_ground_before_the_verdict():
    """A model writes the keys in this order, so a verdict that comes first is a guess."""
    schema = json.loads(match.SCHEMA.read_text())
    assert list(schema["properties"]) == schema["required"] == list(match.ANSWER_FIELDS)
    assert schema["required"][0] == "points" and schema["required"][-2:] == ["verdict", "reason"]
    assert schema["properties"]["points"]["items"]["required"] == [
        "asks",
        "quote",
        "meets",
        "how",
        "facts",
    ]


def test_the_measurement_calls_nothing_without_yes_and_nothing_twice(
    clis, tmp_path, capsys, monkeypatch
):
    """It says how many calls it makes, writes rows the scorer reads and resumes a file."""
    monkeypatch.setenv("CHAI_URL", "")
    monkeypatch.setenv("CHAI_TOKEN", "")
    results = tmp_path / "results.jsonl"
    clis("claude", claude(MAYBE))
    measure = [str(results), "--cli", "claude"]
    measure_judging.main(measure)
    assert "Nothing was called." in capsys.readouterr().out
    assert clis.runs("claude") == [] and not results.exists()
    measure_judging.main([*measure, "--limit", "2", "--yes"])
    assert "2 calls to claude, model sonnet, medium effort." in capsys.readouterr().out
    measure_judging.main([*measure, "--limit", "3", "--runs", "2", "--yes"])
    assert "4 calls to claude" in capsys.readouterr().out
    rows = [json.loads(line) for line in results.read_text().splitlines()]
    assert len(rows) == len(clis.runs("claude")) == 6
    assert {row["accepted_first_try"] for row in rows} == {True}
    assert {row["refusal"] for row in rows} == {None}
    assert {(row["input_tokens"], row["output_tokens"]) for row in rows} == {(1000, 60)}
    with pytest.raises(ValueError, match="run 1 missing"):
        score(results)
    for other in (["--cli", "codex"], ["--cli", "claude", "--model", "haiku"]):
        with pytest.raises(SystemExit):
            measure_judging.main([str(results), *other, "--yes"])
        assert "holds another CLI or model" in capsys.readouterr().err
    assert clis.runs("codex") == [] and len(clis.runs("claude")) == 6


@pytest.fixture
def measure(tmp_path, monkeypatch):
    """Measure one job with Claude Code; the rows written, whatever ended the program."""
    monkeypatch.setenv("CHAI_URL", "")
    monkeypatch.setenv("CHAI_TOKEN", "")
    results = tmp_path / "results.jsonl"

    def run(*options):
        """Return the rows and the message the program ended with."""
        ended = None
        try:
            measure_judging.main([str(results), "--cli", "claude", *options])
        except (SystemExit, Failure) as error:
            ended = str(error)
        lines = results.read_text().splitlines() if results.exists() else []
        return [json.loads(line) for line in lines], ended

    return run


@pytest.mark.parametrize(
    "options", [("--y",), ("--limit", "-1", "--yes"), ("--limit", "0", "--yes"), ("--runs", "0")]
)
def test_the_measurement_refuses_options_it_could_misread(measure, clis, options):
    """A shortened --yes or a negative number must not start calls."""
    clis("claude", claude(FITS))
    assert measure(*options) == ([], "2")
    assert clis.runs("claude") == []


def test_the_measurement_stops_at_the_first_failed_run(measure, clis, capsys):
    """No row, no second call and nothing the CLI printed; the next start tries it again."""
    clis("claude", {"stderr": "Synthetic secret", "exit": 7})
    assert measure("--limit", "3", "--yes") == ([], "Stopped: failed, exit code 7.")
    printed = capsys.readouterr()
    assert "Synthetic secret" not in printed.out + printed.err
    assert len(clis.runs("claude")) == 1
    clis("claude", claude(FITS), login={"stdout": ['{"authMethod": "api_key"}']})
    assert measure("--limit", "3", "--yes")[1].startswith("Claude Code uses an API key.")
    assert len(clis.runs("claude")) == 1


def test_the_measurement_takes_chosen_jobs_and_keeps_their_answers(measure, clis, tmp_path, capsys):
    """Only the named postings cost a call, and the answers go to a file of their own."""
    answer = MAYBE
    clis("claude", claude(answer))
    answers = tmp_path / "answers.jsonl"
    chosen = ["layout/layout-3", "ward/ward-1"]
    rows, _ = measure("--only", *chosen, "--answers", str(answers), "--yes")
    assert [row["posting"] for row in rows] == chosen
    kept = [json.loads(line) for line in answers.read_text().splitlines()]
    assert kept == [{"run": 1, "posting": key, "answer": answer} for key in chosen]
    assert measure("--only", "ward/ward-9", "--yes") == (rows, "2")
    assert "unknown postings: ward/ward-9" in capsys.readouterr().err
    assert len(clis.runs("claude")) == 2


def test_the_measurement_passes_stored_languages_and_the_owners_words(measure, clis):
    """Only the person's lines and ad reach the CLI, including any language conflict."""
    line = "Languages: English"
    required = "Fluent German is required."
    plus = "German is a plus."
    license_required = "A driver's license is required."
    clis(
        "claude",
        claude(answered("no_fit", (required, "no"))),
        **{
            "My German is basic.": claude(MAYBE),
            plus: claude(FITS),
            license_required: claude(FITS),
        },
    )
    expected = {
        "bindery/bindery-1": "maybe",
        "printing/printing-1": "no_fit",
        "printing/printing-2": "fits",
        "printing/printing-3": "fits",
    }
    rows, ended = measure("--only", *expected, "--yes")
    assert ended is None
    assert {row["posting"]: row["verdict"] for row in rows} == expected
    assert all(row["accepted_first_try"] for row in rows)
    for run in clis.runs("claude"):
        assert f" {line}\n" in split(run["prompt"])[1]


def test_the_measurement_sends_no_global_instructions(measure, clis, tmp_path):
    """They are the owner's own text, and they could change the answers."""
    clis("codex", codex(FITS))
    (tmp_path / "codex/AGENTS.md").write_text("Synthetic instruction")
    options = ("--cli", "codex", "--limit", "1", "--yes")
    assert measure(*options) == ([], "codex would add its global instructions to every job.")
    assert not any(run["prompt"] for run in clis.runs("codex"))


def test_the_measurement_does_not_run_beside_chai_match(measure, clis):
    """Only one runner can check jobs at a time."""
    clis("claude", claude(FITS))
    with match.only_runner():
        assert measure("--limit", "1", "--yes") == (
            [],
            "Chai or another chai match already checks jobs on this computer.",
        )
    assert clis.runs("claude") == []


def test_the_measurement_stops_at_a_limit_beside_a_forbidden_call(measure, clis):
    """The row of the forbidden call stays, and no further call is made."""
    call = {"type": "tool_use", "id": "toolu_9", "name": "Bash", "input": {}}
    called = {"type": "assistant", "message": {"content": [call]}}
    limited = result(is_error=True, result="Synthetic", api_error_status=429)
    clis("claude", {"stdout": stream(called, limited), "exit": 1})
    rows, ended = measure("--limit", "3", "--yes")
    assert ([row["tool_calls"] for row in rows], ended) == ([1], "Stopped: pending_quota.")
    assert len(clis.runs("claude")) == 1


def test_the_measurement_plans_under_the_lock(measure, clis, monkeypatch):
    """Two copies that both planned before the lock would make the same calls."""
    plan = measure_judging.plan

    def planned(*args):
        """Fail unless another runner is refused now."""
        with pytest.raises(Failure, match="already checks"), match.only_runner():
            pass
        return plan(*args)

    clis("claude", claude(MAYBE))
    monkeypatch.setattr(measure_judging, "plan", planned)
    assert len(measure("--limit", "1", "--yes")[0]) == 1


@pytest.mark.parametrize(
    ("answer", "refusal", "structural"),
    [
        (FITS | {"verdict": "perfect"}, "validation", True),
        (MAYBE | {"extra": "x"}, "schema", True),
        (UNPROVEN, "quote_not_found", False),
        (UNPROVEN | {"extra": "x"}, "quote_not_found", True),
    ],
)
def test_the_measurement_tells_a_broken_answer_from_a_bad_quote(
    measure, clis, answer, refusal, structural
):
    """Keep the refusal code and flag schema errors without storing the answer."""
    clis("claude", claude(answer))
    [row], _ = measure("--limit", "1", "--yes")
    expected = "maybe" if refusal == "schema" else None
    assert (row["verdict"], row["accepted_first_try"]) == (expected, False)
    assert row["schema_rejected"] is structural
    assert row["refusal"] == refusal
    assert REASON not in json.dumps(row)


def test_only_the_chosen_cli_is_checked_and_a_switch_is_noticed(
    search, clis, chai, polls, monkeypatch
):
    """A Codex that does not answer holds up Codex alone, until the owner chooses another."""
    search.allow("codex")
    job = search.add("Ahorn")
    clis("claude", claude(FITS))
    checked, preflight = [], harness.preflight

    def check(name, **kwargs):
        """Only Claude Code answers."""
        checked.append(name)
        return harness.Result("timeout", "Late.") if name == "codex" else preflight(name, **kwargs)

    monkeypatch.setattr(harness, "preflight", check)
    polls.steps = [lambda: search.switch("claude")]
    assert chai("--watch")[0] == 130
    assert checked == ["codex", "claude"]
    assert search.verdict(job)["verdict"] == "fits"
    assert len(search.ws.get_settings("matching_runtime")["data"]["started"]) == 1


@pytest.mark.parametrize("stage", ["check", "run"])
@pytest.mark.parametrize("name", ["claude", "codex"])
def test_a_required_flag_needs_an_update_not_a_login(search, clis, chai, stage, name):
    """Neither sign-in nor execution errors from outdated programs advise signing in."""
    search.allow(name)
    search.add("Ahorn")
    complaint = {"stderr": "error: unexpected argument '--flag' found", "exit": 2}
    clis(name, complaint, login=complaint if stage == "check" else None)
    code, out, err = chai()
    assert code == 1 and f"Update {detection.NAMES[name]} and try again" in out + err
    assert "sign in" not in out + err and "login" not in out + err


def test_confirming_a_handout_skips_the_plan_reader(search, clis, chai, monkeypatch):
    """A second waiting job makes the confirmation look like a fresh request."""
    search.allow()
    clis("claude", claude(FITS))
    search.add("Ahorn")
    search.add("Birke")
    started = []

    def reading(ws, program, *, permission):
        """Count attempts even when the previous answer would be reused."""
        started.append(len(clis.runs(program)))

    monkeypatch.setattr(plan, "read", reading)
    assert chai()[0] == 0
    assert started == [0, 1]
    assert all(
        run["env"]["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] == "1" for run in clis.runs("claude")
    )


def test_an_unusable_check_waits_for_a_press(search, clis, chai, clock):
    """The reason cannot be cut before its last word. No opinion or automatic retry follows."""
    search.allow("codex")
    job = search.add("Ahorn")
    reason = "This is " + "a" * 588 + " not."
    assert len(reason) == 601
    clis("codex", codex(FITS | {"reason": reason}))
    chai()
    assert search.verdict(job) is None
    assert search.ws.get_job(job)["group"] == {
        "name": "unchecked",
        "why": "failed",
        "kept_at": None,
        "refusal": "reason_too_long",
    }
    clock.advance(86401)
    clis("codex", codex(FITS))
    chai()
    assert len(clis.runs("codex")) == 1
    search.ask(job)
    chai()
    assert len(clis.runs("codex")) == 2
    assert search.ws.get_job(job)["group"]["why"] == "fits"


@pytest.mark.parametrize("cli", ["codex", "claude"])
def test_wrapped_reason_and_quoted_line_number_keep_the_whole_answer(search, clis, chai, cli):
    """Repair wrapping, quotation marks and a decimal string without a second run."""
    search.allow(cli)
    job = search.add("Ahorn", shifts=NIGHTS)
    answer = answered("no_fit", (f"“{NIGHTS}”", "no", "2"), reason="The ad requires\nnight shifts.")
    clis(cli, ANSWER[cli](answer))
    chai()
    verdict = search.verdict(job)
    assert verdict["verdict"] == "no_fit" and verdict["reason"] == "The ad requires night shifts."
    assert verdict["rows"][0]["line"] == LINE
    assert verdict["quotes"] == [NIGHTS]
    assert len(clis.runs(cli)) == 1


@pytest.mark.parametrize("answer", [UNPROVEN, FITS | {"reason": "x" * 601}])
def test_an_automatic_recheck_keeps_an_earlier_opinion(search, clis, chai, clock, answer):
    """A refused answer does not replace an outdated opinion or get sent again each day."""
    search.allow()
    job = search.add("Ahorn")
    search.judge(job, EARLIER)
    search.ws.db.execute("UPDATE jobs SET content_version=2")
    before = search.verdict(job)
    clis("claude", claude(answer))
    chai()
    clock.advance(86401)
    chai()
    assert search.verdict(job) == before
    assert len(clis.runs("claude")) == 1
    assert search.ws.get_job(job)["group"]["refusal"] in {"quote_not_found", "reason_too_long"}


def refused(cli, text):
    """What ``cli`` prints when it does not take a call, with its reason ``text``."""
    if cli == "codex":
        return {"stdout": failed_turn(text), "exit": 1}
    if cli == "claude":
        failed = result(is_error=True, result=text, api_error_status=429)
        return {"stdout": stream(failed), "exit": 1}
    [init, _] = antigravity({})["stdout"]
    ended = {"status": "ERROR", "conversation_id": "TALK", "error": text}
    return {"stdout": [init, json.dumps({"event": "result", "result": ended})], "exit": 1}


# What each harness says when too many calls come at once.
TOO_MANY = {
    "claude": "API Error: Server is temporarily limiting requests (not your usage limit)",
    "codex": "exceeded retry limit, last status: 429 Too Many Requests",
    "antigravity": "RESOURCE_EXHAUSTED",
}
HARNESSES = pytest.mark.parametrize("cli", ["claude", "codex", "antigravity"])
TALK = "00000000-0000-4000-8000-"  # then the process of the stand-in for Antigravity
NAMES = ("Ahorn", "Birke", "Ulme", "Eiche", "Linde", "Tanne", "Erle", "Weide", "Esche", "Buche")


@pytest.fixture
def groups(clis, monkeypatch):
    """Make the runs of each group in ``groups.sizes`` overlap, whatever the computer's speed.

    A run ends only once its whole group is at work. ``groups.during[n]`` happens then once, in
    the group ``n``, and ``groups.answers[n]`` is what the harness says to each of its runs, in
    the order of their starts.
    """
    run, lock = harness.run, threading.Lock()
    script = SimpleNamespace(sizes=[], during={}, answers={}, most=0, folders=[], slept=[])
    now, at_work, begun = [1000.0], [0], [0]
    barriers = {}

    def grouped(name, **options):
        """Run the stand-in, then wait for the others."""
        with lock:
            number, at = begun[0], 0
            begun[0] += 1
            while number >= script.sizes[at]:
                number -= script.sizes[at]
                at += 1
            barrier = barriers.setdefault(at, threading.Barrier(script.sizes[at], timeout=60))
            at_work[0] += 1
            script.most = max(script.most, at_work[0])
            script.folders.append((at, options["run_dir"].name))
            own = clis.folder / f"{options['run_dir'].name}.answer"
            own.unlink(missing_ok=True)
            if at in script.answers:
                own.write_text(json.dumps(script.answers[at][number]))
            result = run(name, **options)
        # The last to begin ends first.
        if barrier.wait() == 0:
            script.during.get(at, lambda: None)()
        barrier.wait()
        with lock:
            at_work[0] -= 1
        return result

    def sleep(seconds):
        """Let the time pass at once."""
        script.slept.append(seconds)
        now[0] += seconds

    def later(seconds):
        """Let time pass while the agents work."""
        now[0] += seconds

    script.later = later
    clocks = {"monotonic": lambda: now[0], "time": time.time}
    monkeypatch.setattr(match, "time", SimpleNamespace(sleep=sleep, **clocks))
    monkeypatch.setattr(harness, "run", grouped)
    return script


def talks(tmp_path):
    """The talks in the history of Antigravity."""
    return [talk.name for talk in (tmp_path / ".gemini/antigravity-cli/brain").iterdir()]


def only_the_persons_talk(tmp_path, monkeypatch):
    """No talk of chai is there, and no record of one once the service has swept.

    The harness has one second to forget a talk. A busy computer can need longer, and then the
    record stays for the sweep, which gets all the time here.
    """
    assert talks(tmp_path) == ["mine"]
    execute = conversations.execute

    def patient(argv, environment, cwd, prompt, _, **options):
        """Wait for the stand-in however slow it is."""
        return execute(argv, environment, cwd, prompt, 60, **options)

    with monkeypatch.context() as patch:
        patch.setattr(conversations, "execute", patient)
        saved_talks.sweep(set, "chai.sqlite")
    return talks(tmp_path) == ["mine"] and not list((tmp_path / "state").glob("antigravity-*"))


@HARNESSES
def test_three_agents_read_three_jobs_at_the_same_time(
    search, clis, chai, groups, posts, tmp_path, monkeypatch, cli
):
    """Each answer lands at its own job, and the owner sees all three."""
    (tmp_path / ".gemini/antigravity-cli/brain/mine").mkdir(parents=True)
    jobs = {name: search.add(name) for name in NAMES[:7]}
    answers = {name: FITS | {"reason": f"{REASON} {name}"} for name in jobs}
    clis(cli, {}, **{name: ANSWER[cli](answer) for name, answer in answers.items()})
    search.allow(cli)
    groups.sizes = [1, 3, 3]
    seen = []
    groups.during = dict.fromkeys((1, 2), lambda: seen.append(matching_view(search)))
    code, out, err = chai()
    assert (code, err, groups.most) == (0, "", 3)
    assert "Checked 7 jobs: 7 fit, 0 maybe, 0 not relevant." in out
    for name, job in jobs.items():
        assert search.verdict(job)["reason"] == f"{REASON} {name}"
    for at in (1, 2):
        folders = [folder for group, folder in groups.folders if group == at]
        assert sorted(folders) == ["match", "match-2", "match-3"]
    for view in seen:
        reading = [job["job_id"] for job in view["progress"]["reading"]]
        assert len(set(reading)) == 3 and [run["subject"] for run in view["runs"]] == reading
    reports = [body["job_id"] for path, body in posts if path == "/matching/report"]
    assert sorted(reports) == sorted(jobs.values())
    assert counted(search.ws, "check_job")[cli]["runs"] == 7
    assert list((tmp_path / "state/runs").iterdir()) == []
    assert only_the_persons_talk(tmp_path, monkeypatch)


@pytest.mark.parametrize(("limit", "sizes"), [(2, [1, 1]), (3, [1, 2])])
def test_three_agents_keep_the_daily_limit(search, clis, chai, groups, limit, sizes):
    """Each place is given once, however many agents are free."""
    search.allow()
    search.change(daily_limit=limit)
    for name in NAMES[:6]:
        search.add(name)
    clis("claude", claude(FITS))
    groups.sizes = sizes
    code, out, _ = chai()
    assert code == 0 and f"Checked {limit} jobs" in out
    assert len(clis.runs("claude")) == matching_view(search)["used_today"] == limit


@HARNESSES
def test_a_refusal_of_several_calls_leaves_one_agent_for_an_hour(
    search, clis, chai, groups, posts, tmp_path, cli
):
    """It costs no job and no try, and the plan is not taken for used up."""
    good, bad = ANSWER[cli](FITS), refused(cli, TOO_MANY[cli])
    clis(cli, good)
    search.allow(cli)
    (tmp_path / ".gemini/antigravity-cli/brain").mkdir(parents=True)
    jobs = [search.add(name) for name in NAMES[:8]]
    groups.sizes = [1, 3, 1, 1, 1, 3]
    groups.answers = {0: [good], 1: [bad, good, bad], 2: [good]}
    groups.during = {4: lambda: groups.later(3600)}
    code, out, _ = chai()
    assert code == 0 and "usage limit" not in out
    assert out.count("does not take so many checks at once. One agent goes on alone.") == 1
    assert all(search.verdict(job)["verdict"] == "fits" for job in jobs)
    states = Counter(judged(posts)[1])
    assert states == {"ready": 8, "unsent": 2}
    # 30 seconds after the first refusal, 60 after the second.
    assert groups.slept == [60]
    started = search.ws.get_settings("matching_runtime")["data"]["started"]
    assert sorted(job for _, job in started) == sorted(jobs)
    assert talks(tmp_path) == []


@HARNESSES
def test_a_refusal_of_one_agent_alone_waits_for_the_plan(search, clis, chai, groups, posts, cli):
    """Nobody else works, so the same words can only mean the limit of the plan."""
    clis(cli, refused(cli, TOO_MANY[cli]))
    search.allow(cli)
    for name in NAMES[:4]:
        search.add(name)
    groups.sizes = [1]
    code, out, _ = chai()
    assert (code, judged(posts)[1], groups.slept) == (1, ["pending_quota"], [])
    assert f"The usage limit of {detection.NAMES[cli]} is reached." in out


@pytest.mark.parametrize(
    ("cli", "text"),
    [
        ("claude", "You've hit your session limit · resets 3:45pm"),
        ("codex", "You’ve hit your usage limit. Try again at 3:45 PM."),
    ],
)
def test_a_plan_that_is_used_up_stops_all_three(search, clis, chai, groups, posts, cli, text):
    """The harness says it plainly, so no further call finds it out. The jobs cost no try."""
    clis(cli, {})
    search.allow(cli)
    for name in NAMES[:6]:
        search.add(name)
    groups.sizes = [1, 3]
    groups.answers = {0: [ANSWER[cli](FITS)], 1: [refused(cli, text)] * 3}
    code, out, _ = chai()
    assert (code, judged(posts)[1]) == (1, ["ready"] + ["pending_quota"] * 3)
    assert "The usage limit of" in out and matching_view(search)["used_today"] == 1


def test_three_refused_sign_ins_at_once_count_as_one(search, clis, chai, groups, posts):
    """Only a refusal after another look at the sign-in says that it just looks valid."""
    clis("claude", {})
    search.allow()
    for name in NAMES[:4]:
        search.add(name)
    groups.sizes = [1, 3]
    groups.answers = {0: [claude(FITS)], 1: [claude_error(401)] * 3}
    code, out, _ = chai()
    assert (code, judged(posts)[1]) == (1, ["ready"] + ["pending_login"] * 3)
    assert "Claude Code needs a sign-in" in out


@HARNESSES
def test_another_sign_in_holds_all_three_until_the_allowed_one_is_back(
    search, clis, chai, groups, posts, tmp_path, cli
):
    """No agent gets a job meanwhile. Then "Try again" is enough for all of them."""
    (tmp_path / ".gemini/antigravity-cli/brain").mkdir(parents=True)
    good, other = ANSWER[cli](FITS), "other@example.org"
    allowed = SIGNED_IN[cli]
    switched = {
        key: [line.replace(ACCOUNT, other) for line in value] if key == "stdout" else value
        for key, value in allowed.items()
    } | ({"account": other} if cli == "codex" else {})
    clis(cli, good)
    search.allow(cli)
    jobs = [search.add(name) for name in NAMES[:8]]
    groups.sizes = [1, 3, 1, 3]
    groups.during = {1: lambda: clis(cli, good, login=switched)}
    code, out, _ = chai()
    assert code == 1 and "does not show the sign-in you allowed" in out
    assert len(groups.folders) == 4
    assert judged(posts)[1].count("account_changed") == 1
    chai()
    assert len(groups.folders) == 4 and matching_view(search)["state"] == "account_changed"
    clis(cli, good)
    retry = search.url + "/api/v1/matching/retry"
    httpx.post(retry, headers=search.owner).raise_for_status()
    assert chai()[0] == 0 and groups.most == 3
    assert all(search.verdict(job)["verdict"] == "fits" for job in jobs)


def test_answers_of_three_agents_wait_for_the_service(search, clis, chai, groups, monkeypatch):
    """It is away when they arrive. None is lost and no job is read again."""
    search.allow()
    jobs = [search.add(name) for name in NAMES[:4]]
    clis("claude", claude(FITS))
    groups.sizes = [1, 3]
    post, lost = Client.post, []

    def away(self, path, model, body=None):
        """Lose the second answer that is sent."""
        if path == "/jobs/judge":
            lost.append(path)
            if len(lost) == 2:
                raise Failure("chai is not reachable.", UNREACHABLE)
        if path == "/matching/next" and len(groups.slept) > 1:
            raise KeyboardInterrupt
        return post(self, path, model, body)

    monkeypatch.setattr(Client, "post", away)
    assert chai("--watch")[0] == 130
    assert all(search.verdict(job)["verdict"] == "fits" for job in jobs)
    assert len(clis.runs("claude")) == 4


@HARNESSES
def test_stopping_ends_all_three_agents(search, clis, tmp_path, monkeypatch, cli):
    """Ctrl+C reaches one thread only. No program, folder or talk is left, and nothing is stored."""
    clis(cli, ANSWER[cli](FITS) | {"after": 1})
    search.allow(cli)
    (tmp_path / ".gemini/antigravity-cli/brain/mine").mkdir(parents=True)
    jobs = [search.add(name) for name in NAMES[:5]]
    command = "agy" if cli == "antigravity" else cli
    pids, state = clis.folder / f"{command}.pids", tmp_path / "state"
    code = "import sys; from chai.cli import main; sys.exit(main(['match', '--watch']))"

    def at_work():
        """Whether three programs hang and chai knows the talk of each."""
        started = pids.read_text().split()[::2] if pids.exists() else []
        records = [state / f"antigravity-{TALK}{int(pid):012d}.pending" for pid in started]
        return len(started) == 3 and (command != "agy" or all(path.exists() for path in records))

    with subprocess.Popen(
        [sys.executable, "-c", code], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    ) as process:
        try:
            deadline = time.monotonic() + 60
            while not at_work():
                assert process.poll() is None, process.stderr.read()
                assert time.monotonic() < deadline, "three agents did not start"
                time.sleep(0.02)
            assert len(list((state / "runs").iterdir())) == 3
            process.send_signal(signal.SIGTERM)
            _, err = process.communicate(timeout=30)
        finally:
            process.kill()
    assert (process.returncode, err) == (130, "")
    gone(clis, command)
    assert list((state / "runs").iterdir()) == []
    assert only_the_persons_talk(tmp_path, monkeypatch)
    assert sum(search.verdict(job) is not None for job in jobs) == 1
