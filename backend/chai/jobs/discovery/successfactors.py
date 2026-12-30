"""SuccessFactors company RSS feeds with Google Base fields and full job texts."""

import re
import tempfile
from contextlib import nullcontext
from html import unescape
from io import StringIO
from urllib.parse import unquote, urlsplit
from xml.parsers import expat

from ...addresses import is_web_address
from ...common import clean_line, posting_complete
from ...errors import DomainError
from ..collectors.company import places, xml_parser
from ..posting import circle_match, count_places, matches_filters
from .network import MAX_LISTING_BYTES, check_listing_size
from .robots import download_listing

_GOOGLE = "http://base.google.com/ns/1.0}"
_FIELDS = {
    "title",
    "description",
    "link",
    _GOOGLE + "id",
    _GOOGLE + "location",
    _GOOGLE + "employer",
}
_CHANNEL = {
    "title",
    "description",
    "language",
    "ttl",
    "link",
    "pubDate",
    "lastBuildDate",
    "generator",
    "copyright",
}
_IGNORED = {"guid", _GOOGLE + "job_function", _GOOGLE + "expiration_date"}
_INCOMPLETE = "The site sent an incomplete list of jobs."
_INVALID = "Chai could not read this company's full list of jobs."


def _job_link(url, host):
    """Keep only an ad on this board, including ads under a brand's own path."""
    if len(url) > 4000 or not is_web_address(url):
        return False
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.netloc.lower() != host or parsed.query or parsed.fragment:
        return False
    try:
        path = unquote(parsed.path, errors="strict")
    except UnicodeError:
        return False
    return bool(
        not re.search(r"%2f", parsed.path, re.IGNORECASE)
        and re.fullmatch(
            r"/(?!(?i:apply|applybutton|preapply|talentcommunity|login)/)"
            r"(?:[a-zA-Z0-9_-]+/)?job/(?!\.{1,2}/)[^/\\%?#\x00-\x1f]+/[0-9]+(?:-[a-z]{2}_[A-Z]{2})?/?",
            path,
        )
    )


class _Feed:
    """Group translations by ID before choosing a title, place or text."""

    def __init__(self, host, spool):
        """Only the last preview stays in memory. A check uses a temporary file."""
        self.host, self.spool = host, spool
        self.ids = set()
        self.locations, self.versions = {}, {}
        self.description_bytes = 0
        self.skipped = self.entries = self.unidentified = 0
        self.path = []
        self.channel = False
        self.headers = set()
        self.total = None
        self.google = False
        self.parser = xml_parser("}")
        self.parser.buffer_text = True
        self.parser.StartNamespaceDeclHandler = self.namespace
        self.parser.StartElementHandler = self.start
        self.parser.EndElementHandler = self.end
        self.parser.CharacterDataHandler = self.characters

    def namespace(self, prefix, uri):
        """An ordinary RSS feed cannot prove this board has no jobs."""
        if not self.path and uri and uri + "}" == _GOOGLE:
            self.google = True

    def start(self, tag, attributes):
        """Accept RSS 2.0 and one channel, with each item at its expected depth."""
        self.path.append(tag)
        depth = len(self.path)
        if depth == 1 and (tag != "rss" or attributes.get("version") != "2.0"):
            raise DomainError(422, "source_format", _INVALID)
        if depth == 2:
            if tag != "channel" or self.channel:
                raise DomainError(422, "source_format", _INVALID)
            self.channel = True
        if depth > 32:
            raise DomainError(422, "source_format", _INVALID)
        if depth <= 3 and tag != "item":
            for name, value in attributes.items():
                name = name.rsplit("}", 1)[-1].lower()
                if name == "next" or (name == "rel" and "next" in value.lower().split()):
                    raise DomainError(422, "source_partial", _INCOMPLETE)
                if name in ("total", "totalresults", "count"):
                    self.read_total(value)
        if depth == 3:
            if tag == "item":
                self.entries += 1
                self.item = {}
                self.bad = self.bad_id = False
            elif tag in _CHANNEL or tag.rsplit("}", 1)[-1] in ("total", "totalResults"):
                self.value = StringIO()
            else:
                # A continuation or an unfamiliar row cannot prove any job gone.
                raise DomainError(422, "source_partial", _INCOMPLETE)
        if depth >= 4:
            if self.path[2] != "item":
                raise DomainError(422, "source_partial", _INCOMPLETE)
            if depth == 4 and tag in _FIELDS:
                self.value = StringIO()
            elif depth > 4 or tag not in _IGNORED:
                self.bad = True
                if self.path[3] == _GOOGLE + "id":
                    self.bad_id = True

    def characters(self, data):
        """Bound each field even when a value spans many transfer chunks."""
        if len(self.path) <= 2 and data.strip():
            raise DomainError(422, "source_partial", _INCOMPLETE)
        if len(self.path) == 3 and self.path[2] != "item":
            if self.value.tell() + len(data) > 4000:
                raise DomainError(422, "source_format", _INVALID)
            self.value.write(data)
        if len(self.path) == 4 and self.path[3] in _FIELDS:
            maximum = 1_000_000 if self.path[3] == "description" else 4000
            if self.value.tell() + len(data) > maximum:
                self.bad = True
                if self.path[3] == _GOOGLE + "id":
                    self.bad_id = True
            elif not self.bad or self.path[3] == _GOOGLE + "id":
                self.value.write(data)

    def read_total(self, value):
        """Only one unambiguous count can describe the complete answer."""
        if self.total is not None or not re.fullmatch(r"[0-9]{1,9}", value):
            raise DomainError(422, "source_partial", _INCOMPLETE)
        self.total = int(value)

    def end(self, tag):
        """Only direct children of the channel end a job or give a total."""
        self.path.pop()
        if len(self.path) == 2:
            if tag == "item":
                self.finish_item()
                self.item = self.value = None
            elif tag not in _CHANNEL:
                self.read_total(self.value.getvalue().strip())
            elif self.value.getvalue().strip():
                self.headers.add(tag)
        if len(self.path) == 3 and tag in _FIELDS:
            value = self.value.getvalue().strip()
            if tag == _GOOGLE + "location":
                if not self.bad:
                    self.item[tag] = places(*self.item.get(tag, "").split(" · "), value)
                    if len(self.item[tag]) > 500:
                        self.bad = True
            elif tag in self.item:
                self.bad = True
                if tag == _GOOGLE + "id":
                    self.bad_id = True
            else:
                self.item[tag] = value

    def finish_item(self):
        """An unusable ad can still show that its own number is on the board."""
        key = self.item.get(_GOOGLE + "id", "")
        if self.bad_id or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,120}", key):
            self.unidentified += 1
        else:
            self.ids.add(key)
            if not self.bad and self.add(key):
                return
        self.skipped += 1

    def add(self, key):
        """Index each translation with its own address and description."""
        link = self.item.get("link", "")
        place = clean_line(unescape(self.item.get(_GOOGLE + "location", "")))
        company = clean_line(unescape(self.item.get(_GOOGLE + "employer", "")))
        title = clean_line(unescape(self.item.get("title", "")))
        for location in place.split(" · "):
            if location and title.endswith(f"({location})"):
                title = title.removesuffix(f"({location})").strip()
                break
        if (
            not title
            or not company
            or not _job_link(link, self.host)
            or not self.item.get("description")
        ):
            return False
        combined = places(*self.locations.get(key, "").split(" · "), *place.split(" · "))
        if len(combined) > 500:
            return False
        self.locations[key] = combined
        body = self.item["description"].encode()
        self.description_bytes += len(body)
        check_listing_size(self.description_bytes, MAX_LISTING_BYTES)
        if self.spool is not None:
            body = self.spool.tell(), self.spool.write(body)
        self.versions.setdefault(key, []).append((title, company, link, body))
        return True

    def choose(self, source, limit, text):
        """Choose each number once across all its places, prioritizing nearby jobs."""
        filters = source["config"].get("filters") or {}
        without_places = {**filters, "locations": [], "circles": []}
        selected, summaries = {}, []
        skipped, listed, read = self.skipped, 0, len(self.versions)
        keys = list(self.versions)
        if circles := filters.get("circles"):
            keys.sort(
                key=lambda key: circle_match({"location": self.locations[key]}, circles) != "near"
            )
        for key in keys:
            versions = self.versions[key]
            before = skipped
            for title, company, link, body in versions:
                row = {
                    "id": key,
                    "title": title,
                    "company": company,
                    "location": self.locations[key],
                }
                if not matches_filters(row, without_places):
                    continue
                if matches_filters(row, filters):
                    if len(selected) < limit:
                        posting = self.description(body, text)
                        if not posting:
                            skipped += 1
                            continue
                        selected[key] = {**row, "url": link, "posting": posting}
                    listed += 1
                if self.spool is None:
                    summaries.append(row)
                break
            if skipped - before == len(versions):
                read -= 1
        if not read and not source.get("known"):
            raise DomainError(422, "source_format", _INVALID)
        source["listed"] = listed
        if skipped:
            source["skipped_ads"] = skipped
        if self.spool is None:
            source["read"] = read
            source["on_list"] = len(self.ids) + self.unidentified
            source["whole_list"] = not skipped
            source["place_counts"] = count_places(
                summaries, filters, source.get("previous_filters")
            )
        return selected

    def description(self, body, text):
        """Read only a selected translation and leave room for another if it is unusable."""
        if self.spool is not None:
            offset, length = body
            self.spool.seek(offset)
            body = self.spool.read(length)
        try:
            posting = text(body.decode())
        except ValueError, AssertionError:
            return ""
        return posting if len(posting) <= 200_000 and posting_complete(posting, {}, {}) else ""

    def parse(self, chunk):
        """Finish only at the end of the response, even after the last complete item."""
        try:
            self.parser.Parse(chunk, not chunk)
        except expat.ExpatError, LookupError, ValueError:
            raise DomainError(422, "source_format", _INVALID) from None


def read_feed(source, limit, text, cache):
    """Parse once, then read the chosen descriptions without contacting the site again."""
    board = source["config"]["board"]
    if cache is not None and board in cache:
        feed = cache[board]
        return feed, feed.choose(source, limit, text)
    try:
        with nullcontext() if cache is not None else tempfile.TemporaryFile() as spool:
            feed = _Feed(board.removesuffix("/"), spool)
            try:
                download_listing(source, MAX_LISTING_BYTES, feed.parse)
                feed.parse(b"")
            finally:
                del feed.parser
            if feed.total is not None and feed.total != feed.entries:
                raise DomainError(422, "source_partial", _INCOMPLETE)
            if not feed.channel or not feed.google:
                raise DomainError(422, "source_format", _INVALID)
            if not feed.entries and not {"title", "description", "language", "ttl"} <= feed.headers:
                raise DomainError(422, "source_format", _INVALID)
            selected = feed.choose(source, limit, text)
            if cache is not None:
                cache[board] = feed
            return feed, selected
    except OSError:
        raise DomainError(
            503,
            "source_storage",
            "Chai could not hold this job list. Check the free space on your computer.",
        ) from None
