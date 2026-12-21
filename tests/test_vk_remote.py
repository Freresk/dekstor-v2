from __future__ import annotations

import asyncio
import json

import httpx

from dekstor_v2.integrations.remote.vk import (
    RemoteCommand,
    RemoteReply,
    VKClient,
    VKRemoteService,
)
from dekstor_v2.settings.config import AppConfig

CODE = "ABCD2345"


class FakeVKClient:
    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.callbacks: list[dict] = []
        self.uploads: list[str] = []
        self.downloads: list[str] = []

    async def send_message(self, peer_id, text, *, keyboard=None, attachment=None):
        self.sent.append(
            {
                "peer_id": peer_id,
                "text": text,
                "keyboard": keyboard,
                "attachment": attachment,
            }
        )
        return {"message_id": len(self.sent)}

    async def answer_callback(self, event_id, user_id, peer_id, text):
        self.callbacks.append({"event_id": event_id, "user_id": user_id, "peer_id": peer_id, "text": text})

    async def upload_message_photo(self, path, peer_id):
        self.uploads.append(str(path))
        return "photo-238323546_42"

    async def download(self, url, destination, *, max_bytes=0):
        self.downloads.append(url)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(b"fake-image-bytes")
        return destination


def message_update(from_id: int, text: str, *, peer_id: int | None = None, message_id: int = 1) -> dict:
    return {
        "type": "message_new",
        "object": {
            "message": {
                "id": message_id,
                "from_id": from_id,
                "peer_id": peer_id if peer_id is not None else from_id,
                "text": text,
            }
        },
    }


def make_service(handler, *, allowed: int = 0, fake: FakeVKClient | None = None):
    config = AppConfig()
    config.remote.vk_allowed_user_id = allowed
    bound: list[int] = []
    fake = fake or FakeVKClient()

    def on_bound(user_id: int) -> None:
        config.remote.vk_allowed_user_id = user_id
        bound.append(user_id)

    service = VKRemoteService(
        config_provider=lambda: config,
        token="token",
        on_command=handler,
        on_bound=on_bound,
        client=fake,
        pairing_code=CODE,
    )
    return service, fake, config, bound


def run(coro):
    return asyncio.run(coro)


def test_pairing_and_allowlist():
    calls = []

    async def handler(command, confirm):
        calls.append(command.text)
        return f"Выполнено: {command.text}"

    async def scenario():
        service, fake, config, bound = make_service(handler)

        # Wrong code does not bind anyone and reveals only the sender's own ID.
        await service.handle_update(message_update(111, "/start WRONG"))
        assert not bound
        assert config.remote.vk_allowed_user_id == 0
        assert fake.sent[-1]["text"].find("111") >= 0

        # The correct one-time code binds this VK account.
        await service.handle_update(message_update(111, f"/start {CODE}", message_id=2))
        assert bound == [111]
        assert config.remote.vk_allowed_user_id == 111
        assert service.pairing_code == ""
        assert "привязан" in fake.sent[-1]["text"]

        # Another account cannot issue commands even after the bot is bound.
        await service.handle_update(message_update(222, "открой ютуб", message_id=3))
        assert calls == []
        assert "другому аккаунту" in fake.sent[-1]["text"]

        # Group chats are rejected even for the paired account.
        await service.handle_update(
            message_update(111, "открой ютуб", peer_id=2_000_000_003, message_id=4)
        )
        assert calls == []
        assert "личном диалоге" in fake.sent[-1]["text"]

        # The paired account can run a command; the result is sent back.
        await service.handle_update(message_update(111, "который час", message_id=5))
        assert service._command_task is not None
        await service._command_task
        assert calls == ["который час"]
        assert fake.sent[-1]["text"] == "Выполнено: который час"
        await service._command_task

    run(scenario())


def test_help_status_and_cancel_do_not_execute_commands():
    calls = []

    async def handler(command, confirm):
        calls.append(command.text)
        return "ok"

    async def scenario():
        service, fake, _config, _bound = make_service(handler, allowed=111)
        for index, (text, expected) in enumerate(
            (("/help", "примеры"), ("/id", "111"), ("/status", "активен")), start=1
        ):
            fake.sent.clear()
            await service.handle_update(message_update(111, text, message_id=index))
            assert expected in fake.sent[-1]["text"].casefold()
        fake.sent.clear()
        await service.handle_update(message_update(111, "/cancel", message_id=20))
        assert "нет ожидающего" in fake.sent[-1]["text"].casefold()
        assert calls == []

    run(scenario())


def test_remote_confirmation_by_text():
    async def handler(command, confirm):
        approved = await confirm("Закрыть окно", "Окно: Chrome — закрыть?")
        return f"result:{approved}"

    async def scenario():
        service, fake, _config, _bound = make_service(handler, allowed=111)
        await service.handle_update(message_update(111, "закрой окно"))
        for _ in range(100):
            if any(item["keyboard"] for item in fake.sent):
                break
            await asyncio.sleep(0.005)
        confirmation = next(item for item in fake.sent if item["keyboard"])
        assert "Требуется подтверждение" in confirmation["text"]
        assert "Закрыть окно" in confirmation["text"]
        assert service._pending is not None

        # A random message does not execute as a command while confirmation is pending.
        await service.handle_update(message_update(111, "открой ютуб", message_id=2))
        assert "ожидается подтверждение" in fake.sent[-1]["text"].casefold()
        assert service._command_task is not None and not service._command_task.done()

        await service.handle_update(message_update(111, "да", message_id=3))
        await service._command_task
        assert fake.sent[-1]["text"] == "result:True"
        assert service._pending is None
        await service._command_task

    run(scenario())


def test_remote_confirmation_by_button_and_other_user_cannot_approve():
    async def handler(command, confirm):
        approved = await confirm("Удалить файл", "Удалить файл?")
        return f"result:{approved}"

    async def scenario():
        service, fake, _config, _bound = make_service(handler, allowed=111)
        await service.handle_update(message_update(111, "удали файл"))
        for _ in range(100):
            if any(item["keyboard"] for item in fake.sent):
                break
            await asyncio.sleep(0.005)
        confirmation = next(item for item in fake.sent if item["keyboard"])
        payload = json.loads(confirmation["keyboard"]["buttons"][0][0]["action"]["payload"])
        assert payload["action"] == "confirm" and payload["nonce"]

        # A different VK account cannot approve the pending action.
        await service.handle_update(
            {
                "type": "message_event",
                "object": {
                    "user_id": 222,
                    "peer_id": 222,
                    "event_id": "e-other",
                    "payload": payload,
                },
            }
        )
        assert service._command_task is not None and not service._command_task.done()
        assert not fake.callbacks

        await service.handle_update(
            {
                "type": "message_event",
                "object": {
                    "user_id": 111,
                    "peer_id": 111,
                    "event_id": "e-ok",
                    "payload": payload,
                },
            }
        )
        await service._command_task
        assert fake.sent[-1]["text"] == "result:True"
        assert fake.callbacks and fake.callbacks[-1]["event_id"] == "e-ok"
        assert "Подтверждено" in fake.callbacks[-1]["text"]
        await service._command_task

    run(scenario())


def test_remote_confirmation_cancel_and_timeout():
    async def handler(command, confirm):
        approved = await confirm("Опасное действие", "Точно?")
        return f"result:{approved}"

    async def scenario():
        service, fake, _config, _bound = make_service(handler, allowed=111)
        await service.handle_update(message_update(111, "закрой окно", message_id=1))
        for _ in range(100):
            if any(item["keyboard"] for item in fake.sent):
                break
            await asyncio.sleep(0.005)
        await service.handle_update(message_update(111, "отмена", message_id=2))
        await service._command_task
        assert fake.sent[-1]["text"] == "result:False"
        assert service._pending is None
        await service._command_task

        service._confirm_timeout = 0.05
        fake.sent.clear()
        await service.handle_update(message_update(111, "закрой окно", message_id=3))
        await asyncio.wait_for(service._command_task, timeout=2)
        assert fake.sent[-1]["text"] == "result:False"
        assert any("истекло" in item["text"].casefold() for item in fake.sent)
        await service._command_task

    run(scenario())


def test_vk_screenshot_reply_uploads_photo(tmp_path):
    shot = tmp_path / "shot.png"
    shot.write_bytes(b"fake-png")

    async def handler(command, confirm):
        return RemoteReply(text="Скриншот экрана", attachments=[shot])

    async def scenario():
        service, fake, _config, _bound = make_service(handler, allowed=111)
        await service.handle_update(message_update(111, "сделай скриншот"))
        await service._command_task
        assert fake.uploads == [str(shot)]
        assert fake.sent[-1]["attachment"] == "photo-238323546_42"
        assert fake.sent[-1]["text"] == "Скриншот экрана"
        await service._command_task

    run(scenario())


def test_vk_screenshot_slash_is_normalized():
    seen = []

    async def handler(command, confirm):
        seen.append(command.text)
        return "ok"

    async def scenario():
        service, _fake, _config, _bound = make_service(handler, allowed=111)
        await service.handle_update(message_update(111, "/screenshot"))
        await service._command_task
        assert seen == ["сделай скриншот"]
        await service._command_task

    run(scenario())


def test_vk_incoming_photo_is_downloaded_and_passed_to_handler(tmp_path):
    received = []

    async def handler(command, confirm):
        received.extend(command.attachments)
        return "Принял вложение"

    async def scenario():
        service, fake, _config, _bound = make_service(handler, allowed=111)
        update = {
            "type": "message_new",
            "object": {
                "message": {
                    "id": 9,
                    "from_id": 111,
                    "peer_id": 111,
                    "text": "что на фото?",
                    "attachments": [
                        {
                            "type": "photo",
                            "photo": {
                                "sizes": [
                                    {"width": 100, "height": 100, "url": "https://cdn.example/small.jpg"},
                                    {"width": 800, "height": 600, "url": "https://cdn.example/big.jpg"},
                                ]
                            },
                        }
                    ],
                }
            },
        }
        await service.handle_update(update)
        await service._command_task
        assert fake.downloads == ["https://cdn.example/big.jpg"]
        assert len(received) == 1
        assert received[0].suffix == ".jpg"
        # Temporary downloaded files are removed after the reply is sent.
        assert not received[0].exists()
        assert "Принял вложение" in fake.sent[-1]["text"]
        await service._command_task

    run(scenario())


def test_vk_client_api_calls():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path.endswith("groups.getLongPollServer"):
            return httpx.Response(200, json={"response": {"server": "https://lp.example", "key": "k", "ts": "42"}})
        if request.url.path.endswith("messages.send"):
            return httpx.Response(200, json={"response": {"message_id": 7}})
        return httpx.Response(200, json={"response": 1})

    async def scenario():
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as http:
            client = VKClient("super-secret-token", http_client=http)
            server, key, ts = await client.get_long_poll_server(123456)
            assert (server, key, ts) == ("https://lp.example", "k", "42")
            await client.send_message(
                111, "привет", keyboard={"inline": True, "buttons": []}
            )
            await client.answer_callback("e1", 111, 111, "ok")
        assert len(requests) == 3
        body = requests[0].content.decode("utf-8")
        assert "access_token=super-secret-token" in body
        assert "group_id=123456" in body
        assert "v=5.199" in body
        send_body = requests[1].content.decode("utf-8")
        assert "peer_id=111" in send_body
        assert "random_id=" in send_body
        assert "disable_mentions=1" in send_body

    run(scenario())


def test_remote_config_defaults_are_safe():
    cfg = AppConfig()
    assert cfg.remote.enabled is False
    assert cfg.remote.vk_allowed_user_id == 0
    assert cfg.remote.confirm_dangerous is True
