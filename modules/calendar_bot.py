import asyncio
import datetime
import io
import logging
import tempfile
from urllib.parse import urljoin

import av
import bs4
import dateparser
import requests
from telegram import Update
from telegram.constants import FileSizeLimit
from telegram.ext import CallbackContext

from modules.abstract_module import AbstractModule
from utils.api_key_reader import read_key
from utils.http import TIMEOUT_SECONDS, fetch
from utils.decorators import register_module, register_command, log_errors, run_daily

UPLOAD_READ_TIMEOUT_SECONDS = 120  # Telegram processes an uploaded video before it answers


@register_module()
class CalendarBot(AbstractModule):
    @register_command(command="open",
                      short_desc="Opens the current door of the calendar",
                      long_desc="Opens the current door of the calendar, "
                                "but only works in the chat-group of the maintainers.",
                      usage=["/open [other] [$date]", ["/open", "/open other",
                                                       "/open 01.12.2021", "/open other 01.12.2021"]])
    @log_errors()
    async def open_calendar_command(self, update: Update, context: CallbackContext):
        chat_id = update.message.chat_id
        query = self.get_command_parameter("/open", update)
        if query is None:
            await self.run_command(chat_id, context)
            return

        choose_other_api = False
        if "other" in query:
            query = query.replace("other", "")
            choose_other_api = True

        date_to_retrieve = dateparser.parse(query, locales=["de-AT", "en-AT"],
                                            settings={'TIMEZONE': 'Europe/Vienna',
                                                      'PREFER_DAY_OF_MONTH': 'first',
                                                      'PREFER_DATES_FROM': 'future'})
        await self.run_command(chat_id, context, date_to_retrieve, choose_other_api)

    @run_daily(name="daily_calendar_morning", time=datetime.time(hour=9 - 1, minute=0, second=0))
    async def send_daily_calendar_morning(self, context: CallbackContext, chat_id: str):
        # No daily message when not in the kb-chat
        kb_chat_id = read_key("kb_chat_id")
        if str(chat_id) != kb_chat_id:
            return
        await self.run_command(chat_id, context)

    @run_daily(name="daily_calendar_afternoon", time=datetime.time(hour=14 - 1, minute=30, second=0))
    async def send_daily_calendar_afternoon(self, context: CallbackContext, chat_id: str):
        # No daily message when not in the kb-chat
        kb_chat_id = read_key("kb_chat_id")
        if str(chat_id) != kb_chat_id:
            return
        await self.run_command(chat_id, context, other=True)

    async def run_command(self, chat_id: str, context, date_to_retrieve=None, other=False):
        # only allow this command in the kb-chat
        kb_chat_id = read_key("kb_chat_id")
        if str(chat_id) != kb_chat_id:
            await context.bot.send_message(chat_id=chat_id,
                                     text="Sorry, this command is only working in the maintainers chat.")
            return
        if other:
            calendar_secret = read_key("calendar_secret2")
        else:
            calendar_secret = read_key("calendar_secret1")
        if date_to_retrieve is None:
            date_to_retrieve = datetime.datetime.now()

        if date_to_retrieve.month == 12:
            calendar_secret_december = read_key("calendar_secret_december")
            caption, video_url = await _get_december_video_info(calendar_secret_december, date_to_retrieve)
        else:
            caption, video_url = await _get_regular_video_info(calendar_secret, date_to_retrieve)

        if video_url is None or video_url == "":
            await context.bot.send_message(chat_id=chat_id, text="Unfortunately, no link could be found.")
            return

        try:
            # Telegram cannot load the playlists that the sites use, so the bot has to upload the video itself
            video, details = await asyncio.to_thread(_convert_to_mp4, await _download_video(video_url))
        except (requests.RequestException, av.FFmpegError, ValueError) as err:
            self.log(text=f"Could not download the video: {err}", logging_type=logging.WARNING)
            await context.bot.send_message(chat_id=chat_id, text=f"{caption}\n{video_url}")
            return
        self.log(text=f"Downloaded the video ({len(video) / 1e6:.1f} MB), uploading it to Telegram")
        await context.bot.send_video(chat_id=chat_id, video=video, filename="video.mp4", caption=caption,
                                     supports_streaming=True, read_timeout=UPLOAD_READ_TIMEOUT_SECONDS, **details)


async def _download_video(video_url: str) -> bytes:
    """Loads a video file, or all parts of a playlist (HLS)."""
    content = await _download(video_url, FileSizeLimit.FILESIZE_UPLOAD)
    if not content.startswith(b"#EXTM3U"):
        return content
    video = bytearray()
    for line in content.decode().splitlines():
        if line.strip() and not line.startswith("#"):
            video += await _download(urljoin(video_url, line.strip()), FileSizeLimit.FILESIZE_UPLOAD - len(video))
    return bytes(video)


async def _download(url: str, maximum_size: int) -> bytes:
    response = await fetch(url, stream=True)
    return await asyncio.to_thread(_read_content, response, maximum_size)


def _read_content(response: requests.Response, maximum_size: int) -> bytes:
    with response:
        content = bytearray()
        for chunk in response.iter_content(chunk_size=1024 * 1024):
            content += chunk
            if len(content) > maximum_size:
                raise ValueError("it is too big for Telegram")
        return bytes(content)


def _convert_to_mp4(content: bytes) -> tuple[bytes, dict]:
    """Only changes the container, the video itself stays the same. Also returns the size and duration for Telegram."""
    # faststart has to read the file again, this does not work in memory
    with tempfile.NamedTemporaryFile(suffix=".mp4") as file:
        with av.open(io.BytesIO(content)) as source, \
                av.open(file.name, "w", options={"movflags": "faststart"}) as target:
            if not source.streams.video:
                raise ValueError("it contains no video")
            video = source.streams.video[0]
            details = {"width": video.codec_context.width, "height": video.codec_context.height,
                       "duration": round((source.duration or 0) / av.time_base) or None}
            streams = {stream: target.add_stream_from_template(stream)
                       for stream in (video, *source.streams.audio[:1])}
            for packet in source.demux(*streams):
                if packet.dts is not None:  # The last packet of a stream is empty
                    packet.stream = streams[packet.stream]
                    target.mux(packet)
        return file.read(), details


async def _get_regular_video_info(calendar_secret, date_to_retrieve) -> (str, str):
    return "Des hob i heit im Kalender", await asyncio.to_thread(_find_regular_video, calendar_secret, date_to_retrieve)


def _find_regular_video(calendar_secret: str, date: datetime.datetime) -> str | None:
    with requests.Session() as session:
        def load(url):
            response = session.get(url, timeout=TIMEOUT_SECONDS)
            response.raise_for_status()
            return bs4.BeautifulSoup(response.content, 'html.parser')

        # The month pages only work with the cookies from the start page
        load(f"https://{calendar_secret}/")
        month = load(f"https://{calendar_secret}/months/{date:%m-%Y}")
        # Doors in the future are only for paying members
        door = month.select_one(f'a[day="{date:%Y%m%d}"]:not(.vip)')
        if door is None:
            return None
        door_url = urljoin(f"https://{calendar_secret}/", door["href"])
        return _find_video_url(load(door_url), door_url)


async def _get_december_video_info(calendar_secret: str, date_to_retrieve: datetime) -> (str, str):
    url = f"https://{calendar_secret}/day-{date_to_retrieve.day}"
    response = await fetch(url)
    bs_content = bs4.BeautifulSoup(response.content, 'html.parser')
    video_url = _find_video_url(bs_content, url)
    caption = "Heite im Kalender 🎅"
    return caption, video_url


def _find_video_url(page, page_url: str) -> str | None:
    # The site changed the attribute before, and the link can also be in a source tag inside the video tag
    for tag in page.select("video, video source"):
        for attribute in ("data-hls-src", "lazy-src", "data-src", "src"):
            if tag.get(attribute):
                video_url = urljoin(page_url, tag[attribute])
                if video_url.startswith("http"):
                    return video_url
    return None
