"""Frames that Prepare Roll processed ahead of a click: a plain frame's decoded preview and its
dust and IR repairs, on disk in the cache folder.

An entry holds exactly the arrays the skipped work returns, so a prepared frame renders the same
pixels as one opened cold. Arrays are stored without pickling; an entry whose metadata holds
anything other than arrays, numbers, strings and lists of those is not stored. The key folds in
the app and render versions, so a new build never reads an older build's arrays. The oldest
entries go once the folder passes its size cap.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Hashable, Optional

import numpy as np

from negpy.kernel.system.logging import get_logger

logger = get_logger(__name__)

PREPARED_DIR = "prepared"
MAX_BYTES = 4 * 1024**3
_SUFFIX = ".npz"
_ARRAY = "a_"
_JSON = "__json__"


def _store_version() -> str:
    from negpy.features.exposure.normalization import BOUNDS_VERSION
    from negpy.kernel.system.version import get_app_version
    from negpy.services.assets.thumbnail_fingerprint import THUMBNAIL_RENDER_VERSION

    return f"{get_app_version()}|{THUMBNAIL_RENDER_VERSION}|{BOUNDS_VERSION}|1"


def _digest(text: str, size: int = 32) -> str:
    return hashlib.blake2b(text.encode("utf-8"), digest_size=size).hexdigest()


def array_fingerprint(arr: Optional[np.ndarray]) -> str:
    """Content identity of an array: its dtype, shape and every byte."""
    if arr is None:
        return "-"
    data = np.ascontiguousarray(arr)
    h = hashlib.blake2b(digest_size=16)
    h.update(f"{data.dtype.str}{data.shape}".encode())
    h.update(memoryview(data).cast("B"))
    return h.hexdigest()


def _json_safe(value: Any) -> bool:
    if value is None or isinstance(value, (bool, int, float, str)):
        return True
    if isinstance(value, (list, tuple)):
        return all(_json_safe(v) for v in value)
    if isinstance(value, dict):
        return all(isinstance(k, str) and _json_safe(v) for k, v in value.items())
    return False


class PreparedStore:
    """One folder of .npz entries, named by owner and key, evicted oldest-first past ``max_bytes``."""

    def __init__(self, root: str | os.PathLike, max_bytes: int = MAX_BYTES) -> None:
        self.root = Path(root)
        self.max_bytes = int(max_bytes)
        self._lock = threading.Lock()
        self._owners: Optional[set[str]] = None
        self._version = _store_version()
        self._last_write_ns = 0

    def _owner_tag(self, owner: str) -> str:
        return _digest(owner, 8)

    def _path(self, kind: str, owner: str, key: Hashable) -> Path:
        name = _digest(repr((self._version, kind, owner, key)))
        return self.root / f"{self._owner_tag(owner)}-{kind}-{name}{_SUFFIX}"

    def _known_owners(self) -> set[str]:
        with self._lock:
            if self._owners is None:
                try:
                    self._owners = {p.name.split("-", 1)[0] for p in self.root.glob(f"*{_SUFFIX}")}
                except OSError:
                    self._owners = set()
            return self._owners

    def has_owner(self, owner: str) -> bool:
        """True when any entry of this frame may exist: a cheap check before building a key."""
        return self._owner_tag(owner) in self._known_owners()

    def exists(self, kind: str, owner: str, key: Hashable) -> bool:
        return self.has_owner(owner) and self._path(kind, owner, key).is_file()

    def get(self, kind: str, owner: str, key: Hashable) -> Optional[tuple[dict[str, np.ndarray], dict[str, Any]]]:
        """(arrays, values) of an entry, or None."""
        if not self.has_owner(owner):
            return None
        path = self._path(kind, owner, key)
        try:
            with np.load(path, allow_pickle=False) as data:
                arrays = {name[len(_ARRAY) :]: np.array(data[name]) for name in data.files if name.startswith(_ARRAY)}
                values = json.loads(str(data[_JSON])) if _JSON in data.files else {}
        except FileNotFoundError:
            return None
        except Exception:
            logger.warning("Prepared entry unreadable, removed: %s", path.name)
            self._remove(path)
            return None
        try:
            os.utime(path)
        except OSError:
            pass
        return arrays, values

    def put(self, kind: str, owner: str, key: Hashable, arrays: dict[str, np.ndarray], values: dict[str, Any]) -> bool:
        """Write an entry; False when a value cannot be stored or the write fails."""
        if not all(_json_safe(v) for v in values.values()):
            return False
        path = self._path(kind, owner, key)
        tmp = path.with_name(f"{path.stem}.{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            payload = {_ARRAY + name: np.ascontiguousarray(arr) for name, arr in arrays.items()}
            payload[_JSON] = np.array(json.dumps(values))
            with open(tmp, "wb") as fh:
                np.savez(fh, **payload)
            os.replace(tmp, path)
            # Eviction goes oldest first by mtime; a clock tick can hold several writes, so each gets its own.
            with self._lock:
                self._last_write_ns = max(time.time_ns(), self._last_write_ns + 1)
                stamp = self._last_write_ns
            os.utime(path, ns=(stamp, stamp))
        except Exception:
            logger.warning("Prepared entry not written: %s", path.name, exc_info=True)
            self._remove(tmp)
            return False
        with self._lock:
            if self._owners is not None:
                self._owners.add(self._owner_tag(owner))
        self._evict()
        return True

    def size_bytes(self) -> int:
        return sum(p.stat().st_size for p in self._entries())

    def clear(self) -> None:
        for path in self._entries():
            self._remove(path)
        with self._lock:
            self._owners = set()

    def _entries(self) -> list[Path]:
        try:
            return [p for p in self.root.glob(f"*{_SUFFIX}") if p.is_file()]
        except OSError:
            return []

    def _evict(self) -> None:
        entries = []
        for path in self._entries():
            try:
                st = path.stat()
            except OSError:
                continue
            entries.append((st.st_mtime_ns, st.st_size, path))
        total = sum(size for _, size, _ in entries)
        for _, size, path in sorted(entries):
            if total <= self.max_bytes:
                break
            self._remove(path)
            total -= size

    @staticmethod
    def _remove(path: Path) -> None:
        try:
            path.unlink()
        except OSError:
            pass


_STORE: Optional[PreparedStore] = None
_STORE_LOCK = threading.Lock()


def prepared_store() -> PreparedStore:
    global _STORE
    with _STORE_LOCK:
        if _STORE is None:
            from negpy.kernel.system.config import APP_CONFIG

            _STORE = PreparedStore(os.path.join(APP_CONFIG.cache_dir, PREPARED_DIR))
        return _STORE
