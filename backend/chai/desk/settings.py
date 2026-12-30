"""The owner chooses an AI program, its model and its effort without granting permission."""

from typing import get_args

from pydantic import Field, model_validator

from ..access import check_owner
from ..ai_runs import OTHER_DEFAULTS, Choice, choices, choose
from ..career.records import _setting, _write_setting
from ..common import check_version
from ..models import Harness
from ..store import events

KEY = "preparation"


class PreparationInput(Choice):
    expected_version: int | None = Field(
        default=None,
        ge=0,
        strict=True,
        description="The version from preparation_get. Omit to save the choice at any version.",
    )
    harness: Harness | None = Field(
        default=None,
        description="Choose a harness or null to clear the choice. Omit to keep it.",
    )

    @model_validator(mode="after")
    def check_change(self):
        """Refuse a request that names nothing to change."""
        if not self.model_fields_set & {"harness", "model", "effort"}:
            raise ValueError("Name a harness, a model or an effort.")
        return self


def _read(conn):
    """Read what the owner chose and the version together."""
    setting = _setting(conn, KEY, {})
    data = setting["data"] if isinstance(setting["data"], dict) else {}
    harness = data.get("harness")
    return {
        "harness": harness if harness in get_args(Harness) else None,
        "version": setting["version"],
    } | choices(data)


def read(workspace, request):
    """Check the current owner after waiting for any restore."""
    with workspace.db.lock, workspace.db.connect() as conn:
        check_owner(workspace, conn, request, "manage preparation")
        return _read(conn) | {"defaults": OTHER_DEFAULTS.model_dump()}


def update(workspace, body, request=None):
    """Save the program, its model and its effort independently of job checks."""
    workspace.ai.check_model(body, workspace.demo)
    with workspace.db.transaction() as conn:
        check_owner(workspace, conn, request, "manage preparation")
        current = _read(conn)
        check_version({"id": KEY, **current}, body.expected_version)
        version = current.pop("version")
        fields = choose(current, body)
        if "harness" in body.model_fields_set and body.harness != current["harness"]:
            current["harness"] = body.harness
            fields.append("harness")
        if fields:
            version += 1
            _write_setting(conn, KEY, current, version)
            payload = {
                "fields": sorted(fields),
                "harness": current["harness"],
                "provider": body.provider,
                "version": version,
            }
            events.record(conn, "preparation_updated", ("settings", KEY), payload)
        return current | {"version": version, "defaults": OTHER_DEFAULTS.model_dump()}
