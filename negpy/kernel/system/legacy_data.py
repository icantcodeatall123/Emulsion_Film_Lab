"""First start under the Emulsion Film Lab name: copy the data a NegPy install left behind."""

import json
import logging
import os
import shutil
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

LEGACY_DIR_NAME = "NegPy"
_EDITS = "edits.db"
_SETTINGS = "settings.db"
_FILES = ("override.toml",)
# Not the cache, the log or the exported pictures: the first two are rebuilt, the last stay where they are.
_DIRECTORIES = ("presets", "gear", "icc", "crosstalk", "sensor", "flatfield", "contact_sheets")

# A second start waits this long for the first one's import; a lock older than _STALE_LOCK is a crash's.
_LOCK_WAIT = 120.0
_STALE_LOCK = 600.0


def _copy_database(source: Path, target: Path) -> None:
    # The backup API reads a consistent snapshot, also while the old app has the file open.
    # as_uri escapes the characters ("#", "?", "%") that would cut the path short in a SQLite URI.
    # A database with no write-ahead log is read as immutable: a plain read-only open of a
    # WAL-mode database writes -shm and -wal files beside it, and the old folder stays as it is.
    wal = source.with_name(source.name + "-wal")
    mode = "mode=ro" if wal.exists() and wal.stat().st_size else "mode=ro&immutable=1"
    with closing(sqlite3.connect(f"{source.resolve().as_uri()}?{mode}", uri=True)) as src, closing(sqlite3.connect(target)) as dst:
        src.backup(dst)


def legacy_folder(target: Path) -> Optional[Path]:
    """The NegPy data folder to import from: the one its Windows record names, else the one beside `target`."""
    record = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / LEGACY_DIR_NAME / "data-location.json"
    try:
        data = json.loads(record.read_text(encoding="utf-8"))
        name = data.get("directory") if isinstance(data, dict) else None
        if isinstance(name, str) and name:
            recorded = Path(name) if Path(name).is_absolute() else record.parent / name
            if (recorded / _EDITS).is_file():
                return recorded
    except (OSError, ValueError):
        pass
    beside = target.parent / LEGACY_DIR_NAME
    return beside if (beside / _EDITS).is_file() else None


def _acquire(lock: Path) -> bool:
    """Take the import lock. False when another start held it, and by now has finished its import."""
    deadline = time.monotonic() + _LOCK_WAIT
    while True:
        try:
            os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            return True
        except FileExistsError:
            try:
                if time.time() - lock.stat().st_mtime > _STALE_LOCK:
                    lock.unlink(missing_ok=True)
                    continue
            except OSError:
                continue
            if time.monotonic() > deadline:
                return False
            time.sleep(0.2)


def import_legacy_data(target: Path, source: Optional[Path] = None) -> bool:
    """Copy the edits, settings, gear and presets of a NegPy data folder into `target`.

    Runs only while `target` holds no edits database, and leaves the old folder as it is.
    Returns whether the edits were copied.
    """
    if (target / _EDITS).exists():
        return False
    source = source or legacy_folder(target)
    if source is None or not (source / _EDITS).is_file():
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    lock = target.with_name(target.name + ".import.lock")
    if not _acquire(lock):
        return False
    staging = target.with_name(f"{target.name}.importing-{os.getpid()}")
    try:
        if (target / _EDITS).exists():  # another start imported while this one waited for the lock
            return False
        shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir(parents=True)
        # The edits first: without them there is nothing to import, and the next start tries again.
        _copy_database(source / _EDITS, staging / _EDITS)
        staged = []
        for name in (*_DIRECTORIES, *_FILES, _SETTINGS):
            try:
                if name == _SETTINGS and (source / name).is_file():
                    _copy_database(source / name, staging / name)
                elif (source / name).is_dir():
                    shutil.copytree(source / name, staging / name)
                elif (source / name).is_file():
                    shutil.copy2(source / name, staging / name)
                else:
                    continue
                staged.append(name)
            except (OSError, sqlite3.Error) as error:
                logger.warning("Could not import %s from %s: %s", name, source, error)
        target.mkdir(parents=True, exist_ok=True)
        # The edits database goes last: its presence is what marks the import as done.
        for name in (*staged, _EDITS):
            if not (target / name).exists():
                os.replace(staging / name, target / name)
    except (OSError, sqlite3.Error) as error:
        logger.warning("Could not import the data in %s: %s", source, error)
        return False
    finally:
        shutil.rmtree(staging, ignore_errors=True)
        lock.unlink(missing_ok=True)
    logger.info("Imported the data in %s into %s", source, target)
    return True
