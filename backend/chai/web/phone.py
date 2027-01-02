"""The second door: chai for a phone over HTTPS, only in networks the person confirmed."""

import asyncio
import errno
import ipaddress
import logging
import os
import re
import sqlite3
import sys
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from subprocess import SubprocessError, run

import uvicorn
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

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
    """This computer's private networks as (network, address), those with a router first.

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
                    found.append((f"{area} {known[name]}", ip.ip))
            elif not Path(f"/sys/class/net/{name}/bridge").exists():
                # A bridge without a router leads to containers on this computer.
                found.append((ip.ip, ip.ip))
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


class Door:
    """The listeners for phones, beside the one on 127.0.0.1 and with the same life."""

    def __init__(self, server):
        """Start to look. ``server`` is the running uvicorn server."""
        self.server = server
        self.workspace = server.config.app.state.workspace
        self.file = self.workspace.db.path.with_suffix(".phone.pem")
        self.port = server.servers[0].sockets[0].getsockname()[1]
        self.listeners, self.problems = {}, {}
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
                for address in list(self.listeners):
                    self._close(address)

    async def stop(self):
        """Close for good, before the workspace closes."""
        self.watch.cancel()
        await asyncio.gather(self.watch, return_exceptions=True)

    async def look(self, switch=False):
        """Open in the confirmed networks and close elsewhere. Return the networks of now.

        ``switch`` reads the networks even while none is confirmed.
        """
        async with self.lock:
            try:
                found, chosen = await asyncio.to_thread(self._read, switch)
            except OSError, ValueError, sqlite3.Error:
                found, chosen = [], []
            wanted = {address for network, address in found if network in chosen}
            if self.watch.done():
                wanted = set()
            for address in self.listeners.keys() - wanted:
                self._close(address)
            problems = {}
            for address in wanted - self.listeners.keys():
                try:
                    await self._open(address)
                except OSError as error:
                    problems[address] = "Chai could not open this address. It tries again."
                    if address not in self.problems:
                        LOG.warning("Could not open chai for phones: %s", error)
            self.problems = problems
            return found

    def _read(self, switch):
        """The networks of now and the confirmed ones, in a thread."""
        chosen = confirmed(self.workspace)
        return networks() if chosen or switch else [], chosen

    async def _open(self, address):
        """Listen with TLS on one address, at chai's own port or the next free one."""
        await asyncio.to_thread(certificate, self.file)
        config = uvicorn.Config(
            self._app,
            interface="asgi3",
            ssl_certfile=self.file,
            log_config=None,
            access_log=False,
            proxy_headers=False,
            ws="none",
        )
        config.load()
        # The shared state lets a stop and an update count these requests too.
        protocol = partial(
            config.http_protocol_class,
            config=config,
            server_state=self.server.server_state,
            app_state=self.server.lifespan.state,
        )
        for port in range(self.port, min(self.port + 10, 65536)):
            try:
                self.listeners[address] = await self.loop.create_server(
                    protocol, address, port, ssl=config.ssl, ssl_handshake_timeout=10
                )
                return
            except OSError as error:
                if error.errno != errno.EADDRINUSE:
                    raise
        raise OSError(errno.EADDRINUSE, "These ports are in use.")

    def _close(self, address):
        """Take no new connection and cut the open ones."""
        listener = self.listeners.pop(address)
        listener.close()
        listener.close_clients()

    async def _app(self, scope, receive, send):
        """Mark the request as a phone's. Nothing a phone sends can set or remove the mark."""
        async with self.slots:
            await self.server.config.app({**scope, "phone": True}, receive, send)

    def url(self, address):
        """Where a phone finds chai at this address, while it is open."""
        if listener := self.listeners.get(address):
            return f"https://{address}:{listener.sockets[0].getsockname()[1]}"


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
        "networks": [
            {
                "network": network,
                "address": address,
                "by_address": network == address,
                "confirmed": network in chosen,
                "url": door.url(address),
                "problem": door.problems.get(address),
            }
            for network, address in found
        ],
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
