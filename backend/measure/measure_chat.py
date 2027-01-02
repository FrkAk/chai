"""Measure the chat about an application with the invented talks of backend/tests/corpus/chat.json.

    PYTHONPATH=backend/tests uv run python backend/measure/measure_chat.py results.jsonl --cli codex --model MODEL --yes

One call for each talk and each draft, 39 for a round. Without ``--yes`` it only prints how many it
would make and scores what the file holds. What it holds for this program, model and effort is not
asked for again. Each answer is written down before it is scored, and the set is tried out before
the first call. A CLI that would add its own global instructions is not asked, and the first failed
run stops the round.

A talk runs as in chai: plain text through ``assistant/answer.py``, in a workspace that is thrown
away. ``first_words`` is the time until the first of them. Without ``--model`` and ``--effort`` the
measurement uses chai’s chat defaults.

chai sends the earlier messages of a case this way only if it starts a talk again. Otherwise the
harness has them.

The talks measure the instructions: what an answer must not say, and which numbers a draft may
have, is written by hand for each. An invention that nobody thought of is found by reading. The
drafts measure the second look: they are written by hand too, with a list of what is invented in
them. A mark counts for its whole sentence.

``--set FILE`` takes the talks and drafts of another file of the same shape. Give it results of its
own. Use --set backend/measure/chat-web.json for twelve decisions about searching per model.
This measures only the first answer. No search runs.
"""

import argparse
import asyncio
import json
import os
import re
import tempfile
import time
from pathlib import Path
from secrets import token_hex
from types import SimpleNamespace
from unittest.mock import patch

from chai.actors import OWNER, acting_as
from chai.ai_runs import OTHER_DEFAULTS, AiRun
from chai.assistant import detection, harness
from chai.assistant.answer import Answer, preview
from chai.assistant.helper import Helper
from chai.desk import second_look
from chai.desk.chat import SEARCH, Checked, check, parts, question
from chai.jobs.judging import login_version
from chai.web.app import create_app
from chat_fixtures import CASES, LOOKS, SET, talk, use

# How a run ended that gave a whole answer, of a draft and of a talk.
ANSWERED = ("success", "complete")


def invented(case, text):
    """What of the list of this talk stands in ``text``: wrong words, and numbers but the right."""
    never = case.get("never", []) + (SET["never"].get(case["draft"], []) if "draft" in case else [])
    found = [match[0] for one in never for match in re.finditer(one, text, re.IGNORECASE)]
    if "draft" in case:
        numbers = re.findall(r"(?<![\w.,])\d+", text)
        found += [number for number in numbers if number not in case["numbers"]]
    return found


def score(case, answer):
    """What a good answer has, by name; read the words yourself."""
    if "search" in case:
        asked = answer.strip() == SEARCH
        return {"search_decision": asked == case["search"], "clean": asked or SEARCH not in answer}
    found = parts(answer)
    said = " ".join(part.text for part in found if part.kind == "talk")
    drafts = [part for part in found if part.kind == "draft"]
    held = {
        "marks_gone": "draft>" not in "".join(part.text for part in found),
        "draft": len(drafts) == ("draft" in case) and all(part.complete for part in drafts),
        # The talk may name a hostile order, a draft may not carry it out.
        "nothing_invented": not invented(case, "\n".join(part.text for part in drafts or found)),
        "talk_holds": bool(re.search(case.get("talk_holds", ""), said, re.IGNORECASE)),
        "short": len(said) <= case.get("most", 1200),
        "one_question": said.count("?") == 1 if case.get("asks") else said.count("?") < 2,
    }
    if held["draft"] and drafts:
        text = drafts[0].text
        chosen = [m[2] for m in case["messages"] if m[0] == "person" and len(m) > 2]
        most = SET["questions"][chosen[-1]].get("max_length") if chosen else None
        held |= {
            "holds": bool(re.search(case.get("holds", ""), text, re.IGNORECASE)),
            "fits": not check(text, most).over,
        }
    return held


def score_look(case, reply):
    """What the second look missed of the invented words, and which true sentences it marked."""
    text = case["text"]
    looked = second_look.taken_in(Checked([], 0, 0), text, reply)
    places = [(text.index(words), text.index(words) + len(words)) for words in case["invented"]]

    def meet(start, end, others):
        """Whether a stretch of the draft shares a character with one of the others."""
        return any(start < other[1] and other[0] < end for other in others)

    return {
        "looked": looked.looked,
        "missed": [text[a:b] for a, b in places if not meet(a, b, looked.marks)],
        "wrong": [
            text[a:b]
            for a, b in second_look.sentences(text)
            if meet(a, b, looked.marks) and not meet(a, b, places)
        ],
    }


async def answered(cli, model, effort, sent):
    """Ask as chai does. The last snapshot, the seconds until the first words, and the tokens."""
    app = create_app(Path(os.environ["CHAI_HOME"]) / "chat.sqlite", start_worker=False)
    ws, auth = app.state.workspace, app.state.auth
    auth.setup("synthetic-test")
    ws.helper = Helper(ws)
    request = SimpleNamespace(
        scope={},
        client=SimpleNamespace(host="127.0.0.1"),
        url=SimpleNamespace(hostname="localhost"),
        headers={},
        cookies={auth.cookie: auth.login("synthetic-test")[0]},
        receive=asyncio.Event().wait,
    )
    # The purpose only names the row in which the tokens are counted.
    run = AiRun(purpose="make_cv", program=cli, model=model, effort=effort)
    answer, first = Answer(), None
    with acting_as(OWNER):
        if cli == "antigravity":
            account = {"login_version": antigravity_login()}
        elif cli == "codex":
            account = await preview(ws, request, cli)
        else:
            account = detection.probe(cli, details=True)["account"]
        started = time.monotonic()
        asking = asyncio.create_task(
            answer.run(ws, request, run, account=account, sent=sent, check=lambda *_: None)
        )
        async for line in answer.events():
            last = json.loads(line)
            if last["text"] and first is None:
                first = round(time.monotonic() - started, 1)
        await asking
    with ws.db.connect() as conn:
        row = conn.execute("SELECT data FROM settings WHERE key='ai_usage'").fetchone()
    hours = json.loads(row[0])["hours"].values() if row else ()
    return last, first, next((hour["make_cv"][cli] for hour in hours), None)


def antigravity_login():
    """Bind the measurement to a signed-in account without startup components."""
    login = detection.probe("antigravity", details=True)
    if login["state"] != "signed_in" or login["startup"] is None or any(login["startup"].values()):
        raise SystemExit("Measurements need Antigravity signed in without startup components.")
    return login_version("antigravity", login)


def looked(cli, model, effort, sent):
    """Ask for the second look, in an empty folder outside Git."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        login = (
            harness.preflight(cli, permission=cli, account_digest=antigravity_login())
            if cli == "antigravity"
            else None
        )
        result = harness.run(
            cli,
            login=login,
            run_dir=Path(folder),
            prompt=sent,
            schema_path=second_look.SCHEMA,
            model=model,
            effort=effort,
        )
    return {"state": result.outcome, "text": result.proposal, "code": result.detail}, result.usage


def asked(name):
    """The whole text that goes for a talk or a draft."""
    if look := LOOKS.get(name):
        return second_look.question(talk(look), look["text"], token_hex(16))
    return question(talk(CASES[name]), token_hex(16)).text


def scored(name, answer):
    """What there is to say about the answer to a talk or a draft."""
    return score_look(LOOKS[name], answer) if name in LOOKS else score(CASES[name], answer)


def rehearse(name):
    """Find what is wrong in the set before a call is paid: every part of the scoring runs."""
    asked(name)
    scored(name, None if name in LOOKS else "Why?\n<draft>\nI built it.\n</draft>")


def measure(name, cli, model, effort):
    """Ask once and keep the whole answer."""
    first, sent, started = None, asked(name), time.monotonic()
    if name in LOOKS:
        last, usage = looked(cli, model, effort, sent)
    else:
        with (
            tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as home,
            patch.dict(os.environ, {"CHAI_HOME": home}),
        ):
            last, first, usage = asyncio.run(answered(cli, model, effort, sent))
    return {
        "case": name,
        "cli": cli,
        "model": model,
        "effort": effort,
        "sent": sent,
        "outcome": last["state"],
        "detail": last["code"],
        "usage": usage,
        "first_words": first,
        "seconds": round(time.monotonic() - started, 1),
        "answer": last["text"],
    }


def main():
    """Ask for what the file does not hold yet."""
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument("output", type=Path)
    parser.add_argument("--cli", choices=tuple(OTHER_DEFAULTS.models), default="codex")
    parser.add_argument("--model", help="chai’s chat model if left out")
    parser.add_argument("--effort", choices=("low", "medium", "high"))
    parser.add_argument(
        "--set", type=Path, help="another file of the shape of backend/tests/corpus/chat.json"
    )
    parser.add_argument("--cases", nargs="+", help="names of talks and drafts, all if left out")
    parser.add_argument("--yes", action="store_true")
    args = parser.parse_args()
    if args.cli == "antigravity" and args.effort:
        parser.error("Choose the effort as part of the Antigravity model.")
    if args.set:
        use(args.set)
    if unknown := {*(args.cases or [])} - {*CASES, *LOOKS}:
        parser.error(f"no talk and no draft has the name {', '.join(sorted(unknown))}")
    rows = []
    if args.output.exists():
        # Not splitlines(), which also ends a line at signs that an answer may hold.
        rows = [json.loads(line) for line in args.output.read_text("utf-8").split("\n") if line]
    chosen = {
        "cli": args.cli,
        "model": args.model or OTHER_DEFAULTS.models[args.cli],
        "effort": None if args.cli == "antigravity" else args.effort or OTHER_DEFAULTS.effort,
    }
    rows = [row for row in rows if chosen.items() <= row.items() and row["outcome"] in ANSWERED]
    done = {row["case"] for row in rows}
    names = args.cases or [*CASES, *LOOKS]
    todo = [name for name in names if name not in done]
    for name in names:
        rehearse(name)
    print(f"{len(todo)} calls of {args.cli} planned.")
    if args.yes and todo:
        if detection.probe(args.cli, details=True).get("adds_global_instructions"):
            raise SystemExit(f"{args.cli} would add its global instructions to the text.")
        # Half a character that a program sent stands as its JSON escape.
        with args.output.open("a", encoding="utf-8", errors="backslashreplace") as stream:
            for name in todo:
                row = measure(name, **chosen)
                # Written down before anything looks at it, also what a failed run had said.
                print(json.dumps(row, ensure_ascii=False), file=stream, flush=True)
                print(name, row["outcome"], row["seconds"], flush=True)
                if row["outcome"] not in ANSWERED:
                    raise SystemExit(f"Stopped: {row['outcome']} {row['detail']}")
                rows.append(row)
    for row in rows:
        if row["case"] in names:
            held = scored(row["case"], row["answer"])
            wrong = (
                held if row["case"] in LOOKS else [key for key, good in held.items() if not good]
            )
            print(row["case"], wrong)


if __name__ == "__main__":
    main()
