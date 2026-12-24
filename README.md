# HeinzBot

An implementation of a Telegram Bot with the following capabilities:

* Sends gifs/images through a web search. 
* Sends random Reddit submissions from provided subreddits.
* University
  * Sends the location of a course before it starts.
* Is capable of sending austrian news.
* Performs youtube searches and sends a link to the best match.
* Contains various yes/no answers to help decision making.
* Sends various quote images.
* Sends austrian traffic information.
* Sends various comics.
* Checks daily for new XKCD comics and sends them if there are some. 
* Sends the daily menue of good restaurants in Hagenberg.
* Can invite colleagues for coffee at multiple locations.
* Can show a a variety of weather information for the selected region:
  * Rain radar
  * Storm tracking
  * Wind gusts and average
* Can translate a given sentence into various languages.
* Offers a voice game functionality where quotes with bad pronunciation have to be guessed.
* Sends urban dictionary entries
* Sends stocks/finance charts 


## Possible Extensions

* Join invite for coffee
* NLG conversation with bot

## Contribution Guide
New functionality is added inside the [modules](modules)-folder. 
Each class has to inherit the abstract [Base-Module](modules/abstract_module.py) and has to be registered with the `@register_module()` decorator.
<br>
Inside a registered class, the following bot-functionality may be added:
* [General Command](#implement-a-general-command) - Triggered when the command is sent inside the chat.
* [Daily Command](#implement-a-daily-job) - Runs daily as a job at a specific time.
* Callback-Query-Handler - To interact with dynamic user inputs.

The functions built up on the [python-telegram-bot](https://github.com/python-telegram-bot/python-telegram-bot) API wrapper.
Refer to their [documentation](https://python-telegram-bot.readthedocs.io/en/stable/) for further implementation details on how 
to interact with the bot.
### Local Setup

You need [uv](https://docs.astral.sh/uv/) and Docker. Python 3.14 and all libraries are installed by uv from
`pyproject.toml` and `uv.lock`.

1. [Create your own telegram bot](https://core.telegram.org/bots#6-botfather).
2. Create `api-keys.json` in the project root. Only `telegram` is required, commands with a missing key answer
   with an error message:

```json
{
  "telegram": "your_telegram_bot_token",
  "youtube": "your_api_key",
  "ics-file-link": "calendar_ics_file",
  "reddit-client-id": "xxxx",
  "reddit-client-secret": "xxxx",
  "mittag_client_id": "xxxx",
  "mittag_client_secret": "xxxx",
  "spoon": "spoonacular_key",
  "rapid_urban_dict_secret": "rapid_urban_dict_api_key",
  "kb_chat_id": 0,
  "calendar_secret1": "xxxx",
  "calendar_secret2": "xxxx",
  "calendar_secret_december": "xxxx"
}
```

3. Create `.env` in the project root:

```shell
DB_HOST=127.0.0.1
MYSQL_DATABASE=heinz
MYSQL_USER=heinz
MYSQL_PASSWORD=choose_one
MYSQL_ROOT_PASSWORD=choose_another_one
```

4. Start the database and the bot:

```shell
docker compose -f docker-compose.dev.yml up -d
uv run python heinz_bot.py
```

To run both in containers, use `docker compose up -d --build` instead. The user with the id 1000 has to be able to read
`api-keys.json`.

Run the tests with `uv run pytest`. Add a library with `uv add <name>`, update all of them with `uv lock --upgrade`.

Subscriptions and running voice games are saved in `state/` (change it with `HEINZ_STATE_DIR`), logs in `log/`.

### Implement a general Command
A general command is implemented inside a module by decorating it with `@register_command`. Usages and short/long
descriptions have to be specified - they will show up when calling
the bot's `/help` command. The `@send_action`decorater defines 
the action, that is displayed in telegram, while the command is executed.
<br>
The following code snippet shows the registration implementation of 
a command that sends a cat gif and will be callable by using the `/cat` command:

```python
from modules.abstract_module import AbstractModule
from utils.decorators import register_command, register_module, send_action
from telegram import Update
from telegram.constants import ChatAction
from telegram.ext import CallbackContext

# register the class as module
@register_module()
class CatBot(AbstractModule):
    @register_command(command="cat", short_desc="Sends a cat gif. 😺",
                      long_desc="A cat-gif from [Cat as a service](https://cataas.com) is sent.",
                      usage=["/cat"])
    @send_action(action=ChatAction.UPLOAD_VIDEO)
    async def cat_command(self, update: Update, context: CallbackContext):
        chat_id = update.message.chat_id
        # send the reply
        await context.bot.send_animation(chat_id=chat_id, animation="https://cataas.com/cat/gif")
```

Commands of different users run at the same time. Therefore:
* Never block: use `await fetch(url)` from [utils/http.py](utils/http.py) for web requests and
  `await asyncio.to_thread(function, ...)` for libraries that are not async.
* Don't share data between commands in global variables or files. Use [utils/state.py](utils/state.py) for data
  that has to survive a restart.

### Implement a Daily Job
To implement a daily job, the `@run_daily` decorator can be used.
The decorated function will be called every day on the specified time. 
Keep in mind: the used **time-zone is UTC**. <br>
By using the `/start` or `/stop` command, chats may subscribe/unsubscribe
to this specified job. Job identification is based on the specified "name"-paramter.


The following code-snipped sends a comic every day into subscribed chats:
```python
import datetime
from modules.abstract_module import AbstractModule
from utils.decorators import run_daily, register_module
from telegram.ext import CallbackContext

# register the class as module
@register_module()
class ComicBot(AbstractModule):
    @run_daily(name="daily_comic", time=datetime.time(hour=14 - 1, minute=29, second=10))
    async def send_new_comic(self, context: CallbackContext, chat_id: str):
        comic_url = await get_new_comic_url()
        await context.bot.send_photo(chat_id=chat_id, photo=comic_url,
                                     caption="New Comic")
```

## Docker Swarm

[docker-stack.yml](docker-stack.yml) runs the bot and its database. All credentials are Swarm secrets.
Run the commands on a manager node.

1. Make sure that the node can pull the image. The stack uses `ghcr.io/skast96/heinzbot:latest`, which the
   [CI workflow](.github/workflows/ci.yml) publishes for every push to `master`. New packages on GitHub are private:
   either make the package public in its settings, or run `docker login ghcr.io` on the manager and deploy with
   `--with-registry-auth`.

   To use another image, set `HEINZ_IMAGE` before deploying. The CI also publishes `sha-<commit>`, and the version for
   tags like `v2.0.0`. All images are built for amd64, so build and push your own for other architectures:

```shell
export HEINZ_IMAGE=ghcr.io/skast96/heinzbot:2.0.0
```

2. Choose the node that stores the data. The volumes only exist there, so both services always run on it:

```shell
docker node update --label-add heinz=true <node>
```

3. Create the secrets. Every API key is a secret of its own, named `heinz_<key>`. Only `heinz_telegram` is required:

```shell
printf 'your_telegram_bot_token' | docker secret create heinz_telegram -
openssl rand -hex 24 | tr -d '\n' | docker secret create heinz_db_password -
openssl rand -hex 24 | tr -d '\n' | docker secret create heinz_db_root_password -
```

   To create the secrets of all keys in an existing `api-keys.json` instead of typing them, use this (needs `jq`):

```shell
for key in $(jq -r 'keys[]' api-keys.json); do
  jq -j --arg key "$key" '.[$key]' api-keys.json | docker secret create "heinz_$key" -
done
```

   Swarm refuses to deploy if a listed secret does not exist. Remove the keys that you don't have from
   `docker-stack.yml`, both from the `bot` service and from the list at the end.

4. Deploy. Use the same command for updates, and add `--with-registry-auth` for a private image:

```shell
docker stack deploy -c docker-stack.yml heinz
docker service logs -f heinz_bot
```

The bot restarts until the database is ready, which takes about a minute on the first start.
Never run more than one replica, and stop other instances that use the same token: Telegram allows only one.

### Change an API key

Secrets can't be edited. Create a new one, switch the bot to it and make the change permanent:

```shell
printf 'new_key' | docker secret create heinz_spoon_2 -
docker service update --secret-rm heinz_spoon --secret-add source=heinz_spoon_2,target=heinz_spoon heinz_bot
docker secret rm heinz_spoon
```

Then set the new name at the end of `docker-stack.yml`, otherwise the next deployment looks for the old secret:

```yaml
secrets:
  heinz_spoon:
    external: true
    name: heinz_spoon_2
```

MySQL reads its password secrets only when it creates the database. To change a password later, first run
`ALTER USER` in the database, then replace the secret in both services.

## Used APIs

* Youtube API 
* Reddit API
* Inspirobot API
* cataas - Cat as a Service
* RSS Service from Nachrichten.at
* RSS Service from ÖAMTC
* xkcd.com
* Mittag.at API
* Urban Dictionary API
* Kachelmann-Wetter Storm/Rain/Wind - Tracking
* Google translate API
* Web image search with [ddgs](https://github.com/deedy5/ddgs)
* ZenQuotes API
* E-Control API (gas prices)
* Yahoo Finance
* Yahoo Finance API
