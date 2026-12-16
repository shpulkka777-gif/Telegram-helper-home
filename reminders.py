"""Логика напоминаний."""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional


@dataclass(frozen=True)
class ParsedReminder:
    text: str
    due_at: datetime
    quiet_moved: bool = False
    action_type: Optional[str] = None
    action_target: Optional[str] = None


def parse_reminder_request(
    request: str,
    now: Optional[datetime] = None,
    quiet_start: str = "23:00",
    quiet_end: str = "8:00",
) -> ParsedReminder:
    """Разбирает текст вида 30мин дела или 19:00 дела."""
    now = now or datetime.now()
    request = request.strip()
    command_match = re.match(r"^/remind(?:@\w+)?(?:\s+|$)", request)
    if command_match:
        request = request[command_match.end():].strip()
    if not request:
        raise ValueError(
            "Напиши время и дело, например: /remind 30мин выкинуть мусор"
        )

    relative_match = re.match(
        r"^(\d+)\s*(мин(?:ут)?(?:ы|а)?|ч(?:ас)?(?:а|ов)?)(?:\s+)(.+)$",
        request,
        re.IGNORECASE,
    )
    if relative_match:
        amount = int(relative_match.group(1))
        unit = relative_match.group(2).lower()
        text = relative_match.group(3).strip()
        if amount < 1:
            raise ValueError(
                "Время должно быть больше нуля: /remind 30мин выкинуть мусор"
            )
        delta = timedelta(minutes=amount) if unit.startswith("мин") else timedelta(hours=amount)
        due_at = now + delta
    else:
        clock_match = re.match(r"^(\d{1,2}:\d{2})\s+(.+)$", request)
        if not clock_match:
            raise ValueError(
                "Укажи время так: /remind 30мин выкинуть мусор или "
                "/remind 19:00 выкинуть мусор"
            )

        clock = clock_match.group(1)
        text = clock_match.group(2).strip()
        try:
            hour, minute = (int(part) for part in clock.split(":"))
            if hour > 23 or minute > 59:
                raise ValueError
        except (TypeError, ValueError):
            raise ValueError(
                "Время должно быть в формате 19:00, например: "
                "/remind 19:00 выкинуть мусор"
            )

        due_at = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if due_at <= now:
            due_at += timedelta(days=1)

    text = text.strip()
    if not text:
        raise ValueError("Добавь текст дела после времени напоминания.")
    if len(text) > 400:
        raise ValueError("Текст напоминания слишком длинный. Сократи его до 400 символов.")

    moved_due_at = adjust_for_quiet_hours(due_at, quiet_start, quiet_end)
    action_type = None
    action_target = None
    action_match = re.match(r"^(включить|выключить)\s+(.+)$", text, re.IGNORECASE)
    if action_match:
        action_type = "on" if action_match.group(1).lower() == "включить" else "off"
        action_target = action_match.group(2).strip()

    return ParsedReminder(
        text=text,
        due_at=moved_due_at,
        quiet_moved=moved_due_at != due_at,
        action_type=action_type,
        action_target=action_target,
    )


def adjust_for_quiet_hours(
    due_at: datetime,
    quiet_start: str = "23:00",
    quiet_end: str = "8:00",
) -> datetime:
    """Переносит напоминание к началу разрешённого времени."""
    start_hour, start_minute = parse_clock(quiet_start)
    end_hour, end_minute = parse_clock(quiet_end)
    start_minutes = start_hour * 60 + start_minute
    end_minutes = end_hour * 60 + end_minute
    if start_minutes == end_minutes:
        raise ValueError("Начало и конец тихих часов не должны совпадать")

    current_minutes = due_at.hour * 60 + due_at.minute
    if start_minutes > end_minutes:
        in_quiet = current_minutes >= start_minutes or current_minutes < end_minutes
    else:
        in_quiet = start_minutes <= current_minutes < end_minutes

    if not in_quiet:
        return due_at

    end_today = due_at.replace(
        hour=end_hour,
        minute=end_minute,
        second=0,
        microsecond=0,
    )
    if end_today > due_at:
        return end_today
    return end_today + timedelta(days=1)


def parse_clock(clock: str) -> tuple[int, int]:
    """Проверяет и разбирает время HH:MM."""
    try:
        if not re.fullmatch(r"\d{1,2}:\d{2}", clock):
            raise ValueError
        hour, minute = (int(part) for part in clock.split(":"))
        if hour > 23 or minute > 59:
            raise ValueError
        return hour, minute
    except (AttributeError, TypeError, ValueError):
        raise ValueError("Время тихих часов должно быть в формате 22:00")


def postpone_tomorrow(due_at: datetime) -> datetime:
    """Переносит напоминание на завтра в то же время."""
    return due_at + timedelta(days=1)
