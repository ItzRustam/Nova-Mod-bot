"""SQLite persistence layer for moderation cases, warnings, notes, and settings."""

from __future__ import annotations

import asyncio
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from config import ALLOWED_GUILD_ID, DB_PATH, ensure_data_dir


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


class ModerationDatabase:
    """Thread-safe SQLite wrapper for moderation data."""

    def __init__(self, db_path: Path | str = DB_PATH) -> None:
        self.db_path = Path(db_path)
        self._lock = asyncio.Lock()
        if str(self.db_path) != ":memory:":
            ensure_data_dir()
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._conn:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA foreign_keys=ON;")
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS cases (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    guild_id INTEGER NOT NULL,
                    action TEXT NOT NULL,
                    user_id INTEGER NOT NULL,
                    moderator_id INTEGER NOT NULL,
                    reason TEXT NOT NULL,
                    duration_seconds INTEGER,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_cases_guild_user
                    ON cases (guild_id, user_id);

                CREATE TABLE IF NOT EXISTS warnings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    case_id INTEGER NOT NULL,
                    guild_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    moderator_id INTEGER NOT NULL,
                    reason TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    active INTEGER NOT NULL DEFAULT 1,
                    FOREIGN KEY (case_id) REFERENCES cases(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_warnings_guild_user_active
                    ON warnings (guild_id, user_id, active);

                CREATE TABLE IF NOT EXISTS notes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    guild_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    moderator_id INTEGER NOT NULL,
                    note TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS guild_settings (
                    guild_id INTEGER PRIMARY KEY,
                    modlog_channel_id INTEGER,
                    welcome_log_channel_id INTEGER,
                    auto_warn_timeout INTEGER NOT NULL DEFAULT 3,
                    auto_warn_kick INTEGER NOT NULL DEFAULT 5,
                    auto_warn_ban INTEGER NOT NULL DEFAULT 7,
                    automod_spam INTEGER NOT NULL DEFAULT 1,
                    automod_invites INTEGER NOT NULL DEFAULT 1,
                    automod_links INTEGER NOT NULL DEFAULT 0,
                    automod_mentions INTEGER NOT NULL DEFAULT 1,
                    automod_caps INTEGER NOT NULL DEFAULT 0,
                    spam_limit INTEGER NOT NULL DEFAULT 5,
                    spam_window INTEGER NOT NULL DEFAULT 6,
                    mention_limit INTEGER NOT NULL DEFAULT 5
                );

                CREATE TABLE IF NOT EXISTS banned_words (
                    guild_id INTEGER NOT NULL,
                    word TEXT NOT NULL,
                    PRIMARY KEY (guild_id, word)
                );

                CREATE TABLE IF NOT EXISTS automod_exemptions (
                    guild_id INTEGER NOT NULL,
                    target_type TEXT NOT NULL,
                    target_id INTEGER NOT NULL,
                    PRIMARY KEY (guild_id, target_type, target_id)
                );

                CREATE TABLE IF NOT EXISTS app_state (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at REAL NOT NULL
                );
                """
            )
            self._conn.execute(
                "INSERT OR IGNORE INTO guild_settings (guild_id) VALUES (?)",
                (ALLOWED_GUILD_ID,),
            )

    def close(self) -> None:
        """Close the database connection."""
        self._conn.close()

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------
    def get_settings_sync(self, guild_id: int = ALLOWED_GUILD_ID) -> dict[str, Any]:
        """Return settings dictionary for the guild, creating defaults if missing."""
        with self._conn:
            self._conn.execute(
                "INSERT OR IGNORE INTO guild_settings (guild_id) VALUES (?)",
                (guild_id,),
            )
            row = self._conn.execute(
                "SELECT * FROM guild_settings WHERE guild_id = ?",
                (guild_id,),
            ).fetchone()
        return dict(row)

    async def get_settings(self, guild_id: int = ALLOWED_GUILD_ID) -> dict[str, Any]:
        async with self._lock:
            return self.get_settings_sync(guild_id)

    async def update_setting(
        self, key: str, value: Any, guild_id: int = ALLOWED_GUILD_ID
    ) -> dict[str, Any]:
        allowed_keys = {
            "modlog_channel_id",
            "welcome_log_channel_id",
            "auto_warn_timeout",
            "auto_warn_kick",
            "auto_warn_ban",
            "automod_spam",
            "automod_invites",
            "automod_links",
            "automod_mentions",
            "automod_caps",
            "spam_limit",
            "spam_window",
            "mention_limit",
        }
        if key not in allowed_keys:
            raise ValueError(f"Unsupported setting key: {key}")
        async with self._lock:
            with self._conn:
                self._conn.execute(
                    "INSERT OR IGNORE INTO guild_settings (guild_id) VALUES (?)",
                    (guild_id,),
                )
                self._conn.execute(
                    f"UPDATE guild_settings SET {key} = ? WHERE guild_id = ?",
                    (value, guild_id),
                )
            return self.get_settings_sync(guild_id)

    # ------------------------------------------------------------------
    # Cases & Warnings
    # ------------------------------------------------------------------
    async def create_case(
        self,
        action: str,
        user_id: int,
        moderator_id: int,
        reason: str,
        duration_seconds: int | None = None,
        guild_id: int = ALLOWED_GUILD_ID,
    ) -> dict[str, Any]:
        created_at = utc_now_iso()
        async with self._lock:
            with self._conn:
                cursor = self._conn.execute(
                    """
                    INSERT INTO cases
                        (guild_id, action, user_id, moderator_id, reason, duration_seconds, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (guild_id, action, user_id, moderator_id, reason, duration_seconds, created_at),
                )
                case_id = cursor.lastrowid
                row = self._conn.execute(
                    "SELECT * FROM cases WHERE id = ?", (case_id,)
                ).fetchone()
            return dict(row)

    async def get_case(
        self, case_id: int, guild_id: int = ALLOWED_GUILD_ID
    ) -> dict[str, Any] | None:
        async with self._lock:
            row = self._conn.execute(
                "SELECT * FROM cases WHERE id = ? AND guild_id = ?",
                (case_id, guild_id),
            ).fetchone()
            return dict(row) if row else None

    async def update_case_reason(
        self, case_id: int, reason: str, guild_id: int = ALLOWED_GUILD_ID
    ) -> dict[str, Any] | None:
        async with self._lock:
            with self._conn:
                cur = self._conn.execute(
                    "UPDATE cases SET reason = ? WHERE id = ? AND guild_id = ?",
                    (reason, case_id, guild_id),
                )
                if cur.rowcount == 0:
                    return None
                self._conn.execute(
                    "UPDATE warnings SET reason = ? WHERE case_id = ? AND guild_id = ?",
                    (reason, case_id, guild_id),
                )
                row = self._conn.execute(
                    "SELECT * FROM cases WHERE id = ?", (case_id,)
                ).fetchone()
            return dict(row) if row else None

    async def get_user_cases(
        self, user_id: int, limit: int = 15, guild_id: int = ALLOWED_GUILD_ID
    ) -> list[dict[str, Any]]:
        async with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM cases
                WHERE guild_id = ? AND user_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (guild_id, user_id, limit),
            ).fetchall()
            return [dict(r) for r in rows]

    async def add_warning(
        self,
        user_id: int,
        moderator_id: int,
        reason: str,
        guild_id: int = ALLOWED_GUILD_ID,
    ) -> tuple[dict[str, Any], int]:
        """Create a WARN case + active warning and return (case_dict, active_warn_count)."""
        created_at = utc_now_iso()
        async with self._lock:
            with self._conn:
                c_cur = self._conn.execute(
                    """
                    INSERT INTO cases
                        (guild_id, action, user_id, moderator_id, reason, duration_seconds, created_at)
                    VALUES (?, 'WARN', ?, ?, ?, NULL, ?)
                    """,
                    (guild_id, user_id, moderator_id, reason, created_at),
                )
                case_id = c_cur.lastrowid
                self._conn.execute(
                    """
                    INSERT INTO warnings
                        (case_id, guild_id, user_id, moderator_id, reason, created_at, active)
                    VALUES (?, ?, ?, ?, ?, ?, 1)
                    """,
                    (case_id, guild_id, user_id, moderator_id, reason, created_at),
                )
                case_row = self._conn.execute(
                    "SELECT * FROM cases WHERE id = ?", (case_id,)
                ).fetchone()
                count_row = self._conn.execute(
                    "SELECT COUNT(*) AS cnt FROM warnings WHERE guild_id = ? AND user_id = ? AND active = 1",
                    (guild_id, user_id),
                ).fetchone()
            return dict(case_row), int(count_row["cnt"])

    async def get_warnings(
        self, user_id: int, active_only: bool = True, guild_id: int = ALLOWED_GUILD_ID
    ) -> list[dict[str, Any]]:
        async with self._lock:
            query = "SELECT * FROM warnings WHERE guild_id = ? AND user_id = ?"
            params: list[Any] = [guild_id, user_id]
            if active_only:
                query += " AND active = 1"
            query += " ORDER BY id DESC"
            rows = self._conn.execute(query, params).fetchall()
            return [dict(r) for r in rows]

    async def deactivate_warning_by_case(
        self, case_id: int, guild_id: int = ALLOWED_GUILD_ID
    ) -> bool:
        async with self._lock:
            with self._conn:
                cur = self._conn.execute(
                    "UPDATE warnings SET active = 0 WHERE case_id = ? AND guild_id = ? AND active = 1",
                    (case_id, guild_id),
                )
                return cur.rowcount > 0

    async def clear_warnings(
        self, user_id: int, guild_id: int = ALLOWED_GUILD_ID
    ) -> int:
        async with self._lock:
            with self._conn:
                cur = self._conn.execute(
                    "UPDATE warnings SET active = 0 WHERE guild_id = ? AND user_id = ? AND active = 1",
                    (guild_id, user_id),
                )
                return cur.rowcount

    # ------------------------------------------------------------------
    # Staff Notes
    # ------------------------------------------------------------------
    async def add_note(
        self,
        user_id: int,
        moderator_id: int,
        note: str,
        guild_id: int = ALLOWED_GUILD_ID,
    ) -> dict[str, Any]:
        created_at = utc_now_iso()
        async with self._lock:
            with self._conn:
                cur = self._conn.execute(
                    """
                    INSERT INTO notes (guild_id, user_id, moderator_id, note, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (guild_id, user_id, moderator_id, note, created_at),
                )
                row = self._conn.execute(
                    "SELECT * FROM notes WHERE id = ?", (cur.lastrowid,)
                ).fetchone()
            return dict(row)

    async def get_notes(
        self, user_id: int, guild_id: int = ALLOWED_GUILD_ID
    ) -> list[dict[str, Any]]:
        async with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM notes WHERE guild_id = ? AND user_id = ? ORDER BY id DESC LIMIT 20",
                (guild_id, user_id),
            ).fetchall()
            return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # AutoMod word list & exemptions
    # ------------------------------------------------------------------
    async def add_banned_word(self, word: str, guild_id: int = ALLOWED_GUILD_ID) -> bool:
        cleaned = word.strip().lower()
        if not cleaned:
            return False
        async with self._lock:
            with self._conn:
                cur = self._conn.execute(
                    "INSERT OR IGNORE INTO banned_words (guild_id, word) VALUES (?, ?)",
                    (guild_id, cleaned),
                )
                return cur.rowcount > 0

    async def remove_banned_word(self, word: str, guild_id: int = ALLOWED_GUILD_ID) -> bool:
        cleaned = word.strip().lower()
        async with self._lock:
            with self._conn:
                cur = self._conn.execute(
                    "DELETE FROM banned_words WHERE guild_id = ? AND word = ?",
                    (guild_id, cleaned),
                )
                return cur.rowcount > 0

    async def get_banned_words(self, guild_id: int = ALLOWED_GUILD_ID) -> list[str]:
        async with self._lock:
            rows = self._conn.execute(
                "SELECT word FROM banned_words WHERE guild_id = ? ORDER BY word ASC",
                (guild_id,),
            ).fetchall()
            return [r["word"] for r in rows]

    async def set_exemption(
        self,
        target_type: str,
        target_id: int,
        exempt: bool,
        guild_id: int = ALLOWED_GUILD_ID,
    ) -> None:
        if target_type not in {"role", "channel"}:
            raise ValueError("target_type must be 'role' or 'channel'")
        async with self._lock:
            with self._conn:
                if exempt:
                    self._conn.execute(
                        "INSERT OR IGNORE INTO automod_exemptions (guild_id, target_type, target_id) VALUES (?, ?, ?)",
                        (guild_id, target_type, target_id),
                    )
                else:
                    self._conn.execute(
                        "DELETE FROM automod_exemptions WHERE guild_id = ? AND target_type = ? AND target_id = ?",
                        (guild_id, target_type, target_id),
                    )

    async def get_exemptions(
        self, guild_id: int = ALLOWED_GUILD_ID
    ) -> dict[str, set[int]]:
        async with self._lock:
            rows = self._conn.execute(
                "SELECT target_type, target_id FROM automod_exemptions WHERE guild_id = ?",
                (guild_id,),
            ).fetchall()
            result: dict[str, set[int]] = {"role": set(), "channel": set()}
            for row in rows:
                result[row["target_type"]].add(int(row["target_id"]))
            return result
