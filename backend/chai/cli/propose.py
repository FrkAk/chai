"""One permitted request for searches. The service builds its text and checks the answer."""

import json

from ..assistant.cv_run import TIMEOUT
from ..home import run_folder
from ..jobs.search_proposal import Answer
from .cv import ask, receive


def main():
    """Pass the text on unchanged and send back the answer or why there is none."""
    body, ready = receive()
    with run_folder("propose") as folder:
        schema = folder / "schema.json"
        schema.write_text(json.dumps(Answer.model_json_schema()))
        work = folder / "work"
        work.mkdir()
        print(json.dumps(ask(body, ready, work, body["sent"], schema, TIMEOUT)), flush=True)
