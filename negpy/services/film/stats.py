"""Counts of the Library's rolls, and their photos, by film stock, maker, camera, format, push and year."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Dict, Optional

from negpy.features.metadata.gear_models import FilmStock, GearLibrary
from negpy.features.metadata.models import FORMAT_UNSET
from negpy.kernel.system.i18n import mark
from negpy.services.assets import rolls

# The bucket of every roll that states no value, or names gear the library no longer holds.
NOT_SET = ""
PUSH_NORMAL = mark("Normal")


@dataclass(frozen=True)
class Tally:
    """One value and the rolls that state it; *frames* is None where no frame counts were given."""

    name: str
    rolls: int
    frames: Optional[int] = None


@dataclass(frozen=True)
class FilmStats:
    rolls: int
    frames: Optional[int]
    by_stock: tuple[Tally, ...] = ()
    by_maker: tuple[Tally, ...] = ()
    by_camera: tuple[Tally, ...] = ()
    by_format: tuple[Tally, ...] = ()
    by_push: tuple[Tally, ...] = ()
    by_year: tuple[Tally, ...] = ()

    @property
    def stocks(self) -> int:
        """How many film stocks the rolls name."""
        return sum(row.name != NOT_SET for row in self.by_stock)


def _stock(defaults: Dict[str, Any], library: Optional[GearLibrary]) -> Optional[FilmStock]:
    stock_id = defaults.get("film_stock_id")
    return library.get_film_stock(stock_id) if library is not None and stock_id else None


def stock_name(defaults: Dict[str, Any], library: Optional[GearLibrary]) -> str:
    """The film a roll's defaults name: its stock's name, else its film text, else NOT_SET."""
    stock = _stock(defaults, library)
    if stock is not None and stock.resolved_display_name:
        return stock.resolved_display_name
    return str(defaults.get("film") or "").strip() or NOT_SET


def _maker(defaults: Dict[str, Any], library: Optional[GearLibrary]) -> str:
    stock = _stock(defaults, library)
    if stock is not None and stock.manufacturer.strip():
        return stock.manufacturer.strip()
    return str(defaults.get("film_manufacturer") or "").strip() or NOT_SET


def _camera(defaults: Dict[str, Any], library: Optional[GearLibrary]) -> str:
    camera_id = defaults.get("camera_id")
    camera = library.get_camera(camera_id) if library is not None and camera_id else None
    if camera is not None and camera.resolved_display_name:
        return camera.resolved_display_name
    return " ".join(str(defaults.get(k) or "").strip() for k in ("camera_make", "camera_model")).strip() or NOT_SET


def _format(defaults: Dict[str, Any]) -> str:
    value = str(defaults.get("format") or "").strip()
    if value == "Other":
        return str(defaults.get("format_other") or "").strip() or value
    return NOT_SET if value == FORMAT_UNSET else value


def push_label(push: Any) -> str:
    """The label of a push/pull in stops: +1, −1 or PUSH_NORMAL. NOT_SET when the roll states none."""
    try:
        stops = int(push)
    except (TypeError, ValueError):
        return NOT_SET
    if stops == 0:
        return PUSH_NORMAL
    return f"+{stops}" if stops > 0 else f"−{-stops}"


def _year(entry: Dict[str, Any]) -> str:
    registration = entry.get(rolls.REGISTRATION_KEY)
    when = registration.get("at") if isinstance(registration, dict) else None
    try:
        return str(datetime.fromtimestamp(float(when or entry.get("created_at"))).year)
    except (TypeError, ValueError, OSError, OverflowError):
        return NOT_SET


def _tallies(values: list[tuple[str, Optional[int]]]) -> tuple[Tally, ...]:
    """One row per value, ignoring case, largest first and NOT_SET last."""
    names: Dict[str, str] = {}
    counts: Dict[str, list] = {}
    for name, frames in values:
        key = name.casefold()
        names.setdefault(key, name)
        row = counts.setdefault(key, [0, None])
        row[0] += 1
        if frames is not None:
            row[1] = (row[1] or 0) + frames
    rows = [Tally(names[key], n, frames) for key, (n, frames) in counts.items()]
    return tuple(sorted(rows, key=lambda t: (t.name == NOT_SET, -t.rolls, -(t.frames or 0), t.name.casefold())))


def film_stats(repo: Any, library: Optional[GearLibrary], *, frame_counts: Optional[dict[str, int]] = None) -> FilmStats:
    """Tally every roll the Library lists by the film and camera its roll defaults name.
    *frame_counts* maps a roll id to its photos; without it no photos are counted."""
    listed = rolls.all_rolls_sorted(repo)
    frames = [None if frame_counts is None else int(frame_counts.get(roll_id) or 0) for roll_id, _entry in listed]
    defaults = [entry.get("defaults") or {} for _roll_id, entry in listed]

    def tally(name_of: Callable[[Dict[str, Any]], str]) -> tuple[Tally, ...]:
        return _tallies([(name_of(d), n) for d, n in zip(defaults, frames)])

    return FilmStats(
        rolls=len(listed),
        frames=None if frame_counts is None else sum(n or 0 for n in frames),
        by_stock=tally(lambda d: stock_name(d, library)),
        by_maker=tally(lambda d: _maker(d, library)),
        by_camera=tally(lambda d: _camera(d, library)),
        by_format=tally(_format),
        by_push=tally(lambda d: push_label(d.get("push_pull"))),
        by_year=_tallies([(_year(entry), n) for (_roll_id, entry), n in zip(listed, frames)]),
    )
