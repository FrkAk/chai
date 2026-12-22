"""The service pipe shared by local CLI runners."""

import signal
import threading


def follow(pipe, wake):
    """Set ``wake`` when the service writes; stop like Ctrl+C when it closes the pipe or dies."""
    while pipe.read(64):
        wake.set()
    signal.pthread_kill(threading.main_thread().ident, signal.SIGTERM)
