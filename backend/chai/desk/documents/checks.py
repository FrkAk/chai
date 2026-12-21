"""File and contact checks on the finished PDF of a CV or letter."""

from __future__ import annotations

import re
import unicodedata

from .pdf import Reading

MAX_BYTES = 2_500_000


def check(reading: Reading, size: int, kind: str, profile: dict):
    """Check contacts only when the whole PDF was read."""
    found = list(_file_findings(reading, size))
    if reading.text and not reading.cut:
        found.extend(_contact_findings(reading.text, profile, kind))
    return found


def _finding(code, message):
    """Keep the response shape for clients that read the optional PDF excerpt."""
    return {"code": code, "message": message, "line": None}


def _not_found(code, what, value):
    """A fact the text seems to lack: a reader may join or order the words in another way."""
    return _finding(code, f"Could not find {what} in the text. Check that it is there: {value}")


def _file_findings(reading, size):
    """What a machine cannot read in the file, whoever wrote it."""
    if reading.text is None:
        yield _finding("unreadable", "This file could not be read. It may be damaged or locked.")
    elif reading.cut:
        yield _finding("text_cut", "Only the first part of this file was checked.")
    elif not reading.text:
        yield _finding("no_text", "No text was found in this file. It may be a picture.")
    if size > MAX_BYTES:
        yield _finding("large_file", f"Some employers refuse large files: {size / 1e6:.1f} MB")


def _contact_findings(text, profile, kind):
    """The Profile's email and, in a CV, its phone, when they are not found."""
    email = _plain(profile["email"]).strip().casefold()
    # A hyphen at a line end belongs to the address or to the break.
    readings = (_plain(re.sub(r"\s", "", text)), re.sub(r"\s", "", _plain(text)))
    if email and not any(email in each.casefold() for each in readings):
        yield _not_found("email_missing", "your email address", profile["email"])
    phone = _phone(profile["phone"])
    if kind == "cv" and phone and not phone.search(text):
        yield _not_found("phone_missing", "your phone number", profile["phone"])


def _phone(number):
    """A pattern for ``number`` as a whole, however it is grouped, with +49, 0049 and 0 alike;
    None without a number."""
    digits = re.sub(r"^00", "+", re.sub(r"[^\d+]", "", number))
    gap = r"[^\w+]{0,3}"
    german = re.sub(r"^(?:\+49|0)0*", "", digits)
    start = r"(?:\+|00)?" if german == digits else rf"(?:(?:\+|00){gap}49|0){gap}(?:0{gap})*"
    rest = gap.join(german.lstrip("+"))
    return re.compile(rf"(?<![\d+]){start}{rest}(?![-/]?\d)") if rest else None


def _plain(text):
    """``text`` with plain dashes, quotes, spaces and numbers (1.200 as 1200, 1,9 as 1.9) and the
    words broken at a line end joined."""
    text = unicodedata.normalize("NFKC", text).replace("\u00ad", "").replace("’", "'")
    text = re.sub(r"[‐‑‒–—−]", "-", text)
    text = re.sub(r"(?<=[^\W\d_])-\n(?=[a-zäöü])(?!(?:und|oder|and|or)\b)", "", text)
    grouped = r"(?<![\d.,])\d{1,3}([.,'])\d{3}(?:\1\d{3})*(?![\d.,]?\d)"
    text = re.sub(grouped, lambda match: re.sub(r"\D", "", match.group()), text)
    return re.sub(r"(?<=\d),(?=\d)", ".", text)
