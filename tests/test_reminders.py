"""Тесты для разборов времени и тихих часов."""

from datetime import datetime

import pytest

from reminders import (
    adjust_for_quiet_hours,
    parse_reminder_request,
    parse_clock,
    postpone_tomorrow,
)


def test_relative_minutes():
    now = datetime(2026, 12, 9, 19, 0)

    reminder = parse_reminder_request(
        "/remind 30мин выкинуть мусор",
        now=now,
        quiet_start="23:00",
        quiet_end="8:00",
    )

    assert reminder.text == "выкинуть мусор"
    assert reminder.due_at == datetime(2026, 12, 9, 19, 30)
    assert reminder.quiet_moved is False


def test_clock_time_tomorrow_if_time_has_passed():
    now = datetime(2026, 12, 9, 20, 0)

    reminder = parse_reminder_request(
        "/remind 19:00 выкинуть мусор",
        now=now,
    )

    assert reminder.due_at == datetime(2026, 12, 10, 19, 0)


def test_quiet_hours_move_to_morning():
    due_at = datetime(2026, 12, 9, 23, 30)

    adjusted = adjust_for_quiet_hours(due_at, "23:00", "8:00")

    assert adjusted == datetime(2026, 12, 10, 8, 0)


def test_quiet_hours_reject_same_start_and_end():
    with pytest.raises(ValueError, match="не должны совпадать"):
        adjust_for_quiet_hours(
            datetime(2026, 12, 9, 20, 0),
            "22:00",
            "22:00",
        )


def test_quiet_clock_requires_valid_format():
    with pytest.raises(ValueError):
        parse_clock("22:0")


def test_postpone_to_tomorrow():
    due_at = datetime(2026, 12, 9, 19, 30)

    postponed = postpone_tomorrow(due_at)

    assert postponed == datetime(2026, 12, 10, 19, 30)


def test_wrong_request_explanation():
    with pytest.raises(ValueError) as error:
        parse_reminder_request("сделать дело", now=datetime(2026, 12, 9, 19, 0))

    assert "Напиши время" in str(error.value) or "/remind" in str(error.value)


def test_reminder_with_device_action():
    now = datetime(2026, 12, 9, 19, 0)

    reminder = parse_reminder_request(
        "/remind 30мин выключить кухня",
        now=now,
    )

    assert reminder.text == "выключить кухня"
    assert reminder.action_type == "off"
    assert reminder.action_target == "кухня"
