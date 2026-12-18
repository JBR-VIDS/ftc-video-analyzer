"""App settings: which team is "us", and the folder the app watches for new videos."""
import json

from .db import DATA_DIR

FILE = DATA_DIR / "settings.json"
DEFAULT_WATCH = DATA_DIR / "inbox"


def load() -> dict:
    try:
        data = json.loads(FILE.read_text())
    except (OSError, ValueError):
        data = {}
    return {"our_team": data.get("our_team"), "watch_dir": data.get("watch_dir") or str(DEFAULT_WATCH),
            "anthropic_key": data.get("anthropic_key") or None}


def save(changes: dict) -> dict:
    data = load()
    data.update({k: v for k, v in changes.items() if k in data})
    FILE.write_text(json.dumps(data))
    try:
        FILE.chmod(0o600)  # it can hold an API key
    except OSError:
        pass
    return load()
