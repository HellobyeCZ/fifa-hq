"""Local config: data folder, PIN and port. Created on first run."""
import json
import os
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = ROOT / "static"
DATA_DIR = Path(os.environ["FIFA_HQ_DATA"]).resolve() if os.environ.get("FIFA_HQ_DATA") else ROOT / "data"
CLIPS_DIR = DATA_DIR / "clips"
DB_PATH = DATA_DIR / "fifa.db"
CONFIG_PATH = DATA_DIR / "config.json"

DEFAULTS = {"pin": "", "port": 8000}


def load() -> dict:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    CLIPS_DIR.mkdir(exist_ok=True)
    cfg = dict(DEFAULTS)
    if CONFIG_PATH.exists():
        cfg.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
    if not cfg.get("pin"):
        cfg["pin"] = f"{secrets.randbelow(10000):04d}"
        CONFIG_PATH.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    return cfg
