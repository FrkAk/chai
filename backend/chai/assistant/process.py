"""Run a CLI under a supervisor that ends the CLI and its children with the run.

``execute`` starts this file as a small process of its own, and only that starts the CLI.
It ends what is left once the CLI exits, when ``execute`` asks, and when the process of
``execute`` dies, which closes the pipe between them.

Linux hands the supervisor every orphan of the CLI, also one that opened its own session.
Signals go only to processes that the supervisor has not reaped yet, so none of their numbers
can belong to a stranger.

Elsewhere ``ps`` names the descendants of the CLI when a run is stopped, and again right before
they are killed. One that the first look named is killed only if its start time is still the
same. A stranger could get the signal only if it got the number within the same second, or
between the last look and the signal. A process with its own session survives there if its
parent ended before a look could name it, if the CLI ended by itself, or if ``ps`` or the
supervisor fails.
"""

import contextlib
import os
import select
import selectors
import signal
import sys
import threading
import time
from pathlib import Path
from subprocess import DEVNULL, PIPE, Popen, TimeoutExpired

# For live answers, a line must finish within this many seconds and bytes.
SILENCE = 45
LINE_BYTES = 256 << 10
# ``interrupt`` holds the ``Interrupt`` of a thread that has one.
current = threading.local()


class Interrupt:
    """Ctrl+C for what one thread runs: Python gives a signal only to the first thread."""

    def __init__(self):
        self.lock = threading.Lock()
        self.life = None  # leads to the supervisor of what runs now
        self.pending = False

    def send(self):
        """End what runs now, or else what the thread starts next. Only that, so it can clean up."""
        with self.lock:
            self.pending = True
            if self.life:
                with contextlib.suppress(OSError, ValueError):  # it has just ended
                    self.life.write(b"s")

    @contextlib.contextmanager
    def reaching(self, life):
        """Raise KeyboardInterrupt in place of what the run of ``life`` gives once it is sent."""
        try:
            with self.lock:
                if self.pending:
                    raise KeyboardInterrupt
                self.life = life
            yield
        finally:
            with self.lock:
                sent, self.life, self.pending = self.pending, None, False
            if sent:
                raise KeyboardInterrupt


def execute(
    argv,
    environment,
    cwd,
    prompt,
    timeout,
    *,
    grace=0,
    limit=None,
    reply=None,
    observe=None,
    live_lines=True,
    keep_stdout=True,
    on_sent=None,
):
    """(exit code, stdout, stderr) of ``argv``; None on timeout. OSError if it did not start.

    ``grace`` is how long a stopped CLI has to follow SIGINT, then SIGTERM.
    With a byte limit, ``reply`` can answer a line of stdout with more input.
    None waits for another line, an empty string closes stdin after the last reply.
    A callable delays choosing the next input until stdout is drained and stdin
    is writable. ``on_sent`` runs only after a full input has reached the pipe.
    For a bounded one-way stream, ``observe`` sees complete lines even after stdin closes.
    An audit with ``live_lines=False`` uses the full run limits and sees a final line at EOF.
    With ``keep_stdout=False``, discard each line once its reader has consumed it.
    """
    if reply and observe:
        raise ValueError("Choose one stdout reader.")
    if not live_lines and not (observe and limit and keep_stdout and on_sent is None):
        raise ValueError("An audit requires bounded, retained stdout and no send callback.")
    (asked, ask), (told, tell) = os.pipe(), os.pipe()
    interrupt = getattr(current, "interrupt", None)
    with (
        open(ask, "wb", buffering=0) as life,
        open(told) as status,
        interrupt.reaching(life) if interrupt else contextlib.nullcontext(),
    ):
        try:
            process = Popen(
                [sys.executable, "-I", "-S", __file__, str(asked), str(tell), str(grace), *argv],
                cwd=cwd,
                env=environment,
                stdin=PIPE,
                stdout=PIPE,
                stderr=PIPE,
                encoding="utf-8",
                errors="replace",
                pass_fds=(asked, tell),
                start_new_session=True,
            )
        finally:
            os.close(asked)
            os.close(tell)
        with process, life:
            try:
                if limit:
                    stdout, stderr = _bounded(
                        process,
                        prompt,
                        timeout,
                        limit,
                        reply,
                        observe,
                        live_lines,
                        keep_stdout,
                        on_sent,
                    )
                else:
                    stdout, stderr = process.communicate(prompt, timeout=timeout)
            except TimeoutExpired:
                _stop(process, life, grace)
                return None
            except KeyboardInterrupt, OSError:
                _stop(process, life, grace)
                raise
        kind, _, number = status.read().partition(" ")
    if kind == "exit":
        return int(number), stdout, stderr
    # Without a word from the supervisor nobody knows what ran.
    raise OSError(int(number), os.strerror(int(number))) if kind else OSError("no supervisor")


def _bounded(process, prompt, timeout, limit, reply, observe, live_lines, keep_stdout, on_sent):
    """Feed stdin while bounding the combined CLI streams before decoding."""
    deadline = time.monotonic() + timeout
    start = 0
    silent = time.monotonic() + SILENCE if live_lines and (observe or reply) else deadline
    data = bytearray(prompt.encode())
    prepare = None
    buffers = {process.stdout: bytearray(), process.stderr: bytearray()}
    with selectors.DefaultSelector() as streams:
        streams.register(process.stdin, selectors.EVENT_WRITE)
        for pipe in buffers:
            streams.register(pipe, selectors.EVENT_READ)
        while streams.get_map():
            due = min(silent, deadline)
            ready = streams.select(due - time.monotonic())
            if time.monotonic() >= due:
                raise TimeoutExpired(process.args, timeout)
            for key, _ in ready:
                if key.fileobj is process.stdin:
                    if prepare:
                        if any(k.fileobj is process.stdout for k, _ in ready):
                            continue
                        data.extend(prepare().encode())
                        prepare = None
                    try:
                        written = os.write(key.fd, data[: select.PIPE_BUF])
                        del data[:written]
                        if data:
                            continue
                    except BrokenPipeError:
                        data.clear()
                        if on_sent:
                            raise
                    else:
                        if written and on_sent:
                            on_sent()
                    # Before the close: a program that another thread is starting holds a copy
                    # of this pipe, and epoll would go on to report it under no known key.
                    streams.unregister(key.fd)
                    if reply is None:
                        process.stdin.close()
                    continue
                elif chunk := os.read(key.fd, 65536):
                    limit -= len(chunk)
                    if limit < 0:
                        raise OSError("CLI output too large")
                    output = buffers[key.fileobj]
                    output.extend(chunk)
                    if (reply or observe) and key.fileobj is process.stdout:
                        while (end := output.find(b"\n", start)) >= 0:
                            if live_lines and end - start > LINE_BYTES:
                                raise OSError("CLI line too large")
                            if live_lines:
                                silent = time.monotonic() + SILENCE
                            if observe:
                                observe(output[start:end])
                            elif (message := reply(output[start:end])) is not None:
                                if not message:
                                    reply = prepare = None
                                    # Else the write above closes it once all has gone.
                                    if not data and process.stdin not in streams.get_map():
                                        process.stdin.close()
                                    deadline = min(deadline, time.monotonic() + 0.5)
                                    break
                                if callable(message):
                                    prepare = message
                                else:
                                    data.extend(message.encode())
                            start = end + 1
                        if live_lines and (observe or reply) and len(output) - start > LINE_BYTES:
                            raise OSError("CLI line too large")
                        # A partial notice may still change what the next write should be.
                        if data or (prepare and len(output) == start):
                            if process.stdin not in streams.get_map():
                                streams.register(process.stdin, selectors.EVENT_WRITE)
                        elif prepare and process.stdin in streams.get_map():
                            streams.unregister(process.stdin)
                    if not keep_stdout and key.fileobj is process.stdout:
                        if reply or observe:
                            del output[:start]
                            start = 0
                        else:
                            output.clear()
                    continue
                elif (
                    (observe or reply)
                    and key.fileobj is process.stdout
                    and len(buffers[process.stdout]) != start
                ):
                    if live_lines or not observe:
                        raise OSError("Incomplete CLI line")
                    observe(buffers[process.stdout][start:])
                streams.unregister(key.fd)
    process.wait(timeout=max(0, deadline - time.monotonic()))
    return (buf.decode(errors="replace") for buf in buffers.values())


def _stop(process, life, grace):
    """Let a model run finish its turn, then end everything by closing ``life``."""
    # A second interrupt cuts the grace period short. Still reap the supervisor.
    with life, contextlib.suppress(TimeoutExpired, BrokenPipeError, KeyboardInterrupt):
        if grace:
            life.write(b"s")
            process.wait(3 * grace)
    with contextlib.suppress(TimeoutExpired):
        process.wait(5)
    process.kill()


def _supervise(life, grace, argv):
    """Run ``argv`` on this process's own streams and leave none of its processes behind."""
    if sys.platform == "linux":
        import ctypes

        # PR_SET_CHILD_SUBREAPER
        if ctypes.CDLL(None, use_errno=True).prctl(36, 1, 0, 0, 0):
            return f"error {ctypes.get_errno()}"
    for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(number, lambda *_: None)  # unlike SIG_IGN, the CLI does not inherit it
    poll = select.poll()  # unlike select.select, it takes a pipe of any number
    poll.register(life, select.POLLIN)
    try:
        cli = Popen(argv, start_new_session=True)
    except OSError as error:
        return f"error {error.errno}"
    signals, due, tree = [], float("inf"), {}
    try:
        # sys.stdin uses closefd=False. Only the CLI should keep the pipe readable.
        os.close(0)
        # WNOWAIT keeps the ended CLI, and with it the number of its group.
        while not os.waitid(os.P_PID, cli.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT):
            if poll.poll(20):
                # A CLI that follows a signal leaves its children without a parent.
                tree = _tree(cli.pid, tree) or tree
                if not os.read(life, 1):
                    break
                signals, due = [signal.SIGINT, signal.SIGTERM], 0
            if time.monotonic() >= due:
                if not signals:
                    break
                with contextlib.suppress(OSError):
                    os.killpg(cli.pid, signals.pop(0))
                due = time.monotonic() + grace
    finally:
        _end(cli, tree)
    return f"exit {cli.returncode}"


def _tree(cli, known):
    """The start time of ``cli``, of what is left of ``known`` and of all their descendants.

    Empty on Linux, which needs no list, and if ``ps`` fails.
    """
    if sys.platform == "linux":
        return {}
    try:
        ps = Popen(
            ["/bin/ps", "-A", "-o", "pid=", "-o", "ppid=", "-o", "lstart="],
            stdin=DEVNULL,
            stdout=PIPE,
            stderr=DEVNULL,
        )
        lines = map(bytes.split, ps.communicate(timeout=1)[0].splitlines())
        rows = [(int(pid), int(parent), start) for pid, parent, *start in lines]
    except OSError, ValueError:  # ValueError: ``ps`` ended within a line.
        return {}
    except TimeoutExpired:
        ps.kill()  # ``_end`` reaps it, so that waiting for it cannot keep the CLI alive.
        return {}
    tree = {pid: start for pid, _, start in rows if pid == cli or known.get(pid) == start}
    while more := {p: start for p, parent, start in rows if parent in tree and p not in tree}:
        tree |= more
    return tree


def _end(cli, tree):
    """Kill and reap ``cli``, its group, what is left of ``tree`` and every child of this process."""
    for pid in tree and _tree(cli.pid, tree):
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGKILL)
    # macOS refuses to signal a group whose processes have all ended.
    with contextlib.suppress(OSError):
        os.killpg(cli.pid, signal.SIGKILL)
    cli.wait()
    own = str(os.getpid())
    with contextlib.suppress(ChildProcessError):
        while True:
            if os.waitpid(-1, os.WNOHANG)[0]:
                continue
            for path in Path("/proc").glob("[0-9]*/stat"):
                with contextlib.suppress(OSError):
                    if path.read_text(errors="replace").rpartition(")")[2].split()[1] == own:
                        os.kill(int(path.parent.name), signal.SIGKILL)
            time.sleep(0.01)


if __name__ == "__main__":
    life, status, grace, *command = sys.argv[1:]
    os.write(int(status), _supervise(int(life), float(grace), command).encode())
