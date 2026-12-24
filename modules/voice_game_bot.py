import asyncio
import logging
import random

from gtts.lang import tts_langs
from telegram import Update
from telegram.constants import ChatAction
from telegram.ext import CallbackContext

from modules.abstract_module import AbstractModule
from utils.decorators import register_module, register_command, send_action
from utils.http import fetch
from utils.speech import speak
from utils.state import read_state, update_state

VOICE_GAME_FILE = "voice_game_data.json"
quote_api_url = "https://zenquotes.io/api/random"

@register_module()
class VoiceGameBot(AbstractModule):
    @register_command(command="voicegame", short_desc="Play a voice quiz.",
                      long_desc="Sends a known english quote spoken in a random language. "
                                "Use the /va command to guess the quote and win the quiz.",
                      usage=["/voicegame [solve]", "/voicegame", "/voicegame solve"])
    @send_action(action=ChatAction.RECORD_VOICE)
    async def voice_game(self, update: Update, context: CallbackContext):
        chat_id = update.message.chat_id
        command = self.get_command_parameter("/voicegame", update)
        languages = tts_langs()
        if command is None:
            game_data = await _read_game_data(chat_id)
            if game_data is not None:
                quote_text = game_data['quoteText']
                language = game_data["language"]
                caption = f"The current quiz of this {languages[language].lower()} person was not answered yet.\n" \
                          f"Keep on guessing with '/va [guess]' or call '/voicegame solve'."
                await self._send_voice_message(quote_text, caption, language, context, update)
                return
        elif command.lower() == "solve":
            game_data = await _read_game_data(chat_id)
            if game_data is not None:
                author = "unknown"
                if "quoteAuthor" in game_data and game_data["quoteAuthor"] != "":
                    author = game_data["quoteAuthor"]
                word = _get_longest_word(game_data['quoteText'])
                await update.message.reply_markdown(f"The solution is: '{word}'\n\n"
                                              f"*{game_data['quoteText']}*\n"
                                              f"_Quote by {author}_")
                await _write_game_data(None, chat_id)
                return

        # read random quote
        quote = (await fetch(quote_api_url)).json()[0]
        language = random.choice(list(languages.keys()))
        quote_text = quote["q"]
        dict_data = {"quoteText": quote_text, "quoteAuthor": quote["a"], "language": language}
        await _write_game_data(dict_data, chat_id)
        caption = f"What is this {languages[language].lower()} person saying?"
        await self._send_voice_message(quote_text, caption, language, context, update)

    @register_command(command="va", short_desc="Voice game answer command.",
                      long_desc="Write your answer to the voice game question and see if it's correct. "
                                "You can also guess parts of the quote - the guess has to be at least 3 characters.",
                      usage=["/va [solution|guess]", "/va capacity", "/va Strength does not come from physical capacity. It comes from an indomitable will."])
    async def voice_answer(self, update: Update, context: CallbackContext):
        chat_id = update.message.chat_id
        answer = self.get_command_parameter("/va", update)
        if answer is None:
            await update.message.reply_text("wut?")
            return

        solution_data = await _read_game_data(chat_id)
        if solution_data is None or "quoteText" not in solution_data:
            await update.message.reply_markdown("There is no voice game running in this chat. Start one with /voicegame.")
            return
        solution = _get_longest_word(solution_data["quoteText"])
        solution_quote = solution_data["quoteText"]
        author = "unknown"
        if "quoteAuthor" in solution_data:
            author = solution_data["quoteAuthor"]
        if answer.lower() == solution.lower():
            await update.message.reply_markdown(f"Correct! Here's a quote:\n\n" 
                                          f"*{solution_quote}*\n"
                                          f"_by {author}_")
            await _write_game_data(None, chat_id)
        elif len(answer) > 2 and answer.lower() in solution.lower():
            await update.message.reply_markdown("*Moist* - This part does exist in the word.")
        else:
            await update.message.reply_text("wrong.")

    async def _send_voice_message(self, message, caption, language, context, update):
        try:
            self.log(text="Trying to say something", logging_type=logging.DEBUG)

            if message is not None:
                audio = await speak(_get_longest_word(message), language)
                await context.bot.send_voice(chat_id=update.message.chat_id, voice=audio,
                                             reply_to_message_id=update.message.message_id, caption=caption)
            else:
                await update.message.reply_text("Wos?")
        except Exception as err:
            self.log(text="Error: {0}".format(err), logging_type=logging.ERROR)
            await update.message.reply_text("Irgendwos is passiert bitte schau da in Log au!")


def _get_longest_word(text: str) -> str:
    alphanumeric = [character for character in text if character.isalnum() or character == " "]
    alphanumeric = "".join(alphanumeric)
    words = alphanumeric.split(" ")
    word = max(words, key=len)
    return word


async def _read_game_data(chat_id):
    return (await asyncio.to_thread(read_state, VOICE_GAME_FILE)).get(str(chat_id))


async def _write_game_data(json_quote, chat_id):
    await asyncio.to_thread(_save_game_data, json_quote, chat_id)


def _save_game_data(json_quote, chat_id):
    with update_state(VOICE_GAME_FILE) as games:
        games[str(chat_id)] = json_quote
