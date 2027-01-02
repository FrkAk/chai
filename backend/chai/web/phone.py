"""The second door: chai for a phone over HTTPS, only in networks the person confirmed."""

import asyncio
import errno
import ipaddress
import logging
import os
import re
import socket
import struct
import sys
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from subprocess import SubprocessError, run

import segno
import uvicorn
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from uvicorn.protocols.http.h11_impl import H11Protocol

from ..common import encode, now
from ..errors import DomainError, conflict
from ..store import events
from ..store.operations import SET_SETTING, read_private, withdrawal, write_private
from .installation import in_container, local

LOG = logging.getLogger(__name__)
# Home and office networks, and the range that Tailscale and Meshnet use.
PRIVATE = [
    ipaddress.ip_network(one)
    for one in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10")
]
LOOK_SECONDS = 5
# How long chai waits for a phone that sends and takes nearly nothing.
PATIENCE = 10


def private(address):
    """Whether an address belongs to a private network, never to the internet."""
    return any(ipaddress.ip_address(address) in network for network in PRIVATE)


def routers():
    """The router's hardware address by network interface, None while it is not known."""
    gateways, known = {}, {}
    if sys.platform == "darwin":
        try:
            # `route` names only one default, which a VPN takes over.
            routes, neighbors = (
                run(command, capture_output=True, check=True, text=True, timeout=2).stdout
                for command in (
                    ["/usr/sbin/netstat", "-rn", "-f", "inet"],
                    ["/usr/sbin/arp", "-an"],
                )
            )
        except OSError, SubprocessError:
            return {}
        for address, name in re.findall(r"^default +([\d.]+) +\S+ +(\S+)", routes, re.MULTILINE):
            gateways.setdefault(name, address)
        for address, hardware, name in re.findall(r"\((\S+)\) at ([\da-f:]+) on (\S+)", neighbors):
            known[name, address] = hardware
    else:
        for line in Path("/proc/net/route").read_text().splitlines()[1:]:
            name, to, via, flags, _, _, _, mask, *_ = line.split()
            if int(to, 16) == int(mask, 16) == 0 and int(flags, 16) & 2:
                address = ipaddress.ip_address(int(via, 16).to_bytes(4, sys.byteorder))
                gateways.setdefault(name, str(address))
        for line in Path("/proc/net/arp").read_text().splitlines()[1:]:
            address, _, flags, hardware, _, name = line.split()
            if int(flags, 16) & 2:
                known[name, address] = hardware
    return {name: known.get((name, address)) for name, address in gateways.items()}


def networks():
    """This computer's private networks as (network, address, card), those with a router first.

    A network is its address range with its router. Without a router it is only the address,
    which another network can give this computer too.
    """
    # On Linux this import starts ldconfig once, so it waits until the switch is used.
    from ifaddr import get_adapters

    known, found = routers(), []
    for adapter in get_adapters():
        name = adapter.name.partition(":")[0]
        for ip in adapter.ips:
            if not ip.is_IPv4 or not private(ip.ip):
                continue
            if name in known:
                if known[name]:
                    area = ipaddress.ip_network(f"{ip.ip}/{ip.network_prefix}", strict=False)
                    found.append((f"{area} {known[name]}", ip.ip, name))
            elif not Path(f"/sys/class/net/{name}/bridge").exists():
                # A bridge without a router leads to containers on this computer.
                found.append((ip.ip, ip.ip, name))
    return sorted(found, key=lambda one: one[0] == one[1])


def certificate(path):
    """Make the file with the key and the certificate, or renew it before it ends.

    A phone asks its person again after a renewal. iPhones take no more than 825 days.
    """
    stamp = datetime.now(UTC)
    try:
        current = x509.load_pem_x509_certificate(read_private(path) or b"")
        if current.not_valid_after_utc > stamp + timedelta(days=30):
            return
    except FileNotFoundError, ValueError:
        pass
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Chai")])
    made = (
        x509.CertificateBuilder(name, name, key.public_key(), x509.random_serial_number())
        .not_valid_before(stamp - timedelta(days=1))
        .not_valid_after(stamp + timedelta(days=800))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("chai")]), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .sign(key, hashes.SHA256())
    )
    secret = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    write_private(path, secret + made.public_bytes(serialization.Encoding.PEM))


def check(request):
    """Refuse what the second door does not serve, before chai looks at the request."""
    headers, path = request.headers, request.scope["path"]
    address, port = request.scope["server"]
    host = f"{address}:{port}"
    if headers.getlist("host") != [host]:
        raise DomainError(421, "host", f"Chai answers at https://{host} here.")
    if any(origin != f"https://{host}" for origin in headers.getlist("origin")):
        raise DomainError(403, "csrf", "This request came from another site.")
    if (
        not private(request.client.host)
        or "authorization" in headers
        or "x-operational-token" in headers
        # A phone cannot prove whose computer answers, so it signs in only with a code.
        or path.rstrip("/").removeprefix("/api/v1/auth/") in ("login", "setup", "demo")
        or not (path in ("/", "/health") or path.startswith(("/assets/", "/api/v1/")))
    ):
        raise DomainError(403, "at_computer", "This works only on the computer chai runs on.")


class Entrance(socket.socket):
    """The socket of one listener. It answers only computers in the network of its card."""

    def __init__(self, address, port, card):
        """Take the address, or raise OSError."""
        super().__init__(socket.AF_INET, socket.SOCK_STREAM)
        self.card, self.taken = card, []
        try:
            self.number = socket.if_nametoindex(card)
            # Without this, another network that the computer is in reaches the address too.
            if sys.platform == "darwin":
                # IP_BOUND_IF, which Python does not name: answers leave only by this card.
                self.setsockopt(socket.IPPROTO_IP, 25, self.number)
            else:
                self.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, card.encode())
            self.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.bind((address, port))
            # Two programs can bind a port that is free. Only this refuses the second one.
            self.listen()
        except OSError:
            self.close()
            raise

    def lost(self):
        """Whether its card is gone. One that comes back has the same name but another number."""
        try:
            return socket.if_nametoindex(self.card) != self.number
        except OSError:
            return True

    def accept(self):
        """Hang up at once while 64 others are open: chai may open only so many files.

        Counted here, because a protocol does not see who never ends the TLS handshake. After
        this error asyncio goes on with the next connection.
        """
        connection, sender = super().accept()
        self.taken = [one for one in self.taken if one.fileno() != -1]
        if len(self.taken) >= 64:
            connection.close()
            raise ConnectionAbortedError
        self.taken.append(connection)
        return connection, sender

    def drop(self):
        """Let every connection end with a reset: the system forgets what still waits to be sent."""
        for one in self.taken:
            # macOS refuses this for a connection that the phone has ended. Others still need it.
            with suppress(OSError):
                one.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))


class Line(H11Protocol):
    """A connection of a phone. It ends when chai waits for the phone and hardly anything comes."""

    def __init__(self, **options):
        """Take uvicorn's own options. What a phone asks for is not in the access log."""
        super().__init__(**options)
        self.access_log = False
        self.seen, self.moved, self.still = None, 0, 0

    def connection_made(self, transport):
        """Begin to look."""
        super().connection_made(transport)
        self._look()

    def connection_lost(self, exc):
        """End the look."""
        self.timer.cancel()
        super().connection_lost(exc)

    def data_received(self, data):
        """Count what the phone sends."""
        self.moved += len(data)
        super().data_received(data)

    def resume_writing(self):
        """The phone took most of what waited for it."""
        self.moved += 20_000
        super().resume_writing()

    def _look(self):
        """Hang up when the same thing waited for the phone all the time and under 20 kB moved.

        Of an answer chai sees only now and then that some 400 kB are gone, and not when the
        last of it is. So a phone has six times as long to take one.
        """
        cycle = self.cycle
        waits = (
            cycle is None
            or cycle.response_complete
            or self.flow.write_paused
            or (cycle.more_body and not self.flow.read_paused)
        )
        same = waits and self.seen == (cycle,) and self.moved < 20_000
        self.still = self.still + 1 if same else 0
        if self.still >= (6 if cycle and cycle.response_started else 1):
            return self.transport.abort()
        self.seen, self.moved = (cycle,) if waits else None, 0
        self.timer = self.loop.call_later(PATIENCE, self._look)


class Door:
    """The listeners for phones, beside the one on 127.0.0.1 and with the same life."""

    def __init__(self, server):
        """Start to look. ``server`` is the running uvicorn server."""
        self.server = server
        self.workspace = server.config.app.state.workspace
        self.file = self.workspace.db.path.with_suffix(".phone.pem")
        self.port = server.servers[0].sockets[0].getsockname()[1]
        self.listeners, self.problems, self.fault = {}, {}, None
        # Chai answers 24 requests at once. Strangers in the network cannot take them all.
        self.slots = asyncio.Semaphore(12)
        self.lock = asyncio.Lock()
        self.loop = asyncio.get_running_loop()
        self.watch = self.loop.create_task(self._watch())

    async def _watch(self):
        """Look again and again: a Wi-Fi can come later than chai. The door ends with this."""
        try:
            while True:
                await self.look()
                await asyncio.sleep(LOOK_SECONDS)
        finally:
            async with self.lock:
                for place in list(self.listeners):
                    self._close(place)

    async def stop(self):
        """Close for good, before the workspace closes."""
        self.watch.cancel()
        await asyncio.gather(self.watch, return_exceptions=True)

    async def look(self, switch=False):
        """Open in the confirmed networks and close elsewhere. Return the networks of now.

        ``switch`` reads the networks even while none is confirmed.
        """
        async with self.lock:
            fault = None
            try:
                found, chosen = await asyncio.to_thread(self._read, switch)
            except Exception as error:  # noqa: BLE001 - whatever it is, close and try again
                found, chosen = [], []
                fault = "Chai could not look at the networks of this computer. It tries again."
                if not self.fault:
                    LOG.warning("Could not read the networks for phones (%s).", reason(error))
            self.fault = fault
            # Two cards in one network: Linux takes a packet for either address on both.
            wanted = {
                (address, card)
                for network, address, _ in found
                for other, _, card in found
                if network == other and network in chosen
            }
            if self.watch.done():
                wanted = set()
            for place, (_, entrance) in list(self.listeners.items()):
                if place not in wanted or entrance.lost():
                    self._close(place)
            problems = {}
            for place in wanted - self.listeners.keys():
                try:
                    await self._open(*place)
                except Exception as error:  # noqa: BLE001 - whatever it is, try again
                    problems[place] = "Chai could not open this address. It tries again."
                    if place not in self.problems:
                        LOG.warning("Could not open chai for phones (%s).", reason(error))
            self.problems = problems
            return found

    def _read(self, switch):
        """The networks of now and the confirmed ones, in a thread."""
        chosen = confirmed(self.workspace)
        return networks() if chosen or switch else [], chosen

    async def _open(self, address, card):
        """Listen with TLS on one address, at chai's own port or the next free one."""
        await asyncio.to_thread(certificate, self.file)
        config = uvicorn.Config(
            self._app,
            interface="asgi3",
            ssl_certfile=self.file,
            log_config=None,
            proxy_headers=False,
            ws="none",
        )
        config.load()
        # The shared state lets a stop and an update count these requests too.
        protocol = partial(
            Line,
            config=config,
            server_state=self.server.server_state,
            app_state=self.server.lifespan.state,
        )
        for port in range(self.port, min(self.port + 10, 65536)):
            try:
                entrance = Entrance(address, port, card)
                listener = await self.loop.create_server(
                    protocol,
                    sock=entrance,
                    ssl=config.ssl,
                    ssl_handshake_timeout=PATIENCE,
                    ssl_shutdown_timeout=6 * PATIENCE,
                    start_serving=False,
                )
                # Before the wait: a stop that comes during it closes what is in the list.
                self.listeners[address, card] = listener, entrance
                await listener.start_serving()
                return
            except OSError as error:
                if error.errno != errno.EADDRINUSE:
                    raise
        raise OSError(errno.EADDRINUSE, "These ports are in use.")

    def _close(self, place):
        """Take no new connection and cut the open ones, also in the middle of a file."""
        listener, entrance = self.listeners.pop(place)
        for step in (listener.close, entrance.drop, listener.abort_clients):
            try:
                step()
            except Exception as error:  # noqa: BLE001 - the next steps and places must still end
                LOG.warning("Could not end all of the door for phones (%s).", reason(error))

    async def _app(self, scope, receive, send):
        """Mark the request as a phone's. Nothing a phone sends can set or remove the mark."""
        async with self.slots:
            await self.server.config.app({**scope, "phone": True}, receive, send)

    def url(self, address, card):
        """Where a phone finds chai at this address, while it is open."""
        if place := self.listeners.get((address, card)):
            return f"https://{address}:{place[1].getsockname()[1]}"


def reason(error):
    """What the log says of a fault. The text of an error can name an address."""
    return getattr(error, "strerror", None) or type(error).__name__


def confirmed(ws):
    """The networks the person opened chai in. None means that the switch is off."""
    return ws.get_settings("phone")["data"].get("networks", [])


def unavailable():
    """Why this chai cannot have the second door, or None."""
    if in_container():
        return "Chai runs in a container. To open it on your phone, run it outside."
    if os.getenv("CHAI_PUBLIC_URL") or os.getenv("CHAI_TRUSTED_PROXIES"):
        return "Other devices already reach chai at the address you set when you started it."


def status(ws, request):
    """The switch with the networks this computer is in now."""
    if sentence := unavailable():
        raise DomainError(409, "phone", sentence)
    if not ws.phone or not local(ws, request):
        raise DomainError(403, "phone", "Open chai directly on the computer running it.")
    door = ws.phone
    found = asyncio.run_coroutine_threadsafe(door.look(switch=True), door.loop).result(timeout=20)
    chosen = confirmed(ws)
    return {
        "on": bool(chosen),
        "problem": door.fault,
        "networks": [
            {
                "network": network,
                "address": address,
                "interface": card if network == address else None,
                "confirmed": network in chosen,
                "url": door.url(address, card),
                "problem": door.problems.get((address, card)),
            }
            for network, address, card in found
        ],
    }


def qr_codes(ws, code):
    """A picture for each address where chai is open now, which signs in the phone that scans it."""
    return {
        url: segno.make(f"{url}/#code={code}", micro=False).svg_data_uri(
            omitsize=True, light="#fff"
        )
        for place in (list(ws.phone.listeners) if ws.phone else [])
        if (url := ws.phone.url(*place))
    }


def choose(ws, request, network):
    """Confirm the network the person saw, or turn the switch off and forget all of them."""
    seen = [one["network"] for one in status(ws, request)["networks"]]
    if network and network not in seen:
        conflict("This computer is in another network now. Check it and try again.")
    with withdrawal(ws.db), ws.db.transaction() as conn:
        chosen = sorted({*confirmed(ws), network}) if network else []
        conn.execute(SET_SETTING, ("phone", encode({"networks": chosen}), now()))
        events.record(conn, "phone_opened" if network else "phone_closed", ("settings", "phone"))
    return status(ws, request)
