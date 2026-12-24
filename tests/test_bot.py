import asyncio
import os
import time
from types import SimpleNamespace

import pytest
from telegram.request import HTTPXRequest

import heinz_bot
from modules import kachelmann_bot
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


def fake_playwright_for_kachelmann(page_part, image_url, image_bytes, *, page_status=200, image_status=200):
    state = {"closed": False, "visited": []}

    class FakeResponse:
        def __init__(self, status, headers, body):
            self.status = status
            self.ok = 200 <= status < 300
            self.headers = headers
            self._body = body

        async def body(self):
            return self._body

    class FakeLocator:
        def __init__(self, value):
            self._value = value
            self.first = self

        async def count(self):
            return 1 if self._value is not None else 0

        async def get_attribute(self, name):
            return self._value if name == "content" else None

    class FakePage:
        def __init__(self):
            self.url = ""
            self._has_cookie = False
            self._og_image = None

        def set_default_timeout(self, timeout):
            pass

        async def goto(self, url, **kwargs):
            state["visited"].append(url)
            self.url = url
            if page_part in url:
                self._has_cookie = page_status == 200
                self._og_image = image_url if page_status == 200 else None
                return FakeResponse(page_status, {"content-type": "text/html"}, b"")
            if url == image_url and self._has_cookie:
                return FakeResponse(image_status, {"content-type": "image/png"}, image_bytes)
            return FakeResponse(403, {"content-type": "text/html"}, b"forbidden")

        def locator(self, selector):
            assert selector == 'meta[property="og:image"]'
            return FakeLocator(self._og_image)

    class FakeBrowser:
        async def new_page(self):
            return FakePage()

        async def close(self):
            state["closed"] = True

    class FakeContextManager:
        async def __aenter__(self):
            async def launch(headless=True):
                assert headless is True
                return FakeBrowser()

            return SimpleNamespace(firefox=SimpleNamespace(launch=launch))

        async def __aexit__(self, *exc):
            return False

    return lambda: FakeContextManager(), state


@pytest.mark.parametrize("command, page_part", [
    ("/radar FR", "/at/regenradar/freistadt/"),
    ("/tracking AT", "/at/stormtracking/oesterreich/blitze-radarhd/"),
    ("/wind böen AT", "/at/analyse/superhd/oesterreich/windboeen/"),
    ("/wind mittel WZ", "/at/analyse/superhd/weiz/windrichtung-windmittel/"),
])
async def test_kachelmann_uploads_photo_via_firefox(app, telegram, monkeypatch, command, page_part):
    image_url = "https://img3.kachelmannwetter.com/images/data/cache/map.png"
    image_bytes = b"\x89PNG\r\n\x1a\nfake-map"
    uploads = []
    send = HTTPXRequest.do_request

    async def do_request(self, url, method, request_data=None, **kwargs):
        if url.endswith("/sendPhoto") and request_data and request_data.multipart_data:
            uploads.extend(upload[1] for upload in request_data.multipart_data.values())
        return await send(self, url, method, request_data, **kwargs)

    fake_pw, pw_state = fake_playwright_for_kachelmann(page_part, image_url, image_bytes)
    monkeypatch.setattr(HTTPXRequest, "do_request", do_request)
    monkeypatch.setattr(kachelmann_bot, "async_playwright", fake_pw, raising=False)

    await app.process_update(command_update(app.bot, command))
    assert telegram[-1][0] == "sendPhoto"
    assert uploads == [image_bytes]
    assert pw_state["closed"] is True


@pytest.mark.parametrize("page_status, image_status", [(403, 200), (200, 403)])
async def test_kachelmann_refusal_replies_cleanly(app, telegram, monkeypatch, page_status, image_status):
    image_url = "https://img3.kachelmannwetter.com/images/data/cache/map.png"
    fake_pw, pw_state = fake_playwright_for_kachelmann(
        "/at/regenradar/", image_url, b"forbidden", page_status=page_status, image_status=image_status,
    )
    monkeypatch.setattr(kachelmann_bot, "async_playwright", fake_pw, raising=False)

    await app.process_update(command_update(app.bot, "/radar FR"))
    assert "Kachelmann losst mi grod ned eini" in texts(telegram)[-1]
    assert not [name for name, _, _ in telegram if name == "sendPhoto"]
    assert pw_state["closed"] is True
