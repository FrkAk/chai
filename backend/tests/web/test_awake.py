"""Keeping the computer awake: when the program of the system runs, and that it never stays behind.

The programs are stand-ins in a folder of their own, and nothing else is in PATH.
"""

import logging
import os
import shutil
import signal
import subprocess
import sys

import pytest

from assistant.test_helper import until
from chai.store.operations import open_continuity
from chai.web import awake
from chai.web.app import create_app
from web.test_phone import running

WHY = "Chai checks jobs and opens on your phone"
CAFFEINATE = """#!/bin/sh
echo "$$ $*" >> "$0.log"
while kill -0 "$3"; do sleep 0.05; done
"""
INHIBIT = """#!/bin/sh
echo "$$ $*" >> "$0.log"
cat
"""
PMSET = """#!/bin/sh
echo "$*" >> "$0.log"
exec cat "$0.says"
"""
CAT = """#!/bin/sh
echo "$$ $*" >> "$0.log"
exec {cat} "$@"
"""
CHAI = """
import sys, time
from chai.web import awake
sys.platform = sys.argv[1]
awake.plugged = awake.chosen = lambda *_: True
awake.in_container = lambda: False
awake.Awake(None)
time.sleep(60)
"""


@pytest.fixture
def programs(tmp_path, monkeypatch):
    """A folder with a stand-in for each system, in place of every program of this computer."""
    folder = tmp_path / "programs"
    folder.mkdir()
    for name, text in {
        "caffeinate": CAFFEINATE,
        "gnome-session-inhibit": INHIBIT,
        "pmset": PMSET,
        "cat": CAT.format(cat=shutil.which("cat")),
    }.items():
        (folder / name).write_text(text)
        (folder / name).chmod(0o755)
    (folder / "sleep").symlink_to(shutil.which("sleep"))
    monkeypatch.setenv("PATH", str(folder))
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "ubuntu:GNOME")
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(awake, "in_container", lambda: False)
    monkeypatch.setattr(awake, "SUPPLIES", tmp_path / "supplies")
    monkeypatch.setattr(awake, "LOOK_SECONDS", 0.05)
    return folder


def started(folder, name="gnome-session-inhibit"):
    """The process number and the arguments of every start so far."""
    log = folder / f"{name}.log"
    lines = log.read_text().splitlines() if log.exists() else []
    return [(int(number), words) for number, _, words in (one.partition(" ") for one in lines)]


def alive(number):
    """Whether a process runs."""
    try:
        os.kill(number, 0)
    except ProcessLookupError:
        return False
    return True


def awake_now(folder):
    """Whether the last stand-in and the ``cat`` it runs are both there."""
    return all(
        (runs := started(folder, name)) and alive(runs[-1][0])
        for name in ("gnome-session-inhibit", "cat")
    )


def asleep(folder):
    """Whether nothing that was ever started is left."""
    return not any(
        alive(number)
        for name in ("gnome-session-inhibit", "cat")
        for number, _ in started(folder, name)
    )


def switch(computer, on):
    """Press the switch and return what Settings then shows."""
    return computer.patch("/awake", json={"on": on}).raise_for_status().json()


@pytest.mark.parametrize(
    "system, desktop, name, arguments",
    [
        ("darwin", "", "caffeinate", "-i -w {chai}"),
        (
            *("linux", "ubuntu:GNOME", "gnome-session-inhibit"),
            f"--app-id chai --reason {WHY} --inhibit suspend cat",
        ),
    ],
)
def test_the_program_ends_with_a_chai_that_was_killed(
    programs, monkeypatch, system, desktop, name, arguments
):
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", desktop)
    names = [name] if name == "caffeinate" else [name, "cat"]
    with subprocess.Popen([sys.executable, "-c", CHAI, system]) as chai:
        try:
            until(lambda: all(started(programs, one) for one in names))
        finally:
            chai.send_signal(signal.SIGKILL)
    [(_, used)] = started(programs, name)
    assert used == arguments.format(chai=chai.pid)
    until(lambda: not any(alive(started(programs, one)[0][0]) for one in names), seconds=5)


def test_the_switch_holds_until_it_is_off_and_over_a_restart(app, programs, owner_session):
    with running(app, owner_session) as computer:
        assert computer.get("/awake").json() == {"on": False, "problem": None}
        assert not started(programs)
        assert switch(computer, True) == {"on": True, "problem": None}
        assert awake_now(programs)
        assert switch(computer, False) == {"on": False, "problem": None}
        assert asleep(programs)
        switch(computer, True)
    assert asleep(programs)
    again = create_app(app.state.workspace.db.path, start_worker=False)
    with running(again, owner_session):
        until(lambda: awake_now(programs))
    assert asleep(programs)


def test_on_battery_the_computer_sleeps_as_before(app, programs, owner_session):
    battery, mouse = (awake.SUPPLIES / name / "uevent" for name in ("BAT0", "hidpp_battery_0"))
    for file in (battery, mouse):
        file.parent.mkdir(parents=True)
    battery.write_bytes(b"POWER_SUPPLY_MANUFACTURER=\xff\nPOWER_SUPPLY_STATUS=Discharging\n")
    mouse.write_text("POWER_SUPPLY_STATUS=Discharging\nPOWER_SUPPLY_SCOPE=Device\n")
    with running(app, owner_session) as computer:
        assert switch(computer, True) == {"on": True, "problem": None}
        assert not started(programs)
        battery.write_text("POWER_SUPPLY_STATUS=Charging\n")
        until(lambda: awake_now(programs))
        battery.write_text("POWER_SUPPLY_STATUS=Discharging\n")
        until(lambda: asleep(programs))


def test_a_mac_is_asked_for_its_power(app, programs, owner_session, monkeypatch):
    says = programs / "pmset.says"
    says.write_text("Now drawing from 'Battery Power'\n")
    monkeypatch.setattr(sys, "platform", "darwin")

    def runs():
        """Whether each program so far still runs."""
        return [alive(number) for number, _ in started(programs, "caffeinate")]

    with running(app, owner_session) as computer:
        assert switch(computer, True) == {"on": True, "problem": None}
        assert runs() == []
        says.write_text("Now drawing from 'AC Power'\n")
        until(lambda: runs() == [True])
        # Without an answer it may be on battery.
        says.unlink()
        until(lambda: runs() == [False])
        until(lambda: computer.get("/awake").json()["problem"])
    assert set((programs / "pmset.log").read_text().splitlines()) == {"-g batt"}


def test_a_system_that_refuses_is_named_and_asked_again(app, programs, owner_session, caplog):
    program = programs / "gnome-session-inhibit"
    program.write_text("#!/bin/sh\nexit 1\n")
    with running(app, owner_session) as computer, caplog.at_level(logging.WARNING, "chai"):
        problem = "Chai could not keep this computer awake. It tries again."
        assert switch(computer, True) == {"on": True, "problem": problem}
        program.write_text(INHIBIT)
        until(lambda: awake_now(programs))
        until(lambda: computer.get("/awake").json()["problem"] is None)
        # Somebody else can end the program too.
        os.kill(started(programs)[-1][0], signal.SIGKILL)
        until(lambda: len(started(programs)) == 2 and awake_now(programs))
    assert asleep(programs)
    assert [one.message for one in caplog.records if one.name == awake.__name__] == [
        "Could not keep this computer awake."
    ]


def test_a_restore_ends_it_at_once(app, programs, owner_session, monkeypatch):
    monkeypatch.setattr(awake, "LOOK_SECONDS", 60)
    with running(app, owner_session) as computer:
        switch(computer, True)
        backup = computer.get("/backup").content
        computer.post("/backup/restore", content=backup).raise_for_status()
        assert not awake.chosen(app.state.workspace) and asleep(programs)


def test_a_copy_without_its_marker_starts_nothing(app):
    workspace = app.state.workspace
    workspace.set_settings("awake", {"on": True})
    workspace.set_settings("continuity", {"digest": "synthetic"})
    open_continuity(workspace.db)
    assert not awake.chosen(workspace)


def test_it_needs_no_phone(app, programs, owner_session, monkeypatch):
    """Behind an address of its own, chai has no door for phones."""
    monkeypatch.setenv("CHAI_PUBLIC_URL", "https://chai.example.org")
    with running(app, owner_session) as computer:
        assert computer.get("/phone").status_code == 409
        assert switch(computer, True)["on"] and awake_now(programs)


@pytest.mark.parametrize(
    "reason, sentence",
    [
        ("container", "Chai runs in a container, so it cannot keep this computer awake."),
        (
            "program",
            "Chai cannot keep this computer awake, because gnome-session-inhibit is not installed.",
        ),
        ("KDE", "Chai cannot keep this computer awake on this desktop."),
        ("", "Chai cannot keep this computer awake on this desktop."),
        ("demo", "The demo does not keep this computer awake."),
    ],
)
def test_a_chai_that_cannot_do_it_says_why(client, programs, monkeypatch, reason, sentence):
    if reason == "container":
        monkeypatch.setattr(awake, "in_container", lambda: True)
    elif reason == "program":
        (programs / "gnome-session-inhibit").unlink()
    elif reason != "demo":
        monkeypatch.setenv("XDG_CURRENT_DESKTOP", reason)
    for refused in (
        client.get("/api/v1/awake"),
        client.patch("/api/v1/awake", json={"on": True}),
    ):
        assert (refused.status_code, refused.json()["error"]["message"]) == (409, sentence)
