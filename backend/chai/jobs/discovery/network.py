"""Public-address policy and the bounded, gated HTTP fetch used by every collection request."""

from __future__ import annotations

import ipaddress
import re
import socket
import time
import zlib
from collections.abc import Callable, Iterable
from contextvars import ContextVar
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import httpcore
import httpx

from ... import __version__
from ...addresses import clean_address, is_web_address
from ...errors import DomainError
from ..collectors.pinning import no_route
from ..collectors.policy import ProviderBudget, retry_after

PRODUCT_TOKEN = "chai"
MAX_FEED_BYTES = 8 * 1024 * 1024
# A board's listing can carry every description: 14 MB at a large Ashby board.
MAX_LISTING_BYTES = 64 * 1024 * 1024


HTTP_BUDGET: ContextVar[ProviderBudget | None] = ContextVar("collection_http_budget", default=None)

# Each validator of a kept copy: the response header it is read from, the request header
# that sends it back.
VALIDATOR_HEADERS = {
    "etag": ("ETag", "If-None-Match"),
    "last_modified": ("Last-Modified", "If-Modified-Since"),
}


def require_web_address(value: str) -> None:
    """Refuse an address that is no plain HTTP one."""
    if not is_web_address(value):
        raise DomainError(
            422,
            "invalid_url",
            "Use a public address starting with http:// or https:// without a username, password, space or backslash.",
        )


def public_url(value: str) -> str:
    """Validate a public URL, checking the current budget before resolving its host."""
    budget = HTTP_BUDGET.get()
    if budget is not None:
        budget.require_open()
    require_web_address(value)
    parsed = urlsplit(value)
    public_addresses(parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80))
    return value


# IPv6 forms that carry an IPv4 address in their last 32 bits: NAT64 translates the
# well-known prefix to that address, and IPv4-compatible addresses name it directly.
EMBEDDED_IPV4 = (ipaddress.ip_network("64:ff9b::/96"), ipaddress.ip_network("::/96"))


def is_public_address(address: str) -> bool:
    """A global address, and for IPv6 one whose embedded IPv4 address is global too."""
    ip = ipaddress.ip_address(address)
    if ip.version == 6:
        embedded = ip.ipv4_mapped or ip.sixtofour
        if embedded is None and any(ip in network for network in EMBEDDED_IPV4):
            embedded = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        if embedded is not None and not embedded.is_global:
            return False
    return ip.is_global


def _unreachable() -> DomainError:
    """The refusal of an address that this computer finds no way to."""
    return DomainError(
        422,
        "unreachable_url",
        "Chai could not find the site. Check the address and your internet connection.",
    )


def public_addresses(host: str, port: int) -> list[str]:
    """Resolve a host once; every address must be public or the request is refused."""
    try:
        rows = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as error:
        if budget := HTTP_BUDGET.get():
            budget.check_connection(error, temporary_dns=error.errno == socket.EAI_AGAIN)
        raise _unreachable() from error
    addresses = list(dict.fromkeys(str(row[4][0]) for row in rows))
    if not addresses or not all(is_public_address(item) for item in addresses):
        raise DomainError(
            422,
            "private_url",
            "Chai can only open public addresses. Use a public link to the page.",
        )
    return addresses


class PublicNetworkBackend(httpcore.SyncBackend):
    """Connect only to the public addresses checked for this connection.

    Resolving inside the connection and dialing the checked IP closes the DNS
    rebinding window between the URL check and httpx's own name resolution. TLS
    still verifies the certificate against the requested host name.
    """

    def __init__(self, budget: ProviderBudget | None = None):
        """Keep the one-hop budget for checks at DNS and dial time."""
        self.budget = budget

    def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        """Recheck the gate before resolving and before each candidate address."""
        if self.budget is not None:
            self.budget.require_active()
        failure = None
        for address in public_addresses(host, port):
            if self.budget is not None:
                self.budget.require_active()
            try:
                return super().connect_tcp(address, port, timeout, local_address, socket_options)
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as error:
                # A missing IPv6 route must not hide that the site itself refused.
                if failure is None or no_route(failure):
                    failure = error
        raise failure


class PublicTransport(httpx.HTTPTransport):
    """An httpx transport whose every connection, including redirect hops, is pinned."""

    def __init__(self, budget: ProviderBudget | None = None):
        """Use the same pinned network backend for every public connection."""
        super().__init__(trust_env=False)
        limits = httpx.Limits(max_connections=10, max_keepalive_connections=5)
        self._pool = httpcore.ConnectionPool(
            ssl_context=httpx.create_ssl_context(trust_env=False),
            max_connections=limits.max_connections,
            max_keepalive_connections=limits.max_keepalive_connections,
            keepalive_expiry=limits.keepalive_expiry,
            network_backend=PublicNetworkBackend(budget),
        )


def _client(transport: PublicTransport | None) -> httpx.Client:
    """Open one collection client with explicit redirect handling."""
    return httpx.Client(
        timeout=httpx.Timeout(20, connect=8),
        follow_redirects=False,
        trust_env=False,
        headers={"User-Agent": f"{PRODUCT_TOKEN}/{__version__} (job archive)"},
        transport=transport,
    )


def _bounded_content(chunks: Iterable[bytes], maximum: int, limit: str, cut=False) -> bytes:
    """Stop at the caller's byte limit and refuse the page, or ``cut`` it off there."""
    content = bytearray()
    for chunk in chunks:
        if len(content) + len(chunk) > maximum:
            if cut:
                content.extend(chunk[: maximum - len(content)])
                break
            raise DomainError(
                422,
                "source_too_large",
                f"This page is larger than chai’s limit of {limit}.",
                {"maximum_bytes": maximum},
            )
        content.extend(chunk)
    return bytes(content)


@dataclass(frozen=True)
class PublicResponse:
    """One bounded response, without cookies or navigation targets."""

    status: int
    content_type: str
    content: bytes


def check_listing_size(size: int, maximum: int) -> None:
    """Apply the same byte limit to the transfer, expanded XML and stored descriptions."""
    if size > maximum:
        raise DomainError(
            422,
            "source_too_large",
            "This job list is too large for chai, so add single jobs by hand.",
        )


def _stream_feed(response: httpx.Response, maximum: int, consume: Callable[[bytes], None]):
    """Bound both wire bytes and expanded chunks before passing them to a feed parser."""
    # HTTPX keys links by relation or URL, losing duplicate keys and mixed-case Rel.
    relations = re.finditer(
        r';\s*rel\s*=\s*("[^"]*"|[^;,]*)', response.headers.get("link", ""), re.IGNORECASE
    )
    if any("next" in match[1].strip("\"' ").lower().split() for match in relations):
        raise DomainError(422, "source_partial", "The site sent an incomplete list of jobs.")
    encoding = response.headers.get("content-encoding", "identity").strip().lower()
    if encoding not in ("gzip", "identity"):
        raise DomainError(422, "source_encoding", "Chai cannot read this feed's compression.")
    decoder = zlib.decompressobj(16 + zlib.MAX_WBITS) if encoding == "gzip" else None
    wire = expanded = 0
    chunks = (
        (response.content,) if response.is_stream_consumed else response.iter_raw(chunk_size=65536)
    )
    try:
        for chunk in chunks:
            wire += len(chunk)
            check_listing_size(wire, maximum)
            while chunk:
                data = decoder.decompress(chunk, 65536) if decoder else chunk
                expanded += len(data)
                check_listing_size(expanded, maximum)
                if data:
                    consume(data)
                if not decoder:
                    break
                if decoder.unused_data:
                    raise DomainError(
                        422, "source_partial", "The site sent more than one compressed job list."
                    )
                chunk = decoder.unconsumed_tail
    except zlib.error:
        raise DomainError(422, "source_encoding", "The site sent a damaged job list.") from None
    if decoder and not decoder.eof:
        raise DomainError(422, "source_partial", "The site did not send one complete job list.")


def _public_content(response: httpx.Response, maximum: int, consume=None) -> bytes:
    """Refuse redirects and partial responses before reading any response bytes."""
    if response.is_redirect:
        raise DomainError(
            502,
            "source_redirect",
            "This address leads somewhere else. Copy the final address from your browser.",
        )
    # Let the gate persist the cooldown without waiting for a throttled body.
    if response.status_code == 429 or (
        response.status_code == 503
        and retry_after(response.headers.get("retry-after"), time.time()) is not None
    ):
        return b""
    if response.status_code == 200 and "content-range" in response.headers:
        raise DomainError(
            422, "source_partial", "The site sent only part of the page. Try again later."
        )
    if consume is not None:
        if response.status_code == 200:
            _stream_feed(response, maximum, consume)
        return b""
    if response.headers.get("content-encoding", "identity").strip().lower() != "identity":
        if response.status_code in (404, 410):
            return b""  # A missing robots.txt needs no compressed error page.
        raise DomainError(
            422,
            "source_encoding",
            "Chai cannot read the page this site sends because it is compressed. Try another address or add the job by hand.",
        )
    chunks = (response.content,) if response.is_stream_consumed else response.iter_raw()
    return _bounded_content(chunks, maximum, f"{maximum:,} bytes")


def fetch_public_get(
    url: str,
    *,
    budget: ProviderBudget,
    maximum: int,
    consume: Callable[[bytes], None] | None = None,
) -> PublicResponse:
    """Reserve one public GET before DNS and leave HTTP errors to the caller.

    A streaming reader may consume bounded gzip chunks. Redirects and provider
    deferrals are always refused.
    """
    if budget is None:
        raise RuntimeError("no provider budget")
    if not is_web_address(url) or not (urlsplit(url).hostname or "").isascii():
        raise DomainError(
            422,
            "invalid_url",
            "Use a public address starting with http:// or https:// without a username or password. Use only English letters, numbers, dots and hyphens in the site name, with no dot at the end.",
        )
    try:
        budget.before("GET", url)
    except DomainError as error:
        if error.code == "provider_redirect":
            raise DomainError(
                422,
                error.code,
                "Chai has a separate source for this site. Add that source instead.",
            ) from None
        raise

    status = headers = None
    try:
        budget.require_active()
        with (
            _client(PublicTransport(budget)) as client,
            client.stream(
                "GET", url, headers={"Accept-Encoding": "gzip, identity" if consume else "identity"}
            ) as response,
        ):
            status, headers = response.status_code, response.headers
            # A compressed error page must not hide a Personio refusal.
            if budget.provider == "personio" and status in (401, 403):
                content = b""
            else:
                content = _public_content(response, maximum, consume)
    except DomainError as error:
        budget.after(status, headers, error=error.code)
        raise
    except (httpx.HTTPError, httpx.InvalidURL, UnicodeError) as error:
        # HTTPX parses Location even with redirects off. Invalid IDNA raises UnicodeError.
        budget.after(status, headers, error=type(error).__name__)
        raise DomainError(
            502, "source_unavailable", "The site could not be reached. Try again later."
        ) from None

    budget.after(status, headers)
    if budget.blocked:
        raise budget.blocked
    return PublicResponse(status, headers.get("content-type", ""), content)


def feed_url(url: str) -> str:
    """Use HTTPX's ASCII authority for the provider check and both lookups."""
    url = clean_address(url)
    require_web_address(url)
    # The socket codec and HTTPX can encode the same Unicode host differently.
    authority = httpx.URL(url).netloc.decode("ascii")
    return url.replace(f"//{urlsplit(url).netloc}", f"//{authority}", 1)


def fetch_bytes(
    url: str,
    *,
    public: bool = True,
    maximum: int = MAX_FEED_BYTES,
    budget: ProviderBudget | None = None,
    method="GET",
    body=None,
    home_is_missing=False,
    validators=None,
    cut=False,
    landed=None,
) -> bytes | None:
    """Fetch ``url`` through the provider gate: ``budget``, else the context's budget.

    A public fetch with neither fails closed. With ``home_is_missing``, a redirect
    from a deeper path to a site's home page (how some boards answer an unknown
    board) is a 404. ``validators`` (``etag``, ``last_modified``) are those of the
    copy the caller keeps: sent, they make a 304 return None, and a body read in
    full replaces them with its own. A 304 to a request without them is an error.
    ``cut`` reads a page up to ``maximum`` instead of refusing a longer one. ``landed``
    is a list that gets the address the page came from, after all redirects.
    """
    budget = budget or HTTP_BUDGET.get()
    if budget is None and public:
        raise RuntimeError("no provider budget")
    conditional = {
        sent: validators[key]
        for key, (_, sent) in VALIDATOR_HEADERS.items()
        if validators and validators.get(key)
    }
    current = url
    try:
        with _client(PublicTransport(budget) if public else None) as client:
            for _ in range(5):
                if (
                    budget
                    and budget.authorize is not None
                    and (current != url or body is not None or not public)
                ):
                    raise DomainError(
                        409, "managed_destination", "Use the exact address of the reviewed source."
                    )
                if public:
                    current = feed_url(current)
                if budget:
                    budget.before(method, current)
                try:
                    if public:
                        budget.require_active()
                        public_url(current)
                        # A pooled connection skips the network backend's checks.
                        budget.require_active()
                    response_context = (
                        client.stream(method, current, json=body, headers=conditional)
                        if body is not None
                        else client.stream(method, current, headers=conditional)
                    )
                    response = response_context.__enter__()
                except (httpx.HTTPError, httpx.InvalidURL, UnicodeError) as error:
                    if budget:
                        budget.check_connection(error)
                        budget.after(None, error=type(error).__name__)
                    raise
                except DomainError as error:
                    if budget and error.code != "network_unavailable":
                        budget.after(None, error=error.code)
                    raise
                try:
                    if budget:
                        budget.after(response.status_code, response.headers)
                        if budget.blocked:
                            raise budget.blocked
                    if conditional and response.status_code == 304:
                        return None
                    if (
                        budget
                        and budget.provider == "arbeitsagentur"
                        and (response.is_redirect or response.status_code in (401, 403))
                    ):
                        budget.stop_access(
                            "Arbeitsagentur did not return the public page. Chai stopped."
                        )
                    # httpx counts every 3xx as a redirect; a 304 not asked for is an HTTP error.
                    if response.is_redirect and response.status_code != 304:
                        target = response.headers.get("location")
                        if not target:
                            raise DomainError(
                                502,
                                "source_redirect",
                                "The site sent chai to an address it could not read. Check the address in your browser.",
                            )
                        target = urljoin(current, target)
                        if (
                            home_is_missing
                            and urlsplit(target).path in ("", "/")
                            and urlsplit(current).path not in ("", "/")
                        ):
                            raise DomainError(
                                502,
                                "source_http",
                                "The site sent chai to its home page. Check the job page address.",
                                {"http_status": 404, "redirect": target},
                            )
                        current = target
                        if response.status_code == 303 or (
                            response.status_code in (301, 302) and method == "POST"
                        ):
                            method, body = "GET", None
                        continue
                    response.raise_for_status()
                    content = _bounded_content(
                        response.iter_bytes(), maximum, f"{maximum // (1024 * 1024)} MB", cut
                    )
                    if budget and budget.provider == "arbeitsagentur":
                        from .resolution import _CareersPage

                        page = _CareersPage()
                        page.feed(content.decode("utf-8", errors="replace"))
                        if page.access_check or page.login_title:
                            budget.stop_access(
                                "Arbeitsagentur asked for a sign-in or a robot check. Chai stopped."
                            )
                    if validators is not None:
                        validators.clear()
                        for key, (header, _) in VALIDATOR_HEADERS.items():
                            value = response.headers.get(header, "")
                            # Sent back verbatim later: only short, printable ASCII can be.
                            if value.isascii() and value.isprintable() and 0 < len(value) <= 1024:
                                validators[key] = value
                    if landed is not None:
                        landed.append(current)
                    return content
                finally:
                    response_context.__exit__(None, None, None)
    except httpx.HTTPStatusError as error:
        raise DomainError(
            502,
            "source_http",
            f"Chai could not get the page from the site (HTTP {error.response.status_code}). Check the address or try again later.",
            {"http_status": error.response.status_code},
        ) from error
    except (httpx.HTTPError, httpx.InvalidURL, UnicodeError) as error:
        if budget:
            budget.check_connection(error)
        if no_route(error):
            raise _unreachable() from error
        raise DomainError(
            502, "source_unavailable", "The site could not be reached. Try again later."
        ) from error
    raise DomainError(
        422,
        "source_redirect",
        "This address leads through too many pages. Copy the final address from your browser.",
    )


def grounding_location(token: str, timeout: float) -> str | None:
    """Ask Google for one search result's address without visiting the destination."""
    from ...web_lines import source_url

    if timeout <= 0 or not re.fullmatch(r"[a-zA-Z0-9_-]{1,2048}={0,2}", token):
        return None
    address = "https://vertexaisearch.cloud.google.com/grounding-api-redirect/" + token
    try:
        with (
            _client(PublicTransport()) as client,
            client.stream("HEAD", address, timeout=min(timeout, 4)) as response,
        ):
            locations = response.headers.get_list("location")
            if response.has_redirect_location and len(locations) == 1 and source_url(locations[0]):
                return locations[0]
    except httpx.HTTPError, httpx.InvalidURL, DomainError, OSError:
        pass
    return None
