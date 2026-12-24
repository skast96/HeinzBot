"""JSON state that survives restarts. All access goes through one lock, as commands run concurrently."""
import json
import os
import threading
from contextlib import contextmanager
from pathlib import Path

from definitions import ROOT_DIR

STATE_DIR = Path(os.getenv("HEINZ_STATE_DIR") or Path(ROOT_DIR) / "state")
_lock = threading.Lock()


def read_state(name: str) -> dict:
    with _lock:
        return _load(name)


@contextmanager
def update_state(name: str):
    """Yields the current content and saves the changes made to it, unless an exception is raised."""
    with _lock:
        data = _load(name)
        yield data
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        temporary = STATE_DIR / f"{name}.tmp"
        temporary.write_text(json.dumps(data), encoding="utf-8")
        temporary.replace(STATE_DIR / name)


def _load(name: str) -> dict:
    try:
        return json.loads((STATE_DIR / name).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
