"""Which ads have a title close to the work the person looks for, so that they are read early."""

import re

from ...career.preferences import looking_for_lines
from .. import search_proposal
from ..duplicate_signals import _fold, words

# How First steps begins the lines with the job titles and the places: BEGINS in
# frontend/src/screens/setup/model.ts.
ROLES = "Roles: "
WHERE = "Where: "


def wished_places(lines):
    """What the person wrote behind "Where:", or an empty text."""
    return "; ".join(line.removeprefix(WHERE) for line in lines if line.startswith(WHERE))


def close_titles(conn):
    """A test for ads with all words of a job title the person wrote, or of one the agent named
    for them. None without either.
    """
    near = (search_proposal.load(conn) or {}).get("near_titles", [])
    own = [
        title
        for line in looking_for_lines(conn)
        if line.startswith(ROLES)
        for title in re.split(r"[,;/|\n]", line.removeprefix(ROLES))
    ]
    wished = [title for text in near + own if (title := set(words(_fold(text))))]
    if not wished:
        return None

    def is_close_title(title):
        """Whether ``title`` has every word of a wished one, in any order."""
        found = set(words(_fold(title)))
        return any(title <= found for title in wished)

    return is_close_title
