"""Read only Word text parts in memory, without resolving package relationships."""

import io
import zlib
from xml.parsers.expat import ExpatError, ParserCreate
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

from ...errors import DomainError

_WORD = "http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_STRICT = "http://purl.oclc.org/ooxml/wordprocessingml/main}"
_MC = "http://schemas.openxmlformats.org/markup-compatibility/2006}"
_TYPES = "http://schemas.openxmlformats.org/package/2006/content-types}"
_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml."
_ROOTS = {
    _MIME + "header+xml": "hdr",
    _MIME + "document.main+xml": "document",
    _MIME + "template.main+xml": "document",
    _MIME + "footer+xml": "ftr",
}
_RUN = {"br": "\n", "cr": "\n", "noBreakHyphen": "-", "tab": "\t", "ptab": "\t"}


def _part(data: bytes, root: str) -> str | dict[str, str]:
    """Read the content type overrides or the visible text of one Word part."""
    parser = ParserCreate(namespace_separator="}")
    namespaces = (_TYPES,) if root == "Types" else (_WORD, _STRICT)
    parts = {}
    default_document = False
    text = io.StringIO()
    stack = []
    alternatives = []
    visible = 0

    def refuse(*args):
        """Stop before parsing a DTD or expanding any entities."""
        raise ValueError

    def namespace(prefix, uri):
        """Bound the URI repeated in expanded tag and attribute names."""
        if uri and len(uri) > 256:
            raise ValueError

    def start(tag, attrs):
        """Ignore obsolete content and keep run separators distinct from tab settings."""
        nonlocal default_document
        name = tag.split("}", 1)[1] if tag.startswith(namespaces) else ""
        if (not stack and name != root) or len(stack) >= 128:
            raise ValueError
        if name == "Override" and (kind := _ROOTS.get(attrs["ContentType"])):
            parts[attrs["PartName"].removeprefix("/")] = kind
        if (
            name == "Default"
            and attrs.get("Extension") == "xml"
            and _ROOTS.get(attrs.get("ContentType")) == "document"
        ):
            default_document = True
        if tag == _MC + "AlternateContent":
            alternatives.append(visible)
        if (
            name in ("moveFrom", "del")
            or (stack and stack[-1] is None)
            or tag in (_MC + "Choice", _MC + "Fallback")
            and alternatives
            and visible > alternatives[-1]
        ):
            name = None
        elif name == "txbxContent":
            text.write("\n")
        elif stack and stack[-1] == "r" and name in _RUN:
            text.write(_RUN[name])
        stack.append(name)

    def end(tag):
        """Separate paragraphs even if a list item has no visible bullet."""
        if tag == _MC + "AlternateContent":
            alternatives.pop()
        if stack.pop() == "p":
            text.write("\n")

    def characters(value):
        """Keep run text, ignoring formatting, field instructions and deleted text."""
        nonlocal visible
        if stack and stack[-1] == "t":
            text.write(value)
            if value.strip():
                visible += 1

    parser.StartDoctypeDeclHandler = refuse
    parser.StartNamespaceDeclHandler = namespace
    parser.StartElementHandler, parser.EndElementHandler = start, end
    parser.CharacterDataHandler = characters
    parser.Parse(data, True)
    if default_document and "document" not in parts.values():
        parts["word/document.xml"] = "document"
    return parts if root == "Types" else text.getvalue().strip()


def read_docx(data: bytes) -> str:
    """Read the main story and distinct header and footer lines under one XML limit."""
    try:
        # ZipFile eagerly builds an object for every central directory entry.
        if data.count(b"PK\x01\x02") > 1024:
            raise ValueError
        with ZipFile(io.BytesIO(data)) as archive:
            remaining = 4 * 1024**2

            def read(path, root):
                """Bound actual decompression even when the declared size is wrong."""
                nonlocal remaining
                item = archive.getinfo(path)
                if item.flag_bits & 1:
                    raise DomainError(422, "cv_protected", "Remove the password from the CV first.")
                remaining -= item.file_size
                if remaining < 0 or item.compress_type not in (ZIP_STORED, ZIP_DEFLATED):
                    raise ValueError
                with archive.open(item) as source:
                    xml = source.read(item.file_size + 1)
                if len(xml) != item.file_size:
                    raise ValueError
                return _part(xml, root)

            manifest = "[Content_Types].xml"
            names = set(archive.namelist())
            parts = read(manifest, "Types") if manifest in names else {}
            if list(parts.values()).count("document") != 1:
                raise DomainError(422, "cv_format", "Choose a PDF or Word .docx file.")
            lines = []
            for root in ("hdr", "document", "ftr"):
                seen = set()
                for path, kind in parts.items():
                    if kind != root or (root != "document" and path not in names):
                        continue
                    story = read(path, root)
                    if root == "document":
                        lines.append(story)
                        continue
                    content = story.splitlines()
                    lines.extend(line for line in content if line not in seen)
                    seen.update(content)
            return "\n".join(lines).strip()
    except (
        BadZipFile,
        ValueError,
        LookupError,
        NotImplementedError,
        ExpatError,
        zlib.error,
        EOFError,
    ):
        raise DomainError(
            422, "cv_damaged", "Check the Word file or save a fresh .docx copy."
        ) from None
