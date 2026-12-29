"""Unified filesystem paths for both source/dev runs and packaged PyInstaller builds.

When running from a frozen standalone executable (``sys.frozen``):
- Read-only bundled assets (``web/``) are loaded from ``sys._MEIPASS``.
- Writable user data (``models/``, ``submissions/``) is stored in a persistent
  OS app-data folder (e.g. ``%LOCALAPPDATA%\\BackscatterCleaner`` on Windows) so
  upgrading the app never forces re-downloading the 208 MB LaMa AI model.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


APP_DIR_NAME = "Girgir"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"))


def get_bundle_root() -> Path:
    """Root directory containing bundled read-only resources like ``web/``."""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS"))
    return Path(__file__).resolve().parents[2]


def get_data_root() -> Path:
    """Persistent writable root for downloaded ONNX models and local submissions."""
    override = os.environ.get("BACKSCATTER_DATA_DIR", "").strip()
    if override:
        return Path(override)

    if is_frozen():
        if sys.platform == "win32":
            base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        elif sys.platform == "darwin":
            base = Path.home() / "Library" / "Application Support"
        else:
            base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
        return base / APP_DIR_NAME

    return Path(__file__).resolve().parents[2]


def get_web_dir() -> Path:
    return get_bundle_root() / "web"


def get_bundled_models_dir() -> Path:
    return get_bundle_root() / "bundled_models"


def get_models_dir() -> Path:
    return get_data_root() / "models"


def get_submissions_dir() -> Path:
    return get_data_root() / "submissions"
