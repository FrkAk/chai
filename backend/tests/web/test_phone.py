"""The second door for a phone: where it opens, what it refuses and how it ends.

Its listeners are real and stay on 127.0.0.1: the networks are invented.
"""

import socket
import ssl
import sys
from contextlib import contextmanager
from datetime import datetime, timedelta
from ipaddress import ip_network
from pathlib import Path
from subprocess import CompletedProcess, TimeoutExpired
from types import SimpleNamespace

import httpx
import ifaddr
import pytest
from cryptography import x509

from assistant.test_helper import native, until
from chai.store.operations import open_continuity, seal_continuity
from chai.web import phone
from chai.web.app import create_app
from conftest import PASSWORD

HOME = "192.168.50.0/24 02:00:5e:10:00:01"
CAFE = "192.168.50.0/24 02:00:5e:10:00:99"
PHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X)"


@pytest.fixture
def here(monkeypatch):
    """The networks this computer is in, for a test to change."""
    found = [(HOME, "127.0.0.1")]
    monkeypatch.setattr(phone, "networks", lambda: list(found))
    monkeypatch.setattr(phone, "PRIVATE", [*phone.PRIVATE, ip_network("127.0.0.0/8")])
    monkeypatch.setattr(phone, "LOOK_SECONDS", 0.05)
    monkeypatch.setattr(phone, "in_container", lambda: False)
    return found


@contextmanager
def running(app, owner_session):
    """The browser at a computer whose chai runs as a native start runs it."""
    cookie, csrf = owner_session
    with (
        native(app, "off") as url,
        httpx.Client(
            base_url=url + "/api/v1",
            cookies={app.state.auth.cookie: cookie},
            headers={"X-CSRF-Token": csrf, "Origin": url},
            trust_env=False,
        ) as http,
    ):
        yield http


@pytest.fixture
def computer(app, here, owner_session):
    with running(app, owner_session) as http:
        yield http


def choose(computer, network):
    """Press the switch and return what Settings then shows."""
    return computer.patch("/phone", json={"network": network}).raise_for_status().json()


def through(url, **options):
    """A phone's browser whose person went past the warning."""
    return httpx.Client(base_url=url, verify=False, trust_env=False, **options)


@contextmanager
def sign_in(computer, url):
    """A phone signed in at ``url`` with a code of the computer."""
    code = computer.post("/devices/code").json()["code"]
    with through(url, headers={"User-Agent": PHONE, "Origin": url}) as browser:
        browser.post("/api/v1/auth/device", json={"code": code}).raise_for_status()
        session = browser.get("/api/v1/auth/session").json()
        browser.headers["X-CSRF-Token"] = session["csrf_token"]
        yield browser


def reached(url):
    """Whether anything answers at ``url``."""
    try:
        with through(url) as browser:
            return browser.get("/health").status_code == 200
    except httpx.TransportError:
        return False


def test_one_press_opens_chai_and_a_code_signs_the_phone_in(app, computer):
    before = computer.get("/phone").json()
    (network,) = before["networks"]
    assert before["on"] is False and network["url"] is None
    assert not app.state.workspace.phone.file.exists()

    (network,) = choose(computer, network["network"])["networks"]
    assert network["confirmed"] and not network["by_address"] and network["problem"] is None
    with sign_in(computer, network["url"]) as browser:
        (cookie,) = browser.cookies.jar
        assert cookie.secure
        assert browser.get("/api/v1/jobs").status_code == 200
        wish = {"title": "Synthetic analyst", "posting": "Model data."}
        assert browser.post("/api/v1/jobs", json=wish).status_code == 200
    assert app.state.workspace.phone.file.stat().st_mode & 0o777 == 0o600
    with pytest.raises(httpx.TransportError):
        httpx.get(network["url"].replace("https", "http") + "/health", trust_env=False)


@pytest.mark.parametrize(
    ("path", "headers", "answer"),
    [
        ("/", {}, 200),
        ("/health", {}, 200),
        ("/", {"Host": "chai.example.org"}, (421, "host")),
        ("/health", {"Host": "127.0.0.1"}, (421, "host")),
        ("/api/v1/jobs", {"Origin": "https://example.org"}, (403, "csrf")),
        ("/api/v1/jobs", {"Authorization": "KEY"}, (403, "at_computer")),
        ("/api/v1/backup", {"X-Operational-Token": "TICKET"}, (403, "at_computer")),
        ("/mcp", {}, (403, "at_computer")),
        ("/mcp/", {"Authorization": "KEY"}, (403, "at_computer")),
        ("/api/openapi.json", {}, (403, "at_computer")),
        ("/api/docs", {}, (403, "at_computer")),
        ("/redoc", {}, (403, "at_computer")),
        ("/start/synthetic", {}, (403, "at_computer")),
        ("/api/v1/auth/demo", {}, (403, "at_computer")),
        ("/api/v1/phone", {}, (403, "at_computer")),
    ],
)
def test_the_door_serves_the_page_and_nothing_else(
    app, computer, owner_token, path, headers, answer
):
    url = choose(computer, HOME)["networks"][0]["url"]
    real = {
        "KEY": owner_token["headers"]["Authorization"],
        "TICKET": app.state.auth.operation_ticket("backup"),
    }
    headers = {name: real.get(value, value) for name, value in headers.items()}
    with sign_in(computer, url) as browser:
        got = browser.get(path, headers={"Origin": url} | headers)
    if answer == 200:
        assert got.status_code == 200
    else:
        assert (got.status_code, got.json()["error"]["code"]) == answer


def test_the_password_does_not_work_at_the_door(computer):
    url = choose(computer, HOME)["networks"][0]["url"]
    with through(url) as browser:
        for path in ("login", "login/", "setup"):
            refused = browser.post(f"/api/v1/auth/{path}", json={"password": PASSWORD})
            assert refused.json()["error"]["code"] == "at_computer"


def test_a_sender_from_the_internet_is_refused(computer, monkeypatch):
    url = choose(computer, HOME)["networks"][0]["url"]
    monkeypatch.setattr(phone, "PRIVATE", [ip_network("192.168.0.0/16")])
    with through(url) as browser:
        assert browser.get("/").status_code == 403


def test_the_door_follows_the_confirmed_networks_by_itself(app, computer, here):
    url = choose(computer, HOME)["networks"][0]["url"]
    writes = "SELECT (SELECT count(*) FROM events),(SELECT max(updated_at) FROM settings)"
    before = app.state.workspace.db.one(writes)
    # The same addresses behind another router are another network.
    here[:] = [(CAFE, "127.0.0.1")]
    until(lambda: not reached(url))
    state = computer.get("/phone").json()
    assert state["on"] and not state["networks"][0]["confirmed"]
    # No network at all, then the Wi-Fi comes back.
    here.clear()
    assert computer.get("/phone").json() == {"on": True, "networks": []}
    here[:] = [(HOME, "127.0.0.1")]
    until(lambda: reached(url))
    assert app.state.workspace.db.one(writes) == before

    here[:] = [(CAFE, "127.0.0.1")]
    until(lambda: not reached(url))
    assert choose(computer, CAFE)["networks"][0]["url"]
    here.clear()
    until(lambda: not reached(url))
    here[:] = [(HOME, "127.0.0.1")]
    until(lambda: reached(url))


def test_a_press_confirms_only_the_network_the_person_saw(computer, here):
    here[:] = [(CAFE, "127.0.0.1")]
    refused = computer.patch("/phone", json={"network": HOME})
    assert (refused.status_code, refused.json()["error"]["code"]) == (409, "conflict")
    assert computer.get("/phone").json()["on"] is False


def test_only_the_browser_at_the_computer_has_the_switch(app, computer, token):
    url = choose(computer, HOME)["networks"][0]["url"]
    key = token(kind="owner")["headers"]
    with httpx.Client(base_url=computer.base_url, trust_env=False) as script:
        for answer in (
            script.get("/phone", headers=key),
            script.patch("/phone", json={"network": None}, headers=key),
            computer.patch("/phone", json={"network": None}, headers=key),
            computer.patch("/phone", json={"network": None}, headers={"X-Forwarded-For": "::1"}),
        ):
            assert answer.status_code == 403
    with sign_in(computer, url) as browser:
        answer = browser.patch("/api/v1/phone", json={"network": None})
        assert answer.json()["error"]["code"] == "at_computer"
    assert reached(url)


def test_switching_off_cuts_open_connections_and_forgets_every_network(app, computer):
    url = httpx.URL(choose(computer, HOME)["networks"][0]["url"])
    context = ssl._create_unverified_context()
    with (
        # Shorter than the time after which chai ends an idle connection by itself.
        socket.create_connection((url.host, url.port), timeout=2) as plain,
        context.wrap_socket(plain) as line,
    ):
        line.sendall(f"GET /health HTTP/1.1\r\nHost: {url.netloc.decode()}\r\n\r\n".encode())
        assert line.recv(9) == b"HTTP/1.1 "
        state = choose(computer, None)
        assert state["on"] is False and not state["networks"][0]["confirmed"]
        while line.recv(4096):
            pass  # what was on its way, then the end
    assert not reached(str(url))
    assert computer.get("/auth/session").json()["authenticated"]


def test_a_restart_opens_the_same_networks_with_the_same_certificate(
    app, here, owner_session, monkeypatch
):
    left = []

    def seal(db):
        """The end of the service, which still sees what is open."""
        left.append(dict(door.listeners))
        seal_continuity(db)

    monkeypatch.setattr("chai.web.app.seal_continuity", seal)
    with running(app, owner_session) as computer:
        url = choose(computer, HOME)["networks"][0]["url"]
        door = app.state.workspace.phone
        kept = door.file.read_bytes()
    # The door closes before the workspace does.
    assert left == [{}] and not reached(url)
    again = create_app(app.state.workspace.db.path, start_worker=False)
    with running(again, owner_session) as computer:
        until(lambda: computer.get("/phone").json()["networks"][0]["url"])
        assert again.state.workspace.phone.file.read_bytes() == kept


def test_a_restore_closes_the_door_and_a_backup_names_no_network(app, computer, monkeypatch):
    monkeypatch.setattr(phone, "LOOK_SECONDS", 60)
    url = choose(computer, HOME)["networks"][0]["url"]
    with sign_in(computer, url) as browser:
        backup = computer.get("/backup").content
        assert HOME.encode() not in backup and b"PRIVATE KEY" not in backup
        computer.post("/backup/restore", content=backup).raise_for_status()
        with pytest.raises(httpx.TransportError):
            browser.get("/health")
    assert phone.confirmed(app.state.workspace) == []


def test_a_copy_without_its_marker_opens_nothing(app):
    workspace = app.state.workspace
    workspace.set_settings("phone", {"networks": [HOME]})
    workspace.set_settings("continuity", {"digest": "synthetic"})
    open_continuity(workspace.db)
    assert phone.confirmed(workspace) == []


def test_a_door_that_cannot_open_leaves_chai_alone_and_tries_again(computer, monkeypatch, caplog):
    def full(path):
        """A disk without room for the certificate."""
        raise OSError("No space left on device")

    with monkeypatch.context() as patch:
        patch.setattr(phone, "certificate", full)
        (network,) = choose(computer, HOME)["networks"]
        assert network["confirmed"] and network["url"] is None
        assert network["problem"] == "Chai could not open this address. It tries again."
        computer.get("/phone").raise_for_status()
        assert caplog.text.count("No space left") == 1
        assert computer.get("/jobs").status_code == 200
    until(lambda: computer.get("/phone").json()["networks"][0]["url"])


def test_networks_that_cannot_be_read_close_the_door(computer, monkeypatch):
    url = choose(computer, HOME)["networks"][0]["url"]

    def unreadable():
        """A system that does not tell its addresses."""
        raise OSError

    with monkeypatch.context() as patch:
        patch.setattr(phone, "networks", unreadable)
        until(lambda: not reached(url))
        assert computer.get("/jobs").status_code == 200
    until(lambda: reached(url))

    def broken():
        """A fault nobody expects."""
        raise RuntimeError

    monkeypatch.setattr(phone, "networks", broken)
    until(lambda: not reached(url))


def test_slow_strangers_do_not_take_the_computers_place(app, computer):
    url = httpx.URL(choose(computer, HOME)["networks"][0]["url"])
    app.state.device_guard.per_client = 1000
    context, lines = ssl._create_unverified_context(), []
    try:
        for _ in range(30):
            line = context.wrap_socket(socket.create_connection((url.host, url.port), timeout=5))
            lines.append(line)
            head = f"POST /api/v1/auth/device HTTP/1.1\r\nHost: {url.netloc.decode()}\r\n"
            line.sendall(
                f"{head}Content-Type: application/json\r\nContent-Length: 9\r\n\r\n".encode()
            )
        # A stop and an update count them like every other request.
        state = app.state.workspace.phone.server.server_state
        until(lambda: len(state.tasks) == 30)
        assert computer.get("/jobs", timeout=5).status_code == 200
    finally:
        for line in lines:
            line.close()


@pytest.mark.parametrize("reason", ["container", "CHAI_PUBLIC_URL", "CHAI_TRUSTED_PROXIES"])
def test_a_chai_that_cannot_have_the_door_says_why(app, here, owner_session, monkeypatch, reason):
    app.state.workspace.set_settings("phone", {"networks": [HOME]})
    if reason == "container":
        monkeypatch.setattr(phone, "in_container", lambda: True)
    else:
        monkeypatch.setenv(reason, "127.0.0.1")
    with running(app, owner_session) as computer:
        assert app.state.workspace.phone is None
        refused = computer.get("/phone")
    assert (refused.status_code, refused.json()["error"]["code"]) == (409, "phone")


def test_a_certificate_is_renewed_in_time_and_signs_nothing_else(tmp_path, monkeypatch):
    path = tmp_path / "phone.pem"
    phone.certificate(path)
    first = path.read_bytes()
    made = x509.load_pem_x509_certificate(first)
    assert not made.extensions.get_extension_for_class(x509.BasicConstraints).value.ca
    assert made.not_valid_after_utc - made.not_valid_before_utc < timedelta(days=825)

    class Later(datetime):
        """The clock ``days`` from now."""

        days = 760

        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + timedelta(days=cls.days)

    monkeypatch.setattr(phone, "datetime", Later)
    phone.certificate(path)
    assert path.read_bytes() == first
    Later.days = 780
    phone.certificate(path)
    assert path.read_bytes() != first
    # A key that others could read is replaced.
    second = path.read_bytes()
    path.chmod(0o644)
    phone.certificate(path)
    assert path.read_bytes() != second and path.stat().st_mode & 0o777 == 0o600


# --- How a network is recognized --------------------------------------------------------------

ROUTE = (
    "Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\tMTU\tWindow\tIRTT\n"
    "tun0\t00000000\t00000000\t0001\t0\t0\t50\t00000000\t0\t0\t0\n"
    "wlan0\t00000000\t0132A8C0\t0003\t0\t0\t600\t00000000\t0\t0\t0\n"
    "eth0\t00000000\t0100000A\t0003\t0\t0\t700\t00000000\t0\t0\t0\n"
    "wlan0\t0032A8C0\t00000000\t0001\t0\t0\t600\t00FFFFFF\t0\t0\t0\n"
)
ARP = (
    "IP address       HW type     Flags       HW address            Mask     Device\n"
    "192.168.50.1     0x1         0x2         02:00:5e:10:00:01     *        wlan0\n"
    "10.0.0.1         0x1         0x0         00:00:00:00:00:00     *        eth0\n"
)
NETSTAT = """Routing tables

Internet:
Destination        Gateway            Flags               Netif Expire
default            link#20            UCSg                utun3
default            192.168.50.1       UGScIg                en0
default            10.0.0.1           UGScIg                en5
127                127.0.0.1          UCS                   lo0
"""
MAC_ARP = """? (192.168.50.1) at 2:0:5e:10:0:1 on en0 ifscope [ethernet]
? (10.0.0.1) at (incomplete) on en5 ifscope [ethernet]
"""


@pytest.mark.skipif(sys.byteorder != "little", reason="the table holds the computer's own order")
def test_linux_tells_the_router_of_each_interface(monkeypatch):
    tables = {"/proc/net/route": ROUTE, "/proc/net/arp": ARP}
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(Path, "read_text", lambda path: tables[str(path)])
    assert phone.routers() == {"wlan0": "02:00:5e:10:00:01", "eth0": None}


def test_a_mac_tells_the_router_of_each_interface(monkeypatch):
    answers = {"/usr/sbin/netstat": NETSTAT, "/usr/sbin/arp": MAC_ARP}
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(
        phone, "run", lambda command, **_: CompletedProcess(command, 0, answers[command[0]])
    )
    assert phone.routers() == {"en0": "2:0:5e:10:0:1", "en5": None}

    def slow(command, timeout, **_):
        """A program that gives no answer in time."""
        raise TimeoutExpired(command, timeout)

    monkeypatch.setattr(phone, "run", slow)
    assert phone.routers() == {}


def test_only_private_ipv4_networks_are_offered(monkeypatch):
    def adapter(name, *ips):
        """An interface with addresses, each with its prefix."""
        return SimpleNamespace(
            name=name,
            ips=[
                SimpleNamespace(ip=ip, network_prefix=size, is_IPv4=isinstance(ip, str))
                for ip, size in ips
            ],
        )

    monkeypatch.setattr(
        ifaddr,
        "get_adapters",
        lambda: [
            adapter("lo", ("127.0.0.1", 8)),
            adapter("tailscale0", ("100.101.102.103", 32)),
            adapter("wlan0", ("192.168.50.20", 24), (("fd00::1", 0, 0), 64)),
            adapter("wlan0:1", ("192.168.50.21", 24)),
            adapter("eth0", ("10.0.0.20", 24)),
            adapter("eth1", ("203.0.113.9", 24)),
            adapter("usb0", ("169.254.7.7", 16)),
            adapter("docker0", ("172.17.0.1", 16)),
        ],
    )
    monkeypatch.setattr(phone, "routers", lambda: {"wlan0": "02:00:5e:10:00:01", "eth0": None})
    monkeypatch.setattr(Path, "exists", lambda path: str(path) == "/sys/class/net/docker0/bridge")
    assert phone.networks() == [
        (HOME, "192.168.50.20"),
        (HOME, "192.168.50.21"),
        ("100.101.102.103", "100.101.102.103"),
    ]
