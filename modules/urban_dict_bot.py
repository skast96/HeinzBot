import logging

import requests
from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import CallbackContext

from telegram.helpers import escape_markdown

from utils.api_key_reader import read_key
from modules.abstract_module import AbstractModule
from utils.http import fetch
from utils.decorators import register_module, register_command

URL = "https://mashape-community-urban-dictionary.p.rapidapi.com/define"


def __remove_brackets(text: str) -> str:
    return escape_markdown(text.replace('[', '').replace(']', ''))


def __create_markdown_text(word: str, index: str, definition: str, example: str) -> str:
    # example formatting: *bold* _italic_ `fixed width font` [link](http://google.com).
    markdown_text = f"*{word}* _{index}_\n\n" \
                    f"{definition}\n\n" \
                    f"Example: \n_{example}_"

    return markdown_text


def _get_index_from_query(query: str) -> (int, str):
    words = query.split(" ")
    index = 0
    new_query = query

    if len(words) > 1:
        # check if the last word is an integer to use as index
        try:
            index = int(words[-1]) - 1
            if index < 0:
                index = 0
            new_query = query[:query.rindex(" ")]
        except:
            index = 0

    return index, new_query


async def _get_dict_entry_and_send(index, query, bot, update) -> bool:
    querystring = {"term": query}
    headers = {
        'x-rapidapi-host': "mashape-community-urban-dictionary.p.rapidapi.com",
        'x-rapidapi-key': read_key("rapid_urban_dict_secret")
    }

    try:
        response = await fetch(URL, headers=headers, params=querystring)
    except requests.RequestException:
        logging.getLogger("BotLogger").exception("Urban dictionary request failed")
        return False

    dict_data = response.json()
    if "list" not in dict_data or len(dict_data['list']) < index + 1:
        return False

    try:
        data_object = dict_data['list'][index]
        definition = __remove_brackets(data_object['definition'])
        word = __remove_brackets(data_object['word'])
        example = __remove_brackets(data_object['example'])
        indexText = f"({index + 1}/{len(dict_data['list'])})"

        formatted_text = __create_markdown_text(word, indexText, definition, example)

        chat_id = update.message.chat_id
        await bot.send_message(chat_id=chat_id, text=formatted_text, parse_mode=ParseMode.MARKDOWN)
        return True
    except Exception:
        logging.getLogger("BotLogger").exception("Unexpected urban dictionary response")
        return False


@register_module()
class UrbanDictBot(AbstractModule):
    @register_command(command="whatis",
                      short_desc="Sends UrbanDictionary entries. 🤓",
                      long_desc="Searches [UrbanDictionary](https://www.urbandictionary.com/) for a word-definition "
                                "with usage examples and returns it. \n"
                                "The index of the definition to return can also be chosen (starting at 1). "
                                "This is then indicated in the result. \n"
                                "E.g: '*Python*(2/10)' would be the second of ten definitions for \"Python\"."
                                "", usage=["/whatis $word", "/whatis $word $index", "/whatis Python 1"])
    async def what_is(self, update: Update, context: CallbackContext):


        query = self.get_command_parameter("/whatis", update)

        if query is None:
            await update.message.reply_text('Wos wüsd wissn?')
            return

        # find the entry index
        index, query = _get_index_from_query(query)

        success = await _get_dict_entry_and_send(index, query, context.bot, update)
        if not success:
            await update.message.reply_text("Leider nix gfunden...")
