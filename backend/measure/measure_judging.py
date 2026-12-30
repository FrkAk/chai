"""Judge the invented jobs of backend/tests/corpus/judging/README.md with a real CLI, for score_judging.py.

    PYTHONPATH=backend/tests uv run python backend/measure/measure_judging.py results.jsonl --cli claude --yes

Each person gets a temporary workspace that is served on this machine and holds only
their search lines, spoken languages and jobs. Every job takes the path of ``chai match``: the service
hands it out, ``match.ask`` runs the CLI with its existing sign-in, and
``match.store`` lets the service check the answer. It never runs beside ``chai match``. Without ``--yes`` it only prints how many calls it would make.
Results are appended, and a call the file already holds is not made again. A failed run
ends the program, and the same command goes on from there. A CLI that would add its own
global instructions is not asked.
"""

import argparse
import json
import logging
import os
import statistics
import tempfile
import time
from pathlib import Path

import httpx

from chai.ai_runs import CHECK_DEFAULTS
from chai.assistant import detection, harness
from chai.cli import match
from chai.cli.client import Client, Failure
from chai.jobs.judging.settings import PROVIDERS
from chai.web.app import create_app
from cli.test_cli import serving
from corpus_fixtures import CORPUS, UNSEEN, personas, postings
from score_judging import JUDGING, PLANS, SECTIONS, Posting, Result


def jobs():
    """Every job of the set by its key in the results file, as a workspace takes it."""
    found = {
        f"{person}/{job.id}": job
        for corpus, people in ((CORPUS, personas()), (UNSEEN, PLANS))
        for person in people
        for job in postings(person, corpus)
    }
    for path in sorted((JUDGING / "postings").glob("*/*.json")):
        job = Posting.model_validate_json(path.read_bytes())
        found[f"{path.parent.name}/{job.id}"] = job
    return {
        key: job.model_dump(include={"title", "company", "location", "posting", "metadata"})
        | {"url": f"https://jobs.example.org/{key}"}
        for key, job in found.items()
    }


def allow(url, owner, cli, model, looking_for, ruled_out, spoken_languages=()):
    """Describe the search and let ``cli`` judge jobs, as the owner of the chai at ``url`` does."""
    matching = {
        "expected_version": 0,
        "enabled": True,
        "daily_limit": 1000,
        "provider": cli,
        "allowed": True,
        "account": "reader@example.org",
        "model": model or "",
    }
    with httpx.Client(base_url=url + "/api/v1", headers=owner, timeout=20, trust_env=False) as http:
        for section, lines in (("looking_for", looking_for), ("ruled_out", ruled_out)):
            body = {"expected_version": 0, "items": [{"text": line} for line in lines]}
            http.put(f"/preferences/{section}", json=body).raise_for_status()
        if spoken_languages:
            body = {"expected_version": 0, "spoken_languages": spoken_languages}
            http.patch("/settings", json=body).raise_for_status()
        if cli == "antigravity":
            login = http.get("/ai").raise_for_status().json()[cli]
            if (
                login["state"] != "signed_in"
                or login["startup"] is None
                or any(login["startup"].values())
            ):
                raise SystemExit(
                    "Measurements need Antigravity signed in without startup components."
                )
            matching.update(account=login["account"], login_version=login["login_version"])
        read = http.get("/career/background").raise_for_status().json()["person_version"]
        matching["agreed"] = {
            "person_version": read,
            "model": model or CHECK_DEFAULTS.models[cli],
            "effort": None if cli == "antigravity" else CHECK_DEFAULTS.effort,
        }
        http.patch("/matching", json=matching).raise_for_status()


def judge(cli, model, run, person, todo):
    """Yield each job's result row and raw answer; end the program when the CLI cannot answer."""
    with tempfile.TemporaryDirectory(prefix="chai-measure-") as folder:
        app = create_app(Path(folder) / "workspace.sqlite", start_worker=False)
        auth = app.state.auth
        keys = {app.state.workspace.ingest_job(job)["id"]: key for key, job in todo.items()}
        auth.setup("synthetic-password")
        if len(keys) != len(todo):
            raise SystemExit(f"chai took two jobs of {person} for one.")
        owner = {"Authorization": "Bearer " + auth.create_token("Measurement", "owner")["token"]}
        lists = SECTIONS[person]
        with serving(app) as url:
            allow(
                url, owner, cli, model, lists.looking_for, lists.ruled_out, lists.spoken_languages
            )
            os.environ["CHAI_URL"] = url
            os.environ["CHAI_TOKEN"] = auth.create_token("Runner", scope="matching")["token"]
            with Client() as client:
                for _ in todo:
                    check = client.post("/matching/next", match.Next, {}).root
                    login = (
                        harness.preflight(
                            cli, permission=check.permission, account_digest=check.account_digest
                        )
                        if cli == "antigravity"
                        else harness.preflight(cli)
                    )
                    if login.outcome != "success":
                        raise SystemExit(login.detail or login.outcome)
                    asked = time.time()
                    task = client.post(
                        "/matching/next", match.Next, {"ready": check.permission}
                    ).root
                    if task.wait:
                        raise SystemExit(f"chai hands out no job of {person}: {task.wait}")
                    started = time.monotonic()
                    with match.run_folder() as folder:
                        ran = match.ask(task, login, folder, asked)
                    seconds = time.monotonic() - started
                    if ran is None:
                        raise SystemExit("The computer slept. Run the command again.")
                    if ran.outcome not in match.ANSWERED:
                        raise SystemExit(f"Stopped: {ran.outcome}, exit code {ran.exit_code}.")
                    checked = match.store(client, task, ran)
                    usage = ran.usage or {}
                    # chai match ignores a key that the schema forbids.
                    broken = ran.outcome == "success" and ran.proposal.keys() != set(
                        match.ANSWER_FIELDS
                    )
                    row = Result(
                        run=run,
                        cli=cli,
                        model=task.model,
                        posting=keys[task.job.id],
                        verdict=checked.verdict,
                        refusal=checked.refusal or ("schema" if broken else None),
                        accepted_first_try=checked.refusal is None and not broken,
                        # A run can end well with an answer of another shape than the schema's.
                        schema_rejected=broken
                        or checked.refusal in ("schema_rejected", "validation"),
                        tool_calls=int(ran.outcome == "tool_violation"),
                        seconds=seconds,
                        input_tokens=usage.get("input_tokens"),
                        output_tokens=usage.get("output_tokens"),
                    )
                    yield row, ran.proposal
                    if ran.hold:
                        raise SystemExit(f"Stopped: {ran.hold}.")


def positive(text):
    """A whole number from 1 up, as argparse reads an option."""
    number = int(text)
    if number < 1:
        raise ValueError
    return number


def main(argv=None):
    """Print the number of calls and, with ``--yes``, make them and report their cost."""
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
    )
    parser.add_argument("results", type=Path, help="JSON Lines file to append to")
    parser.add_argument("--cli", choices=PROVIDERS, required=True)
    parser.add_argument("--model", help="the CLI's model (default: the one chai match uses)")
    parser.add_argument("--runs", type=positive, default=1, help="passes over the set (default 1)")
    parser.add_argument("--limit", type=positive, help="only the first LIMIT jobs of the set")
    parser.add_argument("--only", nargs="+", metavar="KEY", help="only these, as person/id")
    parser.add_argument("--answers", type=Path, help="JSON Lines file for the answers to read")
    parser.add_argument("--yes", action="store_true", help="make the calls")
    args = parser.parse_args(argv)

    if args.yes:
        with match.only_runner():
            measure(parser, args)
    else:
        plan(parser, args)
        print("Nothing was called. Add --yes to start.")


def plan(parser, args):
    """The jobs still to judge by run and person, once their number is printed."""
    model = args.model or CHECK_DEFAULTS.models[args.cli]
    lines = args.results.read_text(encoding="utf-8").splitlines() if args.results.exists() else []
    done = [json.loads(line) for line in lines]
    if any((row["cli"], row["model"]) != (args.cli, model) for row in done):
        parser.error(f"{args.results} holds another CLI or model. Use one file for each.")
    done = {(row["run"], row["posting"]) for row in done}
    chosen = jobs()
    if args.only:
        if unknown := set(args.only) - chosen.keys():
            parser.error(f"unknown postings: {', '.join(sorted(unknown))}")
        chosen = {key: chosen[key] for key in args.only}
    people = {}
    for run in range(1, args.runs + 1):
        for key, job in list(chosen.items())[: args.limit]:
            if (run, key) not in done:
                people.setdefault((run, key.split("/")[0]), {})[key] = job
    calls = sum(map(len, people.values()))
    effort = "" if args.cli == "antigravity" else f", {CHECK_DEFAULTS.effort} effort"
    print(f"{calls} calls to {args.cli}, model {model}{effort}.")
    return people


def measure(parser, args):
    """Make the planned calls, append their rows and print what one costs."""
    people = plan(parser, args)
    calls = sum(map(len, people.values()))
    if args.cli == "codex" and detection.probe("codex", details=True)["adds_global_instructions"]:
        raise SystemExit("codex would add its global instructions to every job.")
    rows = []
    with args.results.open("a", encoding="utf-8") as results:
        for (run, person), todo in people.items():
            for row, answer in judge(args.cli, args.model, run, person, todo):
                rows.append(row)
                if args.answers:
                    kept = {"run": run, "posting": row.posting, "answer": answer}
                    with args.answers.open("a", encoding="utf-8") as answers:
                        answers.write(json.dumps(kept, ensure_ascii=False) + "\n")
                results.write(row.model_dump_json() + "\n")
                results.flush()
                print(f"{len(rows)}/{calls} {row.posting}: {row.verdict}, {row.seconds:.1f} s")
    if rows:
        print(f"Seconds per call, median: {statistics.median(row.seconds for row in rows):.1f}")
    for name in ("input_tokens", "output_tokens"):
        counts = [getattr(row, name) for row in rows if getattr(row, name) is not None]
        if counts:
            print(f"{name} per call, mean: {statistics.mean(counts):.0f}")


if __name__ == "__main__":
    logging.disable(logging.WARNING)  # each served workspace logs its requests and setup code
    try:
        main()
    except Failure as failure:
        raise SystemExit(str(failure)) from None
    except KeyboardInterrupt:
        raise SystemExit(130) from None
