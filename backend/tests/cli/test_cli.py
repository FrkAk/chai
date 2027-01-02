"""The chai command against the service over real HTTP on a free loopback port.

Every test sets CHAI_URL and CHAI_TOKEN itself, so none reads the shell's. The
harnesses on PATH are fakes, with synthetic homes in a temporary directory.
"""

import json
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
from contextlib import closing, contextmanager
from pathlib import Path

import httpx
import pytest
import uvicorn

from answers import say_yes
from chai import __version__, local_address
from chai.assistant import detection
from chai.assistant.adapters.codex import CODEX_UNTRACKED
from chai.cli import client, main, status
from chai.cli.client import UNAUTHORIZED, Client, Failure
from chai.desk import settings
from chai.errors import missing
from chai.jobs.discovery import SourceCreate
from chai.jobs.judging import account_digest, login_id
from chai.store.db import SCHEMA_VERSION
from chai.web import build
from chai.web.responses import Page
from cli import test_chai_start
from processes import given

# A fake harness records how it was started and answers as its test set.
FAKE = """
import json, os, sys, time
from pathlib import Path

here = Path(sys.argv[0])
record = {
    "argv": sys.argv[1:],
    "env": dict(os.environ),
    "cwd": os.getcwd(),
}
with here.with_suffix(".records").open("a") as records:
    records.write(json.dumps(record) + "\\n")
answers = json.loads(here.with_suffix(".json").read_text())
if "app-server" in sys.argv:
    first = json.loads(sys.stdin.readline())
    print(json.dumps({"id": first["id"], "result": {"userAgent": "chai/0.179.0"}}), flush=True)
    ready, asked = json.loads(sys.stdin.readline()), json.loads(sys.stdin.readline())
    assert (first["method"], ready) == ("initialize", {"method": "initialized"})
    assert (asked["method"], asked["params"]) == ("account/read", {"refreshToken": False})
    if "account/read" in answers:
        print(json.dumps({"id": asked["id"], **answers["account/read"]}), flush=True)
    sys.exit()
answer = answers[" ".join(sys.argv[1:])]
time.sleep(answer.get("sleep", 0))
sys.stdout.write(answer.get("stdout", ""))
sys.stderr.write(answer.get("stderr", ""))
sys.exit(answer.get("exit", 0))
"""
# What the shell may hold that no CLI may see: API keys.
LEAKS = {
    "ANTHROPIC_API_KEY": "sk-ant-synthetic",
    "OPENAI_API_KEY": "sk-synthetic",
}


@pytest.fixture(autouse=True)
def environment(tmp_path, monkeypatch):
    """No test reads the shell's CHAI_URL or CHAI_TOKEN, or this person's start at login."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.delenv("CHAI_URL", raising=False)
    monkeypatch.delenv("CHAI_TOKEN", raising=False)


@pytest.fixture(autouse=True)
def clis(tmp_path, monkeypatch):
    """Fake CLIs with synthetic folders and canned answers for each argument list."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in ("claude", "codex", "agy"):
        (bin_dir / name).write_text(f"#!{sys.executable}\n{FAKE}")
        (bin_dir / name).chmod(0o755)
    monkeypatch.setenv("PATH", str(bin_dir))
    monkeypatch.setenv("CHAI_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    for name, value in LEAKS.items():
        monkeypatch.setenv(name, value)

    def answer(name, answers):
        """Set the answers of the fake ``name``, keyed by its arguments joined by spaces."""
        version = {"claude": "2.1.354 (Claude Code)", "codex": "codex-cli 0.179.0", "agy": "1.6.5"}[
            name
        ]
        answers = {"--version": {"stdout": version}, **answers}
        if "login status" in answers:
            answers['login status -c cli_auth_credentials_store="keyring"'] = answers.pop(
                "login status"
            )
        if "auth status --json" in answers:
            answers["--restricted --safe-mode auth status --json"] = answers.pop(
                "auth status --json"
            )
        (bin_dir / name).with_suffix(".json").write_text(json.dumps(answers))
        return bin_dir / name

    answer("agy", {"login --status": {"stdout": "Not signed in."}})
    return answer


def records(fake):
    """How a fake CLI was started, once per start."""
    path = fake.with_suffix(".records")
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


EMAIL = re.compile(r"\w+@example\.org")


def shows(email, workspace=None):
    """What Codex's own server says of a ChatGPT account."""
    account = {"type": "chatgpt", "email": email, "planType": "plus"}
    routing = {"workspaceRouting": {"chatgptAccountId": workspace}} if workspace else {}
    return {"result": {"account": account, "requiresOpenaiAuth": True} | routing}


def choose(server, owner_token, harness_name):
    """Choose the CLI that prepares documents, as the owner does in Settings."""
    chosen = httpx.patch(
        server["url"] + "/api/v1/preparation",
        headers=owner_token["headers"],
        json={"harness": harness_name},
        timeout=10,
    )
    assert chosen.status_code == 200, chosen.text


@pytest.fixture
def chai(capsys):
    """Run ``chai <args>`` in process: its exit status, stdout and stderr."""

    def run(*args):
        code = main(list(args))
        out, err = capsys.readouterr()
        return code, out, err

    return run


@contextmanager
def serving(app, host="127.0.0.1"):
    """``app`` over real HTTP on a free port of ``host``; yields its URL."""
    sock = socket.socket(socket.AF_INET6 if ":" in host else socket.AF_INET)
    sock.bind((host, 0))
    server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while not server.started:
            assert time.monotonic() < deadline, "the server did not start"
            time.sleep(0.02)
        yield f"http://{f'[{host}]' if ':' in host else host}:{sock.getsockname()[1]}"
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        sock.close()


@pytest.fixture
def server(app, agent_token, monkeypatch):
    """The workspace served with three synthetic jobs, the first shortlisted, and the
    CLI pointed at it with an agent token."""
    jobs = [
        app.state.workspace.ingest_job(
            {
                "url": f"https://jobs.example.org/{number}",
                "title": title,
                "company": company,
                "location": location,
                "posting": f"Build {title.lower()} services for a synthetic team. " * 10,
            }
        )
        for number, (title, company, location) in enumerate(
            (
                ("Backend engineer (Python)", "Nordlicht Software GmbH", "Berlin"),
                ("Data engineer", "Example Analytics AG", "Hamburg"),
                ("Platform engineer", "Example Analytics AG", "Remote, Germany"),
            )
        )
    ]
    with serving(app) as url:
        shortlisted = httpx.post(
            url + "/api/v1/jobs/triage",
            headers=agent_token["headers"],
            json={"items": [{"job_id": jobs[0]["id"], "to": "shortlisted"}]},
            timeout=10,
        )
        assert shortlisted.status_code == 200, shortlisted.text
        monkeypatch.setenv("CHAI_URL", url)
        monkeypatch.setenv("CHAI_TOKEN", agent_token["token"])
        yield {"url": url, "jobs": jobs}


def closed_port():
    """A loopback port nothing listens on."""
    with closing(socket.socket()) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_status_reads_the_version_the_checks_and_the_jobs(server, chai):
    """An agent token reads the workspace, its automatic checks and its job counts; the
    owner's choice of AI CLI needs an owner token or the CLI named."""
    code, out, err = chai("status")
    assert (code, err) == (0, "")
    assert out.splitlines() == [
        f"Chai {__version__} at {server['url']}, schema {SCHEMA_VERSION}",
        "Automatic checks: on, 0 of 0 sources enabled",
        "Tasks: 0 queued, 0 running",
        "Jobs: 2 new, 1 shortlisted",
        (
            "AI CLI: unknown, an agent token cannot read the choice: add --harness claude, "
            "codex or antigravity, or use an owner token"
        ),
    ]


def test_status_names_start_only_for_the_owner(app, server, chai, owner_token, monkeypatch):
    """An agent sees no plan, while the owner can go straight to Start."""
    ws = app.state.workspace
    ws.set_settings("matching", {"before_start": True})
    ws.discovery.create_source(SourceCreate(name="Example", kind="arbeitnow", enabled=True))
    code, out, _ = chai("status")
    assert code == 0 and "no visit planned" in out and "Start" not in out
    monkeypatch.setenv("CHAI_TOKEN", owner_token["token"])
    code, out, _ = chai("status")
    assert code == 0 and "waiting for Start" in out and "/#setup?step=done" in out
    code, out, _ = chai("status", "--json")
    assert code == 0 and json.loads(out)["collection"]["start_url"].endswith("/#setup?step=done")


def test_status_as_json_is_one_object_with_the_rest_names(server, chai):
    """--json prints the same status as one JSON object, without the token."""
    code, out, _ = chai("status", "--json")
    assert code == 0
    assert json.loads(out) == {
        "url": server["url"],
        "version": __version__,
        "schema_version": SCHEMA_VERSION,
        "demo": False,
        "collection": {
            "enabled": True,
            "source_count": 0,
            "enabled_sources": 0,
            "sources_failing": 0,
            "queued_tasks": 0,
            "running_tasks": 0,
            "next_run_at": None,
        },
        "jobs": {"new": 2, "shortlisted": 1},
        "ai_cli": {"harness": None, "state": "owner_token_required", "detail": ""},
    }
    assert os.environ["CHAI_TOKEN"] not in out


@pytest.mark.parametrize(
    ("chosen", "answers", "line"),
    [
        (None, {}, "none chosen for document preparation (use --harness claude, codex or antigravity)"),
        ("antigravity", {"login --status": {"stdout":"Signed in as reader@example.org (Google OAuth)."}}, "Antigravity, signed in"),
        ("claude", {"auth status --json": {"stdout": '{"authMethod": "claude.ai"}'}},
         "Claude Code, signed in"),
        ("claude", {"auth status --json": {"stdout": '{"authMethod": "none"}', "exit": 1}},
         "Claude Code is not signed in. Sign in with claude auth login"),
        ("codex", {"login status": {"stderr": "Logged in using ChatGPT\n"}}, "Codex, signed in"),
        ("codex", {"login status": {"stderr": "Not logged in\n", "exit": 1}},
         "Codex is not signed in. Sign in with codex login"),
        ("codex", {"login status": {"stderr": "Keyring unavailable\n", "exit": 1}},
         "Codex could not read the keyring. Sign in with codex login"),
        ("codex", {"login status": {"stderr": "API key configured - sk-synthetic\n"}},
         "Codex uses an API key. Sign in with codex login"),
        ("codex", {"login status": {"stderr": "Error loading configuration\n", "exit": 1}},
         "Codex, sign-in not checked: Codex exited with 1."),
    ],
)  # fmt: skip
def test_status_says_whether_the_chosen_cli_is_signed_in(
    chosen, answers, line, server, owner_token, clis, monkeypatch, tmp_path, chai
):
    """With an owner token, the last line is the chosen CLI's local sign-in."""
    monkeypatch.setenv("CHAI_TOKEN", owner_token["token"])
    choose(server, owner_token, chosen)
    if chosen:
        clis("agy" if chosen == "antigravity" else chosen, answers)
    code, out, err = chai("status")
    assert (code, err) == (0, "")
    assert out.splitlines()[-1] == f"AI CLI: {line}"


def test_an_agent_token_checks_the_cli_it_names_without_reading_the_choice(
    server, clis, tmp_path, chai
):
    """--harness checks that CLI's sign-in; the owner-only choice is never asked for."""
    fake = clis("codex", {"login status": {"stderr": "Logged in using ChatGPT\n"}})
    code, out, err = chai("status", "--harness", "codex")
    assert (code, err) == (0, "")
    assert out.splitlines()[-1] == "AI CLI: Codex, signed in"
    code, out, _ = chai("status", "--harness", "codex", "--json")
    assert code == 0
    assert json.loads(out)["ai_cli"] == {"harness": "codex", "state": "signed_in", "detail": ""}
    assert [seen["argv"] for seen in records(fake)] == [
        ["login", "status", "-c", 'cli_auth_credentials_store="keyring"']
    ] * 2


def test_status_checks_the_sign_in_as_the_runner_would_and_calls_no_model(
    server, owner_token, clis, monkeypatch, tmp_path, chai
):
    """`claude auth status` in a temporary folder with the runner's variables."""
    monkeypatch.setenv("CHAI_TOKEN", owner_token["token"])
    choose(server, owner_token, "claude")
    fake = clis("claude", {"auth status --json": {"stdout": '{"authMethod": "claude.ai"}'}})
    code, out, _ = chai("status", "--json")
    assert code == 0
    assert json.loads(out)["ai_cli"] == {"harness": "claude", "state": "signed_in", "detail": ""}
    [seen] = records(fake)
    assert seen["argv"] == ["--restricted", "--safe-mode", "auth", "status", "--json"]
    assert Path(seen["cwd"]) == tmp_path / "state/runs"
    assert given(seen["env"]) == detection.environment("claude")
    assert not set(LEAKS).intersection(seen["env"])


def test_status_names_the_install_page_of_a_missing_cli(
    server, owner_token, monkeypatch, tmp_path, chai
):
    """A chosen CLI not on PATH is not installed; its home is not made."""
    monkeypatch.setenv("CHAI_TOKEN", owner_token["token"])
    choose(server, owner_token, "codex")
    monkeypatch.setattr(detection, "find_cli", lambda name: None)
    code, out, _ = chai("status")
    assert code == 0
    assert out.splitlines()[-1] == (
        "AI CLI: Codex was not found. If it is installed, start chai from a terminal where `codex` works. "
        "Otherwise, install it from https://learn.chatgpt.com/docs/codex/cli."
    )
    code, out, err = chai("status", "--json")
    assert (code, err) == (0, "")
    assert json.loads(out)["ai_cli"] == {
        "harness": "codex",
        "state": "not_installed",
        "detail": "https://learn.chatgpt.com/docs/codex/cli",
    }
    assert not (tmp_path / "state").exists()


@pytest.mark.parametrize("cli", ["claude", "codex"])
def test_a_missing_cli_home_is_left_to_the_cli(server, clis, tmp_path, cli, chai):
    """Ask the CLI itself even with no existing folder and leave the folder alone."""
    clis(
        cli,
        {
            "auth status --json": {"stdout": '{"authMethod":"none"}', "exit": 1},
            "login status": {"stderr": "Not logged in", "exit": 1},
        },
    )
    code, out, err = chai("status", "--harness", cli, "--json")
    assert (code, err) == (0, "")
    answer = json.loads(out)["ai_cli"]
    assert answer["state"] == "pending_login" and detection.SIGN_IN[cli] in answer["detail"]
    assert not (tmp_path / cli).exists()


@pytest.mark.parametrize(
    "reason", ["Not a directory", "Read-only file system", "Permission denied"]
)
def test_cli_folder_failures_keep_the_cli_diagnostic_private(server, clis, tmp_path, chai, reason):
    """The CLI diagnoses an unusable login folder and chai forwards no private text."""
    folder = tmp_path / "codex"
    folder.touch(mode=0o600)
    clis("codex", {"login status": {"stderr": f"{reason} casey@example.org", "exit": 1}})
    code, out, err = chai("status", "--harness", "codex", "--json")
    assert (code, err) == (0, "")
    assert json.loads(out)["ai_cli"]["state"] == "failed"
    assert "casey" not in out
    assert folder.stat().st_mode & 0o777 == 0o600


def test_a_choice_the_service_cannot_give_fails_only_the_ai_cli_line(
    server, owner_token, monkeypatch, chai
):
    """Any other refusal of the choice is shown on its line; the rest of the status stays."""
    monkeypatch.setattr(settings, "read", lambda ws, request: missing("The preparation setting"))
    monkeypatch.setenv("CHAI_TOKEN", owner_token["token"])
    code, out, err = chai("status")
    assert (code, err) == (0, "")
    *_, jobs, ai_cli = out.splitlines()
    assert jobs == "Jobs: 2 new, 1 shortlisted"
    assert ai_cli == (
        "AI CLI: unknown, sign-in not checked: The preparation setting was not found. [not_found]"
    )


def test_login_is_not_a_chai_command(chai):
    """Only the CLI itself can start a sign-in."""
    with pytest.raises(SystemExit) as stopped:
        chai("login", "claude")
    assert stopped.value.code == 2


def test_search_prints_the_matching_jobs_as_a_table(server, chai):
    """Words and filters reach the stored jobs; each row ends with the job's id."""
    code, out, _ = chai("search", "engineer", "--company", "Example Analytics AG")
    assert code == 0
    header, *rows = out.splitlines()
    assert header.split() == ["FIRST", "SEEN", "TITLE", "COMPANY", "LOCATION", "TRIAGE", "ID"]
    assert sorted(row.split("  ")[1].strip() for row in rows) == [
        "Data engineer",
        "Platform engineer",
    ]
    ids = {job["id"] for job in server["jobs"][1:]}
    assert {row.split()[-1] for row in rows} == ids


def test_search_as_json_is_the_page_rest_returns(server, chai):
    """--json prints the jobs_list page: items, total and limit."""
    code, out, _ = chai("search", "--triage", "shortlisted", "--json")
    page = json.loads(out)
    assert code == 0
    assert (page["total"], page["limit"]) == (1, 20)
    assert [job["id"] for job in page["items"]] == [server["jobs"][0]["id"]]


def test_search_says_when_more_jobs_match_than_it_shows(server, chai):
    """Past --limit, a line says how many matched."""
    code, out, _ = chai("search", "--limit", "1")
    assert code == 0
    assert out.splitlines()[-1] == "1 of 3 jobs; raise --limit to see more."


def test_search_without_a_match_says_so(server, chai):
    """No match is a result, not a failure."""
    assert chai("search", "kotlin") == (0, "No jobs match.\n", "")


def test_search_takes_several_words_without_quotes(server, chai):
    """`chai search data engineer` searches both words, as the help says."""
    code, out, _ = chai("search", "data", "engineer")
    assert code == 0
    assert [row.split("  ")[1].strip() for row in out.splitlines()[1:]] == ["Data engineer"]


def test_search_prints_no_control_character_of_a_posting(app, server, chai):
    """A title stored before they were left out cannot move the cursor, retitle the terminal
    or fake a row."""
    app.state.workspace.ingest_job(
        {
            "url": "https://jobs.example.org/escape",
            "title": "Engineer",
            "company": "Example GmbH",
            "location": "Berlin",
            "posting": "Synthetic posting text for a synthetic team. " * 10,
        }
    )
    with app.state.workspace.db.transaction() as conn:
        title = "Engineer\x1b]0;OWNED\x07\x1b[2J\nFAKE ROW  fake-id"
        conn.execute("UPDATE jobs SET title=?", (title,))
    code, out, _ = chai("search", "--company", "Example GmbH")
    assert code == 0
    rows = out.splitlines()[1:]
    assert len(rows) == 1 and rows[0].split("  ")[1].startswith("Engineer ]0;OWNED")
    assert "\x1b" not in out and "\x07" not in out


def test_the_api_s_own_model_refuses_a_query_before_anything_is_sent(monkeypatch, chai):
    """--limit above JobQuery's maximum is a usage error, even with nothing listening."""
    monkeypatch.setenv("CHAI_URL", f"http://127.0.0.1:{closed_port()}")
    monkeypatch.setenv("CHAI_TOKEN", "chai_synthetic")
    code, out, err = chai("search", "--limit", "201", "--triage", "open")
    assert (code, out) == (2, "")
    assert err.startswith("chai: --triage: Input should be 'new'")
    assert "--limit: Input should be less than or equal to 200" in err


@pytest.mark.parametrize("end", ["\r\n", "\n", " ", "\u00e4"])
def test_a_malformed_token_is_refused_before_anything_is_sent(end, monkeypatch, chai):
    """A token with a line break, a trailing space or a non-ASCII letter exits 4 and is never
    printed; nothing listens, so a request sent would exit 3."""
    monkeypatch.setenv("CHAI_URL", f"http://127.0.0.1:{closed_port()}")
    monkeypatch.setenv("CHAI_TOKEN", "chai_SYNTHETIC_secret" + end)
    code, out, err = chai("status")
    assert code == 4 and err.startswith("chai: CHAI_TOKEN holds a character no key")
    assert "SYNTHETIC_secret" not in out + err
    with Client() as client:
        refused = httpx.LocalProtocolError("Illegal header value b'Bearer chai_SYNTHETIC_secret'")
        assert "SYNTHETIC_secret" not in str(client._unreachable(refused))


def test_a_missing_or_refused_token_exits_4(server, monkeypatch, chai):
    """Local status needs no token. Workspace details and search still do."""
    monkeypatch.delenv("CHAI_TOKEN")
    running = f"Chai is running at {server['url']} outside chai start.\nStart at login: off\n"
    assert chai("status") == (0, running, "")
    code, _, err = chai("status", "--json")
    assert code == 4 and err.startswith("chai: Set CHAI_TOKEN to a key from")
    monkeypatch.setenv("CHAI_TOKEN", "chai_wrong")
    code, _, err = chai("search")
    assert code == 4
    assert err == (
        "chai: CHAI_TOKEN was refused. Make a new key in Settings › Connections. [unauthorized]\n"
    )
    assert "chai_wrong" not in err


def test_an_expired_or_out_of_scope_token_exits_4(server, token, monkeypatch, chai):
    """An expired token and a scope without workspace_info are refused, named by their code."""
    monkeypatch.setenv("CHAI_TOKEN", token(days=-1)["token"])
    code, _, err = chai("status")
    assert (code, err.endswith(" [token_expired]\n")) == (4, True)
    monkeypatch.setenv("CHAI_TOKEN", token(scope="discovery")["token"])
    code, _, err = chai("status")
    assert code == 4
    assert err == (
        "chai: workspace_info is outside this token's scope. The owner can make another key "
        "in Settings › Connections. [scope]\n"
    )
    assert chai("search", "engineer")[0] == 0


def test_an_owner_only_read_is_refused_with_the_service_s_reason(server):
    """403 is a refused authorization (4) that names what the token lacks."""
    with Client() as client, pytest.raises(Failure) as refused:
        client.get("/tokens", Page)
    assert refused.value.status == UNAUTHORIZED
    assert str(refused.value) == (
        "An agent token cannot list API tokens. Only the owner can, in the dashboard. [forbidden]"
    )


def test_nothing_listening_exits_3(monkeypatch, chai):
    """No connection is chai not reachable, not a failed operation."""
    url = f"http://127.0.0.1:{closed_port()}"
    monkeypatch.setenv("CHAI_URL", url)
    monkeypatch.setenv("CHAI_TOKEN", "chai_synthetic")
    code, _, err = chai("status")
    assert code == 3 and err.startswith(f"chai: Chai is not reachable at {url} (")


def test_another_server_is_not_chai(local_server, monkeypatch, chai):
    """An answer without chai's JSON means chai is not reachable at that address."""
    url = f"http://127.0.0.1:{local_server.server_port}"
    monkeypatch.setenv("CHAI_URL", url)
    monkeypatch.setenv("CHAI_TOKEN", "chai_synthetic")
    assert chai("status") == (3, "", f"chai: {url} answered 200 OK, not as chai.\n")
    assert local_server.seen == [("127.0.0.1", "/api/v1/workspace")]
    local_server.bodies["/api/v1/workspace"] = b"\x80\x81 no UTF-8"
    assert chai("status") == (3, "", f"chai: {url} answered 200 OK, not as chai.\n")


def test_a_browser_gets_the_name_and_a_program_the_number(monkeypatch, capsys):
    """An old macOS does not know the name, and a program on ::1 would get the visit."""
    port = closed_port()
    monkeypatch.setattr(client, "DEFAULT_URL", f"http://127.0.0.1:{port}")
    number, name = f"http://127.0.0.1:{port}", f"http://chai.localhost:{port}"
    monkeypatch.delenv("CHAI_URL", raising=False)
    monkeypatch.setattr(local_address.sys, "platform", "linux")
    assert (Client().url, Client().page()) == (number, name)
    monkeypatch.setenv("CHAI_URL", name + "/")
    assert (Client().url, Client().page()) == (number, name)
    with socket.create_server(("::1", port), family=socket.AF_INET6):
        assert Client().page() == number
    assert f"http://[::1]:{port}" in capsys.readouterr().err
    monkeypatch.setattr(local_address.sys, "platform", "darwin")
    for version, page in (("15.7", number), ("16.0", name), ("26.1", name)):
        monkeypatch.setattr(
            local_address.platform, "mac_ver", lambda version=version: (version, "", "")
        )
        assert Client().page() == page
    monkeypatch.setenv("CHAI_URL", number)
    assert Client().page() == number


@pytest.mark.parametrize("command", ["status", "dashboard"])
@pytest.mark.parametrize(
    "url",
    [
        "http://chai.example.org:8080",
        "http://localhost.:8080",
        "http://127.0.0.1@chai.example.org",
        "http://synthetic:hunter2@127.0.0.1:8080",
        "http://127.0.0.1:abc",
        "http://127.0.0.1:99999",
        "ftp://127.0.0.1",
        "127.0.0.1",
    ],
)
def test_an_unusable_chai_url_is_a_configuration_error(url, command, monkeypatch, chai):
    """Plain HTTP is for this machine only and credentials never ride in the URL, so the token
    is never sent elsewhere unencrypted nor replaced; a URL httpx cannot use exits 2 too."""
    monkeypatch.setenv("CHAI_URL", url)
    monkeypatch.setenv("CHAI_TOKEN", "chai_synthetic")
    code, out, err = chai(command)
    assert (code, out) == (2, "")
    assert err.startswith("chai: CHAI_URL must ") and "hunter2" not in err


@pytest.mark.parametrize("host", ["127.0.0.1", "::1"])
def test_no_proxy_sees_a_request_to_this_machine(host, app, agent_token, monkeypatch, chai):
    """HTTP_PROXY and ALL_PROXY point nowhere, yet localhost and [::1] answer directly."""
    for name in ("NO_PROXY", "no_proxy", "http_proxy", "all_proxy"):
        monkeypatch.delenv(name, raising=False)
    nowhere = f"http://127.0.0.1:{closed_port()}"
    monkeypatch.setenv("HTTP_PROXY", nowhere)
    monkeypatch.setenv("ALL_PROXY", nowhere)
    monkeypatch.setenv("CHAI_TOKEN", agent_token["token"])
    with serving(app, host) as url:
        monkeypatch.setenv("CHAI_URL", url.replace("127.0.0.1", "localhost"))
        code, _, err = chai("status")
    assert (code, err) == (0, "")


@pytest.mark.skipif(sys.platform != "linux", reason="binds 127.0.0.2, which Linux routes")
def test_a_host_chai_does_not_answer_at_names_its_public_url(app, agent_token, monkeypatch, chai):
    """The service's 421 host refusal is a configuration error naming CHAI_PUBLIC_URL."""
    with serving(app, "127.0.0.2") as url:
        monkeypatch.setenv("CHAI_URL", url)
        monkeypatch.setenv("CHAI_TOKEN", agent_token["token"])
        code, _, err = chai("status")
    netloc = url.removeprefix("http://")
    assert code == 2
    assert err == (
        f"chai: Chai refuses requests addressed to {netloc}. Where chai runs, set "
        f"CHAI_PUBLIC_URL={url} and restart it. [host]\n"
    )


def test_ctrl_c_exits_130(monkeypatch, chai):
    """An interrupted command ends as a shell reports Ctrl+C."""

    def interrupted(args):
        raise KeyboardInterrupt

    monkeypatch.setattr(status, "run", interrupted)
    assert chai("status") == (130, "", "")


def test_dashboard_names_the_chai_that_answers(server, monkeypatch, chai):
    """A running chai is reported, and nothing else starts, nor reads --database."""
    monkeypatch.delenv("CHAI_TOKEN")
    running = f"Chai is running at {server['url']}\n"
    assert chai("dashboard") == (0, running, "")
    assert chai("dashboard", "--database", "other.sqlite") == (
        0,
        running,
        "--database is ignored: the running chai keeps its workspace.\n",
    )


def test_a_connection_waits_5_seconds_and_the_dashboard_s_health_check_2(monkeypatch, chai):
    """A host that drops packets is given up after 5 s (an answer gets 20 s); the dashboard's
    check gives up after 2 s."""
    with Client() as client:
        assert (client.http.timeout.connect, client.http.timeout.read) == (5, 20)
    seen = []

    def health(client):
        seen.append(client.http.timeout)
        return {"status": "ok"}

    monkeypatch.setattr(Client, "health", health)
    assert chai("dashboard")[0] == 0
    assert [(timeout.connect, timeout.read) for timeout in seen] == [(2, 2)]


def test_dashboard_never_starts_chai_for_another_machine(monkeypatch, chai):
    """Only an http:// address of this machine is started; others exit 3."""
    url = f"https://127.0.0.1:{closed_port()}"
    monkeypatch.setenv("CHAI_URL", url)
    code, out, err = chai("dashboard")
    assert (code, out) == (3, "")
    assert err == f"chai: Nothing answers at {url}. Start chai on that machine.\n"


def test_dashboard_starts_chai_where_nothing_answers(tmp_path, offline_python):
    """The installed command runs the service at CHAI_URL, printing the setup code,
    until Ctrl+C stops it as it stops `python -m chai`: gracefully, with status 0."""
    url = f"http://127.0.0.1:{closed_port()}"
    process = subprocess.Popen(
        [Path(sys.executable).with_name("chai"), "dashboard", "--database", tmp_path / "w.sqlite"],
        env={
            **{
                name: value
                for name, value in os.environ.items()
                if not name.startswith("CHAI_") or name == "CHAI_HOME"
            },
            "CHAI_URL": url,
            "CHAI_FRONTEND": str(tmp_path),
            "PYTHONPATH": offline_python,
        },
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        deadline = time.monotonic() + 30
        while process.poll() is None and time.monotonic() < deadline:
            try:
                if httpx.get(url + "/health", timeout=1).status_code == 200:
                    break
            except httpx.TransportError:
                time.sleep(0.1)
        assert process.poll() is None, "chai dashboard exited early"
        assert httpx.get(url + "/health", timeout=1).status_code == 200
        assert build.served(tmp_path)
        process.send_signal(signal.SIGINT)
        output, _ = process.communicate(timeout=30)
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
    assert process.returncode == 0
    assert f"Nothing answers at {url}, so chai starts there." in output
    assert "Setup code: " in output
    assert (tmp_path / "w.sqlite").exists()


launcher = test_chai_start.local


def test_background_preparation_probes_use_chai_home(launcher, app, owner_token, clis):
    """The detached service checks both fake CLIs from its private runs folder."""
    run, env = launcher
    claude = clis("claude", {"auth status --json": {"stdout": '{"authMethod":"claude.ai"}'}})
    codex = clis("codex", {"login status": {"stderr": "Logged in using ChatGPT\n"}})
    run("--database", str(app.state.workspace.db.path), PATH=str(claude.parent))
    response = httpx.get(
        env["CHAI_URL"] + "/api/v1/ai",
        headers=owner_token["headers"],
        trust_env=False,
        timeout=20,
    )
    assert response.status_code == 200
    for fake in (claude, codex):
        assert response.json()[fake.name]["state"] == "signed_in"
        assert {Path(call["cwd"]) for call in records(fake)} == {Path(env["CHAI_HOME"]) / "runs"}


def test_only_the_owner_can_detect_harnesses(server, owner_token, clis, tmp_path, caplog, chai):
    """The short-lived owner answer includes only fields reported by the CLIs."""
    address = server["url"] + "/api/v1/ai"
    owner = owner_token["headers"]
    account = "casey@example.org"
    signed_in = {"authMethod": "claude.ai", "email": account, "subscriptionType": "max"}
    claude = clis("claude", {"auth status --json": {"stdout": json.dumps(signed_in)}})
    signed_in = {"login status": {"stderr": "Logged in using ChatGPT\n"}}
    codex = clis("codex", signed_in | {"account/read": shows(account)})
    agy = clis(
        "agy",
        {
            "login --status": {"stdout": f"Signed in as {account} (Google OAuth)."},
            "models": {"stdout": "example-model\tExample model"},
        },
    )
    folder = tmp_path / "codex"
    folder.mkdir()
    (folder / "AGENTS.override.md").write_text("Private synthetic instructions.")
    with httpx.Client(timeout=10) as client:
        denied = client.get(
            address, headers={"Authorization": "Bearer " + os.environ["CHAI_TOKEN"]}
        )
        assert denied.status_code == 403
        assert records(claude) == records(codex) == records(agy) == []
        response = client.get(address, headers=owner)
        assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
        found = response.json()
        assert found["antigravity"]["account"] == account
        assert found["antigravity"]["models"]["example-model"] == "Example model"
        assert found["antigravity"]["startup"] == {"hooks": [], "servers": [], "plugins": []}
        assert found["claude"] == {
            "version": "2.1.354",
            "login_version": account_digest("claude", account),
            "state": "signed_in",
            "auth_method": "claude.ai",
            "account": account,
            "account_unanswered": False,
            "plan": "max",
            "adds_global_instructions": False,
            "models": None,
            "startup": None,
            "cleanup_warning": False,
            "permission": None,
        }
        assert found["codex"] == {
            "version": "0.179.0",
            "login_version": account_digest("codex", account),
            "state": "signed_in",
            "auth_method": "chatgpt",
            "account": account,
            "account_unanswered": False,
            "plan": None,
            "adds_global_instructions": True,
            "models": None,
            "startup": None,
            "cleanup_warning": False,
            "permission": None,
        }
        assert "Private synthetic" not in response.text
        clis("codex", {"login status": {"stderr": "API key configured - sk-synthetic"}})
        (folder / "AGENTS.override.md").write_text("")
        assert client.get(address, headers=owner).json() == found
        assert [item["argv"] for item in records(claude)] == [
            ["--version"],
            ["--restricted", "--safe-mode", "auth", "status", "--json"],
        ]
        assert [item["argv"] for item in records(codex)] == [
            ["--version"],
            ["login", "status", "-c", 'cli_auth_credentials_store="keyring"'],
            [
                "app-server",
                "--disable",
                "plugins",
                "-c",
                "plugins._default.enabled=false",
                *(arg for setting in CODEX_UNTRACKED for arg in ("-c", setting)),
                "-c",
                'cli_auth_credentials_store="keyring"',
            ],
        ]
        fresh = client.get(address, headers=owner, params={"refresh": True})
        assert "login_version" not in fresh.json()["codex"]
        found["codex"].pop("login_version")
        assert fresh.json()["codex"] == found["codex"] | {
            "state": "unsupported_login",
            "auth_method": "api_key",
            "account": None,
            "adds_global_instructions": False,
        }
        assert "sk-synthetic" not in fresh.text
    for name in ("claude", "codex", "antigravity"):
        code, out, err = chai("status", "--harness", name, "--json")
        assert code == 0 and account not in out + err and "adds_global_instructions" not in out
        assert "example-model" not in out + err and "startup" not in out + err
    assert account not in caplog.text and "adds_global_instructions" not in caplog.text


@pytest.mark.parametrize(
    ("answer", "state"),
    [
        (shows("casey@example.org"), None),
        (shows("other@example.org"), "account_changed"),
        # Codex answers, and names nobody.
        (shows(None), "account_changed"),
        ({"result": {"account": None, "requiresOpenaiAuth": True}}, "account_changed"),
        ({"error": {"code": -32601, "message": "Method not found"}}, "account_changed"),
        # Nothing is known of the account, so the next check asks again.
        ({"error": {"code": -32603, "message": "Synthetic"}}, "timeout"),
        ({"result": []}, "timeout"),
        (None, "timeout"),
    ],
)
def test_codex_names_its_account_or_none(clis, answer, state):
    """A single failed answer is neither another account nor a reason to break the page."""
    signed_in = {"login status": {"stderr": "Logged in using ChatGPT\n"}}
    fake = clis("codex", signed_in | ({"account/read": answer} if answer else {}))
    found = detection.probe("codex", details=True)
    assert found["state"] == "signed_in"
    assert found["account_unanswered"] == (state == "timeout")
    assert found["account"] == (EMAIL.search(str(answer)) or [None])[0]
    permission = "a" * 32
    digest = account_digest(permission, "casey@example.org")
    asked = detection.probe("codex", account=digest, permission=permission)
    assert asked["state"] == (state or "signed_in")
    starts = len(records(fake))
    # Where nobody asks for the account, Codex is not started for it.
    assert detection.probe("codex")["state"] == "signed_in"
    assert len(records(fake)) == starts + 1


@pytest.mark.parametrize(
    ("allowed", "shown", "state"),
    [
        ("private", "private", "signed_in"),
        ("private", "work", "account_changed"),
        # A Codex that no longer names one could be in any.
        ("private", None, "account_changed"),
        # A permission from before chai knew the workspace covers the address, as it did.
        (None, "work", "signed_in"),
        (None, None, "signed_in"),
    ],
)
@pytest.mark.parametrize("permission", ["a" * 32, None])
def test_the_same_address_in_another_workspace_is_another_login(
    clis, allowed, shown, state, permission
):
    """Both ways to name the allowed login, and the workspace leaves only as a digest."""
    account = "casey@example.org"
    signed_in = {"login status": {"stderr": "Logged in using ChatGPT\n"}}
    seen = detection.Detection()
    clis("codex", signed_in | {"account/read": shows(account, allowed)})
    seen.programs = {"codex": detection.probe("codex", details=True)}
    assert "private" not in str(seen.programs)
    login = login_id(account, seen.programs["codex"].get("workspace"))
    clis("codex", signed_in | {"account/read": shows(account, shown)})
    expected = account_digest(permission, login) if permission else login
    found = detection.probe("codex", account=expected, permission=permission)
    assert found["state"] == state


def test_a_run_waits_longer_for_the_account_than_the_page(clis, monkeypatch):
    """A first start of Codex can take longer than a page should wait."""
    clis(
        "codex",
        {
            "login status": {"stderr": "Logged in using ChatGPT\n"},
            "account/read": shows("casey@example.org"),
        },
    )
    execute, limits = detection.execute, []

    def timed(argv, env, cwd, prompt, timeout, **options):
        """Note how long Codex's own server may take."""
        if "app-server" in argv:
            limits.append(timeout)
        return execute(argv, env, cwd, prompt, timeout, **options)

    monkeypatch.setattr(detection, "execute", timed)
    detection.probe("codex", details=True)
    assert detection.probe("codex", account="casey@example.org")["state"] == "signed_in"
    assert limits == [5, 30]


def test_detection_expires_and_handles_missing_and_slow_programs(
    app, server, clis, owner_token, monkeypatch, tmp_path
):
    """A missing program or a timeout leaves the other answer and the version intact."""
    address = server["url"] + "/api/v1/ai"
    claude = clis("claude", {"auth status --json": {"stdout": '{"authMethod":"none"}', "exit": 1}})
    clis("codex", {"login status": {"sleep": 30}})
    find = detection.find_cli
    monkeypatch.setattr(detection, "find_cli", lambda name: None if name == "codex" else find(name))
    with httpx.Client(timeout=12, headers=owner_token["headers"]) as client:
        found = client.get(address).json()
        assert found["claude"]["state"] == "signed_out"
        assert found["codex"]["state"] == "not_installed"
        monkeypatch.setattr(detection, "find_cli", find)
        assert client.get(address).json() == found
        app.state.workspace.ai.checked -= 31
        (tmp_path / "codex").mkdir()
        (tmp_path / "codex/AGENTS.md").write_text("Example")
        answer = client.get(address).json()
        assert answer["codex"]["adds_global_instructions"]
        assert answer["codex"]["state"] == "timeout"
        assert answer["codex"]["version"] == "0.179.0"
        assert found["claude"] == answer["claude"] and len(records(claude)) == 4


def test_demo_never_probes_an_account(app, server, clis, owner_token):
    """A demo returns no local account, even to its owner and with a refresh."""
    app.state.workspace.demo = True
    fake = clis(
        "claude",
        {
            "auth status --json": {
                "stdout": '{"authMethod":"claude.ai","email":"example@example.org"}'
            }
        },
    )
    response = httpx.get(
        server["url"] + "/api/v1/ai?refresh=true", headers=owner_token["headers"], timeout=10
    )
    assert response.status_code == 200 and not records(fake)
    assert response.json()["antigravity"]["state"] == "demo"
    assert all(
        cli["account"] is None and cli["state"] == "demo" for cli in response.json().values()
    )


def test_status_names_the_program_checking_jobs(app, server, owner_token, clis, monkeypatch, chai):
    """The job-check account takes priority over an old document preference."""
    monkeypatch.setenv("CHAI_TOKEN", owner_token["token"])
    choose(server, owner_token, "codex")
    clis("claude", {"auth status --json": {"stdout": '{"authMethod":"claude.ai"}'}})
    say_yes(app.state.workspace)
    httpx.patch(
        server["url"] + "/api/v1/matching",
        headers=owner_token["headers"],
        timeout=10,
        json={"expected_version": 0, "provider": "claude", "enabled": True, "daily_limit": 5},
    ).raise_for_status()
    code, out, err = chai("status")
    assert (code, err) == (0, "") and "Claude Code, signed in" in out
