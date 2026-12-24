import datetime
import logging
import re
from pathlib import Path
from zoneinfo import ZoneInfo

from telegram import Update
from telegram.constants import ChatAction
from telegram.ext import CallbackContext

from definitions import ROOT_DIR
from modules.abstract_module import AbstractModule
from utils.decorators import members_only, register_module, register_command, send_action, register_scheduler

LOG_FILE = Path(ROOT_DIR, "log", "heinz.log")


@register_module()
class LogBot(AbstractModule):
    @register_command(command="log", short_desc="Gives authorized users the possibility to download log files",
                      long_desc="Gives authorized users the possibility to download log files",
                      usage=["/log [date]", "/log %Y%m%d (20201217)", "/log today"])
    @members_only()
    @send_action(action=ChatAction.UPLOAD_DOCUMENT)
    async def send_log(self, update: Update, context: CallbackContext):
        try:
            text = self.get_command_parameter("/log", update)
            if text == "today":
                logfile = LOG_FILE
            elif text and re.fullmatch("[0-9]{8}", text):
                logfile = LOG_FILE.with_name(f"{LOG_FILE.name}.{text}")
            else:
                await update.message.reply_text("Bitte gib a gscheids datum ein!")
                return
            await context.bot.send_document(chat_id=update.message.chat_id, document=logfile.read_bytes(),
                                            filename=logfile.name, caption="Bitte schau wos foisch rennt :(")
        except Exception as err:
            self.log(text="Error: {0}".format(err), logging_type=logging.ERROR)
            await update.message.reply_text("Oida bitte möd di! Wia miasn iagnd wie zum Log kuma!")

    async def clear_logs(self, context: CallbackContext):
        # Clears all logs that are older than 3 days.
        oldest = (datetime.date.today() - datetime.timedelta(2)).strftime("%Y%m%d")
        for path in LOG_FILE.parent.glob(f"{LOG_FILE.name}.*"):
            if path.suffix[1:] < oldest:
                path.unlink()
        self.log(text="Old logs cleared.", logging_type=logging.INFO)

    @register_scheduler(name="log")
    def scheduled(self, job_queue):
        job_queue.run_daily(self.clear_logs, datetime.time(hour=0, minute=5, tzinfo=ZoneInfo("Europe/Vienna")))
