"""Career entries, their highlights and the owner's templates.

``CareerService`` (service.py) is composed of profile.py (the
Profile), entries.py (career entries), highlights.py, templates.py,
imports.py, batches.py, review.py (the owner's verification) and answers.py
(what Profile does not say yet). models.py holds the inputs and defaults,
records.py the row helpers. The tables are ``knowledge`` for the entries and
``claims`` for the highlights.
preferences.py holds the owner's Preferences and the workspace settings.
What a program may read of the person comes from background.py: counted.py counts
years, levels and skills, names.py takes out the names, and outgoing.py finds
contacts.
"""

from .models import (
    DEFAULT_PROFILE,
    CareerDates,
    CareerImport,
    EntryCreate,
    EntryUpdate,
    HighlightCreate,
    HighlightUpdate,
    ImportPreview,
    ProfileUpdate,
    TemplateCreate,
    TemplateUpdate,
)
from .service import CareerService

__all__ = [
    "DEFAULT_PROFILE",
    "CareerDates",
    "CareerImport",
    "CareerService",
    "EntryCreate",
    "EntryUpdate",
    "HighlightCreate",
    "HighlightUpdate",
    "ImportPreview",
    "ProfileUpdate",
    "TemplateCreate",
    "TemplateUpdate",
]
