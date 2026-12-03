"""Configuration management for the ULTRON CLI assistant."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
CONFIG_PATH = DATA_DIR / "config.json"
DB_PATH = DATA_DIR / "ultron.db"

DEFAULT_CONFIG: dict[str, Any] = {
    "ollama_host": os.environ.get("OLLAMA_HOST", "http://localhost:11434"),
    "model": "ultron",
    "city": "",
    "news_hl": "en-IN",
    "news_gl": "IN",
    "news_ceid": "IN:en",
    "market_symbols": ["^NSEI", "^BSESN", "^GSPC", "INR=X", "AAPL", "NVDA"],
    "crypto_ids": ["bitcoin", "ethereum", "solana"],
    "youtube_channel_id": "",
    "history_turns": 12,
}


def load_config(path: Path = CONFIG_PATH) -> dict[str, Any]:
    """Load config from disk, filling in any missing defaults."""
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    if path.exists():
        try:
            stored = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(stored, dict):
                cfg.update(stored)
        except (OSError, json.JSONDecodeError):
            pass
    return cfg


def save_config(cfg: dict[str, Any], path: Path = CONFIG_PATH) -> None:
    """Persist configuration JSON cleanly to disk."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
