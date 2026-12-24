import asyncio
import inspect
import locale
import logging
import sys
from concurrent.futures import ThreadPoolExecutor
from importlib import import_module
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path
from urllib.parse import quote

import pymysql
from telegram import Update
from telegram.error import InvalidToken
from telegram.ext import Application, CallbackContext, CallbackQueryHandler, CommandHandler, InlineQueryHandler, \
    MessageHandler, filters

from definitions import ROOT_DIR
from modules.abstract_module import BOT_LOGGER
from modules.job_register_bot import register_daily_jobs, send_awake_to_subscriber
from modules.remind_me_bot import schedule_remind_me_jobs_from_db
from repository.database import Database
from utils.api_key_reader import read_all_keys, read_env_secret, read_key
from utils.decorators import ERROR_REPLY

MAX_PARALLEL_BLOCKING_CALLS = 32
TELEGRAM_READ_TIMEOUT_SECONDS = 30  # Telegram downloads images and videos from the given URLs before it answers

loaded_modules = set()


def load_modules(application: Application):
    loaded_modules.clear()
    for path in sorted(Path(ROOT_DIR, "modules").glob("*.py")):
        try:
            if load_module(path.stem, application):
                loaded_modules.add(path.stem)
        except Exception:
            logging.getLogger(BOT_LOGGER).exception("Module %s could not be loaded", path.stem)


def load_module(name: str, application: Application) -> bool:
    module = import_module(f"modules.{name}")
    for _, clazz in inspect.getmembers(module, inspect.isclass):
        # skip imported classes and classes without the register_module decorator
        if clazz.__module__ == module.__name__ and getattr(clazz, "_active", False):
            register_methods(clazz(), application)
            return True
    return False


def register_methods(inst, application: Application):
    methods = [method for _, method in inspect.getmembers(inst, predicate=inspect.ismethod)]
    register_daily_jobs([method for method in methods if hasattr(method, "_daily_run_name_decorator")],
                        application.job_queue)
    for method in methods:
        if hasattr(method, "_command"):
            application.add_handler(CommandHandler(method._command, method, filters=filters.UpdateType.MESSAGE),
                                    group=1)
            inst.add_help_text(method._command, method._short_desc, method._long_desc, method._usage)
        if hasattr(method, "_filter"):
            application.add_handler(MessageHandler(method._filter, method), group=0)
        if hasattr(method, "_isInline"):
            application.add_handler(InlineQueryHandler(method), group=0)
        if hasattr(method, "_forCommand"):
            if method._isMaster:
                application.add_handler(CallbackQueryHandler(method), group=2)
            else:
                application.add_handler(CallbackQueryHandler(method, pattern=method._forCommand), group=3)
        if hasattr(method, "_forScheduler"):
            method(application.job_queue)


class RedactingFormatter(logging.Formatter):
    """Replaces all known secrets, as they are part of request URLs and therefore of error messages."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        values = [str(value) for value in read_all_keys().values()] + [read_env_secret("MYSQL_PASSWORD") or ""]
        self._secrets = sorted({variant for value in values if value for variant in (value, quote(value, safe=""))},
                               key=len, reverse=True)

    def format(self, record):
        text = super().format(record)
        for secret in self._secrets:
            text = text.replace(secret, "***")
        return text


def enable_logging():
    log_directory = Path(ROOT_DIR, "log")
    log_directory.mkdir(parents=True, exist_ok=True)

    file_handler = TimedRotatingFileHandler(log_directory / "heinz.log", when="midnight", interval=1, encoding="utf-8")
    file_handler.suffix = "%Y%m%d"
    formatter = RedactingFormatter('%(asctime)s - %(levelname)5s - %(message)s')
    handlers = [file_handler, logging.StreamHandler(sys.stdout)]
    for handler in handlers:
        handler.setFormatter(formatter)
    logging.basicConfig(level=logging.INFO, handlers=handlers)
    # These log every single request, including the ones that poll for updates
    for name in ("httpx", "apscheduler"):
        logging.getLogger(name).setLevel(logging.WARNING)
    logging.getLogger(BOT_LOGGER).info("Started logging")


async def handle_error(update: object, context: CallbackContext):
    logging.getLogger(BOT_LOGGER).error("Unhandled error", exc_info=context.error)
    if isinstance(update, Update) and update.effective_message:
        await update.effective_message.reply_text(ERROR_REPLY)


async def prepare_start(application: Application):
    # The default size depends on the number of CPUs, a few slow services could occupy all threads of a small server
    asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(MAX_PARALLEL_BLOCKING_CALLS))
    send_awake_to_subscriber(application.job_queue)
    await schedule_remind_me_jobs_from_db(application.job_queue)


def build_application(token: str) -> Application:
    application = Application.builder().token(token) \
        .concurrent_updates(True) \
        .read_timeout(TELEGRAM_READ_TIMEOUT_SECONDS) \
        .post_init(prepare_start) \
        .build()
    application.add_error_handler(handle_error)
    load_modules(application)
    return application


def main():
    enable_logging()
    locale.setlocale(locale.LC_TIME, "")  # needed for time printing

    token = read_key("telegram")
    if not token:
        sys.exit("No Telegram token found. Add the key 'telegram' to api-keys.json or create the secret heinz_telegram.")
    try:
        Database.instance()
    except (pymysql.MySQLError, OSError) as err:
        sys.exit(f"The database is not reachable: {err}")
    try:
        build_application(token).run_polling()
    except InvalidToken:
        # The original message contains the token
        sys.exit("Telegram rejected the token.")


if __name__ == '__main__':
    main()
