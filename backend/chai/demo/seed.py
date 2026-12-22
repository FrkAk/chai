"""Seed the demo workspace: one fictional person's job search.

Deniz Kaya lives in Munich and looks for forward deployed and backend roles.
The CV and the letters are real PDFs, which scripts/demo_papers.py prints from the
person's facts; the templates carry the same PDFs as their samples.

The example talk and the dates use SQL, so no program has to answer and the
screens always look current. The services write the rest.
That runs only on a file that carries the demo marker, which ``mark_demo``
writes on a new, empty workspace and nothing else writes.
"""

from ..actors import OWNER, acting_as, token_actor
from .ads import seed_ads
from .applications import seed_applications
from .marker import mark_demo
from .person import seed_person
from .records import Records
from .sources import add_sources, seed_history


def seed_demo(app):
    """Seed the demo workspace into the new, empty workspace of ``app``.

    Returns the agent token "Claude Code" with its secret.
    """
    mark_demo(app.state.workspace)
    with acting_as(OWNER):
        token = app.state.auth.create_token("Claude Code", "agent")
    seed_person(app)
    records = Records(app, token_actor(token["id"], "Claude Code", "agent"), add_sources(app))
    seed_applications(records)
    seed_ads(records)
    seed_history(records)
    return token
