"""Operations of the preferences and the workspace settings."""

from ...career.preferences import PreferencesUpdate, RuleDecision, Section, SettingsUpdate
from ..responses import Preferences, PreferenceSection, Settings
from .operation import OWNER, WRITE, WS, operation


@operation("GET /preferences", tags=["preferences"], mcp="workspace_context")
def preferences_get(ws: WS) -> Preferences:
    """Read What I look for, How to write for me and the settings.

    The five sections with their versions, waiting periods and spoken_languages.
    """
    return ws.preferences.get_preferences()


@operation("PUT /preferences/{section}", access=WRITE, tags=["preferences"])
def preferences_update(ws: WS, section: Section, body: PreferencesUpdate) -> PreferenceSection:
    """Replace the lines of one section, only when the owner asked.

    looking_for, ruled_out, facts, writing (scope all, cv, letter) or working_with_me, with
    its version. Keep the owner's wording. An agent's working_with_me items wait for their
    yes.
    """
    return ws.preferences.update_preferences(section, body)


@operation("POST /preferences/working_with_me/decision", access=OWNER, tags=["preferences"])
def preferences_decide(ws: WS, body: RuleDecision) -> PreferenceSection:
    """Accept or remove a rule an agent wrote.

    An accepted rule joins working_with_me, which every agent follows. Until then no agent
    reads it.
    """
    return ws.preferences.decide_rule(body)


@operation("PATCH /settings", access=WRITE, tags=["preferences"])
def settings_update(ws: WS, body: SettingsUpdate) -> Settings:
    """Change ask_again_days, no_reply_days (1-365), spoken_languages or country, with the version.

    Changing spoken_languages (ISO 639-1 codes) also advances the looking_for version.
    """
    return ws.preferences.update_settings(body)
