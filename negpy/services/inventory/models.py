"""Records of the Film Fridge and the Chemistry shelf."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any, Optional

from negpy.kernel.system.i18n import tr

STORAGE_FRIDGE = "Fridge"
STORAGE_FREEZER = "Freezer"
STORAGE_SHELF = "Shelf"
STORAGE_OPTIONS: tuple[str, ...] = (STORAGE_FRIDGE, STORAGE_FREEZER, STORAGE_SHELF)

# A roll out of the fridge moves through these, in order.
FILM_LOADED = "Loaded"
FILM_EXPOSED = "Exposed"
FILM_DEVELOPED = "Developed"
FILM_STATUSES: tuple[str, ...] = (FILM_LOADED, FILM_EXPOSED, FILM_DEVELOPED)

KIND_DEVELOPER = "Developer"
CHEMISTRY_KINDS: tuple[str, ...] = (KIND_DEVELOPER, "Stop Bath", "Fixer", "Bleach", "Blix", "Stabilizer", "Wash Aid", "Other")
CHEMISTRY_PROCESSES: tuple[str, ...] = ("B&W", "C-41", "E-6", "ECN-2", "RA-4", "Other")

COMP_NONE = "none"
COMP_PERCENT = "percent"
COMP_SECONDS = "seconds"
COMP_MODES: tuple[str, ...] = (COMP_NONE, COMP_PERCENT, COMP_SECONDS)


def _new_id() -> str:
    return uuid.uuid4().hex


def _text(value: Any) -> str:
    return str(value) if value is not None else ""


def _opt_int(value: Any) -> Optional[int]:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _opt_float(value: Any) -> Optional[float]:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _choice(value: Any, options: tuple[str, ...], default: str) -> str:
    return value if value in options else default


@dataclass
class FridgeItem:
    """Unexposed film in stock: one stock in one format, and how many rolls or sheets of it."""

    id: str = field(default_factory=_new_id)
    film_stock_id: str = ""
    film: str = ""
    format: str = ""
    quantity: int = 1
    expires: str = ""  # YYYY, YYYY-MM or YYYY-MM-DD
    storage: str = STORAGE_FRIDGE
    notes: str = ""

    @property
    def label(self) -> str:
        return self.film.strip() or tr("Unnamed film")

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "filmStockId": self.film_stock_id,
            "film": self.film,
            "format": self.format,
            "quantity": self.quantity,
            "expires": self.expires,
            "storage": self.storage,
            "notes": self.notes,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "FridgeItem":
        return cls(
            id=_text(data.get("id")) or _new_id(),
            film_stock_id=_text(data.get("filmStockId")),
            film=_text(data.get("film")),
            format=_text(data.get("format")),
            quantity=max(0, _opt_int(data.get("quantity")) or 0),
            expires=_text(data.get("expires")),
            storage=_choice(data.get("storage"), STORAGE_OPTIONS, STORAGE_FRIDGE),
            notes=_text(data.get("notes")),
        )


@dataclass
class FilmRecord:
    """One roll taken out of the fridge, from the camera it is loaded in to its development."""

    id: str = field(default_factory=_new_id)
    film_stock_id: str = ""
    film: str = ""
    format: str = ""
    camera_id: str = ""
    camera: str = ""
    loaded_on: str = ""  # YYYY-MM-DD
    status: str = FILM_LOADED
    push_pull: int = 0
    notes: str = ""
    developed_on: str = ""
    process_id: str = ""
    chemistry_id: str = ""
    developer: str = ""
    dilution: str = ""
    time_seconds: Optional[int] = None
    temperature_c: Optional[float] = None

    @property
    def label(self) -> str:
        return self.film.strip() or tr("Unnamed film")

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "filmStockId": self.film_stock_id,
            "film": self.film,
            "format": self.format,
            "cameraId": self.camera_id,
            "camera": self.camera,
            "loadedOn": self.loaded_on,
            "status": self.status,
            "pushPull": self.push_pull,
            "notes": self.notes,
            "developedOn": self.developed_on,
            "processId": self.process_id,
            "chemistryId": self.chemistry_id,
            "developer": self.developer,
            "dilution": self.dilution,
            "timeSeconds": self.time_seconds,
            "temperatureC": self.temperature_c,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "FilmRecord":
        return cls(
            id=_text(data.get("id")) or _new_id(),
            film_stock_id=_text(data.get("filmStockId")),
            film=_text(data.get("film")),
            format=_text(data.get("format")),
            camera_id=_text(data.get("cameraId")),
            camera=_text(data.get("camera")),
            loaded_on=_text(data.get("loadedOn")),
            status=_choice(data.get("status"), FILM_STATUSES, FILM_LOADED),
            push_pull=_opt_int(data.get("pushPull")) or 0,
            notes=_text(data.get("notes")),
            developed_on=_text(data.get("developedOn")),
            process_id=_text(data.get("processId")),
            chemistry_id=_text(data.get("chemistryId")),
            developer=_text(data.get("developer")),
            dilution=_text(data.get("dilution")),
            time_seconds=_opt_int(data.get("timeSeconds")),
            temperature_c=_opt_float(data.get("temperatureC")),
        )


@dataclass
class ChemistryUse:
    """One development run through a batch. `rolls` counts in standard rolls (logic.ROLL_UNIT_HINT)."""

    id: str = field(default_factory=_new_id)
    date: str = ""  # YYYY-MM-DD
    rolls: float = 1.0
    film: str = ""
    film_record_id: str = ""
    time_seconds: Optional[int] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "date": self.date,
            "rolls": self.rolls,
            "film": self.film,
            "filmRecordId": self.film_record_id,
            "timeSeconds": self.time_seconds,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ChemistryUse":
        return cls(
            id=_text(data.get("id")) or _new_id(),
            date=_text(data.get("date")),
            rolls=max(0.0, _opt_float(data.get("rolls")) or 0.0),
            film=_text(data.get("film")),
            film_record_id=_text(data.get("filmRecordId")),
            time_seconds=_opt_int(data.get("timeSeconds")),
        )


@dataclass
class ChemistryBatch:
    """One mixed bottle of chemistry, the rule that lengthens its time as it is used, and its use log."""

    id: str = field(default_factory=_new_id)
    name: str = ""
    kind: str = KIND_DEVELOPER
    process: str = "B&W"
    dilution: str = ""
    volume_ml: Optional[int] = None
    mixed_on: str = ""  # YYYY-MM-DD
    shelf_life_days: Optional[int] = None
    capacity_rolls: Optional[float] = None
    one_shot: bool = False
    base_time_seconds: Optional[int] = None
    temperature_c: Optional[float] = None
    comp_mode: str = COMP_NONE
    comp_amount: float = 0.0
    comp_every: float = 1.0
    retired: bool = False
    notes: str = ""
    uses: list[ChemistryUse] = field(default_factory=list)

    @property
    def label(self) -> str:
        return self.name.strip() or tr("Unnamed chemistry")

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "kind": self.kind,
            "process": self.process,
            "dilution": self.dilution,
            "volumeMl": self.volume_ml,
            "mixedOn": self.mixed_on,
            "shelfLifeDays": self.shelf_life_days,
            "capacityRolls": self.capacity_rolls,
            "oneShot": self.one_shot,
            "baseTimeSeconds": self.base_time_seconds,
            "temperatureC": self.temperature_c,
            "compMode": self.comp_mode,
            "compAmount": self.comp_amount,
            "compEvery": self.comp_every,
            "retired": self.retired,
            "notes": self.notes,
            "uses": [use.to_dict() for use in self.uses],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ChemistryBatch":
        every = _opt_float(data.get("compEvery")) or 1.0
        return cls(
            id=_text(data.get("id")) or _new_id(),
            name=_text(data.get("name")),
            kind=_choice(data.get("kind"), CHEMISTRY_KINDS, "Other"),
            process=_choice(data.get("process"), CHEMISTRY_PROCESSES, "Other"),
            dilution=_text(data.get("dilution")),
            volume_ml=_opt_int(data.get("volumeMl")),
            mixed_on=_text(data.get("mixedOn")),
            shelf_life_days=_opt_int(data.get("shelfLifeDays")),
            capacity_rolls=_opt_float(data.get("capacityRolls")),
            one_shot=bool(data.get("oneShot")),
            base_time_seconds=_opt_int(data.get("baseTimeSeconds")),
            temperature_c=_opt_float(data.get("temperatureC")),
            comp_mode=_choice(data.get("compMode"), COMP_MODES, COMP_NONE),
            comp_amount=max(0.0, _opt_float(data.get("compAmount")) or 0.0),
            comp_every=every if every > 0 else 1.0,
            retired=bool(data.get("retired")),
            notes=_text(data.get("notes")),
            uses=[ChemistryUse.from_dict(use) for use in (data.get("uses") or []) if isinstance(use, dict)],
        )


@dataclass
class Inventory:
    """In-memory snapshot of the Film Fridge and the Chemistry shelf."""

    fridge: list[FridgeItem] = field(default_factory=list)
    films: list[FilmRecord] = field(default_factory=list)
    chemistry: list[ChemistryBatch] = field(default_factory=list)

    def get_fridge_item(self, item_id: str) -> Optional[FridgeItem]:
        return next((item for item in self.fridge if item.id == item_id), None)

    def get_film(self, film_id: str) -> Optional[FilmRecord]:
        return next((film for film in self.films if film.id == film_id), None)

    def get_chemistry(self, batch_id: str) -> Optional[ChemistryBatch]:
        return next((batch for batch in self.chemistry if batch.id == batch_id), None)
