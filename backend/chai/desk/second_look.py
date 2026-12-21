"""A second look at an answer for a form: what does it say of the person that they never said?

The question is ``cli/look.prompt.txt``, the form of the answer ``look.schema.json``. The model
names the sentences that mislead and says why. Code only shows them in the draft. Without an answer
that can be read the draft counts as not looked at.
"""

import re
from pathlib import Path

from pydantic import StrictInt, ValidationError

from ..common import clean_line, visible_values
from ..models import Input
from .chat import MOST, Checked, Mark, Talk, as_sent, facts_of, parts, talk_language, too_long

SCHEMA = Path(__file__).with_name("look.schema.json")
QUESTION = Path(__file__).parent.parent / "cli" / "look.prompt.txt"
_NOTHING = "(nothing written)"
# Between two sentences, but not in "z. B.".
_BETWEEN = re.compile(r"(?<=[.!?])(?<!\b[^\W\d]\.)\s+|\s*\n\s*")
# "12." is a day or a place in an order at the start of a line, after an article, and before a
# month, a small letter or another such number. Else a sentence ends there ("from 31 to 12.").
_ORDINAL = re.compile(
    r"(?:^\s*|\b(?:am|im|zum|zur|vom|beim|der|die|das|den|dem|des|(?:ein|mein|unser)\w*) )\d\d?\.$",
    re.IGNORECASE | re.MULTILINE,
)
_DAY = re.compile(r"(?<![\d.,])\d\d?\.$")
_MONTHS = (
    "jan january januar feb february februar mar march mär märz apr april may mai jun june juni "
    "jul july juli aug august sep sept september oct october okt oktober nov november dec december "
    "dez dezember"
)
_GOES_ON = re.compile(rf"(?i:(?:{'|'.join(_MONTHS.split())})\b)|[a-zäöüß]|\d\d?\.")


class Look(Input):
    """A sentence that misleads, and what the person would have to take back."""

    number: StrictInt
    why: str


class Looks(Input):
    """The answer of the second look; the model of ``look.schema.json``."""

    sentences: list[Look]


def question(talk: Talk, draft: str, marker: str) -> str:
    """Ask what of a ``draft`` stands in no fact and in no message of the person.

    Of the ad only the title and the employer go along, and no earlier draft. If the rest is too
    long, nothing is left out, because what is missing would look invented.
    """
    labels = {one.id: one.label for one in talk.questions}
    messages, before = [], ""
    for number, one in enumerate(talk.messages, 1):
        if one.by == "chai":
            before = " ".join(part.text for part in parts(one.text) if part.kind == "talk")
            continue
        for who, asked in (("chai", before), ("the form", labels.get(one.question_id, ""))):
            if asked := as_sent(asked, talk.private, reply=who == "chai"):
                messages.append(f"{marker} asked by {who}, no source\n{asked}")
        words = as_sent(one.text, talk.private) or _NOTHING
        messages.append(f"{marker} message {number}, the person\n{words}")
        before = ""
    values = {
        "marker": marker,
        "place": "one question on an employer's form",
        "title": as_sent(talk.job["title"], talk.private),
        "company": as_sent(talk.job["company"], talk.private),
        "language": talk_language(talk),
        "facts": facts_of(talk),
        "messages": "\n".join(messages),
        "sentences": "\n".join(
            f"{number} {' '.join(draft[start:end].split())}"
            for number, (start, end) in enumerate(sentences(draft), 1)
        ),
    }
    text = QUESTION.read_text("utf-8").format(**visible_values(values))
    if len(text) > MOST:
        raise too_long()
    return text


def taken_in(checked: Checked, draft: str, reply) -> Checked:
    """Add the sentences that the second look doubts to the marks of ``chat.check``.

    ``looked`` stays false if the ``reply`` is missing, has another form or names a sentence that
    the ``draft`` does not have.
    """
    places = dict(enumerate(sentences(draft), 1))
    try:
        looks = Looks.model_validate(reply).sentences
    except ValidationError:
        return checked
    if any(look.number not in places for look in looks):
        return checked
    marks = [
        Mark(start, end, draft[start:end], "unsaid", clean_line(look.why))
        for look in looks
        for start, end in [places[look.number]]
    ]
    return checked._replace(marks=_joined([*checked.marks, *marks], draft), looked=True)


def sentences(draft: str) -> list[tuple[int, int]]:
    """Where each sentence of the draft begins and ends."""
    cuts = [gap.span() for gap in _BETWEEN.finditer(draft) if not _goes_on(draft, gap)]
    starts, ends = [0, *(end for _, end in cuts)], [*(start for start, _ in cuts), len(draft)]
    return [
        (start, end) for start, end in zip(starts, ends, strict=True) if draft[start:end].strip()
    ]


def _goes_on(draft: str, gap: re.Match) -> bool:
    """Whether the point before a ``gap`` only belongs to a number, as in "12. Mai"."""
    before = draft[: gap.start()]
    return (
        "\n" not in gap[0]
        and bool(_DAY.search(before))
        and bool(_ORDINAL.search(before) or _GOES_ON.match(draft, gap.end()))
    )


def _joined(marks: list[Mark], draft: str) -> list[Mark]:
    """The marks in their order. Those that overlap become one that keeps each reason."""
    joined: list[Mark] = []
    for mark in sorted(marks):
        last = joined[-1] if joined else None
        if last and mark.start < last.end:
            start, end = last.start, max(last.end, mark.end)
            why = " ".join(filter(None, (last.why, mark.why)))
            joined[-1] = Mark(start, end, draft[start:end], "unsaid", why)
        else:
            joined.append(mark)
    return joined
