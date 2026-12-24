import json
import logging
import os
from pathlib import Path

from definitions import ROOT_DIR

# The first existing file is used: the Docker Swarm secret, otherwise the local file
KEY_FILES = (Path("/run/secrets/heinz_api_keys"), Path(ROOT_DIR) / "api-keys.json")


def read_all_keys() -> dict:
    for path in KEY_FILES:
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8"))
    return {}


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
