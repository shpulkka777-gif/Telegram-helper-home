"""Проверка выбора устройств и явных ошибок умного дома."""

import asyncio
import json

import httpx
import pytest

import smart_home
from smart_home import SmartHomeClient, SmartHomeError


def test_find_device_by_number_and_name():
    client = SmartHomeClient(token="test-token")
    devices = [
        {"id": "lamp-1", "name": "Кухня"},
        {"id": "lamp-2", "name": "Спальня"},
    ]

    assert client.find_device(devices, "1")["id"] == "lamp-1"
    assert client.find_device(devices, "спаль")["id"] == "lamp-2"
    assert client.find_device(devices, "гостиная") is None


def test_find_device_reports_ambiguous_partial_name():
    client = SmartHomeClient(token="test-token")
    devices = [
        {"id": "lamp-1", "name": "Кухня потолок"},
        {"id": "lamp-2", "name": "Кухня стол"},
    ]

    with pytest.raises(SmartHomeError, match="несколько устройств"):
        client.find_device(devices, "кухня")


def test_action_error_in_success_response_is_not_reported_as_success():
    response_data = {
        "devices": [
            {
                "actions": [
                    {
                        "state": {
                            "action_result": {
                                "status": "ERROR",
                                "error_code": "DEVICE_UNREACHABLE",
                            }
                        }
                    }
                ]
            }
        ]
    }

    with pytest.raises(SmartHomeError, match="не выполнил команду"):
        SmartHomeClient._raise_for_action_failure(response_data)


def test_http_403_returns_permission_hint(monkeypatch):
    real_async_client = httpx.AsyncClient

    def handle_forbidden(request):
        assert request.url.path == "/v1.0/devices/actions"
        return httpx.Response(403, json={"error": "forbidden"})

    transport = httpx.MockTransport(handle_forbidden)
    monkeypatch.setattr(
        smart_home.httpx,
        "AsyncClient",
        lambda **kwargs: real_async_client(transport=transport, **kwargs),
    )
    client = SmartHomeClient(token="test-token")

    with pytest.raises(SmartHomeError, match="право управления"):
        asyncio.run(
            client.send_device_action(
                "lamp-1",
                "devices.capabilities.on_off",
                "on",
                True,
            )
        )


def test_missing_token_error(monkeypatch):
    monkeypatch.delenv("YANDEX_OAUTH_TOKEN", raising=False)
    client = SmartHomeClient(token=None)

    with pytest.raises(SmartHomeError) as error:
        asyncio.run(client.get_devices())

    message = str(error.value).lower()
    assert "токен" in message
    assert "яндекса" in message


def test_device_action_uses_yandex_devices_envelope(monkeypatch):
    received_payload = {}
    real_async_client = httpx.AsyncClient

    def handle_request(request):
        received_payload.update(json.loads(request.content))
        return httpx.Response(200, json={"devices": []})

    transport = httpx.MockTransport(handle_request)
    monkeypatch.setattr(
        smart_home.httpx,
        "AsyncClient",
        lambda **kwargs: real_async_client(transport=transport, **kwargs),
    )
    client = SmartHomeClient(token="test-token")

    asyncio.run(
        client.send_device_action(
            "lamp-1",
            "devices.capabilities.on_off",
            "on",
            True,
        )
    )

    assert received_payload == {
        "devices": [
            {
                "id": "lamp-1",
                "actions": [
                    {
                        "type": "devices.capabilities.on_off",
                        "state": {"instance": "on", "value": True},
                    }
                ],
            }
        ]
    }
