"""Точка входа для Telegram-бота."""

import asyncio
import logging
import os
import traceback

from telegram import Update
from telegram import BotCommand
from telegram.error import InvalidToken, NetworkError, TelegramError
from telegram.ext import Application, ContextTypes

from handlers import close_database, register_handlers, restore_pending_reminders
from config import load_config


logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
    level=logging.INFO,
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)


class SecretRedactionFilter(logging.Filter):
    """Удаляет токены из сообщений и traceback перед записью в лог."""

    def __init__(self, secrets: list[str]) -> None:
        super().__init__()
        self.secrets = [secret for secret in secrets if secret]

    def filter(self, record: logging.LogRecord) -> bool:
        if not self.secrets:
            return True

        message = record.getMessage()
        for secret in self.secrets:
            message = message.replace(secret, "[СКРЫТО]")
        record.msg = message
        record.args = ()

        if record.exc_info:
            original_exception_text = "".join(
                traceback.format_exception(*record.exc_info)
            )
            exception_text = original_exception_text
            for secret in self.secrets:
                exception_text = exception_text.replace(secret, "[СКРЫТО]")
            if exception_text != original_exception_text:
                record.exc_text = exception_text
                record.exc_info = None
        return True


redaction_filter = SecretRedactionFilter(
    [
        os.getenv("BOT_TOKEN", ""),
        os.getenv("YANDEX_OAUTH_TOKEN", ""),
    ]
)
for log_handler in logging.getLogger().handlers:
    log_handler.addFilter(redaction_filter)


async def telegram_error_handler(
    update: object,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    if isinstance(context.error, NetworkError):
        logger.warning("Временный сбой сети Telegram. Бот повторит запрос.")
        return
    if isinstance(context.error, InvalidToken):
        logger.error("Telegram отклонил BOT_TOKEN; проверьте токен у @BotFather.")
        return
    logger.error(
        "Ошибка обработки обновления Telegram: %s",
        type(context.error).__name__,
    )
    if isinstance(update, Update) and update.effective_message is not None:
        try:
            await update.effective_message.reply_text(
                "Не удалось выполнить действие из-за внутренней ошибки. "
                "Попробуй ещё раз позже."
            )
        except TelegramError:
            logger.warning("Не удалось отправить сообщение об ошибке пользователю.")


async def initialize_application(application: Application) -> None:
    await application.bot.set_my_commands(
        [
            BotCommand("start", "Запустить бота"),
            BotCommand("remind", "Создать напоминание"),
            BotCommand("list", "Показать незакрытые дела"),
            BotCommand("today", "Чек-лист на сегодня"),
            BotCommand("find", "Найти напоминание"),
            BotCommand("postpone", "Перенести дело на завтра"),
            BotCommand("quiet", "Настроить тихие часы"),
            BotCommand("devices", "Показать устройства"),
            BotCommand("on", "Включить устройство"),
            BotCommand("off", "Выключить устройство"),
            BotCommand("dim", "Установить яркость 50%"),
            BotCommand("warm", "Установить теплый свет"),
            BotCommand("cool", "Установить холодный свет"),
            BotCommand("scene", "Запустить сценарий"),
        ]
    )
    await restore_pending_reminders(application)


def main() -> None:
    config = load_config()
    os.environ["DATABASE_PATH"] = config.database_path
    os.environ["YANDEX_OAUTH_TOKEN"] = config.yandex_token
    os.environ["YANDEX_TIMEOUT_SECONDS"] = str(config.yandex_timeout_seconds)

    application = (
        Application.builder()
        .token(config.bot_token)
        .post_init(initialize_application)
        .post_shutdown(close_database)
        .build()
    )
    application.bot_data["allowed_chat_ids"] = config.allowed_chat_ids
    register_handlers(application)
    application.add_error_handler(telegram_error_handler)

    logger.info("Бот запущен с polling")
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        try:
            application.run_polling(drop_pending_updates=True, close_loop=False)
        except InvalidToken:
            raise SystemExit(
                "Telegram отклонил BOT_TOKEN. Проверь токен у @BotFather "
                "и задайте export BOT_TOKEN=\"новый_токен\""
            )
    finally:
        asyncio.set_event_loop(None)
        loop.close()


if __name__ == "__main__":
    main()
