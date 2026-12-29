"""One text answer through the installed program, with no tools or saved files."""

import json

from ..assistant.cv_run import TIMEOUT
from ..assistant.harness import runner_for
from ..home import chai_home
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
    if chat := getattr(runner_for(body["provider"]), "chat", None):
        result = chat(body, ready, folder, send, schema)
    else:
        result = ask(body, ready, folder, body["sent"], schema, TIMEOUT, on_text=send)
    print(json.dumps(result), flush=True)
