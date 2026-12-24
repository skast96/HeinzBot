import logging

from gtts.lang import tts_langs
from telegram import Update
from telegram.constants import ChatAction
from telegram.ext import CallbackContext

from modules.abstract_module import AbstractModule
from utils.decorators import register_module, register_command, send_action, log_errors
from utils.speech import speak


@register_module()
class SayBot(AbstractModule):
    @register_command(command="say", short_desc="Says the things you want him to say.",
                      long_desc="Says the things you want him to say by setting a language and a text.",
                      usage=["/say [lang] [text]", "/say de Random Text"])
    @send_action(action=ChatAction.RECORD_VOICE)
    @log_errors()
    async def say(self, update: Update, context: CallbackContext):
        try:
            self.log(text="Trying to say something", logging_type=logging.INFO)

            chat_id = update.message.chat_id
            text = self.get_command_parameter("/say", update)

            if text is not None:
                self.log(text="Text to TTS: " + text, logging_type=logging.INFO)
                splitted = text.split(" ", 1)

                langs = tts_langs()
                language = "de"  # fallback to german
                # Language in which you want to convert
                if len(splitted) == 2 and len(splitted[0]) == 2 and splitted[0] in langs:
                    language = splitted[0]
                    voice_text = splitted[1]
                else:
                    voice_text = text

                audio = await speak(voice_text, language)
                await context.bot.send_voice(chat_id=chat_id, voice=audio, reply_to_message_id=update.message.message_id)
            else:
                self.log(text="No text provided", logging_type=logging.INFO)
                await update.message.reply_text("Wos?")
        except Exception as err:
            self.log(text="Error: {0}".format(err), logging_type=logging.ERROR)
            await update.message.reply_text("Irgendwos is passiert bitte schau da in Log au!")
