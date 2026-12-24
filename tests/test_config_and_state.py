import logging
from concurrent.futures import ThreadPoolExecutor

import heinz_bot
from utils import api_key_reader, state


def test_secret_wins_over_variable(secret, monkeypatch):
    monkeypatch.setenv("HEINZ_KEY_REDDIT_CLIENT_ID", "variable")
    assert api_key_reader.read_key("reddit-client-id") == "variable"
    secret("heinz_reddit-client-id", "secret\n")
    assert api_key_reader.read_key("reddit-client-id") == "secret"


def test_missing_key_gives_empty_string():
    assert api_key_reader.read_key("nope") == ""


def test_password_file_beats_variable(tmp_path, monkeypatch):
    monkeypatch.setenv("MYSQL_PASSWORD", "plain")
    monkeypatch.delenv("MYSQL_PASSWORD_FILE", raising=False)
    assert api_key_reader.read_env_secret("MYSQL_PASSWORD") == "plain"
    (tmp_path / "pw").write_text("from file\n")
    monkeypatch.setenv("MYSQL_PASSWORD_FILE", str(tmp_path / "pw"))
    assert api_key_reader.read_env_secret("MYSQL_PASSWORD") == "from file"


def test_concurrent_state_updates_lose_nothing():
    def add(number):
        with state.update_state("numbers.json") as data:
            data[str(number)] = number

    with ThreadPoolExecutor(16) as pool:
        list(pool.map(add, range(200)))
    assert len(state.read_state("numbers.json")) == 200


def test_failed_update_keeps_old_state():
    with state.update_state("x.json") as data:
        data["a"] = 1
    try:
        with state.update_state("x.json") as data:
            data["a"] = 2
            raise ValueError
    except ValueError:
        pass
    assert state.read_state("x.json") == {"a": 1}


def test_logs_never_contain_secrets(secret, monkeypatch):
    secret("heinz_telegram", "123:token-value")
    monkeypatch.setenv("HEINZ_KEY_SPOON", "spoon-key")
    monkeypatch.setenv("MYSQL_PASSWORD", "db-pass-word")
    formatter = heinz_bot.RedactingFormatter("%(message)s")
    record = logging.LogRecord("x", logging.INFO, "", 0,
                               "https://api.telegram.org/bot123:token-value/getMe db-pass-word spoon-key", None, None)
    assert formatter.format(record) == "https://api.telegram.org/bot***/getMe *** ***"
