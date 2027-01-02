"""No process of a CLI outlives its run, however either of them ends."""

import fcntl
import json
import os
import resource
import selectors
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from chai.assistant import process
from processes import clock_starts

# Starts one child per way to be missed, then ends or waits. Without Linux, a child with its own
# session ends only with a CLI that is stopped.
CLI = """
import json, os, signal, subprocess, sys, time
sleep = [sys.executable, "-c", "import signal, time;"
         "[signal.signal(n, signal.SIG_IGN) for n in (signal.SIGINT, signal.SIGTERM)];"
         "print(flush=True); time.sleep(600)"]
silent = {"stdin": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
plain = subprocess.Popen(sleep, stdout=subprocess.PIPE)
closed = subprocess.Popen(sleep, stdout=subprocess.PIPE, **silent)
children = [plain, closed]
folder, ending = sys.argv[1:]
if sys.platform == "linux" or ending == "waits":
    silent["start_new_session"] = True
    children.append(subprocess.Popen(sleep, stdout=subprocess.PIPE, **silent))
for child in children:
    child.stdout.readline()
if ending in ("waits", "fails"):
    signal.signal(signal.SIGINT, lambda *_: open(folder + "/asked", "w").close())
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
with open(folder + "/pids.part", "w") as pids:
    json.dump([os.getpid(), *(child.pid for child in children)], pids)
os.rename(folder + "/pids.part", folder + "/pids")
if ending == "killed":
    os.kill(os.getpid(), signal.SIGKILL)
if ending in ("waits", "fails"):
    time.sleep(600)
print("done")
"""


def left(folder):
    """The processes of the CLI in ``folder`` that still exist, ended but unreaped ones too."""
    found = []
    for pid in json.loads((folder / "pids").read_text()):
        try:
            os.kill(pid, 0)
            found.append(pid)
        except ProcessLookupError:
            continue
    return found


def assert_none_left(folder, seconds=0 if sys.platform == "linux" else 5):
    """Elsewhere than on Linux, the system reaps ended orphans and may take a moment."""
    deadline = time.monotonic() + seconds
    while found := left(folder):
        assert time.monotonic() < deadline, f"still there: {found}"
        time.sleep(0.02)


@pytest.fixture
def elsewhere(tmp_path, monkeypatch):
    """Supervise without the help of Linux. Returns a function that puts a program in place of ps."""
    copy = tmp_path / "process.py"

    def use(ps):
        """Run the supervisor from a copy that calls ``ps``."""
        source = Path(process.__file__).read_text()
        for old, new in {'sys.platform == "linux"': "False", '"/bin/ps"': repr(str(ps))}.items():
            assert old in source
            source = source.replace(old, new)
        copy.write_text(source)
        monkeypatch.setattr(process, "__file__", str(copy))

    return use


@pytest.fixture
def high(monkeypatch):
    """Number new pipes as in a service with over a thousand open files."""
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    pipe = os.pipe

    def numbered():
        """A pipe whose ends are both above 1023."""
        ends = pipe()
        moved = tuple(fcntl.fcntl(end, fcntl.F_DUPFD_CLOEXEC, 1024) for end in ends)
        for end in ends:
            os.close(end)
        return moved

    resource.setrlimit(resource.RLIMIT_NOFILE, (2048, hard))
    monkeypatch.setattr(os, "pipe", numbered)
    yield
    resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))


ENDINGS = pytest.mark.parametrize(
    ("ending", "result"),
    [("exits", (0, "done\n", "")), ("killed", (-9, "", "")), ("waits", None)],
)


@ENDINGS
def test_nothing_is_left_when_execute_returns(tmp_path, monkeypatch, ending, result):
    """Children that ignore signals, closed their streams or left the group are ended too."""
    clock_starts(monkeypatch, (tmp_path / "pids").exists)
    argv = [sys.executable, "-c", CLI, str(tmp_path), ending]
    timeout = 1 if ending == "waits" else 30
    assert process.execute(argv, dict(os.environ), tmp_path, "", timeout, grace=0.1) == result
    assert_none_left(tmp_path)


@ENDINGS
def test_pipes_of_high_numbers_change_nothing(tmp_path, monkeypatch, high, ending, result):
    """The supervisor watches them like any other."""
    test_nothing_is_left_when_execute_returns(tmp_path, monkeypatch, ending, result)


def test_an_error_of_the_supervisor_leaves_nothing(tmp_path, monkeypatch):
    """It ends the CLI and its children before it gives up."""
    broken = tmp_path / "process.py"
    source = Path(process.__file__).read_text()
    assert source.count("poll.poll(20)") == 1
    failing = "Path(argv[-2], 'pids').exists() and 1 / 0"
    broken.write_text(source.replace("poll.poll(20)", failing))
    monkeypatch.setattr(process, "__file__", str(broken))
    argv = [sys.executable, "-c", CLI, str(tmp_path), "fails"]
    with pytest.raises(OSError, match="no supervisor"):
        process.execute(argv, dict(os.environ), tmp_path, "", 30)
    assert_none_left(tmp_path)


@pytest.mark.parametrize("grace", [0, 1])
def test_without_linux_a_stop_ends_detached_children_too(tmp_path, monkeypatch, elsewhere, grace):
    """Also those of a detached child, and when the CLI follows SIGINT and leaves them alone."""
    elsewhere("/bin/ps")
    clock_starts(monkeypatch, (tmp_path / "pids").exists)
    detach = "import subprocess, sys; subprocess.run(sys.argv[1:], start_new_session=True)"
    argv = [sys.executable, "-c", detach, sys.executable, "-c", CLI, str(tmp_path), "waits"]
    assert process.execute(argv, dict(os.environ), tmp_path, "", 1, grace=grace) is None
    assert_none_left(tmp_path, 5)


@pytest.mark.parametrize("ps", ["missing", "hangs", "ends within a line"])
def test_a_stop_without_an_answer_of_ps_still_ends_the_group(tmp_path, monkeypatch, elsewhere, ps):
    """The CLI gets its grace, and only the child with a session of its own survives."""
    programs = {
        "hangs": "exec sleep 600",
        # Only once the CLI has its signal, so in the last look.
        "ends within a line": '[ -e asked ] && echo 12 || exec /bin/ps "$@"',
    }
    program = tmp_path / "ps"
    if ps in programs:
        program.write_text(f"#!/bin/sh\n{programs[ps]}\n")
        program.chmod(0o700)
    elsewhere(program)
    clock_starts(monkeypatch, (tmp_path / "pids").exists)
    argv = [sys.executable, "-c", CLI, str(tmp_path), "waits"]
    assert process.execute(argv, dict(os.environ), tmp_path, "", 1, grace=1) is None
    own = json.loads((tmp_path / "pids").read_text())[-1]
    os.kill(own, signal.SIGKILL)  # fails if it had ended
    assert_none_left(tmp_path, 5)
    assert (tmp_path / "asked").exists()


@pytest.mark.parametrize("stranger", [True, False])
def test_a_number_given_out_again_gets_no_signal(stranger):
    """The start time tells a process that ``ps`` named before from a later one."""
    code = """
import subprocess, sys
from chai.assistant import process
sys.platform = "darwin"
known = process._tree(int(sys.argv[1]), {})
assert list(known) == [int(sys.argv[1])]
if sys.argv[2] == "True":
    known = dict.fromkeys(known, [b"another", b"time"])
process._end(subprocess.Popen(["/bin/sh", "-c", "exit"]), known)
"""
    with subprocess.Popen(["/bin/sleep", "600"]) as other:
        argv = [sys.executable, "-c", code, str(other.pid), str(stranger)]
        try:
            subprocess.run(argv, check=True, timeout=30)
            if stranger:
                assert other.poll() is None
            else:
                assert other.wait(5) == -signal.SIGKILL
        finally:
            other.kill()


def test_nothing_is_left_when_the_runner_is_killed(tmp_path):
    """SIGKILL leaves the runner no time, and its CLI ignores every other signal."""
    argv = [sys.executable, "-c", CLI, str(tmp_path), "waits"]
    code = (
        "import os, sys; from chai.assistant import process\n"
        "process.execute(sys.argv[1:], dict(os.environ), None, '', 60, grace=10)"
    )
    with subprocess.Popen([sys.executable, "-c", code, *argv]) as runner:
        deadline = time.monotonic() + 30
        while not (tmp_path / "pids").exists():
            assert time.monotonic() < deadline, "the CLI did not start"
            time.sleep(0.02)
        assert len(left(tmp_path)) >= 3
        runner.send_signal(signal.SIGKILL)
    assert_none_left(tmp_path, 5)


@pytest.mark.parametrize("missing", ["supervisor", "orphans"])
def test_without_supervision_nothing_starts(tmp_path, monkeypatch, missing):
    """The CLI never runs when its children could get away."""
    argv = ["/bin/sh", "-c", "touch started"]
    if missing == "supervisor":
        monkeypatch.setattr(sys, "executable", "/nonexistent/python")
    else:
        broken = tmp_path / "process.py"
        source = Path(process.__file__).read_text()
        assert source.count("prctl(36, 1") == 1
        broken.write_text(source.replace("prctl(36, 1", "prctl(-1, 1"))
        monkeypatch.setattr(process, "__file__", str(broken))
    if missing == "supervisor" or sys.platform == "linux":
        with pytest.raises(OSError):
            process.execute(argv, {}, tmp_path, "", 10)
        assert not (tmp_path / "started").exists()


def test_a_cli_that_cannot_start_is_an_error(tmp_path):
    """The caller learns the reason as if it had started the CLI itself."""
    with pytest.raises(FileNotFoundError):
        process.execute(["/nonexistent/cli"], {}, tmp_path, "", 10)


def test_replies_to_lines_in_one_write_arrive_in_order(tmp_path):
    """The CLI waits for both replies before it writes anything else."""
    program = """
import os, sys
assert input() == "start"
os.write(1, b'first\\nsecond\\n')
assert sys.stdin.readline() == "first!\\n"
assert sys.stdin.readline() == "second!\\n"
print("done", flush=True)
assert not sys.stdin.read()
"""

    def reply(line):
        """Close the pipe when the program has both replies."""
        return "" if line == b"done" else line.decode() + "!\n"

    assert process.execute(
        [sys.executable, "-c", program], {}, tmp_path, "start\n", 2, limit=200, reply=reply
    ) == (0, "first\nsecond\ndone\n", "")


def test_a_reply_that_ends_the_run_drops_one_that_was_not_written(tmp_path):
    """Both can stand in one read, a callable first."""
    program = "import os, sys; input(); os.write(1, b'first\\nlast\\n'); print([*sys.stdin])"
    argv = [sys.executable, "-c", program]

    def reply(line):
        """Prepare an answer, then end."""
        return "" if line == b"last" else lambda: "late\n"

    result = process.execute(argv, {}, tmp_path, "start\n", 5, limit=200, reply=reply)
    assert result == (0, "first\nlast\n[]\n", "")


@pytest.fixture
def waits(monkeypatch):
    """The timeout of each wait for the pipes. The first wait ends with nothing to do."""
    timeouts = []

    class Selector(selectors.DefaultSelector):
        """The selector of the system."""

        def select(self, timeout=None):
            """Record the wait."""
            timeouts.append(timeout)
            return super().select(timeout) if len(timeouts) > 1 else []

    monkeypatch.setattr(selectors, "DefaultSelector", Selector)
    return timeouts


def test_a_pipe_that_another_start_still_holds_is_no_timeout(tmp_path, monkeypatch, waits):
    """A program started in the same moment has a copy of every open pipe until it runs."""
    copies = []

    def start(*args, **options):
        """Keep a copy of stdin for the whole run."""
        started = subprocess.Popen(*args, **options)
        copies.append(os.dup(started.stdin.fileno()))
        return started

    monkeypatch.setattr(process, "Popen", start)
    argv = [sys.executable, "-c", "import time; print(input()); time.sleep(0.5)"]
    try:
        assert process.execute(argv, {}, tmp_path, "sent\n", 10, limit=200) == (0, "sent\n", "")
    finally:
        os.close(copies[0])
    assert len(waits) < 10  # It sleeps until there is something to do.


@pytest.mark.parametrize(
    ("program", "reason"),
    [
        ("os.write(1, b'123456789'); time.sleep(20)", "line too large"),
        ("os.write(1, b'123456789\\n')", "line too large"),
        ("os.write(1, b'half')", "Incomplete CLI line"),
        ("os.write(1, b'1234\\n'); os.write(2, b'x' * 12)", "output too large"),
        ("os.write(1, b'\\xc3\\n')", "decode"),
    ],
)
def test_broken_lines_and_excess_bytes_stop_the_program(tmp_path, monkeypatch, program, reason):
    """Reject a bad line even if there is no newline yet, and count stderr too."""
    monkeypatch.setattr(process, "LINE_BYTES", 8)
    argv = [sys.executable, "-c", "import os, time; " + program]
    with pytest.raises((OSError, UnicodeDecodeError), match=reason):
        process.execute(argv, {}, tmp_path, "", 3, limit=16, observe=lambda line: line.decode())


@pytest.mark.parametrize("silence", [True, False])
@pytest.mark.parametrize("channel", ["observe", "reply"])
def test_silence_and_total_time_are_independent(tmp_path, monkeypatch, silence, channel):
    """Stderr and an unfinished line keep no answer alive. Complete lines cannot run forever."""
    monkeypatch.setattr(process, "SILENCE", 1 if silence else 10)
    program = """
import os, time
for _ in range(80):
    os.write(2, b'.')
    os.write(1, %r)
    time.sleep(.03)
""" % (b"." if silence else b".\n")
    lines = []
    result = process.execute(
        [sys.executable, "-c", program],
        {},
        tmp_path,
        "",
        5 if silence else 1,
        limit=1024,
        **{channel: lines.append},
    )
    assert result is None and bool(lines) != silence


def test_a_live_reader_can_discard_consumed_lines(tmp_path):
    """Keep only the unfinished bytes between reads, including a split character."""
    program = r"""
import os, sys
os.write(1, b'first\n\xc3')
assert input() == 'more'
os.write(1, b'\xbc\n')
assert not sys.stdin.read()
"""
    lines = []

    def reply(line):
        """Continue once, then close the server's input."""
        lines.append(line.decode())
        return "more\n" if len(lines) == 1 else ""

    result = process.execute(
        [sys.executable, "-c", program],
        {},
        tmp_path,
        "",
        5,
        limit=100,
        reply=reply,
        keep_stdout=False,
    )
    assert result == (0, "", "")
    assert lines == ["first", "ü"]


def test_a_partial_write_does_not_report_the_prompt_sent(tmp_path):
    """The CLI quits after the first byte of a prompt larger than its pipe."""
    sent = []
    with pytest.raises(BrokenPipeError):
        process.execute(
            [sys.executable, "-c", "import os; os.read(0, 1)"],
            {},
            tmp_path,
            "x" * (4 << 20),
            5,
            limit=100,
            on_sent=lambda: sent.append(True),
        )
    assert not sent


def test_audit_sees_the_last_line_without_live_answer_limits(tmp_path, monkeypatch):
    """The audit reads the full bounded output, including a final line without a newline."""
    monkeypatch.setattr(process, "LINE_BYTES", 2)
    monkeypatch.setattr(process, "SILENCE", 0)
    lines = []
    argv = [sys.executable, "-c", "print('first\\nlast', end='')"]
    result = process.execute(
        argv, {}, tmp_path, "", 3, limit=16, observe=lines.append, live_lines=False
    )
    assert result == (0, "first\nlast", "")
    assert lines == [b"first", b"last"]


def test_an_interrupt_ends_what_another_thread_runs(tmp_path):
    """Ctrl+C reaches only the first thread. What the thread runs to clean up is not ended."""
    interrupt = process.Interrupt()

    def run(ending):
        """What a thread with this interrupt gets from a program."""
        process.current.interrupt = interrupt
        argv = [sys.executable, "-c", CLI, str(tmp_path), ending]
        try:
            return process.execute(argv, dict(os.environ), tmp_path, "", 60, grace=0.1)
        except KeyboardInterrupt:
            return "interrupted"

    with ThreadPoolExecutor(1) as pool:
        running = pool.submit(run, "waits")
        deadline = time.monotonic() + 30
        while not (tmp_path / "pids").exists():
            assert time.monotonic() < deadline, "the CLI did not start"
            time.sleep(0.02)
        interrupt.send()
        assert running.result(20) == "interrupted" and left(tmp_path) == []
        (tmp_path / "pids").unlink()
        # Sent while nothing runs, it ends the next start and only that.
        interrupt.send()
        assert pool.submit(run, "exits").result(20) == "interrupted"
        assert not (tmp_path / "pids").exists()
        assert pool.submit(run, "exits").result(30) == (0, "done\n", "")


def test_an_interrupt_can_meet_a_program_that_just_ended():
    """The pipe to it is closed already. The thread still stops, and the next ones are told."""
    interrupt, told = process.Interrupt(), False
    with (
        pytest.raises(KeyboardInterrupt),
        open(os.devnull, "wb", buffering=0) as life,
        interrupt.reaching(life),
    ):
        life.close()
        interrupt.send()
        told = True
    assert told
