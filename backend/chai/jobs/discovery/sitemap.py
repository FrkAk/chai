"""Validate one careers sitemap and select same-origin detail addresses offline."""

import re
from dataclasses import dataclass
from urllib.parse import quote, unquote
from xml.etree.ElementTree import Element

from ...errors import DomainError
from ..collectors.company import xml
from .network import PublicResponse

MAX_SITEMAP_BYTES = 2 * 1024 * 1024
_MAX_ENTRIES = 50_000
_MAX_URL = 2000
_NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
_INVALID = "Use a complete, uncompressed UTF-8 XML sitemap with a urlset root."


@dataclass(frozen=True)
class SitemapScope:
    """Canonical HTTPS request URL, origin and literal job path prefix."""

    url: str
    origin: str
    job_path: str


@dataclass(frozen=True)
class SitemapUrls:
    """Unique eligible URLs and counts of off-prefix and invalid entries."""

    urls: tuple[str, ...]
    filtered: int
    rejected: int


def _escape(match: re.Match[str]) -> str:
    """Decode only unreserved ASCII octets and normalize the other escapes."""
    return quote(bytes.fromhex(match[0][1:]), safe="")


def _path(value: str) -> str | None:
    """Produce the ASCII path used for both robots decisions and the request."""
    if not isinstance(value, str) or len(value) > _MAX_URL or not value.startswith("/"):
        return None
    if "//" in value or re.search(r"%2[fF]", value):
        return None
    try:
        decoded = unquote(value, errors="strict")
        if not decoded.isprintable() or re.search(r"[\\%?# ]|/\.{1,2}(?:/|$)", decoded):
            return None
        # Quoting the decoded path would turn e.g. %3A into a literal colon.
        path = re.sub(r"%[0-9A-Fa-f]{2}", _escape, value)
        return quote(path, safe="/%:@!$&'()*+,;=")
    except UnicodeError:
        return None


def _address(value: str) -> tuple[str, str] | None:
    """Split a strict HTTPS address without trimming controls or empty delimiters."""
    if not isinstance(value, str) or len(value) > _MAX_URL:
        return None
    match = re.fullmatch(
        r"https://([a-z0-9.-]+\.[a-z][a-z0-9-]*)(?::443)?(/.*)?", value, re.ASCII | re.IGNORECASE
    )
    if not match:
        return None
    host = match[1].lower()
    # Python's IDNA codec accepts A-labels the transport may reject.
    if len(host) > 253 or any(
        not label or len(label) > 63 or label.startswith(("-", "xn--")) or label.endswith("-")
        for label in host.split(".")
    ):
        return None
    origin = "https://" + host
    path = _path(match[2] or "/")
    if path is None or len(origin) + len(path) > _MAX_URL:
        return None
    return origin, path


def sitemap_scope(url: str, job_path: str) -> SitemapScope:
    """Validate the owner selection before any policy check or name lookup."""
    address = _address(url)
    if not address:
        raise DomainError(
            422,
            "invalid_url",
            "Use a direct HTTPS sitemap URL with an ASCII hostname and no query or fragment.",
        )
    origin, path = address
    prefix = _path(job_path)
    if prefix is None or prefix == "/" or len(origin) + len(prefix) > _MAX_URL:
        raise DomainError(
            422, "invalid_job_path", "Enter a job path below the site root, such as /jobs."
        )
    return SitemapScope(origin + path, origin, prefix)


def _mixed_text(element: Element) -> bool:
    """Only whitespace may surround the children of urlset and url."""
    return bool((element.text or "").strip()) or any(
        (child.tail or "").strip() for child in element
    )


def _urlset(response: PublicResponse) -> Element:
    """Check response bounds and encoding before the shared XML declaration guard."""
    if response.status != 200:
        raise DomainError(502, "sitemap_unavailable", "The site did not return a complete sitemap.")
    body = response.content
    if len(body) > MAX_SITEMAP_BYTES:
        raise DomainError(422, "source_too_large", "Use a sitemap of at most 2 MiB.")
    # Allow four tags per entry plus the root. ElementTree repeats a namespace
    # URI in each distinct expanded tag or attribute name.
    if body.count(b"<") > 4 * _MAX_ENTRIES + 2 or re.search(
        rb"""\sxmlns(?::[^\s=]+)?\s*=\s*(?:"[^"]{257}|'[^']{257})""", body
    ):
        raise DomainError(422, "source_too_large", "Use a sitemap with simpler XML markup.")
    unsupported = DomainError(422, "sitemap_unsupported", _INVALID)
    if not re.fullmatch(
        r'(?:application|text)/xml(?:[ \t]*;[ \t]*charset[ \t]*=[ \t]*(?:utf-8|"utf-8"))?',
        response.content_type.strip(" \t"),
        re.ASCII | re.IGNORECASE,
    ):
        raise unsupported
    try:
        text = body.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise unsupported from None
    # Expat also recognizes BOM-less UTF-16 and consults the declared codec.
    if "\x00" in text:
        raise unsupported
    if re.match(r"<\?xml\s", text):
        encoding = re.search(r"""encoding\s*=\s*["']([^"']*)""", text.partition("?>")[0])
        if encoding and encoding[1].lower() != "utf-8":
            raise unsupported
    root = xml(body, _INVALID)
    if root.tag != _NS + "urlset" or _mixed_text(root):
        raise unsupported
    if len(root) > _MAX_ENTRIES:
        raise DomainError(422, "source_too_large", "Use a sitemap with at most 50,000 entries.")
    return root


def parse_sitemap(response: PublicResponse, scope: SitemapScope) -> SitemapUrls:
    """Keep first-seen eligible addresses without following any links or extensions."""
    urls: dict[str, None] = {}
    filtered = rejected = 0
    prefix = scope.job_path.removesuffix("/") + "/"
    for entry in _urlset(response):
        locations = entry.findall(_NS + "loc")
        if (
            entry.tag != _NS + "url"
            or _mixed_text(entry)
            or len(locations) != 1
            or len(locations[0])
        ):
            rejected += 1
            continue
        address = _address(locations[0].text or "")
        if not address or address[0] != scope.origin:
            rejected += 1
            continue
        origin, path = address
        if path != scope.job_path and not path.startswith(prefix):
            filtered += 1
            continue
        urls[origin + path] = None
    return SitemapUrls(tuple(urls), filtered, rejected)
