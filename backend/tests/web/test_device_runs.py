"""Every run that a phone starts: with the one yes given at the computer, and not without it."""

import sys
from contextlib import ExitStack
from threading import Timer

import httpx
import pytest

from assistant.test_answer import final
from assistant.test_cv_run import BODY, LOGIN, READ, allow as say_yes_at
from assistant.test_helper import until
from assistant.test_preparation_harness import stream
from chai.assistant import browser
from chai.career.preferences import PreferencesService
from chai.store import chats
from chai.web import phone as door
from cli.test_match import FAKE, claude, clis  # noqa: F401
from desk.test_chat_run import (  # noqa: F401
    finished,
    page,
    pause,
    press,
    said,
    send,
)
from jobs.test_verdicts import add_job, describe, stored
from web.test_phone import HOME, here, through  # noqa: F401

AI = "/api/v1/ai"
CHAT = "/api/v1/career/chat"
LOOKUPS = "/api/v1/profiles"
SEARCHES = "/api/v1/sources/proposal"


@pytest.fixture(params=["an address of its own", "the door"])
def phone(request, here, page, app, owner_session, monkeypatch):  # noqa: F811
    """The chat's person, and a job that fits, on a phone that reaches chai in either way."""
    monkeypatch.setattr(browser, "blocked", lambda: None)
    describe(PreferencesService(page.ws), "looking_for", 0, ["Early shifts"])
    page.ws.set_settings("lookups", {"on": True})
    job = add_job(page.ws, company="Abendbus GmbH")
    stored(page.ws, job)
    page.job = job["id"]
    cookie, csrf = owner_session
    url, sender = str(page.http.base_url).rstrip("/"), {"X-Forwarded-For": "192.0.2.7"}
    with (
        ExitStack() as clients,
        httpx.Client(
            base_url=url,
            cookies={app.state.auth.cookie: cookie},
            headers={"X-CSRF-Token": csrf, "Origin": url},
            timeout=10,
        ) as page.computer,
    ):
        if request.param == "the door":
            opened = page.computer.patch("/api/v1/phone", json={"network": HOME})
            url = opened.raise_for_status().json()["networks"][0]["url"]
            sender = {"Origin": url}
        page.http = clients.enter_context(through(url, headers=sender, timeout=10))
        code = page.computer.post("/api/v1/devices/code").json()["code"]
        page.http.post("/api/v1/auth/device", json={"code": code}).raise_for_status()
        session = page.http.get("/api/v1/auth/session").json()
        assert session["device"]
        page.http.headers["X-CSRF-Token"] = session["csrf_token"]
        yield page


def signed_in(http):
    """Claude Code as the page shows it."""
    login = http.get(AI).raise_for_status().json()["claude"]
    return {"provider": "claude"} | {key: login[key] for key in ("account", "login_version")}


def read_cv(phone):
    """Read an old CV."""
    return phone.http.post(READ, json=BODY | signed_in(phone.http))


def propose(phone):
    """Ask for searches."""
    seen = phone.http.get(SEARCHES + "/preview").raise_for_status().json()
    return phone.http.post(SEARCHES, json=signed_in(phone.http) | {"digest": seen["digest"]})


def make_cv(phone):
    """Make the CV for the job."""
    path = phone.path.removesuffix("chat") + "cv"
    asked = {"language": "en", "wish": ""}
    seen = phone.http.post(path + "/preview", json=asked).raise_for_status().json()
    return phone.http.post(path, json=asked | signed_in(phone.http) | {"digest": seen["digest"]})


def ask_about_the_job(phone):
    """Write in the chat of the application."""
    return phone.http.post(phone.path, json=press(phone)[1])


def ask_about_the_profile(phone):
    """Write in the chat of the profile."""
    http = phone.http
    version = http.get(CHAT).json()["version"]
    question = {"provider": "claude", "text": "I use SQL.", "expected_version": version}
    seen = http.post(CHAT + "/preview", json=question).raise_for_status().json()
    return http.post(CHAT, json=question | {key: seen[key] for key in ("digest", "account")})


def look_up(action):
    """Look the company up, by opening the job or with a press."""

    def start(phone):
        digest = phone.http.get(LOOKUPS, params={"job_id": phone.job}).json()["digest"]
        body = {"action": action, "job_id": phone.job, "digest": digest}
        return phone.http.post(LOOKUPS, json=body | signed_in(phone.http))

    return start


def asked(phone):
    """What the program was asked, without the looks at the sign-in."""
    return [run["prompt"] for run in phone.clis.runs("claude") if run["prompt"]]


@pytest.mark.parametrize(
    "start",
    [
        read_cv,
        propose,
        make_cv,
        ask_about_the_job,
        ask_about_the_profile,
        look_up("open"),
        look_up("check"),
    ],
    ids=["cv read", "searches", "cv", "chat", "profile chat", "company opened", "company"],
)
def test_a_phone_starts_each_run_with_the_yes_of_the_computer_and_none_without(phone, start):
    """No yes, one for another account and one taken back start nothing. The phone gives none."""
    yes = phone.ws.get_settings("harnesses")["data"]
    for other in ({}, {"claude": yes["claude"] | {"account": "other@example.org"}}):
        phone.ws.set_settings("harnesses", other)
        refused = start(phone)
        assert refused.json()["error"]["code"] == "permission", refused.text
        allow = signed_in(phone.http) | {"allowed": True}
        assert phone.http.patch(AI, json=allow).json()["error"]["code"] == "at_computer"
    say_yes_at(phone.computer, "claude")
    phone.computer.patch(AI, json={"provider": "claude", "allowed": False}).raise_for_status()
    assert start(phone).json()["error"]["code"] == "permission"
    assert not asked(phone)
    say_yes_at(phone.computer, "claude")
    started = start(phone)
    # The stand-in writes no CV that could be read, and that answer comes at once.
    assert started.is_success or started.json()["error"]["code"] == "unusable_answer", started.text
    until(lambda: asked(phone))


def test_a_yes_taken_back_at_the_computer_stops_what_a_phone_started(phone):
    """The answer on its way arrives and its second look does not go, until the next yes."""
    url, _ = pause(phone)
    phone.computer.patch(AI, json={"provider": "claude", "allowed": False}).raise_for_status()
    (phone.clis.folder / "claude.go").touch()
    until(lambda: not phone.ws.helper.answers)
    answer = phone.http.get(url).raise_for_status().json()
    assert answer["state"] == "complete" and "allowed" in answer["parts"][1]["look_reason"]
    again = {"text": "", "question_id": None, "message_id": answer["id"], "part": 1}
    look = press(phone, **again)[1]
    refused = phone.http.post(phone.path + "/recheck", json=look)
    assert refused.json()["error"]["code"] == "permission"
    say_yes_at(phone.computer, "claude")
    (phone.clis.folder / "claude").write_text(f"#!{sys.executable}\n{FAKE}")
    phone.clis("claude", claude({"sentences": [said(1)]}), login=LOGIN)
    phone.http.post(phone.path + "/recheck", json=press(phone, **again)[1]).raise_for_status()
    assert finished(phone, url)["parts"][1]["looked"]


def test_a_chat_that_says_nothing_for_a_while_is_not_cut_off(phone, monkeypatch):
    """The door hangs up on a phone that is slow, and not while chai itself is at work."""
    monkeypatch.setattr(door, "PATIENCE", 0.3)
    url, _ = pause(phone)
    Timer(1.5, (phone.clis.folder / "claude.go").touch).start()
    assert finished(phone, url)["state"] == "complete"


@pytest.mark.parametrize("start", [ask_about_the_job, ask_about_the_profile])
def test_a_phone_goes_on_with_the_talk_of_the_computer(phone, start):
    """Only the computer deletes it. Taking the yes back keeps it, and nothing goes meanwhile."""
    reply = {"changes": [], "reply": "Which project?", "question": None}
    path, answer = CHAT, claude(reply)
    if start is ask_about_the_job:
        path, answer = phone.path, {"stdout": stream(final("Which project?"))}
    phone.clis("claude", answer, login=LOGIN)
    own, computer = phone.http, phone.computer

    def say(http):
        """Wait for the answer and return the talk that the next message goes on with."""
        phone.http = http
        start(phone).raise_for_status()
        until(lambda: not phone.ws.helper.answers)
        assert http.get(path).json()["messages"][-1]["state"] == "complete"
        (talk,) = chats.talks(phone.ws.db) - {None}
        return talk

    def delete(http):
        """Ask for the chat to be deleted as it is now."""
        return http.delete(path, params={"expected_version": http.get(path).json()["version"]})

    talk = say(computer)
    assert say(own) == talk and talk in phone.clis.runs("claude")[-1]["argv"]
    assert delete(own).json()["error"]["code"] == "at_computer"
    computer.patch(AI, json={"provider": "claude", "allowed": False}).raise_for_status()
    assert start(phone).json()["error"]["code"] == "permission" and len(asked(phone)) == 2
    say_yes_at(computer, "claude")
    assert say(own) == talk
    delete(computer).raise_for_status()
    assert not chats.talks(phone.ws.db) - {None}
