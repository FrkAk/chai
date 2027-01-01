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
    heading: str | None
    organization: str | None
    place: str | None
    start: str | None
    end: str | None
    ongoing: StrictBool | None

    def check(self, private):
        """An edit must be representable without guessing or dropping fields."""
        if not self.text.strip():
            raise ValueError
        if self.heading is not None and (
            self.kind != "skill" or not self.heading.strip() or len(self.heading) > 300
        ):
            raise ValueError
        if self.kind != "entry" and any(
            v is not None
            for v in (self.organization, self.place, self.start, self.end, self.ongoing)
        ):
            raise ValueError
        CareerDates.valid_partial_date(self.start)
        CareerDates.valid_partial_date(self.end)
        for value in (self.text, self.heading, self.organization, self.place):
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
    organization: dict | None = None
    reply: str
    question: str | None


def checked(raw, preview, private):
    """Keep local target versions beside each change. A replacement keeps its own parent."""
    answer = Reply.model_validate(raw)
    parts, used = [], set()
    headings = {
        (item.heading or "Skills").strip().casefold()
        for change in answer.changes
        for item in change.into
        if item.kind == "skill"
    }
    for words in (answer.reply, answer.question):
        if words and chat_line(words, private, links=True) != one_line(words):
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
        # Only skill lists have entry labels that cannot take facts. A rename
        # and an addition must agree in either order the person saves them.
        entries = (label for label, t in targets.items() if t.kind == "entry")
        for label, item in zip(
            entries, (i for i in change.into if i.kind == "entry"), strict=False
        ):
            if label not in preview.fact_parents and (
                "skill" in old or "skill" in new or item.text.strip().casefold() in headings
            ):
                raise ValueError
        if "fact" in new and "fact" not in old and "entry" not in new:
            if change.where not in preview.fact_parents:
                raise ValueError
            targets[change.where] = preview.targets[change.where]
        elif change.labels:
            change.where = None
        elif change.where is not None:
            raise ValueError
        refs = {key: value._asdict() for key, value in targets.items()}
        parts.append({"kind": "change", **change.model_dump(by_alias=True), "targets": refs})
    if answer.organization and any(
        answer.organization.get(k) for k in ("entries", "facts", "skills", "hide")
    ):
        from . import profile_organization

        parts.append(profile_organization.checked(answer.organization, preview, private))
    return parts


def proposals(raw, preview, private):
    """Keep independent valid changes when another one cannot be offered."""
    try:
        return checked(raw, preview, private)
    except ValueError:
        if (
            not isinstance(raw, dict)
            or not isinstance(raw.get("changes"), list)
            or not 1 <= len(raw["changes"]) <= 8
        ):
            raise
    kept = []
    for change in raw["changes"]:
        try:
            checked(raw | {"changes": [change], "organization": None}, preview, private)
        except ValueError:
            continue
        kept.append(change)
    if not kept and not raw.get("organization"):
        raise ValueError
    return [*checked(raw | {"changes": kept}, preview, private), {"kind": "omitted"}]
