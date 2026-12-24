import asyncio
import logging

from telegram import Update
from telegram.ext import CallbackContext

from modules.abstract_module import BOT_LOGGER, AbstractModule
from utils.decorators import register_module, register_command
from utils.state import read_state, update_state

CHAT_ID_FILE = "connected-chats.json"
# By default jobs are skipped if they start more than one second late
RUN_EVEN_IF_LATE = {"misfire_grace_time": None}


def send_awake_to_subscriber(job_queue):
    chat_ids = {chat_id for job_chat_ids in read_state(CHAT_ID_FILE).values() for chat_id in job_chat_ids}
    for chat_id in chat_ids:
        job_queue.run_once(_awake_message, 0, chat_id=chat_id, job_kwargs=RUN_EVEN_IF_LATE)


async def _awake_message(context: CallbackContext):
    await context.bot.send_message(chat_id=context.job.chat_id, text='He hallo, i hob mi gach nei gstart.')


async def call_method_for_registered_chats(context: CallbackContext):
    # the job data contains the method to call
    method_to_call = context.job.data
    job_name = context.job.name
    # get subscribed message-ids for this job
    chat_ids = (await asyncio.to_thread(read_state, CHAT_ID_FILE)).get(job_name, [])

    for chat_id in chat_ids:
        try:
            await method_to_call(context, chat_id)
        except Exception:
            # The other chats still have to get their message
            logging.getLogger(BOT_LOGGER).exception("Job %s failed for a chat", job_name)


def register_daily_jobs(methods, job_queue):
    for method in methods:
        job_name = method._daily_run_name_decorator
        with update_state(CHAT_ID_FILE) as subscriptions:
            subscriptions.setdefault(job_name, [])
        job_queue.run_daily(call_method_for_registered_chats, method._daily_run_time_decorator,
                            data=method, name=job_name, job_kwargs=RUN_EVEN_IF_LATE)


def add_sub_to_jobs(jobs: [str], chat_id: int):
    with update_state(CHAT_ID_FILE) as subscriptions:
        for job in jobs:
            if chat_id not in subscriptions[job]:
                subscriptions[job].append(chat_id)


def remove_sub_from_jobs(jobs: [str], chat_id: int):
    with update_state(CHAT_ID_FILE) as subscriptions:
        for job in jobs:
            if chat_id in subscriptions[job]:
                subscriptions[job].remove(chat_id)


@register_module()
class JobRegisterBot(AbstractModule):
    @register_command(command="start", short_desc="Start the daily bot-jobs.",
                      long_desc="Enter this command to subscribe to notifications of available jobs.\n"
                                "Specific jobs to start can be specified (see usage).",
                      usage=["/start", "/start $job1", "/start $job1 $job2"])
    async def start_job(self, update: Update, context: CallbackContext):
        chat_id = update.message.chat_id
        parameter = self.get_command_parameter("/start", update)
        json_data = await asyncio.to_thread(read_state, CHAT_ID_FILE)
        job_names = list(json_data)

        if parameter is not None:
            parameters = parameter.split(" ")
            job_names = list(filter(lambda x: x in parameters, job_names))

        already_subbed = []
        not_subbed = []
        for job_name in job_names:
            if chat_id in json_data[job_name]:
                already_subbed.append(job_name)
            else:
                not_subbed.append(job_name)

        message = ""
        if len(already_subbed) > 0:
            message += f"Already subscribed to {str(already_subbed)}.\n"

        if len(not_subbed) > 0:
            await asyncio.to_thread(add_sub_to_jobs, not_subbed, chat_id)
            message += f"Added subscription to {str(not_subbed)}."

        await update.message.reply_text(message or "Nothing happened.")

    @register_command(command="stop", short_desc="Stop the daily bot-jobs.",
                      long_desc="Enter this command to remove a subscription of a job.\n"
                                "Specific jobs to be removed can be specified otherwise "
                                "all are removed (see usage).",
                      usage=["/stop", "/stop $job1", "/stop $job1 $job2"])
    async def stop_job(self, update: Update, context: CallbackContext):
        chat_id = update.message.chat_id
        parameter = self.get_command_parameter("/stop", update)
        json_data = await asyncio.to_thread(read_state, CHAT_ID_FILE)
        all_job_names = list(json_data)
        job_names = all_job_names

        if parameter is not None:
            parameters = parameter.split(" ")
            remove_sub = list(filter(lambda x: x in parameters, job_names))
        else:
            remove_sub = job_names

        still_subbed = []
        not_subbed = []
        removed_subs = []
        for job_name in job_names:
            if chat_id in json_data[job_name]:
                if job_name in remove_sub:
                    # remove sub
                    removed_subs.append(job_name)
                else:
                    # still subbed
                    still_subbed.append(job_name)
            else:
                not_subbed.append(job_name)

        message = ""
        if len(removed_subs) > 0:
            await asyncio.to_thread(remove_sub_from_jobs, removed_subs, chat_id)
            message += f"Removed subscription from {str(removed_subs)}.\n"
        else:
            message += "Nothing happened.\n"

        if len(still_subbed) > 0:
            message += f"Still subscribed to {str(still_subbed)}.\n"

        if len(not_subbed) > 0:
            message += f"Not subscribed to {str(not_subbed)}."

        await update.message.reply_text(message)
