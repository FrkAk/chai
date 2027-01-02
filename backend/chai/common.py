import json
import os
import re
import unicodedata
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from .actors import current_batch
from .errors import DomainError, conflict, missing

# Characters that a reader does not see. The first group keeps one after a character it
# changes: a color selector and joiner after a symbol, a variant of an ideograph, a joiner or
# vowel shape in a script that joins, the selector in a keycap. The second group goes: all
# others of these, soft hyphens, fillers, direction marks, tags and control characters. Tabs
# and line breaks stay. The blank Braille cell shows no change, so it keeps none.
_UNSEEN = re.compile(
    "([\xa9\xae\u203c\u2049\u2122\u2139\u2190-\u27ff\u2801-\u2bff\u3030\u303d\u3297\u3299\U0001f000-\U0001faff]"
    "(?:[\ufe0e\ufe0f]\u200d?|\u200d)"
    "|[\u3400-\u9fff\uf900-\ufaff\U00020000-\U0003ffff][\U000e0100-\U000e010f]"
    "|[\u0620-\u109f\u1780-\u17b3\u17b6-\u180a\u1810-\u1cff\ua800-\uabff\ufb50-\ufdff\ufe70-\ufefc"
    "\U00010a00-\U00011fff\U0001e900-\U0001e95f][\u180b-\u180f\u200c\u200d]"
    "|[0-9#*]\ufe0f(?=\u20e3))"
    "|[\x00-\x08\x0e-\x1f\x7f-\x84\x86-\x9f\xad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180f\u200b-\u200f"
    "\u202a-\u202e\u2060-\u206f\u3164\ufe00-\ufe0f\ufeff\uffa0\ufff0-\ufffb"
    "\U00013430-\U0001343f\U0001bca0-\U0001bca3\U0001d173-\U0001d17a\U000e0000-\U000e0fff]"
)
_VARIANTS = re.compile("[\U000e0100-\U000e010f]")
# How a character is drawn, which a quote may leave out.
_DRAWN_AS = re.compile("[\ufe0e\ufe0f\U000e0100-\U000e010f]")
# The mark in front of an item of a list. A dash inside a line can be part of "1 - 2 years".
_LIST_MARK = re.compile(r"^[^\S\n]*(?:[•▪◦●‣]\s?|[-–*·]\s)+", re.MULTILINE)


def now():
    return datetime.now(UTC).isoformat(timespec="microseconds")


def new_id():
    return uuid4().hex


def frontend_dir():
    """The dashboard served by this checkout."""
    default = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    return Path(os.environ.get("CHAI_FRONTEND", default))


def examples_dir():
    """The shipped example files: ``$CHAI_EXAMPLES``, else the checkout's ``examples/``."""
    default = Path(__file__).resolve().parents[2] / "examples"
    return Path(os.environ.get("CHAI_EXAMPLES", default))


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def visible_text(text: str) -> str:
    """``text`` without the characters that a person reading it cannot see. Reading
    the result again changes nothing.

    A name needs few variants of ideographs. More than 20 in one text can spell a hidden
    message, so then all of them go."""
    text = _UNSEEN.sub(r"\1", text)
    return _VARIANTS.sub("", text) if len(_VARIANTS.findall(text)) > 20 else text


def visible_values(value):
    """``value`` with ``visible_text`` of each text in it, so that no text changes another."""
    if isinstance(value, str):
        return visible_text(value)
    if isinstance(value, dict):
        return {visible_text(key): visible_values(item) for key, item in value.items()}
    if isinstance(value, list):
        return [visible_values(item) for item in value]
    return value


def filled(template, **sections):
    """Put in the words of each section. One without any goes with its heading."""
    for name, words in sections.items():
        token = "{" + name + "}\n"
        if words is None and token in template:
            before, after = template.split(token)
            template = before.rsplit("{marker}", 1)[0] + after
    return template.format(**sections)


def clean_line(text: str) -> str:
    """``text`` as it is stored: one line without format or control characters."""
    kept = (
        c for c in visible_text(text) if c.isspace() or unicodedata.category(c) not in ("Cf", "Cc")
    )
    return " ".join("".join(kept).split())


def any_order(lines) -> list[str]:
    """``lines`` so that neither their order nor their spaces tell two lists apart."""
    return sorted(map(clean_line, lines))


CV_PUNCTUATION = str.maketrans("‘’“”„‐‑‒–—−", '\'\'"""------')


def cv_lines(text: str) -> dict[int, str]:
    """Clean prompt and answer identically, preserving blank lines and page breaks."""
    text = text.translate(CV_PUNCTUATION)
    visible = "".join(
        c for c in text if c.isspace() or unicodedata.category(c) not in {"Cf", "Cc", "Cs"}
    )
    # A final page break keeps the last blank line without combining with a trailing CR.
    lines = unicodedata.normalize("NFC", visible + "\f").splitlines()
    return {
        i: re.sub(r"^(?:[•‣▪●\uf0b7] ?|[-*] )", "", " ".join(line.split()))
        for i, line in enumerate(lines, 1)
    }


def comparable(text: str) -> str:
    """``text`` as it is compared: clean, one form per character, no case."""
    text = _DRAWN_AS.sub("", clean_line(unicodedata.normalize("NFKC", text)))
    return unicodedata.normalize("NFKC", text.casefold())


def same_words(one: str, other: str) -> bool:
    """Whether two texts of an ad differ at most in the kind of space between their words and
    in list marks at the start of a line."""
    one, other = (_LIST_MARK.sub("", text).split() for text in (one, other))
    return one == other


def posting_complete(posting, metadata, overrides):
    """Accept a source body or user correction, retaining the source's partial flag."""
    if not any(character.isalnum() for character in posting or ""):
        return False
    metadata = json.loads(metadata) if isinstance(metadata, str) else metadata
    overrides = json.loads(overrides) if isinstance(overrides, str) else overrides
    return (metadata or {}).get("description_complete") is not False or bool(
        (overrides or {}).get("posting")
    )


def posting_complete_sql(alias="j"):
    return f"posting_complete({alias}.posting,{alias}.metadata,{alias}.overrides)"


def unique_keys(pairs: list) -> dict:
    """Reject duplicate keys before a JSON decoder can discard them."""
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def decode_record(row, fields=()):
    if row is None:
        return None
    row = dict(row)
    for name in fields:
        if isinstance(row.get(name), str):
            row[name] = json.loads(row[name])
    return row


def check_version(row, expected):
    if row is None:
        missing()
    if expected is not None and row["version"] != expected:
        details = {"current_version": row["version"]}
        if "id" in row.keys():  # noqa: SIM118 - a sqlite3.Row tests values with `in`
            details["id"] = row["id"]
        conflict(details=details)


def get_row(conn, table, record_id, label):
    """The row of ``table`` with ``record_id`` as a dict; 404 ``label`` not found otherwise."""
    # Table names are fixed internally, never client-controlled.
    row = conn.execute(f"SELECT * FROM {table} WHERE id=?", (record_id,)).fetchone()
    if row is None:
        missing(label)
    return dict(row)


def check_page(limit, offset):
    if not 1 <= limit <= 200 or offset < 0:
        raise DomainError(422, "pagination", "Limit must be 1–200 and offset must be nonnegative.")


def error_body(error):
    return {
        "code": error.code,
        "message": error.message,
        "status": error.status,
        "details": error.details,
    }


def run_items(db, items, key, apply, collect=False):
    """Apply each item of a batch on its own and return the BatchResult.

    ``key(item)`` is the item's record id (None for a create, whose id comes from
    its result). A rule or validation failure fails that item only; nothing is
    rolled back across items. ``collect`` removes unused file bytes once at the end.
    """
    from pydantic import ValidationError

    from .errors import invalid

    results = []
    try:
        for item in items:
            identifier = key(item)
            try:
                with db.lock:
                    result = apply(item)
                identifier = identifier or (result or {}).get("id")
                results.append({"id": identifier, "ok": True, "result": result})
            except DomainError as error:
                results.append({"id": identifier, "ok": False, "error": error_body(error)})
            except ValidationError as error:
                failure = error_body(invalid(error))
                results.append({"id": identifier, "ok": False, "error": failure})
    finally:
        if collect and any(result["ok"] for result in results):
            db.collect_blobs()
    return batch_result(results)


def batch_result(items):
    """A batch's results (BatchResult): each ``{id, ok, result | error}`` numbered in
    request order, with the record's new version and the batch of the changes."""
    items = [
        {"index": index, **item, **_version(item.get("result"))} for index, item in enumerate(items)
    ]
    succeeded = sum(item["ok"] for item in items)
    return {
        "batch_id": current_batch() if succeeded else None,
        "items": items,
        "total": len(items),
        "succeeded": succeeded,
        "failed": len(items) - succeeded,
    }


def _version(result):
    version = result.get("version") if isinstance(result, dict) else None
    return {} if version is None else {"version": version}


__all__ = [
    "DomainError",
    "batch_result",
    "check_page",
    "check_version",
    "conflict",
    "decode_record",
    "encode",
    "get_row",
    "missing",
    "new_id",
    "now",
]


def search_fold(text):
    """Treat dotted and dotless i alike, including the combining dot left by lower."""
    return text.lower().replace("i\u0307", "i").replace("ı", "i")
