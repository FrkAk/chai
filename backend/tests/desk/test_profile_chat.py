"""One Profile conversation with local stand-ins for all three harnesses."""

import asyncio
import json
from types import SimpleNamespace

import pytest

from assistant import test_answer
from assistant.test_cv_run import ACCOUNT, CODEX, LOGIN
from assistant.test_helper import until
from assistant.test_preparation_harness import items
from career.test_profile_chat import heard, turn
from career.test_profile_decisions import change as proposal, propose
from chai.actors import OWNER, acting_as
from chai.assistant import answer
from chai.career import EntryUpdate, HighlightUpdate, ProfileUpdate
from chai.career.profile_changes import checked
from chai.desk import profile_chat
from chai.errors import DomainError
from chai.store import chats
from chai.store.operations import enter_recovery
from cli import test_match
from cli.test_match import antigravity, claude, claude_error, clis, codex, counted  # noqa: F401
from jobs.test_verdicts import LOOKING_FOR, RULED_OUT, add_job, describe, stored
from preparation_fixtures import career_entry, highlight, review

answering = test_answer.page


@pytest.fixture
def page(answering):
    """The owner allowed each harness before the talk."""
    test_answer.say_yes(answering.ws, test_match.ACCOUNT)
    return answering


ITEM = {
    "kind": "skill",
    "text": "SQL",
    "heading": None,
    "organization": None,
    "place": None,
    "start": None,
    "end": None,
    "ongoing": None,
}
CHANGE = {"quotes": [{"message": 1, "text": "SQL"}], "from": [], "into": [ITEM], "where": None}
REPLY = {"changes": [CHANGE], "reply": "Which project?", "question": None}


def codex_cli(page, answer, scenario="profile"):
    """Codex with its own server for the account and an ordinary run for each message."""
    page.clis("codex", answer, login=CODEX | {"workspace": "workspace-1"})
    program = page.clis.folder / "codex"
    run = program.read_text()
    test_answer.server(page, scenario)
    chosen = "server if '--forced-login-method' in sys.argv else run"
    program.write_text(
        f"{run.splitlines()[0]}\nimport sys\n"
        f"server, run = {program.read_text()!r}, {run!r}\nexec({chosen})\n"
    )
    page.ws.db.execute("""INSERT OR REPLACE INTO settings VALUES('preparation',
        '{"models":{"codex":"sample"},"efforts":{"codex":"low"}}',1,'now')""")


async def shown(page, provider="claude", version=0, text="I use SQL."):
    """Build the send request from exactly what the service displayed."""
    body = SimpleNamespace(provider=provider, text=text, expected_version=version)
    with acting_as(OWNER):
        seen = await profile_chat.preview(page.ws, body, page.request)
    body.account, body.digest = seen["account"], seen["digest"]
    return seen, body


async def send(page, body):
    """Send as the owner and leave the run to the service."""
    with acting_as(OWNER):
        return await profile_chat.send(page.ws, body, page.request)


async def finished(page):
    """Wait for all tasks and read only this conversation."""
    async with asyncio.timeout(15):
        await asyncio.gather(*page.ws.helper.answers.values())
    with page.ws.db.connect() as conn:
        return chats.messages(conn, None)[-1]


@pytest.mark.parametrize("program", ["claude", "antigravity", "codex"])
async def test_only_the_preview_goes_and_a_new_fact_does_not_need_another_yes(page, program):
    """Send privately, retain the exact proposal, count it and allow the next turn."""
    if program == "codex":
        codex_cli(page, codex(REPLY))
    else:
        page.clis(program, (claude if program == "claude" else antigravity)(REPLY))
    yes = page.ws.get_settings("harnesses")["data"]
    page.ws.set_settings("harnesses", {})
    seen, body = await shown(page, program)
    assert not seen["allowed"] and not seen["code"]
    with pytest.raises(DomainError, match="Allow"):
        await send(page, body)
    page.ws.set_settings("harnesses", yes)
    await send(page, body)
    reply = await finished(page)
    assert reply["state"] == "complete", dict(reply)
    parts = json.loads(reply["parts"])
    assert parts[0]["kind"] == "sources"
    assert parts[1]["into"] == [ITEM]
    (run,) = page.clis.runs(program)
    assert run["prompt"].endswith(seen["sent"])
    assert counted(page.ws, "chat")[program]["runs"] == 1
    career_entry(page.ws.career, "Mechanic")
    again, _ = await shown(page, program, 2, "More?")
    assert again["allowed"] and again["continues"]
    assert "Mechanic" in again["sent"] and "2 Person: More?" in again["sent"]
    assert "I use SQL." not in again["sent"] and "You are chai" not in again["sent"]


@pytest.mark.parametrize("labels", [[], ["S1"]])
async def test_an_invalid_change_gets_one_retry_then_only_the_reply(page, labels):
    """A missing destination cannot create an orphan or leak a rejected proposal."""
    career_entry(page.ws.career, "Developer", skills=["SQL"])
    change = CHANGE | {"from": labels, "into": [ITEM | {"kind": "fact"}]}
    page.clis("claude", claude(REPLY | {"changes": [change]}))
    seen, body = await shown(page)
    await send(page, body)
    reply = await finished(page)
    first, second = page.clis.runs("claude")
    assert first["prompt"] == seen["sent"] and second["argv"].count("--resume") == 1
    assert second["prompt"] == profile_chat.AGAIN.format(number=1)
    assert counted(page.ws, "chat")["claude"]["runs"] == 2
    assert reply["as_sent"] == REPLY["reply"] and "left out" in reply["text"]
    assert [p["kind"] for p in json.loads(reply["parts"])] == ["sources", "omitted"]


@pytest.mark.parametrize("change", ["title", "skill", "order", "check", "hide", "chat", "retry"])
async def test_an_answer_survives_changes_after_delivery(page, monkeypatch, change):
    """Keep the original reply, but only repeat it if its sources are still shared."""
    from chai.career.profile_decisions import compare, save

    ws = page.ws
    job = career_entry(ws.career, "Mechanic", skills=["Lathe", "Milling"])
    if change == "check":
        describe(ws.preferences, "looking_for", 0, LOOKING_FOR)
        describe(ws.preferences, "ruled_out", 0, RULED_OUT)
    propose(ws, proposal(["E1"]))
    delivered = chats.delivered

    def during_answer(*args):
        """Change the workspace at the receipt, before the service accepts the answer."""
        delivered(*args)
        if change == "check":
            stored(ws, add_job(ws, "Assistant"), "maybe")
        elif change == "hide":
            review(ws.career, "entry", ws.career.get_entry(job), "hidden", True)
        elif change == "chat":
            decision = ws, page.request, "a", 0
            save(*decision, compare(*decision)["digest"])
        else:
            edit = {
                "title": {"title": "Technician"},
                "retry": {"title": "Technician"},
                "skill": {"skills": ["Lathe", "Milling", "Turning"]},
                "order": {"skills": ["Milling", "Lathe"]},
            }[change]
            ws.career.update_entry(job, EntryUpdate(expected_version=2, **edit))

    monkeypatch.setattr(chats, "delivered", during_answer)
    changes = [CHANGE | {"from": ["S99"]}] if change == "retry" else []
    page.clis("claude", claude(REPLY | {"changes": changes}))
    seen, body = await shown(page, version=2)
    assert seen["continues"]
    await send(page, body)
    reply = await finished(page)
    assert reply["state"] == "complete", reply["code"]
    assert reply["as_sent"] == REPLY["reply"] and REPLY["reply"] in reply["text"]
    assert len(page.clis.runs("claude")) == 1
    again, _ = await shown(page, version=5 if change == "chat" else 4, text="What do you mean?")
    assert again["continues"] == bool(saved(page)) == (change != "hide")
    if change == "check":
        assert "Assistant" in again["sent"] and "Assistant" not in seen["sent"]


async def test_a_change_during_search_blocks_the_next_send_but_keeps_history(
    app, page, monkeypatch
):
    """Rebuilding after the web step still needs the exact material of the preview."""
    turn(app, "earlier")
    page.clis("claude", claude(REPLY | {"reply": "<search/>", "changes": []}))

    async def search(*args):
        """Change the material after the first delivery and return a public finding."""
        career_entry(page.ws.career, "Mechanic")
        return ["https://example.org/work\nWork on pumps."]

    monkeypatch.setattr(profile_chat.profile_web, "search", search)
    _, body = await shown(page, version=2)
    await send(page, body)
    reply = await finished(page)
    assert reply["code"] == "material_changed" and len(page.clis.runs("claude")) == 1
    again, _ = await shown(page, version=4, text="What else?")
    assert again["continues"] and "Mechanic" in again["sent"]
    assert "Answer earlier" in heard(app)


@pytest.mark.parametrize("end", ["stop", "search"])
async def test_ask_first_after_a_stopped_answer_ends_the_talk(page, monkeypatch, end):
    """The harness has the entry from the message whose answer stopped."""
    entry = career_entry(page.ws.career, "Mechanic")

    def close():
        """The person wants to be asked before this entry goes."""
        with acting_as(OWNER):
            review(page.ws.career, "entry", page.ws.career.get_entry(entry), "ask", True)

    async def search(*args):
        """Close the entry before the second send."""
        close()
        return ["No results."]

    monkeypatch.setattr(profile_chat.profile_web, "search", search)
    searching = claude(REPLY | {"reply": "<search/>", "changes": []})
    page.clis("claude", {"hang": True} if end == "stop" else searching)
    _, body = await shown(page)
    started = await send(page, body)
    if end == "stop":
        await asyncio.to_thread(until, lambda: bool(saved(page)))
        with acting_as(OWNER):
            profile_chat.stop(page.ws, started["message_id"], 1, page.request)
    assert (await finished(page))["state"] == "stopped"
    (old,) = saved(page)
    if end == "stop":
        close()
    page.clis("claude", claude(REPLY | {"changes": []}))
    await say(page, "More?")
    first, last = page.clis.runs("claude")
    assert "Mechanic" in first["prompt"] and old in first["argv"]
    assert "Mechanic" not in last["prompt"] and old not in last["argv"]


async def test_a_codex_talk_goes_on_with_another_model(page):
    """Codex then warns with every message. Any other warning still ends the run."""
    codex_cli(page, codex(REPLY))
    await say(page, "I use SQL.", "codex")
    (talk,) = saved(page)
    warning = {
        "type": "error",
        "severity": "warning",
        "message": "This session was recorded with model `sample` but is resuming with `other`. "
        "Consider switching back to `sample` as it may affect Codex performance.",
    }
    for message, code in ((warning["message"], None), ("Another warning.", "codex_warning")):
        reply = codex(REPLY)
        reply["stdout"].insert(2, items(warning | {"message": message})[2])
        codex_cli(page, reply)
        page.ws.db.execute("""UPDATE settings SET data='{"models":{"codex":"other"}}'
            WHERE key='preparation'""")
        assert (await say(page, "More?" + message, "codex"))["code"] == code
        assert talk in page.clis.runs("codex")[-1]["argv"]
    assert "other" in page.clis.runs("codex")[-1]["argv"]


async def test_another_model_of_antigravity_starts_a_new_talk(page):
    """Nobody knows which model it uses when a talk goes on, so the same message goes as a first one."""
    page.clis("antigravity", antigravity(REPLY | {"changes": []}))
    await say(page, "I use SQL.", "antigravity")
    (old,) = saved(page)
    seen, _ = await shown(page, "antigravity", 2, "More?")
    assert seen["continues"]
    model = "gemini-4-hydrogen-low"
    page.ws.db.execute(
        "INSERT OR REPLACE INTO settings VALUES('preparation',?,1,'now')",
        (json.dumps({"models": {"antigravity": model}}),),
    )
    page.clis("antigravity", antigravity(REPLY | {"changes": []}, model))
    assert (await say(page, "More?", "antigravity"))["state"] == "complete"
    run = page.clis.runs("antigravity")[-1]
    assert old not in run["argv"] and "1 Person: More?" in run["prompt"]
    assert conversation(page)["new_talk"] == 3 and old not in saved(page)


async def say(page, text, program="claude"):
    """Send one more message and return the finished answer."""
    with acting_as(OWNER):
        version = profile_chat.read(page.ws, page.request)["version"]
    _, body = await shown(page, program, version, text)
    await send(page, body)
    return await finished(page)


def saved(page):
    """The talks that the clean-up leaves alone."""
    return chats.talks(page.ws.db) - {None}


def conversation(page):
    """What the page reads."""
    with acting_as(OWNER):
        return profile_chat.read(page.ws, page.request)


async def test_words_from_an_earlier_message_still_prove_a_change(page):
    """The numbers count the person's messages in this talk, and the harness has them all."""
    page.clis("claude", claude(REPLY | {"changes": []}))
    await say(page, "I use SQL.")
    kept = saved(page)
    page.clis("claude", claude(REPLY))
    reply = await say(page, "Yes, daily.")
    assert [p["kind"] for p in json.loads(reply["parts"])] == ["sources", "change"]
    assert conversation(page)["new_talk"] is None and len(page.clis.runs("claude")) == 2
    assert saved(page) == kept and len(kept) == 1


@pytest.mark.parametrize("program", ["claude", "codex"])
async def test_a_talk_that_the_harness_lost_starts_again_once(page, program):
    """The same message goes as a first one, counts as sent once, and old numbers prove nothing."""
    answers = {"claude": claude, "codex": codex}
    page.clis(program, answers[program](REPLY))
    if program == "codex":
        codex_cli(page, codex(REPLY))
    await say(page, "I use SQL.", program)
    (old,) = saved(page)
    lost = (page.clis.folder / program).with_suffix(".gone")
    lost.touch()
    delivered = []
    release = chats.release

    def count(conn, *args):
        """Look at the message each time it may go."""
        release(conn, *args)
        delivered.append(chats.messages(conn, None)[-2]["delivered"])

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(chats, "release", count)
        reply = await say(page, "More?", program)
    # The lost talk took nothing. The new one is asked again for its unusable quote, and is lost too.
    _, asked, fresh, again = page.clis.runs(program)
    assert delivered == [0, 0, 1]
    assert old in asked["argv"] and old not in fresh["argv"] and old not in again["argv"]
    assert "You are chai" in fresh["prompt"] and "1 Person: More?" in fresh["prompt"]
    assert "I use SQL." not in fresh["prompt"]
    assert reply["state"] == "failed" and reply["code"] == "session_gone"
    talk = conversation(page)
    assert talk["new_talk"] == 3 and talk["messages"][2]["delivered"]
    assert old not in saved(page) and len(saved(page)) == 1
    assert counted(page.ws, "chat")[program]["runs"] == 2
    lost.unlink()
    reply = await say(page, "Still there?", program)
    assert reply["state"] == "complete" and "left out" in reply["text"]


async def test_another_error_does_not_start_a_second_talk(page):
    """A busy service says nothing about the talk."""
    page.clis("claude", claude(REPLY))
    await say(page, "I use SQL.")
    kept = saved(page)
    page.clis("claude", claude_error(500))
    reply = await say(page, "More?")
    assert reply["state"] == "failed" and len(page.clis.runs("claude")) == 2
    assert saved(page) == kept


@pytest.mark.parametrize("change", ["harness", "account", "delete", "restore", "0.1.4"])
async def test_a_new_talk_knows_nothing_of_the_old_one(page, change):
    """The old talk loses its name in the chat, and the clean-up deletes what no chat names."""
    from chai.career.profile_decisions import compare, save

    page.clis("claude", claude(REPLY))
    first = await say(page, "I use SQL.")
    old = saved(page)
    assert len(old) == 1
    program = "claude"
    if change == "harness":
        program = "antigravity"
        page.clis(program, antigravity(REPLY | {"changes": []}))
    elif change == "account":
        test_answer.say_yes(page.ws)
        page.clis("claude", claude(REPLY), login=LOGIN)
    elif change == "delete":
        with acting_as(OWNER):
            profile_chat.clear(page.ws, conversation(page)["version"], page.request)
        assert not saved(page)
    elif change == "restore":
        with page.ws.db.transaction() as conn:
            enter_recovery(conn, "restore")
        assert not saved(page)
        return
    else:
        with page.ws.db.transaction() as conn:
            chats.end_talks(conn)
        with acting_as(OWNER):
            decision = page.ws, page.request, first["id"], 0
            save(*decision, compare(*decision)["digest"])
    seen, _ = await shown(page, program, conversation(page)["version"], "More?")
    assert not seen["continues"] and "1 Person: More?" in seen["sent"]
    # Looking is no change. The old talk goes on if the person returns to it.
    assert saved(page) == (old if change in ("harness", "account") else set())
    assert (await say(page, "More?", program))["state"] == "complete"
    talk = conversation(page)
    assert talk["new_talk"] == (None if change == "delete" else 3)
    assert len(talk["messages"]) == (2 if change == "delete" else 4)
    assert len(saved(page)) == 1 and not old & saved(page)


async def test_each_message_of_a_codex_talk_counts_its_own_tokens(page):
    """Codex reports the sum of the whole talk, so chai keeps what it was before."""

    def total(number):
        """An answer after this many equal messages."""
        lines = codex(REPLY | {"changes": []})["stdout"]
        usage = {"input_tokens": 10 * number, "cached_input_tokens": 0, "output_tokens": number}
        return {"stdout": [*lines[:-1], json.dumps({"type": "turn.completed", "usage": usage})]}

    codex_cli(page, total(1))
    for number in (1, 2, 3):
        page.clis("codex", total(number), login=CODEX | {"workspace": "workspace-1"})
        await say(page, f"Message {number}", "codex")
        assert counted(page.ws, "chat")["codex"]["input_tokens"] == 10 * number


@pytest.mark.parametrize("program", ["claude", "codex"])
async def test_a_comparison_is_no_part_of_the_talk(page, program):
    """It is allowed once, saves nothing, and its words prove nothing later."""
    career_entry(page.ws.career, "Mechanic", skills=["Lathe"])
    page.clis("claude", claude(REPLY | {"changes": []}))
    if program == "codex":
        codex_cli(page, codex(REPLY))
    await say(page, "I use SQL.")
    kept = saved(page)
    body = SimpleNamespace(
        provider=program, text="Group my skills.", expected_version=2, group_skills=True
    )
    with acting_as(OWNER):
        seen = await profile_chat.preview(page.ws, body, page.request)
    assert not seen["continues"]
    body.account, body.digest, body.allow = seen["account"], seen["digest"], True
    await send(page, body)
    assert (await finished(page))["state"] == "complete"
    if program == "claude":
        assert "--no-session-persistence" in page.clis.runs("claude")[-1]["argv"]
    else:
        assert not page.clis.runs("codex")
    assert saved(page) == kept
    after, _ = await shown(page, version=4, text="More?")
    assert after["continues"] and "2 Person: More?" in after["sent"]


async def test_taking_the_yes_back_during_a_search_blocks_the_next_send(page, monkeypatch):
    """The first text has gone. The one with the pages it asked for does not."""
    page.clis("claude", claude(REPLY | {"reply": "<search/>", "changes": []}))

    async def search(*args):
        """Take the yes back while the search runs."""
        page.ws.set_settings("harnesses", {})
        return ["https://example.org/work\nWork on pumps."]

    monkeypatch.setattr(profile_chat.profile_web, "search", search)
    _, body = await shown(page)
    await send(page, body)
    reply = await finished(page)
    assert reply["code"] == "material_changed" and len(page.clis.runs("claude")) == 1


async def test_an_edit_during_the_answer_still_requires_a_fresh_comparison(app, page, monkeypatch):
    """Both kinds of proposal must be compared against the latest records before saving."""
    from chai.career import profile_decisions, profile_organization

    ws = page.ws
    job = career_entry(ws.career, "Mechanic")
    fact = highlight(ws.career, job, "Fixed pumps")
    turn(app, "earlier")
    delivered = chats.delivered

    def edit(*args):
        """Change both targets after the original prompt has gone."""
        delivered(*args)
        ws.career.update_entry(job, EntryUpdate(expected_version=2, title="Technician"))
        ws.career.update_highlight(fact, HighlightUpdate(expected_version=2, text="Fixed engines"))

    monkeypatch.setattr(chats, "delivered", edit)
    entry = CHANGE | {
        "quotes": [],
        "from": ["E1"],
        "into": [ITEM | {"kind": "entry", "text": "Engineer"}],
    }
    organization = {
        "entries": [],
        "skills": [],
        "hide": [],
        "quotes": [],
        "facts": [{"source": "F1", "to": "E1", "text": "Repaired pumps"}],
    }
    page.clis("claude", claude(REPLY | {"changes": [entry], "organization": organization}))
    _, body = await shown(page, version=2)
    await send(page, body)
    reply = await finished(page)
    assert reply["state"] == "complete", reply["code"]
    talk = ws, page.request, reply["id"]
    with acting_as(OWNER):
        plan = profile_decisions.compare(*talk, 0)
        other = profile_organization.decide(*talk)
        assert plan["before"]["entries"][job]["title"] == "Technician"
        assert other["before"][job]["facts"][fact]["text"] == "Fixed engines"
        ws.career.update_entry(job, EntryUpdate(expected_version=3, title="Supervisor"))
        with pytest.raises(DomainError, match="changed"):
            profile_decisions.save(*talk, 0, plan["digest"])
        with pytest.raises(DomainError, match="changed"):
            profile_organization.decide(*talk, other["digest"])
        assert ws.career.get_entry(job)["title"] == "Supervisor"
        assert ws.career.get_highlight(fact)["text"] == "Fixed engines"


@pytest.mark.parametrize("end", ["stop", "pause", "timeout"])
async def test_a_waiting_run_stops_without_a_retry_or_a_late_change(app, page, end, monkeypatch):
    """Stop, pause and timeout each end the child without an answer."""
    page.clis("claude", {"hang": True})
    turn(app, "earlier")
    before, body = await shown(page, version=2)
    if end == "timeout":
        monkeypatch.setattr(answer, "TIMEOUT", 3)
    results = await asyncio.gather(send(page, body), send(page, body), return_exceptions=True)
    (failed,) = [r for r in results if isinstance(r, DomainError)]
    assert failed.status == 409
    (started,) = [r for r in results if isinstance(r, dict)]
    await asyncio.to_thread(until, lambda: bool(page.clis.runs("claude")))
    if end == "stop":
        with acting_as(OWNER):
            profile_chat.stop(page.ws, started["message_id"], 3, page.request)
    elif end == "pause":
        page.ws.discovery.set_automation(True)
    reply = await finished(page)
    assert reply["state"] == ("stopped" if end == "stop" else "failed")
    if end != "stop":
        assert reply["code"] == ("automation_paused" if end == "pause" else "timeout")
    assert len(page.clis.runs("claude")) == 1 and not reply["text"]
    page.ws.discovery.set_automation(False)
    again, _ = await shown(page, version=4, text="What else?")
    assert again["continues"] and "Answer earlier" in heard(app)
    # Nobody knows what the harness kept of a turn that broke off, so the profile goes again.
    assert "their profile now" in again["sent"] and "their profile now" not in before["sent"]


async def test_changed_material_and_account_cannot_use_an_old_preview(page):
    """A send covers just the copy and the account of its preview."""
    page.clis("claude", claude(REPLY), login=LOGIN)
    test_answer.say_yes(page.ws)
    _, body = await shown(page)
    career_entry(page.ws.career, "Mechanic")
    with pytest.raises(DomainError, match="changed"):
        await send(page, body)
    _, body = await shown(page)
    login = {"stdout": [LOGIN["stdout"][0].replace(ACCOUNT, "other@example.org")]}
    page.clis("claude", claude(REPLY), login=login)
    await send(page, body)
    assert (await finished(page))["code"] == "account_changed"
    assert not page.clis.runs("claude")
    assert not (await shown(page, version=2))[0]["allowed"]


@pytest.mark.parametrize(
    "bad",
    [
        {"quotes": [{"message": 2, "text": "SQL"}]},
        {"quotes": [{"message": 1, "text": "Python"}]},
        {"from": ["S1", "S1"]},
        {"from": ["E1"]},
        {"from": ["S9"]},
        {"into": []},
        *(
            {"into": [ITEM | {"kind": "entry", "start": date}]}
            for date in ("2024-02-01", "2024-13")
        ),
        {"into": [ITEM | {"place": "Bonn"}]},
        {"into": [ITEM | {"kind": "wish", "heading": "Tools"}]},
        {"into": [ITEM | {"heading": "  "}]},
        {"into": [ITEM | {"heading": "lea@example.org"}]},
        {"into": [ITEM | {"text": "lea@example.org"}]},
    ],
)
def test_unusable_changes_are_refused(bad):
    """Check structure and references without guessing what the person meant."""
    material = SimpleNamespace(
        messages={1: "SQL"},
        targets={"E1": SimpleNamespace(kind="entry"), "S1": SimpleNamespace(kind="skill")},
    )
    with pytest.raises(ValueError):
        checked(REPLY | {"changes": [CHANGE | bad]}, material, [])


def test_new_facts_and_skills_take_their_place_from_where():
    """The short label resolves to the original revision, even on an explicit removal."""
    from chai.career.profile_chat import Target

    entry = Target("entry", "old", 2)
    fact = Target("fact", "line", 4, parent_id="old", parent_version=2)
    material = SimpleNamespace(
        messages={1: "SQL"}, targets={"F1": fact, "E1": entry}, fact_parents=["E1"]
    )
    change = CHANGE | {"into": [ITEM | {"kind": "fact"}], "where": "E1"}
    (first,) = checked(REPLY | {"changes": [change]}, material, [])
    assert first["targets"] == {"E1": entry._asdict()}
    (second,) = checked(
        REPLY | {"changes": [change | {"from": ["F1"], "where": "E9"}]}, material, []
    )
    assert second["targets"] == {"F1": fact._asdict()} and second["where"] is None
    (removed,) = checked(REPLY | {"changes": [CHANGE | {"from": ["E1"], "into": []}]}, material, [])
    assert removed["targets"] == first["targets"]
    (skill,) = checked(REPLY | {"changes": [CHANGE | {"where": "E1"}]}, material, [])
    assert skill["targets"] == first["targets"]
    for bad in (CHANGE | {"where": "F1"}, change | {"where": "F1"}):
        with pytest.raises(ValueError):
            checked(REPLY | {"changes": [bad]}, material, [])


def test_another_model_or_maker_asks_nothing_and_another_account_does(page, monkeypatch):
    """The yes names a harness and an account. An edit of the talk changes nothing about it."""
    from chai import ai_runs

    body = SimpleNamespace(provider="antigravity", text="I use SQL.", expected_version=0)
    with acting_as(OWNER), page.ws.db.connect() as conn:

        def allowed(model, email=test_match.ACCOUNT, startup="one"):
            """Whether this message may go as it stands."""
            monkeypatch.setattr(ai_runs, "choice", lambda *_: (model, None))
            account = {"email": email, "workspace_digest": startup}
            return profile_chat._prepare(page.ws, conn, page.request, body, account)[0]["allowed"]

        assert all(allowed(model) for model in ("gemini-alpha", "claude-alpha", "unknown"))
        assert allowed("gemini-alpha", startup="two")
        assert not allowed("gemini-alpha", email="other@example.org")


async def test_a_completed_reply_can_save_only_its_chosen_change(page):
    """The guarded child, local revision map and owner's comparison work together."""
    from chai.career.profile_decisions import compare, save

    page.clis(
        "claude",
        claude(
            REPLY
            | {
                "changes": [
                    CHANGE,
                    CHANGE | {"into": [ITEM | {"kind": "wish", "text": "Work with SQL"}]},
                ]
            }
        ),
    )
    _, body = await shown(page)
    posted = await send(page, body)
    reply = await finished(page)
    assert reply["id"] == posted["message_id"]
    assert not page.ws.db.one("SELECT 1 FROM knowledge")
    with acting_as(OWNER):
        talk = (page.ws, page.request, reply["id"])
        skill = compare(*talk, 0)
        save(*talk, 0, skill["digest"])
        row = page.ws.db.one("SELECT skills,verified FROM knowledge")
        assert json.loads(row["skills"]) == ["SQL"] and row["verified"]
        wish = compare(*talk, 1)
        assert not wish["before"]["sections"]["looking_for"]["items"]
        save(*talk, 1, wish["digest"])
    again, _ = await shown(page, version=4, text="What else?")
    assert again["allowed"] and "Work with SQL" in again["sent"] and "S1:" in again["sent"]


async def test_typed_pages_are_read_once_and_only_a_request_searches(page, monkeypatch):
    """Neither profile facts nor the page go to the search, and the answer cannot search again."""
    from chai.desk import chat_web

    career_entry(page.ws.career, "Private trade")
    pages, searches = [], []

    def fetch(url, **kwargs):
        """Stand in for the gated fetch without contacting a site."""
        pages.append(url)
        if url.endswith("/missing"):
            raise DomainError(422, "missing", "Missing")
        return b"<p>Built a mill.</p><script>hidden</script><a href='https://example.net/another'>More</a>"

    async def search(ws, request, run, shown, check, private, *, form):
        """Capture the exact separate question."""
        searches.append(shown["search_text"])
        return "found", [{"url": "https://example.net/trade", "text": "Public detail."}]

    monkeypatch.setattr(page.ws.discovery, "fetch_bytes", fetch)
    monkeypatch.setattr(chat_web, "search", search)
    ask = {"reply": "<search/>", "changes": [], "organization": None, "question": None}
    organization = {
        "entries": [],
        "facts": [{"to": "E1", "text": "Built a mill."}],
        "skills": [],
        "quotes": [{"message": 1, "text": "SQL"}],
        "hide": [],
    }
    page.clis(
        "claude", claude(REPLY | {"organization": organization}), **{"<search/>": claude(ask)}
    )
    seen, body = await shown(page, text="SQL https://example.org/work https://example.org/missing")
    assert (
        not pages
        and not searches
        and "what chai found on the web for this talk" not in seen["sent"]
    )
    await send(page, body)
    reply = await finished(page)
    assert reply["state"] == "complete", dict(reply)
    assert pages == ["https://example.org/work", "https://example.org/missing"]
    (question,) = searches
    assert "SQL" in question and "Private trade" not in question and "Built a mill" not in question
    first, second = [r["prompt"] for r in page.clis.runs("claude")]
    assert "Built a mill." in first and "https://example.org/missing\ncould not be read" in first
    found = "https://example.net/trade\nPublic detail."
    mark = first.split("begin with the code ")[1].split(".")[0]
    assert second == profile_chat.SEARCHED.format(marker=mark, web=found, number=1)
    assert "Pages to check" in reply["text"] and "https://example.net/trade" in reply["text"]
    assert "https://example.org/missing" not in reply["text"]
    from chai.career.profile_organization import decide

    with acting_as(OWNER):
        plan = decide(page.ws, page.request, reply["id"])
    (fact,) = plan["rows"][0]["after"]["facts"].values()
    assert fact["web"] and not fact["proof"]
    assert not plan["cv"]
    assert plan["pages"] == ["https://example.org/work", "https://example.net/trade"]


async def test_reply_links_and_independent_changes_survive_bad_words(page):
    """An empty organization and a refused change leave the other proposal intact."""
    bad = CHANGE | {"into": [ITEM | {"text": "https://example.org/private"}]}
    page.clis(
        "claude",
        claude(
            REPLY
            | {
                "reply": "See https://example.org/work",
                "changes": [bad, CHANGE],
                "organization": {
                    "entries": [],
                    "hide": [],
                    "skills": [],
                    "facts": [],
                    "quotes": [],
                },
            }
        ),
    )
    _, body = await shown(page)
    await send(page, body)
    reply = await finished(page)
    assert "https://example.org/work" in reply["text"] and "left out" in reply["text"]
    assert [part["kind"] for part in json.loads(reply["parts"])] == ["sources", "change", "omitted"]


def test_only_whole_typed_web_links_can_be_opened(monkeypatch):
    """Do not reinterpret a file path or a login as a public web address."""
    from chai.career.outgoing import chat_line
    from chai.desk import profile_web

    visited = []

    def fetch(url, **kwargs):
        """Record addresses without using the network."""
        visited.append(url)
        return b"<p>Read.</p>"

    discovery = SimpleNamespace(
        provider_for_url=lambda url: "manual", http_budget=lambda *a, **k: None, fetch_bytes=fetch
    )
    monkeypatch.setattr(profile_web.answer, "_allowed", lambda *args: None)
    urls = [
        "https://example.org/a_(b)",
        "https://example.org/~me?a=1,2",
        "https://example.org/u/@handle",
        "https://example.org/me/",
    ]
    text = (
        "file:///www.example.net/cv ftp://www.example.org/x https://user:pass@example.org/ "
        + " ".join(urls)
        + "\nI use SQL. lea@example.org Birkenweg 71 +49 151 23456789"
    )
    sent = chat_line(text, [], links=True)
    assert sent == " ".join(urls) + " I use SQL."
    profile_web.pages(SimpleNamespace(discovery=discovery), None, None, sent, [])
    assert visited == urls


async def test_old_cv_uses_only_approved_lines_and_checks_each_quote(page):
    """A comparison needs the yes to the harness and nothing more, without adding the CV to later questions."""
    from chai.career.profile_organization import decide
    from chai.web.interfaces.profile_chat import ComparisonCV

    career_entry(page.ws.career, "Mechanic")
    career_entry(page.ws.career, "Secret", visibility="hidden")
    cv = ComparisonCV(
        text="Example Person\nSQL\nLocal", name="Example Person", sent="[name]\nSQL\n[removed]"
    )
    body = SimpleNamespace(provider="claude", text="Compare", expected_version=0, cv=cv)
    good = CHANGE | {"quotes": [{"message": 2, "text": "SQL"}]}
    organization = {
        "entries": [],
        "facts": [{"to": "E1", "text": "Used SQL.", "proof": good["quotes"][0]}],
        "skills": [],
        "hide": [],
        "quotes": good["quotes"],
    }
    page.clis("claude", claude(REPLY | {"changes": [CHANGE, good], "organization": organization}))
    with acting_as(OWNER):
        seen = await profile_chat.preview(page.ws, body, page.request)
    assert "Mechanic" in seen["sent"] and "2: SQL" in seen["sent"]
    assert all(word not in seen["sent"] for word in ("Secret", "Example Person", "Local"))
    body.account, body.digest = seen["account"], seen["digest"]
    yes = page.ws.get_settings("harnesses")["data"]
    page.ws.set_settings("harnesses", {})
    with pytest.raises(DomainError, match="Allow"):
        await send(page, body)
    page.ws.set_settings("harnesses", yes)
    await send(page, body)
    reply = await finished(page)
    assert reply["state"] == "complete", dict(reply)
    parts = json.loads(reply["parts"])
    assert [part["kind"] for part in parts] == ["comparison", "change", "organization", "omitted"]
    assert parts[1]["quotes"] == good["quotes"]
    with acting_as(OWNER):
        plan = decide(page.ws, page.request, reply["id"])
    assert plan["cv"] and not plan["pages"]
    after, _ = await shown(page, version=2, text="More?")
    assert "SQL" not in after["sent"]


async def test_group_skills_compares_once_and_keeps_job_evidence(page):
    """Only the requested skill grouping may be saved by this turn."""
    from chai.career.profile_organization import decide

    job = career_entry(page.ws.career, "Mechanic", skills=["Lathe"])
    body = SimpleNamespace(
        provider="claude", text="Group my skills.", expected_version=0, group_skills=True
    )
    grouping = {
        "entries": [{"ref": "new:tools", "kind": "skill", "title": "Tools"}],
        "skills": [{"source": "S1", "to": "new:tools"}],
        "hide": [],
        "facts": [],
        "quotes": [],
    }
    page.clis("claude", claude(REPLY | {"changes": [], "organization": grouping}))
    with acting_as(OWNER):
        seen = await profile_chat.preview(page.ws, body, page.request)
    assert "Group my skills." in seen["sent"] and "Lathe" in seen["sent"]
    assert "<search/>" not in seen["sent"] and seen["allowed"]
    body.account, body.digest = seen["account"], seen["digest"]
    await send(page, body)
    reply = await finished(page)
    assert reply["state"] == "complete", dict(reply)
    with acting_as(OWNER):
        plan = decide(page.ws, page.request, reply["id"])
        assert [row["after"]["title"] for row in plan["rows"]] == ["Tools"]
        decide(page.ws, page.request, reply["id"], plan["digest"])
        assert page.ws.career.get_entry(job)["skills"] == ["Lathe"]


def test_grouping_cannot_change_a_job_or_use_an_unchecked_skill(page):
    """The job helps the model understand a skill but is never a grouping destination."""
    from chai.career.profile_chat import comparison

    career_entry(page.ws.career, "Draft", verified=False, skills=["Paper"])
    with (
        acting_as(OWNER),
        page.ws.db.connect() as conn,
        pytest.raises(DomainError, match="Check a skill"),
    ):
        comparison(conn, "{profile}", "example")
    career_entry(page.ws.career, "Designer", skills=["Drawing"])
    with acting_as(OWNER), page.ws.db.connect() as conn:
        material = comparison(conn, "{profile}", "example")
    assert "Drawing" in material.sent and "Paper" not in material.sent
    assert list(material.targets) == ["S1"]
    proposal = {"entries": [], "facts": [], "skills": [], "hide": ["E1"], "quotes": []}
    with pytest.raises(ValueError):
        checked(REPLY | {"changes": [], "organization": proposal}, material, [])


@pytest.mark.parametrize("web,cv,kept", [(False, True, 1), (False, False, 1), (True, False, 2)])
def test_each_fact_needs_its_own_words(web, cv, kept):
    """An unrelated quote cannot admit another fact, even next to a valid one."""
    from chai.career.profile_chat import Target

    material = SimpleNamespace(
        messages={1: "SQL"},
        targets={"E1": Target("entry", "job", 1)},
        sources={"kind": "comparison" if cv else "chat", "web": web},
    )
    proof = {"message": 1, "text": "SQL"}
    fact = {"text": "Used SQL.", "to": "E1"}
    proposal = {
        "entries": [],
        "skills": [],
        "hide": [],
        "quotes": [proof],
        "facts": [fact | {"proof": proof}, fact, fact | {"proof": {"message": 2, "text": "SQL"}}],
    }
    parts = checked(REPLY | {"changes": [], "organization": proposal}, material, [])
    assert len(parts[0]["proposal"]["facts"]) == kept
    assert parts[-1]["kind"] == "omitted"


@pytest.mark.parametrize("rest", ["skill", "fact", "description"])
async def test_grouping_keeps_the_rest_of_a_group(page, rest):
    """The owner can still move a skill if the proposed hide would conceal evidence."""
    from chai.career.profile_organization import decide

    job = career_entry(
        page.ws.career,
        "Workshop",
        kind="skill",
        skills=["Lathe", "Mill"] if rest == "skill" else ["Lathe"],
        narrative="The workshop." if rest == "description" else "",
    )
    if rest == "fact":
        highlight(page.ws.career, job, "Used tools.")
    body = SimpleNamespace(
        provider="claude", text="Group my skills.", expected_version=0, group_skills=True
    )
    grouping = {
        "entries": [{"ref": "new:tools", "kind": "skill", "title": "Tools"}],
        "skills": [{"source": "S1", "to": "new:tools"}],
        "hide": ["E1"],
        "facts": [],
        "quotes": [],
    }
    page.clis("claude", claude(REPLY | {"changes": [], "organization": grouping}))
    with acting_as(OWNER):
        seen = await profile_chat.preview(page.ws, body, page.request)
    body.account, body.digest = seen["account"], seen["digest"]
    await send(page, body)
    reply = await finished(page)
    with acting_as(OWNER):
        plan = decide(page.ws, page.request, reply["id"])
        assert any(row["after"]["title"] == "Tools" for row in plan["rows"])
        decide(page.ws, page.request, reply["id"], plan["digest"])
        entry = page.ws.career.get_entry(job)
        assert entry["visibility"] == "visible"
        if rest == "skill":
            assert entry["skills"] == ["Mill"]


async def test_no_proposal_for_an_existing_skill(page):
    """An identical spelling apart from case needs no comparison."""
    career_entry(page.ws.career, "Mechanic", skills=["SQL"])
    proposal = {
        "entries": [],
        "skills": [{"to": "E1", "text": "sql"}],
        "facts": [],
        "quotes": [],
        "hide": [],
    }
    page.clis("claude", claude(REPLY | {"changes": [], "organization": proposal}))
    _, body = await shown(page)
    await send(page, body)
    reply = await finished(page)
    assert reply["state"] == "complete"
    assert len(json.loads(reply["parts"])) == 1


async def test_identical_replacements_leave_the_original_alone(page):
    """Keep the useful neighbour without offering another copy of a checked fact."""
    job = career_entry(page.ws.career, "Designer", skills=["SQL"])
    highlight(page.ws.career, job, "Trained three people.")
    career_entry(page.ws.career, "Planner")
    changes = [
        CHANGE | {"from": [label], "into": [ITEM | {"kind": kind, "text": text}]}
        for label, kind, text in [
            ("F1", "fact", "Trained three people."),
            ("S1", "skill", "SQL"),
            ("E1", "entry", "Designer"),
        ]
    ]
    revised = CHANGE | {
        "from": ["E2"],
        "into": [ITEM | {"kind": "entry", "text": "Planner", "place": "Bonn"}],
    }
    page.clis("claude", claude(REPLY | {"changes": [*changes, revised]}))
    _, body = await shown(page)
    await send(page, body)
    reply = await finished(page)
    parts = json.loads(reply["parts"])
    assert [part["kind"] for part in parts] == ["sources", "change"]
    assert parts[1]["from"] == ["E2"]


@pytest.mark.parametrize("kind", ["experience", "project", "education", "skill", "language"])
async def test_new_skills_on_a_named_entry_keep_their_quotes_and_choices(page, kind):
    """The short form with where has the same comparison, save and Undo as organization."""
    from chai.career.profile_organization import decide, undo

    entry = career_entry(page.ws.career, "Workshop", kind=kind, skills=["Lathe"])
    where = "L1" if kind == "language" else "E1"
    change = CHANGE | {"where": where, "into": [ITEM, ITEM | {"text": "Go"}]}
    page.clis("claude", claude(REPLY | {"changes": [change]}))
    _, body = await shown(page)
    await send(page, body)
    reply = await finished(page)
    parts = json.loads(reply["parts"])
    assert parts[1]["kind"] == "organization"
    assert parts[1]["proposal"]["quotes"] == CHANGE["quotes"]
    with acting_as(OWNER):
        talk = page.ws, page.request, reply["id"]
        plan = decide(*talk)
        assert [r["key"] for r in plan["rows"]] == ["skill:0", "skill:1"]
        decide(*talk, plan["digest"], ["skill:1"])
        assert page.ws.career.get_entry(entry)["skills"] == ["Lathe", "SQL"]
        undo(*talk)
        assert page.ws.career.get_entry(entry)["skills"] == ["Lathe"]


FAMILY = "Tallow & Finch Logistics"


async def answered(page, *names, **reply):
    """Name the person, the last name being today's, and return what went and the answer."""
    with acting_as(OWNER):
        for name in names:
            version = page.ws.career.get_profile()["version"]
            page.ws.career.update_profile(ProfileUpdate(expected_version=version, name=name))
    page.clis("claude", claude(REPLY | {"changes": []} | reply))
    seen, body = await shown(page, text="Tidy this up.")
    await send(page, body)
    row = await finished(page)
    assert row["state"] == "complete", dict(row)
    return seen["sent"], row


@pytest.mark.parametrize("employer", [FAMILY, "Tallow"])
async def test_a_new_date_keeps_an_employer_with_the_own_family_name(page, employer):
    """The employer goes whole, and the name is still taken out of the title beside it."""
    from chai.career.profile_decisions import compare, save

    job = career_entry(
        page.ws.career, "Planner for Tallow", kind="experience", organization=employer
    )
    entry = ITEM | {"kind": "entry", "text": "Planner", "organization": employer, "start": "2021"}
    change = CHANGE | {"quotes": [], "from": ["E1"], "into": [entry]}
    sent, row = await answered(
        page, "Mara Tallow", changes=[change], reply=f"{employer} since 2021?"
    )
    assert f"Planner for | {employer} |" in sent
    assert row["text"].startswith(f"{employer} since 2021?") and "left out" not in row["text"]
    with acting_as(OWNER):
        plan = compare(page.ws, page.request, row["id"], 0)
        save(page.ws, page.request, row["id"], 0, plan["digest"])
    saved = page.ws.career.get_entry(job)
    assert saved["organization"] == employer and saved["dates"]["start"] == "2021"


async def test_a_person_can_type_an_employer_with_their_family_name(page):
    """A message loses the name, so the comparison has to accept it again."""
    from chai.career.profile_decisions import compare, save

    entry = ITEM | {"kind": "entry", "text": "Planner", "organization": "& Finch Logistics"}
    _, row = await answered(page, "Mara Tallow", changes=[CHANGE | {"quotes": [], "into": [entry]}])
    edits = [entry | {"organization": FAMILY, "entry_kind": "experience"}]
    with acting_as(OWNER):
        plan = compare(page.ws, page.request, row["id"], 0, edits)
        save(page.ws, page.request, row["id"], 0, plan["digest"], edits)
    assert page.ws.db.one("SELECT organization FROM knowledge") == {"organization": FAMILY}


async def test_a_reorganization_can_name_an_employer_with_the_own_family_name(page):
    """A second title and a fact at the same employer keep its whole name."""
    from chai.career.profile_organization import decide

    career_entry(page.ws.career, "Planner", kind="experience", organization=FAMILY)
    lead = {"ref": "new:lead", "kind": "experience", "title": "Lead", "organization": FAMILY}
    fact = {"to": "new:lead", "text": f"Led {FAMILY}.", "proof": {"message": 1, "text": "Tidy"}}
    organization = {"entries": [lead], "facts": [fact], "skills": [], "hide": [], "quotes": []}
    _, row = await answered(page, "Mara Tallow", organization=organization)
    with acting_as(OWNER):
        plan = decide(page.ws, page.request, row["id"])
        decide(page.ws, page.request, row["id"], plan["digest"])
    saved = page.ws.db.all("SELECT organization FROM knowledge")
    assert saved == [{"organization": FAMILY}] * 2
    assert page.ws.db.one("SELECT text FROM claims") == {"text": f"Led {FAMILY}."}


@pytest.mark.parametrize(
    "names,employers",
    [
        (
            ["Mara Tallow"],
            {
                FAMILY: FAMILY,
                "Mara Consulting": "Mara Consulting",
                "Mara Tallow Foods": "Foods",
            },
        ),
        (
            ["Mara Tallow", "Ina Reed"],
            {
                FAMILY: "& Finch Logistics",
                "Mara Consulting": "Consulting",
                "Ina Travel": "Ina Travel",
                "Reed Bakery": "Reed Bakery",
            },
        ),
    ],
)
async def test_only_a_single_word_of_the_name_of_today_stays_in_an_employer(page, names, employers):
    """The first or family name can stay. A former name and the whole name still go."""
    for employer in employers:
        career_entry(page.ws.career, "Planner", kind="experience", organization=employer)
    sent, _ = await answered(page, *names)
    for number, went in enumerate(employers.values(), 1):
        assert f"E{number}: Experience: Planner | {went} |" in sent
