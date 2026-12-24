from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import CallbackContext
from constants.members import getName, getTOP
from modules.abstract_module import AbstractModule
from utils.decorators import register_module, register_command, register_callback_query_handler
from utils.random_text import get_random_string_of_messages_file

coffee_message_constants_file = "constants/messages/coffee_messages.json"


@register_module()
class CoffeeBot(AbstractModule):
    # sends a coffee invitation with inline keyboard
    @register_command(command="coffee", short_desc="Ask the group for coffee. ☕",
                      long_desc="Sends a request to the group for coffee. Is really useful if you are tired.😴 ☕\n"
                                "The location is chosen interactively.",
                      usage=["/coffee"])
    async def sendCoffeeInvitation(self, update: Update, context: CallbackContext):
        userid = update.message.from_user.id
        name = getName(userid)
        top = getTOP(userid)

        keyboard = [
            [InlineKeyboardButton("TOP {}".format(top), callback_data=f"coffee:host:{userid}"),
             InlineKeyboardButton("wo anders", callback_data=f"coffee:other:{userid}"),
             InlineKeyboardButton("FH", callback_data=f"coffee:FH:{userid}")]
        ]
        markup = InlineKeyboardMarkup(keyboard)

        firstText = get_random_string_of_messages_file(coffee_message_constants_file, ["starter"]).replace("$", name)
        await update.message.reply_text(firstText, reply_markup=markup)

    # will send a variety of coffee stickers
    async def sendCoffeeSticker(self, update: Update, context: CallbackContext):
        # chatid = update.message.chat.id
        pass

    """called when a location button in the inline keyboard was clicked,
    will update the message with the location"""

    @register_callback_query_handler(command="coffee")
    async def sendCoffeeLocation(self, update: Update, context: CallbackContext):
        query = update.callback_query
        clickingUserID = query.from_user.id
        _, location, inviting_user_id = query.data.split(":")

        if clickingUserID == int(inviting_user_id):
            text = query.message.text
            text += "\n\n"

            end = get_random_string_of_messages_file(coffee_message_constants_file,
                                                     ["ends", location])
            if location == "host":  # if hosting, fill in the name, too.
                end = end.replace("$", str(getTOP(clickingUserID)))
            text += end

            await query.edit_message_text(text=text + "  ")
        else:
            await context.bot.send_message(chat_id=query.message.chat.id,
                                     text="Herst {}, hab i mid dia gredt?".format(getName(clickingUserID)))
