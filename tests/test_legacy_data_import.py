"""The first start under the Emulsion Film Lab name copies the data of a NegPy folder beside it."""

import json
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path

import pytest

from negpy.desktop import startup
from negpy.kernel.system import legacy_data
from negpy.kernel.system.legacy_data import import_legacy_data


def _database(path: Path, value: str) -> None:
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE t (v TEXT)")
        db.execute("INSERT INTO t VALUES (?)", (value,))
        db.commit()


def _value(path: Path) -> str:
    with closing(sqlite3.connect(path)) as db:
        return db.execute("SELECT v FROM t").fetchone()[0]


@pytest.fixture(autouse=True)
def _no_recorded_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))


@pytest.fixture
def legacy(tmp_path) -> Path:
    source = tmp_path / "NegPy"
    (source / "gear").mkdir(parents=True)
    (source / "presets" / "metadata").mkdir(parents=True)
    (source / "cache").mkdir()
    (source / "export").mkdir()
    _database(source / "edits.db", "edits")
    _database(source / "settings.db", "settings")
    (source / "gear" / "cameras.json").write_text("[]", encoding="utf-8")
    (source / "presets" / "metadata" / "trip.json").write_text("{}", encoding="utf-8")
    (source / "override.toml").write_text("# override", encoding="utf-8")
    (source / "cache" / "thumb.bin").write_bytes(b"x")
    (source / "export" / "print.jpg").write_bytes(b"x")
    (source / "negpy.log").write_text("log", encoding="utf-8")
    return source


def test_it_copies_the_edits_settings_gear_and_presets(legacy, tmp_path):
    target = tmp_path / "Emulsion Film Lab"

    assert import_legacy_data(target)

    assert _value(target / "edits.db") == "edits"
    assert _value(target / "settings.db") == "settings"
    assert (target / "gear" / "cameras.json").read_text(encoding="utf-8") == "[]"
    assert (target / "presets" / "metadata" / "trip.json").is_file()
    assert (target / "override.toml").is_file()


def test_it_leaves_the_cache_the_exports_and_the_log(legacy, tmp_path):
    target = tmp_path / "Emulsion Film Lab"
    import_legacy_data(target)
    assert not (target / "cache").exists()
    assert not (target / "export").exists()
    assert not (target / "negpy.log").exists()


def test_the_old_folder_stays_as_it_is(legacy, tmp_path):
    before = sorted(p.relative_to(legacy).as_posix() for p in legacy.rglob("*"))
    import_legacy_data(tmp_path / "Emulsion Film Lab")
    assert sorted(p.relative_to(legacy).as_posix() for p in legacy.rglob("*")) == before
    assert _value(legacy / "edits.db") == "edits"


def test_a_write_ahead_database_is_read_without_a_file_written_beside_it(tmp_path):
    source = tmp_path / "NegPy"
    source.mkdir()
    with closing(sqlite3.connect(source / "edits.db")) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE t (v TEXT)")
        db.execute("INSERT INTO t VALUES ('edits')")
        db.commit()
    before = sorted(p.name for p in source.iterdir())

    assert import_legacy_data(tmp_path / "Emulsion Film Lab")

    assert sorted(p.name for p in source.iterdir()) == before == ["edits.db"]
    assert _value(tmp_path / "Emulsion Film Lab" / "edits.db") == "edits"


def test_rows_still_in_the_write_ahead_log_of_an_open_database_are_copied(tmp_path):
    source = tmp_path / "NegPy"
    source.mkdir()
    with closing(sqlite3.connect(source / "edits.db")) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA wal_autocheckpoint=0")
        db.execute("CREATE TABLE t (v TEXT)")
        db.execute("INSERT INTO t VALUES ('in the log')")
        db.commit()
        assert (source / "edits.db-wal").stat().st_size > 0

        assert import_legacy_data(tmp_path / "Emulsion Film Lab")

    assert _value(tmp_path / "Emulsion Film Lab" / "edits.db") == "in the log"


def test_it_runs_once(legacy, tmp_path):
    target = tmp_path / "Emulsion Film Lab"
    import_legacy_data(target)
    _database(tmp_path / "newer.db", "newer")
    (target / "edits.db").write_bytes((tmp_path / "newer.db").read_bytes())

    assert not import_legacy_data(target)
    assert _value(target / "edits.db") == "newer"


def test_a_folder_that_already_holds_gear_keeps_it(legacy, tmp_path):
    target = tmp_path / "Emulsion Film Lab"
    (target / "gear").mkdir(parents=True)
    (target / "gear" / "cameras.json").write_text("[1]", encoding="utf-8")

    assert import_legacy_data(target)

    assert (target / "gear" / "cameras.json").read_text(encoding="utf-8") == "[1]"
    assert _value(target / "edits.db") == "edits"


def test_without_an_old_folder_nothing_happens(tmp_path):
    target = tmp_path / "Emulsion Film Lab"
    assert not import_legacy_data(target)
    assert not target.exists()


def test_no_staging_folder_is_left_behind(legacy, tmp_path):
    import_legacy_data(tmp_path / "Emulsion Film Lab")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["Emulsion Film Lab", "NegPy"]


def test_a_path_with_a_hash_sign_imports_the_real_database(tmp_path):
    base = tmp_path / "C# stuff"
    (base / "NegPy").mkdir(parents=True)
    _database(base / "NegPy" / "edits.db", "edits")
    target = base / "Emulsion Film Lab"

    assert import_legacy_data(target)

    assert _value(target / "edits.db") == "edits"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["C# stuff"]


def test_a_damaged_settings_database_does_not_stop_the_edits(legacy, tmp_path):
    (legacy / "settings.db").write_bytes(b"this is not a database, " * 64)
    target = tmp_path / "Emulsion Film Lab"

    assert import_legacy_data(target)

    assert _value(target / "edits.db") == "edits"
    assert (target / "gear" / "cameras.json").is_file()
    assert not (target / "settings.db").exists()


def test_edits_that_cannot_be_copied_leave_nothing_so_the_next_start_tries_again(legacy, tmp_path):
    (legacy / "edits.db").write_bytes(b"this is not a database, " * 64)
    target = tmp_path / "Emulsion Film Lab"

    assert not import_legacy_data(target)

    assert not (target / "edits.db").exists()
    assert not (target / "gear").exists()


def test_the_folder_the_old_app_recorded_is_the_source(tmp_path, monkeypatch):
    chosen = tmp_path / "elsewhere" / "data"
    chosen.mkdir(parents=True)
    _database(chosen / "edits.db", "chosen")
    record = tmp_path / "local" / "NegPy"
    record.mkdir(parents=True)
    (record / "data-location.json").write_text(json.dumps({"version": 2, "directory": str(chosen)}), encoding="utf-8")
    target = tmp_path / "Emulsion Film Lab"

    assert import_legacy_data(target)

    assert _value(target / "edits.db") == "chosen"


def test_a_lock_left_by_a_crash_does_not_block_the_import(legacy, tmp_path):
    target = tmp_path / "Emulsion Film Lab"
    lock = tmp_path / "Emulsion Film Lab.import.lock"
    lock.write_text("", encoding="utf-8")
    old = time.time() - 3600
    os.utime(lock, (old, old))

    assert import_legacy_data(target)

    assert not lock.exists()


def test_a_second_start_waits_and_finds_the_import_done(legacy, tmp_path, monkeypatch):
    target = tmp_path / "Emulsion Film Lab"
    lock = tmp_path / "Emulsion Film Lab.import.lock"
    lock.write_text("", encoding="utf-8")

    def first_start_finishes(_seconds):
        target.mkdir(exist_ok=True)
        _database(target / "edits.db", "first")
        lock.unlink()

    monkeypatch.setattr(legacy_data.time, "sleep", first_start_finishes)

    assert not import_legacy_data(target)

    assert _value(target / "edits.db") == "first"


def test_startup_imports_into_the_default_folder(legacy, tmp_path, monkeypatch):
    target = tmp_path / "Emulsion Film Lab"
    monkeypatch.delenv("NEGPY_USER_DIR", raising=False)
    monkeypatch.setattr(startup, "get_default_user_dir", lambda: str(target))

    startup._import_legacy_data()

    assert (target / "edits.db").is_file()


def test_startup_leaves_a_development_folder_alone(legacy, tmp_path, monkeypatch):
    target = tmp_path / "Emulsion Film Lab"
    monkeypatch.setenv("NEGPY_USER_DIR", str(target))
    monkeypatch.setattr(startup, "get_default_user_dir", lambda: str(target))

    startup._import_legacy_data()

    assert not target.exists()
