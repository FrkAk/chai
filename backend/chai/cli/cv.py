"""One private CV read. Only the service writes to stdin, which stays open for its lifetime."""

import json
import re
import secrets
import signal
import sys
import threading
from pathlib import Path

from pydantic_core import to_json

from ..assistant import detection, harness
from ..assistant.cv_run import CV_TIMEOUT
from ..assistant.talks import Talk
from ..career.cv_read import SCHEMA, check, numbered
from ..home import run_folder
from .runner import follow


def read():
    """Check the account and wait for the service to confirm before starting the CLI."""
    body, ready = receive()
    with run_folder("cv") as folder:
        schema = folder / "schema.json"
        schema.write_text(SCHEMA.read_text())
        work = folder / "work"
        work.mkdir()
        sent = body["sent"]
        prompt = (
            Path(__file__)
            .with_name("cv.prompt.txt")
            .read_text()
            .format(
                nonce=secrets.token_hex(16),
                numbered=numbered(sent, prepared=True),
            )
        )
        answer = ask(body, ready, work, prompt, schema, CV_TIMEOUT, CV_TIMEOUT)
        if "code" in answer:
            return answer
        return check(body["text"], json.dumps(answer["proposal"]), sent=sent)


def receive():
    """Watch the service pipe for permission or the death of the parent."""
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    body = json.loads(sys.stdin.buffer.readline())
    ready = threading.Event()
    pipe = open(0, "rb", buffering=0, closefd=False)  # noqa: SIM115 - follows the service
    threading.Thread(target=follow, args=(pipe, ready), daemon=True).start()
    return body, ready


def ask(body, ready, work, prompt, schema, timeout, limit=None, *, web=False, on_text=None):
    """Check the account and wait for permission to make one bounded request.

    ``limit`` is for a request that may take less time than the program otherwise has, in seconds.
    With a ``talk`` in ``body`` the harness saves it. It names its ``database``, and an
    existing one also its ``id``.
    """
    name = body["provider"]

    def tell(talk):
        """Let the service store the ID while the clean-up still waits for this run."""
        print(json.dumps({"talk": {"id": talk.id, "used": talk.used}}), flush=True)

    def check():
        """An empty string means the person explicitly saw no account."""
        return detection.probe(
            name,
            account=body["account"] or "",
            permission=body.get("permission"),
            exact=body.get("exact_login", False),
        )

    receipt = schema is None or body.get("profile_chat")
    login = check()
    if login["state"] == "signed_in":
        print("check" if receipt else "ready", flush=True)
        if not ready.wait(timeout):
            return {"code": "timeout"}
        # Antigravity rechecks the full grant in prepare, after any model listing.
        if name != "antigravity":
            login = check()
    if login["state"] in {"failed", "timeout"}:
        return {"code": "login_check_failed"}
    if login["state"] != "signed_in":
        return {"code": login["state"]}
    result = harness.run(
        name,
        run_dir=work,
        prompt=prompt,
        schema_path=schema,
        model=body["model"],
        effort=body["effort"],
        login=harness.Result(
            "success",
            store=login["store"],
            grant=(body["permission"], body["account"])
            if body.get("permission") and body["account"]
            else None,
        ),
        stream_only=True,
        web=web,
        companies=body.get("companies", 1),
        searches=body.get("searches"),
        notice=body.get("notice"),
        on_text=on_text,
        on_sent=(lambda: print("started", flush=True)) if receipt else None,
        timeout=limit,
        talk=Talk(**body["talk"], tell=tell) if "talk" in body else None,
    )
    # A line of its own, so an answer that chai cannot use is counted too.
    print(json.dumps({"used": result.usage}), flush=True)
    if result.hold:
        return {"code": result.hold}
    if result.outcome == "pending_quota":
        reset = re.search(
            r"(?i)\b(?:resets?|try again at) ((?:1[0-2]|[1-9])(?::[0-5][0-9])? ?[ap]m)\b",
            result.detail,
        )
        return {"code": "pending_quota", "reset": reset[1] if reset else None}
    if result.outcome != "success":
        return {"code": result.outcome}
    return {"proposal": result.proposal, "usage": result.usage} | (
        {"urls": result.urls, "searches_complete": result.searches_complete} if web else {}
    )


def main():
    """Send only a checked preview or a failure to the service."""
    try:
        reply = read()
    except ValueError, RecursionError:
        reply = {"code": "unusable_answer"}
    sys.stdout.buffer.write(to_json(reply) + b"\n")
