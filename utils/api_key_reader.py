import logging
import os
from pathlib import Path

SECRET_DIRECTORY = Path("/run/secrets")
SECRET_PREFIX = "heinz_"
VARIABLE_PREFIX = "HEINZ_KEY_"


def read_key(key_name: str) -> str:
    """Reads the Docker secret heinz_<key>, otherwise the variable HEINZ_KEY_<KEY>, e.g. from the .env file."""
    path = SECRET_DIRECTORY / f"{SECRET_PREFIX}{key_name}"
    if path.is_file():
        return path.read_text(encoding="utf-8").strip()
    value = os.getenv(VARIABLE_PREFIX + key_name.upper().replace("-", "_"))
    if not value:
        logging.getLogger("BotLogger").warning("API key '%s' not found", key_name)
        return ""
    return value


def read_all_secret_values() -> [str]:
    """Everything that must not appear in the logs."""
    values = [path.read_text(encoding="utf-8").strip() for path in SECRET_DIRECTORY.glob(f"{SECRET_PREFIX}*")]
    values += [value for name, value in os.environ.items() if name.startswith(VARIABLE_PREFIX)]
    values.append(read_env_secret("MYSQL_PASSWORD"))
    return [value for value in values if value]


def read_env_secret(name: str) -> str | None:
    """Reads a secret from the file named in the variable <name>_FILE, otherwise from the variable <name>."""
    path = os.getenv(f"{name}_FILE")
    if path:
        return Path(path).read_text(encoding="utf-8").strip()
    return os.getenv(name)
