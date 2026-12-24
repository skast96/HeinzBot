import asyncio
import io
import os
import time

import pytest
import requests
from telegram.request import HTTPXRequest

import heinz_bot
from modules.abstract_module import AbstractModule
from tests.conftest import callback_update, command_update, texts
from utils import http, state

COMMANDS = {"allow", "ask", "bop", "cat", "coffee", "comic", "db", "ddg", "funny", "gif", "google", "help", "image",
            "log", "meals", "moizeit", "mute", "news", "open", "quote", "radar", "reddit", "remindme", "reverse",
            "say", "sprit", "start", "stonks", "stop", "tracking", "traffic", "trans", "va", "voicegame", "whatis",
            "who", "wind", "ya", "yt"}


@pytest.fixture
async def app(telegram):
    application = heinz_bot.build_application("1:test")
    await application.initialize()
    yield application
    await application.shutdown()


def test_every_module_loads_and_registers_its_commands(app):
    active = {name[:-3] for name in os.listdir("modules") if name.endswith(".py")} - {"abstract_module"}
    assert heinz_bot.loaded_modules == active
    assert {entry["command"] for entry in AbstractModule._commandList} == COMMANDS


async def test_broken_module_does_not_stop_the_others(telegram, monkeypatch):
    real_import = heinz_bot.import_module

    def import_module(name):
        if name == "modules.cat_bot":
            raise ImportError("broken")
        return real_import(name)

    monkeypatch.setattr(heinz_bot, "import_module", import_module)
    heinz_bot.build_application("1:test")
    assert {entry["command"] for entry in AbstractModule._commandList} == COMMANDS - {"cat"}


async def test_slow_command_does_not_delay_another_one(app, telegram, monkeypatch):
    def slow_request(*args, **kwargs):
        time.sleep(1)  # blocks its thread, like a slow web service
        raise OSError("service is down")

    monkeypatch.setattr(http.requests, "request", slow_request)
    await app.start()
    begin = time.monotonic()
    await app.update_queue.put(command_update(app.bot, "/bop"))
    await app.update_queue.put(command_update(app.bot, "/ask really?"))
    await asyncio.sleep(1.5)
    await app.stop()
    replies = [when - begin for name, _, when in telegram if name == "sendMessage"]
    assert len(replies) == 2
    assert replies[0] < 0.5
    assert replies[1] >= 1


async def test_failing_service_is_reported_to_the_user(app, telegram, monkeypatch):
    def fail(*args, **kwargs):
        raise OSError("down")

    monkeypatch.setattr(http.requests, "request", fail)
    await app.process_update(command_update(app.bot, "/bop"))
    assert "Irgendwos is passiert" in texts(telegram)[-1]


async def test_unknown_command_and_muted_user(app, telegram):
    await app.process_update(command_update(app.bot, "/doesnotexist"))
    assert "Ich nix verstehen" in texts(telegram)[-1]
    AbstractModule.mutedAccounts.append("Test")
    count = len(telegram)
    monkey_user = command_update(app.bot, "/ask really?")
    with monkey_user.message.from_user._unfrozen():
        monkey_user.message.from_user.last_name = "Test"
    await app.process_update(monkey_user)
    assert texts(telegram)[count:] == ["..hot wer wos gsogt?"]


async def test_help_lists_commands(app, telegram):
    await app.process_update(command_update(app.bot, "/help"))
    assert "/remindme" in texts(telegram)[-1]
    await app.process_update(command_update(app.bot, "/help cat"))
    assert "/cat $text" in texts(telegram)[-1]


async def test_start_and_stop_subscriptions(app, telegram):
    await app.process_update(command_update(app.bot, "/start daily_comic"))
    await app.process_update(command_update(app.bot, "/start daily_comic"))
    assert state.read_state("connected-chats.json")["daily_comic"] == [5]
    await app.process_update(command_update(app.bot, "/stop daily_comic"))
    assert state.read_state("connected-chats.json")["daily_comic"] == []


async def test_log_is_for_members_only(app, telegram):
    await app.process_update(command_update(app.bot, "/log today"))
    assert "Rechte" in texts(telegram)[-1]
    assert not [name for name, _, _ in telegram if name == "sendDocument"]


async def test_only_the_inviter_picks_the_coffee_location(app, telegram):
    await app.process_update(callback_update(app.bot, "coffee:FH:7", user_id=8))
    assert "hab i mid dia gredt" in texts(telegram)[-1]
    await app.process_update(callback_update(app.bot, "coffee:FH:7", user_id=7))
    assert telegram[-1][0] == "editMessageText"
    assert texts(telegram)[-1].startswith("Kaffee?")


@pytest.mark.parametrize("command, url", [("/google", "?q=a+b"), ("/ya", "?q=a+b&s=y&t=w"), ("/ddg", "?q=a+b&s=d&t=w")])
async def test_let_me_google_that(app, telegram, command, url):
    await app.process_update(command_update(app.bot, f"{command} a b"))
    assert texts(telegram)[-1].endswith(url)


@pytest.mark.parametrize("command, page_part", [
    ("/radar FR", "/at/regenradar/freistadt/"),
    ("/tracking AT", "/at/stormtracking/oesterreich/blitze-radarhd/"),
    ("/wind böen AT", "/at/analyse/superhd/oesterreich/windboeen/"),
    ("/wind mittel WZ", "/at/analyse/superhd/weiz/windrichtung-windmittel/"),
])
async def test_kachelmann_uploads_photo_using_session_cookie(app, telegram, monkeypatch, command, page_part):
    image_url = "https://img3.kachelmannwetter.com/images/data/cache/map.png"
    image_bytes = b"\x89PNG\r\n\x1a\nfake-map"
    uploads = []
    send = HTTPXRequest.do_request

    async def do_request(self, url, method, request_data=None, **kwargs):
        if url.endswith("/sendPhoto") and request_data and request_data.multipart_data:
            uploads.extend(upload[1] for upload in request_data.multipart_data.values())
        return await send(self, url, method, request_data, **kwargs)

    def fake_request(self, method, url, **kwargs):
        response = requests.Response()
        response.url = url
        if page_part in url:
            self.cookies.set("_live_de_csrf_image", "tok", domain=".kachelmannwetter.com")
            response.status_code = 200
            response.headers["Content-Type"] = "text/html"
            response.raw = io.BytesIO(f'<meta property="og:image" content="{image_url}">'.encode())
        elif url == image_url and self.cookies.get("_live_de_csrf_image") == "tok":
            response.status_code = 200
            response.headers["Content-Type"] = "image/png"
            response.raw = io.BytesIO(image_bytes)
        else:
            response.status_code = 403
            response.raw = io.BytesIO(b"forbidden")
        return response

    monkeypatch.setattr(HTTPXRequest, "do_request", do_request)
    monkeypatch.setattr(requests.Session, "request", fake_request)

    await app.process_update(command_update(app.bot, command))
    assert telegram[-1][0] == "sendPhoto"
    assert uploads == [image_bytes]


@pytest.mark.parametrize("block_image_only", [False, True])
async def test_kachelmann_refusal_replies_cleanly(app, telegram, monkeypatch, block_image_only):
    image_url = "https://img3.kachelmannwetter.com/images/data/cache/map.png"

    def fake_request(self, method, url, **kwargs):
        response = requests.Response()
        response.url = url
        if block_image_only and "/at/regenradar/" in url:
            response.status_code = 200
            response.raw = io.BytesIO(f'<meta property="og:image" content="{image_url}">'.encode())
        else:
            response.status_code = 403
            response.raw = io.BytesIO(b"forbidden")
        return response

    monkeypatch.setattr(requests.Session, "request", fake_request)

    await app.process_update(command_update(app.bot, "/radar FR"))
    assert "Kachelmann losst mi grod ned eini" in texts(telegram)[-1]
    assert not [name for name, _, _ in telegram if name == "sendPhoto"]
