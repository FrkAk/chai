"""Readable text of a PDF, for a CV or letter revision without a TeX source.

``pypdf`` is pure Python (no TeX runtime, no system library), pinned in
``uv.lock``. Extraction is best effort: a PDF it cannot read gives no text, and a
revision without text is still complete. Its layout mode is not used, so the text
reads as the PDF's text runs in order, one line per line of the page.
"""

import io
import logging
from time import monotonic
from typing import NamedTuple

from .text import plain_letters

LOG = logging.getLogger(__name__)

# Parser diagnostics can quote private file content, including on a successful read.
logging.getLogger("pypdf").setLevel(logging.CRITICAL + 1)

# A page already in progress may finish after the deadline.
MAX_SECONDS = 20
MAX_PAGES = 50
MAX_CHARACTERS = 400_000


class Reading(NamedTuple):
    """What pypdf reads of a PDF: its text, None when it cannot be opened, and whether a bound
    cut it."""

    text: str | None
    cut: bool = False
    empty_pages: tuple[int, ...] = ()
    protected: bool = False
    timed_out: bool = False
    pages: int = 0


def read_pdf(data: bytes, *, for_import: bool = False) -> Reading:
    """The text of a PDF's pages."""
    from pypdf import PdfReader
    from pypdf.errors import FileNotDecryptedError

    deadline = monotonic() + MAX_SECONDS
    try:
        source = PdfReader(io.BytesIO(data)).pages
        total = len(source)
        pages, characters = [], 0
        timed_out = False
        for index in range(min(total, MAX_PAGES)):
            if monotonic() >= deadline:
                timed_out = True
                break
            pages.append(source[index].extract_text() or "")
            characters += len(pages[-1])
            if characters > MAX_CHARACTERS:
                break
        cut = len(pages) < total
    except Exception as error:  # noqa: BLE001 - any unreadable PDF gives no text
        if not for_import:
            LOG.info("No text from a PDF (%s).", type(error).__name__)
        # PdfReader already tried opening the file without a password.
        return Reading(None, protected=for_import and isinstance(error, FileNotDecryptedError))
    lines = [line.rstrip() for page in pages for line in page.splitlines()]
    # A font may name half of a character pair (an emoji's), which neither UTF-8 nor JSON can hold.
    text = "\n".join(lines).encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")
    text = plain_letters(text).strip()
    empty = tuple(i for i, page in enumerate(pages, 1) if not page.strip())
    return Reading(
        text[:MAX_CHARACTERS],
        cut or len(text) > MAX_CHARACTERS,
        empty,
        timed_out=timed_out,
        pages=total,
    )


def pdf_text(data: bytes) -> str | None:
    """The text of a PDF's pages, or None when it cannot be read or holds no text."""
    reading = read_pdf(data)
    return None if reading.timed_out else reading.text or None
