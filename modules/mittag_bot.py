from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import CallbackContext

from modules.abstract_module import AbstractModule
from utils.http import fetch
from utils.decorators import register_module, register_command


@register_module()
class MittagBot(AbstractModule):
    base_url = "https://www.mittag.at/"

    @register_command(command="moizeit", short_desc="Prints the daily meals.",
                      long_desc="The current daily meals of restaurants around Hagenberg are "
                                "fetched from Mittag.at and printed.", usage=["/moizeit"])
    async def receive_menue(self, update: Update, context: CallbackContext):
        access_token = await self.get_access_token()
        # defining address of campina to show up first
        longitute = 14.513489
        latitude = 48.368304
        menue_url = self.base_url + "api/2/menus?v=android1.5.0&max=6&lon=" + str(
            longitute) + "&lat=" + str(latitude) + "&fields=prices"
        header_params = {'Authorization': 'Bearer ' + access_token}
        r = await fetch(menue_url, headers=header_params)
        menue_data = r.json()

        replyText = ""

        for singleRestaurant in menue_data["menus"]:
            # just select campina, nsquare and gasthaus-lamplmair
            if (singleRestaurant["restaurant"]["id"] == "campina") or (
                    singleRestaurant["restaurant"]["id"] == "nsquare") or (
                    singleRestaurant["restaurant"]["id"] == "gasthaus-lamplmair"):
                replyText += ("*" + singleRestaurant["restaurant"]["name"] + ":*\n")
                replyText += (singleRestaurant["menu"] + "\\----------\n")
                if ("prices" in singleRestaurant["restaurant"]):
                    replyText += "\n_Preise laut mittag.at:_\n"
                    for price in singleRestaurant["restaurant"]["prices"]:
                        replyText += (price["description"] + ": " + str("{0:.2f}".format(price["price"])) + "€\n")
                replyText += "\n"

        chat_id = self.get_chat_id(update)

        replyText = self.add_standard_meals(replyText)

        await context.bot.send_message(chat_id=chat_id, text=replyText, parse_mode=ParseMode.MARKDOWN)

    def add_standard_meals(self, text):
        standard_meals = """*Lavinya Pizzeria & Kebap*
    Kebap: 4€
    Dürüm: 4,50€
    Pizzen von 6-8€
    Bei Abholung billiger!
    \\----------
    *Restaurant Sonne Mittagsbuffet*
    von 11:30 - 14:00
    Preis: 8,50€"""
        text += "\n" + standard_meals
        return text

    async def get_access_token(self) -> str:
        authorization_payload = {'client_id': self.get_api_key("mittag_client_id"),
                                 'client_secret': self.get_api_key("mittag_client_secret"),
                                 'grant_type': 'client_credentials',
                                 'scope': 'public+fav+reservation'}
        auth_url = self.base_url + "oauth/token"
        r = await fetch(auth_url, method="POST", data=authorization_payload)
        auth_data = r.json()
        access_token = auth_data['access_token']
        return access_token
