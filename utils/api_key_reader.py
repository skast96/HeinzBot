import json
import logging
import os
from pathlib import Path

from definitions import ROOT_DIR

KEY_FILE = Path(ROOT_DIR) / "api-keys.json"
SECRET_DIRECTORY = Path("/run/secrets")
SECRET_PREFIX = "heinz_"


def read_all_keys() -> dict:
    """Reads api-keys.json and the Docker secrets named heinz_<key>. The secrets take precedence."""
    keys = json.loads(KEY_FILE.read_text(encoding="utf-8")) if KEY_FILE.is_file() else {}
    for path in SECRET_DIRECTORY.glob(f"{SECRET_PREFIX}*"):
        keys[path.name.removeprefix(SECRET_PREFIX)] = path.read_text(encoding="utf-8").strip()
    return keys


def read_key(key_name) -> str:
    keys = read_all_keys()
    if key_name not in keys:
        logging.getLogger("BotLogger").warning("API key '%s' not found", key_name)
        return ""
    return keys[key_name]


def read_env_secret(name: str) -> str | None:
    """Reads a secret from the file named in the variable <name>_FILE, otherwise from the variable <name>."""
    path = os.getenv(f"{name}_FILE")
    if path:
        return Path(path).read_text(encoding="utf-8").strip()
    return os.getenv(name)
