"""Preferences > Keep Cards Open: every card and fold stays open, with no chevron. Read once at start,
before the panels build, so a change applies after a restart."""

ALWAYS_OPEN_KEY = "cards_always_open"

_always_open = False


def always_open() -> bool:
    return _always_open


def set_always_open(on: bool) -> None:
    global _always_open
    _always_open = bool(on)


def load(repo) -> None:
    set_always_open(bool(repo.get_global_setting(ALWAYS_OPEN_KEY, False)))
