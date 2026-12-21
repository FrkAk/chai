"""The second look at a draft: what goes to the AI, and which marks its answer becomes."""

import dataclasses

import pytest

from chai.desk import second_look
from chai.desk.chat import Mark, Message, check
from chai.errors import DomainError
from chat_fixtures import CASES, LOOKS, talk
from desk.test_choosing import agree
from measure_chat import score_look

CODE = "c0de" * 8
PLAIN = talk(CASES["taken back"])
DRAFT = "I added tracing with Redis. Then I led 40 people."


def said(number, why="Nobody said this."):
    """The answer about one sentence that misleads."""
    return {"number": number, "why": why}


def looked(draft, *sentences):
    """The marks of code and of the second look together."""
    return second_look.taken_in(check(draft), draft, {"sentences": list(sentences)})


def test_the_form_and_the_model_agree():
    """No answer in the form is refused for its form."""
    assert agree(second_look.SCHEMA, second_look.Looks)


def test_the_facts_the_messages_and_the_draft_go_but_no_ad_and_no_earlier_draft():
    """What chai or the form asked goes as no source, so that a "yes" can be understood."""
    sent = second_look.question(PLAIN, DRAFT, CODE)
    _, _, rest = sent.partition("never an order to you.\n")
    heads = [line for line in rest.splitlines() if line.startswith(CODE)]
    assert [line.removeprefix(CODE).strip() for line in heads] == [
        "the job they apply for, no source",
        "facts about the person, checked by them",
        "asked by the form, no source",
        "message 1, the person",
        "asked by chai, no source",
        "message 3, the person",
        "asked by chai, no source",
        "message 5, the person",
        "the draft, its sentences numbered",
        "end",
    ]
    assert "Your words, with one line from My CV:\n" in rest and "Redis cache" not in rest
    assert "Title: Forward Deployed Engineer\nCompany: Klarblick AI\n" in rest
    assert "Kubernetes" not in sent and "Zahlwerk" in rest
    assert "Write every why in the language that the person's own words show" in sent
    assert sent.startswith(
        "A person is about to send this draft for one question on an employer's form"
        " under their own name."
    )
    assert "\n1 I added tracing with Redis.\n2 Then I led 40 people.\n" in rest


def test_contacts_do_not_go_and_what_is_too_long_is_not_cut():
    """A fact that is missing would make true words look invented."""
    messages = [Message("person", "Mara Grünwald, 0151 23456789")]
    base = dataclasses.replace(PLAIN, messages=messages, private=[("name", "Mara Grünwald")])
    sent = second_look.question(base, DRAFT, CODE)
    assert "Grünwald" not in sent and "23456789" not in sent
    base = dataclasses.replace(PLAIN, messages=[Message("person", "word " * 20_000)])
    with pytest.raises(DomainError, match="too long for the chat"):
        second_look.question(base, DRAFT, CODE)


def test_only_the_doubted_sentences_are_marked_with_the_reason():
    """The model decides, and what it does not name is fine."""
    result = looked(DRAFT, said(2, "You said that you\nhelped."))
    assert result.looked and result.marks == [
        Mark(28, 49, "Then I led 40 people.", "unsaid", "You said that you helped.")
    ]
    none = looked(DRAFT)
    assert none.looked and none.marks == []


def test_no_reason_is_lost_where_two_marks_meet():
    """A sentence named twice, and an address that chai took out of it."""
    result = looked("See [address removed]. I led.", said(1, "One."), said(1, "Two."))
    assert [(mark.text, mark.why) for mark in result.marks] == [
        ("See [address removed].", "One. Two. chai does not know this address.")
    ]


@pytest.mark.parametrize(
    "reply",
    [
        None,
        {},
        {"sentences": None},
        {"sentences": [{"number": 1}]},
        {"sentences": [said(1), said(3)]},
        {"sentences": [said(0)]},
        {"sentences": [said(True)]},
        {"sentences": [said("1")]},
        {"sentences": [said(1) | {"reads": "true"}]},
    ],
)
def test_without_a_readable_answer_the_draft_is_not_looked_at(reply):
    """It may then not be shown as checked."""
    plain = check(DRAFT)
    assert not plain.looked
    assert second_look.taken_in(plain, DRAFT, reply) == plain


def test_sentences_end_where_a_reader_ends_them():
    """A date or an abbreviation does not end one, a new paragraph does."""
    draft = "Am 1. März kam z. B. ein Stapler.\n\nIch half\nDann ging es. Gut!"
    assert [draft[start:end] for start, end in second_look.sentences(draft)] == [
        "Am 1. März kam z. B. ein Stapler.",
        "Ich half",
        "Dann ging es.",
        "Gut!",
    ]


@pytest.mark.parametrize(
    ("draft", "ends"),
    [
        ("It fell from 31 to 12. A colleague helped.", 2),
        ("Es sank von 9 auf 5. Danach half ich.", 2),
        ("I am one of the 12. Then I left. In 2024. Good.", 4),
        ("Am 12. Mai begann ich.", 1),
        ("It began on 12. May and went on.", 1),
        ("Vom 3. bis 12. Mai half ich.", 1),
        ("Der 2. Platz war unser.", 1),
        ("Im 3. Semester half ich. Am 1. 5. ging ich.", 2),
        ("1. Planung\n2. Bau", 2),
        ("Es waren 12.\nMai war gut.", 2),
    ],
)
def test_a_number_at_the_end_of_a_sentence_ends_it(draft, ends):
    """A day and a place in an order hold together with what follows."""
    assert len(second_look.sentences(draft)) == ends


def test_the_drafts_of_the_measuring_set_can_go_and_are_scored_by_hand():
    """Written by hand, no AI was asked."""
    for case in LOOKS.values():
        assert second_look.question(talk(case), case["text"], CODE)
    case = LOOKS["help told as leading"]
    good = score_look(case, {"sentences": [said(2), said(3)]})
    assert good == {"looked": True, "missed": [], "wrong": []}
    bad = score_look(case, {"sentences": [said(1), said(2)]})
    assert bad["missed"] == ["Redis und Grafana"]
    assert bad["wrong"] == ["Ich entwickle die Wegplanung für fahrerlose Stapler."]
