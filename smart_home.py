"""Работа с API Умного дома Яндекса."""

import os
import asyncio
import random
from typing import Any, Optional

import httpx


class SmartHomeError(Exception):
    """Понятная ошибка работы с API Яндекса."""


class SmartHomeClient:
    def __init__(
        self,
        token: Optional[str] = None,
        base_url: str = "https://api.iot.yandex.net",
        timeout_seconds: float = 15,
        retry_count: int = 2,
    ) -> None:
        self.token = (token or os.getenv("YANDEX_OAUTH_TOKEN") or "").strip() or None
        self.base_url = base_url.rstrip("/")
        try:
            timeout = float(os.getenv("YANDEX_TIMEOUT_SECONDS", str(timeout_seconds)))
        except ValueError:
            timeout = timeout_seconds
        self.timeout_seconds = timeout if timeout > 0 else timeout_seconds
        self.retry_count = max(0, int(retry_count))

    async def _retry_request(
        self,
        callback,
    ):
        last_error = None
        for attempt in range(self.retry_count + 1):
            try:
                return await callback()
            except httpx.HTTPStatusError as error:
                last_error = error
                status = error.response.status_code
                if status not in {429, 502, 503, 504} or attempt >= self.retry_count:
                    raise
            except httpx.TimeoutException as error:
                last_error = error
                if attempt >= self.retry_count:
                    raise
            except httpx.ConnectError as error:
                last_error = error
                if attempt >= self.retry_count:
                    raise
            await asyncio.sleep(
                min(1.0 * (2 ** attempt), 8.0) + random.uniform(0.0, 0.25)
            )
        if last_error is not None:
            raise last_error

    async def get_user_info(self) -> dict[str, Any]:
        if not self.token:
            raise SmartHomeError(
                "Не задан токен Яндекса. Задай YANDEX_OAUTH_TOKEN в переменных окружения."
            )

        try:
            async def request_user_info():
                async with httpx.AsyncClient(
                    timeout=self.timeout_seconds
                ) as client:
                    response = await client.get(
                        f"{self.base_url}/v1.0/user/info",
                        headers={"Authorization": f"Bearer {self.token}"},
                    )
                    response.raise_for_status()
                    user_info = response.json()
                    if not isinstance(user_info, dict):
                        raise SmartHomeError(
                            "Яндекс вернул ответ о устройствах в неожиданном формате."
                        )
                    return user_info

            return await self._retry_request(request_user_info)
        except httpx.HTTPStatusError as error:
            if error.response.status_code in {401, 403}:
                raise SmartHomeError(
                    "Яндекс не разрешил доступ. Проверь OAuth-токен и права "
                    "просмотра устройств."
                ) from error
            raise SmartHomeError(
                f"Яндекс вернул ошибку HTTP {error.response.status_code}."
            ) from error
        except (httpx.HTTPError, ValueError) as error:
            raise SmartHomeError(
                "API Яндекса сейчас недоступен. Повтори действие позже."
            ) from error

    async def get_devices(self) -> list[dict[str, Any]]:
        info = await self.get_user_info()
        rooms = info.get("rooms") or []
        devices = info.get("devices") or []
        if not isinstance(rooms, list) or not isinstance(devices, list):
            raise SmartHomeError(
                "Яндекс вернул список устройств в неожиданном формате."
            )
        if any(not isinstance(device, dict) for device in devices):
            raise SmartHomeError(
                "Яндекс вернул устройство в неожиданном формате."
            )
        if devices:
            return devices

        for room in rooms:
            room_devices = room.get("devices", []) if isinstance(room, dict) else []
            if isinstance(room_devices, list):
                devices.extend(room_devices)
        if any(not isinstance(device, dict) for device in devices):
            raise SmartHomeError(
                "Яндекс вернул устройство в неожиданном формате."
            )
        return devices

    async def get_scenarios(self) -> list[dict[str, Any]]:
        info = await self.get_user_info()
        scenarios = info.get("scenarios") or []
        if not isinstance(scenarios, list):
            raise SmartHomeError(
                "Яндекс вернул список сценариев в неожиданном формате."
            )
        if any(not isinstance(scenario, dict) for scenario in scenarios):
            raise SmartHomeError(
                "Яндекс вернул сценарий в неожиданном формате."
            )
        return scenarios

    def find_device(
        self,
        devices: list[dict[str, Any]],
        selector: str,
    ) -> Optional[dict[str, Any]]:
        selector = selector.strip()
        if selector.isdigit():
            index = int(selector)
            if 1 <= index <= len(devices):
                return devices[index - 1]
            return None

        normalized = selector.lower()
        for device in devices:
            if str(device.get("name", "")).lower() == normalized:
                return device
        matches = [
            device
            for device in devices
            if normalized in str(device.get("name", "")).lower()
        ]
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            names = ", ".join(str(device.get("name", "Без названия")) for device in matches)
            raise SmartHomeError(
                f"Нашлось несколько устройств: {names}. Укажи точное название."
            )
        return None

    async def send_device_action(
        self,
        device_id: str,
        capability_type: str,
        instance: str,
        value: Any,
    ) -> None:
        if not self.token:
            raise SmartHomeError(
                "Не задан токен Яндекса. Задай YANDEX_OAUTH_TOKEN в переменных окружения."
            )

        payload = {
            "devices": [
                {
                    "id": device_id,
                    "actions": [
                        {
                            "type": capability_type,
                            "state": {
                                "instance": instance,
                                "value": value,
                            },
                        }
                    ],
                }
            ]
        }
        try:
            async def request_action():
                async with httpx.AsyncClient(
                    timeout=self.timeout_seconds
                ) as client:
                    response = await client.post(
                        f"{self.base_url}/v1.0/devices/actions",
                        headers={"Authorization": f"Bearer {self.token}"},
                        json=payload,
                    )
                    response.raise_for_status()
                    if response.content:
                        self._raise_for_action_failure(response.json())

            await self._retry_request(request_action)
        except httpx.HTTPStatusError as error:
            status_code = error.response.status_code
            if status_code in {401, 403}:
                message = (
                    "Яндекс не разрешил управление устройством. Проверь "
                    "OAuth-токен и право управления устройствами."
                )
            else:
                message = (
                    f"Яндекс не принял команду (HTTP {status_code}). "
                    "Проверь настройки устройства и повтори позже."
                )
            raise SmartHomeError(message) from error
        except (httpx.HTTPError, ValueError) as error:
            raise SmartHomeError(
                "API Яндекса сейчас недоступен. Повтори действие позже."
            ) from error

    @staticmethod
    def _raise_for_action_failure(response_data: Any) -> None:
        if not isinstance(response_data, dict):
            raise SmartHomeError("Яндекс вернул ответ в неожиданном формате.")
        if (
            str(response_data.get("status", "")).upper() == "ERROR"
            or response_data.get("error_code")
            or response_data.get("error_message")
        ):
            raise SmartHomeError(
                "Яндекс не выполнил команду для устройства. "
                "Проверь, что лампа доступна и поддерживает это действие."
            )
        devices = response_data.get("devices", [])
        if not isinstance(devices, list):
            raise SmartHomeError("Яндекс вернул ответ в неожиданном формате.")
        for device in devices:
            if not isinstance(device, dict):
                continue
            if device.get("error_code") or device.get("error_message"):
                raise SmartHomeError(
                    "Яндекс не выполнил команду для выбранного устройства."
                )
            actions = device.get("actions", []) or []
            capabilities = device.get("capabilities", []) or []
            if not isinstance(actions, list) or not isinstance(capabilities, list):
                raise SmartHomeError("Яндекс вернул ответ в неожиданном формате.")
            results = actions + capabilities
            for result in results:
                if not isinstance(result, dict):
                    continue
                state = result.get("state", {})
                if not isinstance(state, dict):
                    continue
                action_result = state.get("action_result", {})
                if not isinstance(action_result, dict):
                    continue
                if (
                    str(action_result.get("status", "")).upper() == "ERROR"
                    or action_result.get("error_code")
                    or action_result.get("error_message")
                ):
                    raise SmartHomeError(
                        "Яндекс не выполнил команду для устройства. "
                        "Проверь, что лампа доступна и поддерживает это действие."
                    )

    async def set_on_off(self, selector: str, enabled: bool) -> str:
        devices = await self.get_devices()
        device = self.find_device(devices, selector)
        if device is None:
            raise SmartHomeError("Устройство не найдено. Проверь номер или название.")
        if not device.get("id"):
            raise SmartHomeError("У устройства отсутствует ID в ответе Яндекса.")
        await self.send_device_action(
            str(device["id"]),
            "devices.capabilities.on_off",
            "on",
            enabled,
        )
        return str(device.get("name", selector))

    async def set_brightness(self, selector: str, value: int = 50) -> str:
        devices = await self.get_devices()
        device = self.find_device(devices, selector)
        if device is None:
            raise SmartHomeError("Устройство не найдено. Проверь номер или название.")
        if not device.get("id"):
            raise SmartHomeError("У устройства отсутствует ID в ответе Яндекса.")
        await self.send_device_action(
            str(device["id"]),
            "devices.capabilities.range",
            "brightness",
            value,
        )
        return str(device.get("name", selector))

    async def set_color_temperature(
        self,
        selector: str,
        value: int,
    ) -> str:
        devices = await self.get_devices()
        device = self.find_device(devices, selector)
        if device is None:
            raise SmartHomeError("Устройство не найдено. Проверь номер или название.")
        if not device.get("id"):
            raise SmartHomeError("У устройства отсутствует ID в ответе Яндекса.")
        await self.send_device_action(
            str(device["id"]),
            "devices.capabilities.color_setting",
            "temperature_k",
            value,
        )
        return str(device.get("name", selector))

    async def run_scene(self, name_or_id: str) -> str:
        scenarios = await self.get_scenarios()
        scenario = None
        for item in scenarios:
            if (
                str(item.get("id", "")) == name_or_id
                or str(item.get("name", "")).lower() == name_or_id.lower()
            ):
                scenario = item
                break
        if scenario is None:
            raise SmartHomeError("Сценарий не найден. Проверь название.")

        scenario_id = str(scenario.get("id", ""))
        if not scenario_id:
            raise SmartHomeError("У сценария отсутствует ID в ответе Яндекса.")
        if not self.token:
            raise SmartHomeError(
                "Не задан токен Яндекса. Задай YANDEX_OAUTH_TOKEN в переменных окружения."
            )

        try:
            async def request_scene():
                async with httpx.AsyncClient(
                    timeout=self.timeout_seconds
                ) as client:
                    response = await client.post(
                        f"{self.base_url}/v1.0/scenarios/{scenario_id}/actions",
                        headers={"Authorization": f"Bearer {self.token}"},
                        json={},
                    )
                    response.raise_for_status()
                    if response.content:
                        self._raise_for_action_failure(response.json())

            await self._retry_request(request_scene)
        except httpx.HTTPStatusError as error:
            if error.response.status_code in {401, 403}:
                raise SmartHomeError(
                    "Яндекс не разрешил запуск сценария. Проверь OAuth-токен."
                ) from error
            raise SmartHomeError(
                f"Яндекс не запустил сценарий (HTTP {error.response.status_code})."
            ) from error
        except (httpx.HTTPError, ValueError) as error:
            raise SmartHomeError(
                "API Яндекса сейчас недоступен. Повтори действие позже."
            ) from error
        return str(scenario.get("name", name_or_id))
