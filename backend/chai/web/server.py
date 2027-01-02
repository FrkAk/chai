"""The HTTP server of a native start and the proxies it trusts."""

import asyncio
import ipaddress
import logging
import os

import uvicorn

from ..assistant.helper import Helper, clean_runs
from .awake import Awake
from .phone import Door, unavailable


def trusted_proxies(value):
    """Parse comma-separated proxy IPs/CIDRs; an empty value trusts no proxy."""
    entries = []
    for entry in (item.strip() for item in (value or "").split(",")):
        if not entry:
            continue
        try:
            network = ipaddress.ip_network(entry, strict=False)
        except ValueError:
            raise SystemExit(
                f"CHAI_TRUSTED_PROXIES must list IP addresses or CIDR ranges, not {entry!r}."
            ) from None
        entries.append(str(network) if "/" in entry else str(network.network_address))
    return entries


def proxy_options(value):
    """Uvicorn settings that accept forwarded client addresses only from trusted proxies."""
    entries = trusted_proxies(value)
    if not entries:
        return {"proxy_headers": False, "forwarded_allow_ips": ""}
    return {"proxy_headers": True, "forwarded_allow_ips": ",".join(entries)}


class Server(uvicorn.Server):
    """The server of a native start, with the door for phones, what keeps the computer
    awake and chai's helper unless CHAI_AI_HELPER is off."""

    async def startup(self, sockets=None):
        """Start the helper once this server, and no other program, holds the port."""
        await super().startup(sockets)
        if not self.started:
            return
        clean_runs()
        if not self.should_exit and not unavailable():
            self.config.app.state.workspace.phone = Door(self)
        if not self.should_exit:
            self.config.app.state.workspace.awake = Awake(self.config.app.state.workspace)
        if not self.should_exit and os.environ.get("CHAI_AI_HELPER", "on") != "off":
            workspace = self.config.app.state.workspace
            workspace.helper = Helper(workspace)
            workspace.helper.start(*self.servers[0].sockets[0].getsockname()[:2])

    async def shutdown(self, sockets=None):
        """Stop local AI work before waiting for outstanding HTTP requests."""
        if phone := self.config.app.state.workspace.phone:
            await phone.stop()
        if keeper := self.config.app.state.workspace.awake:
            await asyncio.to_thread(keeper.stop)
        if helper := self.config.app.state.workspace.helper:
            helper.stop()
            tasks = [run[-1] for run in (helper.writing, helper.proposing) if run]
            tasks.extend(helper.answers.values())
            if tasks:
                await asyncio.wait(tasks, timeout=3)
            for task in tasks:
                if not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                elif not task.cancelled() and (error := task.exception()):
                    logging.getLogger("chai").error(
                        "The shutdown of an AI run failed (%s).", type(error).__name__
                    )
        await super().shutdown(sockets)
