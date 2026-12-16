"""Конфигурация бота из переменных окружения."""

import os
from dataclasses import dataclass
from typing import FrozenSet


@dataclass(frozen=True)
class BotConfig:
    bot_token: str
    yandex_token: str
    database_path: str
    allowed_chat_ids: FrozenSet[int]
    timezone_name: str
    yandex_timeout_seconds: float


def parse_chat_ids(raw_value: str) -> FrozenSet[int]:
    chat_ids = set()
    for item in raw_value.split(","):
        item = item.strip()
        if not item:
            continue
        try:
            chat_ids.add(int(item))
        except ValueError as error:
            raise ValueError(
                f"ALLOWED_CHAT_IDS содержит недопустимый chat ID: {item}"
            ) from error
    return frozenset(chat_ids)


def load_config(require_bot_token: bool = True) -> BotConfig:
    bot_token = os.getenv("BOT_TOKEN", "").strip()
    if require_bot_token and not bot_token:
        raise SystemExit(
            'Не задан BOT_TOKEN. Задай export BOT_TOKEN="токен_от_BotFather"'
        )

    timeout_raw = os.getenv("YANDEX_TIMEOUT_SECONDS", "15").strip()
    try:
        timeout_seconds = float(timeout_raw)
        if timeout_seconds <= 0:
            raise ValueError
    except ValueError as error:
        raise ValueError(
            "YANDEX_TIMEOUT_SECONDS должен быть положительным числом"
        ) from error

    return BotConfig(
        bot_token=bot_token,
        yandex_token=os.getenv("YANDEX_OAUTH_TOKEN", "").strip(),
        database_path=os.getenv("DATABASE_PATH", "reminders.db").strip()
        or "reminders.db",
        allowed_chat_ids=parse_chat_ids(
            os.getenv("ALLOWED_CHAT_IDS", "").strip()
        ),
        timezone_name=os.getenv("TIMEZONE", "Europe/Moscow").strip()
        or "Europe/Moscow",
        yandex_timeout_seconds=timeout_seconds,
    )
