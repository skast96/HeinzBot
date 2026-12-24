import asyncio
import datetime

from ics import Calendar

from telegram.ext import CallbackContext

from utils.api_key_reader import read_key
from utils.http import fetch

from modules.abstract_module import AbstractModule
from utils.decorators import register_module, run_daily
from utils.random_text import get_random_string_of_messages_file

DAY_ENDED_STICKER = "CAADBAADfQADgU2cAAGz-YOa3nevdgI"


@register_module()
class CalendarReadBot(AbstractModule):
    @run_daily(name="daily_appointment", time=datetime.time(hour=8 - 1, minute=30, second=0))
    async def daily_appointment(self, context: CallbackContext, chat_id: str):
        appointment = await _send_first_appointment_of_day()

        if appointment:
            await context.bot.send_message(chat_id=chat_id, text=appointment)
            await _setup_day_ended(context.job_queue, chat_id)
        else:
            # send day is ended, if its a week day without appointment
            d = datetime.datetime.now()
            if d.isoweekday() in range(1, 6):
                await context.bot.send_message(chat_id=chat_id,
                                 text=get_random_string_of_messages_file(
                                     "constants/messages/lecture_free_day_messages.json"))
                await context.bot.send_sticker(chat_id, DAY_ENDED_STICKER)


async def _send_first_appointment_of_day():
    sorted_events = await _get_current_day_events()
    if sorted_events:
        text = "Guatn Moang!\n"
        text += "Heit is \"" + sorted_events[0].name
        text += "\" um " + str(sorted_events[0].begin.datetime.hour) + ":" + f"{sorted_events[0].begin.datetime.minute:02d}" \
                + "Uhr im \"" + (sorted_events[0].location or "?") + "\"!\nBG HB"
        return text


async def _setup_day_ended(job_queue, chat_id):
    sorted_events = await _get_current_day_events()
    if not sorted_events:
        return
    time = sorted_events[-1].end.datetime + datetime.timedelta(seconds=2)
    job_queue.run_once(_send_day_ended_sticker, time, chat_id=chat_id)


async def _send_day_ended_sticker(context: CallbackContext):
    await context.bot.send_sticker(context.job.chat_id, DAY_ENDED_STICKER)


async def _get_current_day_events():
    response = await fetch(read_key("ics-file-link"))
    c = await asyncio.to_thread(Calendar, response.content.decode('utf-8'))
    today = datetime.date.today()
    lva_set = {"Lehrveranstaltung"}
    current_day_events = [event for event in c.events
                          if event.begin.date() == today and event.categories == lva_set]
    return sorted(current_day_events, key=lambda event: event.begin)
