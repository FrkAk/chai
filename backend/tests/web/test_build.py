"""What a start installs and builds, in an invented checkout with programs that stand in for
Node and npm. The fake build copies the source into the page, so a test sees which one it is."""

import os
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from chai.web import build

ROOT = Path(__file__).resolve().parents[3]
NPM = f"""#!{sys.executable}
import os, pathlib, sys, time

here = pathlib.Path.cwd()
with open({{log!r}}, "a") as log:
    log.write(sys.argv[1] + " " + here.relative_to({{root!r}}).parts[0] + "\\n")
if sys.argv[1] == "ci":
    lock = (here / "package-lock.json").read_text()
    (here / "node_modules").mkdir()
    if os.environ.get("NODE_ENV") != "production" or "--include=dev" in sys.argv:
        (here / "node_modules/lock").write_text(lock)
    text = lock
else:
    if not (here / "node_modules/lock").is_file():
        sys.exit("tsc: command not found")
    text = (here / "src/main.tsx").read_text()
    out = pathlib.Path(sys.argv[sys.argv.index("--outDir") + 1])
    out.mkdir()
    (out / "index.html").write_text(text)
if text == "slow":
    time.sleep(2)
if text == "endless":
    time.sleep(60)
if text == "broken":
    sys.exit("npm error this line says why")
"""


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    """An invented checkout that was only cloned, and the calls of its npm."""
    root = tmp_path / "with space"
    (root / "frontend").mkdir(parents=True)
    for name in build.PACKAGES:
        (root / "frontend" / name).write_text("first")
    (root / "frontend/src").mkdir()
    (root / "frontend/src/main.tsx").write_text("first")
    log = tmp_path / "log"
    log.touch()
    programs = tmp_path / "programs"
    programs.mkdir()
    script(programs / "node", "#!/bin/sh\necho v26.1.0\n")
    script(programs / "npm", NPM.format(log=str(log), root=str(root)))
    monkeypatch.setenv("PATH", f"{programs}:/usr/bin:/bin")
    monkeypatch.delenv("CHAI_FRONTEND", raising=False)
    monkeypatch.setattr(build, "FRONTEND", root / "frontend")

    def calls():
        """What npm was asked since the last look."""
        lines = log.read_text().splitlines()
        log.write_text("")
        return lines

    return root, calls


def script(path, text):
    """An executable file."""
    path.write_text(text)
    path.chmod(0o755)


def tree(root):
    """Every file and folder under ``root``, with the content of the files."""
    return {path: path.is_file() and path.read_bytes() for path in root.rglob("*")}


ALL = ["ci frontend", "run frontend"]


def test_the_first_start_makes_everything_and_the_second_nothing(checkout, capsys):
    root, calls = checkout
    assert build.prepare() is True
    assert calls() == ALL
    assert (root / "frontend/dist/index.html").read_text() == "first"
    assert not list(root.rglob("*.tmp"))
    assert "This takes a few minutes the first time." in capsys.readouterr().out

    made = tree(root)
    assert build.prepare() is False
    assert calls() == [] and tree(root) == made
    assert capsys.readouterr() == ("", "")


def test_only_what_changed_is_made_again(checkout):
    root, calls = checkout
    build.prepare()
    calls()

    (root / "frontend/src/.DS_Store").touch()
    assert build.prepare() is False
    (root / "frontend/src/main.tsx").write_text("second")
    build.prepare()
    assert calls() == ["run frontend"]
    assert (root / "frontend/dist/index.html").read_text() == "second"

    (root / "frontend/src/more.tsx").touch()
    build.prepare()
    (root / "frontend/src/more.tsx").unlink()
    build.prepare()
    assert calls() == ["run frontend"] * 2

    (root / "frontend/package-lock.json").write_text("second")
    build.prepare()
    assert calls() == ALL
    assert (root / "frontend/node_modules/lock").read_text() == "second"

    # Built by hand: nothing says from which files.
    (root / "frontend/dist" / build.MADE_FROM).unlink()
    build.prepare()
    assert calls() == ["run frontend"]


@pytest.mark.parametrize("file", ["src/main.tsx", "package-lock.json"])
def test_a_broken_build_keeps_the_old_dashboard_and_is_tried_again(checkout, capsys, file):
    root, calls = checkout
    build.prepare()
    old = tree(root / "frontend/dist")
    (root / "frontend" / file).write_text("broken")
    for _ in range(2):
        calls()
        assert build.prepare() is True
        assert calls()
        assert tree(root / "frontend/dist") == old
        errors = capsys.readouterr().err
        assert "goes on with the old one" in errors and "this line says why" in errors
    (root / "frontend" / file).write_text("good")
    build.prepare()
    assert capsys.readouterr().err == ""
    assert build.prepare() is False


def test_a_first_build_that_breaks_ends_the_start(checkout):
    root, _ = checkout
    (root / "frontend/src/main.tsx").write_text("broken")
    with pytest.raises(SystemExit, match="could not build its dashboard.*offline(?s:.*)says why"):
        build.prepare()
    assert not (root / "frontend/dist").exists() and not list(root.rglob("*.tmp"))


def test_a_shell_set_to_production_still_installs_what_the_build_needs(checkout, monkeypatch):
    root, _ = checkout
    monkeypatch.setenv("NODE_ENV", "production")
    build.prepare()
    assert (root / "frontend/dist/index.html").read_text() == "first"


def test_a_missing_package_is_installed_at_the_next_start(checkout):
    """npm said it was done, so only the build that fails shows that a package is missing."""
    root, calls = checkout
    build.prepare()
    (root / "frontend/node_modules/lock").unlink()
    (root / "frontend/dist/index.html").unlink()
    (root / "frontend/src/main.tsx").write_text("second")
    calls()
    with pytest.raises(SystemExit, match="command not found"):
        build.prepare()
    build.prepare()
    assert calls() == ["run frontend", "ci frontend", "run frontend"]
    assert (root / "frontend/dist/index.html").read_text() == "second"


def test_a_dashboard_that_a_running_chai_serves_stays(checkout, monkeypatch, capsys):
    """Its page would ask for files that are gone."""
    root, calls = checkout
    monkeypatch.setattr(build, "frontend_dir", lambda: root / "frontend/dist")
    with build.serving():  # there is none yet, so nothing is held back
        build.prepare()
    calls()
    (root / "frontend/src/main.tsx").write_text("second")
    old = tree(root / "frontend/dist")
    with build.serving():
        build.prepare()
        assert calls() == [] and tree(root / "frontend/dist") == old
        assert "stop that chai and start again" in capsys.readouterr().err
    build.prepare()
    assert calls() == ["run frontend"]


def test_a_stop_while_the_new_dashboard_moves_in_puts_the_old_one_back(checkout, monkeypatch):
    root, _ = checkout
    build.prepare()
    old = tree(root / "frontend/dist")
    (root / "frontend/src/main.tsx").write_text("second")
    rename = Path.rename

    def stopped(path, target):
        """Ctrl+C when the old one has left its place and the new one is not there yet."""
        if path.name == "dist" and target == root / "frontend/dist":
            raise KeyboardInterrupt
        return rename(path, target)

    monkeypatch.setattr(Path, "rename", stopped)
    with pytest.raises(SystemExit) as end:
        build.prepare()
    assert end.value.code == 130
    assert tree(root / "frontend/dist") == old and not list(root.rglob("*.tmp"))


def test_chai_starts_from_a_folder_it_may_not_write_to(checkout, capsys):
    """Somebody else installed it. The old dashboard stays and is used."""
    if os.geteuid() == 0:
        pytest.skip("root may write everywhere")
    root, _ = checkout
    build.prepare()
    (root / "frontend/src/main.tsx").write_text("second")
    before = tree(root)
    folders = [root / "frontend", root / "frontend/node_modules"]
    for folder in folders:
        folder.chmod(0o500)
    try:
        build.prepare()
    finally:
        for folder in folders:
            folder.chmod(0o700)
    assert "goes on with the old one" in capsys.readouterr().err
    assert tree(root) == before


@pytest.mark.parametrize(
    ("node", "npm", "found"),
    [
        (None, True, "no Node"),
        ("v24.11.1", True, "Node v24.11.1"),
        ("v26.1.0", False, "Node v26.1.0 without npm"),
        ("not a version", True, "no Node"),
    ],
)
@pytest.mark.parametrize("old", [False, True], ids=["first", "later"])
def test_without_the_right_node_nothing_changes(
    checkout, tmp_path, monkeypatch, capsys, old, node, npm, found
):
    """Only a chai without any dashboard does not start."""
    root, calls = checkout
    if old:
        build.prepare()
        calls()
        (root / "frontend/src/main.tsx").write_text("second")
    programs = tmp_path / "other programs"
    programs.mkdir()
    if node:
        script(programs / "node", f"#!/bin/sh\necho {node}\n")
    if npm:
        (programs / "npm").symlink_to(tmp_path / "programs/npm")
    monkeypatch.setenv("PATH", str(programs))
    before = tree(root)
    if old:
        assert build.prepare() is False
        message = capsys.readouterr().err
        assert "starts with the old parts" in message
    else:
        with pytest.raises(SystemExit) as stopped:
            build.prepare()
        message = str(stopped.value)
    assert f"This computer has {found}. " in message
    assert f"Node {build.NODE} or newer" in message and "https://nodejs.org/" in message
    assert tree(root) == before and calls() == []


@pytest.mark.parametrize("number", [signal.SIGINT, signal.SIGKILL])
def test_a_stopped_build_harms_nothing_and_the_next_start_finishes(checkout, number):
    root, calls = checkout
    build.prepare()
    calls()
    old = tree(root / "frontend/dist")
    (root / "frontend/src/main.tsx").write_text("endless")
    # A background shell job would hand its ignored SIGINT down to the start.
    code = (
        "import pathlib, signal, sys; from chai.web import build; "
        "signal.signal(signal.SIGINT, signal.default_int_handler); "
        "build.FRONTEND = pathlib.Path(sys.argv[1]); build.prepare()"
    )
    with subprocess.Popen(
        [sys.executable, "-c", code, root / "frontend"], stderr=subprocess.PIPE, text=True
    ) as start:
        deadline = time.monotonic() + 30
        while not (root / "frontend/dist.tmp/dist/index.html").exists():
            assert start.poll() is None and time.monotonic() < deadline
            time.sleep(0.02)
        start.send_signal(number)
        _, errors = start.communicate(timeout=30)
    assert start.returncode == (130 if number == signal.SIGINT else -number)
    assert errors == ""
    assert tree(root / "frontend/dist") == old
    (root / "frontend/src/main.tsx").write_text("second")
    build.prepare()
    assert (root / "frontend/dist/index.html").read_text() == "second"
    assert not list(root.rglob("*.tmp"))


def test_two_starts_at_once_build_once(checkout, capsys):
    root, calls = checkout
    (root / "frontend/src/main.tsx").write_text("slow")
    with ThreadPoolExecutor(2) as starts:
        assert list(starts.map(lambda _: build.prepare(), range(2))) == [True, True]
    assert calls() == ALL
    assert "Another start is already installing" in capsys.readouterr().out


def test_a_step_that_takes_too_long_says_so(checkout, monkeypatch):
    monkeypatch.setattr(build, "execute", lambda *_: None)
    with pytest.raises(ChildProcessError, match="not done after 10 minutes"):
        build._run(["npm", "run", "build"], build.FRONTEND, 10)


def test_a_dashboard_from_elsewhere_needs_no_node(checkout, tmp_path, monkeypatch):
    root, calls = checkout
    monkeypatch.setenv("PATH", "")
    monkeypatch.setenv("CHAI_FRONTEND", str(tmp_path))
    assert build.prepare() is False
    monkeypatch.delenv("CHAI_FRONTEND")
    (root / "frontend/package.json").unlink()
    assert build.prepare() is False
    assert calls() == []


def test_every_named_source_is_in_the_checkout():
    assert build.FRONTEND == ROOT / "frontend"
    assert [name for name in build.SOURCES if not (build.FRONTEND / name).exists()] == []
