from unittest.mock import MagicMock

from negpy.infrastructure.storage.repository import StorageRepository
from negpy.services.assets import rolls
from negpy.services.assets.migrations.film_registration import migrate_clear_startup_film_marks
from negpy.services.film.registration import is_registered, mark_registered


def _repo() -> MagicMock:
    repo = MagicMock(spec=StorageRepository)
    store: dict = {}
    repo.get_global_setting.side_effect = lambda key, default=None: store.get(key, default)
    repo.save_global_setting.side_effect = lambda key, value: store.__setitem__(key, value)
    return repo


def _startup_marked(repo, path: str) -> str:
    roll_id = rolls.recognize_folder(repo, path)
    entry = rolls.roll_for_id(repo, roll_id)
    rolls.set_registration(repo, roll_id, {"at": entry["created_at"], "skipped": True, "fridge_film_id": ""})
    return roll_id


def test_rolls_marked_at_startup_ask_again_and_answers_stay():
    repo = _repo()
    old = _startup_marked(repo, "/scans/old")
    answered = rolls.recognize_folder(repo, "/scans/answered")
    mark_registered(repo, answered, skipped=True)
    repo.save_global_setting("film_registration_v1", True)

    migrate_clear_startup_film_marks(repo)

    assert not is_registered(repo, old)
    assert is_registered(repo, answered)
    assert repo.get_global_setting("film_registration_v2") is True


def test_a_store_never_marked_is_left_alone():
    repo = _repo()
    roll_id = _startup_marked(repo, "/scans/a")
    migrate_clear_startup_film_marks(repo)
    assert is_registered(repo, roll_id), "without the earlier build's flag no mark is its"


def test_it_runs_once():
    repo = _repo()
    repo.save_global_setting("film_registration_v1", True)
    migrate_clear_startup_film_marks(repo)
    roll_id = _startup_marked(repo, "/scans/later")
    migrate_clear_startup_film_marks(repo)
    assert is_registered(repo, roll_id)
