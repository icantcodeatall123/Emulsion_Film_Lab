"""One-time removal of the skipped registration that an earlier build put on every roll at startup.

The Roll Film sheet asks once per roll, on the first open of a roll with no registration, so a roll
scanned and printed before the sheet existed asks too. That earlier build marked each such roll as
answered, with its `at` set to the roll's `created_at`; an answer the user gave carries the time of
the answer. Runs once (a done flag) and never raises into app startup.
"""

from negpy.kernel.system.logging import get_logger
from negpy.services.assets import rolls

logger = get_logger(__name__)

_MARKED_FLAG = "film_registration_v1"
_DONE_FLAG = "film_registration_v2"


def _startup_mark(entry: dict) -> bool:
    record = entry.get(rolls.REGISTRATION_KEY)
    return (
        isinstance(record, dict)
        and record.get("skipped") is True
        and not record.get("fridge_film_id")
        and float(record.get("at") or 0.0) == float(entry.get("created_at") or 0.0)
    )


def migrate_clear_startup_film_marks(repo) -> None:
    if repo.get_global_setting(_DONE_FLAG):
        return
    try:
        if repo.get_global_setting(_MARKED_FLAG):
            store = rolls._read(repo)
            for entry in store.values():
                if isinstance(entry, dict) and _startup_mark(entry):
                    del entry[rolls.REGISTRATION_KEY]
            rolls._write(repo, store)
        repo.save_global_setting(_DONE_FLAG, True)
    except Exception:
        logger.exception("film registration migration failed; continuing without it")
