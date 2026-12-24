import asyncio
import logging

import requests
from ddgs import DDGS
from ddgs.exceptions import DDGSException
from telegram import Update
from telegram.constants import ChatAction
from telegram.error import TelegramError
from telegram.ext import CallbackContext

from modules.abstract_module import AbstractModule
from utils.decorators import register_module, register_command, send_action, log_errors
from utils.http import TIMEOUT_SECONDS, fetch

MAX_QUERY_ATTEMPTS = 10
URL_CHECK_TIMEOUT_SECONDS = 5
# sadly svgs are not supported by telegram :(
IMAGE_TYPES = ("image/png", "image/jpeg", "image/jpg", "image/gif", "image/webp")


@register_module()
class GoogleBot(AbstractModule):
    @register_command(command="image", short_desc="Suacht noch an foto und schickts 👌🏼", long_desc="",
                      usage=["/image $term"])
    @send_action(action=ChatAction.UPLOAD_PHOTO)
    @log_errors()
    async def get_image(self, update: Update, context: CallbackContext):
        await self._search_and_send(update, "/image", _search_images, IMAGE_TYPES, context.bot.send_photo, "photo")

    @register_command(command="gif", short_desc="Suacht noch an gif und schickts 👌🏼", long_desc="",
                      usage=["/gif $term"])
    @send_action(action=ChatAction.UPLOAD_VIDEO)
    @log_errors()
    async def get_gif(self, update: Update, context: CallbackContext):
        await self._search_and_send(update, "/gif", _search_gifs, ("image/gif",), context.bot.send_animation,
                                    "animation")

    async def _search_and_send(self, update: Update, command: str, search, allowed_types, send, media_type: str):
        query = self.get_command_parameter(command, update)
        if not query:
            await update.message.reply_text("Parameter angeben bitte...")
            return

        urls = (await asyncio.to_thread(search, query))[:MAX_QUERY_ATTEMPTS]
        if not urls:
            await update.message.reply_text("Leider nix gfunden ☹")
            return

        for url in urls:
            if not await self._is_valid_image(url, allowed_types):
                continue
            try:
                message = await send(chat_id=update.message.chat_id, **{media_type: url})
            except TelegramError as err:
                # some search results return huge images which aren't minimized. Telegram can't handle huge images
                # unless they are sent as file.
                self.log(text=f"Telegram can't handle {url}: {err}", logging_type=logging.WARNING)
                continue
            await self.save_media(update=update, message=message, command=command, query=query, type=media_type)
            return

        await update.message.reply_text(f"Jetzt duad sis, i hob {len(urls)} Ergebnisse probiert, olle gengan nimma ☹ "
                                        f"Probier bitte an aundan Suchbegriff!")

    async def _is_valid_image(self, url: str, allowed_types) -> bool:
        try:
            response = await fetch(url, method="HEAD", timeout=URL_CHECK_TIMEOUT_SECONDS)
        except requests.RequestException as err:
            self.log(text=f"Image is not available: {err}", logging_type=logging.INFO)
            return False
        return response.headers.get("content-type", "").split(";")[0] in allowed_types


def _search_images(query: str) -> [str]:
    try:
        results = DDGS(timeout=TIMEOUT_SECONDS).images(query, max_results=50)
    except DDGSException as err:
        # the library has no separate exception for an empty result
        if "No results" in str(err):
            return []
        raise
    return [result["image"] for result in results]


def _search_gifs(query: str) -> [str]:
    # The search engines ignore the filter for animated images
    return [url for url in _search_images(f"{query} gif") if url.lower().split("?")[0].endswith(".gif")]
