"""Проверка планирования напоминаний с учетом тихих часов."""

from datetime import datetime, timedelta

from database import ReminderDatabase
from handlers import schedule_reminder
from reminders import adjust_for_quiet_hours


class FakeJobQueue:
    def __init__(self):
        self.scheduled = []

    def jobs(self):
        return []

    def run_once(self, callback, when, data, name):
        self.scheduled.append(
            {
                "callback": callback,
                "when": when,
                "data": data,
                "name": name,
            }
        )


class FakeApplication:
    def __init__(self, database):
        self.bot_data = {"database": database}
        self.job_queue = FakeJobQueue()


def test_scheduled_reminder_moves_out_of_quiet_hours(tmp_path):
    database = ReminderDatabase(str(tmp_path / "quiet.db"))
    due_at = datetime.now().replace(
        hour=23,
        minute=30,
        second=0,
        microsecond=0,
    )
    if due_at <= datetime.now():
        due_at += timedelta(days=1)
    reminder_id = database.add_reminder(
        chat_id=123,
        text="проверка тихих часов",
        due_at=due_at.isoformat(),
    )
    database.set_quiet_hours(
        123,
        "23:00",
        "8:00",
        datetime.now().isoformat(),
    )
    application = FakeApplication(database)

    scheduled_at = schedule_reminder(application, reminder_id, due_at)

    assert scheduled_at == adjust_for_quiet_hours(due_at, "23:00", "8:00")
    assert application.job_queue.scheduled[0]["data"]["quiet_moved"] is True
    assert database.get_reminder(reminder_id)["due_at"] == scheduled_at.isoformat()
    assert database.get_reminder(reminder_id)["quiet_moved"] == 1
    database.close()


def test_scheduled_repeat_keeps_repeat_count_when_quiet_hours_apply(tmp_path):
    database = ReminderDatabase(str(tmp_path / "repeat.db"))
    due_at = datetime.now().replace(
        hour=23,
        minute=30,
        second=0,
        microsecond=0,
    )
    if due_at <= datetime.now():
        due_at += timedelta(days=1)
    reminder_id = database.add_reminder(
        chat_id=123,
        text="проверка повтора",
        due_at=due_at.isoformat(),
    )
    database.set_quiet_hours(
        123,
        "23:00",
        "8:00",
        datetime.now().isoformat(),
    )
    application = FakeApplication(database)

    schedule_reminder(application, reminder_id, due_at, repeat_count=2)

    job = application.job_queue.scheduled[0]
    assert job["data"]["repeat_count"] == 2
    assert job["when"] >= 0
    database.close()
