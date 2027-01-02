"""Owner-only operations of the installation (REST only): tokens, devices, password, kept backups, the
CLI that prepares documents, the backup and export grants, the automation pause and
recovery. The streamed bytes are transport."""

from typing import Literal

from fastapi import Request, Response
from pydantic import Field

from ... import ai_runs, updates
from ...assistant import plan
from ...common import now
from ...desk import settings as preparation
from ...jobs.judging import permission
from ...models import Harness, Input
from ...store import backups
from .. import awake, installation, phone
from ..responses import (
    AIPrograms,
    AtLoginStatus,
    Automation,
    AwakeStatus,
    BackupList,
    Deleted,
    DeviceCode,
    DeviceList,
    OperationGrant,
    PasswordChanged,
    PhoneStatus,
    Preparation,
    Token,
    TokenList,
    UpdateStatus,
)
from .core import with_curl
from .operation import OWNER, WS, operation

DOWNLOADS = {"backup": "chai-backup.sqlite", "export": "chai-export.json"}


class AtLoginChoice(Input):
    on: bool = Field(strict=True)


@operation("GET /at-login", access=OWNER, tags=["owner"])
def at_login_get(ws: WS, request: Request) -> AtLoginStatus:
    """Check whether this copy of chai is set to start at login."""
    return installation.login(ws, request)


@operation("PATCH /at-login", access=OWNER, tags=["owner"])
def at_login_choose(ws: WS, request: Request, body: AtLoginChoice) -> AtLoginStatus:
    """Choose whether this copy of chai starts at login without opening a browser."""
    return installation.login(ws, request, body.on)


class PhoneChoice(Input):
    network: str | None = Field(
        max_length=64,
        description="The network of GET /phone to open chai in. null closes it in every network.",
    )


@operation("GET /phone", access=OWNER, tags=["owner"])
def phone_get(ws: WS, request: Request) -> PhoneStatus:
    """Check in which networks chai is open for a phone."""
    return phone.status(ws, request)


@operation("PATCH /phone", access=OWNER, tags=["owner"])
def phone_choose(ws: WS, request: Request, body: PhoneChoice) -> PhoneStatus:
    """Open chai for phones in one more network of now, or close it everywhere.

    Only a browser on this computer that is signed in with the password can, not a token.
    Chai opens by itself whenever the computer is in such a network again.
    """
    return phone.choose(ws, request, body.network)


class AwakeChoice(Input):
    on: bool = Field(strict=True)


@operation("GET /awake", access=OWNER, tags=["owner"])
def awake_get(ws: WS) -> AwakeStatus:
    """Check whether chai keeps this computer awake."""
    return awake.status(ws)


@operation("PATCH /awake", access=OWNER, tags=["owner"])
def awake_choose(ws: WS, body: AwakeChoice) -> AwakeStatus:
    """Choose whether chai keeps this computer awake while it has mains power."""
    return awake.choose(ws, body.on)


class UpdateChoice(Input):
    daily: bool = Field(strict=True)
    expected_version: int = Field(ge=0)


class UpdateVersion(Input):
    version: str = Field(max_length=32)


@operation("GET /updates", access=OWNER, tags=["owner"])
def updates_get(ws: WS, request: Request) -> UpdateStatus:
    """Read the owner's choice and the last result without contacting GitHub."""
    return installation.status(ws, request, updates.read(ws))


@operation("PATCH /updates", access=OWNER, tags=["owner"])
def updates_choose(ws: WS, request: Request, body: UpdateChoice) -> UpdateStatus:
    """Choose whether chai may ask GitHub about new versions once a day."""
    return installation.status(ws, request, updates.choose(ws, body.daily, body.expected_version))


@operation("POST /updates/look", access=OWNER, open_world=True, tags=["owner"])
def updates_look(ws: WS, request: Request) -> UpdateStatus:
    """Ask GitHub about a new version once without changing the daily choice."""
    return installation.status(ws, request, updates.look(ws, manual=True))


@operation("POST /updates/dismiss", access=OWNER, tags=["owner"])
def updates_dismiss(ws: WS, request: Request, body: UpdateVersion) -> UpdateStatus:
    """Hide the notice for this version only."""
    return installation.status(ws, request, updates.dismiss(ws, body.version))


@operation("POST /updates/now", access=OWNER, open_world=True, tags=["owner"])
def updates_now(ws: WS, request: Request, body: UpdateVersion) -> UpdateStatus:
    """Start the offered update from a signed-in browser on this computer."""
    return installation.install(ws, request, body.version)


class PasswordInput(Input):
    password: str = Field(min_length=1, max_length=1024)


class SetupInput(PasswordInput):
    setup_code: str | None = Field(
        default=None,
        max_length=50,
        description="The one-time code the server prints to its log until an owner exists.",
    )


class DeviceInput(Input):
    code: str = Field(min_length=1, max_length=50, description="The code of POST /devices/code.")


class PasswordChange(PasswordInput):
    current_password: str = Field(min_length=1, max_length=1024)


class AutomationInput(Input):
    paused: bool = Field(
        description="true stops every request to a job site, scheduled and manual; false resumes."
    )


class TokenInput(Input):
    name: str = Field(min_length=1, max_length=100)
    kind: Literal["owner", "agent"] = Field(
        default="agent",
        description="agent (the default) is scoped: it cannot change the owner password, manage tokens or restore a backup; owner has full access.",
    )
    scope: Literal["interactive", "discovery", "matching"] | None = Field(
        default=None,
        description="What an agent token is for: interactive (the default), discovery or matching. An owner token takes none.",
    )
    expires_in_days: int = Field(
        default=30, ge=1, le=90, description="Days until the token expires, owner tokens too."
    )
    idempotency_key: str | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        description="Retrying with the same key and request returns the token without its secret, which is shown only once.",
    )


@operation("POST /backup/grant", access=OWNER, tags=["owner"])
def workspace_backup(ws: WS, kind: Literal["backup", "export"] = "backup") -> OperationGrant:
    """Reserve a backup or export download.

    backup: the SQLite file with files; export: the JSON records. A two-minute GET grant
    (curl line given). Take a backup before any permanent bulk clean-up.
    """
    grant = {
        "url": "/api/v1/" + kind,
        "method": "GET",
        "headers": {"X-Operational-Token": ws.auth.operation_ticket(kind)},
        "expires_in": 120,
    }
    return with_curl(grant, DOWNLOADS[kind])


@operation("POST /auth/password", access=OWNER, tags=["owner"])
def owner_password_update(ws: WS, body: PasswordChange, response: Response) -> PasswordChanged:
    """Change the owner password, giving the current one.

    Signs out every browser session and every device; API and MCP tokens stay valid.
    """
    result = ws.auth.change_password(body.current_password, body.password)
    response.delete_cookie(ws.auth.cookie, path="/")
    return result


@operation("GET /tokens", access=OWNER, tags=["owner"])
def tokens_list(ws: WS) -> TokenList:
    """List API tokens.

    Names, kinds, scopes, expiry, state and use; secrets are never returned.
    """
    return ws.auth.list_tokens()


@operation("POST /tokens", access=OWNER, tags=["owner"])
def tokens_create(ws: WS, body: TokenInput) -> Token:
    """Create an API token.

    A named agent (scoped, the default) or owner token that expires after expires_in_days.
    Its secret is returned only once.
    """
    return ws.auth.create_token(
        body.name,
        body.kind,
        scope=body.scope,
        expires_in_days=body.expires_in_days,
        idempotency_key=body.idempotency_key,
    )


@operation("DELETE /tokens/{token_id}", access=OWNER, tags=["owner"])
def tokens_revoke(ws: WS, token_id: str) -> Deleted:
    """Revoke an API token.

    Including the token making the request; an unknown id is 404.
    """
    return ws.auth.revoke_token(token_id)


@operation("GET /devices", access=OWNER, tags=["owner"])
def devices_list(ws: WS) -> DeviceList:
    """List the devices signed in with a code."""
    return ws.auth.list_devices()


@operation("POST /devices/code", access=OWNER, tags=["owner"])
def devices_code(ws: WS) -> DeviceCode:
    """Make a code that signs one device in, in place of any earlier code.

    Only a browser signed in with the password can, not a token. The device cannot
    delete jobs, applications, papers or chats for good, or change the password, keys, backups
    or harnesses.
    """
    made = ws.auth.new_device_code()
    return made | {"qr_codes": phone.qr_codes(ws, made["code"])}


@operation("DELETE /devices/{device_id}", access=OWNER, tags=["owner"])
def devices_revoke(ws: WS, device_id: str) -> Deleted:
    """Sign a device out."""
    return ws.auth.sign_out_device(device_id)


@operation("GET /backups", access=OWNER, tags=["owner"])
def backups_list(ws: WS) -> BackupList:
    """List kept backups.

    Scheduled backups and pre-upgrade copies, with the schedule and its last result.
    """
    status = backups.status(ws.db)
    items = backups.listing(ws.db)
    keys = ("enabled", "keep", "last_at", "age_hours", "ok", "last_attempt")
    schedule = {key: status[key] for key in keys} | {"interval_hours": backups.INTERVAL_HOURS}
    return {"items": items, "total": len(items), "schedule": schedule}


@operation("DELETE /backups/{name}", access=OWNER, tags=["owner"])
def backups_delete(ws: WS, name: str) -> Deleted:
    """Delete a pre-upgrade copy.

    Scheduled backups rotate by themselves.
    """
    return backups.delete_pre_upgrade(ws.db, name)


def automation(ws):
    """The automation pause (never paused until the owner first pauses) and recovery."""
    return {
        **ws.get_settings("automation", {"paused": False, "paused_at": None})["data"],
        "recovery": ws.get_settings("recovery")["data"] or None,
    }


@operation("GET /automation", access=OWNER, tags=["owner"])
def automation_get(ws: WS) -> Automation:
    """Read the automation pause and recovery.

    While paused, or in recovery after a restore or a replaced database, no job site is
    contacted: scheduled checks, manual runs, previews and imports by link wait. In
    recovery after an unproven stop, only an agent token's requests wait.
    """
    return automation(ws)


@operation("PATCH /automation", access=OWNER, tags=["owner"])
def automation_update(ws: WS, body: AutomationInput) -> Automation:
    """Pause or resume automation.

    A pause stops every request to a job site, a running check at its next request;
    backups and retention keep running. Resuming continues the waiting checks.
    """
    ws.discovery.set_automation(body.paused)
    return automation(ws)


@operation("POST /recovery/complete", access=OWNER, tags=["owner"])
def recovery_complete(ws: WS) -> Automation:
    """Go on with this data after a restore or an uncertain start.

    Lifts the recovery hold. The sources recovery turned off stay off until re-enabled
    one by one.
    """
    ws.discovery.complete_recovery()
    return automation(ws)


@operation("GET /ai", access=OWNER, tags=["owner"], mcp=False)
def ai_get(ws: WS, refresh: bool = False) -> AIPrograms:
    """Check local harnesses and their subscription logins.

    The owner can request a fresh check with refresh=true. Otherwise results are
    reused for 30 seconds. No model is called.
    """
    return _programs(ws, refresh)


def _programs(ws, refresh=False):
    """Each harness with the owner's yes, read fresh beside the remembered sign-in."""
    found = ws.ai.read(refresh, ws.demo)
    with ws.db.connect() as conn:
        return {
            name: login | {"permission": permission.read(conn, name, login)}
            for name, login in found.items()
        }


@operation("PATCH /ai", access=OWNER, tags=["owner"])
def ai_update(ws: WS, request: Request, body: permission.HarnessPermission) -> AIPrograms:
    """Allow chai to use one harness with the account shown, or take that back.

    Taking it back also ends job checks and company searches with this harness.
    """
    permission.update(ws, request, body)
    return _programs(ws)


@operation("GET /ai/plan", access=OWNER, tags=["owner"])
def ai_plan_get(ws: WS, program: Harness) -> plan.Plan:
    """Read how much of the allowed harness's plan is used.

    The harness is asked at most once in 15 minutes, even if it gives no answer.
    """
    return plan.read(ws, program)


@operation("GET /ai/usage", access=OWNER, tags=["owner"])
def ai_usage(ws: WS) -> ai_runs.AIUsage:
    """What harnesses used for chai today and in the last seven days."""
    with ws.db.connect() as conn:
        return ai_runs.used(conn, now())


@operation("GET /preparation", access=OWNER, tags=["owner"])
def preparation_get(ws: WS, request: Request) -> Preparation:
    """Read the selected harness and the models and efforts except for job checks and Codex web searches."""
    return preparation.read(ws, request)


@operation("PATCH /preparation", access=OWNER, tags=["owner"])
def preparation_update(
    ws: WS,
    request: Request,
    body: preparation.PreparationInput,
) -> Preparation:
    """Choose a harness, or the model and effort of one, without granting permission."""
    return preparation.update(ws, body, request)
