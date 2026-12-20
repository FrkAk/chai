"""The text of an ad as a page shows it: without its hidden parts, in one plain form.

A blank line stands between headings, paragraphs and lists. "- " starts an item of a list,
and a line right under an item without it still belongs to that item."""

from __future__ import annotations

import re
from collections import Counter
from html import unescape
from html.parser import HTMLParser

from bs4.builder import HTMLTreeBuilder

# Elements without an end tag: they hold no text.
_VOID = HTMLTreeBuilder.DEFAULT_EMPTY_ELEMENT_TAGS
_BLOCKS = HTMLTreeBuilder.DEFAULT_BLOCK_ELEMENTS | {
    "center",
    "details",
    "dialog",
    "menu",
    "summary",
}
# These stand apart from the text around them, the other blocks only on lines of their own.
_APART = {
    *("p", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "hr"),
    *("article", "section", "table", "ul", "ol", "dl"),
}
# Markup with more than one of these around its text sets the lines itself.
_LINE_TAG = re.compile(
    rf"</?(?:br|caption|t[drh]|{'|'.join(sorted(_BLOCKS - {'pre'}))})\b", re.IGNORECASE
)
_LINE_END = re.compile("\r\n?|[\v\f\x1c-\x1e\x85\u2028\u2029]")
_LIST_MARK = re.compile(r"^(?:[•▪◦●‣] ?|[-–*·] )+(?=\S)", re.MULTILINE)
# Line ends in the source of a page, with the list mark somebody typed after them.
_SOURCE_LINES = re.compile(r"\n\s*(?=([•▪◦●‣]|[-–*·] )?)")
_TAG = re.compile(r"</?[a-z]", re.IGNORECASE)
# A size of zero, in any unit.
_ZERO = re.compile(r"(?:0+(?:\.0*)?|\.0+)[a-z%]*")
# How often a source escapes its markup at most.
_ESCAPES = 2
# A browser ends these at one of these start tags, even without their end tag. A "p"
# ends at any block start, also through elements open inside it.
_ENDED_BY = {
    "li": {"li"},
    "dt": {"dt", "dd"},
    "dd": {"dt", "dd"},
    "tr": {"tr"},
    "td": {"td", "th", "tr"},
    "th": {"td", "th", "tr"},
    "option": {"option", "optgroup"},
}


def _declarations(style: str) -> dict[str, str]:
    """The value each CSS property of a style attribute ends up with."""
    values, important = {}, set()
    for declaration in style.lower().split(";"):
        name, _, value = declaration.partition(":")
        name = name.strip()
        value, bang, _ = value.partition("!")
        if name not in important or bang:
            values[name] = value.strip()
        if bang:
            important.add(name)
    return values


class _HiddenSpans(HTMLParser):
    """Find the source ranges of hidden elements and of text of size zero, both only in
    elements that are properly closed."""

    def __init__(self, markup: str):
        """Index the lines of the markup, to turn parser positions into offsets."""
        super().__init__(convert_charrefs=True)
        self.markup = markup
        self.lines = [0]
        for line in markup.split("\n"):
            self.lines.append(self.lines[-1] + len(line) + 1)
        self.open = []
        self.names = Counter()
        # Where each tag name last started, where a style last made text visible, and
        # where the last tag ended.
        self.started = {}
        self.shown = self.after = -1
        self.spans = []

    def _position(self) -> int:
        """The source index of the tag being handled."""
        line, column = self.getpos()
        return self.lines[line - 1] + column

    def _end_text(self, stop: int):
        """Note the text since the last tag, if the nearest element with a size sets zero."""
        unsized = self.open[-1][3] if self.open else None
        text = self.markup[self.after : stop] if unsized is not None else ""
        if words := text.strip():
            # The spaces stay: they part the columns around them.
            start = self.after + text.index(words)
            unsized.append((start, start + len(words), ""))

    def _pop(self) -> tuple[str, int, str | None, list | None]:
        """Take the innermost open element off the stack."""
        element = self.open.pop()
        self.names[element[0]] -= 1
        return element

    def _start(self, tag, attrs) -> tuple[int, dict, dict]:
        """Note what a start tag does to the elements around it."""
        start = self._position()
        self._end_text(start)
        self.after = start + len(self.get_starttag_text())
        self.started[tag] = start
        # A browser keeps the first of duplicate attributes.
        values = dict(reversed(attrs))
        style = _declarations(values.get("style") or "")
        if style.get("visibility") not in (None, "", "hidden"):
            self.shown = start
        # A template keeps its blocks to itself.
        if tag in _BLOCKS and self.names["p"] and not self.names["template"]:
            while self._pop()[0] != "p":
                pass
        return start, values, style

    def handle_starttag(self, tag, attrs):
        """Remember an open element and why it is hidden, if it is."""
        start, values, style = self._start(tag, attrs)
        if tag in _VOID:
            return
        reason = None
        if tag in ("template", "noscript") or style.get("display") == "none":
            reason = "gone"
        elif style.get("visibility") == "hidden":
            reason = "visibility"
        elif (
            "hidden" in values
            and (values["hidden"] or "").lower() != "until-found"
            # A display value in the style overrides the attribute.
            and "display" not in style
        ):
            reason = "gone"
        elif _ZERO.fullmatch(style.get("font-size", "")):
            reason = "font-size"
        # A hidden page body is how some sites wait for their script, and a browser
        # ignores a row or cell outside a table.
        if tag in ("html", "body") or (tag in ("tr", "td", "th") and not self.names["table"]):
            reason = None
        # Text belongs to the nearest element that settles its size. What a class or id
        # sets stands in a style sheet, which is not here, so that text stays.
        if reason == "font-size":
            unsized = []
        elif (
            tag == "font"
            or values.get("class")
            or values.get("id")
            or "font" in style
            or "font-size" in style
        ):
            unsized = None
        else:
            unsized = self.open[-1][3] if self.open else None
        self.open.append((tag, start, reason, unsized))
        self.names[tag] += 1

    def handle_startendtag(self, tag, attrs):
        """A self-closed element holds no text, but a browser may end another at it."""
        self._start(tag, attrs)

    def handle_endtag(self, tag):
        """Close the nearest element of this name; those left open inside stay."""
        end = self._position()
        self._end_text(end)
        self.after = self.markup.index(">", end) + 1
        if not self.names[tag]:
            return
        name = None
        while name != tag:
            name, start, reason, unsized = self._pop()
        if (
            reason is None
            or any(self.started.get(other, -1) > start for other in _ENDED_BY.get(tag, ()))
            # A descendant can make itself visible again.
            or (reason == "visibility" and self.shown > start)
        ):
            return
        self.spans += unsized if reason == "font-size" else [(start, self.after, tag)]


def _cut_hidden(markup: str) -> str:
    """Cut hidden elements and their content; a cut block leaves a line break."""
    parser = _HiddenSpans(markup)
    parser.feed(markup)
    kept, end = [], 0
    # An outer element closes after the ones inside it, and starts before them.
    for start, stop, tag in sorted(parser.spans):
        if start >= end:
            kept += markup[end:start], "\n" if tag in _BLOCKS else ""
            end = stop
    kept.append(markup[end:])
    return "".join(kept)


def _markup(value: str) -> str:
    """The posting HTML as a browser would get it, unescaped as a whole or not at all.

    Text with a tag is markup, and what is still escaped in it are words, such as the
    name of a tag. Text without one is escaped markup if it shows tags that set lines.
    """
    unescaped = value
    if not _TAG.search(value):
        for _ in range(_ESCAPES):
            unescaped = unescape(unescaped)
            if _LINE_TAG.search(unescaped):
                return unescaped
    return value


def visible_html(value: str) -> str:
    """Cut out of posting HTML what a page hides from its readers.

    Hidden are ``template``, ``noscript``, the ``hidden`` attribute (not
    ``until-found``) and an inline ``display:none`` or ``visibility:hidden``. Of an
    element with ``font-size:0`` only the text goes that no element inside gives a size,
    by a style, a ``font`` tag, a class or an id: pages remove gaps between columns so.
    Text with ``opacity:0`` stays: pages fade in their whole ad from it. An element that
    is not properly closed stays, so broken markup never takes the following text with it.
    """
    return _cut_hidden(_markup(value))


class _Lines(HTMLParser):
    """Collect the text with "\\n" for a line break and "\\r" for the edge of a block, which
    is the same edge for a block that ends and the next one."""

    def __init__(self, flows: bool):
        """``flows`` is whether a line end in the source is only a space, as in a browser."""
        super().__init__(convert_charrefs=True)
        self.flows = flows
        self.parts = []
        self.skip = self.lists = 0
        self.in_row = self.starts_item = False

    def _boundary(self, tag, opening):
        """Note what a tag does to the lines around it."""
        if tag in ("ul", "ol") and not opening:
            self.lists = max(0, self.lists - 1)
        if tag in ("td", "th"):
            self.parts.append(" ")
        elif tag == "br" and opening:
            self.parts.append("\r" if self.lists else "\n")
        elif tag in _APART:
            self.parts.append("\r" if self.lists else "\n\n")
        elif tag in _BLOCKS or tag in ("caption", "tr"):
            self.parts.append("\r")
        if tag in ("ul", "ol") and opening:
            self.lists += 1
        if tag in ("ul", "ol", "li"):
            self.starts_item = opening and tag == "li"
        elif tag in ("tr", "table"):
            self.in_row = opening and tag == "tr"

    def handle_starttag(self, tag, attrs):
        """Read the boundary before an element."""
        if tag in ("script", "style", "noscript", "svg"):
            self.skip += 1
        self._boundary(tag, True)

    def handle_endtag(self, tag):
        """Separate an element from any plain text following it."""
        if tag in ("script", "style", "noscript", "svg") and self.skip:
            self.skip -= 1
        self._boundary(tag, False)

    def handle_data(self, data):
        """Keep the words, and of the line ends in the source those that count."""
        if self.skip:
            return
        if self.lists or self.in_row or (self.flows and not data.strip()):
            data = data.replace("\n", " ")
        elif self.flows:
            data = _SOURCE_LINES.sub(_source_break, data)
        if self.starts_item and data.strip():
            self.starts_item = False
            self.parts.append("- ")
            data = data.lstrip()
        self.parts.append(data)


def _source_break(lines: re.Match) -> str:
    """Keep an empty line and a typed list. A browser shows any other line end as a space."""
    if "\n" in lines[0][1:]:
        return "\n\n"
    return "\n" if lines[1] else " "


def _gap(space: re.Match) -> str:
    """A run of white space as a space, a line end or an empty line."""
    run = re.sub(r"[^\S\r\n\xa0]", "", space[0])
    if re.search(r"\n\n|\r\n|[\r\n]\xa0+[\r\n]", run):
        return "\n\n"
    return "\n" if "\r" in run or "\n" in run else " "


def _one_form(text: str) -> str:
    """Even out the space, write each list mark as "- " and keep the items of a list together."""
    text = _LIST_MARK.sub("- ", re.sub(r"\s+", _gap, text).strip())
    return re.sub(r"^(- .*)\n\n(?=- )", r"\1\n", text, flags=re.MULTILINE)


def plain_text(value: str) -> str:
    """The text of an ad that a site sends without markup."""
    return _one_form(_LINE_END.sub("\n", value or ""))


def html_text(value: str) -> str:
    """The text a reader of this posting HTML sees."""
    value = _LINE_END.sub("\n", value or "")
    # A site can append its own link to a wholly escaped ad. Keep the two readers separate.
    start = value.find("<")
    if start > 0 and _TAG.match(value, start):
        ad = _markup(value[:start]).strip()
        opening = re.match(r"<([a-zA-Z0-9]+)(?:\s[^<>]*)?>", ad)
        if opening and opening[1].lower() in _BLOCKS and re.search(r"</[a-zA-Z][\w:-]*\s*>$", ad):
            text, complete = _read_html(ad)
            if complete:
                footer, _ = _read_html(value[start:])
                return "\n\n".join(filter(None, (text, footer)))
    return _read_html(value)[0]


def _read_html(value: str) -> tuple[str, bool]:
    """Return the text and whether the reader ended outside a script or other skipped element."""
    markup = visible_html(value)
    # One element around the whole text says nothing about the lines in it.
    parser = _Lines(flows=len(_LINE_TAG.findall(markup)) > 2)
    parser.feed(markup)
    # Text ending in "&..." is held back until the parser is closed.
    parser.close()
    text = "".join(parser.parts)
    # These are words now, so "R&amp;D" is unescaped, and a tag in them stays a word.
    for _ in range(_ESCAPES):
        text = unescape(text)
    return _one_form(text), not parser.skip
