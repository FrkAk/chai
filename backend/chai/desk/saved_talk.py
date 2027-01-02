"""The talk at a harness that a chat goes on with. Both chats use it the same way.

A chat keeps of it, beside the ID and token counts of the harness: ``holder``, who has it, ``from``,
the number of its first message, ``marker``, and ``known``, what the last finished answer rested on.
"""

from pathlib import Path

from ..assistant import answer, talks
from ..store import chats
from ..store.idempotency import fingerprint

# The same message once more, after a search that the harness asked for.
SEARCHED = (Path(__file__).parent.parent / "cli" / "searched.prompt.txt").read_text()


def holder(provider, account, model):
    """Who has a talk. Only they can go on with it."""
    # Nobody knows which model Antigravity uses when a talk goes on with another one.
    kept = model if provider == "antigravity" else None
    return fingerprint({"account": answer.identity(provider, account), "model": kept})


def new_talk(talk, rows):
    """The number of the first message that the harness knows, if the page shows earlier ones."""
    return talk["from"] if talk and rows[0]["number"] < talk["from"] else None


class SavedTalk:
    """What one answer does with the talk. Without a ``state`` the harness saves nothing."""

    def __init__(self, db, key, message_id, state, goes_on):
        """Begin with the state that the preview read, or with one of a new talk."""
        self.db, self.key, self.message_id = db, key, message_id
        self.state, self.begun, self.anew = state, goes_on, False

    def keep(self, conn, *, answered=False, started=False):
        """Only an answer proves that the harness has what went along."""
        if self.state and "id" in self.state:
            state = self.state if answered else self.state | {"known": None}
            chats.keep_talk(conn, self.key, self.message_id, state, started=started)

    def _told(self, news):
        """The harness gave its talk an ID, or counted its tokens."""
        self.state.update(news)
        with self.db.transaction() as conn:
            self.keep(conn)

    def _accepted(self):
        """The harness has the message. A talk that starts with it takes the place of the last one."""
        with self.db.transaction() as conn:
            self.keep(conn, started=not self.begun)
        self.begun = True
        chats.delivered(self.db, self.key, self.message_id)

    async def run(self, writer, *args, **kwargs):
        """Send one text in this talk."""
        named = {name: self.state[name] for name in ("id", "used") if name in (self.state or {})}
        return await writer.run(
            *args,
            **kwargs,
            background=True,
            on_sent=self._accepted,
            talk=self.state and {"database": talks.database_name(self.db)} | named,
            on_talk=self._told,
        )

    def lost(self, writer):
        """Whether the same message may start a new talk. The harness took nothing."""
        return writer.outcome == ("failed", "session_gone") and not self.anew

    def start_again(self, state):
        """Take the state of a new talk. It happens once for a message."""
        self.state, self.begun, self.anew = state, False, True
