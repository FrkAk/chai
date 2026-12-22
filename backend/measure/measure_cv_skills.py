"""Measure which skills the AI finds at each job of the invented CVs of cv-skills.json.

    PYTHONPATH=backend/tests uv run python backend/measure/measure_cv_skills.py results.jsonl --yes

It asks the question of the checkout it lies in, one Codex call for each CV. To compare, copy this
file and the CVs into a checkout that has the other question and run it there first, then here, both
times with the same results file. The first question in the file is the one to compare with.

One answer varies much from the next, so ``--runs 3`` reads each CV three times. The marks count
over all runs. Every answer in the file is checked by the chai of this checkout.

Without ``--yes`` it only prints how many calls it would make and scores what the file holds. A run
the file already has for a question is not asked for again, and the first failure ends it. Codex is
not asked if it shows no account or would add its own global instructions.

For each job ``must`` lists the skills that its text says were used there, ``may`` words that can
pass for a skill, and ``never`` skills that stand elsewhere in the CV or that the text rules out.
The dashboard joins general lists and keeps only the skill names. A language with its level
can also be saved as the title of a language entry.
``marks`` says what a good question reaches. It is fixed before the first call. ``to read`` lists
skills in none of the three.
"""

import argparse
import contextlib
import hashlib
import io
import json
import os
import re
import tempfile
import threading
import time
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from pydantic_core import to_jsonable_python

from chai.ai_runs import OTHER_DEFAULTS
from chai.assistant import detection
from chai.career.cv_read import SCHEMA, check
from chai.cli import cv
from chai.common import cv_lines

SET = json.loads((Path(__file__).parent / "cv-skills.json").read_text())
PEOPLE, MARKS = SET["people"], SET["marks"]


def question():
    """A short name for the question this chai asks: its text and the shape of the answer."""
    prompt = Path(cv.__file__).with_name("cv.prompt.txt").read_text()
    shape = SCHEMA.read_text()
    return hashlib.sha256((prompt + shape).encode()).hexdigest()[:8]


def texts(name):
    """A CV, and its lines as chai numbers them."""
    text = "\n".join(PEOPLE[name]["lines"])
    return text, "\n".join(cv_lines(text).values())


def measure(name, model, account):
    """Read one CV as chai does, and keep the answer as the program gave it."""
    kept = {}

    def ask(*args, asked=cv.ask):
        """Ask with the time limit that the service sets, and keep the whole answer."""
        kept.update(asked(*args))
        return kept

    text, sent = texts(name)
    body = {
        "provider": "codex",
        "account": account,
        "model": model,
        "effort": OTHER_DEFAULTS.effort,
    }
    allowed = threading.Event()
    allowed.set()
    code = None
    started = time.monotonic()
    with (
        patch.object(cv, "receive", return_value=(body | {"text": text, "sent": sent}, allowed)),
        patch.object(cv, "ask", ask),
        contextlib.redirect_stdout(io.StringIO()),
    ):
        try:
            cv.read()
        except ValueError as error:
            code = str(error)
    return {
        "question": question(),
        "person": name,
        "model": model,
        "seconds": round(time.monotonic() - started, 1),
        "usage": kept.get("usage"),
        "answer": kept.get("proposal"),
        "code": kept.get("code", code),
    }


def names(word, skills):
    """The skills that hold this word whole."""
    whole = re.compile(rf"(?<!\w){re.escape(word)}(?!\w)", re.IGNORECASE)
    return [skill for skill in skills if whole.search(skill)]


def score(row):
    """Compare one read with what was written down for its CV."""
    person = PEOPLE[row["person"]]
    text, sent = texts(row["person"])
    checked = check(text, json.dumps(row["answer"]), sent=sent)
    entries = to_jsonable_python(checked.entries)
    values = [entry["values"] for entry in entries]
    result = {
        "found": 0,
        "must": 0,
        "missing": [],
        "never": [],
        "to_read": [],
        "lost": [],
        "marks": sorted(mark for entry in entries for mark in entry["marks"]),
    }
    for job in person["jobs"]:
        title = job["title"]
        # One title can stand within another, as Nurse in Staff Nurse.
        at = next((v for v in values if v.get("title", "").startswith(title)), {})
        dates = at.get("dates") or {}
        skills = at.get("skills", [])
        missing = [word for word in job["must"] if not names(word, skills)]
        result["must"] += len(job["must"])
        result["found"] += len(job["must"]) - len(missing)
        result["missing"] += [f"{title}: {word}" for word in missing]
        result["never"] += [f"{title}: {word}" for word in job["never"] if names(word, skills)]
        known = [
            skill
            for word in job["must"] + job["may"] + job["never"]
            for skill in names(word, skills)
        ]
        result["to_read"] += [f"{title}: {skill}" for skill in skills if skill not in known]
        same = {
            "title": bool(at),
            "organization": job["organization"] in at.get("organization", ""),
            "start": dates.get("start") == job["start"],
            "end": dates.get("end") == job["end"],
        }
        result["lost"] += [f"{title}: {key}" for key, kept in same.items() if not kept]
    for key, kind in (("list", "skill"), ("languages", "language")):
        rows = [v for v in values if v["kind"] == kind]
        listed = [name for row in rows for name in row.get("skills", [])]
        if kind == "language":
            listed.extend(row.get("title", "") for row in rows)
        result[f"{key}_missing"] = [word for word in person[key] if not names(word, listed)]
    cited = {n for entry in values for fact in entry["facts"] for n in fact["lines"]}
    for n, line in enumerate(text.splitlines(), 1):
        if line.startswith("- ") and n not in cited:
            result["lost"].append(line[2:])
    return result


def report(rows):
    """Print what each question found in its runs, and which marks the last one reaches."""
    found = {}
    for row in rows:
        found.setdefault(row["question"], {}).setdefault(row["person"], []).append(
            score(row)
            | {"seconds": row["seconds"], "tokens": (row["usage"] or {}).get("output_tokens")}
        )
    for name, people in found.items():
        print(f"\n== question {name}")
        for person, runs in people.items():
            skills, seconds, tokens = (
                [run[k] for run in runs] for k in ("found", "seconds", "tokens")
            )
            print(f"  {person}: {skills} of {runs[0]['must']} skills")
            print(f"    seconds {seconds}, written tokens {tokens}")
            for key in runs[0]:
                if isinstance(runs[0][key], list) and (
                    seen := Counter(one for run in runs for one in run[key])
                ):
                    print(f"    {key.replace('_', ' ')}: {dict(seen)}")
        if len(people) == len(PEOPLE):
            rounds = [
                sum(run["found"] for run in runs) for runs in zip(*people.values(), strict=False)
            ]
            print(f"  all CVs: {rounds}, worst run {min(rounds)}")

    questions = list(found)
    first, last = found[questions[0]], found[questions[-1]]
    if len(last) < len(PEOPLE):
        print("\nNot every CV was read with the last question.")
        return
    every = [run for runs in last.values() for run in runs]

    def reaches(runs, share):
        """Whether these runs together found this share of the skills."""
        return sum(run["found"] for run in runs) >= share * sum(run["must"] for run in runs)

    worse = [
        one
        for person, runs in last.items()
        for key in ("lost", "marks")
        for run in runs
        for one in set(run[key]).difference(*(old[key] for old in first.get(person, [])))
    ]
    reached = {
        "must": reaches(every, MARKS["must"]),
        "must_each": all(reaches(runs, MARKS["must_each"]) for runs in last.values()),
        **{
            key: sum(len(run[key]) for run in every) <= MARKS[key]
            for key in ("never", "list_missing", "languages_missing")
        },
        "lost_more_than_before": len(worse) <= MARKS["lost_more_than_before"],
        "seconds": max(run["seconds"] for run in every) <= MARKS["seconds"],
    }
    print(f"\nMarks for {questions[-1]}, compared with {questions[0]}: {reached}")


def main(argv=None):
    """Ask for the CVs that the file does not hold yet, then score all it holds."""
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument("output", type=Path)
    parser.add_argument("--model", default=OTHER_DEFAULTS.models["codex"])
    parser.add_argument("--people", nargs="+", choices=PEOPLE, default=list(PEOPLE))
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--yes", action="store_true")
    args = parser.parse_args(argv)
    rows = (
        [json.loads(line) for line in args.output.read_text().splitlines()]
        if args.output.exists()
        else []
    )
    rows = [row for row in rows if row["model"] == args.model and not row["code"]]
    held = Counter(row["person"] for row in rows if row["question"] == question())
    todo = [name for run in range(args.runs) for name in args.people if held[name] <= run]
    print(f"{len(todo)} calls of codex planned with {args.model}, for question {question()}.")
    if todo and args.yes:
        with (
            tempfile.TemporaryDirectory() as home,
            patch.dict(os.environ, CHAI_HOME=home),
            args.output.open("a", encoding="utf-8") as stream,
        ):
            login = detection.probe("codex", details=True)
            if login["state"] != "signed_in" or not login["account"]:
                raise SystemExit("codex is not signed in, or shows no account.")
            if login["adds_global_instructions"]:
                raise SystemExit("codex would add its global instructions to the text.")
            for name in todo:
                row = measure(name, args.model, login["account"])
                print(json.dumps(row, ensure_ascii=False), file=stream, flush=True)
                if row["code"]:
                    raise SystemExit(f"Stopped: {row['code']}")
                rows.append(row)
    if rows:
        report(rows)


if __name__ == "__main__":
    main()
