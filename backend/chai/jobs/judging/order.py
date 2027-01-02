"""Which fresh ad to check next, using only the local search index."""

import hashlib
import random
import re
from collections import defaultdict
from itertools import chain, islice, zip_longest

from ...career.background import search_words
from ...career.outgoing import private_words, without
from ...career.preferences import looking_for_lines
from ...common import encode
from .. import search_proposal


def _terms(lines):
    """Quote distinct words as literals, even if they name search operators."""
    words = re.findall(r"[^\W\d_]+", " ".join(lines).lower())
    return " OR ".join(f'"{word}"' for word in dict.fromkeys(words))


def queries(conn):
    """Keep alternative titles without a language label together."""
    private = private_words(conn)
    roles = [
        without(line.removeprefix(search_proposal.ROLES), private, wishes=True)
        for line in looking_for_lines(conn)
        if line.startswith(search_proposal.ROLES)
    ]
    groups = defaultdict(list)
    for title in (search_proposal.load(conn) or {}).get("near_titles", []):
        label, _, phrase = title.replace(" — ", ": ").rpartition(": ")
        if clean := without(phrase, private, wishes=True):
            groups[label].append(clean)
    return _terms(roles), _terms(search_words(conn)), *map(_terms, groups.values())


def ranked(conn, candidates, searches):
    """Combine the three lists, each contributing at most once per ad."""

    def hits(terms):
        """Take the first 500 eligible hits, breaking ties by arrival."""
        if not terms:
            return []
        rows = conn.execute(
            "SELECT rowid FROM jobs_fts WHERE jobs_fts MATCH ? ORDER BY bm25(jobs_fts,3,0,1),rowid",
            (f"{{title posting}} : ({terms})",),
        )
        return list(islice((i for (i,) in rows if i in candidates), 500))

    roles, profile, *languages = searches
    rounds = zip_longest(*map(hits, languages))
    alternatives = dict.fromkeys(i for i in chain.from_iterable(rounds) if i is not None)
    scores = defaultdict(float)
    for source in (hits(roles), hits(profile), islice(alternatives, 500)):
        for position, i in enumerate(source, 1):
            scores[i] += 1 / (60 + position)
    return sorted(candidates, key=lambda i: (-scores.get(i, 0), i))


def choose(order, remaining, turn):
    """Alternate oldest and random outside the first 120 on every fifth automatic turn.

    The name of the turn comes first.
    """
    if turn % 10 == 5:
        return "oldest", min(remaining)
    if turn % 10 == 0:
        outside = remaining.keys() - order[:120]
        if outside:
            return "random", random.choice(sorted(outside))
    return "top", next(i for i in order if i in remaining)


def next_fresh(workspace, conn, starts, turn):
    """Keep the original pool as it drains. A new or edited candidate starts a new order."""
    remaining = {job["rowid"]: job for job, start, _ in starts if not start and job["rank"] == 2}
    searches = queries(conn)
    key = hashlib.sha256(encode(searches).encode()).digest()
    versions = {i: (job["id"], job["content_version"]) for i, job in remaining.items()}
    previous, pool, order = workspace.check_order
    if key != previous or not versions.items() <= pool.items():
        order = ranked(conn, remaining, searches) if any(searches) else list(remaining)
        workspace.check_order = key, versions, order
    name, chosen = choose(order, remaining, turn)
    return dict(remaining[chosen]) | {"turn": name}
