"""The chai CLI's client of this service's own REST API.

Provider traffic still goes only through the provider gate; this client reaches one
chai at ``CHAI_URL`` (default ``DEFAULT_URL``) with the API token in
``CHAI_TOKEN``. The token is read from the environment only, never written or
printed. Plain HTTP is used only for this machine, so the token never crosses a
network unencrypted. Answers are read with the service's own response models.

A request that fails raises ``Failure`` with the command's exit status:

    2  CHAI_URL cannot be used, or the service refuses requests for its host (421)
    3  chai is not reachable at the URL: no connection, a timeout or not chai's answer
    4  the token is missing, malformed, refused (401) or not allowed this operation (403)
    1  any other refusal or failure the service reports
"""

import ipaddress
import json
import os
from datetime import datetime

import httpx
from pydantic import BaseModel, ValidationError

from .. import __version__
from ..local_address import NAME, PORT, browser_host

FAILED, USAGE, UNREACHABLE, UNAUTHORIZED = 1, 2, 3, 4
DEFAULT_URL = f"http://127.0.0.1:{PORT}"
TOKENS = "Settings › Connections"


class Failure(Exception):
    """Why a command stopped: the message for stderr and the exit status."""

    def __init__(self, message: str, status: int = FAILED, code: str | None = None, details=None):
        """Keep the service's error code and authorization details for command-specific hints."""
        super().__init__(message if code is None else f"{message} [{code}]")
        self.status = status
        self.code = code
        self.details = details


class MissingHome(Failure):
    """A detached server lost the folder with its control socket."""

    def __init__(self, address, pid):
        """Keep the claimed process number separate until the launcher can check it."""
        super().__init__(
            "Chai is still running, but it cannot find its folder. It may have been "
            "moved or deleted. Put the folder back, then type uv run chai stop.",
            UNREACHABLE,
        )
        self.address = address
        self.pid = pid


def loopback(host: str) -> bool:
    """Whether ``host`` names this machine: ``localhost`` or a loopback address."""
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def local_time(timestamp: str) -> str:
    """A timestamp of the service in this machine's time zone, to the minute."""
    return datetime.fromisoformat(timestamp).astimezone().strftime("%Y-%m-%d %H:%M")


def base_url(url: str | None = None) -> httpx.URL:
    """``url``, else ``CHAI_URL``, without a trailing slash.

    The token goes there, so it is parsed as httpx parses it: the host checked is the
    host connected to.
    """
    url = (url or os.environ.get("CHAI_URL", "")).rstrip("/") or DEFAULT_URL
    try:
        parts = httpx.URL(url)
    except httpx.InvalidURL:  # such as a port that is no number or an unclosed IPv6 bracket
        parts = httpx.URL("")
    if (
        parts.scheme not in ("http", "https")
        or not parts.host
        or not 0 < (parts.port or 80) < 65536
    ):
        raise Failure("CHAI_URL must be an http:// or https:// address.", USAGE)
    if parts.userinfo:
        # httpx would send it as Basic credentials in place of the token.
        raise Failure(
            "CHAI_URL must not hold a user name or password; the token goes in CHAI_TOKEN.",
            USAGE,
        )
    if parts.scheme == "http" and parts.host == NAME:
        return parts.copy_with(host="127.0.0.1")  # the system may not know the name
    if parts.scheme == "http" and not loopback(parts.host):
        raise Failure(
            "CHAI_URL must use https:// for another machine; plain http:// is for "
            "localhost and loopback addresses only.",
            USAGE,
        )
    return parts


class Client:
    """Requests to the chai at ``url``, else ``CHAI_URL``; use it in a ``with`` block."""

    def __init__(self, timeout: float = 20, url: str | None = None, token: str | None = None):
        """``token`` replaces ``CHAI_TOKEN`` for chai's helper, which has it from a pipe."""
        self.token = token
        self.address = base_url(url)
        self.url = str(self.address)
        self.http = httpx.Client(
            timeout=httpx.Timeout(timeout, connect=min(timeout, 5)),
            headers={"User-Agent": f"chai/{__version__}"},
            # A proxy from the environment would see the token of a request that
            # never has to leave this machine.
            trust_env=not loopback(self.address.host),
        )

    def __enter__(self):
        """The client, open until the block ends."""
        return self

    def __exit__(self, *exception):
        """Close the connections."""
        self.http.close()

    def page(self) -> str:
        """The address for a browser: with chai's name, unless ``CHAI_URL`` has another host."""
        chosen = os.environ.get("CHAI_URL", "").rstrip("/")
        if chosen and httpx.URL(chosen).host != NAME:
            return self.url
        return str(self.address.copy_with(host=browser_host(self.address.port or 80)))

    def health(self) -> dict | None:
        """The answer of ``/health``, which needs no token; None when nothing listens there.

        A stalled scheduler answers 503 with the same body: chai runs, its checks wait.
        """
        try:
            response = self.http.get(self.url + "/health")
        except httpx.ConnectError:
            return None
        except httpx.TransportError as error:
            raise self._unreachable(error) from None
        body = _json(response)
        if response.status_code == 503 and isinstance(body, dict) and "status" in body:
            if (
                body["status"] == "home_missing"
                and {"version", "worker", "backup", "demo"} <= body.keys()
            ):
                raise MissingHome(self.address, body.get("pid"))
            return body
        return self._answer(response)

    def get[M: BaseModel](self, path: str, model: type[M], params: dict | None = None) -> M:
        """``GET /api/v1<path>`` with the token, read as ``model``."""
        return self._request("GET", path, model, params=params)

    def post[M: BaseModel](self, path: str, model: type[M], body: dict | None = None) -> M:
        """``POST /api/v1<path>`` with the token and ``body`` as JSON, read as ``model``."""
        return self._request("POST", path, model, json=body)

    def _request(self, method, path, model, **content):
        """The answer of one API request with the token, read as ``model``."""
        token = self.token or os.environ.get("CHAI_TOKEN")
        if not token:
            raise Failure(f"Set CHAI_TOKEN to a key from {TOKENS}.", UNAUTHORIZED)
        if not (token.isascii() and token.isprintable() and token == token.strip()):
            raise Failure(
                "CHAI_TOKEN holds a character no key has, such as a line break, "
                f"a space at its end or a non-ASCII letter. Copy it again from {TOKENS}.",
                UNAUTHORIZED,
            )
        try:
            response = self.http.request(
                method,
                self.url + "/api/v1" + path,
                headers={"Authorization": f"Bearer {token}"},
                **content,
            )
        except httpx.TransportError as error:
            raise self._unreachable(error) from None
        try:
            return model.model_validate(self._answer(response))
        except ValidationError:
            raise Failure(
                f"The answer of {self.url} does not fit chai {__version__}; "
                "run the same version as the service."
            ) from None

    def _unreachable(self, error):
        """The ``Failure`` of a request that got no answer."""
        # A request httpx refuses to send names the header value it refused, such as the token.
        reason = type(error).__name__ if isinstance(error, httpx.LocalProtocolError) else error
        return Failure(f"Chai is not reachable at {self.url} ({reason}).", UNREACHABLE)

    def _answer(self, response):
        """The JSON body of a successful answer, otherwise the ``Failure`` it means."""
        body = _json(response)
        if response.is_success and body is not None:
            return body
        error = body.get("error") if isinstance(body, dict) else None
        if not isinstance(error, dict):
            raise Failure(
                f"{self.url} answered {response.status_code} {response.reason_phrase}, not as chai.",
                UNREACHABLE,
            )
        code, message = error.get("code"), error.get("message", "")
        if response.status_code == 401:
            raise Failure(
                f"CHAI_TOKEN was refused. Make a new key in {TOKENS}.",
                UNAUTHORIZED,
                code,
            )
        if response.status_code == 403:
            raise Failure(message, UNAUTHORIZED, code, error.get("details"))
        if response.status_code == 421:
            netloc = self.address.netloc.decode()
            raise Failure(
                f"Chai refuses requests addressed to {netloc}. Where chai runs, set "
                f"CHAI_PUBLIC_URL={self.address.scheme}://{netloc} and restart it.",
                USAGE,
                code,
            )
        raise Failure(message, FAILED, code)


def _json(response):
    """The body of ``response`` as JSON, or None when it is not JSON."""
    try:
        return response.json()
    except json.JSONDecodeError, UnicodeDecodeError:
        return None
