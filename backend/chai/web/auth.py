"""One owner session and separately revocable API/MCP bearer tokens."""

import base64
import hashlib
import hmac
import logging
import math
import os
import secrets
import threading
import time
from collections import deque
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from ..access import GENERATION, HELPER, SESSIONS, STATE, grant_actor
from ..actors import OWNER, TOKEN_KINDS, TOKEN_SCOPES, current_actor, require_owner, token_actor
from ..common import encode, new_id, now
from ..errors import DomainError, missing
from ..store import events
from ..store.idempotency import fingerprint, remember, replay
from ..store.operations import SET_SETTING, withdrawal

LOG = logging.getLogger(__name__)
COOKIE = "chai_session"
# Letters and digits that read unambiguously in a log: no 0/O, 1/I/L.
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def setup_code():
    """A new one-time code, such as ``K7QM-3XPA``."""
    letters = "".join(secrets.choice(CODE_ALPHABET) for _ in range(8))
    return letters[:4] + "-" + letters[4:]


def plain_code(value):
    return "".join(value.split()).replace("-", "").upper()


def cookie_name(data):
    """The session cookie of the workspace whose ``auth`` settings are ``data``."""
    return f"{COOKIE}_{data['cookie']}" if "cookie" in data else COOKIE


MAX_AGE = 7 * 24 * 3600
# A device signed in with a code stays so for this long after its last use.
DEVICE_DAYS = 90
DEVICE_CODE_SECONDS = 120
OPERATION_MAX_AGE = 120


def password_hash(password, salt=None):
    salt = salt or secrets.token_bytes(16)
    raw = hashlib.scrypt(password.encode(), salt=salt, n=16384, r=8, p=1)
    return base64.b64encode(salt).decode() + ":" + base64.b64encode(raw).decode()


def password_matches(password, encoded):
    try:
        salt = base64.b64decode(encoded.split(":")[0])
        return hmac.compare_digest(password_hash(password, salt), encoded)
    except ValueError, TypeError:
        return False


def device_name(agent):
    """What a device is, from its browser's ``User-Agent``. Nothing of that text is kept."""
    if "Android" in agent:
        return "Android phone" if "Mobile" in agent else "Android tablet"
    names = {
        "iPhone": "iPhone",
        "iPad": "iPad",
        "Macintosh": "Mac",
        "Windows": "Windows computer",
        "Linux": "Linux computer",
    }
    return next((name for mark, name in names.items() if mark in agent), "Device")


class Auth:
    def __init__(self, workspace):
        self.workspace = workspace
        # The one code that signs a device in, until it is used: its SHA-256, the session
        # secret it was made under and its end.
        self.device_code = None
        self.used_operations = UsedNonces()
        self.run = secrets.token_hex(16)
        # The SHA-256 of the demo's one-time sign-in ticket, until it is used.
        self.link = None
        self.link_lock = threading.Lock()
        password = os.environ.get("CHAI_PASSWORD")
        if password and not self.configured():
            self.setup(password)
        # Until an owner exists, claiming the workspace needs a code printed to the
        # log of this start, so the first visitor on a network cannot take it.
        # The demo sets its own password and signs in by its link.
        demo = getattr(self.workspace, "demo", False)
        self.setup_code = None if self.configured() or demo else setup_code()
        if self.setup_code:
            LOG.warning("Setup code: %s", self.setup_code)

    def check_setup_code(self, value):
        """Refuse a first-owner setup without this start's code (compared in constant time)."""
        if self.setup_code is None:
            return
        if not value or not hmac.compare_digest(
            plain_code(value).encode(), plain_code(self.setup_code).encode()
        ):
            raise DomainError(
                403,
                "setup_code",
                "Type uv run chai again to open this page without a code. "
                "With uv run chai dashboard, the code is in the terminal.",
            )

    def configured(self):
        return bool(self.workspace.get_settings("auth")["data"].get("password_hash"))

    @property
    def cookie(self):
        """The session cookie's name: ``chai_session_`` and this workspace's id.

        Browsers share a host's cookies across its ports, so two workspaces on
        localhost keep separate sessions only under separate names. Before setup the
        name has no id, and no session cookie is ever set under it.
        """
        return cookie_name(self.workspace.get_settings("auth")["data"])

    @property
    def workspace_id(self):
        """What tells this workspace apart from others at one address: the id in the cookie's name."""
        return self.workspace.get_settings("auth")["data"].get("cookie")

    def setup(self, password):
        """Claim a workspace and keep a new search idle until its owner starts it."""
        if len(password) < 10 or len(password) > 1024:
            raise DomainError(422, "password_length", "Use a password of at least 10 characters.")
        with self.workspace.db.transaction() as conn:
            if self.configured():
                raise DomainError(409, "already_configured", "This workspace already has an owner.")
            data = {
                "password_hash": password_hash(password),
                "secret": secrets.token_hex(32),
                "cookie": secrets.token_hex(4),
            }
            conn.execute(SET_SETTING, ("auth", encode(data), now()))
            # Only the first password can put an empty workspace on hold.
            if (
                not getattr(self.workspace, "demo", False)
                and not conn.execute(
                    "SELECT 1 FROM settings WHERE key IN ('matching','generation','recovery') "
                    "UNION ALL SELECT 1 FROM sources UNION ALL SELECT 1 FROM jobs "
                    "UNION ALL SELECT 1 FROM tasks UNION ALL SELECT 1 FROM events LIMIT 1"
                ).fetchone()
            ):
                conn.execute(SET_SETTING, ("matching", encode({"before_start": True}), now()))
                # Earlier versions left the company searches off until they were allowed.
                conn.execute(SET_SETTING, ("lookups", encode({"on": True}), now()))
            self.setup_code = None

    def change_password(self, current, password):
        """Replace the owner password; ``current`` must be the password in use."""
        require_owner("change the owner password")
        if not 10 <= len(password) <= 1024:
            raise DomainError(422, "password_length", "Use a password of at least 10 characters.")
        with withdrawal(self.workspace.db), self.workspace.db.lock:
            if not self.configured():
                raise DomainError(409, "not_configured", "Set up the workspace owner first.")
            data = self.workspace.get_settings("auth")["data"]
            if not password_matches(current, data["password_hash"]):
                raise DomainError(422, "current_password", "The current password is incorrect.")
            data.pop("devices", None)
            self.workspace.set_settings(
                "auth",
                {
                    **data,
                    "password_hash": password_hash(password),
                    "secret": secrets.token_hex(32),
                    "session_generation": data.get("session_generation", 0) + 1,
                },
            )
            with self.workspace.db.transaction() as conn:
                events.record(conn, "owner_password_changed", ("workspace", "auth"))
        return {"updated": True, "sign_in_required": True, "api_tokens_preserved": True}

    def serializer(self, data=None):
        data = self.workspace.get_settings("auth")["data"] if data is None else data
        return URLSafeTimedSerializer(data.get("secret", "unconfigured"), salt="chai-owner-v1")

    def login(self, password):
        data = self.workspace.get_settings("auth")["data"]
        if not password_matches(password, data.get("password_hash", "")):
            raise DomainError(401, "login_failed", "The password is incorrect.")
        return self._signed_session(data)

    def sign_in_link(self):
        """A new single-use ticket for the demo's printed sign-in link; it replaces any other."""
        ticket = secrets.token_urlsafe(32)
        with self.link_lock:
            self.link = hashlib.sha256(ticket.encode()).hexdigest()
        return ticket

    def redeem_link(self, ticket):
        """Sign the browser in with the demo's ticket, once; any later use is refused."""
        digest = hashlib.sha256((ticket or "").encode()).hexdigest()
        with self.link_lock:
            if not self.link or not hmac.compare_digest(digest, self.link):
                raise DomainError(
                    401,
                    "link_used",
                    "This sign-in link was already used. Start the demo again for a new one.",
                )
            self.link = None
        return self._signed_session(self.workspace.get_settings("auth")["data"])

    def _signed_session(self, data):
        session = {
            "owner": True,
            "csrf": secrets.token_urlsafe(24),
            "generation": data.get("session_generation", 0),
        }
        return self.serializer(data).dumps(session), session

    def session(self, request):
        """The sign-in of this browser, or None. That of a device names it in ``device``.

        At the door for phones no other one counts.
        """
        data = self.workspace.get_settings("auth")["data"]
        value = request.cookies.get(cookie_name(data))
        if not value or not data.get("password_hash"):
            return None
        device = self._device(value, data)
        if device:
            # Derived from the secret, so nothing that works as a sign-in is stored.
            csrf = hashlib.sha256(f"csrf:{value}".encode()).hexdigest()
            return {"csrf": csrf, "device": device["id"]}
        if request.scope.get("phone"):
            return None
        try:
            session = self.serializer(data).loads(value, max_age=MAX_AGE)
        except BadSignature, SignatureExpired:
            return None
        # A logout increments the stored generation, revoking every earlier cookie.
        if not session.get("owner") or session.get("generation", 0) != data.get(
            "session_generation", 0
        ):
            return None
        return session

    def logout(self):
        """Revoke every browser session and an open device code; API/MCP tokens and devices stay.

        A device signs out only itself. A token, an owner token too, is refused.
        """
        actor = current_actor()
        if actor.device:
            self.sign_out_device(actor.device)
            return {"authenticated": False, "sessions_revoked": False, "api_tokens_preserved": True}
        if actor.kind == "token":
            raise DomainError(
                403,
                "forbidden",
                "An API token cannot end browser sessions. Sign out in the dashboard.",
                {"token_kind": actor.token_kind, "required": "session"},
            )
        with withdrawal(self.workspace.db), self.workspace.db.lock:
            self.device_code = None
            setting = self.workspace.get_settings("auth")
            data = setting["data"]
            if data.get("password_hash"):
                self.workspace.set_settings(
                    "auth",
                    {**data, "session_generation": data.get("session_generation", 0) + 1},
                    setting["version"],
                )
        return {"authenticated": False, "sessions_revoked": True, "api_tokens_preserved": True}

    def _device(self, value, data):
        """The device whose secret is ``value``, with its last use recorded once a day."""
        digest = hashlib.sha256(value.encode()).hexdigest()
        device = next((one for one in self._live_devices(data) if one["hash"] == digest), None)
        stamp = now()
        if device and device["last_used_at"][:10] != stamp[:10]:
            with self.workspace.db.lock:
                data = self.workspace.get_settings("auth")["data"]
                for one in data.get("devices", []):
                    if one["id"] == device["id"]:
                        one["last_used_at"] = stamp
                self.workspace.set_settings("auth", data)
        return device

    @staticmethod
    def _live_devices(data):
        """The devices that were used within ``DEVICE_DAYS``."""
        oldest = (datetime.now(UTC) - timedelta(days=DEVICE_DAYS)).isoformat(
            timespec="microseconds"
        )
        return [one for one in data.get("devices", []) if one["last_used_at"] > oldest]

    def new_device_code(self):
        """A code that signs one device in, for a browser that used the password.

        ``route_scope`` refuses a device before this.
        """
        if current_actor().kind != "owner":
            raise DomainError(
                403, "forbidden", "Sign in with your password to make a code for a device."
            )
        code = setup_code()
        self.device_code = (
            hashlib.sha256(plain_code(code).encode()).hexdigest(),
            self.workspace.get_settings("auth")["data"]["secret"],
            time.monotonic() + DEVICE_CODE_SECONDS,
        )
        return {"code": code, "expires_in": DEVICE_CODE_SECONDS}

    def sign_in_device(self, code, agent):
        """Use up the code and return the secret of the new device, which only it keeps.

        A changed password or a restore ends the code with the session secret.
        """
        given = hashlib.sha256(plain_code(code).encode()).hexdigest()
        with self.workspace.db.transaction() as conn:
            data = self.workspace.get_settings("auth")["data"]
            digest, secret, end = self.device_code or ("", None, 0)
            if (
                not hmac.compare_digest(digest, given)
                or secret != data.get("secret")
                or time.monotonic() >= end
            ):
                raise DomainError(
                    403, "device_code", "This code does not work. Make a new one in Settings."
                )
            self.device_code = None
            value, stamp = secrets.token_urlsafe(32), now()
            device = {
                "id": new_id(),
                "name": device_name(agent),
                "hash": hashlib.sha256(value.encode()).hexdigest(),
                "created_at": stamp,
                "last_used_at": stamp,
            }
            data["devices"] = [*self._live_devices(data), device]
            conn.execute(SET_SETTING, ("auth", encode(data), stamp))
            events.record(conn, "device_signed_in", ("device", device["id"]))
        return value

    def list_devices(self):
        """The devices that are signed in, the newest first, without their hashes."""
        devices = self._live_devices(self.workspace.get_settings("auth")["data"])
        items = [
            {key: one[key] for key in ("id", "name", "created_at", "last_used_at")}
            for one in reversed(devices)
        ]
        return {"items": items, "total": len(items)}

    def sign_out_device(self, device_id):
        """End the sign-in of one device, with the file transfers that wait for their bytes."""
        with withdrawal(self.workspace.db), self.workspace.db.transaction() as conn:
            data = self.workspace.get_settings("auth")["data"]
            kept = [one for one in data.get("devices", []) if one["id"] != device_id]
            if len(kept) == len(data.get("devices", [])):
                missing("Device")
            conn.execute(SET_SETTING, ("auth", encode({**data, "devices": kept}), now()))
            # A transfer does not say which browser asked for it.
            conn.execute(
                "DELETE FROM transfer_grants WHERE json_extract(payload,'$.issuer') IS NULL"
            )
            events.record(conn, "device_signed_out", ("device", device_id))
        return {"deleted": True, "id": device_id}

    def bearer(self, request):
        """The token actor of a valid bearer token, otherwise None.

        An expired token or one a later workspace generation ended is refused (401).
        """
        header = request.headers.get("authorization", "")
        if not header.startswith("Bearer "):
            return None
        token_hash = hashlib.sha256(header[7:].encode()).hexdigest()
        stamp = now()
        row = self.workspace.db.one(
            f"SELECT id,name,kind,scope,expires_at,last_used_at,{STATE} AS state "
            "FROM api_tokens WHERE token_hash=?",
            (stamp, token_hash),
        )
        if row is None:
            return None
        if row["state"] == "ended":
            raise DomainError(
                401,
                "token_ended",
                "A restore or recovery of the workspace ended this key. Make a new one "
                "in Settings › Connections.",
            )
        if row["state"] == "expired":
            raise DomainError(
                401,
                "token_expired",
                "This key expired. Make a new one in Settings › Connections.",
                {"expires_at": row["expires_at"]},
            )
        # Record useful usage metadata without a write on every agent request.
        if not row["last_used_at"] or row["last_used_at"][:13] != stamp[:13]:
            self.workspace.db.execute(
                "UPDATE api_tokens SET last_used_at=? WHERE id=?", (stamp, row["id"])
            )
        return token_actor(row["id"], row["name"], row["kind"], row["scope"])

    def authorize(self, request, mcp=False):
        """Authenticate the request and return who is acting: a token, the owner or a device.

        MCP takes a scoped token. Matching tokens work over REST only.
        """
        actor = self.bearer(request)
        if actor and mcp and not actor.is_agent:
            raise DomainError(
                403,
                "forbidden",
                "MCP takes a scoped agent token; an owner token works over REST.",
                {"token_kind": "owner", "required": "agent"},
            )
        if actor and mcp and actor.scope == "matching":
            raise DomainError(
                403,
                "forbidden",
                f"A {actor.scope} token works over REST only.",
                {"scope": actor.scope},
            )
        if actor:
            return actor
        session = None if mcp else self.session(request)
        if not session:
            raise DomainError(401, "unauthorized", "Sign in or provide an API token.")
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            supplied = request.headers.get("x-csrf-token", "")
            if not hmac.compare_digest(supplied.encode(), session["csrf"].encode()):
                raise DomainError(403, "csrf", "The session changed. Reload and try again.")
        return replace(OWNER, device=session.get("device"))

    def list_tokens(self):
        """Every token with its scope, expiry and state: active, expired or ended.

        The helper token is internal and left out.
        """
        require_owner("list API tokens")
        rows = self.workspace.db.all(
            f"SELECT id,name,kind,scope,created_at,last_used_at,expires_at,{STATE} AS state "
            "FROM api_tokens WHERE id<>? ORDER BY created_at DESC",
            (now(), HELPER),
        )
        return {"items": rows, "total": len(rows)}

    def create_token(
        self, name, kind="agent", scope=None, expires_in_days=30, idempotency_key=None
    ):
        """Create a scoped ``agent`` token (the default) or an ``owner`` token (full access).

        An agent token is ``interactive`` unless ``scope`` names another; an owner token
        has no scope. The token expires ``expires_in_days`` from now and belongs to the
        current workspace generation. A retry with the same idempotency key returns the
        token without its secret, which is shown only once.
        """
        require_owner("create API tokens")
        if kind not in TOKEN_KINDS:
            raise DomainError(422, "token_kind", "Choose an owner or an agent token.")
        if kind == "owner" and scope:
            raise DomainError(
                422,
                "token_scope",
                "An owner token has full access; only an agent token has a scope.",
            )
        if kind == "agent":
            scope = scope or "interactive"
            if scope not in TOKEN_SCOPES:
                raise DomainError(422, "token_scope", f"Choose a scope: {', '.join(TOKEN_SCOPES)}.")
        token, record_id, stamp = "chai_" + secrets.token_urlsafe(32), new_id(), now()
        expires_at = (datetime.now(UTC) + timedelta(days=expires_in_days)).isoformat(
            timespec="microseconds"
        )
        digest = fingerprint(
            {"name": name, "kind": kind, "scope": scope, "expires_in_days": expires_in_days}
        )
        with self.workspace.db.transaction() as conn:
            replayed = replay(conn, "api_tokens", idempotency_key, digest)
            if replayed:
                row = conn.execute(
                    "SELECT id,name,kind,scope,expires_at,created_at FROM api_tokens WHERE id=?",
                    (replayed,),
                ).fetchone()
                return {**dict(row), "token": None}
            remember(conn, "api_tokens", idempotency_key, digest, record_id)
            conn.execute(
                "INSERT INTO api_tokens(id,name,kind,scope,token_hash,created_at,expires_at,"
                f"generation) VALUES(?,?,?,?,?,?,?,{GENERATION})",
                (
                    record_id,
                    name,
                    kind,
                    scope,
                    hashlib.sha256(token.encode()).hexdigest(),
                    stamp,
                    expires_at,
                ),
            )
            events.record(
                conn,
                "token_created",
                subject=("token", record_id),
                payload={"name": name, "kind": kind, "scope": scope, "expires_at": expires_at},
            )
        return {
            "id": record_id,
            "name": name,
            "kind": kind,
            "scope": scope,
            "expires_at": expires_at,
            "token": token,
            "created_at": stamp,
        }

    def revoke_token(self, record_id):
        require_owner("revoke API tokens")
        with withdrawal(self.workspace.db), self.workspace.db.transaction() as conn:
            row = conn.execute("SELECT name FROM api_tokens WHERE id=?", (record_id,)).fetchone()
            if row is None:
                missing("Token")
            conn.erase("DELETE FROM api_tokens WHERE id=?", (record_id,))
            conn.execute(
                "DELETE FROM transfer_grants WHERE json_extract(payload,'$.issuer')=?",
                (record_id,),
            )
            events.record(
                conn, "token_revoked", subject=("token", record_id), payload={"name": row["name"]}
            )
        return {"deleted": True, "id": record_id}

    def operation_serializer(self):
        """Operational grants use their own salt, so they never verify as sessions.

        The salt is new with each start: a grant ends with the memory of the used ones.
        """
        secret = self.workspace.get_settings("auth")["data"].get("secret", "unconfigured")
        return URLSafeTimedSerializer(secret, salt=f"chai-operation-v1:{self.run}")

    def operation_ticket(self, operation):
        """A signed single-use grant for ``operation`` in this run, bound like a transfer grant."""
        actor = current_actor()
        issuer = actor.id if actor.kind == "token" else None
        stamps = self.workspace.db.one(f"SELECT {GENERATION} AS generation,{SESSIONS} AS session")
        # The raw transfer carries only this grant, so it remembers who requested it.
        return self.operation_serializer().dumps(
            {
                "operation": operation,
                "nonce": secrets.token_urlsafe(16),
                "actor": list(actor.columns()),
                "issuer": issuer,
                "generation": stamps["generation"],
                **({"session": stamps["session"]} if issuer is None else {}),
            }
        )

    def authorize_operation(self, token, operation):
        """The live actor of an operation grant for ``operation``; it works once."""
        try:
            value = self.operation_serializer().loads(token, max_age=OPERATION_MAX_AGE)
        except BadSignature, SignatureExpired:
            raise DomainError(
                401, "transfer_expired", "The operation grant expired. Request another."
            )
        if not isinstance(value, dict) or value.get("operation") != operation:
            raise DomainError(403, "transfer_scope", "This grant does not allow that operation.")
        self.used_operations.consume(str(value.get("nonce", "")))
        with self.workspace.db.connect() as conn:
            actor = grant_actor(conn, value)
        if actor is None:
            raise DomainError(
                401,
                "transfer_expired",
                "This grant ended with the session or token that requested it.",
            )
        return actor


class UsedNonces:
    """Single-use grant nonces, remembered in memory until their grant expires."""

    def __init__(self, max_age=OPERATION_MAX_AGE, clock=time.monotonic):
        self.max_age, self.clock = max_age, clock
        self.expiries = {}
        self.lock = threading.Lock()

    def consume(self, nonce):
        stamp = self.clock()
        with self.lock:
            for key in [key for key, expiry in self.expiries.items() if expiry <= stamp]:
                del self.expiries[key]
            if not nonce or nonce in self.expiries:
                raise DomainError(
                    401, "transfer_used", "This operation grant was already used. Request another."
                )
            # A grant signed up to max_age ago cannot verify after this expiry.
            self.expiries[nonce] = stamp + self.max_age + 1


class LoginGuard:
    """Per-client attempt limits plus a bounded global backoff after failed logins.

    Each client may try ``per_client`` times per ``window`` seconds. After
    ``free_failures`` failed logins across all clients within ``failure_window``
    seconds, login attempts are spaced globally by a delay that doubles with each
    further failure up to ``max_delay``. Attempts queue for their slot instead of
    being refused, so the owner still gets a turn; an attempt that would wait more
    than ``max_wait`` seconds is refused with a retry time. A successful login
    clears the global backoff.
    """

    def __init__(
        self,
        *,
        per_client=10,
        window=60,
        free_failures=10,
        failure_window=900,
        max_delay=5,
        max_wait=30,
        max_clients=4096,
        clock=time.monotonic,
    ):
        self.per_client, self.window = per_client, window
        self.free_failures, self.failure_window = free_failures, failure_window
        self.max_delay, self.max_wait, self.max_clients = max_delay, max_wait, max_clients
        self.clock = clock
        self.clients = {}
        self.failures = deque()
        self.next_slot = 0.0

    def delay(self, stamp=None):
        stamp = self.clock() if stamp is None else stamp
        while self.failures and self.failures[0] <= stamp - self.failure_window:
            self.failures.popleft()
        excess = len(self.failures) - self.free_failures
        return 0 if excess <= 0 else min(self.max_delay, 2 ** min(excess - 1, 16))

    def admit(self, client, login=True):
        """Record one attempt and return the seconds to wait before checking it."""
        stamp = self.clock()
        attempts = self.clients.get(client)
        if attempts is None:
            if len(self.clients) >= self.max_clients:
                self._prune(stamp)
            attempts = self.clients[client] = deque()
        while attempts and attempts[0] <= stamp - self.window:
            attempts.popleft()
        if len(attempts) >= self.per_client:
            retry = math.ceil(attempts[0] + self.window - stamp)
            raise DomainError(
                429,
                "login_rate",
                "Too many attempts. Try again in a minute.",
                {"retry_after_seconds": max(retry, 1)},
            )
        wait = 0.0
        delay = self.delay(stamp) if login else 0
        if delay:
            slot = max(stamp, self.next_slot)
            wait = slot - stamp
            if wait > self.max_wait:
                raise DomainError(
                    429,
                    "login_backoff",
                    "Many sign-in attempts failed recently. Try again shortly.",
                    {"retry_after_seconds": math.ceil(wait - self.max_wait)},
                )
            self.next_slot = slot + delay
        attempts.append(stamp)
        return wait

    def failed(self):
        self.failures.append(self.clock())
        if len(self.failures) > 10_000:
            self.failures.popleft()

    def succeeded(self):
        self.failures.clear()
        self.next_slot = 0.0

    def _prune(self, stamp):
        for key in [
            key
            for key, attempts in self.clients.items()
            if not attempts or attempts[-1] <= stamp - self.window
        ]:
            del self.clients[key]
        while len(self.clients) >= self.max_clients:
            del self.clients[next(iter(self.clients))]
