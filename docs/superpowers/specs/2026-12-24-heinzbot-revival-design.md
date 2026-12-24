# HeinzBot revival: design

Status: approved 2026-12-24

## Intent

HeinzBot has been neglected since 2021 and cannot start on current packages. This is a Christmas present:
get it running again on current stable versions and make it deployable to Docker Swarm with its keys in secrets.

One problem from real use drives the main technical choice: one slow command made everybody else wait.

## Goals

- The bot starts and its commands work on current stable versions of Python and every library.
- A slow command never delays another user's command.
- The bot deploys with `docker stack deploy`, with all credentials in Swarm secrets.
- The fork contains upstream's (`ju135/HeinzBot`) work up to June 2024.
- Dependencies are managed in `pyproject.toml`.

## Non-goals

- No new commands, no ORM, no webhook mode, no automatic deployment.
  (A CI pipeline that tests the bot and publishes the image was added later on request.)
- No change to the bot's texts, humour, command names or daily job times, beyond what this document names.
- No migration of an old database. We assume an empty one, and empty state files:
  chats subscribe again with `/start`.

## Anti-goals

- A bot that is async on paper but still blocks, because slow calls run on the event loop.
- Concurrency that mixes up users: one person's image, voice file or saved state reaching another.
- Credentials in the image, the repository or the logs.

## Approaches considered

- **A. Real async port (chosen by the user).** Handlers become `async def`, and blocking calls run in worker
  threads. Biggest diff, but it fixes the waiting problem and follows the library's own documentation.
- **B. Compatibility layer.** Old handlers run in threads behind an imitation of the v13 API. Small diff, but the
  project would own a copy of a dead API.
- **C. Pin python-telegram-bot v13.** Least work, but not current, and that release line gets no fixes.

## Starting point

Merge `ju135/HeinzBot` `master` into the fork as a real merge commit. Six files conflict: `docker-compose.yml`,
`requirements.txt`, `modules/abstract_module.py`, `modules/database_bot.py`, `modules/reddit_bot.py` and
`repository/database.py`. Upstream's version wins unless the fork has a fix upstream lacks.
The fork's `release_17_03_2021` branch differs from upstream in `modules/google_bot.py`: it stops the bot sending
a chat message for every failed search result. Keep that behaviour.

## Bot design

### Structure
Keep the current structure: one file per command group in `modules/`, automatic loading, and the existing decorators
(`register_module`, `register_command`, `run_daily`, `send_action`, `log_errors`, `members_only` and so on).
The decorators wrap async functions. `Updater`/`Dispatcher` become `Application`, `Filters` becomes `filters`,
and job data moves to the current `JobQueue` API.

### Concurrency
- python-telegram-bot processes updates one by one by default, even with async handlers.
  Enable `concurrent_updates` on the application builder.
- Run every blocking call (HTTP through `requests`, PRAW, gTTS, MySQL, yfinance, chart rendering, Google client,
  feed parsing, file-backed state) through `asyncio.to_thread`.
- Every outbound HTTP call gets a timeout. Today none has one, so a dead service can hang a command forever.
- Remove shared mutable state that concurrency would break:
  - `Database` keeps one connection on the singleton. Each operation opens its own connection.
  - Charts and voice messages are written to fixed or colliding file names. Use in-memory buffers.
  - The JSON state files are read, changed and written back. Guard this with a lock and replace files atomically.
  - `coffee_bot` keeps the current invitation in one global. Track it per message.
- Chart rendering uses matplotlib, which is not thread-safe. Allow one render at a time.
- The separate `schedule` thread for log clean-up becomes a daily `JobQueue` job. The `schedule` package goes away.

### Errors
- A failing external service produces the existing "something went wrong" reply and a log entry, never silence.
- One module that fails to load, or whose key is missing, must not stop the rest of the bot.
  A missing Telegram token or an unreachable database at startup is fatal: exit with a clear message.
- Logs go to stdout as well as to the file, so `docker service logs` works. `/log` keeps using the file.
- HTTP client logging must not print the Telegram token, which is part of the API URL.

### Commands that change
| Command | Change | Reason |
|---|---|---|
| `/image`, `/gif` | Google Custom Search replaced by the keyless `ddgs` package; `google_key` and `google_cx` go away | Google shuts the API down on January 1, 2027. Tested on 2026-12-24: images work, and appending "gif" and keeping `.gif` URLs returned 35 of 35 GIFs for three searches |
| `/cat` | `/c/gif` becomes `/cat/gif`, with text `/cat/gif/says/<text>` | Old URL returns 404 |
| `/voicegame` | Quotes come from ZenQuotes | Forismatic timed out twice |
| `/forecast` | Removed, with Selenium, geckodriver and Firefox | Upstream disabled it in 2021, and it is the only user of a browser |
| `/radar`, `/tracking`, `/wind` | Kept, with a clear reply when Kachelmann refuses the request | HTTP 403 from the sandbox, possibly only its address |
| `/log` | Restricted to the members in `constants/members.py` | Help text says "authorized users", but today anyone can download the logs |
| `/remindme` | Reminders that fell due while the bot was down are sent late at startup | Upstream deletes them unsent, and every deployment causes a short gap |
| `/traffic` | ÖAMTC still sent when Life Radio fails | Life Radio's API answered 301 without data |

Any other service found dead during the port gets a small fix if one exists, otherwise the normal error reply.
No further commands are removed and no further providers swapped.

The "I just restarted" message still goes to subscribers, but only after the token and database checks pass.

`ddgs` is an unofficial client and may break when search engines change. That is accepted for a keyless search.

### Time zone
The container runs with `TZ=Europe/Vienna`. Reminders compare Vienna times with the local clock and are wrong in a
UTC container. Daily jobs keep their documented UTC times.

## Packaging

- `pyproject.toml` declares Python 3.14 or newer, runtime dependencies and a `dev` group with the test tools.
  It is an application, not an installable package.
- `uv.lock` pins exact versions. `requirements.txt` is deleted.
- `bs4` becomes `beautifulsoup4`. Remove dependencies nothing imports any more.
- All dependencies resolve on Python 3.14 with prebuilt wheels (checked 2026-12-24).
- `debug.py` and `debug.sh` pin a 2020 PyCharm debugger. Delete them and simplify the development compose file.

## Configuration and secrets

`read_key` stays the single way to read keys, and `AbstractModule.get_api_key` calls it. Lookup order:

1. `/run/secrets/heinz_<key>`, one Swarm secret per key (changed on request, first planned as one JSON secret)
2. the variable `HEINZ_KEY_<KEY>`, for local use in `.env` (replaces `api-keys.json`, on request)

Database credentials: `MYSQL_PASSWORD_FILE` if set, otherwise `MYSQL_PASSWORD`. Host, user and database name are not
secret and remain environment variables.

Swarm secrets, all external and created by the operator:

| Secret | Used by |
|---|---|
| `heinz_<key>`, e.g. `heinz_telegram` | bot |
| `heinz_db_password` | bot and MySQL |
| `heinz_db_root_password` | MySQL |

Swarm secrets cannot be edited. The README explains rotation: create a new secret, update the service, delete the old.

## Container and deployment

- `Dockerfile`: `python:3.14-slim`, dependencies installed with uv from the lock file, non-root user with UID 1000.
  `.dockerignore` excludes `api-keys.json`, `.env`, `.git`, logs and state.
- State files move out of the source folder to a directory set by an environment variable (default: a git-ignored
  folder in the project), so they fit on a volume.
- `docker-stack.yml`:
  - bot: exactly one replica, because Telegram allows one polling client per token. Updates stop the old task before
    starting the new one. It restarts on failure, which also covers MySQL starting more slowly than the bot.
  - MySQL 8.4 LTS with a health check, using the `_FILE` variables for its passwords, reachable only on a private
    overlay network, with no published port.
  - named volumes for state, logs and MySQL data. These are local to a node, so both services are pinned to one node
    by a label.
  - image name taken from a variable, because Swarm does not build images.
- `docker-compose.yml` stays for running locally with `.env`, with the same image and MySQL version.
- README: rewritten setup, configuration, module examples (async) and Swarm deployment.

## Verification

- Automated tests: every module loads and registers its commands; key and password lookup, including a missing key;
  state files under concurrent writes; a slow handler does not delay another one; pure helper functions.
- The image builds, and the stack deploys on a real single-node Swarm with dummy secrets. The bot must read its secrets,
  create its tables and get as far as Telegram rejecting the dummy token.
- Live calls to the keyless services.
- Not covered: real Telegram replies and services that need the user's keys. The user checks those with their token.

## Left to the builder

Exact file layout for helpers, HTTP timeout values, test tooling, the order of module ports, and log format.
