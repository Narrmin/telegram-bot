"""Database models and query helper functions for the Telegram bot.

Contains non-ORM async database operations using parameterized queries for:
- moderation_logs
- messages
- game_sessions
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Optional, Union

from .db import get_db


def _get_date_bounds(target_date: Optional[str] = None) -> tuple[str, str]:
    """
    Calculate start and end bounds (ISO format strings) for a target date.
    Defaults to today if target_date is not specified.
    """
    if target_date is None:
        curr_date = datetime.now().date()
    elif isinstance(target_date, str):
        # Extract YYYY-MM-DD even if full ISO datetime is provided
        curr_date = datetime.fromisoformat(target_date[:10]).date()
    else:
        curr_date = target_date

    start_bound = curr_date.isoformat()
    end_bound = (curr_date + timedelta(days=1)).isoformat()
    return start_bound, end_bound


def _parse_json_field(value: Any, default: Any) -> Any:
    """Safely parse a JSON string into Python list/dict."""
    if value is None:
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except (json.JSONDecodeError, TypeError):
        return default


def _dump_json_field(value: Any, default: str) -> str:
    """Safely convert Python list/dict into a JSON string."""
    if value is None:
        return default
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)


# ============================================================================
# a) Moderation Logs
# ============================================================================

async def log_moderation_action(
    user_id: int,
    username: Optional[str],
    chat_id: int,
    chat_title: Optional[str],
    action: str,
    reason: Optional[str],
    executor_id: int,
    executor_username: Optional[str],
    executor_type: str,
    duration_minutes: Optional[int] = None,
    timestamp: Optional[str] = None,
) -> int:
    """
    Log an administrative moderation action into moderation_logs.

    Args:
        user_id: Telegram ID of the targeted user.
        username: Telegram username of the targeted user.
        chat_id: Telegram group/supergroup ID.
        chat_title: Title of the group chat.
        action: Action performed ('mute', 'unmute', 'warn', etc.).
        reason: Justification or violation reason.
        executor_id: Telegram ID of the moderator or bot ID.
        executor_username: Username of the executor.
        executor_type: 'bot' or 'admin'.
        duration_minutes: Optional mute duration in minutes.
        timestamp: Optional ISO-format timestamp string (defaults to current UTC time).

    Returns:
        The auto-incremented primary key ID of the created log record.
    """
    if timestamp is None:
        timestamp = datetime.now(timezone.utc).isoformat()

    db = await get_db()
    cursor = await db.execute(
        """
        INSERT INTO moderation_logs (
            user_id, username, chat_id, chat_title, action,
            reason, executor_id, executor_username, executor_type,
            timestamp, duration_minutes
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            user_id,
            username,
            chat_id,
            chat_title,
            action,
            reason,
            executor_id,
            executor_username,
            executor_type,
            timestamp,
            duration_minutes,
        ),
    )
    await db.commit()
    return cursor.lastrowid  # type: ignore[return-value]


async def get_today_moderation_logs(
    chat_id: int,
    target_date: Optional[str] = None,
) -> list[dict[str, Any]]:
    """
    Retrieve moderation logs for a given chat for today (or a specific date).

    Args:
        chat_id: Telegram chat ID.
        target_date: Optional date string in YYYY-MM-DD format (defaults to current date).

    Returns:
        List of dictionaries with log entries sorted chronologically.
    """
    start_bound, end_bound = _get_date_bounds(target_date)

    db = await get_db()
    async with db.execute(
        """
        SELECT 
            id, user_id, username, chat_id, chat_title, action,
            reason, executor_id, executor_username, executor_type,
            timestamp, duration_minutes
        FROM moderation_logs
        WHERE chat_id = ? AND timestamp >= ? AND timestamp < ?
        ORDER BY timestamp ASC, id ASC
        """,
        (chat_id, start_bound, end_bound),
    ) as cursor:
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]


# ============================================================================
# b) Messages (for daily summaries & statistics)
# ============================================================================

async def log_message(
    user_id: int,
    username: Optional[str],
    chat_id: int,
    chat_title: Optional[str],
    text: Optional[str],
    timestamp: Optional[str] = None,
) -> int:
    """
    Log an incoming chat message for analytics and daily AI summaries.

    Args:
        user_id: Telegram ID of message sender.
        username: Telegram username of sender.
        chat_id: Telegram chat ID.
        chat_title: Title of chat.
        text: Message content text.
        timestamp: Optional ISO format timestamp (defaults to current UTC time).

    Returns:
        The auto-incremented primary key ID of the logged message.
    """
    if timestamp is None:
        timestamp = datetime.now(timezone.utc).isoformat()

    db = await get_db()
    cursor = await db.execute(
        """
        INSERT INTO messages (
            user_id, username, chat_id, chat_title, text, timestamp
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            user_id,
            username,
            chat_id,
            chat_title,
            text,
            timestamp,
        ),
    )
    await db.commit()
    return cursor.lastrowid  # type: ignore[return-value]


async def get_today_messages(
    chat_id: int,
    target_date: Optional[str] = None,
) -> list[dict[str, Any]]:
    """
    Fetch all chat messages sent today (or on a specific date) for daily summary generation.

    Args:
        chat_id: Telegram chat ID.
        target_date: Optional date string in YYYY-MM-DD format (defaults to current date).

    Returns:
        List of dictionaries with message details ordered chronologically.
    """
    start_bound, end_bound = _get_date_bounds(target_date)

    db = await get_db()
    async with db.execute(
        """
        SELECT id, user_id, username, chat_id, chat_title, text, timestamp
        FROM messages
        WHERE chat_id = ? AND timestamp >= ? AND timestamp < ?
        ORDER BY timestamp ASC, id ASC
        """,
        (chat_id, start_bound, end_bound),
    ) as cursor:
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]


async def get_today_chat_ids(target_date: Optional[str] = None) -> list[int]:
    """
    Retrieve distinct chat IDs that have messages logged for today (or a specific date).

    Args:
        target_date: Optional date string in YYYY-MM-DD format (defaults to current date).

    Returns:
        List of distinct integer chat IDs.
    """
    start_bound, end_bound = _get_date_bounds(target_date)
    db = await get_db()
    async with db.execute(
        """
        SELECT DISTINCT chat_id FROM messages
        WHERE timestamp >= ? AND timestamp < ?
        """,
        (start_bound, end_bound),
    ) as cursor:
        rows = await cursor.fetchall()
        return [row["chat_id"] for row in rows]


async def get_message_stats(
    chat_id: int,
    target_date: Optional[str] = None,
) -> dict[str, Any]:
    """
    Calculate chat message statistics for today (or a specific date).

    Args:
        chat_id: Telegram chat ID.
        target_date: Optional date string in YYYY-MM-DD format (defaults to current date).

    Returns:
        Dictionary containing:
        - chat_id (int)
        - date (str)
        - total_messages (int)
        - active_users_count (int)
        - top_users (list[dict]: user_id, username, message_count)
        - first_message_time (str | None)
        - last_message_time (str | None)
    """
    start_bound, end_bound = _get_date_bounds(target_date)
    query_date = start_bound

    db = await get_db()

    # Query 1: Aggregated totals
    async with db.execute(
        """
        SELECT 
            COUNT(*) as total_messages,
            COUNT(DISTINCT user_id) as active_users_count,
            MIN(timestamp) as first_message_time,
            MAX(timestamp) as last_message_time
        FROM messages
        WHERE chat_id = ? AND timestamp >= ? AND timestamp < ?
        """,
        (chat_id, start_bound, end_bound),
    ) as cursor:
        summary_row = await cursor.fetchone()

    total_messages = summary_row["total_messages"] if summary_row else 0
    active_users_count = summary_row["active_users_count"] if summary_row else 0
    first_message_time = summary_row["first_message_time"] if summary_row else None
    last_message_time = summary_row["last_message_time"] if summary_row else None

    # Query 2: Top active users for the day
    async with db.execute(
        """
        SELECT 
            user_id,
            COALESCE(username, 'Anonim') as username,
            COUNT(*) as message_count
        FROM messages
        WHERE chat_id = ? AND timestamp >= ? AND timestamp < ?
        GROUP BY user_id
        ORDER BY message_count DESC
        LIMIT 10
        """,
        (chat_id, start_bound, end_bound),
    ) as cursor:
        user_rows = await cursor.fetchall()
        top_users = [
            {
                "user_id": row["user_id"],
                "username": row["username"],
                "message_count": row["message_count"],
            }
            for row in user_rows
        ]

    return {
        "chat_id": chat_id,
        "date": query_date,
        "total_messages": total_messages,
        "active_users_count": active_users_count,
        "top_users": top_users,
        "first_message_time": first_message_time,
        "last_message_time": last_message_time,
    }


# ============================================================================
# c) Game Sessions (Mafia & Party Games)
# ============================================================================

async def create_game(
    chat_id: int,
    status: str = "waiting",
    players: Union[list, str, None] = None,
    roles: Union[dict, str, None] = None,
    phase: Optional[str] = None,
    round_number: int = 1,
    game_data: Union[dict, str, None] = None,
    created_at: Optional[str] = None,
) -> int:
    """
    Create a new game session in the database.

    Args:
        chat_id: Telegram chat ID where game is hosted.
        status: Session status ('waiting', 'active', 'finished').
        players: List of player dicts/IDs or JSON string.
        roles: Dict of player role mappings or JSON string.
        phase: Current game phase ('night', 'day', 'voting', etc.).
        round_number: Current round number (defaults to 1).
        game_data: Additional game context / history for AI as dict or JSON string.
        created_at: Optional ISO format timestamp (defaults to current UTC time).

    Returns:
        The auto-incremented primary key ID of the created game session.
    """
    if created_at is None:
        created_at = datetime.now(timezone.utc).isoformat()

    players_json = _dump_json_field(players, "[]")
    roles_json = _dump_json_field(roles, "{}")
    game_data_json = _dump_json_field(game_data, "{}")

    db = await get_db()
    cursor = await db.execute(
        """
        INSERT INTO game_sessions (
            chat_id, status, players, roles, phase,
            round_number, game_data, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            chat_id,
            status,
            players_json,
            roles_json,
            phase,
            round_number,
            game_data_json,
            created_at,
        ),
    )
    await db.commit()
    return cursor.lastrowid  # type: ignore[return-value]


async def get_active_game(chat_id_or_game_id: Union[int, str]) -> Optional[dict[str, Any]]:
    """
    Retrieve the current active or waiting game session for a chat.

    Args:
        chat_id_or_game_id: Telegram chat ID or string game_id like 'game_-100123'.

    Returns:
        Dictionary representing the game session with parsed JSON structures
        (players as list, roles as dict, game_data as dict), or None if no active game.
    """
    if isinstance(chat_id_or_game_id, str):
        if chat_id_or_game_id.startswith("game_"):
            try:
                chat_id = int(chat_id_or_game_id.replace("game_", ""))
            except ValueError:
                chat_id = 0
        else:
            try:
                chat_id = int(chat_id_or_game_id)
            except ValueError:
                chat_id = 0
    else:
        chat_id = chat_id_or_game_id

    db = await get_db()
    async with db.execute(
        """
        SELECT 
            id, chat_id, status, players, roles, phase,
            round_number, game_data, created_at
        FROM game_sessions
        WHERE chat_id = ? AND status != 'finished'
        ORDER BY id DESC
        LIMIT 1
        """,
        (chat_id,),
    ) as cursor:
        row = await cursor.fetchone()
        if row is None:
            return None

        result = dict(row)
        result["players"] = _parse_json_field(result.get("players"), [])
        result["roles"] = _parse_json_field(result.get("roles"), {})
        result["game_data"] = _parse_json_field(result.get("game_data"), {})
        return result


async def update_game(
    game_id_or_chat_id: Union[int, str],
    status: Any = None,
    players: Union[list, str, None] = None,
    roles: Union[dict, str, None] = None,
    phase: Optional[str] = None,
    round_number: Optional[int] = None,
    game_data: Union[dict, str, None] = None,
    **kwargs: Any,
) -> bool:
    """
    Dynamically update fields of an existing game session.
    Supports being called with game_id (int), chat_id (int), or 'game_{chat_id}' (str),
    and accepts state dictionary or direct fields.
    """
    where_clause = "WHERE id = ?"
    target_id: Union[int, str] = game_id_or_chat_id

    if isinstance(game_id_or_chat_id, str) and game_id_or_chat_id.startswith("game_"):
        try:
            target_id = int(game_id_or_chat_id.replace("game_", ""))
            where_clause = "WHERE chat_id = ? AND status != 'finished'"
        except ValueError:
            pass

    # If caller passed state dict as status parameter (e.g. update_game(game_id, game_state))
    if isinstance(status, dict) and players is None and roles is None:
        g = status
        status = g.get("phase", "active")
        p_raw = g.get("players", {})
        players = list(p_raw.values()) if isinstance(p_raw, dict) else p_raw
        roles = {str(k): v.get("role") for k, v in p_raw.items()} if isinstance(p_raw, dict) else g.get("roles")
        phase = g.get("phase")
        round_number = g.get("round", 1)
        game_data = g

    updates: list[str] = []
    params: list[Any] = []

    if status is not None:
        updates.append("status = ?")
        params.append(str(status))
    if players is not None:
        updates.append("players = ?")
        params.append(_dump_json_field(players, "[]"))
    if roles is not None:
        updates.append("roles = ?")
        params.append(_dump_json_field(roles, "{}"))
    if phase is not None:
        updates.append("phase = ?")
        params.append(str(phase))
    if round_number is not None:
        updates.append("round_number = ?")
        params.append(round_number)
    if game_data is not None:
        updates.append("game_data = ?")
        params.append(_dump_json_field(game_data, "{}"))

    if not updates:
        return False

    params.append(target_id)
    query = f"UPDATE game_sessions SET {', '.join(updates)} {where_clause}"

    db = await get_db()
    cursor = await db.execute(query, tuple(params))
    await db.commit()
    return cursor.rowcount > 0


async def end_game(
    game_id_or_chat_id: Union[int, str],
    game_data: Union[dict, str, None] = None,
) -> bool:
    """
    Mark a game session as 'finished'.
    Supports int primary key, int chat_id, or 'game_{chat_id}' str.
    """
    where_clause = "WHERE id = ?"
    target_id: Union[int, str] = game_id_or_chat_id

    if isinstance(game_id_or_chat_id, str) and game_id_or_chat_id.startswith("game_"):
        try:
            target_id = int(game_id_or_chat_id.replace("game_", ""))
            where_clause = "WHERE chat_id = ? AND status != 'finished'"
        except ValueError:
            pass

    db = await get_db()
    if game_data is not None:
        serialized_game_data = _dump_json_field(game_data, "{}")
        cursor = await db.execute(
            f"UPDATE game_sessions SET status = 'finished', game_data = ? {where_clause}",
            (serialized_game_data, target_id),
        )
    else:
        cursor = await db.execute(
            f"UPDATE game_sessions SET status = 'finished' {where_clause}",
            (target_id,),
        )
    await db.commit()
    return cursor.rowcount > 0


# ============================================================================
# d) Users & Username Mapping
# ============================================================================

async def record_user(
    user_id: int,
    username: Optional[str] = None,
    full_name: Optional[str] = "",
) -> None:
    """
    Record or update a user's ID, username, and full name.
    Used to resolve @username mentions in commands like /ban, /mute, etc.
    """
    if not user_id:
        return

    clean_username = username.lstrip("@").strip() if username else None
    now_str = datetime.now(timezone.utc).isoformat()

    db = await get_db()
    await db.execute(
        """
        INSERT INTO users_map (user_id, username, full_name, updated_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(user_id) DO UPDATE SET
            username = COALESCE(excluded.username, users_map.username),
            full_name = COALESCE(excluded.full_name, users_map.full_name),
            updated_at = excluded.updated_at;
        """,
        (user_id, clean_username, full_name or "", now_str),
    )
    await db.commit()


async def find_user_id_by_username(username: str) -> Optional[int]:
    """
    Look up user_id by username (case-insensitive) across:
    1. users_map
    2. messages
    3. moderation_logs
    """
    if not username:
        return None

    clean_name = username.lstrip("@").strip().lower()
    if not clean_name:
        return None

    db = await get_db()

    # 1. Check users_map
    async with db.execute(
        "SELECT user_id FROM users_map WHERE LOWER(username) = ? LIMIT 1",
        (clean_name,),
    ) as cursor:
        row = await cursor.fetchone()
        if row and row[0]:
            return int(row[0])

    # 2. Check messages table
    async with db.execute(
        "SELECT user_id FROM messages WHERE LOWER(username) = ? ORDER BY id DESC LIMIT 1",
        (clean_name,),
    ) as cursor:
        row = await cursor.fetchone()
        if row and row[0]:
            return int(row[0])

    # 3. Check moderation_logs table
    async with db.execute(
        "SELECT user_id FROM moderation_logs WHERE LOWER(username) = ? ORDER BY id DESC LIMIT 1",
        (clean_name,),
    ) as cursor:
        row = await cursor.fetchone()
        if row and row[0]:
            return int(row[0])

    return None

