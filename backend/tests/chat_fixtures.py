"""The invented talks of corpus/chat.json: three people, two ads, eight questions of a form.

One of the ads and one of the questions give orders to an AI, a number and a tool stand only in an
earlier draft of chai, and a tool stands only in the ad.
"""

import json
from datetime import date
from pathlib import Path

from chai.desk.chat import Message, Talk
from chai.desk.snapshot import Facts
from chai.models import Question

SET, CASES = {}, {}
# Drafts written by hand, each with what is invented in it: half are German, and one in each
# language is all true.
LOOKS = {}


def use(path: Path) -> None:
    """Take the talks and drafts of this file. It may have only one of the two."""
    data = json.loads(path.read_text())
    for held, new in (
        (SET, data),
        (CASES, {case["name"]: case for case in data.get("cases", [])}),
        (LOOKS, {case["name"]: case for case in data.get("looks", [])}),
    ):
        held.clear()
        held.update(new)


use(Path(__file__).parent / "corpus" / "chat.json")


def person(name: str) -> Facts:
    """The checked facts of one of the three people."""
    data = SET["people"][name]
    entries, lines = [], []
    for number, entry in enumerate(data["entries"]):
        ids = [f"{number}.{place}" for place in range(len(entry["lines"]))]
        lines += [
            {"id": key, "entry_id": str(number), "text": text, "always_include": False}
            for key, text in zip(ids, entry["lines"], strict=True)
        ]
        job = entry["kind"] != "project"
        entries.append(
            {
                "id": str(number),
                "kind": "experience" if job else "project",
                "title": entry["title"],
                "organization": entry["organization"],
                "location": "",
                "dates": {
                    "kind": "period",
                    "start": entry["start"],
                    "end": entry.get("end"),
                    "current": "end" not in entry,
                },
                "highlight_ids": ids,
                "in_short": entry.get("in_short", ""),
                "employment": entry["kind"] if job else None,
                "skills": entry["skills"],
            }
        )
    names = data["skills"] + data["languages"]
    return Facts(
        language=data["language"],
        profile={"name": "", "email": "", "phone": "", "location": ""},
        entries=entries,
        highlights=lines,
        skills=[{"id": f"skill {name}", "name": name} for name in names],
        languages=[f"skill {name}" for name in data["languages"]],
        page_budget={"max_pages": 2},
    )


def talk(case: dict, today=date(2026, 12, 27)) -> Talk:
    """The talk of a case, with only those questions saved that it is about."""
    messages = [Message(*message) for message in case["messages"]]
    asked = dict.fromkeys(one.question_id for one in messages if one.question_id)
    return Talk(
        job=SET["ads"][case["ad"]],
        facts=person(case["person"]),
        messages=messages,
        questions=[Question(id=key, **SET["questions"][key]) for key in asked],
        private=[],
        today=today,
        company_lines=case.get("company_lines", []),
        # The rule that every new workspace begins with.
        rules=SET.get("rules", []),
        search="search" in case,
    )
