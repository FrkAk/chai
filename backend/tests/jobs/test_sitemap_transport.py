"""One public GET for a caller that must decide what each status means."""

from unittest.mock import Mock

import httpcore
import httpx
import pytest

from chai import __version__
from chai.errors import DomainError
from chai.jobs.collectors import policy
from chai.jobs.discovery import DiscoveryService, network
from chai.store import operations
from discovery_fixtures import mock_http, synthetic_resolver
from doubles import Clock

URL = "https://example.org/robots.txt"
ADDRESS = "93.184.216.34"
FALLBACK = "93.184.216.35"


@pytest.fixture
def service(workspace):
    """Use the persisted provider gate, including URL and address checks."""
    return DiscoveryService(workspace)


@pytest.mark.parametrize(
    ("reason", "url"),
    [
        ("providers_closed", URL),
        ("automation_paused", URL),
        ("provider_paused", URL),
        ("task_cancelled", URL),
        ("blocked_site", "https://www.stepstone.de/private"),
        ("provider_redirect", "https://jobs.lever.co/private?key=private"),
        ("invalid_url", "https://[private"),
        ("invalid_url", "https://example.org:private/"),
        ("invalid_url", "https://private@example.org/"),
        ("invalid_url", "https://jobs.lever.co./private"),
        ("invalid_url", "https://sub.example。org/private"),
    ],
)
def test_refusal_precedes_lookup_and_charge(service, monkeypatch, reason, url):
    """Even a cross-provider error must leave the supplied URL private."""
    if reason == "providers_closed":
        service.providers.closed = True
    elif reason == "automation_paused":
        service.set_automation(True)
    elif reason == "provider_paused":
        service.update_provider("manual", policy.ProviderPatch(expected_version=1, enabled=False))
    budget = service.http_budget("manual", active=lambda: reason != "task_cancelled")
    lookups = synthetic_resolver(monkeypatch, {"example.org": [ADDRESS]})
    mock_http(monkeypatch, lambda request: pytest.fail("Sent a refused request."))
    with pytest.raises(DomainError) as refused:
        network.fetch_public_get(url, budget=budget, maximum=100)
    assert refused.value.code == reason
    assert "private" not in str(vars(refused.value))
    assert not lookups and not budget.responses
    assert service.providers.get("manual")["runtime"]["total_requests"] == budget.requests == 0


@pytest.mark.parametrize("reason", ["automation_paused", "recovery_required", "task_cancelled"])
def test_hold_during_last_sleep_stops_before_reservation(service, monkeypatch, reason):
    """Recheck the workspace and cancellation after the final pacing sleep."""
    clock = Clock()
    monkeypatch.setattr(policy.time, "time", clock)
    monkeypatch.setattr(policy.time, "monotonic", lambda: clock.elapsed)
    service.update_provider(
        "manual", policy.ProviderPatch(expected_version=1, min_interval_seconds=0.5)
    )
    budget = service.http_budget(
        "manual", active=lambda: reason != "task_cancelled" or clock.elapsed < 0.5
    )
    budget.before("GET", URL)
    budget.after(200)

    def sleep(seconds):
        """Close the gate just as the interval ends."""
        clock.advance(seconds)
        if clock.elapsed < 0.5:
            return
        if reason == "automation_paused":
            service.set_automation(True)
        elif reason == "recovery_required":
            with service.db.transaction() as connection:
                operations.enter_recovery(connection, "restore")

    monkeypatch.setattr(policy.time, "sleep", sleep)
    lookups = synthetic_resolver(monkeypatch, {"example.org": [ADDRESS]})
    mock_http(monkeypatch, lambda request: pytest.fail("Sent while held."))
    with pytest.raises(DomainError) as refused:
        network.fetch_public_get(URL, budget=budget, maximum=100)
    assert refused.value.code == reason
    assert clock.elapsed == 0.5 and not lookups
    assert service.providers.get("manual")["runtime"]["total_requests"] == budget.requests == 1


def test_spacing_and_counts_survive_a_new_budget(service, monkeypatch):
    """A plain 503 with an unusable Retry-After leaves the normal spacing in force."""
    clock = Clock()
    monkeypatch.setattr(policy.time, "time", clock)
    monkeypatch.setattr(policy.time, "monotonic", lambda: clock.elapsed)
    monkeypatch.setattr(policy.time, "sleep", clock.advance)
    host = "xn--bcher-kva.example.org"
    mock_http(
        monkeypatch,
        lambda request: httpx.Response(
            503, headers={"Retry-After": "invalid", "Content-Encoding": "Identity"}, content=b"busy"
        ),
    )
    for expected in (1, 2):
        result = network.fetch_public_get(
            f"https://{host}/", budget=service.http_budget("manual"), maximum=4
        )
        assert result.status == 503 and result.content == b"busy"
        assert service.providers.get("manual")["runtime"]["total_requests"] == expected
    assert clock.elapsed == 5


def resolve_pair(monkeypatch, after_lookup):
    """Offer two public addresses in a single DNS answer."""
    lookups = synthetic_resolver(monkeypatch, {"example.org": [ADDRESS]})
    resolve = network.socket.getaddrinfo

    def resolve_both(*args, **kwargs):
        """Apply any hold while the lookup is in flight."""
        rows = resolve(*args, **kwargs)
        if after_lookup:
            after_lookup()
        return rows + [(*rows[0][:4], (FALLBACK, 443))]

    monkeypatch.setattr(network.socket, "getaddrinfo", resolve_both)
    return lookups


@pytest.mark.parametrize("reason", ["providers_closed", "task_cancelled"])
@pytest.mark.parametrize("stage", ["reservation", "resolution", "first_dial"])
def test_hold_stops_the_next_network_step(service, monkeypatch, reason, stage):
    """Recheck holds and cancellation before DNS and every dial, even a fallback."""
    stopped = False
    budget = service.http_budget("manual", active=lambda: not stopped)
    reserve = budget.before

    def stop():
        """Close the workspace gate or cancel just this task."""
        nonlocal stopped
        if reason == "providers_closed":
            service.providers.closed = True
        else:
            stopped = True

    def close_after_charge(method, url):
        """Close the gate at the boundary between the transaction and DNS."""
        reserve(method, url)
        if stage == "reservation":
            stop()

    def fail_dial(*args, **kwargs):
        """The first dial fails just as the hold takes effect."""
        if stage != "first_dial" or dial.call_count != 1:
            pytest.fail("Dialed while held.")
        stop()
        raise httpcore.ConnectError("unavailable")

    monkeypatch.setattr(budget, "before", close_after_charge)
    lookups = resolve_pair(monkeypatch, stop if stage == "resolution" else None)
    dial = Mock(side_effect=fail_dial)
    monkeypatch.setattr(httpcore.SyncBackend, "connect_tcp", dial)
    with pytest.raises(DomainError) as refused:
        network.fetch_public_get(URL, budget=budget, maximum=100)
    assert refused.value.code == reason
    assert lookups == ([] if stage == "reservation" else ["example.org"])
    assert dial.call_count == (1 if stage == "first_dial" else 0)
    assert budget.requests == len(budget.responses) == 1


def test_budget_required(monkeypatch):
    """Missing a budget never falls back to an unguarded client."""
    lookups = synthetic_resolver(monkeypatch, {"example.org": [ADDRESS]})
    mock_http(monkeypatch, lambda request: pytest.fail("Sent without a budget."))
    with pytest.raises(RuntimeError, match="no provider budget"):
        network.fetch_public_get(URL, budget=None, maximum=100)
    assert not lookups


@pytest.mark.parametrize("status", [200, 404, 410, 503])
def test_one_identity_get_preserves_the_response(service, monkeypatch, status):
    """Let the caller interpret missing resources, media types and HTTP failures."""
    budget = service.http_budget("manual")
    content_type = "text/plain; charset=UTF-8"

    def send(request):
        """Return a streamed response at the byte limit."""
        assert request.method == "GET" and str(request.url) == URL
        assert request.headers["user-agent"] == f"chai/{__version__} (job archive)"
        assert request.headers["accept-encoding"] == "identity"
        assert not {"if-none-match", "if-modified-since"} & request.headers.keys()
        return httpx.Response(
            status, headers={"Content-Type": content_type}, content=iter([b"ab", b"cd"])
        )

    mock_http(monkeypatch, send)
    result = network.fetch_public_get(URL, budget=budget, maximum=4)
    assert result.status == status and result.content_type == content_type
    assert result.content == b"abcd"
    assert budget.requests == 1
    assert budget.responses == [{"status": status, "retry_after": None}]


def unreadable():
    """Fail on any body read, including the first chunk."""
    pytest.fail("Read a refused response.")
    yield b""


@pytest.mark.parametrize(
    ("status", "headers", "code"),
    [
        (302, {"Location": "https://next.example.org/private"}, "source_redirect"),
        (302, {"Location": "https://xn--.example.org/private"}, "source_unavailable"),
        (304, {}, "source_redirect"),
        (200, {"Content-Range": "bytes 0-7/200"}, "source_partial"),
        (200, {"Content-Encoding": "gzip"}, "source_encoding"),
        (403, {"Content-Encoding": "gzip"}, "source_encoding"),
    ],
)
def test_refuse_before_body_or_navigation(service, monkeypatch, status, headers, code):
    """No implicit redirect, cache hit or decoding can precede the size limit."""
    send = Mock(return_value=httpx.Response(status, headers=headers, content=unreadable()))
    mock_http(monkeypatch, send)
    budget = service.http_budget("manual")
    with pytest.raises(DomainError) as refused:
        network.fetch_public_get(URL, budget=budget, maximum=100)
    assert refused.value.code == code and "private" not in str(vars(refused.value))
    send.assert_called_once()
    runtime = service.providers.get("manual")["runtime"]
    assert runtime["total_requests"] == budget.requests == len(budget.responses) == 1
    assert "private" not in runtime["last_error"]


@pytest.mark.parametrize("failure", ["ConnectTimeout", "ReadTimeout", "source_too_large"])
def test_failed_attempt_records_one_safe_outcome(service, monkeypatch, failure):
    """A stream error must not record a success as well or include the response."""

    def chunks():
        """Stop after the first chunk or cross the limit by a byte."""
        yield b"ab"
        if failure == "ReadTimeout":
            raise httpx.ReadTimeout("private")
        yield b"c"
        pytest.fail("Read past the limit.")

    def send(request):
        """Fail at connect or during the response body."""
        if failure == "ConnectTimeout":
            raise httpx.ConnectTimeout("private")
        return httpx.Response(200, content=chunks())

    mock_http(monkeypatch, send)
    budget = service.http_budget("manual")
    with pytest.raises(DomainError) as refused:
        network.fetch_public_get(URL, budget=budget, maximum=2)
    assert refused.value.code == (
        "source_too_large" if failure == "source_too_large" else "source_unavailable"
    )
    assert "private" not in str(vars(refused.value))
    runtime = service.providers.get("manual")["runtime"]
    assert runtime["total_requests"] == budget.requests == len(budget.responses) == 1
    assert runtime["last_error"] == failure
    if failure == "source_too_large":
        assert "2 bytes" in refused.value.message


@pytest.mark.parametrize(("status", "retry"), [(429, None), (503, "60")])
def test_throttle_persists_across_calls(service, monkeypatch, status, retry):
    """Even a new budget must defer before a second lookup."""
    headers = {"Retry-After": retry} if retry else {}
    send = Mock(return_value=httpx.Response(status, headers=headers, content=unreadable()))
    mock_http(monkeypatch, send)
    for current in (service, DiscoveryService(service.workspace)):
        with pytest.raises(policy.ProviderDeferred) as deferred:
            network.fetch_public_get(URL, budget=current.http_budget("manual"), maximum=100)
        assert deferred.value.code == "provider_cooldown"
    runtime = service.providers.get("manual")["runtime"]
    assert runtime["cooldown_until"] == deferred.value.next_run_at
    assert runtime["total_requests"] == 1 and runtime["last_status"] == status
    send.assert_called_once()


@pytest.mark.parametrize("address", ["127.0.0.1", ADDRESS, FALLBACK])
def test_pin_the_checked_address_and_keep_tls_identity(service, monkeypatch, address):
    """Stub the dial and TLS stream, keeping address validation and fallback intact."""
    fallback = address == FALLBACK
    if fallback:
        lookups = resolve_pair(monkeypatch, None)
    else:
        lookups = synthetic_resolver(monkeypatch, {"example.org": [address, "127.0.0.1"]})
    stream = Mock()
    stream.start_tls.return_value = stream
    stream.get_extra_info.return_value = None
    stream.read.return_value = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok"
    dial = Mock(return_value=stream)
    if fallback:
        dial.side_effect = [httpcore.ConnectError("unavailable"), stream]
    monkeypatch.setattr(httpcore.SyncBackend, "connect_tcp", dial)
    budget = service.http_budget("manual")
    if address == "127.0.0.1":
        with pytest.raises(DomainError) as refused:
            network.fetch_public_get(URL, budget=budget, maximum=2)
        assert refused.value.code == "private_url"
        dial.assert_not_called()
    else:
        assert network.fetch_public_get(URL, budget=budget, maximum=2).content == b"ok"
        assert dial.call_count == (2 if fallback else 1)
        assert dial.call_args.args[:3] == (address, 443, 8)
        tls = stream.start_tls.call_args.kwargs
        assert tls["server_hostname"] == "example.org" and tls["ssl_context"].check_hostname
    assert lookups == ["example.org"]
    assert budget.requests == len(budget.responses) == 1
