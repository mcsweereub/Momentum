"""Where things are. Everything can be overridden with environment variables."""

from __future__ import annotations

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def data_dir() -> Path:
    d = Path(os.environ.get("MOMENTUM_DATA_DIR") or REPO_ROOT / ".momentum_data")
    d.mkdir(parents=True, exist_ok=True)
    return d


def default_db_path() -> Path:
    return data_dir() / "momentum.sqlite3"


def default_phone_dir() -> Path:
    return Path(os.environ.get("MOMENTUM_PHONE_STATIC") or REPO_ROOT / "ui" / "dist-phone")


def default_static_dir() -> Path:
    return Path(os.environ.get("MOMENTUM_GUI_STATIC") or REPO_ROOT / "ui" / "dist")
