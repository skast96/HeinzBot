import json
import os
import time

import pytest
from telegram.request import HTTPXRequest

from modules.abstract_module import AbstractModule
from utils import api_key_reader, state

BOT = {"id": 1, "is_bot": True, "first_name": "Heinz", "username": "heinz_bot"}


@pytest.fixture(autouse=True)
def isolated_files(tmp_path, monkeypatch):
    """No test may touch the real keys or the real state."""
    for name in list(os.environ):
        if name.startswith(api_key_reader.VARIABLE_PREFIX):
            monkeypatch.delenv(name)
    monkeypatch.setattr(api_key_reader, "SECRET_DIRECTORY", tmp_path / "secrets")
    monkeypatch.setattr(state, "STATE_DIR", tmp_path / "state")
    monkeypatch.setattr(AbstractModule, "_commandList", [])
    monkeypatch.setattr(AbstractModule, "mutedAccounts", [])


@pytest.fixture
def secret(tmp_path):
    """Creates a Docker secret."""
    def create(name, value):
        (tmp_path / "secrets").mkdir(exist_ok=True)
        (tmp_path / "secrets" / name).write_text(value)
    return create


@pytest.fixture
def telegram(monkeypatch):
    """Replaces the connection to Telegram and records (method, parameters, time) of every request."""
    requests = []

    async def do_request(self, url, method, request_data=None, **kwargs):
        name = url.rsplit("/", 1)[-1]
        parameters = dict(request_data.parameters) if request_data else {}
        requests.append((name, parameters, time.monotonic()))
        if name == "getMe":
            result = BOT
        elif name.startswith("send") and name != "sendChatAction" or name == "editMessageText":
            result = {"message_id": len(requests), "date": 0, "chat": {"id": 5, "type": "private"}, "from": BOT}
        else:
            result = True
        return 200, json.dumps({"ok": True, "result": result}).encode()

    monkeypatch.setattr(HTTPXRequest, "do_request", do_request)
    return requests


def command_update(bot, text, user_id=7):
    from telegram import Update
    command = text.split(" ")[0]
    return Update.de_json({"update_id": 1, "message": {
        "message_id": 10, "date": 0, "chat": {"id": 5, "type": "private"},
        "from": {"id": user_id, "is_bot": False, "first_name": "Test"}, "text": text,
        "entities": [{"type": "bot_command", "offset": 0, "length": len(command)}]}}, bot)


def callback_update(bot, data, user_id=7):
    from telegram import Update
    return Update.de_json({"update_id": 2, "callback_query": {
        "id": "1", "chat_instance": "1", "data": data,
        "from": {"id": user_id, "is_bot": False, "first_name": "Test"},
        "message": {"message_id": 11, "date": 1, "chat": {"id": 5, "type": "private"}, "text": "Kaffee?"}}}, bot)


def texts(requests):
    return [str(parameters.get("text", "")) for name, parameters, _ in requests]
