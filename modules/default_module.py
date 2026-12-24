from telegram import LinkPreviewOptions, Update
from telegram.constants import ChatAction, ParseMode
from telegram.ext import CallbackContext
from modules.abstract_module import AbstractModule
from utils.decorators import register_command, register_module, send_action
from utils.http import fetch
from utils.random_text import get_random_string_of_messages_file


@register_module()
class DefaultModule(AbstractModule):
    @register_command(command="help", short_desc="Show this help message.",
                      long_desc="_Are you dumb?_ This shows help messages and you obviously know"
                                " that you can enter commands as parameters. That's all.",
                      usage=["/help", "/help $command", "/help ask"])
    async def help(self, update: Update, context: CallbackContext):
        chat_id = self.get_chat_id(update)
        cmd_list = sorted(AbstractModule._commandList, key=lambda x: x["command"])
        parameter = self.get_command_parameter("/help", update)
        if parameter is not None:
            parameters = parameter.split(" ")
            help_command = parameters[0].replace("/", "")
            for cmd_desc in cmd_list:
                if help_command == cmd_desc["command"]:
                    await context.bot.send_message(chat_id=chat_id,
                                             text=self.__format_detailed_command_description(cmd_desc),
                                             parse_mode=ParseMode.MARKDOWN, link_preview_options=LinkPreviewOptions(is_disabled=True))
                    return
            await context.bot.send_message(chat_id=chat_id, text=f"Command `{help_command}` doesn't exist.",
                                     parse_mode=ParseMode.MARKDOWN)
            return

        message = "*Commands*\n" \
                  "_For more detailed descriptions write:_ `/help $command`\n\n"

        # longest_cmd_length = max(list(map(lambda x: len(x["command"]), cmd_list)))
        for cmd_desc in cmd_list:
            message += f"/{cmd_desc['command']} - {cmd_desc['short_desc']}\n"

        message += "\n_Wanna contribute? Checkout my_ [Repository](https://github.com/ju135/HeinzBot)_._ "
        await context.bot.send_message(chat_id=chat_id, text=message,
                                 parse_mode=ParseMode.MARKDOWN, link_preview_options=LinkPreviewOptions(is_disabled=True))

    def __format_detailed_command_description(self, command_description) -> str:
        command = command_description["command"]
        long_des = command_description["long_desc"]
        usages = command_description["usage"]

        message = f"*{command}*\n" \
                  f"{long_des}\n\n" \
                  f"_Usage_:\n"

        message += "`"
        for usage in usages:
            message += f"{usage}\n"
        message += "`"

        return message

    @register_command(command="mute", short_desc="Mute a user for me. 🔇",
                      long_desc="A user may be muted in the group chat. 🔇🔕\n"
                                "That way, I won't listen to commands of that user anymore."
                                "Only the bot-admin is allowed to mute a user.",
                      usage=["/mute $@username", "/mute $lastName"])
    async def mute(self, update: Update, context: CallbackContext):
        if update.message.from_user.username == "jajules":
            person = update.message.text.replace('/mute ', '')

            await context.bot.send_message(chat_id=update.message.chat_id,
                                     text=(person + ' wird gemutet!'))
            self.mutedAccounts.append(person)
        else:
            await update.message.reply_text('Sry du deafst kan muten..')

    @register_command(command="bop", short_desc="Sends cute doggo pictures. 🐕",
                      long_desc="This command sends a random picture of a dog or multiple dogs.",
                      usage=["/bop"])
    @send_action(action=ChatAction.UPLOAD_PHOTO)
    async def bop(self, update: Update, context: CallbackContext):
        chat_id = update.message.chat_id
        contents = (await fetch('https://random.dog/woof.json')).json()
        url = contents['url']
        await context.bot.send_photo(chat_id=chat_id, photo=url)

    @register_command(command="ask", short_desc="Yes/No decision making.",
                      long_desc="Helps you in decision-making by answering yes/no questions. "
                                "The parameter has to be a question "
                                "and therefore end with a question mark (?).",
                      usage=["/ask $term ?", "/ask Are you a cool Bot?"])
    async def ask(self, update: Update, context: CallbackContext):
        if '?' not in update.message.text:
            await update.message.reply_text("des woa jetzt aber ka frog..")
            return
        await update.message.reply_text(get_random_string_of_messages_file("constants/messages/ask_answers.json"))

    @register_command(command="reverse", short_desc="Reverts a text.", long_desc="Prints a text in a reversed order.",
                      usage=["/reverse $text", "/reverse .looc si sihT]"])
    async def reverse(self, update: Update, context: CallbackContext):
        t = self.get_command_parameter("/reverse", update)
        if t:
            await context.bot.send_message(chat_id=update.message.chat_id, text=t[::-1])

    @register_command(command="allow", short_desc="Unmutes a user. 🔊",
                      long_desc="Allows a muted user to speak with me again.\n"
                                "Only the bot-admin is allowed to unmute a user.", usage=["/allow $user"])
    async def allow(self, update: Update, context: CallbackContext):
        if update.message.from_user.username == "jajules":
            person = self.get_command_parameter('/allow', update)
            if person is None or person not in AbstractModule.mutedAccounts:
                return
            await context.bot.send_message(chat_id=update.message.chat_id,
                                     text=(person + ' deaf jetzt wieder mit mir reden.'))
            AbstractModule.mutedAccounts.remove(person)
        else:
            await update.message.reply_text('Sry du deafst des ned.. :(')

    @register_command(command="who", short_desc="Shows who is muted. 👥🔇",
                      long_desc="Shows a list of the currently muted users.", usage=["/who"])
    async def who_is_muted(self, update: Update, context: CallbackContext):
        if len(AbstractModule.mutedAccounts) < 1:
            await context.bot.send_message(chat_id=update.message.chat_id,
                                     text="Nobody is muted at the moment.")
            return
        text = "Sprechverbot: \n"
        for i in AbstractModule.mutedAccounts:
            text += "- " + i + "\n"
        await context.bot.send_message(chat_id=update.message.chat_id,
                                 text=text)
