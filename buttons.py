"""Создание кнопок для сообщений бота."""

from typing import Optional

from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    ReplyKeyboardMarkup,
)


def _button_label(value: object, fallback: str) -> str:
    label = str(value or fallback)
    if len(label) > 60:
        return f"{label[:57]}..."
    return label


def reminder_buttons(
    reminder_id: int,
    action_type: Optional[str] = None,
) -> InlineKeyboardMarkup:
    """Кнопки для активного напоминания."""
    rows = []
    if action_type in {"on", "off"}:
        label = "Включить" if action_type == "on" else "Выключить"
        rows.append(
            [InlineKeyboardButton(label, callback_data=f"reminder:device:{reminder_id}")]
        )
    rows.extend(
        [
            [InlineKeyboardButton("Сделала", callback_data=f"reminder:done:{reminder_id}")],
            [InlineKeyboardButton("Перенеси на час", callback_data=f"reminder:hour:{reminder_id}")],
            [InlineKeyboardButton("Не актуально", callback_data=f"reminder:cancel:{reminder_id}")],
        ]
    )
    return InlineKeyboardMarkup(rows)


def postpone_button(reminder_id: int) -> InlineKeyboardMarkup:
    """Кнопка переноса незакрытого дела на завтра."""
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("Перенести на завтра", callback_data=f"reminder:tomorrow:{reminder_id}")]
        ]
    )


def main_menu() -> InlineKeyboardMarkup:
    """Главное меню всех функций бота."""
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("Создать", callback_data="menu:remind"),
                InlineKeyboardButton("Список", callback_data="menu:list"),
            ],
            [
                InlineKeyboardButton("Сегодня", callback_data="menu:today"),
                InlineKeyboardButton("Найти", callback_data="menu:find"),
            ],
            [
                InlineKeyboardButton("Перенести", callback_data="menu:postpone"),
                InlineKeyboardButton("Тихие часы", callback_data="menu:quiet"),
            ],
            [
                InlineKeyboardButton("Устройства", callback_data="menu:devices"),
                InlineKeyboardButton("Умный дом", callback_data="menu:smart"),
            ],
        ]
    )


def persistent_menu() -> ReplyKeyboardMarkup:
    """Клавиатура чата, остающаяся доступной после каждого сообщения."""
    return ReplyKeyboardMarkup(
        [
            ["➕ Напоминание", "📋 Список"],
            ["📅 Сегодня", "🔎 Поиск"],
            ["⏰ Тихие часы", "💡 Устройства"],
            ["⏭ Перенос", "🏠 Умный дом"],
        ],
        resize_keyboard=True,
        is_persistent=True,
        input_field_placeholder="Выберите действие",
    )


def smart_menu() -> InlineKeyboardMarkup:
    """Меню управления лампами и сценариями."""
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("Включить", callback_data="smart:show:on"),
                InlineKeyboardButton("Выключить", callback_data="smart:show:off"),
            ],
            [
                InlineKeyboardButton("Яркость 50%", callback_data="smart:show:dim"),
                InlineKeyboardButton("Теплый свет", callback_data="smart:show:warm"),
            ],
            [
                InlineKeyboardButton("Холодный свет", callback_data="smart:show:cool"),
                InlineKeyboardButton("Сценарий", callback_data="smart:scene"),
            ],
            [InlineKeyboardButton("Назад", callback_data="menu:main")],
        ]
    )


def device_menu(
    devices: list[dict],
    selection_id: str,
) -> InlineKeyboardMarkup:
    """Список устройств для inline-действия."""
    rows = []
    for index, device in enumerate(devices, start=1):
        name = _button_label(device.get("name"), f"Устройство {index}")
        rows.append(
            [
                InlineKeyboardButton(
                    name,
                    callback_data=f"smart:run:{selection_id}:{index}",
                )
            ]
        )
    rows.append([InlineKeyboardButton("Назад", callback_data="menu:smart")])
    return InlineKeyboardMarkup(rows)


def scenario_menu(
    scenarios: list[dict],
    selection_id: str,
) -> InlineKeyboardMarkup:
    """Список сценариев Яндекса для запуска кнопкой."""
    rows = []
    for index, scenario in enumerate(scenarios, start=1):
        name = _button_label(scenario.get("name"), f"Сценарий {index}")
        rows.append(
            [
                InlineKeyboardButton(
                    name,
                    callback_data=f"smart:run_scene:{selection_id}:{index}",
                )
            ]
        )
    rows.append([InlineKeyboardButton("Назад", callback_data="menu:smart")])
    return InlineKeyboardMarkup(rows)
