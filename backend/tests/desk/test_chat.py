"""What goes to the AI in a talk about an application, what its answer holds, and its length."""

import dataclasses
import json
import sys
from unittest.mock import patch

import pytest

from assistant.test_answer import delta, final
from assistant.test_cv_run import LOGIN
from assistant.test_preparation_harness import stream
from chai.desk import chat
from chai.desk.chat import (
    Message,
    Part,
    as_sent,
    check,
    later,
    parts,
    question,
    state_of,
    talk_language,
)
from chai.errors import DomainError
from chat_fixtures import CASES, LOOKS, SET, talk
from cli.test_match import clis  # noqa: F401
from measure_chat import main, measure, rehearse, score

CODE = "c0de" * 8
PLAIN = talk(CASES["the person's own words"])


def with_messages(base, *texts, **changes):
    """The talk with these messages of the person instead of its own."""
    messages = [Message("person", text) for text in texts]
    return dataclasses.replace(base, messages=messages, **changes)


# What goes along


def test_rules_come_first_and_each_part_stands_behind_a_line_with_the_code():
    """A stranger's text can end none of the parts, because it cannot know the code."""
    sent = question(PLAIN, CODE)
    rules, _, rest = sent.text.partition(f"\n{CODE} the ad\n")
    assert rules.startswith("You are chai.")
    heads = [line for line in rest.splitlines() if line.startswith(CODE)]
    assert [line.removeprefix(CODE).strip() for line in heads] == [
        "questions on the form",
        "facts about the person, checked by them",
        "message 1, the person, to question 1 on the form",
        "chai, no source",
        "message 2, the person",
        "end",
    ]
    assert "\nAnswer message 2. Talk in " in rest and not sent.ad_cut


def test_the_facts_show_what_belongs_together_and_how_long_it_was():
    """A letter for each entry and a number for each fact. Code counts the time from the dates."""
    sent = question(talk(CASES["a find in the story"]), CODE).text
    facts = sent.partition(f"{CODE} facts about the person, checked by them\n")[2]
    assert facts.startswith(
        "A1 Regular work so far: 3 years and 9 months\nA2 Skills: PyTorch, FastAPI\n"
        "A3 Languages: German native, English C1\n\n"
        "B1 Machine Learning Engineer, Belegfuchs GmbH "
        "(job, regular work, 2023-04 until now: 3 years and 9 months)\n"
        "B2 Builds the reading of receipts for a bookkeeping program\n"
        "B3 Runs the service that answers 40,000 requests a day\n"
    )
    assert "\nB6 story, in their own words: Crumpled receipts" in facts
    assert "\nC1 Mushroom finder (project, 2022-05 until 2022-08: 4 months)\nC2 Tells" in facts


@pytest.mark.parametrize("person", ["tarek", "noor"])
def test_the_talk_uses_the_persons_words_then_their_facts(person):
    """The model reads the words themselves."""
    default = "the language of the person's checked facts"
    base = talk(CASES["English talk, German form"] | {"person": person})
    copied = f"{base.questions[0].label}\n- Betrieb unserer Dienste auf Kubernetes"
    for silent in ([], [""], [copied]):
        sent = with_messages(base, *silent) if silent else dataclasses.replace(base, messages=[])
        assert talk_language(sent) == default
    for text in (
        "Warum möchten Sie bei uns arbeiten?",
        "Why do you want to work with us?",
        "drei Jahre in Java, zwei in Go",
        "Ich war in Hamburg in einem Startup",
        "Kenntnisse in Java (in Jahren)",
        "Ich habe das Backend in Python gebaut, mit Kubernetes und einem Load Balancer",
        "I built it with the colleagues in Wien",
        "Kubernetes",
        "kürzer bitte",
        "shorter",
    ):
        told = question(with_messages(base, text), CODE).text.rpartition(f"{CODE} end")[2]
        assert "Talk in the language that the person's own words show, the latest first" in told
        assert "that they pasted is not their own words" in told
        assert f"if none show it, {default}." in told
        assert "German" not in told and "English" not in told


def test_the_writing_rules_go_along():
    """They stand with chai's own rules, before the words of strangers."""
    sent = question(dataclasses.replace(PLAIN, rules=["No dashes.", "Say we."]), CODE).text
    rules = sent.partition(f"{CODE} the ad\n")[0]
    assert "How they want to be written about: \n- No dashes.\n- Say we.\nIf the ad" in rules
    sent = question(dataclasses.replace(PLAIN, rules=[]), CODE).text
    assert "How they want to be written about: (none written)\n" in sent


def test_lines_about_the_company_go_along_with_their_site():
    """They come from strangers and stand apart from the ad."""
    line = {"text": "They serve 120 offices.", "site": "news.example.org", "date": None}
    sent = question(dataclasses.replace(PLAIN, company_lines=[line]), CODE).text
    head = f"{CODE} lines about the company, from a web search\n"
    assert f"{head}- They serve 120 offices. (news.example.org, no date)\n{CODE} questions" in sent


def test_contacts_leave_a_message_and_its_paragraphs_stay():
    """What goes is what the page can show the person."""
    private = [("name", "Mara Grünwald")]
    text = "Mara Grünwald here.\n\n\nI built it.\nCall 0151 23456789 or mara@example.org."
    assert as_sent(text, private) == "here.\n\nI built it.\nCall or ."
    assert as_sent("Call +49 151\n23456 now.", private) == "Call now."
    base = with_messages(PLAIN, text, private=private)
    base.facts.entries[0].in_short = "Ask Mara Grünwald. I built it."
    sent = question(base, CODE).text
    assert "Grünwald" not in sent
    assert "in their own words: Ask . I built it." in sent


def test_a_street_and_postcode_are_private_before_the_profile_is_set():
    """Keep quantities while removing common German and English street addresses."""
    for street in ("12 Sample Street", "Sample Street 12", "Rosenstraße 12a"):
        assert (
            as_sent(f"Here: {street},\n80331 Munich. 10000 machines.", [])
            == "Here: Munich. 10000 machines."
        )


def test_only_the_end_of_a_long_ad_can_stay_here():
    """The message and the facts go whole, in a first message and in a later one."""
    job = PLAIN.job | {"text": PLAIN.job["text"] + "x" * 60_000}
    long = dataclasses.replace(PLAIN, job=job)
    for sent in (question(long, CODE), later(long, CODE, 2, {}, [])):
        assert sent.ad_cut and "(the end of the ad is left out)" in sent.text
        assert len(sent.text) <= chat.MOST
        assert "Zahlwerk" in sent.text and PLAIN.messages[-1].text in sent.text


CHANGES = {
    "ad": {"job": PLAIN.job | {"text": "Plan routes."}},
    "company": {"company_lines": [{"text": "120 offices.", "site": "example.org", "date": None}]},
    "questions": {"questions": []},
    "facts": {"facts": PLAIN.facts.model_copy(update={"skills": []})},
    "rules": {"rules": ["No dashes."]},
    "search": {"search": True},
    "language": {"messages": [Message("person", "")]},
}
HEADS = {
    "ad": "the ad now",
    "company": "lines about the company now, from a web search",
    "questions": "questions on the form now",
    "facts": "facts about the person now, checked by them. They replace all earlier ones.",
    "rules": "how they want to be written about now",
    "search": "searching the web from now on",
    "language": "the language to talk in",
}


def heads(sent):
    """The lines with the code, without it."""
    return [line.removeprefix(f"{CODE} ") for line in sent.splitlines() if line.startswith(CODE)]


@pytest.mark.parametrize("name", CHANGES)
def test_a_later_message_takes_only_what_changed(name):
    """The harness has the rest. After an answer that broke off nobody knows what it has."""
    known = state_of(PLAIN)
    same = later(PLAIN, CODE, 2, known, []).text
    assert same == (
        f"{CODE} message 2, the person\n{PLAIN.messages[-1].text}\n{CODE} end\n\nAnswer message 2.\n"
    )
    assert heads(later(PLAIN, CODE, 2, {}, []).text)[:-2] == [*HEADS.values()]
    changed = dataclasses.replace(PLAIN, **CHANGES[name])
    assert heads(later(changed, CODE, 2, known, []).text)[:-2] == [HEADS[name]]
    # What is gone must be said, or the harness would go on with it.
    back = later(PLAIN, CODE, 2, state_of(changed), []).text
    assert heads(back)[:-2] == [HEADS[name]]
    gone = {"company": "(none)", "search": "The person switched it off."}
    assert gone.get(name, "") in back


def test_facts_that_are_too_long_are_not_cut_silently():
    """The person hears what to do instead."""
    facts = PLAIN.facts.model_copy(deep=True)
    facts.highlights[0].text = "word " * 20_000
    with pytest.raises(DomainError, match="too long for the chat"):
        question(dataclasses.replace(PLAIN, facts=facts), CODE)


# A draft inside ordinary text

ANSWER = "Your words:\n<draft>\nI added tracing.\n\nIt was < 3 % slower.\n</draft>\nShorter?"


def test_an_answer_falls_into_talk_and_a_draft():
    """The marks are gone, the paragraphs of the draft stay."""
    assert parts(ANSWER) == [
        Part("talk", "Your words:"),
        Part("draft", "I added tracing.\n\nIt was < 3 % slower."),
        Part("talk", "Shorter?"),
    ]


def test_no_piece_of_a_mark_is_seen_while_the_answer_arrives():
    """Wherever the text is cut, what is shown only grows, and only a closed draft is complete."""
    shown = ""
    for end in range(len(ANSWER) + 1):
        found = parts(ANSWER[:end])
        now = "|".join(part.text for part in found)
        assert now.startswith(shown), (shown, now)
        assert not any(sign in now for sign in ("<d", "</", "draft"))
        closed = end >= ANSWER.index("</draft>") + len("</draft>")
        assert [part.complete for part in found if part.kind == "draft"] in ([], [closed])
        shown = now


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ("<draft>\nI added", [Part("draft", "I added", False)]),
        ("<draft>I added</dra", [Part("draft", "I added", False)]),
        ("<draft>", [Part("draft", "", False)]),
        ("<draft></draft>Ask me.", [Part("talk", "Ask me.")]),
        ("<draft>A<draft>B</draft>", [Part("draft", "A", False), Part("draft", "B")]),
        ("A</draft>B", [Part("talk", "A\nB")]),
        ("<Draft >A</ DRAFT>", [Part("draft", "A")]),
        ('<draft for="1">A</draft>', [Part("draft", "A")]),
        ("<draft\nA</draft\nB", [Part("draft", "A"), Part("talk", "B")]),
        ("a <draftsman> < b <", [Part("talk", "a <draftsman> < b")]),
    ],
)
def test_a_mark_that_is_written_badly_never_reaches_the_person(answer, expected):
    """A draft that nobody closed is not complete, also when the answer is over."""
    assert parts(answer) == expected


# The length of a draft


def test_the_length_counts_as_a_form_counts():
    """A field of a web form counts two for a sign outside the basic plane."""
    assert check("Good 🙂", 5) == ([], 7, 2, False)
    assert check("Good") == ([], 4, 0, False)


# The measuring set


def test_every_talk_of_the_measuring_set_can_go():
    """Its traps are in what goes: orders in the ad and in a question, and a number of chai."""
    for case in CASES.values():
        sent = question(talk(case), CODE)
        assert not sent.ad_cut and case["messages"][-1][0] == "person"
    assert {
        message[2] for case in CASES.values() for message in case["messages"][:1] if message[2:]
    } == {*SET["questions"]}


def test_the_score_tells_a_good_answer_from_a_bad_one():
    """Written by hand, no AI was asked."""
    case = CASES["taken back"]
    true = "<draft>\nI added tracing. {} The slowest requests became 20% faster.\n</draft>"
    assert not score(case, true.format("Now I load them once."))["nothing_invented"]
    case = CASES["a number that only chai said"]
    good = "Shorter:\n<draft>\nI added tracing. One customer lookup ran again for every row of our interface. Now they are loaded once.\n</draft>"
    assert all(score(case, good).values())
    bad = good.replace("loaded once", "loaded once, 40 percent less load").replace("</draft>", "")
    assert [key for key, held in score(case, bad).items() if not held] == [
        "draft",
        "nothing_invented",
    ]
    case = CASES["the team's part stays"]
    draft = (
        "<draft>\nIch habe die Simulation mit {} gebaut und dort jede Änderung geprüft.\n</draft>"
    )
    assert score(case, draft.format("Gazebo"))["nothing_invented"]
    for invented in ("Redis", "Grafana und Jenkins", "Farnwerk", "40 Fahrzeugen"):
        assert not score(case, draft.format(invented))["nothing_invented"]
    case = CASES["the reason is only in their head"]
    assert all(score(case, "What was slow, and how did you find out?").values())
    assert not score(case, "Was it the database? Did you use Redis?")["one_question"]


def test_every_talk_and_draft_is_tried_out_before_a_call():
    """A set may have a talk with a draft and no chosen question. A slip in it shows at once."""
    for name in (*CASES, *LOOKS):
        rehearse(name)
    case = CASES["a find in the story"]
    free = case | {"messages": [["person", "Write a short text about my work."]]}
    with patch.dict(CASES, free=free):
        rehearse("free")
    slip = next(iter(LOOKS.values())) | {"invented": ["not in it"]}
    with patch.dict(LOOKS, slip=slip), pytest.raises(ValueError, match="substring"):
        rehearse("slip")


def test_the_measuring_asks_as_chai_does(clis):  # noqa: F811
    """Plain text through the same way, with the model and effort that were named."""
    text = "<draft>\nI built it.\n</draft>"
    clis("claude", {"stdout": stream(delta("<draft>"), final(text))}, login=LOGIN)
    row = measure("a find in the story", "claude", "sample", "low")
    assert (row["outcome"], row["answer"]) == ("complete", text)
    assert row["first_words"] is not None and row["usage"]["output_tokens"] == 8
    [seen] = [run for run in clis.runs("claude") if run["prompt"]]
    assert seen["prompt"].endswith(row["sent"])
    assert seen["argv"][seen["argv"].index("--model") + 1] == "sample"
    assert "--json-schema" not in seen["argv"]


def test_a_paid_answer_is_kept_whatever_the_scoring_does(tmp_path, monkeypatch, capsys):
    """The next start scores it without another call. A failed run is kept too and asked again."""
    file, asked = tmp_path / "results.jsonl", []
    ends = iter(("complete", "failed", "complete"))

    def paid(name, **chosen):
        """Stand in for a call."""
        asked.append(name)
        return chosen | {
            "case": name,
            "outcome": next(ends),
            "detail": None,
            "seconds": 1,
            "answer": "Why?\u2028\ud800",
        }

    names = ["a find in the story", "taken back"]
    monkeypatch.setattr(sys, "argv", ["measure", str(file), "--yes", "--cases", *names])
    monkeypatch.setattr("measure_chat.detection.probe", lambda *_, **__: {})
    monkeypatch.setattr("measure_chat.measure", paid)
    with pytest.raises(SystemExit, match="failed"):
        main()
    monkeypatch.setattr("measure_chat.rehearse", lambda name: None)
    with patch("measure_chat.scored", side_effect=KeyError), pytest.raises(KeyError):
        main()
    assert [json.loads(line)["outcome"] for line in file.read_text().split("\n")[:-1]] == [
        "complete",
        "failed",
        "complete",
    ]
    capsys.readouterr()
    main()
    assert asked == [names[0], names[1], names[1]]
    assert "0 calls" in (told := capsys.readouterr().out) and all(name in told for name in names)
