"""SQLite persistence for profiles and the append-only interaction log.

Kept in its own file (data/user_profiles.db) because the phone catalog
database is opened read-only by Module A.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

from .models import InteractionEvent, UserProfile

BASE_DIR = Path(__file__).resolve().parents[3]
DEFAULT_DB_PATH = BASE_DIR / "data" / "user_profiles.db"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS profiles (
    user_id    TEXT PRIMARY KEY,
    data       TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS interactions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    TEXT NOT NULL,
    event_type TEXT NOT NULL,
    phone_slug TEXT,
    value      REAL,
    feature    TEXT,
    note       TEXT NOT NULL DEFAULT '',
    session_id TEXT NOT NULL DEFAULT '',
    timestamp  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_interactions_user ON interactions(user_id, id);
"""


class ProfileStore:
    """Thread-safe store. Pass ':memory:' for tests."""

    def __init__(self, path: str | Path = DEFAULT_DB_PATH) -> None:
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False, timeout=5.0)
        self._conn.row_factory = sqlite3.Row
        with self._lock, self._conn:
            self._conn.executescript(_SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def __enter__(self) -> "ProfileStore":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- profiles -------------------------------------------------------- #
    def load_profile(self, user_id: str) -> UserProfile | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT data FROM profiles WHERE user_id = ?", (user_id,)).fetchone()
        return UserProfile.from_dict(json.loads(row["data"])) if row else None

    def _upsert(self, profile: UserProfile) -> None:
        self._conn.execute(
            "INSERT INTO profiles(user_id, data, updated_at) VALUES (?,?,?) "
            "ON CONFLICT(user_id) DO UPDATE SET data=excluded.data, updated_at=excluded.updated_at",
            (profile.user_id, json.dumps(profile.to_dict(), ensure_ascii=False), profile.updated_at))

    def save_profile(self, profile: UserProfile) -> None:
        with self._lock, self._conn:
            self._upsert(profile)

    # -- interactions ---------------------------------------------------- #
    def commit(self, profile: UserProfile, event: InteractionEvent | None = None) -> None:
        """Atomically append the event and save the resulting profile."""
        with self._lock, self._conn:
            if event is not None:
                self._conn.execute(
                    "INSERT INTO interactions(user_id,event_type,phone_slug,value,feature,note,session_id,timestamp)"
                    " VALUES (?,?,?,?,?,?,?,?)",
                    (event.user_id, event.event_type, event.phone_slug, event.value,
                     event.feature, event.note, event.session_id, event.timestamp))
            self._upsert(profile)

    def list_events(self, user_id: str, limit: int | None = None) -> list[InteractionEvent]:
        """Oldest first; with limit, the most recent `limit` events (still oldest first)."""
        sql = "SELECT * FROM interactions WHERE user_id = ? ORDER BY id DESC"
        params: list[Any] = [user_id]
        if limit is not None:
            sql += " LIMIT ?"
            params.append(limit)
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [InteractionEvent.from_dict({k: r[k] for k in r.keys() if k != "id"})
                for r in reversed(rows)]

    # -- privacy --------------------------------------------------------- #
    def export_user(self, user_id: str) -> dict[str, Any]:
        profile = self.load_profile(user_id)
        return {"profile": profile.to_dict() if profile else None,
                "events": [e.to_dict() for e in self.list_events(user_id)]}

    def delete_user(self, user_id: str) -> None:
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM interactions WHERE user_id = ?", (user_id,))
            self._conn.execute("DELETE FROM profiles WHERE user_id = ?", (user_id,))
