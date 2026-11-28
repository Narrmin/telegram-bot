"""Database connection manager and schema initialization.

Uses aiosqlite with a singleton connection pattern.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional
import aiosqlite

# Default database directory (project root, parent of 'database' folder)
DEFAULT_DB_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = DEFAULT_DB_DIR / "bot_data.db"


class DatabaseManager:
    """Singleton async database manager for aiosqlite."""

    _instance: Optional[DatabaseManager] = None
    _connection: Optional[aiosqlite.Connection] = None
    _db_path: Path = DEFAULT_DB_PATH

    def __new__(cls, *args, **kwargs) -> DatabaseManager:
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    @classmethod
    def set_db_path(cls, path: str | Path) -> None:
        """Set or update the database file path."""
        cls._db_path = Path(path)

    @classmethod
    def get_db_path(cls) -> Path:
        """Return the active database file path (respects DB_PATH environment variable)."""
        env_path = os.getenv("DB_PATH")
        if env_path:
            return Path(env_path)
        return cls._db_path

    @classmethod
    async def get_connection(cls) -> aiosqlite.Connection:
        """
        Get or initialize the singleton database connection.
        Configures row_factory to aiosqlite.Row for dictionary-like column access.
        Enables WAL mode and foreign key constraints for SQLite.
        """
        if cls._connection is None:
            db_path = cls.get_db_path()
            # Ensure parent directory exists
            db_path.parent.mkdir(parents=True, exist_ok=True)
            conn = await aiosqlite.connect(str(db_path))
            conn.row_factory = aiosqlite.Row
            # Enable foreign keys and Write-Ahead Logging (WAL) mode
            await conn.execute("PRAGMA foreign_keys = ON;")
            await conn.execute("PRAGMA journal_mode = WAL;")
            cls._connection = conn
        return cls._connection

    @classmethod
    async def close_connection(cls) -> None:
        """Close the active database connection if open."""
        if cls._connection is not None:
            await cls._connection.close()
            cls._connection = None


async def get_db() -> aiosqlite.Connection:
    """
    Get the singleton async database connection.

    Usage:
        db = await get_db()
        async with db.execute("SELECT ...") as cursor:
            rows = await cursor.fetchall()
    """
    return await DatabaseManager.get_connection()


async def close_db() -> None:
    """Close the active singleton database connection."""
    await DatabaseManager.close_connection()


async def init_db(db_path: str | Path | None = None) -> None:
    """
    Initialize SQLite database and create required tables and indexes.

    Creates tables:
    - moderation_logs
    - messages
    - game_sessions
    """
    if db_path is not None:
        DatabaseManager.set_db_path(db_path)

    db = await get_db()

    # 1. Moderation logs table
    await db.execute("""
        CREATE TABLE IF NOT EXISTS moderation_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            username TEXT,
            chat_id INTEGER NOT NULL,
            chat_title TEXT,
            action TEXT NOT NULL,
            reason TEXT,
            executor_id INTEGER NOT NULL,
            executor_username TEXT,
            executor_type TEXT NOT NULL,
            timestamp TEXT NOT NULL,
            duration_minutes INTEGER
        );
    """)

    # 2. Messages table (for daily summaries & stats)
    await db.execute("""
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            username TEXT,
            chat_id INTEGER NOT NULL,
            chat_title TEXT,
            text TEXT,
            timestamp TEXT NOT NULL
        );
    """)

    # 3. Game sessions table (Mafia / AI party games)
    await db.execute("""
        CREATE TABLE IF NOT EXISTS game_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id INTEGER NOT NULL,
            status TEXT NOT NULL,
            players TEXT NOT NULL DEFAULT '[]',
            roles TEXT NOT NULL DEFAULT '{}',
            phase TEXT,
            round_number INTEGER NOT NULL DEFAULT 1,
            game_data TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL
        );
    """)

    # 4. Users map table (for username -> user_id resolution)
    await db.execute("""
        CREATE TABLE IF NOT EXISTS users_map (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            full_name TEXT,
            updated_at TEXT
        );
    """)

    # Indexes for query optimization
    await db.execute("""
        CREATE INDEX IF NOT EXISTS idx_moderation_chat_timestamp 
        ON moderation_logs (chat_id, timestamp);
    """)

    await db.execute("""
        CREATE INDEX IF NOT EXISTS idx_messages_chat_timestamp 
        ON messages (chat_id, timestamp);
    """)

    await db.execute("""
        CREATE INDEX IF NOT EXISTS idx_game_sessions_chat_status 
        ON game_sessions (chat_id, status);
    """)

    await db.execute("""
        CREATE INDEX IF NOT EXISTS idx_users_map_username 
        ON users_map (username);
    """)

    await db.commit()
