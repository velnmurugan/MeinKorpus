"""Where MeinKorpus keeps its data. Everything lives in one folder the user owns.

Default:
  Windows: %APPDATA%\\MeinKorpus
  macOS:   ~/Library/Application Support/MeinKorpus
  Linux:   ~/.local/share/MeinKorpus

Override with the MEINKORPUS_HOME environment variable (useful for portable
installs or keeping the library on an external drive).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from meinkorpus import APP_NAME


def data_dir() -> Path:
    override = os.environ.get("MEINKORPUS_HOME") or os.environ.get("PAPERDESK_HOME")
    if override:
        base = Path(override).expanduser()
    elif sys.platform.startswith("win"):
        base = Path(os.environ.get("APPDATA", Path.home())) / APP_NAME
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support" / APP_NAME
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / APP_NAME
    if not base.exists():
        _migrate_legacy(base)
    base.mkdir(parents=True, exist_ok=True)
    return base


def _migrate_legacy(new_base: Path) -> None:
    """First start after the rename: move an existing PaperDesk data folder to MeinKorpus."""
    import shutil
    legacy = new_base.parent / "PaperDesk"
    if legacy.exists() and legacy.is_dir():
        try:
            shutil.move(str(legacy), str(new_base))
        except OSError:
            pass
    old_db = new_base / "paperdesk.sqlite3"
    if old_db.exists() and not (new_base / "meinkorpus.sqlite3").exists():
        for suf in ("", "-wal", "-shm"):
            src = new_base / f"paperdesk.sqlite3{suf}"
            if src.exists():
                src.rename(new_base / f"meinkorpus.sqlite3{suf}")


def library_dir() -> Path:
    d = data_dir() / "library"
    d.mkdir(parents=True, exist_ok=True)
    return d


def db_path() -> Path:
    d = data_dir()
    new = d / "meinkorpus.sqlite3"
    old = d / "paperdesk.sqlite3"
    if old.exists() and not new.exists():
        for suf in ("", "-wal", "-shm"):
            src = d / f"paperdesk.sqlite3{suf}"
            if src.exists():
                src.rename(d / f"meinkorpus.sqlite3{suf}")
    return new
