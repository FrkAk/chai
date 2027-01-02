"""The harness keeps the talk about an application, and chai sends only what is new."""

import pytest

from assistant.test_answer import final, say_yes
from assistant.test_cv_run import ACCOUNT, LOGIN
from assistant.test_helper import until
from assistant.test_preparation_harness import stream
from chai.career import EntryUpdate, HighlightUpdate
from chai.store import chats
from chai.store.operations import enter_recovery
from cli.test_match import antigravity, claude, clis, codex  # noqa: F401
from desk.test_chat_run import (  # noqa: F401
    DRAFT,
    NUMBERED,
    TEXT,
    finished,
    page,
    pause,
    press,
    send,
)
from desk.test_profile_chat import codex_cli
from desk.test_second_look import said
from preparation_fixtures import career_entry, highlight, review


def say(page, text, **changes):  # noqa: F811
    """Send one more message and return what went with the finished answer."""
    shown, body = press(page, **{"text": text, "question_id": None} | changes)
    return shown, finished(page, send(page, body))


def plain(page, text="Fine."):  # noqa: F811
    """An answer without a draft, so without a second look."""
    page.clis("claude", {"stdout": stream(final(text))}, login=LOGIN)


def saved(page):  # noqa: F811
    """The talks that the clean-up leaves alone."""
    return chats.talks(page.ws.db) - {None}


def writers(page, program="claude"):  # noqa: F811
    """The runs of the talk, without those of a second look."""
    return [
        run
        for run in page.clis.runs(program)
        if run["prompt"] and "Answer message" in run["prompt"]
    ]


def sections(shown):
    """What goes again before the message, by the first words of its heading."""
    marker = shown["sent"].partition(" ")[0]
    lines = [line for line in shown["sent"].splitlines() if line.startswith(marker)]
    heads = [line.removeprefix(f"{marker} ").removeprefix("the ") for line in lines[:-2]]
    return [head.split()[0] for head in heads]


@pytest.mark.parametrize("program", ["claude", "antigravity", "codex"])
def test_a_later_message_takes_only_what_is_new(page, program):  # noqa: F811
    """The same talk goes on, and the second look at a draft is no part of it."""
    if program == "codex":
        codex_cli(page, codex({"text": "<draft>My draft.</draft>"}), "draft")
    elif program == "antigravity":
        page.clis(program, antigravity(TEXT), **{NUMBERED: antigravity({"sentences": []})})
    first, reply = say(page, "I planned routes.", provider=program, question_id="routes")
    assert reply["parts"][-1]["looked"] and not first["continues"]
    (talk,) = saved(page)
    second, _ = say(page, "Shorter?", provider=program)
    runs = writers(page, program)
    assert [run["prompt"].endswith(s["sent"]) for run, s in zip(runs, (first, second))] == [
        True
    ] * 2
    assert second["continues"] and talk in runs[1]["argv"] and saved(page) == {talk}
    marker = second["sent"].split()[0]
    if program != "claude":  # Its second look finds a doubt.
        assert second["sent"] == (
            f"{marker} message 2, the person\nShorter?\n{marker} end\n\nAnswer message 2.\n"
        )
    assert "I planned routes." in second["second_look"] and "Shorter?" in second["second_look"]
    looks = [run for run in page.clis.runs(program) if run not in runs]
    assert all(talk not in run["argv"] for run in looks)
    assert page.http.get(page.path).json()["new_talk"] is None


def test_the_next_message_tells_what_the_second_look_doubts(page):  # noqa: F811
    """Once for each doubt, also one that a later look finds."""
    say(page, "I planned routes.")
    shown, reply = say(page, "Shorter?")
    doubt = f'"{DRAFT}" Nobody said this.'
    assert sections(shown) == ["sentences"] and doubt in shown["sent"]
    # The same words in the next draft are no news.
    shown, _ = press(page, text="More?", question_id=None)
    assert sections(shown) == []
    page.clis(
        "claude",
        {"stdout": stream(final("<draft>I led it.</draft>"))},
        login=LOGIN,
        **{"1 I led it.": {"stdout": []}},
    )
    _, reply = say(page, "More?")
    assert not reply["parts"][0]["looked"] and sections(press(page, text="Hm?")[0]) == []
    page.clis("claude", claude({"sentences": [said(1)]}), login=LOGIN)
    _, body = press(page, text="", question_id=None, message_id=reply["id"], part=0)
    page.http.post(page.path + "/recheck", json=body).raise_for_status()
    finished(page, f"{page.path}/{reply['id']}")
    shown, _ = press(page, text="Hm?")
    assert sections(shown) == ["sentences"] and '"I led it."' in shown["sent"]
    assert doubt not in shown["sent"]


def test_changed_material_goes_again_until_an_answer_is_complete(page):  # noqa: F811
    """After Stop nobody knows what the harness kept, so everything goes."""
    plain(page)
    say(page, "I planned routes.")
    (talk,) = saved(page)
    page.ws.db.execute("UPDATE jobs SET posting='Night buses'")
    page.ws.update_application(
        page.key, {"expected_version": 1, "questions": [{"id": "why", "label": "Why us?"}]}
    )
    shown, body = press(page, text="And now?", question_id="why")
    assert sections(shown) == ["ad", "questions"] and "Night buses" in shown["sent"]
    assert "message 2, the person, to question 1 on the form" in shown["sent"]
    page.clis("claude", {"hang": True}, login=LOGIN)
    url = send(page, body)
    until(lambda: page.http.get(page.path).json()["messages"][-2]["delivered"])
    page.http.post(url + "/stop", params={"expected_version": 2}).raise_for_status()
    until(lambda: not page.ws.helper.answers)
    plain(page)
    shown, _ = say(page, "Go on.")
    assert shown["continues"] and "Answer message 3." in shown["sent"]
    assert sections(shown) == ["ad", "lines", "questions", "facts", "how", "searching", "language"]
    assert sections(press(page, text="More?", question_id=None)[0]) == [] and saved(page) == {talk}


@pytest.mark.parametrize("program", ["claude", "codex"])
def test_a_talk_that_the_harness_lost_starts_again_once(page, program):  # noqa: F811
    """The same message goes as a first one, and the page says where the new talk begins."""
    if program == "codex":
        codex_cli(page, codex({"text": "Fine."}), "draft")
    else:
        plain(page)
    say(page, "I planned routes.", provider=program)
    (old,) = saved(page)
    (page.clis.folder / program).with_suffix(".gone").touch()
    shown, reply = say(page, "More?", provider=program)
    assert reply["state"] == "complete" and reply["parts"][0]["text"] == "Fine."
    _, asked, fresh = writers(page, program)
    assert old in asked["argv"] and old not in fresh["argv"]
    assert "You are chai" in fresh["prompt"] and "message 1, the person\nMore?" in fresh["prompt"]
    assert "I planned routes." not in fresh["prompt"]
    read = page.http.get(page.path).json()
    assert read["new_talk"] == 3 and len(read["messages"]) == 4
    assert len(saved(page)) == 1 and old not in saved(page)
    (page.clis.folder / program).with_suffix(".gone").unlink()
    shown, _ = press(page, provider=program, text="And?")
    assert "Answer message 2." in shown["sent"] and "I planned routes." not in shown["second_look"]


@pytest.mark.parametrize(
    "change", ["hide", "ask", "uncheck", "delete", "line", "skill", "edit", "wish", "chat"]
)
def test_the_talk_ends_once_something_that_went_is_no_longer_shared(page, change):  # noqa: F811
    """New words for a fact go along in the same talk. A wish never went."""
    plain(page)
    entry = career_entry(page.career, "Mechanic", skills=["Lathe", "Python"])
    line = highlight(page.career, entry, "Fixed pumps")
    wishes = "/api/v1/preferences/looking_for"
    wish = {"expected_version": 0, "items": [{"text": "Small teams"}]}
    page.http.put(wishes, json=wish).raise_for_status()
    say(page, "I planned routes.")
    old = saved(page)
    record = page.career.get_entry(entry)
    version = record["version"]
    at_once = change not in ("ask", "edit", "wish", "chat")
    if change in ("hide", "ask"):
        review(page.career, "entry", record, "hidden" if change == "hide" else "ask", True)
    elif change == "uncheck":
        review(page.career, "entry", record, "visible", False)
    elif change == "delete":
        page.career.delete_entry(entry, version)
    elif change == "line":
        page.career.delete_highlight(line, page.career.get_highlight(line)["version"])
    elif change == "skill":
        page.career.update_entry(entry, EntryUpdate(expected_version=version, skills=["Lathe"]))
    elif change == "edit":
        fact = page.career.get_highlight(line)["version"]
        page.career.update_highlight(line, HighlightUpdate(expected_version=fact, text="Engines"))
    elif change == "wish":
        page.http.put(wishes, json={"expected_version": 1, "items": []}).raise_for_status()
    else:  # A decision in the Profile chat reviews in its own transaction.
        with page.ws.db.transaction() as conn:
            conn.execute("UPDATE claims SET visibility='hidden' WHERE id=?", (line,))
    assert bool(saved(page)) == (not at_once)
    shown, _ = say(page, "More?")
    if change in ("edit", "wish"):
        assert shown["continues"] and saved(page) == old
        assert sections(shown) == (["facts"] if change == "edit" else [])
    else:
        assert not shown["continues"]
        assert "I planned routes." not in shown["sent"] + shown["second_look"]
        assert page.http.get(page.path).json()["new_talk"] == 3
        assert len(saved(page)) == 1 and not saved(page) & old


@pytest.mark.parametrize("change", ["harness", "account", "model", "clear", "delete", "restore"])
def test_a_new_talk_knows_nothing_of_the_old_one(page, change):  # noqa: F811
    """The chat forgets the name of the old talk, and the clean-up deletes it."""
    program = "antigravity" if change == "model" else "claude"
    plain(page)
    page.clis("antigravity", antigravity("Fine."))
    say(page, "I planned routes.", provider=program)
    old = saved(page)
    assert len(old) == 1
    if change == "harness":
        program = "antigravity"
    elif change == "account":
        login = {"stdout": [LOGIN["stdout"][0].replace(ACCOUNT, "max@example.org")]}
        page.clis("claude", {"stdout": stream(final("Fine."))}, login=login)
        say_yes(page.ws, "max@example.org")
    elif change == "model":
        model = "gemini-4-hydrogen-low"
        page.clis("antigravity", antigravity("Fine.", model))
        page.ws.set_settings("preparation", {"models": {"antigravity": model}})
    elif change == "clear":
        version = page.http.get(page.path).json()["version"]
        page.http.delete(page.path, params={"expected_version": version}).raise_for_status()
    elif change == "delete":
        page.ws.delete_application(page.key, 1)
    else:
        with page.ws.db.transaction() as conn:
            enter_recovery(conn, "restore")
    if change in ("clear", "delete", "restore"):
        assert not saved(page)
        return
    shown, reply = say(page, "More?", provider=program)
    assert reply["state"] == "complete" and not shown["continues"]
    assert "message 1, the person\nMore?" in shown["sent"]
    assert page.http.get(page.path).json()["new_talk"] == 3
    assert len(saved(page)) == 1 and not saved(page) & old


def test_the_talk_has_no_last_message(page):  # noqa: F811
    """The harness shortens a long talk by itself."""
    plain(page)
    say(page, "Hello")
    with page.ws.db.transaction() as conn:
        conn.executemany(
            "INSERT INTO chat_messages(id,application_id,number,by,text,as_sent,state,created_at,"
            "provider,model,delivered) VALUES(?,?,?,?,'Hi','Hi','complete','now','claude','opus',1)",
            [(str(n), page.key, n, "person" if n % 2 else "chai") for n in range(3, 81)],
        )
    shown, reply = say(page, "Still there?")
    assert shown["continues"] and "Answer message 41." in shown["sent"]
    assert reply["state"] == "complete" and reply["number"] == 82


def move(page, stage):  # noqa: F811
    """Stamp the application, or take the stamp back."""
    version = page.ws.get_application(page.key)["version"]
    page.ws.update_application(page.key, {"expected_version": version, "stage": stage})


def test_the_second_look_and_its_doubts_stay_with_their_talk(page):  # noqa: F811
    """A new talk knows neither what was said before nor what was doubted there."""
    say(page, "I planned routes.")
    (page.clis.folder / "claude.gone").touch()
    say(page, "More?")
    (page.clis.folder / "claude.gone").unlink()
    look = [run["prompt"] for run in page.clis.runs("claude") if NUMBERED in run["prompt"]][-1]
    assert "More?" in look and "I planned routes." not in look
    with page.ws.db.transaction() as conn:
        chats.end_talks(conn)
    plain(page)
    say(page, "And now?")
    assert sections(press(page, text="Shorter?", question_id=None)[0]) == []


@pytest.mark.parametrize("change", [None, "hide", "ask", "long"])
def test_the_stamp_ends_the_talk_and_a_new_one_can_take_it_up(page, change):  # noqa: F811
    """The page keeps what was said. It goes once more only if all that it rests on may still go."""
    plain(page)
    entry = career_entry(page.career, "Mechanic")
    say(page, "I planned routes.")
    move(page, "applied")
    assert not saved(page)
    read = page.http.get(page.path).json()
    assert read["read_only"] and read["messages"][1]["parts"][0]["text"] == "Fine."
    if change == "long":
        page.ws.db.execute("UPDATE chat_messages SET as_sent=? WHERE by='chai'", ("x" * 60_000,))
    elif change:
        record = page.career.get_entry(entry)
        review(page.career, "entry", record, "hidden" if change == "hide" else "ask", True)
    move(page, "shortlisted")
    shown, reply = say(page, "More?")
    assert reply["state"] == "complete" and not shown["continues"] and len(saved(page)) == 1
    code = shown["sent"].partition(" the ad\n")[0].split()[-1]
    talk = shown["sent"].partition("message 1, the person\n")[2]
    if change:
        assert talk.startswith(f"More?\n{code} end\n\nAnswer message 1.")
        assert "I planned routes." not in shown["second_look"]
    else:
        assert talk.startswith(
            f"I planned routes.\n{code} chai, no source\nFine.\n"
            f"{code} message 2, the person\nMore?\n{code} end\n\nAnswer message 2."
        )
    assert page.http.get(page.path).json()["new_talk"] == (3 if change else None)
    shown, _ = press(page, text="And?", question_id=None)
    assert shown["continues"] and sections(shown) == []
    assert f"Answer message {2 if change else 3}." in shown["sent"]


def test_an_answer_that_ends_with_the_stamp_brings_no_talk_back(page):  # noqa: F811
    """What was written before the stamp stays, and the harness keeps nothing."""
    plain(page)
    say(page, "I planned routes.")
    page.clis("claude", {"hang": True}, login=LOGIN)
    send(page, press(page, text="More?", question_id=None)[1])
    until(lambda: page.http.get(page.path).json()["messages"][-2]["delivered"])
    move(page, "applied")
    until(lambda: not page.ws.helper.answers)
    assert not saved(page)
    assert page.http.get(page.path).json()["messages"][-1]["state"] == "stopped"


@pytest.mark.parametrize("text", [None, "", " "])
def test_a_form_without_words_is_no_answer(page, text):  # noqa: F811
    """Codex sends its answer in a form, which can be empty."""
    codex_cli(page, codex({"text": text}), "draft")
    _, reply = say(page, "I planned routes.", provider="codex")
    assert (reply["state"], reply["code"]) == ("failed", "unusable_answer")
