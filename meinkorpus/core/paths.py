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


def default_dir() -> Path:
    if sys.platform.startswith("win"):
        return Path(os.environ.get("APPDATA", Path.home())) / APP_NAME
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / APP_NAME


def pointer_file() -> Path:
    """Small file in the default folder that says where the library really lives (synced folder, USB drive …)."""
    return default_dir() / "location.txt"


def custom_location() -> Path | None:
    try:
        t = pointer_file().read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if not t:
        return None
    p = Path(t).expanduser()
    return p if p.exists() else None


def set_custom_location(path: Path | None) -> None:
    pf = pointer_file()
    pf.parent.mkdir(parents=True, exist_ok=True)
    if path is None:
        if pf.exists():
            pf.unlink()
    else:
        pf.write_text(str(Path(path).expanduser()), encoding="utf-8")


def is_custom_location() -> bool:
    return bool(os.environ.get("MEINKORPUS_HOME") or os.environ.get("PAPERDESK_HOME") or custom_location())


def data_dir() -> Path:
    override = os.environ.get("MEINKORPUS_HOME") or os.environ.get("PAPERDESK_HOME")
    custom = None if override else custom_location()
    if override:
        base = Path(override).expanduser()
    elif custom:
        base = custom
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


def move_library(dest: Path, progress=None) -> Path:
    """Copy the database and the PDF folder to `dest` and point future starts there. Returns the new data dir."""
    import shutil
    src = data_dir()
    dest = Path(dest).expanduser()
    dest.mkdir(parents=True, exist_ok=True)
    items = [p for p in src.iterdir() if p.name not in ("location.txt",) and not p.name.endswith(("-wal", "-shm"))]
    for i, item in enumerate(items):
        if progress:
            progress(i, len(items), item.name)
        target = dest / item.name
        if item.is_dir():
            shutil.copytree(item, target, dirs_exist_ok=True)
        else:
            shutil.copy2(item, target)
    set_custom_location(dest)
    return dest
