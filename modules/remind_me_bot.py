import asyncio
import datetime
from zoneinfo import ZoneInfo

import dateparser
from telegram import LinkPreviewOptions, Update, ReplyParameters
from telegram.constants import ParseMode
from telegram.ext import CallbackContext
from telegram.helpers import escape_markdown

from modules.abstract_module import AbstractModule
from modules.job_register_bot import RUN_EVEN_IF_LATE
from utils.decorators import register_module, register_command, log_errors
from utils.random_text import get_random_string_of_messages_file
from repository.database import Database

VIENNA = ZoneInfo("Europe/Vienna")


async def remind_me_callback(context: CallbackContext):
    db_job_id = context.job.data
    remind_me_job = await asyncio.to_thread(Database.instance().get_remind_me_job_by_id, db_job_id)
    chat_id = remind_me_job["chat_id"]
    message_id = remind_me_job["message_id"]
    user_id = remind_me_job["user_id"]
    username = remind_me_job["username"]
    specified_message = remind_me_job["specified_message"]

    text = ""
    if user_id is not None:
        name = "Kollege" if username is None else username
        user_tag = f"[{escape_markdown(name)}](tg://user?id={user_id})\n"
        text += user_tag
    if specified_message is not None:
        text += f"🚨 {escape_markdown(specified_message)} 🚨"
    else:
        text += get_random_string_of_messages_file("constants/messages/reminder_messages.json")

    await context.bot.send_message(chat_id=chat_id,
                             text=text,
                             # the message may have been deleted in the meantime
                             reply_parameters=ReplyParameters(int(message_id), allow_sending_without_reply=True),
                             parse_mode=ParseMode.MARKDOWN,
                             link_preview_options=LinkPreviewOptions(is_disabled=True))
    # Message sent, delete the job from the database
    await asyncio.to_thread(Database.instance().delete_remind_me_job_by_id, db_job_id)


# Re-schedules all remind me jobs after a restart. Reminders missed in the meantime are sent immediately.
async def schedule_remind_me_jobs_from_db(job_queue):
    now = datetime.datetime.now(VIENNA)
    for job in await asyncio.to_thread(Database.instance().get_remind_me_jobs):
        # Time has to be re-localized as time-zone information is lost in DB
        trigger_time = job["trigger_time"].replace(tzinfo=VIENNA)
        _schedule(job_queue, job["id"], trigger_time if trigger_time > now else 0)


def _schedule(job_queue, db_job_id, when):
    job_queue.run_once(callback=remind_me_callback, when=when, data=db_job_id, job_kwargs=RUN_EVEN_IF_LATE)


@register_module()
class RemindMeBot(AbstractModule):
    @register_command(command="remindme",
                      short_desc="Reminds you of important stuff ⏰",
                      long_desc="Specify a time or time-interval together with an optional message  and "
                                "I will remind you by replying to your command at the specified time.",
                      usage=["/remindme $time [$message]", "/remindme 2h", "/remindme 30min Time for coffee",
                             "/remindme 1h30min Drink some water", "/remindme 31.12.2021 New year"])
    @log_errors()
    async def remind_me_command(self, update: Update, context: CallbackContext):
        query = self.get_command_parameter("/remindme", update)

        if not query:
            await update.message.reply_text("Jetzt glei oda wos? Sunst miassast ma a Zeit augem.")
            return

        query_parts = query.split(" ")
        date_part = query_parts[0]
        specified_message = None
        # Everything after the first space counts as message to be reminded of
        if len(query_parts) > 1:
            specified_message = " ".join(query_parts[1:])

        parsed_date = dateparser.parse(date_part,
                                       locales=["de-AT", "en-AT"],
                                       settings={'TIMEZONE': 'Europe/Vienna',
                                                 'PREFER_DAY_OF_MONTH': 'first',
                                                 'PREFER_DATES_FROM': 'future'})
        if parsed_date is None:
            await update.message.reply_text("I versteh de Zeitangabe leider ned.. Bitte formuliers a bissl ondas.")
            return

        formatted_date = parsed_date.strftime("%d.%m.%Y, %H:%M:%S")
        parsed_date = parsed_date.replace(tzinfo=VIENNA)
        if parsed_date < datetime.datetime.now(VIENNA):
            await update.message.reply_text(f"Wüst mi pflanzen? Der Zeitpunkt ({formatted_date}) is jo scho vorbei.. "
                                      f"Do kau i kan Reminder mochn.")
            return

        message_to_reply = update.message
        user_to_tag = None
        if update.message.reply_to_message is not None:
            message_to_reply = update.message.reply_to_message
            if message_to_reply.from_user is not update.message.from_user:
                # tag the requesting user when replying to a different message
                user_to_tag = update.message.from_user

        chat_id = message_to_reply.chat_id
        message_id = message_to_reply.message_id
        user_id = None
        username = None
        if user_to_tag is not None:
            user_id = user_to_tag.id
            username = user_to_tag.name
            username = user_to_tag.full_name if username is None else username
        db_job_id = await asyncio.to_thread(Database.instance().insert_into_remind_me_jobs, chat_id, message_id, user_id,
                                            username, specified_message, parsed_date)
        _schedule(context.job_queue, db_job_id, parsed_date)
        await update.message.reply_text(f"Passt, bitte oida - i möd mi dann zu dem Zeitpunkt: {formatted_date}")
