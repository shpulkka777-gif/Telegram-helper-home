"""Проверка каркаса проекта и работы SQLite."""

import importlib


def test_modules_can_be_imported():
    for module_name in (
        "buttons",
        "database",
        "handlers",
        "reminders",
        "smart_home",
    ):
        importlib.import_module(module_name)


def test_reminder_database(tmp_path):
    from database import ReminderDatabase

    database_path = tmp_path / "test.db"
    db = ReminderDatabase(str(database_path))

    reminder_id = db.add_reminder(
        chat_id=123,
        text="выкинуть мусор",
        due_at="2026-12-09T19:30:00",
        quiet_moved=False,
        created_at="2026-12-09T19:00:00",
    )

    reminder = db.get_reminder(reminder_id)
    assert reminder is not None
    assert reminder["text"] == "выкинуть мусор"
    assert db.find_reminders(123, "мусор")[0]["id"] == reminder_id

    db.update_due_at(reminder_id, "2026-12-09T20:30:00")
    assert db.get_reminder(reminder_id)["due_at"] == "2026-12-09T20:30:00"

    db.set_status(reminder_id, "done")
    assert db.get_reminder(reminder_id)["status"] == "done"
    assert db.list_reminders(123) == []
    assert db.list_today(123, "2026-12-09")[0]["status"] == "done"

    db.close()


def test_list_pending_reminders_for_restart(tmp_path):
    from database import ReminderDatabase

    db = ReminderDatabase(str(tmp_path / "restart.db"))
    pending_id = db.add_reminder(
        123,
        "тест после перезапуска",
        "2026-12-09T20:20:00",
    )
    done_id = db.add_reminder(
        123,
        "уже закрыто",
        "2026-12-09T20:21:00",
    )
    db.set_status(done_id, "done")
    db.set_alerts_finished(pending_id)

    pending = db.list_pending_reminders()

    assert pending == []
    db.update_due_at(pending_id, "2026-12-10T20:20:00")
    assert [row["id"] for row in db.list_pending_reminders()] == [pending_id]
    db.close()


def test_search_treats_wildcards_as_literal_text(tmp_path):
    from database import ReminderDatabase

    db = ReminderDatabase(str(tmp_path / "search.db"))
    percent_id = db.add_reminder(123, "скидка 50%", "2026-12-09T20:20:00")
    other_id = db.add_reminder(123, "скидка 500", "2026-12-09T20:21:00")

    results = db.find_reminders(123, "50%")

    assert [row["id"] for row in results] == [percent_id]
    assert other_id not in [row["id"] for row in results]
    db.close()


def test_existing_database_is_migrated(tmp_path):
    import sqlite3

    database_path = tmp_path / "old.db"
    connection = sqlite3.connect(database_path)
    connection.execute(
        """
        CREATE TABLE reminders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id INTEGER NOT NULL,
            text TEXT NOT NULL,
            due_at TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            repeat_count INTEGER NOT NULL DEFAULT 0,
            quiet_moved INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    connection.commit()
    connection.close()

    from database import ReminderDatabase

    db = ReminderDatabase(str(database_path))
    row = db.connection.execute("PRAGMA table_info(reminders)").fetchall()
    columns = {column["name"] for column in row}

    assert {"action_type", "action_target", "alerts_finished"} <= columns
    db.close()


def test_database_enables_wal_and_busy_timeout(tmp_path):
    from database import ReminderDatabase

    db = ReminderDatabase(str(tmp_path / "wal.db"))
    journal_mode = db.connection.execute("PRAGMA journal_mode").fetchone()[0]
    busy_timeout = db.connection.execute("PRAGMA busy_timeout").fetchone()[0]

    assert journal_mode.lower() == "wal"
    assert busy_timeout == 30000
    db.close()
