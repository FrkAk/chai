"""Measure the searches proposed for the invented people of backend/tests/corpus/searches.json.

    PYTHONPATH=backend/tests uv run python backend/measure/measure_proposals.py results.jsonl --cli codex --yes

Each person gets a temporary workspace and takes the owner's path over REST. ``--model``
picks a model for the measurement only, and ``--people`` some of the people. Without
``--yes`` it only prints how many calls it would make. A person the file already holds is
not asked for again. A CLI that would add its own global instructions is not asked.
Nothing is searched and no source is saved.
"""

import argparse
import json
import os
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

import httpx

from chai.ai_runs import OTHER_DEFAULTS
from proposal_fixtures import PEOPLE, describe

PATH = "/api/v1/sources/proposal"


def score(person, searches):
    """What a good proposal has, by name; read the words and reasons yourself."""
    queries = [item["query"].casefold() for item in searches]

    def holds(words, texts):
        """Whether one of the words stands in one of the texts."""
        return any(word in text for word in words for text in texts)

    return {
        "broad_first": holds(person["first"], queries[:1]),
        "other_name": holds(person["other_names"], queries),
        "nothing_ruled_out": not holds(person["never"], queries),
        "country": {item["country"] for item in searches} == {person["country"]},
        "remote": any(item["remote"] for item in searches) == person["remote"],
        # A remote search of a city leaves out the jobs on site there.
        "city_on_site": all(
            not item["place"] or item["place"].casefold() == item["country"]
            for item in searches
            if item["remote"]
        ),
    }


def problems(reply):
    """The codes of the searches that chai dropped from an answer."""
    from chai.jobs import search_proposal

    return search_proposal.check(reply["proposal"])[1] if "proposal" in reply else []


def measure(name, cli, model):
    """Ask once for one person through the native service, and keep the whole answer."""
    # Importing the service starts a program on Linux, which a dry run must not.
    from assistant.test_helper import native
    from chai.assistant import search_run
    from chai.web.app import create_app

    replies = []

    async def exchange(*run, answered=search_run.exchange):
        """Keep the answer before the service checks it."""
        replies.append(await answered(*run))
        return replies[-1]

    with (
        tempfile.TemporaryDirectory() as folder,
        patch.dict(os.environ, CHAI_HOME=folder),
        patch.object(search_run, "exchange", exchange),
    ):
        app = create_app(Path(folder) / "workspace.sqlite", start_worker=False)
        app.state.auth.setup("synthetic-password")
        token = app.state.auth.create_token("Measurement", "owner")["token"]
        describe(app, PEOPLE[name])
        headers = {"Authorization": "Bearer " + token}
        with (
            native(app) as url,
            httpx.Client(base_url=url, headers=headers, timeout=20, trust_env=False) as http,
        ):
            login = http.get("/api/v1/ai").raise_for_status().json()[cli]
            if login["state"] != "signed_in":
                raise SystemExit(f"{cli} is not signed in.")
            if cli == "antigravity" and (
                login["startup"] is None or any(login["startup"].values())
            ):
                raise SystemExit("Measurements need Antigravity without startup components.")
            if login["adds_global_instructions"]:
                raise SystemExit(f"{cli} would add its global instructions to the text.")
            chosen = {"provider": cli, "model": model}
            http.patch("/api/v1/preparation", json=chosen).raise_for_status()
            shown = http.get(PATH + "/preview").raise_for_status().json()
            permission = {
                "provider": cli,
                "account": login["account"],
                "login_version": login.get("login_version"),
                "model": model,
                "effort": None if cli == "antigravity" else OTHER_DEFAULTS.effort,
                "allow_once": True,
            }
            started = time.monotonic()
            run = (
                http.post(PATH, json=permission | {"digest": shown["digest"]})
                .raise_for_status()
                .json()
            )
            while run["state"] == "running":
                time.sleep(1)
                run = http.get(PATH).raise_for_status().json()
        return {
            "person": name,
            "cli": cli,
            "model": model,
            "sent": shown["sent"],
            "reply": replies[-1] if replies else None,
            "seconds": round(time.monotonic() - started, 1),
            "code": run["code"],
            "problems": problems(replies[-1]) if replies else [],
            "score": score(PEOPLE[name], run["searches"]) if run["searches"] else None,
            "searches": run["searches"],
        }


def main():
    """Ask for the people the file does not hold yet, and stop at the first failed run."""
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument("output", type=Path)
    parser.add_argument("--cli", choices=tuple(OTHER_DEFAULTS.models), default="codex")
    parser.add_argument("--model", help="chai’s model for search suggestions if left out")
    parser.add_argument("--people", nargs="+", choices=PEOPLE, default=list(PEOPLE))
    parser.add_argument("--yes", action="store_true")
    args = parser.parse_args()
    args.model = args.model or OTHER_DEFAULTS.models[args.cli]
    rows = (
        [json.loads(line) for line in args.output.read_text().splitlines()]
        if args.output.exists()
        else []
    )
    done = {row["person"] for row in rows if (row["cli"], row["model"]) == (args.cli, args.model)}
    todo = [name for name in args.people if name not in done]
    print(f"{len(todo)} calls of {args.cli} planned.")
    if not args.yes:
        return
    with args.output.open("a", encoding="utf-8") as stream:
        for name in todo:
            row = measure(name, args.cli, args.model)
            print(json.dumps(row, ensure_ascii=False), file=stream, flush=True)
            if row["code"]:
                raise SystemExit(f"Stopped: {row['code']}")


if __name__ == "__main__":
    main()
