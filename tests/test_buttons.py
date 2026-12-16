"""Проверка текста и callback-кнопок напоминания."""

from buttons import (
    device_menu,
    main_menu,
    persistent_menu,
    postpone_button,
    reminder_buttons,
    scenario_menu,
    smart_menu,
)


def test_reminder_buttons():
    keyboard = reminder_buttons(42).inline_keyboard
    callbacks = [button.callback_data for row in keyboard for button in row]

    assert callbacks == [
        "reminder:done:42",
        "reminder:hour:42",
        "reminder:cancel:42",
    ]


def test_postpone_button():
    keyboard = postpone_button(42).inline_keyboard

    assert keyboard[0][0].callback_data == "reminder:tomorrow:42"


def test_device_action_button():
    keyboard = reminder_buttons(42, "off").inline_keyboard

    assert keyboard[0][0].text == "Выключить"
    assert keyboard[0][0].callback_data == "reminder:device:42"


def test_main_menu_has_all_sections():
    callbacks = [
        button.callback_data
        for row in main_menu().inline_keyboard
        for button in row
    ]

    assert "menu:remind" in callbacks
    assert "menu:list" in callbacks
    assert "menu:today" in callbacks
    assert "menu:smart" in callbacks


def test_smart_menu_and_device_menu():
    smart_callbacks = [
        button.callback_data
        for row in smart_menu().inline_keyboard
        for button in row
    ]
    device_keyboard = device_menu(
        [{"name": "Кухня"}, {"name": "Спальня"}],
        "device-menu",
    ).inline_keyboard

    assert "smart:show:on" in smart_callbacks
    assert "smart:show:dim" in smart_callbacks
    assert device_keyboard[0][0].callback_data == "smart:run:device-menu:1"


def test_persistent_menu_stays_visible():
    keyboard = persistent_menu()
    labels = [button.text for row in keyboard.keyboard for button in row]

    assert keyboard.is_persistent is True
    assert "➕ Напоминание" in labels
    assert "🏠 Умный дом" in labels


def test_scenario_menu_has_selectable_scenarios():
    keyboard = scenario_menu([{"name": "Bedtime"}], "scene-menu").inline_keyboard

    assert keyboard[0][0].text == "Bedtime"
    assert keyboard[0][0].callback_data == "smart:run_scene:scene-menu:1"
