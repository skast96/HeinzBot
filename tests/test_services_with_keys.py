"""Commands whose services need an API key, with typical responses of these services."""
import datetime
import io
import json
from types import SimpleNamespace

import pytest
import requests
from telegram.constants import FileSizeLimit
from telegram.request import HTTPXRequest

import heinz_bot
from modules import reddit_bot, youtube_bot
from modules.abstract_module import AbstractModule
from modules.calendar_bot import CalendarBot
from modules.calendar_read_bot import CalendarReadBot
from tests.conftest import command_update, texts
from utils import http


@pytest.fixture
async def app(telegram, monkeypatch):
    async def save_media(self, **kwargs):
        saved.append(kwargs)

    saved = []
    monkeypatch.setattr(AbstractModule, "save_media", save_media)
    application = heinz_bot.build_application("1:test")
    application.bot_data["saved"] = saved
    await application.initialize()
    yield application
    await application.shutdown()


@pytest.fixture
def web(monkeypatch):
    """Maps a part of the URL to the content of the response."""
    pages = {}

    def request(method, url, **kwargs):
        response = requests.Response()
        response.status_code = 200
        content = next(content for part, content in pages.items() if part in url)
        response._content = content.encode() if isinstance(content, str) else json.dumps(content).encode()
        return response

    monkeypatch.setattr(http.requests, "request", request)
    return pages


async def test_mittag(app, telegram, web):
    web["oauth/token"] = {"access_token": "x"}
    web["api/2/menus"] = {"menus": [{"menu": "Schnitzel", "restaurant": {
        "id": "campina", "name": "Campina", "prices": [{"description": "Menü", "price": 9.5}]}}]}
    await app.process_update(command_update(app.bot, "/moizeit"))
    assert "Schnitzel" in texts(telegram)[-1] and "9.50€" in texts(telegram)[-1]


async def test_meals(app, telegram, web):
    web["spoonacular"] = {"recipes": [{"title": "Mac * Cheese", "sourceUrl": "https://example.com/a_b"}]}
    await app.process_update(command_update(app.bot, "/meals"))
    assert "*Mac \\* Cheese*" in texts(telegram)[-1]


async def test_urban_dictionary(app, telegram, web):
    web["urban-dictionary"] = {"list": [{"definition": "a [snake_case] thing", "word": "python", "example": "x"}]}
    await app.process_update(command_update(app.bot, "/whatis python 1"))
    assert "a snake\\_case thing" in texts(telegram)[-1]
    await app.process_update(command_update(app.bot, "/whatis python 2"))
    assert "Leider nix gfunden" in texts(telegram)[-1]


async def test_youtube(app, telegram, monkeypatch):
    monkeypatch.setattr(youtube_bot, "_youtube_search", lambda query: f"https://youtube/{query}")
    await app.process_update(command_update(app.bot, "/yt cats"))
    assert texts(telegram)[-1] == "https://youtube/cats"


def submission(**kwargs):
    return SimpleNamespace(**{"title": "Title", "url": "https://i.redd.it/a.jpg", "is_video": False, "media": None,
                              "subreddit_name_prefixed": "r/memes", "thumbnail": "https://i.redd.it/t.jpg",
                              "subreddit": SimpleNamespace(display_name="memes"), "post_hint": "image"} | kwargs)


@pytest.fixture
def subreddit(monkeypatch):
    submissions = []

    class Subreddit:
        def __str__(self):
            return "memes"

        def hot(self, limit):
            return submissions

    client = SimpleNamespace(subreddits=SimpleNamespace(search_by_name=lambda name: iter([Subreddit()])))
    monkeypatch.setattr(reddit_bot.praw, "Reddit", lambda **kwargs: client)
    return submissions


async def test_reddit_image_and_video(app, telegram, subreddit):
    subreddit.append(submission())
    await app.process_update(command_update(app.bot, "/reddit memes 0"))
    assert telegram[-1][0] == "sendPhoto"
    video = "https://v.redd.it/x/DASH_1080.mp4"
    subreddit[:] = [submission(is_video=True, post_hint="", media={"reddit_video": {"fallback_url": video}})]
    await app.process_update(command_update(app.bot, "/reddit memes"))
    assert telegram[-1][0] == "sendVideo" and "DASH_360" in telegram[-1][1]["video"]
    assert [entry["type"] for entry in app.bot_data["saved"]] == ["image", "video"]
    await app.process_update(command_update(app.bot, "/reddit other"))
    assert "nix gfunden" in texts(telegram)[-1]


async def test_reddit_inline_search(app, telegram, subreddit):
    from telegram import Update
    subreddit.append(submission())
    await app.process_update(Update.de_json({"update_id": 3, "inline_query": {
        "id": "1", "query": "memes", "offset": "", "from": {"id": 7, "is_bot": False, "first_name": "T"}}}, app.bot))
    assert telegram[-1][0] == "answerInlineQuery"
    assert "https://i.redd.it/a.jpg" in str(telegram[-1][1])


async def test_door_calendar(app, telegram, web, secret):
    secret("heinz_kb_chat_id", "5")
    secret("heinz_calendar_secret1", "cal")
    secret("heinz_calendar_secret_december", "dec")
    web["dec/day-24"] = '<video lazy-src="https://v/24.mp4"></video>'
    web["cal/tz.php"] = '<script>var datas = {"20261101": {"video": "//v/1.mp4", "name": "Eins"}};</script>'
    context = SimpleNamespace(bot=app.bot)
    await CalendarBot().run_command(5, context, datetime.datetime(2026, 12, 24))
    assert telegram[-1][1]["video"] == "https://v/24.mp4"
    await CalendarBot().run_command(5, context, datetime.datetime(2026, 11, 1))
    assert telegram[-1][1]["video"] == "https://v/1.mp4"


async def test_daily_appointment(app, telegram, web, secret):
    secret("heinz_ics-file-link", "https://uni/ics")
    today = datetime.date.today().strftime("%Y%m%d")
    event = "BEGIN:VEVENT\r\nUID:{0}\r\nDTSTAMP:{1}T000000\r\nDTSTART:{1}T{2}\r\nDTEND:{1}T{3}\r\nSUMMARY:{4}\r\n" \
            "LOCATION:HS1\r\nCATEGORIES:Lehrveranstaltung\r\nEND:VEVENT\r\n"
    web["uni/ics"] = "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:x\r\n" \
                     + event.format("b", today, "100000", "110000", "Mathe") \
                     + event.format("a", today, "080500", "090000", "Physik") + "END:VCALENDAR\r\n"
    await CalendarReadBot().daily_appointment(SimpleNamespace(bot=app.bot, job_queue=app.job_queue), 5)
    assert 'Heit is "Physik" um 8:05Uhr im "HS1"' in texts(telegram)[-1]
    assert [job.chat_id for job in app.job_queue.jobs() if job.name == "_send_day_ended_sticker"] == [5]


@pytest.mark.parametrize("tag, expected", [
    ('<video lazy-src="https://v/24.mp4"></video>', "https://v/24.mp4"),
    ('<video data-src="https://v/24.mp4" src=""></video>', "https://v/24.mp4"),
    ('<video src="/media/24.mp4"></video>', "https://dec/media/24.mp4"),
    ('<video poster="x.jpg"><source src="//v/24.mp4" type="video/mp4"></video>', "https://v/24.mp4"),
    ('<video src="blob:https://dec/1"></video>', None),
    ('<p>no video</p>', None),
])
async def test_december_video_link(app, telegram, web, secret, tag, expected):
    secret("heinz_kb_chat_id", "5")
    secret("heinz_calendar_secret_december", "dec")
    web["dec/day-24"] = tag
    await CalendarBot().run_command(5, SimpleNamespace(bot=app.bot), datetime.datetime(2026, 12, 24))
    if expected:
        assert telegram[-1][1]["video"] == expected
    else:
        assert "no link could be found" in texts(telegram)[-1]


@pytest.mark.parametrize("content_type, size, uploaded", [
    ("video/mp4", 100, True),
    ("application/octet-stream", 100, True),
    ("video/mp4", FileSizeLimit.FILESIZE_UPLOAD + 1, False),
    ("text/html", 100, False),
    (None, 0, False),  # The download fails
])
async def test_calendar_video_telegram_cannot_load(app, telegram, web, secret, monkeypatch, content_type, size, uploaded):
    secret("heinz_kb_chat_id", "5")
    secret("heinz_calendar_secret_december", "dec")
    web["dec/day-24"] = '<video src="https://v/24.mp4"></video>'
    get_page, send, uploads = http.requests.request, HTTPXRequest.do_request, []

    def request(method, url, **kwargs):
        if url != "https://v/24.mp4":
            return get_page(method, url, **kwargs)
        response = requests.Response()
        response.status_code = 200 if content_type else 403
        response.headers["Content-Type"] = content_type or "text/html"
        response.raw = io.BytesIO(b"x" * size)
        return response

    async def do_request(self, url, method, request_data=None, **kwargs):
        if url.endswith("/sendVideo"):
            if not request_data.multipart_data:
                return 400, b'{"ok": false, "error_code": 400, "description": "Failed to get http url content"}'
            uploads.extend(request_data.multipart_data.values())
        return await send(self, url, method, request_data, **kwargs)

    monkeypatch.setattr(http.requests, "request", request)
    monkeypatch.setattr(HTTPXRequest, "do_request", do_request)
    await CalendarBot().run_command(5, SimpleNamespace(bot=app.bot), datetime.datetime(2026, 12, 24))
    if uploaded:
        assert [len(upload[1]) for upload in uploads] == [size]
    else:
        assert not uploads
        assert "https://v/24.mp4" in texts(telegram)[-1]
