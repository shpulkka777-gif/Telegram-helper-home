"""Обработчики команд Telegram и кнопок."""

import logging
import os
import secrets
from datetime import datetime, timedelta
from typing import Any

from telegram import Message, Update
from telegram.error import NetworkError, TelegramError
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    ApplicationHandlerStop,
    TypeHandler,
    filters,
)

from buttons import (
    device_menu,
    main_menu,
    postpone_button,
    persistent_menu,
    reminder_buttons,
    scenario_menu,
    smart_menu,
)
from database import ReminderDatabase
from reminders import (
    adjust_for_quiet_hours,
    parse_clock,
    parse_reminder_request,
    postpone_tomorrow,
)
from smart_home import SmartHomeClient, SmartHomeError


logger = logging.getLogger(__name__)
DATABASE_PATH = os.getenv("DATABASE_PATH", "reminders.db")


async def authorize_update(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    allowed_chat_ids = context.application.bot_data.get("allowed_chat_ids")
    if not allowed_chat_ids:
        return

    chat_id = update.effective_chat.id if update.effective_chat else None
    if chat_id not in allowed_chat_ids:
        if update.effective_message is not None:
            await update.effective_message.reply_text(
                "Доступ к этому боту ограничен."
            )
        elif update.callback_query is not None:
            await update.callback_query.answer(
                "Доступ к этому боту ограничен.",
                show_alert=True,
            )
        raise ApplicationHandlerStop


def get_database(context: ContextTypes.DEFAULT_TYPE) -> ReminderDatabase:
    if "database" not in context.application.bot_data:
        context.application.bot_data["database"] = ReminderDatabase(DATABASE_PATH)
    return context.application.bot_data["database"]


def get_smart_home(context: ContextTypes.DEFAULT_TYPE) -> SmartHomeClient:
    if "smart_home" not in context.application.bot_data:
        context.application.bot_data["smart_home"] = SmartHomeClient()
    return context.application.bot_data["smart_home"]


async def reply_text_in_chunks(message: Message, lines: list[str]) -> None:
    """Отправляет длинные списки несколькими допустимыми сообщениями."""
    chunks: list[str] = []
    current = ""
    for line in lines:
        candidate = f"{current}\n{line}" if current else line
        if len(candidate) > 3500 and current:
            chunks.append(current)
            current = line
        else:
            current = candidate
    if current:
        chunks.append(current)

    for chunk in chunks:
        await message.reply_text(chunk)


def save_selection(
    context: ContextTypes.DEFAULT_TYPE,
    storage_key: str,
    selection_id: str,
    value: Any,
) -> None:
    selections = context.user_data.setdefault(storage_key, {})
    selections[selection_id] = value
    while len(selections) > 5:
        selections.pop(next(iter(selections)))


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data.pop("awaiting_input", None)
    await update.effective_message.reply_text(
        "🌿 Привет! Я помогу с напоминаниями и лампами.\n"
        "Выбери действие в меню внизу или нажми кнопку:",
        reply_markup=persistent_menu(),
    )
    await update.effective_message.reply_text(
        "Основное меню:",
        reply_markup=main_menu(),
    )


async def create_reminder_from_text(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    request: str,
) -> None:
    if update.effective_message is None:
        return

    request = request.strip()
    database = get_database(context)
    chat_id = update.effective_chat.id
    quiet = database.get_quiet_hours(chat_id)
    quiet_start = quiet["start_time"] if quiet else "23:00"
    quiet_end = quiet["end_time"] if quiet else "8:00"

    try:
        parsed = parse_reminder_request(
            request,
            quiet_start=quiet_start,
            quiet_end=quiet_end,
        )
    except ValueError as error:
        await update.effective_message.reply_text(str(error))
        return

    reminder_id = database.add_reminder(
        chat_id=chat_id,
        text=parsed.text,
        due_at=parsed.due_at.isoformat(),
        quiet_moved=parsed.quiet_moved,
        action_type=parsed.action_type,
        action_target=parsed.action_target,
    )
    schedule_reminder(context.application, reminder_id, parsed.due_at)

    confirmation = f"✅ Напомню в {parsed.due_at.strftime('%H:%M')}"
    if parsed.quiet_moved:
        confirmation += " 🌙 Перенесено из тихих часов."
    await update.effective_message.reply_text(confirmation)


async def remind(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await create_reminder_from_text(update, context, " ".join(context.args))


async def handle_text_message(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    message = update.effective_message
    if message is None or message.text is None:
        return

    text = message.text.strip()
    pending_action = context.user_data.pop("awaiting_input", None)
    if pending_action:
        await handle_pending_input(update, context, pending_action, text)
        return

    actions = {
        "➕ Напоминание": ("remind", "Напиши время и дело, например:\n/remind 30мин выкинуть мусор"),
        "🔎 Поиск": ("find", "Напиши слово или фразу для поиска."),
        "⏰ Тихие часы": ("quiet", "Напиши начало и конец, например: 22:00 9:00"),
        "⏭ Перенос": ("postpone", "Напиши номер дела, например: 1"),
        "📋 Список": (None, None),
        "📅 Сегодня": (None, None),
        "💡 Устройства": (None, None),
        "🏠 Умный дом": (None, None),
    }

    if text not in actions:
        await message.reply_text(
            "Выбери действие на клавиатуре или отправь команду /remind."
        )
        return

    if text == "📋 Список":
        await list_reminders(update, context)
    elif text == "📅 Сегодня":
        await today(update, context)
    elif text == "💡 Устройства":
        await devices(update, context)
    elif text == "🏠 Умный дом":
        await message.reply_text("Управление лампами:", reply_markup=smart_menu())
    else:
        action, prompt = actions[text]
        context.user_data["awaiting_input"] = action
        await message.reply_text(prompt)


async def handle_pending_input(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    action: str,
    text: str,
) -> None:
    if action == "remind":
        await create_reminder_from_text(update, context, text)
    elif action == "find":
        await find_reminders_by_text(update, context, text)
    elif action == "postpone":
        await postpone_reminder_from_text(update, context, text)
    elif action == "quiet":
        await configure_quiet_hours(update, context, text.split())
    else:
        await update.effective_message.reply_text(
            "Не удалось выполнить действие. Выбери его в меню ещё раз."
        )


async def clear_pending_input(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    if update.effective_message is not None:
        context.user_data.pop("awaiting_input", None)


def schedule_reminder(
    application: Application,
    reminder_id: int,
    due_at: datetime,
    repeat_count: int = 0,
) -> datetime:
    cancel_reminder_jobs(application, reminder_id)
    if application.job_queue is None:
        raise RuntimeError("JobQueue не установлен; напоминание не запланировано")

    database = application.bot_data.get("database")
    reminder = database.get_reminder(reminder_id) if database else None
    quiet = database.get_quiet_hours(reminder["chat_id"]) if reminder else None
    adjusted_due = due_at
    if quiet:
        adjusted_due = adjust_for_quiet_hours(
            due_at,
            quiet["start_time"],
            quiet["end_time"],
        )
    if adjusted_due != due_at and database:
        database.update_due_at(
            reminder_id,
            adjusted_due.isoformat(),
            reset_repeat_count=False,
        )
        database.mark_quiet_moved(reminder_id)

    delay_seconds = max(0, (adjusted_due - datetime.now()).total_seconds())
    quiet_moved = adjusted_due != due_at or bool(
        reminder and reminder["quiet_moved"]
    )
    application.job_queue.run_once(
        send_reminder,
        delay_seconds,
        data={
            "reminder_id": reminder_id,
            "repeat_count": repeat_count,
            "quiet_moved": quiet_moved,
        },
        name=f"reminder-{reminder_id}",
    )
    return adjusted_due


def cancel_reminder_jobs(application: Application, reminder_id: int) -> None:
    if application.job_queue is None:
        return
    prefix = f"reminder-{reminder_id}"
    for job in application.job_queue.jobs():
        if job.name == prefix or job.name.startswith(f"{prefix}-repeat-"):
            job.schedule_removal()


async def send_reminder(context: ContextTypes.DEFAULT_TYPE) -> None:
    if context.job_queue is None:
        logger.error("JobQueue не установлен")
        return
    database = get_database(context)
    data = context.job.data
    reminder_id = data["reminder_id"]
    repeat_count = data["repeat_count"]
    quiet_moved = data.get("quiet_moved", False)
    reminder = database.get_reminder(reminder_id)
    if (
        reminder is None
        or reminder["status"] != "pending"
        or reminder["alerts_finished"]
    ):
        return

    text = f"🔔 Пора: {reminder['text']}"
    if quiet_moved:
        text += "\n🌙 Напоминание перенесено из тихих часов."
    try:
        await context.bot.send_message(
            chat_id=reminder["chat_id"],
            text=text,
            reply_markup=reminder_buttons(reminder_id, reminder["action_type"]),
        )
    except NetworkError:
        logger.warning(
            "Сетевая ошибка при отправке напоминания %s; повтор через минуту",
            reminder_id,
        )
        schedule_reminder(
            context.application,
            reminder_id,
            datetime.now() + timedelta(minutes=1),
            repeat_count=repeat_count,
        )
        return
    except TelegramError:
        logger.exception("Не удалось отправить напоминание %s", reminder_id)
        return

    if repeat_count < 3:
        next_repeat = repeat_count + 1
        schedule_reminder(
            context.application,
            reminder_id,
            datetime.now() + timedelta(minutes=10),
            repeat_count=next_repeat,
        )
        database.increment_repeat_count(reminder_id)
    else:
        try:
            await context.bot.send_message(
                chat_id=reminder["chat_id"],
                text="Дело осталось незакрытым. Можно перенести его на завтра.",
                reply_markup=postpone_button(reminder_id),
            )
        except TelegramError:
            logger.exception(
                "Не удалось отправить сообщение о незакрытом деле %s",
                reminder_id,
            )
            return
        database.set_alerts_finished(reminder_id)


async def handle_menu_callback(
    query,
    data: str,
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    action = data.split(":", 1)[1]

    if action == "main":
        await query.edit_message_text(
            "Главное меню:",
            reply_markup=main_menu(),
        )
    elif action == "smart":
        await query.edit_message_text(
            "Умный дом:",
            reply_markup=smart_menu(),
        )
    elif action == "remind":
        context.user_data["awaiting_input"] = "remind"
        await query.edit_message_text(
            "Создание напоминания. Напиши, например:\n"
            "30мин выкинуть мусор\n"
            "или 19:00 выкинуть мусор"
        )
    elif action == "list":
        await list_reminders(update, context)
    elif action == "today":
        await today(update, context)
    elif action == "find":
        context.user_data["awaiting_input"] = "find"
        await query.edit_message_text("Напиши слово или фразу для поиска.")
    elif action == "postpone":
        context.user_data["awaiting_input"] = "postpone"
        await query.edit_message_text("Напиши номер дела для переноса.")
    elif action == "quiet":
        context.user_data["awaiting_input"] = "quiet"
        await query.edit_message_text("Напиши начало и конец, например: 22:00 9:00")
    elif action == "devices":
        await devices(update, context)
    else:
        await query.edit_message_text("Неизвестное действие меню.")


async def handle_smart_callback(
    query,
    data: str,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    parts = data.split(":")
    if len(parts) == 3 and parts[1] == "show":
        action = parts[2]
        if action not in {"on", "off", "dim", "warm", "cool"}:
            await query.edit_message_text("Неизвестное действие умного дома.")
            return
        try:
            device_list = await get_smart_home(context).get_devices()
        except SmartHomeError as error:
            await query.edit_message_text(str(error))
            return
        if not device_list:
            await query.edit_message_text("Устройств не найдено.")
            return
        labels = {
            "on": "включить",
            "off": "выключить",
            "dim": "яркость 50%",
            "warm": "теплый свет 2700 К",
            "cool": "холодный свет 5000 К",
        }
        selection_id = secrets.token_urlsafe(5)
        save_selection(
            context,
            "device_selections",
            selection_id,
            {
                "action": action,
                "devices": [
                    {
                        "id": str(device.get("id", "")),
                        "name": str(device.get("name", "Без названия")),
                    }
                    for device in device_list
                ],
            },
        )
        await query.edit_message_text(
            f"Выбери устройство для действия «{labels[action]}»:",
            reply_markup=device_menu(device_list, selection_id),
        )
        return

    if len(parts) == 4 and parts[1] == "run":
        selection_id = parts[2]
        try:
            index = int(parts[3])
        except ValueError:
            await query.edit_message_text("Неверный номер устройства.")
            return
        selection = context.user_data.get("device_selections", {}).get(selection_id)
        if selection is None:
            await query.edit_message_text(
                "Список устройств устарел. Открой меню управления лампами заново."
            )
            return
        selected_devices = selection["devices"]
        if index < 1 or index > len(selected_devices):
            await query.edit_message_text("Устройство не найдено.")
            return
        device = selected_devices[index - 1]
        action = selection["action"]
        if not device["id"]:
            await query.edit_message_text("У устройства отсутствует ID.")
            return
        try:
            name = device["name"]
            client = get_smart_home(context)
            if action == "on":
                await client.send_device_action(
                    str(device["id"]),
                    "devices.capabilities.on_off",
                    "on",
                    True,
                )
                result = "включена"
            elif action == "off":
                await client.send_device_action(
                    str(device["id"]),
                    "devices.capabilities.on_off",
                    "on",
                    False,
                )
                result = "выключена"
            elif action == "dim":
                await client.send_device_action(
                    str(device["id"]),
                    "devices.capabilities.range",
                    "brightness",
                    50,
                )
                result = "яркость установлена на 50%"
            elif action == "warm":
                await client.send_device_action(
                    str(device["id"]),
                    "devices.capabilities.color_setting",
                    "temperature_k",
                    2700,
                )
                result = "температура установлена на 2700 К"
            elif action == "cool":
                await client.send_device_action(
                    str(device["id"]),
                    "devices.capabilities.color_setting",
                    "temperature_k",
                    5000,
                )
                result = "температура установлена на 5000 К"
            else:
                await query.edit_message_text("Неизвестное действие умного дома.")
                return
        except SmartHomeError as error:
            await query.edit_message_text(str(error))
            return
        await query.edit_message_text(f"{name}: {result}")
        return

    if len(parts) == 2 and parts[1] == "scene":
        try:
            scenarios = await get_smart_home(context).get_scenarios()
        except SmartHomeError as error:
            await query.edit_message_text(str(error))
            return
        if not scenarios:
            await query.edit_message_text("Сценариев Яндекса не найдено.")
            return
        selection_id = secrets.token_urlsafe(5)
        save_selection(
            context,
            "scene_selections",
            selection_id,
            [
                {
                    "id": str(scenario.get("id", "")),
                    "name": str(scenario.get("name", f"Сценарий {index}")),
                }
                for index, scenario in enumerate(scenarios, start=1)
            ],
        )
        await query.edit_message_text(
            "Выбери сценарий:",
            reply_markup=scenario_menu(scenarios, selection_id),
        )
        return

    if len(parts) == 4 and parts[1] == "run_scene":
        try:
            index = int(parts[3])
        except ValueError:
            await query.edit_message_text("Неверный номер сценария.")
            return
        scenarios = context.user_data.get("scene_selections", {}).get(parts[2])
        if scenarios is None or index < 1 or index > len(scenarios):
            await query.edit_message_text(
                "Список сценариев устарел. Открой меню сценариев заново."
            )
            return
        scenario = scenarios[index - 1]
        if not scenario["id"]:
            await query.edit_message_text("У сценария отсутствует ID.")
            return
        try:
            name = await get_smart_home(context).run_scene(scenario["id"])
        except SmartHomeError as error:
            await query.edit_message_text(str(error))
            return
        await query.edit_message_text(f"✅ Сценарий «{name}» запущен")
        return

    await query.edit_message_text("Неизвестное действие умного дома.")


async def reminder_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if query is None:
        return
    await query.answer()

    data = query.data or ""
    if data.startswith("menu:"):
        await handle_menu_callback(query, data, update, context)
        return
    if data.startswith("smart:"):
        await handle_smart_callback(query, data, context)
        return

    parts = data.split(":")
    if len(parts) != 3:
        await query.edit_message_text("Не удалось обработать действие.")
        return

    _, action, raw_id = parts
    try:
        reminder_id = int(raw_id)
    except ValueError:
        await query.edit_message_text("Не удалось обработать действие.")
        return

    database = get_database(context)
    reminder = database.get_reminder(reminder_id)
    if reminder is None:
        await query.edit_message_text("Такого напоминания больше нет.")
        return
    if (
        update.effective_chat is None
        or reminder["chat_id"] != update.effective_chat.id
    ):
        await query.edit_message_text("Это напоминание из другого чата.")
        return
    if reminder["status"] != "pending":
        await query.edit_message_text("Это напоминание уже закрыто.")
        return

    if action == "done":
        database.set_status(reminder_id, "done")
        cancel_reminder_jobs(context.application, reminder_id)
        await query.edit_message_text("Отлично, дело закрыто")
    elif action == "device":
        action_type = reminder["action_type"]
        target = reminder["action_target"]
        if action_type not in {"on", "off"} or not target:
            await query.edit_message_text("Действие для этого дела недоступно")
            return
        client = get_smart_home(context)
        try:
            name = await client.set_on_off(target, action_type == "on")
        except SmartHomeError as error:
            await query.edit_message_text(str(error))
            return
        database.set_status(reminder_id, "done")
        cancel_reminder_jobs(context.application, reminder_id)
        label = "включена" if action_type == "on" else "выключена"
        await query.edit_message_text(f"{name}: {label}")
    elif action == "cancel":
        database.set_status(reminder_id, "cancelled")
        cancel_reminder_jobs(context.application, reminder_id)
        await query.edit_message_text("Напоминание закрыто")
    elif action == "hour":
        new_due_at = datetime.now() + timedelta(hours=1)
        database.update_due_at(reminder_id, new_due_at.isoformat())
        new_due_at = schedule_reminder(
            context.application,
            reminder_id,
            new_due_at,
        )
        await query.edit_message_text(
            f"Перенесено на {new_due_at.strftime('%H:%M')}"
        )
    elif action == "tomorrow":
        current_due = datetime.fromisoformat(reminder["due_at"])
        new_due_at = postpone_tomorrow(current_due)
        database.update_due_at(reminder_id, new_due_at.isoformat())
        new_due_at = schedule_reminder(
            context.application,
            reminder_id,
            new_due_at,
        )
        await query.edit_message_text(
            f"Перенесено на завтра в {new_due_at.strftime('%H:%M')}"
        )
    else:
        await query.edit_message_text("Не удалось обработать действие.")


async def list_reminders(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    database = get_database(context)
    reminders = database.list_reminders(update.effective_chat.id)
    if not reminders:
        await update.effective_message.reply_text("✅ Нет незакрытых напоминаний.")
        return

    lines = ["📋 Незакрытые напоминания"]
    today_date = datetime.now().date()
    for reminder in reminders:
        due_at = datetime.fromisoformat(reminder["due_at"])
        if due_at < datetime.now():
            label = "Просрочено"
        elif due_at.date() == today_date:
            label = "Сегодня"
        else:
            label = due_at.strftime("%d.%m")
        lines.append(
            f"• #{reminder['id']} {reminder['text']} — "
            f"{label}, {due_at.strftime('%H:%M')}"
        )
    await reply_text_in_chunks(update.effective_message, lines)


async def today(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    database = get_database(context)
    today_date = datetime.now().date().isoformat()
    reminders = database.list_today(update.effective_chat.id, today_date)
    if not reminders:
        await update.effective_message.reply_text("📅 На сегодня пока нет дел.")
        return

    done_count = sum(
        1 for reminder in reminders if reminder["status"] == "done"
    )
    active_count = sum(
        1 for reminder in reminders if reminder["status"] == "pending"
    )
    lines = ["📅 Чек-лист на сегодня"]
    for reminder in reminders:
        due_at = datetime.fromisoformat(reminder["due_at"])
        marker = "✅" if reminder["status"] == "done" else "▫️"
        lines.append(
            f"{marker} #{reminder['id']} {reminder['text']} — "
            f"{due_at.strftime('%H:%M')}"
        )

    progress = done_count / len(reminders)
    filled = round(progress * 10)
    progress_bar = "▰" * filled + "▱" * (10 - filled)
    lines.extend(
        [
            f"\nПрогресс: {done_count}/{len(reminders)}",
            f"{progress_bar} {progress:.0%}",
        ]
    )
    if active_count:
        lines.append(f"Осталось: {active_count}")
    await reply_text_in_chunks(update.effective_message, lines)


async def find(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await find_reminders_by_text(update, context, " ".join(context.args))


async def find_reminders_by_text(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    query: str,
) -> None:
    query = query.strip()
    if not query:
        await update.effective_message.reply_text(
            "Укажи текст для поиска: /find мусор"
        )
        return

    database = get_database(context)
    reminders = database.find_reminders(update.effective_chat.id, query)
    if not reminders:
        await update.effective_message.reply_text("🔎 Ничего не найдено.")
        return

    lines = [f"🔎 Найдено для «{query}»:"]
    for reminder in reminders:
        status = {
            "pending": "ожидает",
            "done": "выполнено",
            "cancelled": "не актуально",
        }.get(reminder["status"], reminder["status"])
        due_at = datetime.fromisoformat(reminder["due_at"])
        lines.append(
            f"• #{reminder['id']} {reminder['text']} — "
            f"{due_at.strftime('%d.%m %H:%M')} "
            f"({status})"
        )
    await reply_text_in_chunks(update.effective_message, lines)


async def postpone(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await postpone_reminder_from_text(
        update,
        context,
        context.args[0] if context.args else "",
    )


async def postpone_reminder_from_text(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    raw_id: str,
) -> None:
    if not raw_id.strip():
        await update.effective_message.reply_text(
            "Укажи номер дела: /postpone 1"
        )
        return

    try:
        reminder_id = int(raw_id.strip())
    except ValueError:
        await update.effective_message.reply_text(
            "Номер дела должен быть числом: /postpone 1"
        )
        return

    database = get_database(context)
    reminder = database.get_reminder(reminder_id)
    if (
        reminder is None
        or reminder["chat_id"] != update.effective_chat.id
        or reminder["status"] != "pending"
    ):
        await update.effective_message.reply_text("Такого дела нет.")
        return

    current_due = datetime.fromisoformat(reminder["due_at"])
    new_due_at = postpone_tomorrow(current_due)
    database.update_due_at(reminder_id, new_due_at.isoformat())
    new_due_at = schedule_reminder(context.application, reminder_id, new_due_at)
    await update.effective_message.reply_text(
        f"Перенесено на завтра в {new_due_at.strftime('%H:%M')}"
    )


async def quiet(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await configure_quiet_hours(update, context, context.args)


async def configure_quiet_hours(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    arguments: list[str],
) -> None:
    if len(arguments) != 2:
        await update.effective_message.reply_text(
            "Укажи начало и конец тихих часов: /quiet 22:00 9:00"
        )
        return

    try:
        parse_clock(arguments[0])
        parse_clock(arguments[1])
        adjust_for_quiet_hours(datetime.now(), arguments[0], arguments[1])
    except ValueError as error:
        await update.effective_message.reply_text(str(error))
        return

    database = get_database(context)
    database.set_quiet_hours(
        chat_id=update.effective_chat.id,
        start_time=arguments[0],
        end_time=arguments[1],
        updated_at=datetime.now().isoformat(),
    )
    for reminder in database.list_reminders(update.effective_chat.id):
        if reminder["alerts_finished"]:
            continue
        repeat_count = int(reminder["repeat_count"])
        due_at = (
            datetime.now() + timedelta(minutes=10)
            if repeat_count > 0
            else datetime.fromisoformat(reminder["due_at"])
        )
        adjusted_due = adjust_for_quiet_hours(
            due_at,
            arguments[0],
            arguments[1],
        )
        if adjusted_due != due_at:
            database.update_due_at(
                int(reminder["id"]),
                adjusted_due.isoformat(),
                reset_repeat_count=False,
            )
        if repeat_count > 0 or adjusted_due != due_at:
            schedule_reminder(
                context.application,
                int(reminder["id"]),
                adjusted_due,
                repeat_count=repeat_count,
            )
    await update.effective_message.reply_text(
        f"Тихие часы настроены: с {arguments[0]} до {arguments[1]}"
    )


async def devices(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    client = get_smart_home(context)
    try:
        device_list = await client.get_devices()
    except SmartHomeError as error:
        await update.effective_message.reply_text(str(error))
        return

    if not device_list:
        await update.effective_message.reply_text("Устройств не найдено.")
        return

    lines = ["💡 Устройства в Умном доме"]
    for index, device in enumerate(device_list, start=1):
        name = str(device.get("name", "Без названия"))
        enabled = None
        capabilities = device.get("capabilities") or []
        if isinstance(capabilities, list):
            for capability in capabilities:
                if not isinstance(capability, dict):
                    continue
                state = capability.get("state", {})
                if (
                    capability.get("type") == "devices.capabilities.on_off"
                    and isinstance(state, dict)
                ):
                    enabled = (
                        state.get("instance") == "on"
                        and state.get("value") is True
                    )
        status = (
            "состояние неизвестно"
            if enabled is None
            else ("включена" if enabled else "выключена")
        )
        lines.append(f"• {index}. {name} — {status}")
    await reply_text_in_chunks(update.effective_message, lines)


async def turn_on(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await set_device_power(update, context, True)


async def turn_off(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await set_device_power(update, context, False)


async def set_device_power(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    enabled: bool,
) -> None:
    if not context.args:
        await update.effective_message.reply_text(
            "Укажи номер или название: /on кухня или /off 1"
        )
        return

    client = get_smart_home(context)
    selector = " ".join(context.args)
    try:
        name = await client.set_on_off(selector, enabled)
    except SmartHomeError as error:
        await update.effective_message.reply_text(str(error))
        return

    action = "включена" if enabled else "выключена"
    await update.effective_message.reply_text(f"✅ {name}: {action}")


async def dim(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await set_brightness(update, context, 50)


async def set_brightness(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    value: int,
) -> None:
    if not context.args:
        await update.effective_message.reply_text(
            "Укажи номер или название: /dim кухня"
        )
        return

    client = get_smart_home(context)
    try:
        name = await client.set_brightness(" ".join(context.args), value)
    except SmartHomeError as error:
        await update.effective_message.reply_text(str(error))
        return
    await update.effective_message.reply_text(
        f"✅ {name}: яркость установлена на {value}%"
    )


async def warm(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await set_temperature(update, context, 2700)


async def cool(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await set_temperature(update, context, 5000)


async def set_temperature(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    value: int,
) -> None:
    if not context.args:
        await update.effective_message.reply_text(
            "Укажи номер или название: /warm кухня или /cool кухня"
        )
        return

    client = get_smart_home(context)
    try:
        name = await client.set_color_temperature(" ".join(context.args), value)
    except SmartHomeError as error:
        await update.effective_message.reply_text(str(error))
        return
    await update.effective_message.reply_text(
        f"✅ {name}: температура установлена на {value} К"
    )


async def scene(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.args:
        await update.effective_message.reply_text(
            "Укажи название сценария: /scene bedtime"
        )
        return

    client = get_smart_home(context)
    try:
        name = await client.run_scene(" ".join(context.args))
    except SmartHomeError as error:
        await update.effective_message.reply_text(str(error))
        return
    await update.effective_message.reply_text(f"✅ Сценарий «{name}» запущен")


def register_handlers(application: Application) -> None:
    application.add_handler(
        TypeHandler(Update, authorize_update),
        group=-2,
    )
    application.add_handler(
        MessageHandler(filters.COMMAND, clear_pending_input),
        group=-1,
    )
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("remind", remind))
    application.add_handler(CommandHandler("list", list_reminders))
    application.add_handler(CommandHandler("today", today))
    application.add_handler(CommandHandler("find", find))
    application.add_handler(CommandHandler("postpone", postpone))
    application.add_handler(CommandHandler("quiet", quiet))
    application.add_handler(CommandHandler("devices", devices))
    application.add_handler(CommandHandler("on", turn_on))
    application.add_handler(CommandHandler("off", turn_off))
    application.add_handler(CommandHandler("dim", dim))
    application.add_handler(CommandHandler("warm", warm))
    application.add_handler(CommandHandler("cool", cool))
    application.add_handler(CommandHandler("scene", scene))
    application.add_handler(CallbackQueryHandler(reminder_callback))
    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text_message)
    )


async def restore_pending_reminders(application: Application) -> None:
    """Восстанавливает незакрытые напоминания после перезапуска бота."""
    database = application.bot_data.get("database")
    if database is None:
        database = ReminderDatabase(DATABASE_PATH)
        application.bot_data["database"] = database
    for reminder in database.list_pending_reminders():
        due_at = datetime.fromisoformat(reminder["due_at"])
        schedule_reminder(
            application,
            int(reminder["id"]),
            due_at,
            repeat_count=int(reminder["repeat_count"]),
        )


async def close_database(application: Application) -> None:
    """Закрывает соединение с базой при штатном завершении бота."""
    database = application.bot_data.pop("database", None)
    if database is not None:
        database.close()
