"""Where PaperDesk keeps its data. Everything lives in one folder the user owns.

Default:
  Windows: %APPDATA%\\PaperDesk
  macOS:   ~/Library/Application Support/PaperDesk
  Linux:   ~/.local/share/PaperDesk

Override with the PAPERDESK_HOME environment variable (useful for portable
installs or keeping the library on an external drive).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from paperdesk import APP_NAME


def data_dir() -> Path:
    override = os.environ.get("PAPERDESK_HOME")
    if override:
        base = Path(override).expanduser()
    elif sys.platform.startswith("win"):
        base = Path(os.environ.get("APPDATA", Path.home())) / APP_NAME
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support" / APP_NAME
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / APP_NAME
    base.mkdir(parents=True, exist_ok=True)
    return base


def library_dir() -> Path:
    d = data_dir() / "library"
    d.mkdir(parents=True, exist_ok=True)
    return d


def db_path() -> Path:
    return data_dir() / "paperdesk.sqlite3"
