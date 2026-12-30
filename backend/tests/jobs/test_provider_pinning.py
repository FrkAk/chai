"""Public fetches and provider sessions (requests, curl) connect only to the checked address."""

import gzip
import socket
import time
from unittest.mock import Mock

import httpcore
import httpx
import pytest
import requests
from curl_cffi import CurlOpt, requests as curl_requests

from chai._vendor.sites.util import RequestsRotating, TLSRotating
from chai.errors import DomainError
from chai.jobs.collectors.pinning import PinnedAdapter, curl_resolve_entry
from chai.jobs.collectors.policy import ProviderPatch
from chai.jobs.discovery import DiscoveryService, network
from discovery_fixtures import mock_http, open_gate, patch_discovery, synthetic_resolver
from doubles import Clock


@pytest.fixture
def gate(workspace):
    """The provider gate with its real URL checks; only DNS answers are scripted."""
    service = DiscoveryService(workspace)
    open_gate(service, "manual")
    return service


def session_for(gate, session_class):
    session = session_class()
    session.transport = gate.http_budget("manual")
    return session


def runtime(gate):
    return gate.providers.get("manual")["runtime"]


@pytest.mark.parametrize(
    ("address", "public"),
    [
        ("93.184.216.34", True),
        ("2606:2800:220:1::1", True),
        ("::ffff:93.184.216.34", True),
        ("64:ff9b::5db8:d822", True),
        ("224.0.0.1", False),
        ("239.255.255.250", False),
        ("ff02::1", False),
        ("64:ff9b::224.0.0.1", False),
        ("::ffff:0:127.0.0.1", False),
        ("::ffff:0:169.254.169.254", False),
        ("4000::1", False),
        ("fec0::1", False),
        ("127.0.0.1", False),
        ("169.254.169.254", False),
        ("::ffff:127.0.0.1", False),
        # NAT64 and IPv4-compatible forms of loopback, private and link-local addresses.
        ("64:ff9b::7f00:1", False),
        ("64:ff9b::a00:1", False),
        ("64:ff9b::a9fe:a9fe", False),
        ("::127.0.0.1", False),
        ("::10.0.0.1", False),
        ("2002:7f00:1::", False),
    ],
)
def test_only_public_unicast_addresses_are_allowed(address, public):
    """Only public unicast addresses may be dialed, including through NAT64."""
    assert network.is_public_address(address) is public


def test_every_address_of_a_site_must_be_public(monkeypatch):
    """A public answer cannot make a second, non-public address usable."""
    answers = [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443)),
        (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("ff02::1", 443, 0, 0)),
    ]
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: answers)
    with pytest.raises(DomainError) as refused:
        network.public_addresses("jobs.example.org", 443)
    assert refused.value.code == "private_url"


@pytest.mark.parametrize("stage", ["headers", "body", "redirect"])
def test_slow_reads_share_one_deadline_and_leave_the_gate_usable(gate, monkeypatch, stage):
    """Keep receiving data within the idle timeout, including after TLS and redirects."""
    clock = Clock()
    monkeypatch.setattr(time, "monotonic", clock)
    synthetic_resolver(monkeypatch, {"example.org": ["93.184.216.34"] * 8})
    headers = b"HTTP/1.1 200 OK\r\nContent-Length: 8\r\n\r\n"
    if stage == "headers":
        parts = [b"HTTP/1.1 200 OK\r\nX-Test: "] + [b"x"] * 6 + [b"\r\nContent-Length: 0\r\n\r\n"]
    elif stage == "body":
        parts = [headers] + [b"x"] * 8
    else:
        redirect = b"HTTP/1.1 302 Found\r\nLocation: /next\r\nContent-Length: 0\r\n\r\n"
        parts = [redirect, headers] + [b"x"] * 4 + [b"xxxx"]

    def read(max_bytes, timeout):
        """A fragment takes 19 seconds unless the remaining time is shorter."""
        if timeout < 19:
            clock.advance(timeout)
            raise httpcore.ReadTimeout
        clock.advance(19)
        return parts.pop(0)

    stream = Mock()
    stream.start_tls.return_value = stream
    stream.get_extra_info.return_value = None
    stream.read.side_effect = read
    monkeypatch.setattr(httpcore.SyncBackend, "connect_tcp", Mock(return_value=stream))
    url = "https://example.org/jobs"
    with pytest.raises(DomainError) as refused:
        if stage == "headers":
            network.fetch_public_get(url, budget=gate.http_budget("manual"), maximum=100)
        else:
            gate.fetch_bytes(url)
    assert refused.value.code == "source_unavailable"
    assert clock.elapsed == 120
    stream.read.side_effect = None
    stream.read.return_value = headers + b"finished"
    assert gate.fetch_bytes(url) == b"finished"


def test_requests_deadline_applies_inside_a_buffered_header(gate, local_server, monkeypatch):
    """Even a single line can take several reads, and the next request gets its own limit."""
    clock = Clock()
    port = local_server.server_address[1]
    monkeypatch.setattr(time, "monotonic", clock)
    patch_discovery(monkeypatch, "is_public_address", lambda address: address == "127.0.0.1")
    receive = socket.socket.recv_into

    def slow(sock, buffer, *args):
        """Only slow the client side and simulate one byte every fourteen seconds."""
        if sock.getpeername()[1] != port:
            return receive(sock, buffer, *args)
        if sock.gettimeout() < 14:
            clock.advance(sock.gettimeout())
            raise TimeoutError
        clock.advance(14)
        return receive(sock, buffer, 1)

    url = f"http://127.0.0.1:{port}/jobs"
    with session_for(gate, RequestsRotating) as session:
        with monkeypatch.context() as stalled, pytest.raises(requests.ReadTimeout):
            stalled.setattr(socket.socket, "recv_into", slow)
            session.get(url)
        assert clock.elapsed == 120
        assert session.get(url).content == b"internal"


def test_requests_does_not_read_the_page_behind_a_redirect(gate, local_server, monkeypatch):
    """Only the gate follows Location, without loading the body used for Response.next."""
    patch_discovery(monkeypatch, "is_public_address", lambda address: address == "127.0.0.1")
    local_server.redirect = "/next"
    read = requests.Response.iter_content

    def content(response, *args, **kwargs):
        """Read only the final answer."""
        assert not response.is_redirect
        return read(response, *args, **kwargs)

    monkeypatch.setattr(requests.Response, "iter_content", content)
    with session_for(gate, RequestsRotating) as session:
        url = f"http://127.0.0.1:{local_server.server_address[1]}/start"
        assert session.get(url).content == b"internal"


def test_requests_refuses_stacked_encodings_before_reading(gate, monkeypatch):
    """Keep the chunk limit on every step that expands the answer."""
    synthetic_resolver(monkeypatch, {"example.org": ["93.184.216.34"]})
    response = Mock(status_code=200, headers={"content-encoding": "gzip, gzip"})
    budget = gate.http_budget("manual")
    with pytest.raises(DomainError) as refused:
        budget.request(Mock(return_value=response), "GET", "https://example.org/jobs")
    assert refused.value.code == "source_encoding"
    response.iter_content.assert_not_called()
    response.close.assert_called_once()


def test_curl_keeps_its_shorter_timeout_and_stops_before_it_rounds_to_zero(gate, monkeypatch):
    """Include time spent waiting for the provider between hops, with no unlimited send."""
    clock = Clock()
    monkeypatch.setattr(time, "monotonic", clock)
    synthetic_resolver(monkeypatch, {"example.org": ["93.184.216.34"] * 6})
    limits = []

    def redirect(self, method, url, **kwargs):
        """Leave two seconds, then less than one millisecond, for the next hop."""
        limits.append(kwargs["timeout"])
        clock.advance(118 if len(limits) == 1 else 1.9995)
        return httpx.Response(302, headers={"location": "/next"})

    monkeypatch.setattr(curl_requests.Session, "request", redirect)
    with session_for(gate, TLSRotating) as session, pytest.raises(DomainError) as refused:
        session.get("https://example.org/jobs")
    assert refused.value.code == "source_unavailable"
    assert limits == [15, 2]


@pytest.mark.parametrize("cut", [False, True])
def test_gzip_is_unpacked_in_bounded_pieces(gate, monkeypatch, cut):
    """Stop a large expansion at the page limit, including a careers page preview."""
    data = gzip.compress(b"a" * 250000)
    synthetic_resolver(monkeypatch, {"example.org": ["93.184.216.34"]})

    def send(request):
        """Return one small wire chunk, leaving decoding to the client."""
        return httpx.Response(200, headers={"Content-Encoding": "gzip"}, content=iter([data]))

    mock_http(monkeypatch, send)
    original = network.zlib.decompressobj

    class Checked:
        """Require a bound at zlib, before the decoded bytes reach the size check."""

        def __init__(self, *args, **kwargs):
            """Delegate to the original decoder."""
            self.decoder = original(*args, **kwargs)

        def decompress(self, chunk, max_length=0):
            """Never allow an unbounded allocation."""
            assert 0 < max_length <= 65536
            return self.decoder.decompress(chunk, max_length)

        def __getattr__(self, name):
            """Keep all other zlib behavior."""
            return getattr(self.decoder, name)

    monkeypatch.setattr(network.zlib, "decompressobj", Checked)
    args = {"budget": gate.http_budget("manual"), "maximum": 70000}
    if cut:
        assert network.fetch_bytes("https://example.org/jobs", cut=True, **args) == b"a" * 70000
    else:
        with pytest.raises(DomainError) as refused:
            network.fetch_bytes("https://example.org/jobs", **args)
        assert refused.value.code == "source_too_large"


@pytest.mark.parametrize(
    ("reason", "url"),
    [
        ("task_cancelled", "https://example.org/feed"),
        ("provider_paused", "https://example.org/feed"),
        ("provider_redirect", "https://jobs.lever.co/feed"),
        # The socket codec maps the fullwidth l to ASCII. HTTPX refuses it.
        ("invalid_url", "https://jobs.\uff4cever.co/feed"),
        ("invalid_url", "https://user@example.org/feed"),
        ("invalid_url", "https://@example.org/feed"),
        ("invalid_url", "https://example.org:invalid/feed"),
        ("invalid_url", "https:// example.org/feed"),
    ],
)
def test_refused_fetch_stops_before_dns_and_reservation(gate, monkeypatch, reason, url):
    """The explicit budget must allow a hop before even its first lookup."""
    if reason == "provider_paused":
        version = gate.providers.get("manual")["version"]
        gate.update_provider("manual", ProviderPatch(expected_version=version, enabled=False))
    budget = gate.http_budget("manual", active=lambda: reason != "task_cancelled")
    lookups = synthetic_resolver(
        monkeypatch,
        {
            host: ["93.184.216.34"]
            for host in ("example.org", "jobs.lever.co", "jobs.\uff4cever.co")
        },
    )
    mock_http(monkeypatch, lambda request: pytest.fail("Sent a refused request."))
    with pytest.raises(DomainError) as refused:
        network.fetch_bytes(url, budget=budget)
    assert refused.value.code == reason
    assert not lookups and not budget.responses
    assert runtime(gate)["total_requests"] == budget.requests == 0


@pytest.mark.parametrize(
    "allowed", [0, 1, 2], ids=["reservation", "url_lookup", "connection_lookup"]
)
def test_fetch_cancellation_stops_the_next_network_step(gate, monkeypatch, allowed):
    """A reserved hop can still be stopped before DNS, a pooled send or the dial."""
    lookups = synthetic_resolver(monkeypatch, {"example.org": ["93.184.216.34"] * 2})

    def active():
        """Cancel as soon as the reservation or the chosen lookup completes."""
        return budget.requests == 0 or len(lookups) < allowed

    budget = gate.http_budget("manual", active=active)
    monkeypatch.setattr(
        httpcore.SyncBackend,
        "connect_tcp",
        lambda *args, **kwargs: pytest.fail("Dialed after cancellation."),
    )
    if allowed == 1:
        # A reused connection skips the backend's checks.
        mock_http(monkeypatch, lambda request: pytest.fail("Sent after cancellation."))
    with pytest.raises(DomainError) as refused:
        network.fetch_bytes("https://example.org/feed", budget=budget)
    assert refused.value.code == "task_cancelled"
    assert lookups == ["example.org"] * allowed
    assert runtime(gate)["total_requests"] == budget.requests == len(budget.responses) == 1
    assert runtime(gate)["last_error"] == "task_cancelled"


@pytest.mark.parametrize(
    ("target", "reason"),
    [
        ("/next", "task_cancelled"),
        ("https://jobs.lever.co./feed", "invalid_url"),
        ("https://jobs.lever。co/feed", "invalid_url"),
    ],
)
def test_refused_redirect_never_resolves_or_charges_the_next_hop(gate, monkeypatch, target, reason):
    """Allow an internationalized host but refuse a disguised provider on redirect."""
    lookups = synthetic_resolver(monkeypatch, {"xn--bcher-kva.example.org": ["93.184.216.34"] * 2})
    budget = gate.http_budget(
        "manual", active=lambda: reason != "task_cancelled" or not budget.responses
    )

    def redirect(request):
        """Return a UTF-8 Location from the one allowed hop."""
        assert str(request.url) == "https://xn--bcher-kva.example.org/feed"
        return httpx.Response(302, headers={"Location": target.encode()})

    mock_http(monkeypatch, redirect)
    with pytest.raises(DomainError) as refused:
        network.fetch_bytes("https://bücher.example.org/feed", budget=budget)
    assert refused.value.code == reason
    assert lookups == ["xn--bcher-kva.example.org"]
    assert runtime(gate)["total_requests"] == budget.requests == 1
    assert budget.responses == [{"status": 302, "retry_after": None}]


@pytest.mark.parametrize("redirect", [False, True])
def test_feed_lookup_uses_the_httpx_hostname(gate, monkeypatch, redirect):
    """The socket codec maps ß to ss, while HTTPX preserves it in the A-label."""
    host = "xn--strae-oqa.example.org"
    url = "https://straße.example.org:8443/feed%2Fjobs?tag=a+b&tag=b%20c"
    lookups = synthetic_resolver(
        monkeypatch,
        {"example.org": ["93.184.216.34"], host: ["93.184.216.34"]},
    )
    budget = gate.http_budget("manual")

    def send(request):
        """Return the redirect or check the internationalized destination."""
        if str(request.url) == "https://example.org/start":
            return httpx.Response(302, headers={"Location": url.encode()})
        assert str(request.url) == f"https://{host}:8443/feed%2Fjobs?tag=a+b&tag=b%20c"
        return httpx.Response(200, content=b"ok")

    mock_http(monkeypatch, send)
    start = "https://example.org/start" if redirect else url
    assert network.fetch_bytes(start, budget=budget) == b"ok"
    assert lookups == (["example.org", host] if redirect else [host])


@pytest.mark.parametrize("session_class", [RequestsRotating, TLSRotating])
def test_portal_uses_one_ascii_host_and_keeps_searches_there(gate, monkeypatch, session_class):
    """Keep the search on its original site through a same-site redirect."""
    host = "xn--strae-oqa.example.org"
    lookups = synthetic_resolver(monkeypatch, {host: ["93.184.216.34"] * 4})
    sent = []

    def send(self, method, url, **kwargs):
        """Check the wire address and pin, then move the search twice."""
        sent.append(url)
        assert method == "POST" and kwargs["json"] == {"query": "baker"}
        if session_class is TLSRotating:
            assert self.curl_options[CurlOpt.RESOLVE] == [f"{host}:443:93.184.216.34"]
        target = (
            f"https://{host.upper()}:443/next"
            if len(sent) == 1
            else "https://other.example.org/jobs"
        )
        return httpx.Response(307, headers={"location": target})

    client = curl_requests if session_class is TLSRotating else requests
    monkeypatch.setattr(client.Session, "request", send)
    with session_for(gate, session_class) as session, pytest.raises(DomainError) as refused:
        session.post("https://straße.example.org/jobs", json={"query": "baker"})
    assert refused.value.code == "provider_redirect"
    assert sent == [f"https://{host}/jobs", f"https://{host}/next"]
    assert set(lookups) == {host}


@pytest.mark.parametrize("session_class", [RequestsRotating, TLSRotating])
def test_detail_redirect_keeps_browser_headers_and_scopes_cookies(
    gate, monkeypatch, session_class, local_server
):
    """Both hosts get the same browser headers. Only the first gets its cookie."""
    open_gate(gate, "linkedin")
    hosts = ["www.linkedin.com", "de.linkedin.com"]
    port = local_server.server_address[1]
    local_server.redirect = f"https://de.linkedin.com:{port}/jobs/view/1"
    patch_discovery(monkeypatch, "is_public_address", lambda address: address == "127.0.0.1")
    lookups = synthetic_resolver(monkeypatch, {host: ["127.0.0.1"] * 2 for host in hosts})
    received = []
    handler = local_server.RequestHandlerClass.do_GET

    def record(self):
        """Read the headers that arrived at the local server."""
        received.append(
            tuple(self.headers.get(k) for k in ("User-Agent", "Accept-Language", "Cookie"))
        )
        handler(self)

    client = curl_requests if session_class is TLSRotating else requests
    request = client.Session.request

    def send(self, method, url, **kwargs):
        """Use the plain loopback server after the gate checks and pins each HTTPS hop."""
        host = hosts[len(received)]
        assert url.startswith(f"https://{host}:{port}/") and not kwargs["allow_redirects"]
        if session_class is TLSRotating:
            assert self.curl_options[CurlOpt.RESOLVE] == [f"{host}:{port}:127.0.0.1"]
        else:
            assert isinstance(self.adapters["http://"], PinnedAdapter)
        return request(self, method, url.replace("https:", "http:", 1), **kwargs)

    monkeypatch.setattr(local_server.RequestHandlerClass, "do_GET", record)
    monkeypatch.setattr(client.Session, "request", send)
    with session_class() as session:
        session.transport = gate.http_budget("linkedin")
        session.headers.update({"User-Agent": "Example Browser", "Accept-Language": "de"})
        session.cookies.set("session", "first", domain=hosts[0])
        assert session.get(f"https://www.linkedin.com:{port}/start").content == b"internal"
        assert session.transport.requests == 2
    assert local_server.seen == [(hosts[0], "/start"), (hosts[1], "/jobs/view/1")]
    assert lookups == [hosts[0], hosts[0], hosts[1], hosts[1]]
    assert received == [("Example Browser", "de", "session=first"), ("Example Browser", "de", None)]


@pytest.mark.parametrize(
    "target, method, kwargs",
    [
        ("https://de.linkedin.com", "GET", {"json": {}}),
        ("https://de.linkedin.com", "POST", {"data": "query"}),
        ("https://notlinkedin.com", "GET", {}),
        ("https://www.indeed.com", "GET", {}),
        ("http://de.linkedin.com", "GET", {}),
    ],
)
def test_only_plain_reads_can_move_to_another_secure_host_of_the_provider(
    gate, monkeypatch, target, method, kwargs
):
    """Stop before looking up or charging a refused destination."""
    lookups = synthetic_resolver(monkeypatch, {"www.linkedin.com": ["93.184.216.34"]})
    budget = gate.http_budget("linkedin")

    def redirect(method, url, **kwargs):
        """Stand in for the first portal response."""
        return httpx.Response(307, headers={"Location": target + "/jobs/view/1"})

    with pytest.raises(DomainError) as refused:
        budget.request(redirect, method, "https://www.linkedin.com/jobs/view/1", **kwargs)
    assert refused.value.code == "provider_redirect"
    assert lookups == ["www.linkedin.com"] and budget.requests == 1


@pytest.mark.parametrize("status", [307, 308])
def test_board_redirect_keeps_body_and_validators_at_the_first_site(gate, monkeypatch, status):
    """A public page can move, but its saved headers and search body stay behind."""
    url = "https://example.org/jobs"
    target = "https://example.org:8443/list"
    budget = gate.http_budget("manual")
    synthetic_resolver(monkeypatch, {"example.org": ["93.184.216.34"] * 4})

    def send(request):
        """Answer a redirected GET only when it carries no state from the listing."""
        if str(request.url) == url:
            assert "If-None-Match" in request.headers
            return httpx.Response(status, headers={"Location": target})
        assert request.method == "GET" and "If-None-Match" not in request.headers
        return httpx.Response(200, content=b"ok", headers={"ETag": "second"})

    mock_http(monkeypatch, send)
    validators = {"etag": "first"}
    with pytest.raises(DomainError) as refused:
        network.fetch_bytes(url, budget=budget, validators=validators, method="POST", body={})
    assert refused.value.code == "provider_redirect" and budget.requests == 1
    assert network.fetch_bytes(url, budget=budget, validators=validators) == b"ok"
    assert validators == {}


def test_refused_initial_address_records_one_failed_attempt(gate, monkeypatch):
    """An address refusal follows reservation and cannot reach the client."""
    budget = gate.http_budget("manual")
    synthetic_resolver(monkeypatch, {"example.org": ["127.0.0.1"]})
    mock_http(monkeypatch, lambda request: pytest.fail("Sent to a private address."))
    with pytest.raises(DomainError) as refused:
        network.fetch_bytes("https://example.org/feed", budget=budget)
    assert refused.value.code == "private_url"
    assert runtime(gate)["total_requests"] == budget.requests == len(budget.responses) == 1
    assert runtime(gate)["last_error"] == "private_url"


def test_a_public_fetch_connects_only_to_the_checked_address(gate, monkeypatch, local_server):
    """``fetch_bytes`` (httpx): each hop is checked, then dialed at the checked address."""
    port = local_server.server_address[1]
    budget = gate.http_budget("manual")
    with monkeypatch.context() as public:
        patch_discovery(public, "is_public_address", lambda address: address == "127.0.0.1")
        synthetic_resolver(public, {"pinned.example.test": ["127.0.0.1"] * 2})
        assert (
            network.fetch_bytes(f"http://pinned.example.test:{port}/page", budget=budget)
            == b"internal"
        )
        assert local_server.seen == [("pinned.example.test", "/page")]
        local_server.redirect = f"http://rebind.example.test:{port}/secret"
        synthetic_resolver(
            public,
            {
                "start.example.test": ["127.0.0.1", "127.0.0.1"],
                "rebind.example.test": ["127.0.0.1", "10.0.0.8"],
            },
        )
        with pytest.raises(DomainError) as refused:
            network.fetch_bytes(f"http://start.example.test:{port}/start", budget=budget)
        assert refused.value.code == "private_url"
        assert local_server.seen[1:] == [("start.example.test", "/start")]
    # A name that rebinds to a private address after the URL check is refused unconnected.
    calls = synthetic_resolver(monkeypatch, {"rebind.example.test": ["93.184.216.34", "127.0.0.1"]})
    with pytest.raises(DomainError) as refused:
        network.fetch_bytes(f"http://rebind.example.test:{port}/secret", budget=budget)
    assert refused.value.code == "private_url" and calls == [
        "rebind.example.test",
        "rebind.example.test",
    ]
    assert len(local_server.seen) == 2


@pytest.mark.parametrize("session_class", [RequestsRotating, TLSRotating])
def test_a_provider_session_connects_only_to_the_checked_address(
    gate, monkeypatch, local_server, session_class
):
    """Each case uses a fresh session, so no connection is reused across them."""
    port = local_server.server_address[1]

    def get(url):
        session = session_for(gate, session_class)
        try:
            return session.get(url)
        finally:
            session.close()

    # A public name is dialed at the address that was checked, once per request.
    # The synthetic server counts as public; its name is unresolvable by the system.
    with monkeypatch.context() as public:
        patch_discovery(public, "is_public_address", lambda address: address == "127.0.0.1")
        calls = synthetic_resolver(public, {"pinned.example.test": ["127.0.0.1"] * 4})
        for path in ("/first", "/second"):
            assert get(f"http://pinned.example.test:{port}{path}").content == b"internal"
        assert local_server.seen == [
            ("pinned.example.test", "/first"),
            ("pinned.example.test", "/second"),
        ]
        assert set(calls) == {"pinned.example.test"}
        assert runtime(gate)["total_requests"] == 2 and runtime(gate)["last_status"] == 200

        # Even a redirect on the same host is checked and pinned again.
        local_server.redirect = "/secret"
        synthetic_resolver(
            public,
            {"start.example.test": ["127.0.0.1"] * 3 + ["10.0.0.8"]},
        )
        with pytest.raises(DomainError) as refused:
            get(f"http://start.example.test:{port}/start")
        assert refused.value.code == "private_url"
        assert local_server.seen[2:] == [("start.example.test", "/start")]
        assert runtime(gate)["total_requests"] == 4

    # A name that rebinds to a private address after the check is refused inside the gate:
    # the attempt is reserved and recorded, without a response.
    calls = synthetic_resolver(monkeypatch, {"rebind.example.test": ["93.184.216.34", "127.0.0.1"]})
    with pytest.raises(DomainError) as refused:
        get(f"http://rebind.example.test:{port}/secret")
    assert refused.value.code == "private_url" and calls == [
        "rebind.example.test",
        "rebind.example.test",
    ]
    assert runtime(gate)["total_requests"] == 5
    assert runtime(gate)["last_status"] is None and runtime(gate)["last_error"] == "DomainError"

    # A private literal address is refused at connection time alone.
    session = session_for(gate, session_class)
    session.transport.validate_url = None
    try:
        with pytest.raises(DomainError) as refused:
            session.get(f"http://127.0.0.1:{port}/secret")
    finally:
        session.close()
    assert refused.value.code == "private_url"
    assert len(local_server.seen) == 3


def test_requests_adapter_is_mounted_once_and_tries_the_checked_addresses_in_turn(
    gate, monkeypatch, local_server
):
    port = local_server.server_address[1]
    closed = socket.socket()
    closed.bind(("127.0.0.1", 0))
    refused_port = closed.getsockname()[1]
    closed.close()
    session = session_for(gate, RequestsRotating)
    budget = session.transport
    budget.validate_url = None
    dialed = []

    def resolve(host, port_):
        dialed.append((host, port_))
        return ["::1", "127.0.0.1"]  # nothing listens on the first address

    budget.resolve_host = resolve
    try:
        assert session.get(f"http://one.example.test:{port}/a").content == b"internal"
        adapter = session.adapters["https://"]
        assert isinstance(adapter, PinnedAdapter) and session.adapters["http://"] is adapter
        assert session.get(f"http://one.example.test:{port}/b").content == b"internal"
        assert session.adapters["https://"] is adapter
        # Every new connection is checked when it is dialed.
        assert dialed == [("one.example.test", port)] * 2
        with pytest.raises(Exception) as failed:
            session.get(f"http://two.example.test:{refused_port}/c")
        assert type(failed.value).__name__ == "ConnectionError"
        assert dialed[-1] == ("two.example.test", refused_port)
    finally:
        session.close()
    assert [path for _, path in local_server.seen] == ["/a", "/b"]
    assert gate.providers.get("manual")["runtime"]["last_error"] == "ConnectionError"


def test_curl_entries_cover_every_checked_address_and_replace_the_previous_pin(gate):
    answers = {"a.example.test": ["203.0.113.7", "2001:db8::7"], "203.0.113.9": ["203.0.113.9"]}

    def resolve(host, port):
        return answers[host]

    assert (
        curl_resolve_entry("https://a.example.test/jobs", resolve)
        == "a.example.test:443:203.0.113.7,[2001:db8::7]"
    )
    assert curl_resolve_entry("http://a.example.test:8080/", resolve).startswith(
        "a.example.test:8080:"
    )
    assert curl_resolve_entry("https://203.0.113.9/jobs", resolve) is None

    session = TLSRotating()
    budget = gate.http_budget("manual")
    budget.validate_url, budget.resolve_host = None, resolve
    sent = []

    def send(method, url, **kwargs):
        sent.append(dict(session.curl_options))
        raise RuntimeError("synthetic transport")

    send.__self__ = session
    try:
        for url in ("https://a.example.test/jobs", "https://203.0.113.9/jobs"):
            with pytest.raises(RuntimeError):
                budget.request(send, "GET", url)
    finally:
        session.close()
    assert sent[0][CurlOpt.RESOLVE] == ["a.example.test:443:203.0.113.7,[2001:db8::7]"]
    assert CurlOpt.RESOLVE not in sent[1]
