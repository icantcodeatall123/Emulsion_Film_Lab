"""JSON-backed gear library (cameras, lenses, flashes, filters, accessories, film stocks, processes, scan setups)."""

from __future__ import annotations

import json
import os
from typing import Any, TypeVar

from negpy.features.metadata.capture import format_dev_time
from negpy.features.metadata.gear_logic import GearItem, RECENT_LIMIT, recent_setting_key, recipe_name, with_recent
from negpy.features.metadata.gear_models import (
    Accessory,
    Camera,
    DevelopmentProcess,
    FilmStock,
    GearLibrary,
    Lens,
    ScanSetup,
)
from negpy.features.metadata.models import PUSH_PULL_VALUES
from negpy.kernel.system.config import APP_CONFIG
from negpy.kernel.system.i18n import tr
from negpy.kernel.system.paths import get_resource_path
from negpy.services.development.models import ANY_FILM, DevelopmentData
from negpy.services.development.store import FILE_NAME as DEVELOPMENT_FILE
from negpy.services.development.store import DevelopmentStore

T = TypeVar("T")

# A built-in recipe's id is its times-table row's id, so a frame keeps its link when the table is reordered.
RECIPE_ID_PREFIX = "devtime:"

_CAMERAS_FILE = "cameras.json"
_LENSES_FILE = "lenses.json"
_FILM_STOCKS_FILE = "film_stocks.json"
_PROCESSES_FILE = "processes.json"
_SCAN_SETUPS_FILE = "scan_setups.json"
_FLASHES_FILE = "flashes.json"
_FILTERS_FILE = "filters.json"
_ACCESSORIES_FILE = "accessories.json"
_FILES = (
    _CAMERAS_FILE,
    _LENSES_FILE,
    _FILM_STOCKS_FILE,
    _PROCESSES_FILE,
    _SCAN_SETUPS_FILE,
    _FLASHES_FILE,
    _FILTERS_FILE,
    _ACCESSORIES_FILE,
)


def development_recipes(data: DevelopmentData) -> list[DevelopmentProcess]:
    """One built-in recipe per row of the development times table, read through the development package."""
    recipes = []
    for row in data.times:
        scheme = data.scheme(row.agitation) if row.agitation else None
        notes = [row.note]
        if row.max_seconds:
            notes.append(tr("The maker gives {low} to {high}.", low=format_dev_time(row.seconds), high=format_dev_time(row.max_seconds)))
        film = "" if row.film == ANY_FILM else row.film
        recipes.append(
            DevelopmentProcess(
                id=RECIPE_ID_PREFIX + row.id,
                display_name=recipe_name(film, row.developer, row.dilution, row.ei, row.temperature_c),
                film=film,
                developer=row.developer,
                dilution=row.dilution,
                push_pull=row.push if row.push in PUSH_PULL_VALUES else 0,
                ei=row.ei,
                time_seconds=row.seconds,
                temperature_c=row.temperature_c,
                agitation=scheme.text if scheme is not None else "",
                notes=" ".join(note for note in notes if note),
                source=row.source,
                source_name=row.source_name,
                is_bundled=True,
            )
        )
    return recipes


class GearRecents:
    """The recent picks of each gear category, a global setting a pick in any picker updates."""

    @staticmethod
    def load(repo: Any, category: str) -> list[str]:
        saved = repo.get_global_setting(recent_setting_key(category), default=None) if repo is not None else None
        return [item_id for item_id in saved if isinstance(item_id, str) and item_id][:RECENT_LIMIT] if isinstance(saved, list) else []

    @staticmethod
    def remember(repo: Any, category: str, item_id: str) -> None:
        if repo is None or not item_id:
            return
        recent = GearRecents.load(repo, category)
        updated = with_recent(recent, item_id)
        if updated != recent:
            repo.save_global_setting(recent_setting_key(category), updated)


class GearProfiles:
    """
    JSON I/O for analog gear libraries under APP_CONFIG.gear_dir.
    Disk I/O on dropdown/dialog open and on save — never per render.
    """

    @staticmethod
    def _gear_dir() -> str:
        path = APP_CONFIG.gear_dir
        os.makedirs(path, exist_ok=True)
        return path

    @staticmethod
    def _read_list(path: str, factory: type[T]) -> list[T]:
        if not os.path.isfile(path):
            return []
        try:
            with open(path, encoding="utf-8") as f:
                raw = json.load(f)
            if not isinstance(raw, list):
                return []
            return [factory.from_dict(item) for item in raw if isinstance(item, dict)]  # type: ignore[attr-defined]
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            return []

    @staticmethod
    def _write_list(path: str, items: list) -> None:
        tmp = path + ".tmp"
        data = [item.to_dict() for item in items]
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
        os.replace(tmp, path)

    @staticmethod
    def _read_bundled_list(fname: str, factory: type[T]) -> list[T]:
        items = GearProfiles._read_list(os.path.join(get_resource_path("gear"), fname), factory)
        for item in items:
            item.is_bundled = True  # type: ignore[attr-defined]
        return items

    @staticmethod
    def _merge(bundled: list[T], user: list[T]) -> list[T]:
        """Bundled ∪ user, deduped by id, bundled wins."""
        bundled_ids = {item.id for item in bundled}  # type: ignore[attr-defined]
        return bundled + [item for item in user if item.id not in bundled_ids]  # type: ignore[attr-defined]

    @staticmethod
    def _load_merged(fname: str, factory: type[T]) -> list[T]:
        bundled = GearProfiles._read_bundled_list(fname, factory)
        user = GearProfiles._read_list(os.path.join(GearProfiles._gear_dir(), fname), factory)
        return GearProfiles._merge(bundled, user)

    # (user-file mtime stamp, library); bundled files are static per install.
    _library_cache: tuple[tuple, GearLibrary] | None = None

    @staticmethod
    def files_stamp() -> tuple:
        """The modification times of the user's gear files and development table; a change means a reload."""
        gear_dir = GearProfiles._gear_dir()
        stamp = []
        for fname in (*_FILES, DEVELOPMENT_FILE):
            try:
                stamp.append(os.stat(os.path.join(gear_dir, fname)).st_mtime_ns)
            except OSError:
                stamp.append(None)
        return tuple(stamp)

    @staticmethod
    def load_library() -> GearLibrary:
        key = GearProfiles.files_stamp()
        cached = GearProfiles._library_cache
        if cached is not None and cached[0] == key:
            return cached[1]
        bundled_processes = GearProfiles._read_bundled_list(_PROCESSES_FILE, DevelopmentProcess)
        user_processes = GearProfiles._read_list(os.path.join(GearProfiles._gear_dir(), _PROCESSES_FILE), DevelopmentProcess)
        library = GearLibrary(
            cameras=GearProfiles._load_merged(_CAMERAS_FILE, Camera),
            lenses=GearProfiles._load_merged(_LENSES_FILE, Lens),
            film_stocks=GearProfiles._load_merged(_FILM_STOCKS_FILE, FilmStock),
            processes=GearProfiles._merge(bundled_processes + development_recipes(DevelopmentStore.load()), user_processes),
            scan_setups=GearProfiles._load_merged(_SCAN_SETUPS_FILE, ScanSetup),
            flashes=GearProfiles._load_merged(_FLASHES_FILE, Accessory),
            filters=GearProfiles._load_merged(_FILTERS_FILE, Accessory),
            accessories=GearProfiles._load_merged(_ACCESSORIES_FILE, Accessory),
        )
        GearProfiles._library_cache = (key, library)
        return library

    @staticmethod
    def add_item(category: str, item: GearItem, library: GearLibrary | None = None) -> None:
        """Save one new item of the user's own on top of the gear on disk, so a panel that holds an older
        library never drops gear added since. `library`, when given, takes the item too."""
        fresh = GearProfiles.load_library()
        setattr(fresh, category, [*getattr(fresh, category), item])
        GearProfiles.save_library(fresh)
        if library is not None and not any(other.id == item.id for other in getattr(library, category)):
            setattr(library, category, [*getattr(library, category), item])

    @staticmethod
    def save_cameras(cameras: list[Camera]) -> None:
        GearProfiles._write_list(os.path.join(GearProfiles._gear_dir(), _CAMERAS_FILE), cameras)

    @staticmethod
    def save_lenses(lenses: list[Lens]) -> None:
        GearProfiles._write_list(os.path.join(GearProfiles._gear_dir(), _LENSES_FILE), lenses)

    @staticmethod
    def save_film_stocks(film_stocks: list[FilmStock]) -> None:
        GearProfiles._write_list(os.path.join(GearProfiles._gear_dir(), _FILM_STOCKS_FILE), film_stocks)

    @staticmethod
    def save_processes(processes: list[DevelopmentProcess]) -> None:
        GearProfiles._write_list(os.path.join(GearProfiles._gear_dir(), _PROCESSES_FILE), processes)

    @staticmethod
    def save_scan_setups(scan_setups: list[ScanSetup]) -> None:
        GearProfiles._write_list(os.path.join(GearProfiles._gear_dir(), _SCAN_SETUPS_FILE), scan_setups)

    @staticmethod
    def save_library(library: GearLibrary) -> None:
        GearProfiles.save_cameras([c for c in library.cameras if not c.is_bundled])
        GearProfiles.save_lenses([lens for lens in library.lenses if not lens.is_bundled])
        GearProfiles.save_film_stocks([f for f in library.film_stocks if not f.is_bundled])
        GearProfiles.save_processes([p for p in library.processes if not p.is_bundled])
        GearProfiles.save_scan_setups([s for s in library.scan_setups if not s.is_bundled])
        for fname, items in ((_FLASHES_FILE, library.flashes), (_FILTERS_FILE, library.filters), (_ACCESSORIES_FILE, library.accessories)):
            GearProfiles._write_list(os.path.join(GearProfiles._gear_dir(), fname), [item for item in items if not item.is_bundled])

    @staticmethod
    def ensure_user_dir() -> None:
        """Make sure the user's gear directory exists; no seeding."""
        GearProfiles._gear_dir()
