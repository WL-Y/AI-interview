"""Short-lived interview snapshots. One atomic write per accepted state change."""
import asyncio
from hashlib import sha256
from weakref import WeakValueDictionary
from pathlib import Path
import sqlite3
import time
from threading import Lock

from app.models.interview import InterviewContext

TTL_SECONDS = 7200


class SessionStore:
    """No transaction stays open while an external provider is running."""

    def __init__(self, path: str = ""):
        if path:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path or ":memory:", check_same_thread=False)
        self.lock = Lock()
        self._commands: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()
        with self.db:
            self.db.execute("""
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY, owner TEXT NOT NULL, expires REAL NOT NULL,
                    revision INTEGER NOT NULL, snapshot TEXT NOT NULL
                )
            """)
            self.db.execute("CREATE INDEX IF NOT EXISTS expiry ON sessions(expires)")
        self.cleanup()

    def lock_for(self, sid: str) -> asyncio.Lock:
        # Called from the event loop. The command keeps a strong reference until it finishes.
        return self._commands.setdefault(sid, asyncio.Lock())

    def create(self, ctx: InterviewContext, token: str):
        with self.lock, self.db:
            self.db.execute(
                "INSERT INTO sessions VALUES (?, ?, ?, ?, ?)",
                (ctx.session_id, sha256(token.encode()).hexdigest(),
                 ctx.created_at.timestamp() + TTL_SECONDS, ctx.revision, ctx.model_dump_json()),
            )

    def load(self, sid: str, token: str) -> InterviewContext | None:
        with self.lock:
            row = self.db.execute(
                "SELECT snapshot FROM sessions WHERE id=? AND owner=? AND expires>?",
                (sid, sha256(token.encode()).hexdigest(), time.time()),
            ).fetchone()
        if not row:
            return None
        ctx = InterviewContext.model_validate_json(row[0])
        if "followups_enabled" not in ctx.model_fields_set:
            # A pre-M11 session keeps its original questioning mode.
            ctx.followups_enabled = False
            ctx.legacy_questioning = True
        return ctx

    def save(self, ctx: InterviewContext) -> bool:
        version = ctx.revision
        snapshot = ctx.model_copy(update={"revision": version + 1}).model_dump_json()
        with self.lock, self.db:
            saved = self.db.execute(
                "UPDATE sessions SET revision=?, snapshot=? WHERE id=? AND revision=? AND expires>?",
                (version + 1, snapshot, ctx.session_id, version, time.time()),
            ).rowcount == 1
        if saved:
            ctx.revision = version + 1
        return saved

    def cleanup(self):
        with self.lock, self.db:
            self.db.execute("DELETE FROM sessions WHERE expires<=?", (time.time(),))
