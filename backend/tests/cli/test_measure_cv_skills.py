"""The set and the script that measure skills, with a fake Codex only."""

import json
import re

import pytest

import measure_cv_skills
from cli.test_match import UNSEEN, clis, codex  # noqa: F401
from measure_cv_skills import MARKS, PEOPLE


def answer(name, wrong=False):
    """What a perfect reader says about this CV, or one that gives every job every skill."""
    lines = PEOPLE[name]["lines"]
    titles = [
        next(i for i, line in enumerate(lines) if line.startswith(job["title"]) and i > 3)
        for job in PEOPLE[name]["jobs"]
    ]

    def quote(text, start=0):
        """Cite the first place of ``text`` from this line on, also across a line break."""
        for i in range(start, len(lines)):
            rows = [line.strip() for line in lines[i : i + 2]]
            if text in rows[0]:
                return {"text": text, "lines": [i + 1]}
            if text in " ".join(rows) and text not in rows[1]:
                return {"text": text, "lines": [i + 1, i + 2]}
        raise AssertionError(text)

    def skill(word, start=0):
        """Cite the actual spelling in the two CVs with short forms."""
        text = word
        if name in {"services", "platform"}:
            text = {"Kubernetes": "k8s", "PostgreSQL": "Postgres"}.get(word, word)
        # A single letter such as R has to cite the tool, not the start of “Ran”.
        if len(text) == 1:
            start = next(
                i
                for i in range(start, len(lines))
                if re.search(rf"\b{re.escape(text)}\b", lines[i])
            )
        return {"lines": quote(text, start)["lines"], "name": word}

    entries = []
    for job, start in zip(PEOPLE[name]["jobs"], titles, strict=True):
        dates = next(i for i in range(start, len(lines)) if re.search(r"\d{4} - ", lines[i]))
        stop = next((i for i in titles if i > start), len(lines))
        bullets = [i for i in range(start, stop) if lines[i].startswith("- ")]
        texts = [
            lines[i][2:] + (" " + lines[i + 1].strip() if lines[i + 1].startswith("  ") else "")
            for i in bullets
        ]
        required = [skill(word, start) for word in job["must"]]
        end = max(*bullets, *(item["lines"][-1] - 1 for item in required), dates)
        identifier = str(len(entries) + 1)
        entries.append(
            {
                "kind": "experience",
                "id": identifier,
                "title": job["title"],
                "organization": job["organization"],
                "place": None,
                "employment": "work",
                "start": job["start"],
                "end": job["end"],
                "current": job["end"] is None,
                "facts": [
                    quote(text, start) | {"id": f"{identifier}.{n}"}
                    for n, text in enumerate(texts, 1)
                ],
                "lines": list(range(start + 1, end + 2)),
                "skills": required + [skill(word) for word in job["never"] if wrong],
                "unsure": None,
            }
        )
    skills = []
    if words := PEOPLE[name]["list"]:
        last = max(i for i, line in enumerate(lines) if words[0] in line and words[-1] in line)
        skills = [skill(word, last) for word in words]
    languages = [skill(word) | {"level": None} for word in PEOPLE[name]["languages"]]
    return {
        "headline": None,
        "location": None,
        "entries": entries,
        "looks_for": [],
        "languages": languages,
        "other_facts": [],
        "other_skills": skills,
        "questions": [],
    }


def test_a_perfect_reader_reaches_every_mark(clis, tmp_path, capsys):  # noqa: F811
    """The way of a call without a call: ask, check, keep, score, and never ask again."""
    results = tmp_path / "results.jsonl"
    measure_cv_skills.main([str(results)])
    assert "6 calls of codex planned" in capsys.readouterr().out
    assert not results.exists()

    by_text = {
        PEOPLE[name]["lines"][-1]: {"stdout": codex(answer(name))["stdout"]} for name in PEOPLE
    }
    clis("codex", {"stdout": []}, **by_text)
    measure_cv_skills.main([str(results), "--yes"])
    out = capsys.readouterr().out
    marks = out.partition("Marks for ")[2]
    assert marks.count("True") == len(MARKS) and "False" not in marks, out
    rows = [json.loads(line) for line in results.read_text().splitlines()]
    assert [row["person"] for row in rows] == list(PEOPLE)
    for row in rows:
        one = measure_cv_skills.score(row)
        assert not one["missing"] and not one["never"] and not one["lost"] and not one["to_read"]
    measure_cv_skills.main([str(results), "--yes"])
    assert "0 calls of codex planned" in capsys.readouterr().out
    measure_cv_skills.main([str(results), "--runs", "3"])
    assert "12 calls of codex planned" in capsys.readouterr().out
    assert sum(bool(run["prompt"]) for run in clis.runs("codex")) == len(PEOPLE)


def test_no_call_without_a_visible_account(clis, tmp_path):  # noqa: F811
    """The person at the computer has to see whose plan is used."""
    clis("codex", {"stdout": []}, login=UNSEEN)
    with pytest.raises(SystemExit, match="shows no account"):
        measure_cv_skills.main([str(tmp_path / "results.jsonl"), "--yes"])
    assert not any(run["prompt"] for run in clis.runs("codex"))


def test_a_general_list_title_is_not_a_saved_skill():
    """Only the suggested names survive when the dashboard joins general lists."""
    read = answer("services")
    removed = read["other_skills"].pop(0)
    score = measure_cv_skills.score({"person": "services", "answer": read})
    assert score["list_missing"] == [removed["name"]]
    assert not score["languages_missing"]


def test_the_marks_count_over_all_runs(tmp_path, capsys):
    """A good run does not hide a bad one, and the worst one is shown."""
    rows = []
    for bad in (False, True):
        for name in PEOPLE:
            read = answer(name)
            if bad:
                read["other_skills"] = []
                read["entries"] = [entry | {"skills": []} for entry in read["entries"]]
            rows.append({"question": "q", "person": name, "model": "gpt-6.2-sol", "code": None})
            rows[-1] |= {"answer": read, "seconds": 1, "usage": {"output_tokens": 1}}
    results = tmp_path / "results.jsonl"
    results.write_text("\n".join(map(json.dumps, rows)))
    measure_cv_skills.main([str(results)])
    out = capsys.readouterr().out
    assert "all CVs: [45, 0], worst run 0" in out
    assert "'must': False" in out and "'list_missing': False" in out and "'never': True" in out


@pytest.mark.parametrize("name", PEOPLE)
def test_the_measurement_reports_every_skill_given_to_the_wrong_job(name):
    """The preview keeps suggestions and the measurement counts wrong associations."""
    one = measure_cv_skills.score({"person": name, "answer": answer(name, wrong=True)})
    assert not one["missing"]
    assert one["never"] == [
        f"{job['title']}: {skill}" for job in PEOPLE[name]["jobs"] for skill in job["never"]
    ]
