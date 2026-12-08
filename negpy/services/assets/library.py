"""The library is the filesystem: roots are folders on disk, and a search is a walk.

There is no index database. An index would have to be kept true against a tree the
user reorganizes outside Emulsion Film Lab, and it would buy less than it looks: the metadata
worth searching lives in the edits (joined by path, see
``StorageRepository.load_settings_by_path``), not in the files, so a walk only has to
supply name, path and date — which ``os.stat`` already gives it. A walk cannot go
stale, needs no reindex action and no cache to clear.

ponytail: the per-session walk cache below is the whole optimization. If a real
archive ever measures slow on the first search, the upgrade is a path-keyed table of
these same stat rows — not a different search.
"""

from __future__ import annotations

import os
from typing import Any, Callable, Iterator, Optional

from negpy.infrastructure.loaders.constants import SUPPORTED_RAW_EXTENSIONS, is_hidden_path, is_ir_sidecar_path
from negpy.services.assets.search import Term, facts_for, match


def _is_image(name: str) -> bool:
    return name.lower().endswith(tuple(SUPPORTED_RAW_EXTENSIONS))


def folder_label(path: str) -> str:
    return os.path.basename(path.rstrip(os.sep)) or path


def folder_counts(path: str) -> tuple[int, int]:
    """(images, subfolders) directly inside a folder — one readdir, nothing opened.

    What a file manager reads to label a row, and the reason browsing a library is
    free: the expensive pass (hashing, thumbnails) only runs on an accepted load.
    """
    images = subfolders = 0
    try:
        for entry in os.scandir(path):
            if is_hidden_path(entry.name):
                continue
            if entry.is_dir():
                subfolders += 1
            elif _is_image(entry.name) and not is_ir_sidecar_path(entry.path):
                images += 1
    except OSError:
        return 0, 0
    return images, subfolders


def folder_image_paths(path: str) -> list[str]:
    """The images ``folder_counts`` counts, as paths."""
    try:
        return [
            entry.path
            for entry in os.scandir(path)
            if not is_hidden_path(entry.name) and not entry.is_dir() and _is_image(entry.name) and not is_ir_sidecar_path(entry.path)
        ]
    except OSError:
        return []


def iter_library_files(roots: list[str]) -> Iterator[dict[str, Any]]:
    """Walk the roots, yielding one asset-shaped dict per supported image.

    Shaped like a session asset (``name``/``path``/``mtime``) so the same
    ``facts_for`` builds facts for a walked file and a loaded frame alike.
    """
    extensions = tuple(SUPPORTED_RAW_EXTENSIONS)
    seen_roots: set[str] = set()
    for root in roots:
        real = os.path.realpath(root)
        # Nested or repeated roots would otherwise yield their overlap twice.
        if any(real == s or real.startswith(s + os.sep) for s in seen_roots):
            continue
        seen_roots.add(real)
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            for filename in filenames:
                if is_hidden_path(filename):
                    continue
                if not filename.lower().endswith(extensions):
                    continue
                path = os.path.join(dirpath, filename)
                if is_ir_sidecar_path(path):
                    continue
                try:
                    stat = os.stat(path)
                except OSError:
                    continue
                yield {"name": filename, "path": path, "mtime": stat.st_mtime, "size": stat.st_size}


def search_library(
    files: list[dict[str, Any]],
    terms: list[Term],
    configs_by_path: dict[str, Any],
    marks_by_path: Optional[dict[str, str]] = None,
    roll_configs: Optional["RollConfigs"] = None,
) -> list[str]:
    """Paths of the walked files matching every term, in walk order.

    An empty query returns nothing rather than the whole archive: a library search is
    an explicit action, and answering it with 50 000 frames is never what was meant.
    With ``roll_configs``, a file in a roll is matched against its roll's defaults too.
    """
    if not terms:
        return []
    marks = marks_by_path or {}
    hits = []
    for entry in files:
        path = entry["path"]
        mark = marks.get(path)
        asset = {**entry, "keeper": mark == "keeper", "excluded": mark == "excluded"}
        saved = configs_by_path.get(path)
        config = saved if roll_configs is None else roll_configs.config_for_path(path, saved)
        if match(terms, facts_for(asset, config, edited=saved is not None)):
            hits.append(path)
    return hits


def _path_key(path: str) -> str:
    return os.path.normcase(os.path.normpath(path))


class _RollStore:
    """A repository stand-in that serves one snapshot of the rolls store to the rolls readers."""

    def __init__(self, key: str, store: dict[str, dict]) -> None:
        self._key = key
        self._store = store

    def read_global_setting(self, key: str, default: Any = None) -> Any:
        return self._store if key == self._key else default

    get_global_setting = read_global_setting


class RollConfigs:
    """The config a frame shows in its roll, for search facts: its saved edit, or a default config
    for a frame with none, under the roll's defaults. Built from one read of the rolls store."""

    def __init__(self, store: dict[str, dict], locked_by_path: Optional[dict[str, str]] = None) -> None:
        # Imported here: rolls imports this module.
        from negpy.domain.models import WorkspaceConfig
        from negpy.services.assets import rolls

        self._rolls = rolls
        self._store = _RollStore(rolls.ROLLS_KEY, store)
        self._default = WorkspaceConfig()
        self._locked = {_path_key(path): file_hash for path, file_hash in (locked_by_path or {}).items()}
        self._folders: dict[str, tuple[str, frozenset]] = {}
        self._members: dict[str, str] = {}
        for roll_id, entry in store.items():
            if entry.get("kind") == "folder":
                if entry.get("folder_path"):
                    excluded = frozenset(_path_key(p) for p in entry.get("excluded_paths") or ())
                    self._folders.setdefault(_path_key(os.path.abspath(entry["folder_path"])), (roll_id, excluded))
            else:
                for member in entry.get("member_paths") or ():
                    self._members.setdefault(member, roll_id)
        self._folder_of: dict[str, Optional[tuple[str, frozenset]]] = {}
        self._unedited: dict[tuple, Any] = {}

    @classmethod
    def from_repo(cls, repo: Any, *, by_path: bool = False) -> "RollConfigs":
        """*by_path* finds the frames locked on a metadata card by their path, for a walk that has no hashes."""
        from negpy.services.assets import rolls

        store = rolls.saved_rolls(repo)
        locked: dict[str, str] = {}
        if by_path:
            cards = {card for card, (section, _names) in rolls.ROLL_DEFAULT_FIELDS.items() if section == "metadata"}
            for entry in store.values():
                for file_hash, locked_cards in (entry.get("frame_overrides") or {}).items():
                    if cards.intersection(locked_cards) and (path := repo.path_for_file_hash(file_hash)):
                        locked.setdefault(path, file_hash)
        return cls(store, locked)

    def home_roll(self, path: str) -> Optional[str]:
        """``rolls.home_roll`` from the snapshot: the folder roll whose folder holds *path*,
        else the first virtual roll that lists it. One folder lookup serves every file in it."""
        if not path:
            return None
        parent = os.path.dirname(path)
        if parent not in self._folder_of:
            self._folder_of[parent] = self._folders.get(_path_key(os.path.abspath(parent)))
        folder = self._folder_of[parent]
        if folder is not None and _path_key(path) not in folder[1]:
            return folder[0]
        return self._members.get(path)

    def config_for(self, roll_id: Optional[str], file_hash: str, config: Any) -> Any:
        """*config*, None for a frame with no saved edit, as roll *roll_id* resolves it. None stays None
        where the roll sets nothing. Frames with no edit and the same locks share one resolve per roll."""
        if roll_id is None:
            return config
        if config is not None:
            return self._rolls.resolve_roll_config(self._store, roll_id, file_hash, config)
        key = (roll_id, frozenset(self._rolls.frame_override_cards(self._store, roll_id, file_hash)))
        if key not in self._unedited:
            resolved = self._rolls.resolve_roll_config(self._store, roll_id, file_hash, self._default)
            self._unedited[key] = None if resolved is self._default else resolved
        return self._unedited[key]

    def config_for_path(self, path: str, config: Any) -> Any:
        """``config_for`` a walked file, which has no hash: its roll is its home roll."""
        return self.config_for(self.home_roll(path), self._locked.get(_path_key(path), ""), config)


class LibraryWalkCache:
    """One walk per session unless the user asks for a refresh.

    Held rather than re-walked so a run of searches costs one traversal; dropped
    whenever the roots change, so it can never describe a tree that is no longer
    the library.
    """

    def __init__(self) -> None:
        self._roots: tuple[str, ...] = ()
        self._files: Optional[list[dict[str, Any]]] = None

    def invalidate(self) -> None:
        self._files = None

    def files(self, roots: list[str], progress: Optional[Callable[[int], None]] = None) -> list[dict[str, Any]]:
        if self._files is not None and self._roots == tuple(roots):
            return self._files
        walked: list[dict[str, Any]] = []
        for entry in iter_library_files(roots):
            walked.append(entry)
            if progress and len(walked) % 500 == 0:
                progress(len(walked))
        self._roots = tuple(roots)
        self._files = walked
        return walked
