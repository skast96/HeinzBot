from telegram import Update
from telegram.ext import ApplicationHandlerStop, CallbackContext, filters
from modules.abstract_module import AbstractModule
from utils.decorators import register_module, register_message_watcher


@register_module()
class CommandPrechecks(AbstractModule):

    @register_message_watcher(filter=filters.COMMAND & filters.UpdateType.MESSAGE)
    async def run_prechecks(self, update: Update, context: CallbackContext):
        await self.has_rights(update, context)
        await self.unknown(update, context)

    async def has_rights(self, update: Update, context: CallbackContext):
        if update.message.from_user.name in AbstractModule.mutedAccounts:
            await update.message.reply_text('..hot wer wos gsogt?')
            raise ApplicationHandlerStop()
        if update.message.from_user.last_name in AbstractModule.mutedAccounts:
            await update.message.reply_text('..hot wer wos gsogt?')
            raise ApplicationHandlerStop()

    async def unknown(self, update: Update, context: CallbackContext):
        group = 1  # CommandHandler Queue
        handlers = context.application.handlers

        for handler in handlers[group]:
            check = handler.check_update(update)
            if check is not None and check is not False:
                return
        await update.message.reply_text("Ich nix verstehen... 😢")
