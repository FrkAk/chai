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
from urllib.parse import unquote_plus, urljoin, urlsplit

import httpcore
import httpx

from ... import __version__
from ...addresses import is_web_address
from ...errors import DomainError
from ..collectors import map as career_map
from ..collectors.pinning import TRANSFER_SECONDS, feed_url, no_route, remaining
from ..collectors.policy import MAP_URL, ProviderBudget, check_redirect, retry_after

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


def public_url(value: str) -> str:
    """Resolve the host and return the URL with the same ASCII authority."""
    budget = HTTP_BUDGET.get()
    if budget is not None:
        budget.require_open()
    value = feed_url(value)
    parsed = urlsplit(value)
    public_addresses(parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80))
    return value


# The well-known NAT64 prefix is reserved but can lead to a public IPv4 address.
NAT64 = ipaddress.ip_network("64:ff9b::/96")


def is_public_address(address: str) -> bool:
    """Only public unicast destinations, including the IPv4 side of a translation."""
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address):
        if ip in NAT64:
            ip = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        elif ip.is_site_local:
            return False
    return ip.is_global and not ip.is_multicast and not ip.is_reserved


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


class _TimedStream(httpcore.NetworkStream):
    """Keep the original deadline through TLS, partial headers and every body read."""

    def __init__(self, stream, deadline):
        """Wrap one checked connection, including one reused for a redirect."""
        self.stream, self.deadline = stream, deadline

    def read(self, max_bytes, timeout=None):
        """Limit each read even when no complete header or chunk has arrived."""
        return self.stream.read(max_bytes, timeout=remaining(self.deadline, timeout))

    def write(self, buffer, timeout=None):
        """Only spend what is left on the request."""
        self.stream.write(buffer, timeout=remaining(self.deadline, timeout))

    def start_tls(self, ssl_context, server_hostname=None, timeout=None):
        """Keep the deadline on the encrypted stream."""
        self.stream = self.stream.start_tls(
            ssl_context=ssl_context,
            server_hostname=server_hostname,
            timeout=remaining(self.deadline, timeout),
        )
        return self

    def get_extra_info(self, info):
        """Leave protocol selection and connection reuse to the transport."""
        return self.stream.get_extra_info(info)

    def close(self):
        """Close the current stream."""
        self.stream.close()


class PublicNetworkBackend(httpcore.SyncBackend):
    """Connect only to the public addresses checked for this connection.

    Resolving inside the connection and dialing the checked IP closes the DNS
    rebinding window between the URL check and httpx's own name resolution. TLS
    still verifies the certificate against the requested host name.
    """

    def __init__(self, budget: ProviderBudget | None = None):
        """Keep the one-hop budget for checks at DNS and dial time."""
        self.budget = budget
        self.deadline = time.monotonic() + TRANSFER_SECONDS

    def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        """Recheck the gate before resolving and before each candidate address."""
        if self.budget is not None:
            self.budget.require_active()
        failure = None
        for address in public_addresses(host, port):
            if self.budget is not None:
                self.budget.require_active()
            try:
                stream = super().connect_tcp(
                    address, port, remaining(self.deadline, timeout), local_address, socket_options
                )
                return _TimedStream(stream, self.deadline)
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
    return _public_request(url, budget, maximum, consume)


def fetch_map(budget: ProviderBudget, call: career_map.Search | career_map.Lookup) -> bytes:
    """Send only a fixed Map tool call, with neither credentials nor redirects."""
    return _public_request(MAP_URL, budget, 512 * 1024, None, call).content


def _map_body(call):
    """Build the entire envelope locally. A server never supplies the name of a tool."""
    if isinstance(call, career_map.Search):
        tool = "search_postings"
    elif isinstance(call, career_map.Lookup):
        tool = "get_postings"
    else:
        raise TypeError("Unknown Map request")
    return {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": tool, "arguments": call.model_dump(mode="json")},
    }


def _public_request(url, budget, maximum, consume, call=None):
    """Reserve and pin a single hop, bounding its full reply."""
    if call is not None and (budget.provider != "career_ops" or url != MAP_URL):
        raise DomainError(409, "map_destination", "Use the career-ops Map search.")
    body = _map_body(call) if call is not None else None
    method = "POST" if body is not None else "GET"
    request_headers = {"Accept-Encoding": "gzip, identity" if consume else "identity"}
    if body is not None:
        request_headers.update({"Accept": "application/json", "MCP-Protocol-Version": "2025-06-18"})
    try:
        budget.before(method, url)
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
            client.stream(method, url, headers=request_headers, json=body) as response,
        ):
            status, headers = response.status_code, response.headers
            budget.last_response_url = url
            if (
                budget.authorize is not None
                and budget.provider == "workday"
                and status in (401, 403, 407, 451)
            ):
                budget.stop_access("Workday refused access. Chai stopped.")
            if budget.provider in ("suxess", "typo3") and response.is_redirect:
                from .resolution import access_message

                # HTTPX prepares the next hop even though the client never sends it.
                target = response.next_request.url if response.next_request else None
                ad_page = "/job/" in response.url.path
                if (
                    not target
                    or target.userinfo
                    or access_message(
                        re.sub(r"[-_]", " ", unquote_plus(str(target))), redirect=True
                    )
                    or (
                        not ad_page
                        and (target.scheme != "https" or target.netloc != response.url.netloc)
                    )
                ):
                    raise DomainError(
                        422,
                        "provider_redirect",
                        "This link leads to another site or a sign-in page. Chai stopped this check.",
                    )
            if body is not None and status != 429:
                if 300 <= status < 400 or status in (401, 403):
                    raise career_map.MapPaused
                if status != 200:
                    raise DomainError(502, "map_http", "Chai could not read the career-ops Map.")
                if headers.get("mcp-protocol-version", "2025-06-18") != "2025-06-18":
                    raise career_map.MapPaused
                media = headers.get("content-type", "").split(";")[0].strip().lower()
                if media == "text/html":
                    raise career_map.MapPaused
                if media != "application/json":
                    raise DomainError(502, "map_format", "Chai could not read the Map reply.")
            # A compressed error page must not hide an access refusal.
            if (
                budget.provider in ("personio", "eleman", "kariyer", "suxess", "typo3")
                and status in (401, 403, 407, 451)
            ) or (budget.provider in ("eleman", "kariyer") and response.is_redirect):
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


def _page_chunks(response: httpx.Response) -> Iterable[bytes]:
    """Expand a page in small pieces, stopping at the end of the first stream."""
    if response.is_stream_consumed:
        yield response.content
        return
    encoding = response.headers.get("content-encoding", "identity").strip().lower()
    if encoding == "identity":
        yield from response.iter_raw()
        return
    if encoding not in ("gzip", "deflate"):
        raise DomainError(422, "source_encoding", "Chai cannot read this page's compression.")

    # Like HTTPX, try deflate with a zlib header first, then without one.
    try_raw = encoding == "deflate"
    decoder = zlib.decompressobj(zlib.MAX_WBITS if try_raw else 16 + zlib.MAX_WBITS)
    chunks = response.iter_raw()
    for chunk in chunks:
        if try_raw and len(chunk) == 1:
            chunk += next(chunks, b"")  # zlib needs two bytes to recognize the header.
        while True:
            try:
                data = decoder.decompress(chunk, 65536)
            except zlib.error:
                if not try_raw:
                    raise DomainError(
                        422, "source_encoding", "The site sent a damaged page. Try again later."
                    ) from None
                try_raw = False
                decoder = zlib.decompressobj(-zlib.MAX_WBITS)
                continue
            try_raw = False
            if data:
                yield data
            if decoder.eof:
                return
            chunk = decoder.unconsumed_tail
            # At the output limit zlib may still hold text even with no input left.
            if not chunk and len(data) < 65536:
                break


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
    reviewed_workday = budget and budget.authorize is not None and budget.provider == "workday"
    conditional = {
        sent: validators[key]
        for key, (_, sent) in VALIDATOR_HEADERS.items()
        if validators and validators.get(key)
    }
    try:
        current = feed_url(url) if public else url
        with _client(PublicTransport(budget) if public else None) as client:
            for _ in range(5):
                if (
                    budget
                    and budget.authorize is not None
                    and (
                        current != url or not public or (body is not None and not reviewed_workday)
                    )
                ):
                    raise DomainError(
                        409, "managed_destination", "Use the exact address of the reviewed source."
                    )
                if budget:
                    if body is not None and reviewed_workday:
                        budget.before(method, current, body=body)
                    else:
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
                    if reviewed_workday and response.status_code in (401, 403, 407, 451):
                        budget.stop_access("Workday refused access. Chai stopped.")
                    # httpx counts every 3xx as a redirect; a 304 not asked for is an HTTP error.
                    if response.is_redirect and response.status_code != 304:
                        if reviewed_workday:
                            raise DomainError(
                                422,
                                "source_redirect",
                                "Workday redirected this request. Chai stopped.",
                            )
                        target = response.headers.get("location")
                        if not target:
                            raise DomainError(
                                502,
                                "source_redirect",
                                "The site sent chai to an address it could not read. Check the address in your browser.",
                            )
                        target = feed_url(urljoin(current, target))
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
                        if response.status_code == 303 or (
                            response.status_code in (301, 302) and method == "POST"
                        ):
                            method, body = "GET", None
                        if check_redirect(current, target, allow_move=body is None):
                            conditional.clear()
                            if validators is not None:
                                # The next check starts at the original address again.
                                validators.clear()
                                validators = None
                        client.cookies.clear()
                        current = target
                        continue
                    response.raise_for_status()
                    content = _bounded_content(
                        _page_chunks(response),
                        maximum,
                        f"{maximum // (1024 * 1024)} MB",
                        cut,
                    )
                    if budget and budget.provider == "arbeitsagentur":
                        from .resolution import _CareersPage

                        page = _CareersPage()
                        page.feed(content.decode("utf-8", errors="replace"))
                        if page.access_check or page.login_title:
                            budget.stop_access(
                                "Arbeitsagentur asked for a sign-in or a robot check. Chai stopped."
                            )
                    if reviewed_workday and (
                        "html" in response.headers.get("content-type", "").lower()
                        or content.lstrip().startswith(b"<")
                    ):
                        budget.stop_access(
                            "Workday returned a page instead of job data. Chai stopped."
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
