"""One text-only Codex turn. No user text reaches the server during setup."""

import json
import re

from .. import __version__
from ..assistant import detection, execution
from ..assistant.adapters import codex
from ..assistant.cv_run import TIMEOUT
from ..assistant.process import execute
from ..common import encode, unique_keys
from ..jobs.judging import account_digest

# These report changed state, not the identity currently selected for inference.
RECHECK = {
    "account/updated",
    "account/gatewayOAuth/changed",
    "modelProvider/authRecoveryStarted",
    "modelProvider/authRecoveryCompleted",
    "skills/changed",
    "mcpServer/startupStatus/updated",
}


def _command(executable, folder):
    """Pin the login and routing before startup, keeping logs disposable."""
    settings = [
        codex.codex_store(),
        'model_provider="openai"',
        'openai_base_url=""',
        'chatgpt_base_url="https://chatgpt.com/backend-api"',
        'web_search="disabled"',
        'history.persistence="none"',
        *codex.CODEX_UNTRACKED,
        "feedback.enabled=false",
        "check_for_update_on_startup=false",
        "plugins._default.enabled=false",
        # Explicit log_dir includes SQLite logs. A fresh sqlite_home reindexes old sessions.
        f"log_dir={encode(str(folder / 'logs'))}",
    ]
    return [
        executable,
        "app-server",
        "--strict-config",
        "--forced-login-method",
        "chatgpt",
        *(arg for key in ("hooks", "plugins", "apps", "memories") for arg in ("--disable", key)),
        *(arg for setting in settings for arg in ("-c", setting)),
    ]


def _isolated(result, model):
    """The acknowledgment covers both explicit instructions and a dynamic-only catalog."""
    thread = result["thread"]
    return (
        result["isolatedDynamicTools"] is True
        and result["instructionSources"] == []
        and result["modelProvider"] == thread["modelProvider"] == "openai"
        and result["model"]
        and (model is None or result["model"] == model)
        and thread.get("model") in (None, result["model"])
        and result["approvalPolicy"] == "never"
        and result["sandbox"] == {"type": "readOnly", "networkAccess": False}
        and thread["ephemeral"] is True
        and thread["environments"] == []
        and not thread.get("turns")
    )


def _identity(result):
    """Return display names and comparable ID digests, never the program's raw IDs."""
    account = result["account"]
    if account is None or account["type"] != "chatgpt":
        return None, "signed_out"
    routing = result.get("workspaceRouting")
    if result["requiresOpenaiAuth"] is not True or (
        routing is not None
        and (
            routing.get("backendOrigin") != "https://chatgpt.com"
            or routing.get("accountRoutingOverride") != "NO_CONSTRAINT"
        )
    ):
        return None, "isolation_failed"
    email = account.get("email")
    name = account.get("workspaceName")
    user = result.get("userId")
    workspace = codex.codex_workspace(result)
    if (
        not email
        or ((routing is not None or name is not None) and not workspace)
        or any(
            field is not None and (not isinstance(field, str) or not field.strip())
            for field in (email, name, user)
        )
    ):
        return None, "login_check_failed"
    return {
        "email": email,
        "workspace": name,
        "user_digest": account_digest("codex-user", user) if user else None,
        "workspace_digest": workspace,
    }, None


class Turn:
    """Match one request at a time and bind all visible events to the acknowledged turn."""

    def __init__(self, body, ready, send):
        """Keep the text private until the last permission check."""
        self.body, self.ready, self.send = body, ready, send
        self.pending = self.thread = self.turn = self.item = None
        self.remaining = execution.ANSWER_BYTES
        self.final = self.usage = None
        self.code = "isolation_failed"
        self.preview = None
        self.reads = 0
        self.changed = self.allowed = False
        self.deferred = []

    def request(self, method, **params):
        """Give each account check a different ID so an earlier response cannot release text."""
        self.pending = method
        if method == "account/read":
            self.changed = False
            self.reads += 1
            self.pending = f"account-{self.reads}"
            self.code = "login_check_failed"
        return encode({"method": method, "id": self.pending, "params": params}) + "\n"

    def reply(self, line):
        """Advance only on a matching response. Never answer requests for tools or approval."""
        message = json.loads(line.decode(), object_pairs_hook=unique_keys)
        if "id" not in message:
            return self.notify(message["method"], message.get("params", {}))
        if (
            "method" in message
            or "error" in message
            or not self.pending
            or message["id"] != self.pending
        ):
            raise ValueError
        method, self.pending = self.pending, None
        result = message["result"]
        if method == "initialize":
            version = re.match(r"chai/(\d+)\.(\d+)\.(\d+)\b", result["userAgent"])
            if not version:
                return ""
            if tuple(map(int, version.groups())) < (0, 180, 0):
                self.code = "update_required"
                return ""
            return '{"method":"initialized"}\n' + self.request("configRequirements/read")
        if method == "configRequirements/read":
            # The forced login method appears even on an otherwise unmanaged installation.
            requirements = result["requirements"]
            if requirements is not None:
                policy = {k: v for k, v in requirements.items() if v is not None}
                policy.pop("workspaceAnnouncements", None)
                if (
                    policy.pop("allowLocal", True) is not True
                    or policy.pop("allowedLoginMethods", ["chatgpt"]) != ["chatgpt"]
                    or policy
                ):
                    return ""
            if self.body.get("preview"):
                return self.request("account/read", refreshToken=False)
            return self.request(
                "thread/start",
                model=self.body["model"],
                modelProvider="openai",
                ephemeral=True,
                isolatedDynamicTools=True,
                environments=[],
                dynamicTools=[],
                approvalPolicy="never",
                sandbox="read-only",
                baseInstructions="Answer in JSON."
                if self.body.get("schema")
                else "Answer in plain text.",
                developerInstructions="Use only the supplied material.",
            )
        if method == "thread/start":
            if not _isolated(result, self.body["model"]):
                return ""
            self.thread = result["thread"]["id"]
            if not self.thread:
                return ""
            return self.request("account/read", refreshToken=False)
        if method.startswith("account-"):
            return self.account(result)
        turn = result["turn"]
        if turn["status"] != "inProgress" or not turn["id"]:
            return ""
        self.turn = turn["id"]
        return self.advance()

    def account(self, result):
        """Check consent again after the service's go-ahead and any racing account notice."""
        if self.changed:
            return self.advance()
        identity, error = _identity(result)
        if error:
            self.code = error
            return ""
        if self.body.get("preview"):
            self.preview = identity
            self.code = None
            return ""
        expected = self.body["account"]
        if not isinstance(expected, dict) or expected.keys() != identity.keys():
            return ""
        if any(value is None and expected[key] is not None for key, value in identity.items()):
            return ""
        if identity != expected:
            self.code = "account_changed"
            return ""
        if self.turn:
            self.code = "unusable_answer"
            return self.advance()
        if not self.allowed:
            print("check", flush=True)
            if not self.ready.wait(TIMEOUT):
                self.code = "timeout"
                return ""
            self.allowed = True
            return self.request("account/read", refreshToken=False)
        # A notice may follow the account reply in the very same pipe read.
        return self.advance

    def sent(self):
        """Report the run only once the entire turn request has been written."""
        if self.pending == "turn/start":
            print("started", flush=True)

    def advance(self):
        """Refresh invalidated proof before sending text or showing any queued words."""
        if self.changed:
            return self.request("account/read", refreshToken=False)
        if not self.turn:
            self.code = "unusable_answer"
            return self.request(
                "turn/start",
                threadId=self.thread,
                effort=self.body["effort"],
                input=[{"type": "text", "text": self.body["sent"]}],
                **({"outputSchema": self.body["schema"]} if self.body.get("schema") else {}),
            )
        events, self.deferred = self.deferred, []
        for method, params in events:
            if self.notify(method, params) == "":
                return ""
        return None

    def notify(self, method, params):
        """Never mix items, show commentary as an answer or accept a partial result."""
        if method in RECHECK:
            self.changed = True
            return self.advance() if self.turn and not self.pending else None
        # A refusal must discard even a queued request from the same pipe read.
        allowed = ("userMessage", "reasoning", "agentMessage")
        unsafe_item = (
            method in ("item/started", "item/completed") and params["item"]["type"] not in allowed
        )
        if unsafe_item or method == "model/rerouted" or method.startswith(("hook/", "mcpServer/")):
            self.code = "unusable_answer" if self.turn else "isolation_failed"
            raise ValueError
        if not self.thread or params.get("threadId") != self.thread:
            return None
        if self.pending == "turn/start" or (self.turn and self.pending):
            self.deferred.append((method, params))
            return None
        if not self.turn:
            return None
        if method == "turn/completed":
            turn = params["turn"]
            if turn["id"] != self.turn:
                return None
            if (
                turn["status"] == "completed"
                and not turn.get("error")
                and self.final
                and not self.item
            ):
                self.code = None
            else:
                reason = (turn.get("error") or {}).get("codexErrorInfo")
                if reason in ("usageLimitExceeded", "rateLimitExceeded"):
                    self.code = "pending_quota"
                elif reason == "unauthorized":
                    self.code = "signed_out"
            return ""
        if params.get("turnId") != self.turn:
            return None
        if method == "thread/tokenUsage/updated":
            counts = params["tokenUsage"]["total"]
            self.usage = execution.token_counts(
                counts.get("inputTokens"),
                cached=counts.get("cachedInputTokens", 0),
                output=counts.get("outputTokens"),
            )
        elif method in ("item/started", "item/completed"):
            item = params["item"]
            if item["type"] != "agentMessage":
                return None
            if method == "item/started":
                self.item = item["id"] if item.get("phase") in (None, "final_answer") else None
                self.final = None
            elif self.item and item["id"] == self.item:
                self.item = None
                text = item["text"]
                if item.get("phase") in (None, "final_answer") and execution.answer_text(text):
                    self.final = text
        elif method == "item/agentMessage/delta" and self.item and params["itemId"] == self.item:
            delta = params["delta"]
            self.remaining -= len(delta.encode())
            if self.remaining < 0:
                return ""
            if delta:
                self.send(delta)
        return None


def ask(body, ready, folder, send):
    """Start one server in an empty directory. Any missing proof prevents a turn."""
    executable = detection.find_cli("codex")
    if not executable:
        return {"code": "not_installed"}
    work = folder / "work"
    work.mkdir()
    if any((path / ".git").exists() for path in work.parents):
        return {"code": "unavailable"}
    turn = Turn(body, ready, send)
    first = turn.request(
        "initialize",
        clientInfo={"name": "chai", "version": __version__},
        capabilities={"experimentalApi": True},
    )
    try:
        result = execute(
            _command(executable, folder),
            detection.environment("codex", answer=True),
            work,
            first,
            TIMEOUT,
            limit=4 << 20,
            reply=turn.reply,
            keep_stdout=False,
            on_sent=turn.sent,
        )
    except OSError, ValueError, RecursionError, KeyError, TypeError, AttributeError:
        return {"code": turn.code or "unusable_answer"}
    if turn.usage:
        print(encode({"used": turn.usage}), flush=True)
    if result is None:
        return {"code": "timeout"}
    if turn.code or result[0]:
        return {"code": turn.code or "unusable_answer"}
    if turn.preview:
        return {"account": turn.preview}
    return {"proposal": {"text": turn.final}}
