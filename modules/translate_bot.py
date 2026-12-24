import logging
import googletrans
import httpx
from telegram import LinkPreviewOptions, Update
from telegram.constants import ChatAction, MessageLimit, ParseMode
from telegram.ext import CallbackContext

from modules.abstract_module import AbstractModule
from utils.decorators import register_module, register_command, send_action, log_errors
from utils.http import TIMEOUT_SECONDS


@register_module()
class TranslateBot(AbstractModule):
    @register_command(command="trans", short_desc="Translates the given sentence.",
                      long_desc="Translates the given sentence and returns the translation by setting a base language, translation language and providing a text. See `/trans languages` for a list of all supported languages and their corresponding key.",
                      usage=["/trans [lang-base] [lang-trans] [text]", "/trans en de Please translate this to German.", "/trans languages"])
    @send_action(action=ChatAction.TYPING)
    @log_errors()
    async def translate(self, update: Update, context: CallbackContext):
        self.log(text="Trying to translate something..", logging_type=logging.INFO)

        chat_id = update.message.chat_id
        text = self.get_command_parameter("/trans", update)

        if text is not None:
            langs = googletrans.LANGCODES
            if text == "languages":
                message = "*I schreib da moi de Sprochkürzel ausa, de i kau:*\n"
                for key, value in langs.items():
                    message += ''.join(key + ": " + value + ", ")

                # The list is too long for a single message
                for start in range(0, len(message), MessageLimit.MAX_TEXT_LENGTH):
                    await context.bot.send_message(chat_id=chat_id, text=message[start:start + MessageLimit.MAX_TEXT_LENGTH],
                                                   parse_mode=ParseMode.MARKDOWN)

            else:
                splitted = text.split(" ", 2)
                self.log(text="splitted contains: " + ''.join(str(x + " ") for x in splitted), logging_type=logging.INFO)
                langs = langs.values()
                if len(splitted) == 3 and len(splitted[0]) == 2 and splitted[0] in langs and len(splitted[1]) == 2 and splitted[1] in langs:
                    langfrom = splitted[0]
                    langto = splitted[1]
                else:
                    langfrom = ""
                    langto = "de"
                    splitted = text.split(" ", 1)

                translator = googletrans.Translator(timeout=httpx.Timeout(TIMEOUT_SECONDS))
                if (langfrom and langto):
                    transtext = await translator.translate(text=splitted[2], src=langfrom, dest=langto)
                    message = "Übersetzt von *" + googletrans.LANGUAGES.get(langfrom).capitalize() + "* zu *" + googletrans.LANGUAGES.get(langto).capitalize() + "* hast des:\n" + transtext.text
                    await context.bot.send_message(chat_id=chat_id, text=message, parse_mode=ParseMode.MARKDOWN, link_preview_options=LinkPreviewOptions(is_disabled=True))
                else:
                    if len(splitted) > 1:
                        transtext = await translator.detect(splitted[1])
                        if (transtext.confidence or 0) > 0.4:
                            langfrom = transtext.lang
                            transtext = await translator.translate(text=splitted[1], src=transtext.lang, dest=langto)
                            await context.bot.send_message(chat_id=chat_id, text="Übersetzt von " + googletrans.LANGUAGES.get(langfrom).capitalize() + " zu " + googletrans.LANGUAGES.get(langto).capitalize() + " hast des:\n" + transtext.text)
                        else:
                            await context.bot.send_message(chat_id=chat_id, text="Oida, i bin ma echt ned sicha wos des Gspeibad hasn soi.. Probiers nuamoi und gib ma vielleicht de Ausgaungssproch mit au!")
                    else:
                        await context.bot.send_message(chat_id=chat_id, text="Hm, i moa du host do wo a Leerzeichen vagessn, de Wuascht kaun i ned verorbeitn.. Probiers nuamoi!")
        else:
            await update.message.reply_text("I moa du host do wos vagessn Kollege!")
