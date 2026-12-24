"""Commands whose services need an API key, with typical responses of these services."""
import datetime
import io
import json
from types import SimpleNamespace

import av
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

    def request(self, method, url, **kwargs):
        response = requests.Response()
        response.url = url
        content = next((content for part, content in pages.items() if part in url), None)
        response.status_code = 404 if content is None else 200
        if isinstance(content, str):
            content = content.encode()
        response.raw = io.BytesIO(content if isinstance(content, bytes) else json.dumps(content).encode())
        return response

    monkeypatch.setattr(requests.Session, "request", request)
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


def video_file(file_format, seconds=2):
    file = io.BytesIO()
    with av.open(file, "w", format=file_format) as container:
        stream = container.add_stream("mpeg4", rate=10)
        stream.cctx.width, stream.cctx.height, stream.cctx.pix_fmt = 64, 96, "yuv420p"
        for index in range(seconds * 10):
            frame = av.VideoFrame(64, 96, "yuv420p")
            frame.pts = index
            container.mux(stream.encode(frame))
        container.mux(stream.encode())
    return file.getvalue()


@pytest.fixture
async def open_door(app, web, secret, monkeypatch):
    """Opens the door of a day. Returns the uploaded files."""
    secret("heinz_kb_chat_id", "5")
    secret("heinz_calendar_secret1", "cal")
    secret("heinz_calendar_secret_december", "dec")
    send, uploads = HTTPXRequest.do_request, []

    async def do_request(self, url, method, request_data=None, **kwargs):
        if url.endswith("/sendVideo"):
            uploads.extend(upload[1] for upload in request_data.multipart_data.values())
        return await send(self, url, method, request_data, **kwargs)

    async def run(*date):
        await CalendarBot().run_command(5, SimpleNamespace(bot=app.bot), datetime.datetime(*date))
        return uploads

    monkeypatch.setattr(HTTPXRequest, "do_request", do_request)
    return run


def assert_is_video(content, seconds):
    assert content.index(b"moov") < content.index(b"mdat")  # Needed to start before the download is complete
    with av.open(io.BytesIO(content)) as container:
        assert len(list(container.decode(video=0))) == seconds * 10


async def test_door_with_playlist(telegram, web, open_door):
    video = video_file("mpegts")
    middle = len(video) // 188 // 2 * 188  # A part of the playlist starts with a complete packet
    web["dec/day-24"] = '<video src="https://v/24.m3u8"></video>'
    web["v/24.m3u8"] = "#EXTM3U\r\n#EXTINF:1,\r\n24-1.ts\r\n#EXTINF:1,\r\n/parts/24-2.ts\r\n#EXT-X-ENDLIST\r\n"
    web["https://v/24-1.ts"] = video[:middle]
    web["https://v/parts/24-2.ts"] = video[middle:]
    [upload] = await open_door(2026, 12, 24)
    assert_is_video(upload, seconds=2)
    assert (telegram[-1][1]["width"], telegram[-1][1]["height"], telegram[-1][1]["duration"]) == (64, 96, 2)


async def test_door_with_file(web, open_door):
    web["dec/day-24"] = '<video src="https://v/24.mp4"></video>'
    web["v/24.mp4"] = video_file("mp4")
    [upload] = await open_door(2026, 12, 24)
    assert_is_video(upload, seconds=2)


async def test_door_of_other_month(telegram, web, open_door):
    web["cal/months/11-2026"] = '<a class="spot past" day="20261101" href="https://cal/video/one"></a>' \
                                '<a class="spot tomorrow-vip vip" day="20261102" href="https://cal/video/two"></a>'
    web["cal/video/one"] = '<video data-hls-src="https://v/1.mp4"></video>'
    web["cal/"] = "start page"
    web["v/1.mp4"] = video_file("mp4")
    assert len(await open_door(2026, 11, 1)) == 1
    for day in (2, 3):  # Only for paying members, not in the calendar
        assert len(await open_door(2026, 11, day)) == 1
        assert "no link could be found" in texts(telegram)[-1]


@pytest.mark.parametrize("content", [
    b"x" * (FileSizeLimit.FILESIZE_UPLOAD + 1),
    b"<html>no video</html>",
    b"#EXTM3U\nmissing.ts\n",
    b"#EXTM3U\n",
    None,
])
async def test_door_sends_link_if_download_fails(telegram, web, open_door, content):
    web["dec/day-24"] = '<video src="https://v/24.m3u8"></video>'
    if content is not None:
        web["v/24.m3u8"] = content
    assert not await open_door(2026, 12, 24)
    assert "https://v/24.m3u8" in texts(telegram)[-1]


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
    ('<video src="blob:https://dec/1"></video>', "no link could be found"),
    ('<p>no video</p>', "no link could be found"),
])
async def test_december_video_link(telegram, web, open_door, tag, expected):
    web["dec/day-24"] = tag
    await open_door(2026, 12, 24)  # The video does not exist, so the bot sends the link
    assert expected in texts(telegram)[-1]
