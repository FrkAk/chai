"""Automatic checks leave most of the plan to the person, whatever happens in which order."""

import pytest

from chai import ai_runs
from chai.actors import acting_as, token_actor
from chai.assistant import plan
from chai.errors import DomainError
from chai.jobs import verdicts
from chai.jobs.judging import queue, reserve, settings
from chai.store.operations import restore_database
from chai.web.app import create_app
from doubles import Clock
from jobs.test_matching_queue import add, answer, change, judge, report, take

ACCOUNT = "reader@example.org"
HOUR = 3600
WINDOW = {"short": 5 * HOUR, "long": 7 * 24 * HOUR}
NAMES = {"short": "five_hour", "long": "seven_day"}
# Percent used: under the first step, only the notice of the week, at the stop, two tens over it.
USED = {"short": {"under": 12, "stop": 30, "high": 50.4},
        "long": {"under": 12, "notice": 45, "stop": 60, "high": 80.4}}  # fmt: skip


def test_an_answer_for_another_model_group_does_not_release_the_limit(desk, monkeypatch):
    """A shared reset and percentage do not identify a model group."""
    desk.read(long=70)
    original = settings.last_plan

    def reading(*args):
        """Keep the same reading apart from the reported group."""
        current = original(*args)
        return current._replace(group=group)

    group = "Helium"
    monkeypatch.setattr(settings, "last_plan", reading)
    previous = desk.view()["plan"]["long"]["version"]
    group = "Hydrogen"
    with pytest.raises(DomainError) as error:
        desk.say("long", "go_on", expected_version=previous)
    assert error.value.status == 409
    assert desk.state("long") == "limit"


class Desk:
    """A person with one job waiting, their plan, and what they see and say of it."""

    def __init__(self, ws, runner, clock, monkeypatch):
        self.ws, self.runner, self.clock = ws, runner, clock
        self.answers, self.last, self.reads = None, {}, 0
        self.resets = {kind: clock.stamp(length) for kind, length in WINDOW.items()}
        monkeypatch.setattr(plan.detection, "probe", lambda *_, **__: {"state": "signed_in"})
        monkeypatch.setattr(plan, "_ask", self.ask)

    def ask(self, program, login, folder, deadline, stamp):
        """The program's answer, read as chai reads a real one."""
        self.reads += 1
        return self.answers and plan._windows("claude", self.answers, stamp)

    def read(self, **used):
        """Read the plan 15 minutes after the last time. "?" is a value nobody can read."""
        self.clock.advance(15 * 60 + 1)
        self.last = used
        limits = {}
        for kind, percent in used.items():
            # Two answers of a program differ by a second about the same reset.
            reset = settings.after(self.resets[kind], self.reads % 2 / 60)
            limits[NAMES[kind]] = {"utilization": percent, "resets_at": reset}
        self.answers = {"rate_limits_available": True, "rate_limits": limits} if used else None
        self.ask_program()

    def ask_program(self):
        """Read the plan for the program that has the permission."""
        plan.read(self.ws, self.grant["provider"])

    @property
    def grant(self):
        """The permission in force."""
        return self.ws.get_settings("matching")["data"]["allowed"]

    def view(self):
        """What the person sees while a runner asks every minute."""
        self.poll()
        return settings.read(self.ws, None)

    def poll(self):
        """Ask for a job as the runner does before it looks at the sign-in."""
        with acting_as(self.runner):
            return queue.next_job(self.ws)["wait"]

    def say(self, kind, reply, **changes):
        """Answer the limit as the person sees it now."""
        limit = ((self.view()["plan"] or {}).get(kind)) or {}
        body = {
            "program": self.grant["provider"],
            "limit": kind,
            "until": limit.get("until") or self.resets[kind],
            "step": limit.get("step") or reserve.NOTICE_AT[kind],
            "expected_version": limit.get("version", 0),
            "answer": reply,
        }
        return settings.answer_limit(self.ws, None, reserve.LimitAnswerInput(**body | changes))

    def state(self, kind):
        """The name of the limit's state, once the page and the runner agree on it."""
        wait, view = self.poll(), self.view()
        limit = (view["plan"] or {}).get(kind)
        assert (view["state"] == "quota_reserved") == bool(limit and limit["holds"])
        assert wait == ("quota_reserved" if limit and limit["holds"] else "check_cli")
        if limit and limit["holds"]:
            assert view["plan"]["held_by"] == kind and view["resume_at"] == limit["until"]
            assert limit["asks"] == (limit["answer"] != "stop")
            return "stopped" if limit["answer"] == "stop" else "limit"
        if not limit or limit["used_percent"] is None:
            assert not limit or not limit["asks"]
            return "unknown"
        if limit["asks"]:
            return "next" if limit["used_percent"] >= reserve.STOP_AT[kind] else "told"
        if limit["used_percent"] >= reserve.STOP_AT[kind]:
            return "gone on"
        return "ignored" if limit["used_percent"] >= reserve.NOTICE_AT[kind] else "free"


@pytest.fixture
def clock(monkeypatch):
    """One clock for the plan, the queue and the answers."""
    clock = Clock()
    for module in (plan, settings, queue, verdicts, ai_runs):
        monkeypatch.setattr(module, "now", clock.stamp)
    return clock


@pytest.fixture
def desk(app, owner_token, token, clock, tmp_path, monkeypatch):
    """The owner, who let Claude Code check jobs, with one that waits."""
    monkeypatch.setenv("CHAI_HOME", str(tmp_path / "home"))
    ws = app.state.workspace
    data = token(scope="matching")
    runner = token_actor(data["id"], data["name"], "agent", "matching")
    with acting_as(token_actor(owner_token["id"], owner_token["name"])):
        ws.preferences.update_preferences(
            "looking_for", {"expected_version": 0, "items": [{"text": "Nights"}]}
        )
        change(ws, provider="claude", allowed=True, account=ACCOUNT)
        add(ws, "Bakery")
        yield Desk(ws, runner, clock, monkeypatch)


# How each state comes about.
STATES = {
    "unknown": [],
    "free": ["under"],
    "told": ["notice"],
    "ignored": ["notice", "go_on"],
    "limit": ["stop"],
    "gone on": ["stop", "go_on"],
    "next": ["stop", "go_on", "high"],
    "stopped": ["stop", "stop!"],
}
SAME = {state: state for state in STATES}
LOST = {state: f"unknown / {state}" for state in STATES}
UNKNOWN = dict.fromkeys(STATES, "unknown")
REFUSED = "refused"
# The state after an event, then the one when the window is read again as it was before.
TABLE = {
    "under": {"unknown": "free", "free": "free", "stopped": "stopped"}
    | {state: f"free / {state}" for state in ("told", "limit")}
    | {"ignored": "free / told", "gone on": "free / limit", "next": "free / limit"},
    "notice": {
        "unknown": "told", "free": "told / free", "told": "told", "ignored": "ignored",
        "limit": "told / limit", "gone on": "ignored / gone on", "next": "ignored / next",
        "stopped": "stopped",
    },
    "stop": {
        "unknown": "limit", "free": "limit / free", "told": "limit / told",
        "ignored": "limit / ignored", "limit": "limit", "gone on": "gone on",
        "next": "gone on / next", "stopped": "stopped",
    },
    "high": {
        "unknown": "limit", "free": "limit / free", "told": "limit / told",
        "ignored": "limit / ignored", "limit": "limit", "gone on": "next / gone on",
        "next": "next", "stopped": "stopped",
    },
    "no answer": SAME,
    "not readable": SAME,
    "time": SAME | {state: LOST[state] for state in ("free", "told", "ignored")},
    "reset": UNKNOWN,
    "new window": dict.fromkeys(STATES, "limit"),
    "early reset": dict.fromkeys(STATES, "limit"),
    "go_on": SAME
    | {"unknown": REFUSED, "free": REFUSED, "told": "ignored", "limit": "gone on",
       "next": "gone on", "stopped": "gone on"},
    "stop!": {**dict.fromkeys(STATES, "stopped"), "unknown": REFUSED, "free": REFUSED},
    "other program": UNKNOWN,
    "other program and back": SAME,
    "off and on": SAME,
    "taken back and given": SAME,
    "another account": LOST
    | {"ignored": "unknown / told"}
    | dict.fromkeys(("gone on", "next", "stopped"), "unknown / limit"),
    "clock set back": LOST | {"stopped": "stopped"},
    "restart": SAME,
}  # fmt: skip


# From 30 to 12 percent is no refill yet.
SHORT = {"under": TABLE["under"] | {"gone on": "free / gone on", "next": "free / next"}}


def happen(desk, kind, event):
    """Let one event of the table happen."""
    ws = desk.ws
    match event:
        case "go_on" | "stop!":
            desk.say(kind, event.rstrip("!"))
        case "no answer":
            desk.read()
        case "not readable":
            other = "long" if kind == "short" else "short"
            desk.read(**{kind: "?", other: 5})
        case "time":
            desk.clock.advance(30 * 60 + 1)
        case "reset":
            desk.clock.moment = desk.clock.start
            desk.clock.advance(WINDOW[kind] + 1)
        case "new window" | "early reset":
            if event == "new window":
                desk.clock.advance(WINDOW[kind])
            desk.resets[kind] = desk.clock.stamp(WINDOW[kind])
            desk.read(**{kind: USED[kind]["high"]})
        case "other program" | "other program and back":
            change(ws, provider="codex", allowed=True, account=ACCOUNT)
            if event != "other program":
                change(ws, provider="claude", allowed=True, account=ACCOUNT)
        case "off and on":
            change(ws, enabled=False)
            change(ws, provider="claude", allowed=True, account=ACCOUNT)
        case "taken back and given" | "another account":
            change(ws, allowed=False)
            account = ACCOUNT if event == "taken back and given" else "other@example.org"
            change(ws, provider="claude", allowed=True, account=account)
        case "clock set back":
            desk.clock.advance(-2 * HOUR)
        case "restart":
            desk.ws = create_app(ws.db.path, start_worker=False).state.workspace
        case _:
            desk.read(**{kind: USED[kind][event]})


@pytest.mark.parametrize(
    ("kind", "event", "state"),
    [
        (kind, event, state)
        for kind in WINDOW
        for event in TABLE
        for state in STATES
        if kind == "long" or (event != "notice" and state not in ("told", "ignored"))
    ],
)
def test_each_event_in_each_state(desk, kind, event, state):
    """One result per cell, and one more when the same window is read as before the event."""
    for step in STATES[state]:
        happen(desk, kind, step)
    assert desk.state(kind) == state
    before = desk.last
    cell = (SHORT if kind == "short" and event in SHORT else TABLE)[event][state]
    first, _, second = cell.partition(" / ")
    if first == REFUSED:
        with pytest.raises(DomainError) as error:
            happen(desk, kind, event)
        assert error.value.code == "conflict"
        first = state
    else:
        happen(desk, kind, event)
    assert desk.state(kind) == first
    if event == "clock set back":
        desk.clock.advance(2 * HOUR)
    if second or (before and event not in ("reset", "new window", "early reset", "other program")):
        desk.read(**before)
        if event in ("go_on", "stop!"):
            second = first
        assert desk.state(kind) == (second or cell)


@pytest.mark.parametrize("kind", WINDOW)
def test_after_go_on_each_further_ten_percent_is_asked_once(desk, kind):
    """Of two steps passed at once only the higher one is said, and a drop asks for none again."""
    asked = []
    for used in (20, 30, 34.9, 41, 39.9, 40, 65, 64, 72.5, 99, 100):
        desk.read(**{kind: used})
        limit = desk.view()["plan"][kind]
        if limit["asks"]:
            asked.append((limit["step"], limit["holds"]))
            desk.say(kind, "go_on")
        assert not desk.view()["plan"][kind]["asks"]
    steps = {"short": [30, 40, 60, 70, 85], "long": [40, 60, 70, 85]}[kind]
    assert asked == [(step, step in (reserve.STOP_AT[kind], 85)) for step in steps]


@pytest.mark.parametrize("kind", WINDOW)
def test_go_on_ends_when_the_limit_is_filled_up_again(desk, kind):
    """The reset stays the same and no runner asks in between: the next stop is asked anew."""
    desk.read(**{kind: 62})
    desk.say(kind, "go_on")
    desk.read(**{kind: 95})
    old = desk.view()["plan"][kind]
    seen = {"until": old["until"], "step": old["step"], "expected_version": old["version"]}
    desk.say(kind, "go_on")
    desk.read(**{kind: 2})
    desk.read(**{kind: 97})
    limit = desk.view()["plan"][kind]
    assert (limit["asks"], limit["holds"], limit["step"], limit["answer"]) == (True, True, 85, None)
    with pytest.raises(DomainError) as error:
        desk.say(kind, "go_on", **seen)
    assert error.value.code == "conflict"
    desk.say(kind, "go_on")
    assert desk.state(kind) == "gone on"


def test_go_on_lasts_through_a_small_drop(desk):
    """Neither a step of the notice nor one of the stop is asked twice."""
    for used, asks in ((41, True), (39.9, False), (41, False), (62, True), (41, False)):
        desk.read(long=used)
        assert desk.view()["plan"]["long"]["asks"] == asks
        if asks:
            desk.say("long", "go_on")
    desk.read(long=62)
    assert desk.state("long") == "gone on"


def test_the_page_hears_which_stop_comes_next(desk):
    """A first answer stands through rounding and small drops until a refill."""
    said = []
    for used, reply in ((41, "go_on"), (60, "go_on"), (59, None), (41, None), (40, None)):
        desk.read(long=used)
        if reply:
            desk.say("long", reply)
        said.append(desk.view()["plan"]["long"]["stops_at"])
    assert said == [60, 85, 85, 85, 60]


@pytest.mark.parametrize("old_step", [60, 70, 80, 90])
def test_an_older_saved_answer_covers_only_the_stop_it_reached(desk, old_step):
    """Saved 80 and 90 answers count at 85. Earlier ones do not."""
    desk.read(long=60)
    desk.say("long", "go_on")
    runtime = desk.ws.get_settings("matching_runtime")["data"]
    runtime["answers"]["claude"]["long"]["step"] = old_step
    desk.ws.set_settings("matching_runtime", runtime)
    desk.read(long=95)
    view = desk.view()["plan"]["long"]
    assert view["stops_at"] == view["step"] == 85
    assert view["holds"] == view["asks"] == (old_step < 80)
    assert view["goes_past"] == (old_step >= 80)


@pytest.mark.parametrize("old_step", [80, 90])
def test_taking_back_an_old_stop_below_85_still_asks_at_85(desk, old_step):
    """Undo an old Stop without granting the final step."""
    desk.read(long=70)
    desk.say("long", "stop")
    runtime = desk.ws.get_settings("matching_runtime")["data"]
    runtime["answers"]["claude"]["long"]["step"] = old_step
    desk.ws.set_settings("matching_runtime", runtime)
    desk.read(long=81)
    assert desk.poll() == "quota_reserved"
    with pytest.raises(DomainError) as error:
        desk.say("long", "go_on", step=85)
    assert error.value.status == 409
    desk.say("long", "go_on")
    assert desk.poll() == "check_cli"
    desk.read(long=85)
    assert desk.poll() == "quota_reserved"
    assert desk.view()["plan"]["long"]["asks"]


@pytest.mark.parametrize("previous_answer", [False, True])
def test_an_answer_for_another_account_cannot_release_the_final_stop(desk, previous_answer):
    """The version identifies the account even with no plan group."""
    if previous_answer:
        desk.read(long=60)
        desk.say("long", "go_on")
    desk.read(long=85)
    old = desk.view()["plan"]["long"]
    change(desk.ws, provider="claude", allowed=True, account="other@example.org")
    if previous_answer:
        desk.read(long=60)
        desk.say("long", "go_on")
    desk.read(long=85)
    with pytest.raises(DomainError) as error:
        desk.say(
            "long", "go_on", until=old["until"], step=old["step"], expected_version=old["version"]
        )
    assert error.value.status == 409
    assert desk.poll() == "quota_reserved"


def test_go_on_at_the_first_stop_lasts_through_a_tenth_of_a_percent(desk):
    """Rounding by the program is no refill."""
    desk.read(short=30)
    desk.say("short", "go_on")
    for used in (29.9, 30, 10.1, 35):
        desk.read(short=used)
        assert not desk.view()["plan"]["short"]["asks"]
    desk.read(short=10)
    desk.read(short=30)
    assert desk.state("short") == "limit"


def test_a_refill_that_is_seen_late_ends_go_on(desk):
    """The week was filled up under the same reset and is used again before anybody reads it."""
    desk.read(long=95)
    desk.say("long", "go_on")
    desk.read(long=70.1)
    assert desk.state("long") == "gone on"
    desk.read(long=45)
    assert desk.state("long") == "told"
    desk.read(long=62)
    assert desk.state("long") == "limit"


@pytest.mark.parametrize("state", STATES)
def test_nothing_asks_while_the_checks_are_off(desk, state):
    """The levels stay known, and what was true before is true again once they are on."""
    for step in STATES[state]:
        happen(desk, "long", step)
    before = desk.view()["plan"]
    change(desk.ws, enabled=False)
    off = settings.read(desk.ws, None)
    assert (off["state"], off["resume_at"]) == ("off", None)
    if before:
        calm = before["long"] | {"asks": False, "holds": False}
        assert off["plan"] == before | {"held_by": None, "long": calm}
    change(desk.ws, provider="claude", allowed=True, account=ACCOUNT)
    assert desk.state("long") == state


@pytest.mark.parametrize(
    ("between", "account", "known"),
    [
        ([], ACCOUNT, True),
        (["other@example.org"], ACCOUNT, True),
        ([], "other@example.org", False),
    ],
)
def test_a_reading_follows_its_account(desk, between, account, known):
    """Whoever is allowed again has the reading at once."""
    desk.read(short=95)
    for each in (*between, account):
        change(desk.ws, allowed=False)
        change(desk.ws, provider="claude", allowed=True, account=each)
    assert desk.poll() == ("quota_reserved" if known else "check_cli")
    assert ACCOUNT not in str(desk.ws.get_settings("ai_plan")["data"])


def test_a_reading_of_another_account_replaces_the_first(desk):
    """Only the last reading of a program is kept."""
    desk.read(short=95)
    change(desk.ws, provider="claude", allowed=True, account="other@example.org")
    desk.read(short=5)
    change(desk.ws, provider="claude", allowed=True, account=ACCOUNT)
    assert desk.state("short") == "unknown"


def test_an_answer_from_a_screen_that_is_behind(desk):
    """A press counts for what the person saw, and never undoes a newer answer."""
    desk.read(long=41, short=31)
    old = desk.view()["plan"]["long"]
    seen = {"until": old["until"], "step": old["step"], "expected_version": old["version"]}

    # A higher step passed since. The one answered is stored, and the higher one still asked.
    desk.read(long=61, short=31)
    desk.say("long", "go_on", **seen)
    limit = desk.view()["plan"]["long"]
    assert (limit["holds"], limit["asks"], limit["step"]) == (True, True, 60)
    assert limit["version"] == old["version"] + 1

    # The other limit has its own version. The same answer again changes nothing.
    desk.say("short", "go_on")
    desk.say("long", "go_on", **seen)
    assert desk.view()["plan"]["long"]["version"] == old["version"] + 1

    # The other way round it is refused, as is a step that nobody reached.
    refused = [
        {"reply": "stop", **seen},
        {"reply": "go_on", "step": 70},
        {"reply": "go_on", "until": settings.after(old["until"], 24 * 60)},
        {"reply": "go_on", "program": "codex"},
    ]
    for body in refused:
        with pytest.raises(DomainError) as error:
            desk.say("long", **body)
        assert error.value.code == "conflict"
    assert error.value.details["id"] == "long"

    # An answer to a lower step does not bring the higher one back.
    desk.say("long", "go_on")
    desk.say("long", "go_on", step=40)
    limit = desk.view()["plan"]["long"]
    assert (limit["holds"], limit["asks"]) == (False, False)
    assert limit["version"] == old["version"] + 2
    kinds = [e["kind"] for e in desk.ws.db.all("SELECT kind FROM events WHERE kind LIKE '%limit%'")]
    assert kinds == ["matching_limit_answered"] * 3


def test_both_limits_hold_until_the_later_reset(desk):
    """Going on past one leaves the other one in force, and each is asked by itself."""
    desk.read(short=35, long=66)
    view = desk.view()
    assert view["plan"]["held_by"] == "long" and view["resume_at"] == view["plan"]["long"]["until"]
    desk.say("long", "go_on")
    assert desk.view()["plan"]["held_by"] == "short"
    desk.say("short", "go_on")
    assert (desk.view()["state"], desk.view()["plan"]["held_by"]) == ("judging", None)

    # The week can start again before the 5 hours do.
    desk.clock.moment = desk.clock.start
    desk.clock.advance(WINDOW["long"] - HOUR)
    desk.resets["short"] = desk.clock.stamp(WINDOW["short"])
    desk.read(short=35, long=66)
    desk.say("long", "stop")
    assert desk.view()["plan"]["held_by"] == "short"


def read_without_reset(desk, used):
    """The 5 hours of a program that does not say when they start again."""
    desk.read(short=used)
    desk.answers["rate_limits"]["five_hour"]["resets_at"] = None
    desk.clock.advance(15 * 60 + 1)
    desk.ask_program()
    return desk.view()["plan"]["short"]


def refuse_go_on(desk, until):
    """Go on for a window that is not the one the checks wait for."""
    with pytest.raises(DomainError) as error:
        desk.say("short", "go_on", until=until)
    assert error.value.code == "conflict"
    assert desk.view()["plan"]["short"]["holds"]


def test_an_answer_about_a_window_that_has_ended_is_refused(desk):
    """The next one can end so soon after it that it looks like the same."""
    desk.resets["short"] = ended = desk.clock.stamp(HOUR)
    desk.read(short=35)
    assert desk.view()["plan"]["short"]["holds"]
    desk.clock.advance(31 * 60)
    desk.resets["short"] = settings.after(ended, 4)
    desk.read(short=35)
    assert ended < desk.clock.stamp()
    refuse_go_on(desk, ended)


def test_an_answer_about_another_window_is_refused_without_a_reset(desk):
    """A phone that slept shows hours that are over, and one with a wrong clock some of tomorrow."""
    ended = read_without_reset(desk, 35)["until"]
    desk.clock.advance(WINDOW["short"])
    desk.resets["short"] = desk.clock.stamp(WINDOW["short"])
    limit = read_without_reset(desk, 31)
    assert limit["holds"] and desk.clock.stamp() > ended
    refuse_go_on(desk, ended)
    refuse_go_on(desk, settings.after(limit["until"], 24 * 60))
    desk.say("short", "go_on")
    assert not desk.view()["plan"]["short"]["holds"]


def test_a_stop_can_be_taken_back_after_the_clock_went_back(desk):
    """The end of it moves with the clock, and the reading before is of no use any more."""
    desk.read(short=31)
    desk.say("short", "stop")
    desk.clock.advance(-24 * HOUR)
    assert desk.view()["plan"]["short"]["holds"]
    desk.say("short", "go_on")
    assert desk.view()["plan"] is None


def test_go_on_ends_with_the_window_whose_reset_is_known_by_then(desk):
    """The reset was not known at the Stop, is at Go on, and is not again in the next window."""
    read_without_reset(desk, 35)
    desk.say("short", "stop")
    desk.resets["short"] = reset = desk.clock.stamp(2 * HOUR)
    desk.read(short=35)
    desk.say("short", "go_on")
    limit = desk.view()["plan"]["short"]
    assert not limit["holds"] and not limit["asks"]
    desk.clock.advance(2 * HOUR)
    assert desk.clock.stamp() > reset
    limit = read_without_reset(desk, 31)
    assert limit["holds"] and limit["asks"]


@pytest.mark.parametrize("seen", [True, False])
def test_go_on_ends_with_the_window_whose_reset_is_known_later(desk, seen):
    """No reset is known at Go on. It is ``seen`` in that window, or only in the next one."""
    read_without_reset(desk, 35)
    desk.say("short", "go_on")
    desk.resets["short"] = desk.clock.stamp(HOUR)
    if seen:
        desk.read(short=36)
        assert not desk.view()["plan"]["short"]["holds"]
    desk.clock.advance(HOUR)
    desk.resets["short"] = desk.clock.stamp(5 * HOUR)
    desk.read(short=31)
    limit = desk.view()["plan"]["short"]
    assert limit["holds"] and limit["asks"]


def test_go_on_after_a_stop_of_the_window_before_lasts_as_long_as_its_own(desk):
    """The Stop had no reset, so it can end hours before the window that Go on is about."""
    end = read_without_reset(desk, 35)["until"]
    desk.say("short", "stop")
    desk.clock.advance(4 * HOUR)
    desk.resets["short"] = desk.clock.stamp(5 * HOUR)
    desk.read(short=35)
    desk.say("short", "go_on")
    while desk.clock.stamp() <= end:
        desk.read(short=35)
    limit = desk.view()["plan"]["short"]
    assert not limit["holds"] and not limit["asks"]


def test_go_on_after_a_stop_does_not_outlive_a_window_without_a_reset(desk):
    """Nobody knows whether the window of the Stop still runs, so its end is asked about again."""
    read_without_reset(desk, 35)
    desk.say("short", "stop")
    desk.clock.advance(4 * HOUR)
    read_without_reset(desk, 45)
    end = desk.view()["plan"]["short"]["until"]
    desk.say("short", "go_on")
    while desk.clock.stamp() <= end:
        desk.clock.advance(15 * 60 + 1)
        desk.ask_program()
    limit = read_without_reset(desk, 45)
    assert limit["holds"] and limit["asks"]


def test_a_stop_without_a_reset_ends_when_it_says(desk):
    """Each reading alone would put the end off by some minutes."""
    until = read_without_reset(desk, 31)["until"]
    desk.say("short", "stop")
    while settings.after(desk.clock.stamp(), 31) < until:
        limit = read_without_reset(desk, 25)
        assert (limit["until"], limit["holds"]) == (until, True)
    desk.clock.advance(31 * 60)
    assert desk.clock.stamp() >= until
    assert not desk.view()["plan"]["short"]["holds"]


def test_a_plan_with_only_a_week_has_no_stop_at_thirty(desk):
    """The 30 percent belong to the 5 hours."""
    desk.read(long=39)
    view = desk.view()
    assert (view["state"], view["plan"]["short"]) == ("judging", None)
    assert view["plan"]["long"]["minutes"] == 7 * 24 * 60
    assert view["plan"]["long"]["stops_at"] == 60


def test_the_more_distant_end_is_the_one_that_is_said(desk):
    """Beside a hold the daily limit still counts, whichever ends later."""
    ws, clock = desk.ws, desk.clock
    desk.read(short=12)
    change(ws, daily_limit=1)
    assert take(ws, desk.runner)["job"]
    day = clock.stamp(24 * HOUR)
    add(ws, "Mill")
    desk.read(short=35)
    assert (desk.view()["state"], desk.view()["resume_at"]) == ("daily_limit", day)
    assert desk.view()["daily_more"] is None
    desk.read(short=35, long=60)
    view = desk.view()
    assert (view["state"], view["resume_at"]) == ("quota_reserved", view["plan"]["long"]["until"])
    assert view["daily_more"] is None


def test_an_answer_from_before_a_change_waits_for_the_plan_too(desk):
    """The page says of it what the queue does: nothing before the limit starts again."""
    ws = desk.ws
    judge(ws, ws.list_jobs()["items"][0]["id"])
    ws.preferences.update_preferences(
        "ruled_out", {"expected_version": 0, "items": [{"text": "Travel"}]}
    )
    settings.read(ws, None)
    desk.read(short=35)
    view = desk.view()
    until = view["plan"]["short"]["until"]
    assert view["again"] == {"jobs": 1, "now": 0, "next_at": until, "settling": False}
    desk.say("short", "go_on")
    assert desk.view()["again"] == {"jobs": 1, "now": 1, "next_at": None, "settling": False}


def test_without_a_job_nothing_is_held(desk):
    """Nobody waits, so there is nothing to say but how much is used."""
    desk.read(short=35)
    desk.ws.db.execute("UPDATE jobs SET triage='dismissed',dismissed_at=?", (desk.clock.stamp(),))
    view = desk.view()
    assert (view["state"], view["resume_at"]) == ("nothing_waiting", None)
    assert view["plan"]["held_by"] == "short"


@pytest.mark.parametrize("reply", [None, "stop"])
def test_a_check_that_is_out_is_finished(desk, reply):
    """The limit passes in the middle of a check: its answer counts, and no other job goes out."""
    ws = desk.ws
    desk.read(short=29.9)
    job = take(ws, desk.runner)["job"]["id"]
    add(ws, "Mill")
    desk.read(short=31)
    if reply:
        desk.say("short", reply)
    with acting_as(desk.runner):
        assert ws.judge_jobs(answer(desk.ws, job))["succeeded"] == 1
    report(ws, desk.runner, "ready", job)
    assert take(ws, desk.runner)["wait"] == "quota_reserved"


def test_a_limit_that_is_reached_waits_for_its_reset(desk):
    """The reading that names the reset may come after the program's report, and is then replaced."""
    ws, clock = desk.ws, desk.clock
    desk.read(short=28)
    job = take(ws, desk.runner)["job"]["id"]
    report(ws, desk.runner, "pending_quota", job)
    assert desk.view()["resume_at"] == clock.stamp(HOUR)
    desk.read(short=100)
    assert take(ws, desk.runner)["wait"] == "pending_quota"
    reset = desk.view()["resume_at"]
    assert reserve.is_close(reset, desk.resets["short"])

    # After the reset the 60 minutes of an unknown end do not begin again.
    clock.moment = clock.start
    clock.advance(WINDOW["short"] + 2)
    desk.resets["short"] = clock.stamp(WINDOW["short"])
    desk.ask_program()
    desk.read(short=1)
    assert take(ws, desk.runner)["job"]["id"] == job


def test_a_reached_limit_can_start_again_early_or_stay_unknown(desk):
    """A new reading ends the wait only if an earlier one had named the full limit."""
    ws = desk.ws
    desk.read(long=100)
    job = take(ws, desk.runner)
    assert job["wait"] == "quota_reserved"
    desk.say("long", "go_on")
    job = take(ws, desk.runner)["job"]["id"]
    report(ws, desk.runner, "pending_quota", job)
    assert desk.view()["resume_at"] == desk.view()["plan"]["long"]["until"]
    desk.read(long=75)
    assert take(ws, desk.runner)["job"]["id"] == job
    # A limit of one model stands in no reading.
    report(ws, desk.runner, "pending_quota", job)
    desk.read(long=76)
    view = desk.view()
    assert (view["state"], view["resume_at"]) == ("pending_quota", desk.clock.stamp(45 * 60 - 1))


def test_a_reached_limit_goes_on_no_earlier_than_a_hold(desk):
    """Both 5 hours that are used up and a week over its share: the later end is the true one."""
    desk.read(short=100, long=65)
    desk.say("long", "go_on")
    desk.say("short", "go_on")
    job = take(desk.ws, desk.runner)["job"]["id"]
    report(desk.ws, desk.runner, "pending_quota", job)
    assert reserve.is_close(desk.view()["resume_at"], desk.resets["short"])
    desk.read(short=100, long=70)
    desk.say("long", "stop")
    view = desk.view()
    assert (view["state"], view["resume_at"]) == ("pending_quota", view["plan"]["long"]["until"])


@pytest.mark.parametrize("state", ["failed", "daily_limit"])
def test_no_other_wait_ends_before_a_hold(desk, state):
    """A failed check is not tried again meanwhile, and the next day brings none either."""
    desk.read(long=41)
    change(desk.ws, daily_limit=1)
    job = take(desk.ws, desk.runner)["job"]["id"]
    if state == "failed":
        report(desk.ws, desk.runner, "failed", job)
    else:
        desk.ws.db.execute(
            "UPDATE jobs SET triage='dismissed',dismissed_at=?", (desk.clock.stamp(),)
        )
    assert desk.view()["resume_at"] < desk.view()["plan"]["long"]["until"]
    desk.say("long", "stop")
    view = desk.view()
    assert (view["state"], view["resume_at"]) == (state, view["plan"]["long"]["until"])


def test_a_clock_that_was_ahead_ends_no_later_than_one_window(desk):
    """A stop given in a wrong month does not last until that month."""
    desk.clock.advance(200 * 24 * HOUR)
    desk.resets["short"] = desk.clock.stamp(WINDOW["short"])
    desk.read(short=35)
    desk.say("short", "stop")
    desk.clock.moment = desk.clock.start
    assert desk.state("short") == "stopped"
    assert desk.view()["resume_at"] == desk.clock.stamp(WINDOW["short"] + 300)
    desk.clock.advance(WINDOW["short"] + 300)
    assert desk.state("short") == "unknown"


def test_a_restore_keeps_the_answers_of_this_computer(desk, tmp_path):
    """They belong to its plan, as the readings do."""
    desk.read(short=35)
    backup = tmp_path / "before.sqlite"
    desk.ws.db.backup(backup)
    desk.say("short", "stop")
    said = desk.ws.get_settings("matching_runtime")["data"]["answers"]
    restore_database(desk.ws, backup)
    assert desk.ws.get_settings("matching_runtime")["data"]["answers"] == said


def test_a_waiting_runner_brings_a_new_reading_and_hears_no_percent(client, desk, token):
    """The service asks again while a limit holds. The runner hears only when to come back."""
    path = "/api/v1/matching"
    desk.read(short=35)
    headers = token(scope="matching")["headers"]
    reads = desk.reads
    desk.clock.advance(15 * 60 + 1)
    desk.answers["rate_limits"]["five_hour"]["utilization"] = 8
    waits = [
        client.post(path + "/next", headers=headers, json={}).raise_for_status().json()
        for _ in range(2)
    ]
    assert [wait["wait"] for wait in waits] == ["quota_reserved", "check_cli"]
    assert waits[0]["resume_at"] and "plan" not in waits[0]
    assert desk.reads == reads + 1
    limit = client.get(path).json()["plan"]["short"]
    assert (limit["used_percent"], limit["asks"], limit["holds"]) == (8, False, False)
    desk.read(short=52.9)
    desk.poll()
    limit = client.get(path).json()["plan"]["short"]
    body = {
        "program": "claude",
        "limit": "short",
        "answer": "go_on",
        "expected_version": limit["version"],
    }
    body |= {name: limit[name] for name in ("until", "step")}
    assert client.patch(path, headers=headers, json={"limit": body}).status_code == 403
    before = desk.ws.get_settings("matching")
    for more in ({"expected_version": before["version"]}, {"daily_limit": 5}, {"enabled": False}):
        both = client.patch(path, json={"limit": body} | more)
        assert both.status_code == 422 and "in separate calls" in both.text
    after = client.patch(path, json={"limit": body})
    assert (after.status_code, after.json()["state"]) == (200, "judging")
    assert after.json()["plan"]["short"]["step"] == 50
    for wrong in ({"step": 45}, {"step": 100}, {"answer": "maybe"}, {"until": "soon"}):
        assert client.patch(path, json={"limit": body | wrong}).status_code == 422
    again = client.patch(path, json={"limit": body | {"answer": "stop"}})
    assert (again.status_code, again.json()["error"]["code"]) == (409, "conflict")
    assert desk.ws.get_settings("matching") == before


def test_the_persons_own_program_still_judges(desk):
    """Only the automatic checks wait."""
    desk.read(short=95, long=95)
    job = add(desk.ws, "Mill")
    assert desk.view()["state"] == "quota_reserved"
    assert desk.ws.judge_jobs(answer(desk.ws, job))["succeeded"] == 1
