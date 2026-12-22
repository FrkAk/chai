"""One question for the whole CV, then a local render, each saved by the service."""

import json
import signal

from ..desk import fresh
from ..desk.proposal import FreshProposal
from ..desk.render import RenderFailed, make_pdf
from ..desk.snapshot import Facts
from ..home import chai_home
from .cv import ask, receive


def send(data):
    """Write one bounded protocol message to the service."""
    print(json.dumps(data, ensure_ascii=False), flush=True)


def main():
    """Keep local rendering data off the CLI's command line, stdin and environment."""
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    body, ready = receive()
    folder = chai_home() / "runs/write"
    facts = Facts.model_validate(body["facts"])
    proposal = body.get("proposal")

    def saved(data):
        """Send what the service has to keep before the work goes on, and wait for its word."""
        ready.clear()
        send(data)
        if not ready.wait(30):
            raise TimeoutError

    try:
        if proposal is None:
            work = folder / "work"
            work.mkdir()
            answer = ask(body, ready, work, body["sent"], fresh.SCHEMA, 600)
            if "code" in answer:
                send(answer)
                return
            choice = fresh.from_answer(facts, body["job"], answer["proposal"])
            saved(answer | {"proposal": choice.model_dump()})
        else:
            choice = FreshProposal.model_validate(proposal)
        result = make_pdf(facts, choice, folder)
        (folder / "cv.pdf").write_bytes(result.pdf)
        send({"sha256": result.sha256})
    except TimeoutError:
        send({"code": "timeout"})
    except RenderFailed as error:
        if error.reason == "page_overflow":
            send({"code": "too_long"})
        elif error.reason == "missing_glyph":
            send({"code": "missing_glyph"})
        elif error.reason == "selection":
            send({"code": "no_heading"})
        else:
            send({"code": "pdf_failed"})
    except ValueError, RecursionError:
        send({"code": "unusable_answer"})
