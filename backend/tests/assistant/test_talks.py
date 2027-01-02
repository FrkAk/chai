"""Talks that a harness saves for chai: start, continue, and delete by exact ID only."""

import fcntl
import json
import os
import sys
import time
from types import SimpleNamespace
from uuid import uuid4

import pytest

from assistant.test_preparation_harness import places  # noqa: F401 - a fixture
from chai.ai_runs import AiRun
from chai.assistant import detection, harness, talks
from chai.assistant.cv_run import exchange
from chai.assistant.helper import Helper, run_child
from chai.assistant.talks import Talk
from chai.home import chai_home
from chai.jobs.judging import login_version
from chai.store import chats
from chai.worker import Worker

DATABASE = "chai.sqlite"
HARNESSES = ["claude", "codex", "antigravity"]
STORES = {
    "claude": "claude/projects/-runs-answer/{}.jsonl",
    "codex": "codex/sessions/{}.jsonl",
    "antigravity": ".gemini/antigravity-cli/brain/{}/talk.jsonl",
}
# Each program saves a talk as one line for each message and answers with their number.
FAKE = """
import json, os, shutil, sys, uuid
from pathlib import Path

here, args = Path(sys.argv[0]), sys.argv[1:]
home = Path(os.environ["HOME"])
name = {"agy": "antigravity"}.get(here.name, here.name)
store = json.loads((home / "stores").read_text())[name]
broken = (home / "broken").exists()


def after(flag):
    return args[args.index(flag) + 1] if flag in args else None


def say(**event):
    print(json.dumps(event), flush=True)


if "status" in args or "--status" in args:
    if name == "claude":
        say(authMethod="claude.ai")
    elif name == "codex":
        print("Logged in using ChatGPT", file=sys.stderr)
    else:
        print("Signed in as person@example.org (Google OAuth).")
elif args == ["--version"] or args == ["models"]:
    pass
elif "app-server" in args:
    sys.exit(1)
elif "delete" in args or args[:1] == ["conversations"]:
    identifier = args[-2] if name == "codex" else args[-1]
    with (home / "deleted").open("a") as file:
        print(identifier, file=file)
    if broken:
        sys.exit("The store is busy.")
    path = home / store.format(identifier)
    if not path.exists():
        sys.exit(
            f"Error: no rollout found for thread id {identifier}"
            if name == "codex"
            else f'conversation "{identifier}" not found'
        )
    path.unlink(missing_ok=True)
else:
    old = after("--resume") or after("resume") or after("--conversation")
    identifier = old or after("--session-id") or str(uuid.uuid4())
    path = home / store.format(identifier)
    with (home / "starts").open("a") as file:
        print(json.dumps({"args": args, "env": dict(os.environ)}), file=file)
    if broken:
        sys.exit("The service is busy.")
    if old and not path.exists():
        sys.exit({
            "claude": f"No conversation found with session ID: {old}",
            "codex": f"Error: no rollout found for thread id {old}",
            "antigravity": f'conversation "{old}" not found',
        }[name])
    text = sys.stdin.read()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as file:
        print(json.dumps(text), file=file)
    number = len(path.read_text().splitlines())
    answer = {"number": number}
    if name == "claude":
        other = (home / "other").exists()
        say(type="system", subtype="init", session_id=str(uuid.uuid4()) if other else identifier)
        say(type="result", subtype="success", is_error=False, permission_denials=[],
            structured_output=answer, usage={"input_tokens": 10, "output_tokens": 5})
    elif name == "codex":
        say(type="thread.started", thread_id=identifier)
        say(type="item.completed", item={"type": "agent_message", "text": json.dumps(answer)})
        say(type="turn.completed", usage={"input_tokens": 10 * number, "output_tokens": 5 * number,
                                          "cached_input_tokens": 2 * number})
    else:
        init = {"model": after("--model")} | ({} if old else {"agent": "chai"})
        say(event="init", conversation_id=identifier, init=init)
        say(event="result", result={
            "status": "SUCCESS", "conversation_id": identifier, "structured_output": answer,
            "usage": {"input_tokens": 10 * number, "output_tokens": 5 * number,
                      "cache_read_tokens": 2 * number}})
"""


@pytest.fixture
def programs(places, tmp_path, monkeypatch):  # noqa: F811
    """Three programs that save, continue and delete talks below an invented home folder."""
    folder = tmp_path / "bin"
    folder.mkdir()
    for name in ("claude", "codex", "agy"):
        (folder / name).write_text(f"#!{sys.executable}\n{FAKE}")
        (folder / name).chmod(0o755)
    monkeypatch.setenv("PATH", str(folder))
    (tmp_path / "stores").write_text(json.dumps(STORES))

    def run(name, talk=None, sent=None):
        """Send one message."""
        login = harness.preflight(name)
        if name == "antigravity":
            info = detection.probe(name, details=True)
            login = harness.preflight(
                name, permission="id", account_digest=login_version("id", info)
            )
        for old in places["run_dir"].rglob("*.md"):
            old.unlink()
        for old in sorted(places["run_dir"].rglob("*"), reverse=True):
            old.rmdir()
        return harness.run(
            name,
            prompt="One message",
            login=login,
            stream_only=True,
            talk=talk,
            on_text=print if sent else None,
            on_sent=sent,
            **places,
        )

    def saved(name, identifier):
        """Where the program keeps this talk."""
        return tmp_path / STORES[name].format(identifier)

    def lines(name):
        """What the programs noted about their starts or deletions."""
        path = tmp_path / name
        return path.read_text().splitlines() if path.exists() else []

    return SimpleNamespace(
        run=run,
        saved=saved,
        starts=lambda: [json.loads(line) for line in lines("starts")],
        deleted=lambda: lines("deleted"),
        broken=tmp_path / "broken",
        other=tmp_path / "other",
    )


def record(name, identifier):
    """The private file that lets chai delete this talk."""
    return chai_home() / f"{name}-{identifier}.pending"


def begin(programs, name, database=DATABASE):
    """A saved talk with one message."""
    talk = Talk(database)
    assert programs.run(name, talk).outcome == "success"
    return talk.id


@pytest.mark.parametrize("name", HARNESSES)
def test_a_talk_goes_on_by_its_id_and_counts_each_message_once(programs, name):
    """The harness remembers. Codex and Antigravity report a sum, Claude Code one message."""
    told, sent = [], []
    first = Talk(DATABASE, tell=lambda talk: told.append((talk.id, talk.used)))
    assert programs.run(name, first, lambda: sent.append(1)).proposal == {"number": 1}
    assert told[0] == (first.id, None) and record(name, first.id).exists()
    assert record(name, first.id).stat().st_mode & 0o777 == 0o600

    second = Talk(DATABASE, first.id, first.used)
    result = programs.run(name, second, lambda: sent.append(1))
    assert result.proposal == {"number": 2} and sent == [1, 1]
    assert (result.usage["input_tokens"], result.usage["output_tokens"]) == (10, 5)
    if name != "claude":
        assert told[-1][1]["input_tokens"] == 10 and second.used["input_tokens"] == 20
    assert programs.saved(name, first.id).exists() and not programs.deleted()

    start, later = programs.starts()
    options = {
        "claude": (["--session-id", first.id], ["--resume", first.id]),
        "codex": (["--no-subagents"], ["resume", first.id, "-"]),
        "antigravity": (["--agent", "chai"], ["--conversation", first.id]),
    }[name]
    for run, option in zip((start, later), options, strict=True):
        assert " ".join(option) in " ".join(run["args"])
        assert not {"--no-session-persistence", "--ephemeral"} & set(run["args"])
        assert "CLAUDE_CODE_SKIP_PROMPT_HISTORY" not in run["env"]
        if name == "claude":
            assert run["env"]["CLAUDE_CODE_DISABLE_ATTACHMENTS"] == "1"
            assert run["args"][run["args"].index("--tools") + 1] == ""
    if name == "codex":
        assert "--no-subagents" not in later["args"] and "agents.enabled=false" in later["args"]


@pytest.mark.parametrize("name", HARNESSES)
def test_only_a_missing_talk_counts_as_gone(programs, name):
    """Another error must not start a second talk, and a refused message was not sent."""
    sent = []
    gone = programs.run(name, Talk(DATABASE, str(uuid4())), lambda: sent.append(1))
    assert gone.outcome == "session_gone" and not sent
    identifier = begin(programs, name)
    programs.broken.touch()
    assert programs.run(name, Talk(DATABASE, identifier)).outcome == "failed"


def test_a_talk_needs_a_complete_id():
    """A shortened ID could match more than one talk."""
    for identifier in ("", "0000", "last", f"{uuid4()}*"):
        with pytest.raises(ValueError):
            Talk(DATABASE, identifier)


@pytest.mark.parametrize("name", HARNESSES)
def test_the_clean_up_deletes_only_what_no_chat_names_and_no_run_uses(programs, name):
    """A talk chai did not start has no record, so nothing ever looks at it."""
    kept, old, used = (begin(programs, name) for _ in range(3))
    stranger = programs.saved(name, uuid4())
    stranger.parent.mkdir(exist_ok=True)
    stranger.touch()
    with record(name, used).open() as live:
        fcntl.flock(live, fcntl.LOCK_EX)
        talks.sweep(lambda: {kept}, DATABASE)
    # A chat took this one over while the clean-up was looking.
    taken = begin(programs, name)
    looks = iter([{kept, used}, {kept, used, taken}, {kept, used, taken}])
    talks.sweep(lambda: next(looks), DATABASE)
    assert programs.saved(name, taken).exists()
    assert not programs.saved(name, old).exists() and not record(name, old).exists()
    for identifier in (kept, used):
        assert programs.saved(name, identifier).exists() and record(name, identifier).exists()
    assert stranger.exists()
    if name != "claude":
        assert programs.deleted() == [old]


def test_a_talk_of_another_database_stays(programs):
    """Two workspaces can share the Chai folder. A record without a name is from a run alone."""
    theirs, ours = begin(programs, "codex", "other.sqlite"), begin(programs, "codex")
    left = str(uuid4())
    talks.remember("codex", left).close()
    talks.sweep(set, DATABASE)
    assert sorted(programs.deleted()) == sorted([ours, left])
    assert programs.saved("codex", theirs).exists() and record("codex", theirs).exists()


def test_a_continued_talk_follows_a_database_with_another_name(programs):
    """Otherwise nothing would ever delete it."""
    identifier = begin(programs, "codex", "a much longer name.sqlite")
    assert programs.run("codex", Talk(DATABASE, identifier)).outcome == "success"
    talks.sweep(set, "a much longer name.sqlite")
    assert programs.saved("codex", identifier).exists()
    talks.sweep(set, DATABASE)
    assert not programs.saved("codex", identifier).exists()


def test_one_bad_record_does_not_stop_the_others(programs):
    """The one that the clean-up meets first is bad. Its error comes after the others are gone."""
    record("claude", uuid4()).mkdir()
    for _ in range(2):
        begin(programs, "claude")
    bad, good = (path for path in chai_home().glob("*.pending") if path.is_file())
    bad.chmod(0)
    with pytest.raises(PermissionError):
        talks.sweep(set, DATABASE)
    assert bad.exists() and not good.exists()


def test_an_answer_from_another_talk_is_refused(programs):
    """The ID that chai asked for is the only one it can continue or delete."""
    identifier = begin(programs, "claude")
    programs.other.touch()
    sent = []
    for talk in (Talk(DATABASE), Talk(DATABASE, identifier)):
        assert programs.run("claude", talk, lambda: sent.append(1)).outcome == "failed"
    assert not sent


def test_a_talk_takes_no_other_id(programs):
    """The runners leave this check to the talk."""
    talk = Talk(DATABASE, str(uuid4()))
    with pytest.raises(ValueError):
        talk.claim("codex", str(uuid4()))
    assert not list(chai_home().glob("*.pending"))


def test_claude_code_loses_one_regular_file_and_its_own_folder(programs, tmp_path):
    """Links, other names and a link in place of a project stay as they are."""
    identifier = begin(programs, "claude")
    project = programs.saved("claude", identifier).parent
    (project / identifier).mkdir()
    (project / identifier / "part").touch()
    (project / f"{identifier}.jsonl.bak").touch()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / f"{identifier}.jsonl").touch()
    (project.parent / "linked").symlink_to(outside)
    other = project.parent / "other"
    other.mkdir()
    (other / f"{identifier}.jsonl").symlink_to(outside / f"{identifier}.jsonl")
    talks.sweep(set, DATABASE)
    assert [path.name for path in project.iterdir()] == [f"{identifier}.jsonl.bak"]
    assert (outside / f"{identifier}.jsonl").exists()
    assert (other / f"{identifier}.jsonl").is_symlink()


@pytest.mark.parametrize("name", ["codex", "antigravity"])
def test_a_failed_deletion_is_noticed_and_tried_again_later(programs, name):
    """The notice stays until the talk is gone. A busy program is not started again at once."""
    identifier = begin(programs, name)
    programs.broken.touch()
    talks.sweep(set, DATABASE)
    talks.sweep(set, DATABASE)
    assert programs.deleted() == [identifier] and record(name, identifier).exists()
    for other in HARNESSES:
        assert detection.probe(other, details=True)["cleanup_warning"] == (other == name)
    programs.broken.unlink()
    begin(programs, name)  # a good run does not hide the notice
    assert detection.probe(name, details=True)["cleanup_warning"]
    os.utime(record(name, identifier))  # the hour is over
    talks.sweep(set, DATABASE)
    assert not record(name, identifier).exists()
    assert not detection.probe(name, details=True)["cleanup_warning"]


@pytest.mark.parametrize("name", HARNESSES)
def test_a_talk_that_the_harness_already_lost_counts_as_deleted(programs, name):
    """Otherwise its record and the notice would stay for good."""
    identifier = begin(programs, name)
    programs.saved(name, identifier).unlink()
    talks.sweep(set, DATABASE)
    assert not record(name, identifier).exists()
    assert not detection.probe(name, details=True)["cleanup_warning"]


@pytest.mark.parametrize("name", ["claude", "codex"])
async def test_the_service_learns_the_id_before_the_answer(programs, workspace, name):
    """The child reports the ID while it still holds the talk, and then what the talk used."""
    told = []

    def on_talk(talk):
        """Look from another process, as the clean-up does."""
        with record(name, talk["id"]).open() as file:
            try:
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                told.append(talk)

    async def check(ready):
        """The permission holds."""

    data = {"provider": name, "account": None, "model": None, "effort": None, "sent": "Hello"}
    data |= {"profile_chat": True, "talk": {"database": DATABASE}}
    (chai_home() / "runs/answer").mkdir(parents=True)
    helper = Helper(workspace)
    run = AiRun(purpose="chat", program=name, model="sample", effort=None)
    async with run_child(name, json.dumps(data).encode(), "answer") as child:
        reply = await exchange(child, check, helper, run, on_talk=on_talk)
    assert reply["proposal"] == {"number": 1} and told[0]["used"] is None
    assert {talk["id"] for talk in told} == {told[0]["id"]}
    assert programs.saved(name, told[0]["id"]).exists()
    used = json.loads(workspace.db.one("SELECT data FROM settings WHERE key='ai_usage'")["data"])
    [hour] = used["hours"].values()
    assert hour["chat"][name]["input_tokens"] == 10


def test_the_worker_deletes_a_talk_once_its_chat_forgets_it(programs, workspace):
    """Delete, restore and hiding need no deletion of their own. Another server does nothing."""
    identifier = begin(programs, "claude", talks.database_name(workspace.db))
    with workspace.db.transaction() as conn:
        chats.save_settings(conn, None, {"talk": {"id": identifier}})
    workspace.maintenance = False
    workspace.helper = Helper(workspace)
    worker = Worker(workspace, discovery=object())
    worker._forget_talks()
    assert programs.saved("claude", identifier).exists()
    with workspace.db.transaction() as conn:
        chats.clear(conn, None, chats.current(conn, None)["version"])
    workspace.helper = None
    worker._forget_talks()
    assert programs.saved("claude", identifier).exists()
    workspace.helper = Helper(workspace)
    worker._forget_talks()
    assert not programs.saved("claude", identifier).exists()


def test_a_good_run_keeps_the_notice_of_a_failed_deletion(programs):
    """Also when nothing tried again yet, or when the time to try again has come."""
    left, old = str(uuid4()), begin(programs, "codex")
    programs.broken.touch()
    talks.finish("codex", left, talks.remember("codex", left), lambda: False)
    programs.broken.unlink()
    begin(programs, "codex")
    assert detection.probe("codex", details=True)["cleanup_warning"]
    record("codex", left).unlink()
    programs.broken.touch()
    talks.sweep(set, DATABASE)
    programs.broken.unlink()
    soon = time.time() + 0.05
    os.utime(record("codex", old), (soon, soon))
    begin(programs, "codex")
    assert time.time() > soon and record("codex", old).exists()
    assert detection.probe("codex", details=True)["cleanup_warning"]


def test_the_log_names_a_lasting_error_once_and_no_id(programs, workspace, caplog):
    """The path of a record holds the ID of a talk."""
    identifier = begin(programs, "claude")
    record("claude", identifier).chmod(0)
    workspace.maintenance = False
    workspace.helper = Helper(workspace)
    worker = Worker(workspace, discovery=object())
    for _ in range(3):
        worker._forget_talks()
    assert caplog.text.count("PermissionError") == 1 and identifier not in caplog.text
