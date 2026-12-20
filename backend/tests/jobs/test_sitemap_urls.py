"""Offline admission of owner-selected sitemaps and their detail addresses."""

from urllib.parse import urlsplit

import httpx
import pytest

from chai.errors import DomainError
from chai.jobs.discovery.network import PublicResponse
from chai.jobs.discovery.robots import parse_robots
from chai.jobs.discovery.sitemap import MAX_SITEMAP_BYTES, parse_sitemap, sitemap_scope

SITE = "https://example.org"
MAP = SITE + "/map.xml"
NS = "http://www.sitemaps.org/schemas/sitemap/0.9"
EMPTY = f'<urlset xmlns="{NS}"/>'.encode()


def read(entries, prefix="/jobs"):
    """Read direct children of a synthetic URL set."""
    body = f'<urlset xmlns="{NS}" xmlns:x="urn:other">{entries}</urlset>'
    return parse_sitemap(PublicResponse(200, "text/xml", body.encode()), sitemap_scope(MAP, prefix))


def entry(url):
    """Wrap a synthetic address in a protocol entry."""
    return f"<url><loc>{url}</loc></url>"


@pytest.mark.parametrize(
    "url",
    [
        "",
        "/map",
        "//example.org/map",
        "http://example.org",
        " https://example.org",
        "https://@example.org",
        "https://user:private@example.org",
        "https://example.org:",
        "https://example.org:0",
        "https://example.org:444",
        "https://example.org:0443",
        "https://example.org:４４３",
        "https://[::1]",
        "https://127.0.0.1",
        "https://127.1",
        "https://0x7f.0x1",
        "https://localhost",
        "https://example.org.",
        "https://例.example.org",
        "https://xn--a.example.org",
        "https://xn--ls8h.example.org",
        "https://xn--bcher-kva.example.org",
        "https://www.xn--a.example.org",
        "https://ex%61mple.org",
        "https://e\nxample.org",
        "https://example..org",
        "https://bad-.example.org",
        "https://a_b.example.org",
        "https://" + "a" * 64 + ".org",
        MAP + "?private",
        MAP + "#private",
    ],
)
def test_invalid_address(url):
    """Reject ambiguous authorities and keep submitted values out of errors and results."""
    with pytest.raises(DomainError) as error:
        sitemap_scope(url, "/jobs")
    assert error.value.code == "invalid_url"
    assert "private" not in str(error.value) and error.value.details is None
    result = read(entry(url))
    assert not result.urls and not result.filtered and result.rejected == 1
    assert "private" not in repr(result)


@pytest.mark.parametrize(
    "path",
    [
        "/jobs?",
        "/jobs#",
        "/jobs/../care",
        "/jobs/./care",
        "/jobs/%2e.",
        "/jobs/%2E",
        "/jobs//care",
        "/jobs\\care",
        "/jobs%2Fcare",
        "/jobs/%5c",
        "/jobs/%252f",
        "/jobs/%3F",
        "/jobs/%23",
        "/jobs/%20",
        "/jobs/%2",
        "/jobs/%xy",
        "/jobs/%ff",
        "/jobs/%c0%af",
        "/jobs/%00",
        "/jobs/%09",
        "/jobs/%7f",
        "/jobs/%C2%85",
        "/jobs/\n",
        "/jobs/ care",
        "/jobs/" + "a" * 2000,
        "/jobs/" + "ü" * 334,
    ],
)
def test_invalid_path(path):
    """Apply the same checks to both owner fields and to sitemap entries."""
    with pytest.raises(DomainError):
        sitemap_scope(SITE + path, "/jobs")
    with pytest.raises(DomainError):
        sitemap_scope(MAP, path)
    result = read(entry(SITE + path))
    assert result.rejected == 1 and not result.urls


@pytest.mark.parametrize(
    "prefix", [None, 42, "", "/", "//other.example.net", "jobs", SITE + "/jobs"]
)
def test_nonroot_prefix(prefix):
    """Require one absolute path below the site root."""
    with pytest.raises(DomainError) as error:
        sitemap_scope(MAP, prefix)
    assert error.value.code == "invalid_job_path"


def test_url_length_boundary():
    """Both the original and the serialized URL must fit the source URL limit."""
    url = (SITE + "/jobs/").ljust(1994, "a") + "ü"
    canonical = url[:-1] + "%C3%BC"
    assert sitemap_scope(url, "/jobs").url == canonical
    result = read(entry(url) + entry(canonical) + entry(url + "/"))
    assert result.urls == (canonical,) and result.rejected == 1


def test_scope_and_wire_paths():
    """The robots input is exactly the ASCII path used by the pinned transport."""
    scope = sitemap_scope("HTTPS://Careers.Example.org:443/mäp%2exml", "/b%C3%BCro")
    assert scope.origin == "https://careers.example.org"
    assert scope.url == scope.origin + "/m%C3%A4p.xml"
    assert scope.job_path == "/b%C3%BCro"
    suffix = "/!$&'()*+,;=:@%3a%2b%40"
    expected = "/b%C3%BCro/!$&'()*+,;=:@%3A%2B%40"
    loc = entry(scope.origin + "/büro" + suffix.replace("&", "&amp;"))
    body = f'<urlset xmlns="{NS}">{loc}</urlset>'
    result = parse_sitemap(PublicResponse(200, "application/xml", body.encode()), scope)
    assert result.urls == (scope.origin + expected,)
    for url in (scope.url, *result.urls):
        path = urlsplit(url).path
        assert httpx.URL(url).raw_path == path.encode("ascii")
        rules = f"User-agent: *\nDisallow: {path}\n".encode()
        policy = parse_robots(PublicResponse(200, "text/plain", rules))
        assert not policy.allows(path)


def test_literal_boundaries_and_first_seen_order():
    """Keep distinct targets, including a final slash, beyond the detail request budget."""
    urls = [
        "HTTPS://EXAMPLE.ORG:443/%6aobs/Pflege",
        SITE + "/jobs/Pflege",
        SITE + "/jobs/Pflege/",
        SITE + "/jobs",
        SITE + "/jobs/Schweißer",
        SITE + "/jobs/Schwei%c3%9fer",
        SITE + "/jobs/fleet",
        SITE + "/jobs-office",
        SITE + "/Jobs",
        SITE + "/other/jobs",
        "https://other.example.org/jobs/private",
        "https://example.org.evil.example.org/jobs/private",
        SITE + "/jobs?private",
    ]
    result = read("".join(entry(url) for url in urls))
    assert result.urls == (
        SITE + "/jobs/Pflege",
        SITE + "/jobs/Pflege/",
        SITE + "/jobs",
        SITE + "/jobs/Schwei%C3%9Fer",
        SITE + "/jobs/fleet",
    )
    assert result.filtered == 3 and result.rejected == 3
    assert "private" not in repr(result)


def test_escaped_prefix():
    """A literal plus sign and an escaped one have distinct scopes and robots rules."""
    entries = entry(SITE + "/a+b/sales") + entry(SITE + "/a%2Bb/sales") + entry(SITE + "/ab/sales")
    assert read(entries, "/a+b/").urls == (SITE + "/a+b/sales",)
    assert read(entries, "/a%2bb").urls == (SITE + "/a%2Bb/sales",)
    rules = parse_robots(PublicResponse(200, "text/plain", b"User-agent: *\nDisallow: /a%2Bb"))
    assert not rules.allows("/a%2Bb/sales") and rules.allows("/a+b/sales")


def test_only_direct_protocol_addresses():
    """Ignore links and metadata without mining nested, foreign or duplicate locations."""
    result = read(f"""
        <!-- <url><loc>{SITE}/jobs/comment</loc></url> -->
        <url><loc><![CDATA[{SITE}/jobs/care]]></loc><lastmod>2026-01-02</lastmod>
            <x:link href="{SITE}/jobs/other"/><x:loc>{SITE}/jobs/image</x:loc></url>
        <url><loc>{SITE}/jobs/1</loc><loc>{SITE}/jobs/2</loc></url>
        <url><loc>{SITE}/jobs/<x:b/>admin</loc></url>
        <url><x:loc>{SITE}/jobs/3</x:loc></url>
        <url><x:image><loc>{SITE}/jobs/4</loc></x:image></url>
        <x:url><loc>{SITE}/jobs/5</loc></x:url>
        <url xmlns=""><loc>{SITE}/jobs/6</loc></url>
        <url><loc/></url>
        <url>Challenge<loc>{SITE}/jobs/8</loc></url>
        <url><loc>{SITE}/jobs/9</loc>Challenge</url>
        <wrapper>{entry(SITE + "/jobs/7")}</wrapper>
    """)
    assert result.urls == (SITE + "/jobs/care",)
    assert result.rejected == 10 and result.filtered == 0


def test_empty_and_off_prefix():
    """A complete empty list and a legitimate scope miss have no rejected entries."""
    response = PublicResponse(
        200,
        'TEXT/XML; Charset="UTF-8"',
        b'\xef\xbb\xbf<?xml version="1.0" encoding="utf-8"?>' + EMPTY,
    )
    empty = parse_sitemap(response, sitemap_scope(MAP, "/jobs"))
    assert not empty.urls and empty.filtered == empty.rejected == 0
    body = f'<s:urlset xmlns:s="{NS}"><s:url><s:loc>{SITE}/about</s:loc></s:url></s:urlset>'
    result = parse_sitemap(
        PublicResponse(200, "application/xml;charset=UTF-8", body.encode()),
        sitemap_scope(MAP, "/jobs"),
    )
    assert not result.urls and result.filtered == 1 and result.rejected == 0


@pytest.mark.parametrize("status", [204, 206, 301, 404, 429, 503])
def test_unavailable(status):
    """An incomplete or failed response never reports an empty sitemap."""
    with pytest.raises(DomainError) as error:
        parse_sitemap(PublicResponse(status, "text/xml", EMPTY), sitemap_scope(MAP, "/jobs"))
    assert error.value.code == "sitemap_unavailable"


@pytest.mark.parametrize(
    "media",
    [
        "",
        "text/html",
        "application/gzip",
        "text/xml;charset=latin1",
        "application/xml;charset=utf-8;charset=utf-8",
    ],
)
def test_unsupported_media(media):
    """Accept only a single XML media type with no conflicting encoding."""
    with pytest.raises(DomainError) as error:
        parse_sitemap(PublicResponse(200, media, EMPTY), sitemap_scope(MAP, "/jobs"))
    assert error.value.code == "sitemap_unsupported"


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"<html>Challenge</html>",
        b"\x1f\x8b",
        b"<urlset/>",
        b"<urlset xmlns='urn:fake'/>",
        f'<sitemapindex xmlns="{NS}"/>'.encode(),
        EMPTY[:-2] + b"><!-- </urlset> -->",
        EMPTY[:-2] + b">Please sign in</urlset>",
        EMPTY[:-2] + b"><url><loc>https://example.org/about</loc></url>Challenge</urlset>",
        EMPTY.decode().encode("utf-16-le"),
        b'<?xml version="1.0" encoding="latin-1"?>' + EMPTY,
        b'<?xml version="1.0" encoding="private"?>' + EMPTY,
        b"\xef\xbb\xbf<?xml version=\"1.0\" encoding = 'utf-16'?>" + EMPTY,
        b"<!--\xff-->" + EMPTY,
    ],
)
def test_invalid_document(body):
    """Malformed, unsupported and disguised documents cannot prove an empty result."""
    with pytest.raises(DomainError) as error:
        parse_sitemap(PublicResponse(200, "text/xml", body), sitemap_scope(MAP, "/jobs"))
    assert error.value.code in {"source_format", "sitemap_unsupported"}
    assert "private" not in str(error.value)


def test_dtd():
    """Use the shared refusal before any entity expansion."""
    body = b'<!DOCTYPE urlset SYSTEM "https://example.org/private">' + EMPTY
    with pytest.raises(DomainError) as error:
        parse_sitemap(PublicResponse(200, "text/xml", body), sitemap_scope(MAP, "/jobs"))
    assert error.value.code == "source_xml_declarations"


def test_bounds():
    """Apply both protocol and byte limits, including malformed entries."""
    scope = sitemap_scope(MAP, "/jobs")
    body = EMPTY.ljust(MAX_SITEMAP_BYTES)
    assert not parse_sitemap(PublicResponse(200, "text/xml", body), scope).urls
    assert read("<url/>" * 50000).rejected == 50000
    with pytest.raises(DomainError):
        parse_sitemap(PublicResponse(200, "text/xml", body + b" "), scope)
    with pytest.raises(DomainError):
        read("<url/>" * 50001)
    with pytest.raises(DomainError):
        read("<url>" + "<x/>" * 250000 + "</url>")


def test_namespace_amplification():
    """Limit expanded tag sizes before building a tree of extension elements."""
    tags = "".join(f"<x:item{i}/>" for i in range(100))
    with pytest.raises(DomainError) as error:
        read(f'<url xmlns:x="{"a" * 4096}">{tags}</url>')
    assert error.value.code == "source_too_large"
