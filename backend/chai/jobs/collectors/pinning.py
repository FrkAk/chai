"""Checked-address connections for the requests and curl provider sessions.

URL fetches through httpx dial the address that passed the public-address check
(`discovery.PublicNetworkBackend`). Provider sessions get the same policy here:
`resolve(host, port)` returns the checked addresses or refuses the host, and the
connection is made to one of those addresses. No second name lookup can swap
in another destination, while TLS still verifies the requested host name.

Both pins cover direct connections. chai configures no proxy for provider
sessions and disables environment proxies on them.
"""

import errno
import io
import ipaddress
import time
from urllib.parse import urlsplit

import httpx
from requests.adapters import HTTPAdapter
from urllib3.connection import HTTPConnection, HTTPSConnection
from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool
from urllib3.exceptions import ConnectTimeoutError, NewConnectionError

from ...addresses import clean_address, is_web_address
from ...errors import DomainError

# A 64 MiB listing needs about 108 seconds at 5 Mbit/s.
TRANSFER_SECONDS = 120


def remaining(deadline, timeout=None):
    """Keep the idle timeout, shortening it as the whole transfer runs out of time."""
    left = deadline - time.monotonic()
    # curl takes whole milliseconds and interprets zero as no limit.
    if left < 0.001:
        raise DomainError(502, "source_unavailable", "The site took too long. Try again later.")
    return min(timeout, left) if timeout is not None else left


def feed_url(url: str) -> str:
    """Use one ASCII authority for redirect checks, DNS, pins and the request."""
    url = clean_address(url)
    if not is_web_address(url):
        raise DomainError(
            422,
            "invalid_url",
            "Use a public address starting with http:// or https:// without a username, password, space or backslash.",
        )
    # The socket codec and HTTPX can encode the same Unicode host differently.
    authority = httpx.URL(url).netloc.decode("ascii")
    return url.replace(f"//{urlsplit(url).netloc}", f"//{authority}", 1)


def no_route(error):
    """Whether this computer had no network or no route, however a client wrapped the error."""
    seen = set()
    while error and error not in seen:
        if isinstance(error, OSError) and error.errno in (errno.ENETDOWN, errno.ENETUNREACH):
            return True
        seen.add(error)
        error = error.__cause__ or error.__context__
    return False


class _TimedReader(io.RawIOBase):
    """Limit each socket read underneath the buffering of HTTP headers and bodies."""

    def __init__(self, raw, sock, deadline):
        """Keep the original file responsible for socket ownership."""
        self.raw, self.sock, self.deadline = raw, sock, deadline
        self.timeout = sock.gettimeout()

    def readable(self):
        """Allow the HTTP response to read this stream."""
        return True

    def readinto(self, buffer):
        """Charge even a single byte towards the same deadline."""
        self.sock.settimeout(remaining(self.deadline, self.timeout))
        return self.raw.readinto(buffer)

    def close(self):
        """Release the underlying socket file when the response closes."""
        self.raw.close()
        super().close()


def _pinned_pools(adapter):
    """Bind the two connection types to their session's resolver and transfer deadline."""

    class Pinned:
        def response_class(self, sock, *args, **kwargs):
            """Install the deadline before the first status line is read."""
            response = super().response_class(sock, *args, **kwargs)
            response.fp = io.BufferedReader(
                _TimedReader(response.fp.detach(), sock, adapter.deadline)
            )
            return response

        def _new_conn(self):
            """Try each public address using the time left for this transfer."""
            host, failure = self._dns_host, None
            for address in adapter.resolve(host, self.port):
                self.timeout = remaining(adapter.deadline, self.timeout)
                # Dial the checked address; `host` stays the TLS/Host identity.
                self._dns_host = address
                try:
                    return super()._new_conn()
                except (NewConnectionError, ConnectTimeoutError) as error:
                    # A missing IPv6 route must not hide that the site itself refused.
                    if failure is None or no_route(failure):
                        failure = error
                finally:
                    self._dns_host = host
            raise failure

    class PinnedHTTPConnection(Pinned, HTTPConnection):
        pass

    class PinnedHTTPSConnection(Pinned, HTTPSConnection):
        pass

    class PinnedHTTPPool(HTTPConnectionPool):
        ConnectionCls = PinnedHTTPConnection

    class PinnedHTTPSPool(HTTPSConnectionPool):
        ConnectionCls = PinnedHTTPSConnection

    return {"http": PinnedHTTPPool, "https": PinnedHTTPSPool}


class PinnedAdapter(HTTPAdapter):
    """A requests adapter whose every new connection uses a checked address."""

    def __init__(self, resolve, deadline, **kwargs):
        """Use this session's checked addresses and the deadline of its current request."""
        self.resolve, self.deadline = resolve, deadline
        super().__init__(**kwargs)

    def init_poolmanager(self, *args, **kwargs):
        """Apply the same checks to both plain and encrypted connections."""
        super().init_poolmanager(*args, **kwargs)
        self.poolmanager.pool_classes_by_scheme = _pinned_pools(self)

    def build_response(self, req, resp):
        """Requests reads redirect bodies to prepare Response.next even with redirects off."""
        response = super().build_response(req, resp)
        if response.is_redirect:
            response.close()
            response._content = b""
        return response


def curl_resolve_entry(url, resolve):
    """The CURLOPT_RESOLVE entry binding the URL's host to its checked addresses.

    A literal address needs no entry: curl dials it as written once it is checked.
    """
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    addresses = resolve(host, port)
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pinned = ",".join(f"[{item}]" if ":" in item else item for item in addresses)
        return f"{host}:{port}:{pinned}"
    return None


def pin_session(session, url, resolve, *, is_curl, deadline):
    """Pin the session's next request to `url`; raises when the host is refused."""
    if is_curl:
        from curl_cffi import CurlOpt

        # Session options are applied to every request, so each attempt and
        # redirect hop replaces the previous entry with freshly checked addresses.
        entry = curl_resolve_entry(url, resolve)
        session.curl_options.pop(CurlOpt.RESOLVE, None)
        if entry:
            session.curl_options[CurlOpt.RESOLVE] = [entry]
    elif hasattr(session, "mount"):
        # requests resolves when it opens a connection; the adapter checks there.
        adapter = session.adapters.get("https://")
        if isinstance(adapter, PinnedAdapter):
            adapter.deadline = deadline
        else:
            adapter = PinnedAdapter(resolve, deadline)
            session.mount("https://", adapter)
            session.mount("http://", adapter)
