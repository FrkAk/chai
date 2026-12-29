"""One text answer through the installed program, with no tools or saved files."""

import json

from ..assistant.adapters import service
from ..assistant.cv_run import TIMEOUT
from ..home import chai_home
from . import codex_answer
from .cv import ask, receive


def main():
    """Pass back fragments and then the whole answer, or why it stopped."""
    body, ready = receive()

    def send(text):
        """Only the service gets these unchecked words."""
        if not schema:
            print(json.dumps({"delta": text}), flush=True)

    schema = None
    if body.get("checking"):
        from ..desk.second_look import SCHEMA

        schema = SCHEMA
    folder = chai_home() / "runs" / "answer"
    if service(body["provider"]).EXACT_WORKSPACE:
        if schema:
            body["schema"] = json.loads(schema.read_text())
        result = codex_answer.ask(body, ready, folder, send)
    else:
        result = ask(body, ready, folder, body["sent"], schema, TIMEOUT, on_text=send)
    print(json.dumps(result), flush=True)
