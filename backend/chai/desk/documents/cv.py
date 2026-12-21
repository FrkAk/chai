"""Local, disposable text for the owner's CV import."""

from pydantic import BaseModel, Field

from ...errors import DomainError
from .docx import read_docx
from .pdf import read_pdf

MAX_TEXT = 100_000


class CVText(BaseModel):
    """Plain text to review before import."""

    text: str = Field(max_length=MAX_TEXT)
    cut: bool
    empty_pages: list[int] = Field(description="PDF pages without readable text, starting at 1.")


def cv_text(data: bytes) -> CVText:
    """Identify a file by its bytes and keep diagnostic details out of errors."""
    if data.startswith(b"PK\x03\x04"):
        text = read_docx(data)
        return CVText(text=text[:MAX_TEXT], cut=len(text) > MAX_TEXT, empty_pages=[])
    if data.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        if "EncryptedPackage".encode("utf-16-le") in data:
            raise DomainError(422, "cv_protected", "Remove the password from the CV first.")
        raise DomainError(422, "legacy_doc", "Save older .doc files as .docx or PDF first.")
    if 0 <= data.find(b"%PDF-") < 1024:
        reading = read_pdf(data, for_import=True)
        if reading.protected:
            raise DomainError(422, "cv_protected", "Remove the password from the CV first.")
        if reading.text is None:
            raise DomainError(422, "cv_damaged", "Check the PDF or save a fresh copy.")
        return CVText(
            text=reading.text[:MAX_TEXT],
            cut=reading.cut or len(reading.text) > MAX_TEXT,
            empty_pages=list(reading.empty_pages),
        )
    raise DomainError(422, "cv_format", "Choose a PDF or Word .docx file.")
