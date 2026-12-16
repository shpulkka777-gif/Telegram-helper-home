"""Работа с SQLite."""

import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Optional


def connect_database(database_path: str = "reminders.db") -> sqlite3.Connection:
    """Открывает базу и настраивает удобный доступ к строкам по имени поля."""
    Path(database_path).parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(
        database_path,
        timeout=30,
        check_same_thread=False,
    )
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA busy_timeout = 30000")
    connection.execute("PRAGMA journal_mode = WAL")
    connection.execute("PRAGMA synchronous = NORMAL")
    connection.execute("PRAGMA foreign_keys = ON")
    init_database(connection)
    return connection


def init_database(connection: sqlite3.Connection) -> None:
    """Создаёт таблицы, если их нет."""
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS reminders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id INTEGER NOT NULL,
            text TEXT NOT NULL,
            due_at TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            repeat_count INTEGER NOT NULL DEFAULT 0,
            alerts_finished INTEGER NOT NULL DEFAULT 0,
            quiet_moved INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS quiet_settings (
            chat_id INTEGER PRIMARY KEY,
            start_time TEXT NOT NULL,
            end_time TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_reminders_chat_due
            ON reminders(chat_id, due_at);
        CREATE INDEX IF NOT EXISTS idx_reminders_status_due
            ON reminders(status, due_at);
        """
    )
    existing_columns = {
        row["name"]
        for row in connection.execute("PRAGMA table_info(reminders)").fetchall()
    }
    if "action_type" not in existing_columns:
        connection.execute(
            "ALTER TABLE reminders ADD COLUMN action_type TEXT"
        )
    if "action_target" not in existing_columns:
        connection.execute(
            "ALTER TABLE reminders ADD COLUMN action_target TEXT"
        )
    if "alerts_finished" not in existing_columns:
        connection.execute(
            "ALTER TABLE reminders ADD COLUMN alerts_finished INTEGER NOT NULL DEFAULT 0"
        )
    if "quiet_moved" not in existing_columns:
        connection.execute(
            "ALTER TABLE reminders ADD COLUMN quiet_moved INTEGER NOT NULL DEFAULT 0"
        )
    connection.commit()


class ReminderDatabase:
    """Простые операции над напоминаниями."""

    def __init__(self, database_path: str = "reminders.db") -> None:
        self.connection = connect_database(database_path)

    def close(self) -> None:
        self.connection.close()

    def add_reminder(
        self,
        chat_id: int,
        text: str,
        due_at: str,
        quiet_moved: bool = False,
        created_at: Optional[str] = None,
        action_type: Optional[str] = None,
        action_target: Optional[str] = None,
    ) -> int:
        """Добавляет напоминание и возвращает его номер."""
        timestamp = created_at or due_at
        cursor = self.connection.execute(
            """
            INSERT INTO reminders (
                chat_id, text, due_at, status, repeat_count,
                quiet_moved, created_at, updated_at, action_type, action_target
            )
            VALUES (?, ?, ?, 'pending', 0, ?, ?, ?, ?, ?)
            """,
            (
                chat_id,
                text,
                due_at,
                int(quiet_moved),
                timestamp,
                timestamp,
                action_type,
                action_target,
            ),
        )
        self.connection.commit()
        return int(cursor.lastrowid)

    def get_reminder(self, reminder_id: int) -> Optional[sqlite3.Row]:
        row = self.connection.execute(
            "SELECT * FROM reminders WHERE id = ?", (reminder_id,)
        ).fetchone()
        return row

    def list_reminders(self, chat_id: int) -> list[sqlite3.Row]:
        return list(
            self.connection.execute(
                """
                SELECT * FROM reminders
                WHERE chat_id = ? AND status = 'pending'
                ORDER BY due_at
                """,
                (chat_id,),
            ).fetchall()
        )

    def list_pending_reminders(self) -> list[sqlite3.Row]:
        return list(
            self.connection.execute(
                """
                SELECT * FROM reminders
                WHERE status = 'pending' AND alerts_finished = 0
                ORDER BY due_at
                """
            ).fetchall()
        )

    def list_today(
        self,
        chat_id: int,
        date_prefix: str,
    ) -> list[sqlite3.Row]:
        return list(
            self.connection.execute(
                """
                SELECT * FROM reminders
                WHERE chat_id = ? AND status != 'cancelled'
                  AND substr(due_at, 1, 10) = ?
                ORDER BY due_at
                """,
                (chat_id, date_prefix),
            ).fetchall()
        )

    def find_reminders(self, chat_id: int, query: str) -> list[sqlite3.Row]:
        escaped_query = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        return list(
            self.connection.execute(
                """
                SELECT * FROM reminders
                WHERE chat_id = ? AND text LIKE ? ESCAPE '\\'
                ORDER BY due_at
                """,
                (chat_id, f"%{escaped_query}%"),
            ).fetchall()
        )

    def update_due_at(
        self,
        reminder_id: int,
        due_at: str,
        reset_repeat_count: bool = True,
    ) -> None:
        if reset_repeat_count:
            self.connection.execute(
                """
                UPDATE reminders
                SET due_at = ?, updated_at = ?, repeat_count = 0,
                    alerts_finished = 0
                WHERE id = ?
                """,
                (due_at, datetime.now().isoformat(), reminder_id),
            )
        else:
            self.connection.execute(
                """
                UPDATE reminders
                SET due_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (due_at, datetime.now().isoformat(), reminder_id),
            )
        self.connection.commit()

    def set_status(self, reminder_id: int, status: str) -> None:
        if status not in {"pending", "done", "cancelled"}:
            raise ValueError("Недопустимый статус напоминания")
        self.connection.execute(
            "UPDATE reminders SET status = ?, updated_at = ? WHERE id = ?",
            (status, datetime.now().isoformat(), reminder_id),
        )
        self.connection.commit()

    def increment_repeat_count(self, reminder_id: int) -> int:
        self.connection.execute(
            """
            UPDATE reminders
            SET repeat_count = repeat_count + 1, updated_at = ?
            WHERE id = ?
            """,
            (datetime.now().isoformat(), reminder_id),
        )
        self.connection.commit()
        row = self.get_reminder(reminder_id)
        return int(row["repeat_count"]) if row is not None else 0

    def set_alerts_finished(self, reminder_id: int) -> None:
        self.connection.execute(
            "UPDATE reminders SET alerts_finished = 1, updated_at = ? WHERE id = ?",
            (datetime.now().isoformat(), reminder_id),
        )
        self.connection.commit()

    def mark_quiet_moved(self, reminder_id: int) -> None:
        self.connection.execute(
            "UPDATE reminders SET quiet_moved = 1 WHERE id = ?",
            (reminder_id,),
        )
        self.connection.commit()

    def set_quiet_hours(
        self,
        chat_id: int,
        start_time: str,
        end_time: str,
        updated_at: str,
    ) -> None:
        self.connection.execute(
            """
            INSERT INTO quiet_settings (
                chat_id, start_time, end_time, updated_at
            )
            VALUES (?, ?, ?, ?)
            ON CONFLICT(chat_id) DO UPDATE SET
                start_time = excluded.start_time,
                end_time = excluded.end_time,
                updated_at = excluded.updated_at
            """,
            (chat_id, start_time, end_time, updated_at),
        )
        self.connection.commit()

    def get_quiet_hours(self, chat_id: int) -> Optional[sqlite3.Row]:
        return self.connection.execute(
            "SELECT * FROM quiet_settings WHERE chat_id = ?",
            (chat_id,),
        ).fetchone()
