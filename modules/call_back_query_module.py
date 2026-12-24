from telegram import Update
from telegram.ext import CallbackContext, ApplicationHandlerStop
from modules.abstract_module import AbstractModule
from utils.decorators import register_module, register_callback_query_handler


@register_module()
class CallBackModule(AbstractModule):
    @register_callback_query_handler(command="master", master=True)
    async def check_callbacks(self, update: Update, context: CallbackContext):
        group = 3  # CallBackQueryHandler Queue
        handlers = context.application.handlers

        for handler in handlers[group]:
            check = handler.check_update(update)
            if check is not None and check is not False:
                await handler.handle_update(update, context.application, check, context)
                raise ApplicationHandlerStop()

        await update.callback_query.message.reply_text("Herst Lorent, hab i mid dia gredt?")
