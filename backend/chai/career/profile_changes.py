"""Check the shape and local references of a Profile answer before offering any changes."""

from typing import Literal

from pydantic import Field, StrictBool, StrictInt

from ..models import Input
from .employers import one_line
from .models import CareerDates
from .outgoing import chat_line


class Item(Input):
    """One new value. Entry details are null for every other kind."""

    kind: Literal["entry", "fact", "skill", "language", "wish"]
    text: str
    organization: str | None
    place: str | None
    start: str | None
    end: str | None
    ongoing: StrictBool | None

    def check(self, private):
        """An edit must be representable without guessing or dropping fields."""
        if not self.text.strip():
            raise ValueError
        if self.kind != "entry" and any(
            v is not None
            for v in (self.organization, self.place, self.start, self.end, self.ongoing)
        ):
            raise ValueError
        CareerDates.valid_partial_date(self.start)
        CareerDates.valid_partial_date(self.end)
        for value in (self.text, self.organization, self.place):
            if value and chat_line(value, private) != one_line(value):
                raise ValueError


class Quote(Input):
    """A span in one of the person's messages as it went."""

    message: StrictInt
    text: str


class Change(Input):
    """One decision and the labels it replaces."""

    quotes: list[Quote]
    labels: list[str] = Field(alias="from")
    into: list[Item]
    where: str | None


class Reply(Input):
    """The structured answer, never executed as an instruction."""

    changes: list[Change] = Field(max_length=8)
    reply: str
    question: str | None


def checked(raw, preview, private):
    """Keep local target versions beside each change. A replacement keeps its own parent."""
    answer = Reply.model_validate(raw)
    parts, used = [], set()
    for words in (answer.reply, answer.question):
        if words and chat_line(words, private) != one_line(words):
            raise ValueError
    for change in answer.changes:
        if not change.labels and not change.into:
            raise ValueError
        for quote in change.quotes:
            if not quote.text.strip() or quote.text not in preview.messages.get(quote.message, ""):
                raise ValueError
        targets = {}
        for label in change.labels:
            if label in used or label not in preview.targets:
                raise ValueError
            used.add(label)
            targets[label] = preview.targets[label]
        for item in change.into:
            item.check(private)
        old = {t.kind for t in targets.values()}
        new = [item.kind for item in change.into]
        if "entry" in old and new and "entry" not in new:
            raise ValueError
        if change.labels:
            change.where = None
        elif "fact" in new and "entry" not in new:
            parent = preview.targets.get(change.where)
            if not parent or parent.kind != "entry":
                raise ValueError
            targets[change.where] = parent
        elif change.where is not None:
            raise ValueError
        refs = {key: value._asdict() for key, value in targets.items()}
        parts.append({"kind": "change", **change.model_dump(by_alias=True), "targets": refs})
    return parts
