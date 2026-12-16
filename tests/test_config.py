"""Проверка конфигурации переменных окружения."""

import pytest

from config import load_config, parse_chat_ids


def test_parse_chat_ids():
    assert parse_chat_ids("123, 456,,789") == frozenset({123, 456, 789})


def test_parse_chat_ids_rejects_text():
    with pytest.raises(ValueError, match="недопустимый chat ID"):
        parse_chat_ids("123, пользователь")


def test_load_config_requires_bot_token(monkeypatch):
    monkeypatch.delenv("BOT_TOKEN", raising=False)

    with pytest.raises(SystemExit, match="BOT_TOKEN"):
        load_config(require_bot_token=True)


def test_load_config_rejects_bad_timeout(monkeypatch):
    monkeypatch.setenv("BOT_TOKEN", "test-token")
    monkeypatch.setenv("YANDEX_TIMEOUT_SECONDS", "0")

    with pytest.raises(ValueError, match="положительным"):
        load_config()
