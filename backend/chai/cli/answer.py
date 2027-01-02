"""One text answer through the installed program, with no tools. Only a talk is saved."""

import json
from pathlib import Path

from ..assistant.cv_run import TIMEOUT
from ..assistant.execution import answer_text
from ..assistant.harness import runner_for
from ..home import chai_home
from .cv import ask, receive


def _unpack(value):
    """Remove only explicit omission markers. Null can clear a saved value."""
    if isinstance(value, dict):
        return {
            key: _unpack(item)
            for key, item in value.items()
            if not (isinstance(item, dict) and len(item) == 1 and item.get("omit") is True)
        }
    if isinstance(value, list):
        return [_unpack(item) for item in value]
    return value


def main():
    """Pass back fragments and then the whole answer, or why it stopped."""
    body, ready = receive()

    def send(text):
        """Only the service gets these unchecked words."""
        if not schema:
            print(json.dumps({"delta": text}), flush=True)

    schema = None
    if body.get("profile_chat"):
        schema = Path(__file__).with_name("profile_chat.schema.json")
    elif body.get("checking"):
        from ..desk.second_look import SCHEMA

        schema = SCHEMA
    folder = chai_home() / "runs" / "answer"
    chat = getattr(runner_for(body["provider"]), "chat", None)
    if chat and "talk" in body and not schema:
        # Codex saves only talks of its ordinary run, which shows an answer once it is complete.
        schema = Path(__file__).with_name("text.schema.json")
    if chat and "talk" not in body:
        result = chat(body, ready, folder, send, schema)
    else:
        result = ask(body, ready, folder, body["sent"], schema, TIMEOUT, on_text=send)
    if body.get("profile_chat") and result.get("code") == "schema_rejected":
        result = {"proposal": None}
    elif body.get("profile_chat") and "proposal" in result:
        result["proposal"] = _unpack(result["proposal"])
    elif (
        "proposal" in result
        and not body.get("checking")
        and not answer_text(result["proposal"]["text"])
    ):
        # A streamed answer is checked by its runner, but not one that came in a form.
        result = {"code": "unusable_answer"}
    print(json.dumps(result), flush=True)
