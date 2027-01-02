"""The lines of a CV before the printer wraps them across pages."""

import json
import re
import unicodedata
from html import escape

from .proposal import compile_payload, entry_order, stored
from .snapshot import Facts

# Keep copied text consistent with the punctuation on saved PDFs.
ASCII_PRINT = str.maketrans(
    {
        "\u2011": "-",
        "\u2014": "-",
        "\u2013": "-",
        **dict.fromkeys("\u201c\u201d\u201e\u201f", '"'),
        **dict.fromkeys("\u2018\u2019\u201a\u201b", "'"),
        "\u2026": "...",
        **dict.fromkeys("\u00ad\u061c\u200b\u200c\u200d\u200e\u200f\u2060\ufeff", ""),
        "\u00a0": " ",
        "\u2192": " to ",
        "\u2190": " from ",
        "\u2191": " ",
        "\u2193": " ",
        "\u2022": " | ",
        "\u20ac": "EUR ",
        "\u00a3": "GBP ",
    }
)


def copy_from(snapshot: str | None, proposal: str | None) -> str | None:
    """Rebuild only what was printed from this revision's frozen facts."""
    if not snapshot or not proposal:
        return None
    try:
        record = json.loads(snapshot)
        facts = Facts.model_validate(record["facts"])
        choice = stored(proposal)
        order = choice.entry_order
        if order is None:
            order = entry_order(facts, choice.page)
        return plain_text(compile_payload(facts, choice.page, order))
    except ValueError, KeyError, IndexError, TypeError:
        # A partial snapshot must not prevent opening the stored PDF.
        return None


def punctuation(value: str) -> str:
    """Normalize separators, keeping the middle dot inside l·l."""
    return re.sub(r"(?<![lL])·|·(?![lL])", " | ", value.translate(ASCII_PRINT))


def printed(value: str, *, html: bool = False) -> str:
    """Render emphasis for print or plain text, keeping literal underscores in addresses."""
    # The documents package imports copy_from while loading revisions.
    from .documents.text import plain_letters

    # Strong tags create word boundaries before the printer looks for italics.
    text = unicodedata.normalize("NFC", plain_letters(punctuation(value)))
    if html:
        text = escape(text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>" if html else r"\000\1\000", text)

    def italic(match: re.Match) -> str:
        """Keep underscores in an address unless they enclose the address itself."""
        inner = match[1]
        if "@" not in inner and (
            re.search(r"@\S*$", text[: match.start()]) or re.match(r"\S*@", text[match.start() :])
        ):
            return match[0]
        return f"<i>{inner}</i>" if html else inner

    text = re.sub(r"(?<![\w/\\])_([^_\s](?:[^_\n]*[^_\s])?)_(?![\w/\\])", italic, text)
    return " ".join(text.replace("\0", "").split())


def skill_line(group: dict, *, html: bool = False) -> str:
    """Keep emphasis inside each skill and its category."""
    items = group["items"]
    if isinstance(items, str):
        items = [items]
    prefix = printed(group["category"], html=html) + ": " if group.get("category") else ""
    return prefix + ", ".join(printed(item, html=html) for item in items)


def plain_text(payload: dict) -> str:
    """Follow the section order and entry lines in the printed CV."""

    def entry(fields):
        """The printer handles each span before the template separates them with commas."""
        return ", ".join(printed(field) for field in fields if field)

    person = payload["candidate"]
    links = [person[key]["display"] for key in ("linkedin", "github", "portfolio") if key in person]
    contact = [person.get("phone"), person.get("email"), *links, person.get("location")]
    header = [printed(person["name"]), printed(person["title"]), entry(contact)]
    sections = ["\n".join(filter(None, header))]

    def section(key, lines):
        """Keep a heading only with its lines."""
        if lines:
            heading = (
                payload.get("summary_heading") if key == "summary" else payload["sections"][key]
            )
            sections.append("\n".join(filter(None, [printed(heading) if heading else "", *lines])))

    if summary := payload.get("summary"):
        section("summary", [printed(summary)])
    phrases = list(map(printed, payload["competencies"]))
    if phrases:
        section("competencies", ["• " + line for line in phrases])
    for key in ("experience", "projects", "volunteering"):
        lines = []
        for item in payload[key]:
            if key == "projects":
                fields = (item["name"], item["badge"])
            else:
                fields = (item["role"], item["context"], item["location"], item["dates"])
            if employer := item.get("employer"):
                lines.append(entry(employer))
            lines.append(entry(fields))
            lines.extend("• " + printed(line) for line in item["bullets"])
            if item.get("projects"):
                lines.append("  " + printed(payload["sections"]["projects"]))
            for project in item.get("projects", []):
                lines.append("  " + entry((project["name"], project["badge"])))
                lines.extend("  • " + printed(line) for line in project["bullets"])
        section(key, lines)
    lines = []
    for item in payload.get("other", []):
        lines.append(entry((item["title"], item["org"], item["dates"])))
        lines.extend(map(printed, item["lines"]))
    section("other", lines)
    for key in ("education", "certifications", "interests", "awards"):
        if key == "interests":
            lines = [printed(line) for row in payload.get(key, []) for line in row.splitlines()]
        else:
            lines = [entry((item["title"], item["org"], item["year"])) for item in payload[key]]
        section(key, lines)
    section("skills", [skill_line(group) for group in payload["skills"]])
    return "\n\n".join(filter(None, sections))
