"""Invented people of different professions who look for a job, and answers with searches."""

import json
from pathlib import Path

from chai.career import ProfileUpdate
from chai.career.preferences import PreferencesUpdate, SettingsUpdate
from preparation_fixtures import career_entry

PEOPLE = json.loads((Path(__file__).parent / "corpus" / "searches.json").read_text())


def describe(app, person):
    """Write what a person looks for and their checked background into a new workspace."""
    career, preferences = app.state.career, app.state.preferences
    contact = {"email": "someone@example.org", "phone": "+49 000 5550123", "location": "Hidden Row"}
    career.update_profile(ProfileUpdate(expected_version=1, name=person["name"], **contact))
    for section in ("looking_for", "ruled_out"):
        items = [{"text": line} for line in person[section]]
        preferences.update_preferences(section, PreferencesUpdate(expected_version=0, items=items))
    preferences.update_settings(
        SettingsUpdate(expected_version=0, spoken_languages=person["languages"])
    )
    for entry in person["entries"]:
        career_entry(career, **entry)


def search(query, *, place="Kassel", country="germany", remote=False, because="because you nurse"):
    """One search as an AI program answers it."""
    return {
        "query": query,
        "place": place,
        "country": country,
        "remote": remote,
        "because": because,
    }


def searches(*items, near=()):
    """A whole answer."""
    return {"searches": list(items), "near_titles": list(near)}
