import asyncio
import datetime
import logging
from urllib.parse import urljoin

from playwright.async_api import async_playwright
from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import CallbackContext

from constants.bezirke import BEZIRKE
from modules.abstract_module import AbstractModule
from utils.decorators import register_module, register_command

BROWSER_TIMEOUT_MS = 30_000


class KachelmannRefusedError(Exception):
    """Raised when Kachelmann refuses a request with HTTP 403."""


async def _download_kachelmann_image(page_url: str) -> bytes:
    # Kachelmannwetter blocks non-browser HTTP clients on some IPs and requires the page's session cookie for og:image
    async with async_playwright() as playwright:
        browser = await playwright.firefox.launch(headless=True)
        try:
            page = await browser.new_page()
            page.set_default_timeout(BROWSER_TIMEOUT_MS)
            page_response = await page.goto(page_url, wait_until="domcontentloaded")
            if page_response is None:
                raise RuntimeError(f"No response from {page_url}")
            if page_response.status == 403:
                raise KachelmannRefusedError(f"403 Forbidden for {page_url}")
            if not page_response.ok:
                raise RuntimeError(f"HTTP {page_response.status} for {page_url}")

            meta = page.locator('meta[property="og:image"]').first
            image_url = await meta.get_attribute("content") if await meta.count() else None
            if not image_url:
                raise ValueError(f"No og:image found on {page_url}")

            image_response = await page.goto(urljoin(page.url, image_url), wait_until="load")
            if image_response is None:
                raise RuntimeError(f"No response from {image_url}")
            if image_response.status == 403:
                raise KachelmannRefusedError(f"403 Forbidden for {image_url}")
            if not image_response.ok:
                raise RuntimeError(f"HTTP {image_response.status} for {image_url}")

            content_type = image_response.headers.get("content-type", "")
            if content_type and not content_type.startswith("image/"):
                raise ValueError(f"Expected image from {image_url}, got {content_type}")
            return await image_response.body()
        finally:
            await browser.close()


@register_module()
class KachelmannBot(AbstractModule):
    def __init__(self):
        # Serialize Firefox launches so concurrent weather commands do not exhaust memory
        self._browser_lock = asyncio.Lock()

    def __getClosestTime(self, increment):
        time = datetime.datetime.now(datetime.UTC)
        diff = time.minute % increment
        time = time - datetime.timedelta(minutes=diff)

        timestring = time.strftime("%Y%m%d-%H%Mz")
        return timestring

    async def __send_kachelmann_image(self, update: Update, context: CallbackContext, page_url: str):
        try:
            async with self._browser_lock:
                image = await _download_kachelmann_image(page_url)
        except KachelmannRefusedError as err:
            self.log(text=f"Kachelmann refused the request: {err}", logging_type=logging.WARNING)
            await update.message.reply_text("Kachelmann losst mi grod ned eini 🙄 Probiers späda nuamoi!")
            return
        await context.bot.send_photo(chat_id=update.message.chat_id, photo=image, filename="kachelmann.png")

    def __getRegion(self, region):
        errorMessage = ""
        if not region:
            errorMessage = "Parameter angeben bitte! Mögliche Regionen:\n" + ", ".join(BEZIRKE.keys())
            return (region, errorMessage)
        try:
            region = BEZIRKE[region.upper()]
        except KeyError:
            errorMessage = "De Region kenn i ned 🙄"
            return (region, errorMessage)

        return (region, errorMessage)

    @register_command(command="radar", short_desc="Shows the rain radar of a region. 🌧",
                      long_desc="This command returns an image containing the current "
                                "rain conditions of a given austrian region.\n"
                                "Possible regions are: " + ", ".join(BEZIRKE.keys()),
                      usage=["/radar $region-abbreviation", "/radar FR"])
    async def radar(self, update: Update, context: CallbackContext):

        queryText = self.get_command_parameter("/radar", update)

        region, errorMessage = self.__getRegion(queryText)
        if errorMessage != "":
            await context.bot.send_message(chat_id=update.message.chat_id, reply_to_message_id=update.message.message_id,
                                     text=errorMessage, parse_mode=ParseMode.MARKDOWN)
            return

        # build page url
        baseURL = "https://kachelmannwetter.com/at/regenradar"
        timestring = self.__getClosestTime(5)
        pageURL = (baseURL + "/{}/{}.html").format(region, timestring)

        await self.__send_kachelmann_image(update, context, pageURL)

    @register_command(command="tracking", short_desc="Storm-tracking of a region. ⛈⚡️",
                      long_desc="This command returns an image containing the current "
                                "storm-tracking information of a given austrian region.\n"
                                "Possible regions are: " + ", ".join(BEZIRKE.keys()),
                      usage=["/tracking $region-abbreviation", "/tracking AT"])
    async def tracking(self, update: Update, context: CallbackContext):

        queryText = self.get_command_parameter("/tracking", update)

        region, errorMessage = self.__getRegion(queryText)
        if errorMessage != "":
            # invalid region
            await context.bot.send_message(chat_id=update.message.chat_id, reply_to_message_id=update.message.message_id,
                                     text=errorMessage, parse_mode=ParseMode.MARKDOWN)
            return

        # build page url
        baseURL = "https://kachelmannwetter.com/at/stormtracking"
        timestring = self.__getClosestTime(5)
        pageURL = (baseURL + "/{}/blitze-radarhd/{}.html").format(region, timestring)

        await self.__send_kachelmann_image(update, context, pageURL)

    @register_command(command="wind", short_desc="Shows the wind gusts of a region. 💨🌬",
                      long_desc="This command returns an image containing the current "
                                "wind direction or wind gust information of a given austrian region.\n"
                                "Possible regions are: " + ", ".join(BEZIRKE.keys()),
                      usage=["/wind (böen|mittel) $region", "/wind böen AT", "/wind mittel WZ"])
    async def wind(self, update: Update, context: CallbackContext):

        queryText = self.get_command_parameter("/wind", update)

        # split query into type and region
        syntaxErrorMessage = "I checks ned ganz, bitte schick ma dein command im Muster:\n`/wind (böen|mittel) <Region>`"
        windtype = ""
        region = ""
        try:
            windtype, region = queryText.split(maxsplit=2)
        except (ValueError, AttributeError):
            # send syntax error
            await context.bot.send_message(chat_id=update.message.chat_id, reply_to_message_id=update.message.message_id,
                                     text=syntaxErrorMessage, parse_mode=ParseMode.MARKDOWN)
            return

        # get region
        region, errorMessage = self.__getRegion(region)
        if errorMessage != "":
            if region == "böen" or region == "böe" or region == "mittel":
                # mixed up parameters (/wind at böen), send syntax error
                await context.bot.send_message(chat_id=update.message.chat_id, reply_to_message_id=update.message.message_id,
                                         text=syntaxErrorMessage, parse_mode=ParseMode.MARKDOWN)
            else:
                # else send unknown region error
                await context.bot.send_message(chat_id=update.message.chat_id, reply_to_message_id=update.message.message_id,
                                         text=errorMessage, parse_mode=ParseMode.MARKDOWN)
            return

        # check type
        if windtype is not None and (windtype.lower() == 'böen' or windtype.lower() == 'böe'):
            windtype = "windboeen"
        elif windtype is not None and windtype.lower() == "mittel":
            windtype = "windrichtung-windmittel"
        else:
            # unknown type, send error
            errorMessage = "Mechadsd du Böen oder Mittelwind? Schick ma ans vo de zwa: 🌬️\n`/wind böen <Region>`\n`/wind mittel <Region>`"
            await context.bot.send_message(chat_id=update.message.chat_id, reply_to_message_id=update.message.message_id,
                                     text=errorMessage, parse_mode=ParseMode.MARKDOWN)
            return

        # build page url
        baseURL = "https://kachelmannwetter.com/at/analyse/superhd/"
        timestring = self.__getClosestTime(60)
        pageURL = (baseURL + "{}/{}/{}.html").format(region, windtype, timestring)

        await self.__send_kachelmann_image(update, context, pageURL)
