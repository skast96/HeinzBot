import datetime
import random
from datetime import date, timedelta

from telegram import Update
from telegram.constants import ChatAction
from telegram.ext import CallbackContext

from modules.abstract_module import AbstractModule
from utils.decorators import register_module, register_command, run_daily, send_action
from utils.http import fetch


@register_module()
class ComicBot(AbstractModule):
    @register_command(command="comic", short_desc="Sends a random XKCD comic picture.",
                      long_desc="Sends a random picture from [XKCD](https://xkcd.com) into the group.", usage=["/comic"])
    @send_action(action=ChatAction.UPLOAD_PHOTO)
    async def receive_comic(self, update: Update, context: CallbackContext):
        chat_id = update.message.chat_id
        current_comic_data = await receive_current_comic_data()
        max_number = current_comic_data["num"]

        rand_index = random.randint(1, max_number)

        url = "https://xkcd.com/" + str(rand_index) + "/info.0.json"
        rnd_comic = (await fetch(url)).json()
        await context.bot.send_photo(chat_id=chat_id, photo=rnd_comic["img"], caption=rnd_comic["title"])

    @run_daily(name="daily_comic", time=datetime.time(hour=14 - 1, minute=29, second=10))
    async def send_comic_if_new(self, context: CallbackContext, chat_id: str):
        comic_data = await receive_current_comic_data()
        comic_release_date = datetime.date(int(comic_data["year"]), int(comic_data["month"]), int(comic_data["day"]))
        yesterday = date.today() - timedelta(days=1)
        if yesterday == comic_release_date:
            await context.bot.send_photo(chat_id=chat_id, photo=comic_data["img"],
                                   caption=("Neuer Comic: " + comic_data["title"]))


async def receive_current_comic_data():
    url = "https://xkcd.com/info.0.json"
    return (await fetch(url)).json()
