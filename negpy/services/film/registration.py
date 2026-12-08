"""A roll's record of its film, camera, lens and archive sheet, asked once when the roll first opens."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, replace
from typing import Any, Collection, Dict, Iterable, Optional

from negpy.features.metadata.gear_logic import metadata_from_gear
from negpy.features.metadata.gear_models import GearLibrary
from negpy.features.metadata.models import FORMAT_OPTIONS, join_archive_sheets
from negpy.features.process.models import ProcessMode, with_process_mode, with_slide_bw
from negpy.services.assets import rolls
from negpy.services.assets.gear_match import match_gear_for_folder
from negpy.services.film.kind import color_type_for, ir_blocked, process_mode_for

# The roll-level cards the sheet answers for.
REGISTRATION_CARDS: tuple[str, ...] = ("film", "metadata_gear", "metadata_process", "metadata_archive")
# The rig cards a new roll of a stock can start from: the same stock on the same scanner
# needs the same unmix, fade, decode, film-base corrections, lens and flat field.
MEMORY_CARDS: tuple[str, ...] = ("sensor", "fade", "demosaic", "process", "lens", "flatfield")

SKIPPED_FILES_KEY = "film_sheet_skipped_files"
# Preferences: open the Roll Film sheet on a roll's first open (default on).
ASK_FILM_KEY = "ask_film_on_new_rolls"
_SKIPPED_FILES_MAX = 5000

_FORMAT_TOKENS: Dict[str, str] = {
    "35": "35mm",
    "35mm": "35mm",
    "135": "35mm",
    "120": "120",
    "220": "120",
    "110": "110",
    "4x5": "4×5",
    "4×5": "4×5",
    "8x10": "8×10",
    "8×10": "8×10",
}
_FORMAT_RE = re.compile(r"[0-9]+(?:mm|[x×][0-9]+)?", re.IGNORECASE)


@dataclass(frozen=True)
class RollFilm:
    """What the sheet records. Every field may stay empty."""

    film_stock_id: str = ""
    color_type: str = ""  # FilmColorType storage value; the stock's type wins when a stock is set
    format: str = ""
    push_pull: int = 0
    camera_id: str = ""
    lens_id: str = ""
    fridge_film_id: str = ""
    copy_from_roll_id: str = ""
    # A film the catalog lacks, typed in by hand; ignored while a stock is set.
    film_name: str = ""
    iso: Optional[int] = None
    # MetadataConfig.archive_sheet: one file number, or two joined by " / ".
    archive_sheet: str = ""

    def any(self) -> bool:
        stated = (
            self.film_stock_id,
            self.color_type,
            self.format,
            self.push_pull,
            self.camera_id,
            self.lens_id,
            self.film_name,
            self.archive_sheet,
        )
        return any(stated)


def format_from_folder_name(name: str) -> str:
    """The film format a folder name states ("35-0008", "120", "4x5"), "" when none or more than one."""
    found = {_FORMAT_TOKENS[t.lower()] for t in _FORMAT_RE.findall(name) if t.lower() in _FORMAT_TOKENS}
    return found.pop() if len(found) == 1 else ""


# A file number as archive sheets carry it: a format or binder prefix, a dash, a running number ("35-0008").
_FILE_NUMBER_RE = re.compile(r"(?<![\w-])(\d{2,4}-\d{3,6})(?![\w-])")


def file_number_from_folder_name(name: str) -> str:
    """The archive file number a folder name states, "" when none or more than one."""
    found = set(_FILE_NUMBER_RE.findall(name))
    return found.pop() if len(found) == 1 else ""


def film_type(film: RollFilm, library: GearLibrary) -> str:
    """The film's color type: the stock's when the stock states one, else the sheet's own pick."""
    stock = library.get_film_stock(film.film_stock_id) if film.film_stock_id else None
    if stock is not None and process_mode_for(stock.color_type.value) is not None:
        return stock.color_type.value
    return film.color_type


def with_roll_film(config: Any, film: RollFilm, library: GearLibrary) -> Any:
    """*config* carrying *film*: gear metadata, push/pull, the archive sheet, the film type's render mode, and IR off on silver film."""
    meta = metadata_from_gear(config.metadata, library, camera_id=film.camera_id, lens_id=film.lens_id, film_stock_id=film.film_stock_id)
    kind = film_type(film, library)
    if not film.film_stock_id:
        meta = replace(meta, film=film.film_name, film_iso=film.iso, film_manufacturer="", film_color_type=kind, film_process="")
    if film.format in FORMAT_OPTIONS[1:]:
        meta = replace(meta, format=film.format)
    meta = replace(meta, push_pull=film.push_pull, archive_sheet=join_archive_sheets(film.archive_sheet))
    config = replace(config, metadata=meta)
    mode = process_mode_for(kind)
    if mode is not None:
        config = with_slide_bw(with_process_mode(config, mode[0]), mode[1])
    return without_blocked_ir(config)


def without_blocked_ir(config: Any) -> Any:
    """*config* with IR removal off when its stated film cannot use it."""
    if config.retouch.ir_dust_remove and ir_blocked(config.metadata):
        return replace(config, retouch=replace(config.retouch, ir_dust_remove=False))
    return config


def film_from_config(config: Any) -> RollFilm:
    """The sheet's starting values for a frame or roll that already states some of them."""
    meta, proc = config.metadata, config.process
    return RollFilm(
        film_stock_id=meta.film_stock_id,
        color_type=meta.film_color_type or color_type_for(proc.process_mode, proc.slide_bw).value,
        format=meta.format,
        push_pull=meta.push_pull,
        camera_id=meta.camera_id,
        lens_id=meta.lens_id,
        film_name="" if meta.film_stock_id else meta.film,
        iso=None if meta.film_stock_id else meta.film_iso,
        archive_sheet=meta.archive_sheet,
    )


def prefill(folder_name: str, library: GearLibrary, measured_mode: str = "", base: Optional[RollFilm] = None) -> RollFilm:
    """The sheet's guess for a new roll: what the folder name states, over what is known already."""
    film = base or RollFilm()
    match = match_gear_for_folder(folder_name, library)
    color = film.color_type
    if measured_mode and not film.film_stock_id:
        try:
            color = color_type_for(ProcessMode(measured_mode), False).value
        except ValueError:
            pass
    return replace(
        film,
        film_stock_id=film.film_stock_id or match.film_stock_id,
        camera_id=film.camera_id or match.camera_id,
        format=film.format or format_from_folder_name(folder_name),
        color_type=color,
        iso=film.iso or (None if match.film_stock_id else match.iso),
        archive_sheet=film.archive_sheet or file_number_from_folder_name(folder_name),
    )


def memory_source(repo: Any, film_stock_id: str, scanning_id: str = "", exclude: str = "") -> Optional[str]:
    """The newest other roll of this stock with a rig card set, a roll on the same scan setup first."""
    if not film_stock_id:
        return None
    rig = {name for card in MEMORY_CARDS for name in rolls.card_fields(card)}
    best: Optional[tuple] = None
    for roll_id, entry in rolls.saved_rolls(repo).items():
        defaults = entry.get("defaults") or {}
        if roll_id == exclude or defaults.get("film_stock_id") != film_stock_id or not rig & defaults.keys():
            continue
        reg = entry.get(rolls.REGISTRATION_KEY) or {}
        when = float(reg.get("at") or entry.get("created_at") or 0.0)
        key = (bool(scanning_id) and defaults.get("scanning_id") == scanning_id, when)
        if best is None or key > best[0]:
            best = (key, roll_id)
    return None if best is None else best[1]


def mark_registered(repo: Any, roll_id: str, *, skipped: bool, fridge_film_id: str = "") -> None:
    rolls.set_registration(repo, roll_id, {"at": time.time(), "skipped": skipped, "fridge_film_id": fridge_film_id})


def is_registered(repo: Any, roll_id: str) -> bool:
    return rolls.registration(repo, roll_id) is not None


def copy_memory(repo: Any, from_id: str, to_id: str) -> None:
    rolls.copy_roll_cards(repo, from_id, to_id, MEMORY_CARDS)


def skipped_files(repo: Any) -> set:
    saved = repo.get_global_setting(SKIPPED_FILES_KEY, default=None)
    return set(saved) if isinstance(saved, list) else set()


def skip_files(repo: Any, hashes: Iterable[str]) -> None:
    """Remember loose files whose film the user chose not to state, so the sheet does not ask again."""
    saved = repo.get_global_setting(SKIPPED_FILES_KEY, default=None)
    kept = [h for h in (saved if isinstance(saved, list) else []) if isinstance(h, str)]
    kept.extend(h for h in hashes if h not in kept)
    repo.save_global_setting(SKIPPED_FILES_KEY, kept[-_SKIPPED_FILES_MAX:])


def unasked_files(repo: Any, hashes: Collection[str]) -> list:
    skipped = skipped_files(repo)
    return [h for h in hashes if h not in skipped]
