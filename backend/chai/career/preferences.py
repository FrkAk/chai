"""Preferences: what the owner wants, in their own words.

Five sections hold short statements (plain text, Markdown allowed):

- ``looking_for``: I look for;
- ``ruled_out``: I rule out;
- ``facts``: facts about me (eligibility, availability, salary, ...);
- ``writing``: writing rules for documents, each for ``all`` documents, the ``cv``
  or the ``letter``;
- ``working_with_me``: instructions the agent follows.

An agent reads and applies the statements. A write replaces one whole section
and names the section's version. ``working_with_me`` binds every later agent, so what an
agent writes there waits (setting ``waiting_rules``) until the owner accepts it. No agent
and no run of chai reads a waiting rule. In the other sections the owner can put back
the list from before the first change to an existing line. Only an explicit decision
ends that choice.

The ``workspace`` setting holds ``ask_again_days`` and ``no_reply_days`` for applications and
``spoken_languages`` for judging jobs and filtering the list, and the ``country`` the person
lives in. The optional ``city`` is where they want to work and how far from it.
"""

from __future__ import annotations

import json
import re
from contextlib import nullcontext
from functools import cache
from importlib import resources
from typing import Literal

from pydantic import Field, field_validator, model_validator

from ..actors import current_actor, require_owner
from ..common import encode, now, visible_text
from ..errors import DomainError, conflict
from ..language_signals import normalize_languages
from ..models import Input, NonBlank
from ..store import events
from .outgoing import job_facts, private_words
from .profile_chat import check_list_removal
from .records import _setting, _write_setting

SECTIONS = ("looking_for", "ruled_out", "facts", "writing", "working_with_me")
SECTION_TITLES = {
    "looking_for": "I look for",
    "ruled_out": "I rule out",
    "facts": "Facts about me",
    "writing": "Writing rules",
    "working_with_me": "Rules for agents",
}
SECTION_DESCRIPTIONS = {
    "looking_for": "Roles, places, companies and conditions that make a job worth a look.",
    "ruled_out": "What makes a job not worth applying to.",
    "facts": "What employers ask about: eligibility, availability, notice, salary.",
    "writing": "How CVs and letters are written. Each rule is for all documents, the CV or the letter.",
    "working_with_me": "Instructions the agent follows when it works for you.",
}
Section = Literal["looking_for", "ruled_out", "facts", "writing", "working_with_me"]
Scope = Literal["all", "cv", "letter"]
MAX_TEXT = 2000
MAX_ITEMS = 200

RULES = "working_with_me"
WAITING_KEY = "waiting_rules"
BEFORE_PREFIX = "preferences_before:"
MAX_WAITING = 20

SETTINGS_KEY = "workspace"
DEFAULT_REPLY_DAYS = 30
SETTINGS_DEFAULTS = {
    "ask_again_days": 14,
    "no_reply_days": DEFAULT_REPLY_DAYS,
    "spoken_languages": [],
    "country": "",
    "city": None,
}
_CODE = re.compile(r"^[a-z]{2}$")


class PreferenceItem(Input):
    text: NonBlank = Field(min_length=1, max_length=MAX_TEXT, description="In the owner's words.")
    scope: Scope | None = Field(
        default=None,
        description="writing only: all, cv or letter; all when omitted.",
    )


class PreferencesUpdate(Input):
    """The whole new list of a section's statements, in order."""

    expected_version: int = Field(ge=0, strict=True, description="The section's current version.")
    items: list[PreferenceItem] = Field(
        max_length=MAX_ITEMS,
        description=f"The whole section, in order (each at most {MAX_TEXT} characters).",
    )
    decision: Literal["keep", "put_back"] | None = Field(
        default=None,
        description="Owner only. Choose the current or earlier list and send its items unchanged.",
        json_schema_extra={"x-owner-only": True},
    )


class RuleDecision(Input):
    """The owner's answer to a rule an agent wrote."""

    expected_version: int = Field(ge=0, strict=True, description="The section's current version.")
    text: str = Field(min_length=1, max_length=MAX_TEXT, description="The waiting rule, unchanged.")
    accept: bool = Field(description="true makes it a rule; false removes it.")


class Circle(Input):
    """A confirmed place ID and distance in kilometres."""

    id: int = Field(gt=0, le=2**31 - 1, strict=True)
    km: int = Field(ge=0, le=200, strict=True)


class CityChoice(Circle):
    """The centre the owner picked and the distance in kilometres."""

    distinguish: bool = True


class SettingsUpdate(Input):
    """Omitted settings stay as they are."""

    expected_version: int = Field(
        ge=0, strict=True, description="The settings' version (0 before the first save)."
    )
    ask_again_days: int | None = Field(
        default=None,
        ge=1,
        le=365,
        strict=True,
        description="Quiet days before suggesting a follow-up, at most no_reply_days.",
    )
    no_reply_days: int | None = Field(
        default=None,
        ge=1,
        le=365,
        strict=True,
        description="Days without an answer after which an application is overdue.",
    )
    spoken_languages: list[str] | None = Field(
        default=None,
        max_length=50,
        description="ISO 639-1 codes such as en or de.",
    )

    city: CityChoice | None = Field(default=None, json_schema_extra={"x-owner-only": True})
    country: str | None = Field(
        default=None,
        max_length=2,
        description="Where the owner lives, as an ISO 3166-1 code such as DE. Empty: not said.",
    )

    @field_validator("country")
    @classmethod
    def known_country(cls, value):
        """Accept only a code of the list, so that no other word can stand there."""
        if value and value.upper() not in countries():
            raise ValueError("Use an ISO 3166-1 code such as DE or AT.")
        return value and value.upper()

    @field_validator("spoken_languages")
    @classmethod
    def codes(cls, value):
        if value is None:
            return value
        codes = normalize_languages([item for item in value if item.strip()])
        wrong = [code for code in codes if not _CODE.match(code)]
        if wrong:
            raise ValueError(
                "Use ISO 639-1 codes such as en, de or it; unknown: " + ", ".join(wrong) + "."
            )
        return codes

    @model_validator(mode="after")
    def no_nulls(self):
        for key in self.model_fields_set & SETTINGS_DEFAULTS.keys() - {"city"}:
            if getattr(self, key) is None:
                raise ValueError(f"{key} cannot be null; omit it to keep the current value.")
        return self


@cache
def countries():
    """The English name of each country by its ISO 3166-1 code."""
    table = resources.files("tzdata") / "zoneinfo" / "iso3166.tab"
    lines = table.read_text(encoding="utf-8").splitlines()
    return dict(line.split("\t") for line in lines if line and not line.startswith("#"))


def section_name(section):
    if section not in SECTIONS:
        raise DomainError(
            404, "not_found", "There are these sections: " + ", ".join(SECTIONS) + "."
        )
    return section


def _section_row(conn, section):
    row = conn.execute(
        "SELECT section,items,version,updated_at,updated_by FROM preference_sections WHERE section=?",
        (section,),
    ).fetchone()
    if row is None:  # a database written by hand; the schema inserts all five
        conn.execute("INSERT INTO preference_sections(section) VALUES(?)", (section,))
        return _section_row(conn, section)
    return row


def section_record(row):
    section = row[0]
    return {
        "section": section,
        "title": SECTION_TITLES[section],
        "description": SECTION_DESCRIPTIONS[section],
        "items": json.loads(row[1]),
        "version": row[2],
        "updated_at": row[3],
        "updated_by": row[4],
    }


def read_sections(conn):
    """Every section in display order."""
    rows = {
        row[0]: row
        for row in conn.execute(
            "SELECT section,items,version,updated_at,updated_by FROM preference_sections"
        )
    }
    return [
        section_record(rows[name] if name in rows else _section_row(conn, name))
        for name in SECTIONS
    ]


def looking_for_lines(conn):
    """The lines of "I look for", in the owner's order."""
    return [item["text"] for item in json.loads(_section_row(conn, "looking_for")["items"])]


def waiting_rules(conn):
    """The rules agents wrote that the owner has not decided about, oldest first."""
    row = conn.execute("SELECT data FROM settings WHERE key=?", (WAITING_KEY,)).fetchone()
    return json.loads(row[0]) if row else []


def _keep_waiting(conn, waiting):
    conn.execute(
        "INSERT INTO settings(key,data,updated_at) VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET "
        "data=excluded.data,version=settings.version+1,updated_at=excluded.updated_at",
        (WAITING_KEY, encode(waiting), now()),
    )


def _propose_rules(conn, record, items, actor):
    """Keep an agent's new rules for the owner to decide; the section stays as it is.

    A waiting rule has no characters the owner would not see before saying yes.
    """
    if items == record["items"]:
        return record
    waiting = waiting_rules(conn)
    known = {visible_text(item["text"]) for item in [*record["items"], *waiting]}
    texts = dict.fromkeys(visible_text(item["text"]).strip() for item in items)
    new = [text for text in texts if text and text not in known]
    if len(waiting) + len(new) > MAX_WAITING:
        raise DomainError(
            422, "rules_waiting", "Too many rules wait for the owner already. Ask them to decide."
        )
    if new:
        stamp = now()
        waiting += [{"text": text, "by": actor.label, "at": stamp} for text in new]
        _keep_waiting(conn, waiting)
        events.record(
            conn, "rules_proposed", subject=("preferences", RULES), payload={"items": len(new)}
        )
    return record | {
        "hint": "The rules are unchanged. A rule you add or reword waits until the owner accepts "
        "it in Settings, Connections; tell them. Only the owner removes or reorders rules."
    }


def _workspace_settings(conn):
    """Effective settings and the keys the workspace has actually saved."""
    row = conn.execute(
        "SELECT data,version,updated_at FROM settings WHERE key=?", (SETTINGS_KEY,)
    ).fetchone()
    data = json.loads(row[0]) if row else {}
    settings = {key: data.get(key, default) for key, default in SETTINGS_DEFAULTS.items()}
    days = settings["no_reply_days"]
    if not isinstance(days, int) or isinstance(days, bool) or days < 1:
        settings["no_reply_days"] = DEFAULT_REPLY_DAYS
        data.pop("no_reply_days", None)
    if "ask_again_days" not in data:
        settings["ask_again_days"] = min(settings["ask_again_days"], settings["no_reply_days"])
    return {
        **settings,
        "version": row[1] if row else 0,
        "updated_at": row[2] if row else None,
    }, data.keys()


def settings_record(conn):
    """Workspace settings with their shared version and defaults."""
    return _workspace_settings(conn)[0]


def spoken_languages(conn):
    return settings_record(conn)["spoken_languages"]


def waiting_periods(conn):
    """Return both thresholds and the source of the no-reply period."""
    settings, saved = _workspace_settings(conn)
    source = "settings" if "no_reply_days" in saved else "default"
    return settings["ask_again_days"], settings["no_reply_days"], source


class PreferencesService:
    def __init__(self, workspace):
        self.workspace = workspace
        self.db = workspace.db

    def get_preferences(self) -> dict:
        """Only the owner sees earlier lists and rules waiting for a decision."""
        with self.db.connect() as conn:
            # Read the choices and the versions they belong to in one snapshot.
            conn.execute("BEGIN")
            sections = read_sections(conn)
            if current_actor().label == "owner":
                for section in sections:
                    name = section["section"]
                    if name == RULES:
                        section["waiting"] = waiting_rules(conn)
                    elif before := _setting(conn, BEFORE_PREFIX + name, None)["data"]:
                        section["before"] = before
            return {"sections": sections, "settings": settings_record(conn)}

    def update_preferences(self, section: str, value: PreferencesUpdate) -> dict:
        """Replace a section's statements with the given list, naming the section's version."""
        section = section_name(section)
        value = (
            value
            if isinstance(value, PreferencesUpdate)
            else PreferencesUpdate.model_validate(value)
        )
        if "decision" in value.model_fields_set:
            require_owner("choose between the current and earlier lists")
        items = []
        for item in value.items:
            if section == "writing":
                items.append({"text": item.text, "scope": item.scope or "all"})
            elif item.scope is not None:
                raise DomainError(
                    422, "preferences_scope", "Only writing rules have a scope (all, cv or letter)."
                )
            else:
                items.append({"text": item.text})
        actor = current_actor()
        with self.db.transaction() as conn:
            row = _section_row(conn, section)
            if row[2] != value.expected_version:
                conflict(details={"current_version": row[2], "id": section, "section": section})
            if section == RULES and actor.is_agent:
                return _propose_rules(conn, section_record(row), items, actor)
            if section in ("looking_for", "ruled_out") and not actor.is_agent:
                check_list_removal(conn, row["items"], items, desk=False)
            return self._save_section(conn, row, items, value.decision)

    @staticmethod
    def _save_section(conn, row, items, decision=None):
        """Save the list and the owner's way back in the same transaction."""
        section, version = row["section"], row["version"] + 1
        actor, stamp = current_actor(), now()
        previous = json.loads(row["items"])
        key = BEFORE_PREFIX + section
        if decision:
            before = _setting(conn, key, None)["data"]
            if not before or items != (previous if decision == "keep" else before["items"]):
                raise DomainError(422, "list_choice", "Choose one of the two lists as it stands.")
            conn.execute("DELETE FROM settings WHERE key=?", (key,))
        # Even keeping the current list advances the version for other windows.
        elif previous == items:
            return section_record(row)
        if section == RULES:
            # Writing a waiting rule is a yes to it: once deleted, it does not wait again.
            rules = {item["text"] for item in items}
            waiting = waiting_rules(conn)
            left = [item for item in waiting if item["text"] not in rules]
            if left != waiting:
                _keep_waiting(conn, left)
        elif actor.is_agent:
            # Additions leave every old item in order, including repeated lines and scopes.
            remaining = iter(items)
            if not all(item in remaining for item in previous):
                before = {"items": previous, "by": actor.label, "at": stamp}
                conn.execute(
                    "INSERT INTO settings(key,data,updated_at) VALUES(?,?,?) "
                    "ON CONFLICT(key) DO NOTHING",
                    (key, encode(before), stamp),
                )
        conn.execute(
            "UPDATE preference_sections SET items=?,version=?,updated_at=?,updated_by=? "
            "WHERE section=?",
            (encode(items), version, stamp, actor.label, section),
        )
        if section == "facts":
            # Removing a line ends its tick, even if somebody adds it again later.
            matching = _setting(conn, "matching", {})
            # Before this version the ticks stood in the permission.
            ticked = matching["data"]
            if "facts" not in ticked:
                ticked = ticked.get("allowed", {})
            if allowed := ticked.get("facts"):
                remaining = job_facts(encode(items), private_words(conn))
                kept = [key for key in allowed if key in remaining]
                if kept != allowed:
                    ticked["facts"] = kept
                    _write_setting(conn, "matching", matching["data"], matching["version"] + 1)
        events.record(
            conn,
            "preferences_updated",
            subject=("preferences", section),
            payload={"section": section, "version": version, "items": len(items)},
        )
        return section_record(_section_row(conn, section))

    def decide_rule(self, value: RuleDecision) -> dict:
        """Make a waiting rule one of the owner's, or remove it."""
        require_owner("decide about a waiting rule")
        with self.db.transaction() as conn:
            row = _section_row(conn, RULES)
            if row["version"] != value.expected_version:
                conflict(details={"current_version": row["version"], "id": RULES})
            items = json.loads(row["items"])
            waiting = waiting_rules(conn)
            left = [item for item in waiting if item["text"] != value.text]
            if left == waiting:
                raise DomainError(404, "not_found", "This rule no longer waits.")
            if value.accept and len(items) >= MAX_ITEMS:
                raise DomainError(422, "rules_full", f"There is room for {MAX_ITEMS} rules.")
            _keep_waiting(conn, left)
            if value.accept:
                record = self._save_section(conn, row, [*items, {"text": value.text}])
            else:
                record = section_record(row)
                events.record(conn, "rule_declined", subject=("preferences", RULES))
            return record | {"waiting": left}

    def update_settings(self, value: SettingsUpdate) -> dict:
        """Change the workspace settings with the version read."""
        value = value if isinstance(value, SettingsUpdate) else SettingsUpdate.model_validate(value)
        changes = value.model_dump(exclude_unset=True, exclude={"expected_version"})
        if "city" in changes:
            require_owner("choose a city for the search")
            if value.city:
                try:
                    changes["city"] = self.workspace.place(
                        value.city.id, distinguish=value.city.distinguish
                    ) | {"km": value.city.km}
                except ValueError as error:
                    raise DomainError(422, "city", "Choose a city from the list.") from error
        with self.db.transaction() as conn:
            current, saved = _workspace_settings(conn)
            if current["version"] != value.expected_version:
                conflict(details={"current_version": current["version"], "id": "settings"})
            data = {key: current[key] for key in SETTINGS_DEFAULTS}
            updated = data | changes
            if "ask_again_days" not in saved and "ask_again_days" not in changes:
                # Leave the default flexible for clients that only set the closing period.
                del updated["ask_again_days"]
            elif updated["ask_again_days"] > updated["no_reply_days"]:
                raise DomainError(422, "waiting_period", "Ask again no later than closing.")
            fields = sorted(name for name in updated if updated[name] != data[name])
            if fields:
                version = current["version"] + 1
                # Another country can change every answer, whatever the languages are.
                carried = "spoken_languages" in fields and "country" not in fields
                with (
                    self.workspace.carry_verdicts(
                        conn, data["spoken_languages"], updated["spoken_languages"]
                    )
                    if carried
                    else nullcontext()
                ):
                    conn.execute(
                        "INSERT INTO settings(key,data,version,updated_at) VALUES(?,?,?,?) "
                        "ON CONFLICT(key) DO UPDATE SET data=excluded.data,"
                        "version=excluded.version,updated_at=excluded.updated_at",
                        (SETTINGS_KEY, encode(updated), version, now()),
                    )
                events.record(
                    conn,
                    "settings_updated",
                    subject=("settings", SETTINGS_KEY),
                    payload={"fields": fields, "version": version},
                )
            return settings_record(conn)
