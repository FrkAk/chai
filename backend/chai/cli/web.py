"""Run a public question away from the person's files and other AI runs."""

import json
import signal
from pathlib import Path
from tempfile import TemporaryDirectory

from ..assistant import detection, harness
from ..assistant.cv_run import TIMEOUT
from .cv import ask, receive

# A home path can name the owner. Other programs sometimes put a .git in /tmp.
ROOTS = (Path("/var/tmp"), Path("/tmp"))


def main():
    """Give the program only a schema and the exact text of the question."""
    # The service closes the pipe on Stop. Unwind the temporary directory too.
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    body, ready = receive()
    # Refuse before the daily allowance is charged. The harness checks again at launch.
    if detection.Detection.web_notice(body["provider"]) != body.get("notice"):
        print(json.dumps({"code": "global_instructions"}), flush=True)
        return
    for root in ROOTS:
        if harness.inside_git(root.resolve()):
            continue
        try:
            directory = TemporaryDirectory(dir=root)
        except OSError:
            continue
        break
    else:
        print(json.dumps({"code": "failed"}), flush=True)
        return
    with directory as folder:
        schema = Path(folder) / "schema.json"
        schema.write_text(json.dumps(body["schema"]))
        work = Path(folder) / "work"
        work.mkdir()
        reply = ask(body, ready, work, body["sent"], schema, TIMEOUT, web=True)
        print(json.dumps(reply), flush=True)
