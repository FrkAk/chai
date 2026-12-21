"""The local part of reading an old CV, before the owner allows a single request."""

import re
from bisect import bisect_right
from itertools import islice

from pydantic import Field

from ..career.outgoing import contacts, folded, one_line, private_words
from ..common import CV_PUNCTUATION, cv_lines
from ..errors import DomainError
from ..models import Input


class CVSource(Input):
    text: str = Field(min_length=1, max_length=100000)
    name: str | None = Field(default=None, max_length=200)


class CVShare(Input):
    name: str
    sent: str
    review: list[int]


_REVIEW = re.compile(
    r"(?i)\[(?:name|email|phone|link|removed)\]|\d|@|\b(?:herr|frau|mr|mrs|ms|born|geb(?:oren)?|"
    r"birth|address|anschrift|street|road|avenue|lane|platz)\b|(?:straße|strasse|str\.|weg)\b"
)


_TITLE = re.compile(r"(?i)^(?:(?:prof|dr(?:\.-ing)?|med|dipl\.-ing|mr|mrs|ms)\.? )+")
_ROLE = re.compile(
    r"(?i)\b(?:senior|junior|engineer|developer|manager|assistant|nurse|technician|"
    r"pflegefach\w*|pflegeheim|krankenschwester|werdegang|entwickler\w*|software|"
    r"curriculum|personal|experience|education|"
    r"herr|frau|birth|born|persönliche|kontakt|contact|bewerbung|skills|gmbh|ltd|street|straße|seite|page)\b"
)


def _heading(lines):
    """Prefer a short heading supported by the local part of an email address."""
    top = list(islice(filter(None, lines.values()), 8))
    block = "\n".join(top)
    mail = next((block[a:b] for a, b, k in contacts(block, []) if k == "email"), "")
    local = re.split(r"(?i)@|[\[( ]at[\]) ]", mail, maxsplit=1)[0]
    evidence = set(re.findall(r"[^\W\d_]+", folded(local)[0]))
    candidates = []
    previous = ""
    for line in top:
        head = re.sub(
            r"(?i)^(?:name|lebenslauf|curriculum vitae|cv|résumé|resume)\b[: -]*",
            "",
            line.lstrip("# *")[:300],
        )
        head = _TITLE.sub("", head)
        if re.search(r"(?i)\b(?:at|bei|dot|punkt)\b", head) and "@" not in head:
            continue
        head = re.split(r"\s[-/]\s|[^\w\s.,'-]| (?=\S+@)", head, maxsplit=1)[0].strip(" ,")
        first, comma, rest = head.partition(",")
        if comma and (" " in first or _ROLE.search(rest)):
            head = first
        if previous and head.isupper() and head.isalpha() and not _ROLE.search(previous):
            head = previous + " " + head
        previous = head if head.isupper() and head.isalpha() else ""
        words = head.replace(",", " ").split()
        if (
            len(head) > 200
            or _ROLE.search(head)
            or not all(re.fullmatch(r"[^\W\d_]+(?:[.'-][^\W\d_]+)*\.?", w) for w in words)
        ):
            continue
        if 2 <= len(words) <= 5 or (len(words) > 5 and all(len(w) == 1 for w in words)):
            keys = [folded(word)[0] for word in words]
            hits = sum(key in evidence for key in keys)
            hits += keys[0][:1] + keys[-1] in evidence
            candidates.append((hits, head))
    return max(candidates, key=lambda pair: pair[0], default=(0, ""))[1]


def prepare(ws, body):
    """Return the exact lines to number, and the fields found here for local review."""
    with ws.db.connect() as conn:
        private = private_words(conn)
    lines = cv_lines(body.text)
    text = "\n".join(lines.values())
    profile_name = next((value for key, value in private if key == "name"), "")
    if body.name is not None:
        name = one_line(body.name)
    else:
        name = profile_name or _heading(lines)
    if name and ("name", name) not in private:
        private.append(("name", name))

    breaks = [i for i, char in enumerate(text) if char == "\n"]
    values, cited, parts = {}, set(), []
    end = 0
    for start, stop, kind in contacts(text, private):
        raw = text[start:stop]
        parts.append(text[end:start])
        mark = {"handle": "link", "address": "removed"}.get(kind, kind)
        continuation = "\n[removed]" if kind == "address" else "\n"
        parts.append(f"[{mark}]" + continuation * raw.count("\n"))
        end = stop
        if kind in ("handle", "address"):
            continue
        value = one_line(raw)
        if kind == "name":
            plain = name.translate(CV_PUNCTUATION)
            if value.replace(" ", "").casefold() != plain.replace(" ", "").casefold():
                continue
            value = name
        elif kind == "phone":
            if value.startswith("(") and ")" not in value:
                value = value[1:]
            elif (
                value.startswith("+")
                and ")" in value
                and "(" not in value
                and start
                and text[start - 1] == "("
            ):
                value = "(" + value
        elif kind == "email":
            value = re.sub(r"(?i) ?(?:[(\[]at[)\]]| at ) ?", "@", value)
            value = re.sub(r"(?i)(?:[(\[](?:dot|punkt)[)\]]| (?:dot|punkt) )", ".", value).replace(
                " ", ""
            )
        elif kind == "link":
            value = value.rstrip(".,;)").replace(" ", "")
            url = value if "://" in value else "https://" + value
            links = values.setdefault("links", [])
            if len(links) >= 50 or any(link["url"] == url for link in links):
                continue
            links.append({"label": value, "url": url})
        if kind != "link":
            if kind in values or len(value) > {"name": 200, "email": 300, "phone": 100}[kind]:
                continue
            values[kind] = value
        cited.update(range(bisect_right(breaks, start) + 1, bisect_right(breaks, stop - 1) + 2))
    parts.append(text[end:])
    sent = "".join(parts)
    # A title can win the guess, and a partial match can leave a name in a footer.
    show_all = not profile_name or "name" not in values
    review = [
        i
        for i, line in enumerate(sent.split("\n"), 1)
        if line and (show_all or _REVIEW.search(line))
    ]
    return CVShare(name=name, sent=sent, review=review), values, cited


def approved(ws, body):
    """A person can withhold additional lines, never restore one after the preview."""
    share, values, cited = prepare(ws, body)
    allowed, shown = body.sent.split("\n"), share.sent.split("\n")
    if not share.name and body.name != "":
        raise DomainError(409, "cv_changed", "Check the name first. Nothing was sent.")
    if len(allowed) != len(shown) or any(
        line not in (original, "[removed]") for line, original in zip(allowed, shown)
    ):
        raise DomainError(409, "cv_changed", "Check the text again. Nothing was sent.")
    return values, cited
