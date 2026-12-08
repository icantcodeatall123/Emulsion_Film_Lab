"""JSON files for the Film Fridge and the Chemistry shelf, beside the gear library in APP_CONFIG.gear_dir."""

from __future__ import annotations

import json
import logging
import os
from typing import Any

from negpy.kernel.system.config import APP_CONFIG
from negpy.services.inventory.logic import restock_undeveloped
from negpy.services.inventory.models import ChemistryBatch, FilmRecord, FridgeItem, Inventory

logger = logging.getLogger(__name__)

_FRIDGE_FILE = "film_fridge.json"
_CHEMISTRY_FILE = "chemistry.json"


class InventoryStore:
    """Disk I/O when a panel opens and on each edit, never per render."""

    # Files that exist but could not be read by the last load.
    _unread: set[str] = set()

    @staticmethod
    def _dir() -> str:
        path = APP_CONFIG.gear_dir
        os.makedirs(path, exist_ok=True)
        return path

    @staticmethod
    def _read(fname: str) -> dict[str, Any]:
        path = os.path.join(InventoryStore._dir(), fname)
        if not os.path.isfile(path):
            return {}
        try:
            with open(path, encoding="utf-8") as f:
                raw = json.load(f)
        except OSError as error:
            # Not read, so not known: a save would replace records this session never saw.
            logger.warning("Could not read %s: %s. It is left as it is.", path, error)
            InventoryStore._unread.add(fname)
            return {}
        except json.JSONDecodeError as error:
            logger.warning("%s is damaged (%s); it is kept as %s.corrupt", path, error, fname)
            try:
                os.replace(path, path + ".corrupt")
            except OSError:
                InventoryStore._unread.add(fname)
            return {}
        InventoryStore._unread.discard(fname)
        return raw if isinstance(raw, dict) else {}

    @staticmethod
    def _write(fname: str, data: dict[str, Any]) -> None:
        path = os.path.join(InventoryStore._dir(), fname)
        if fname in InventoryStore._unread and os.path.exists(path):
            logger.warning("%s was not read at start and is not replaced.", path)
            return
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
        os.replace(tmp, path)

    @staticmethod
    def _records(raw: Any, factory) -> list:
        return [factory.from_dict(entry) for entry in raw if isinstance(entry, dict)] if isinstance(raw, list) else []

    @staticmethod
    def load() -> Inventory:
        """The inventory on disk. A roll the fridge file holds as not developed goes back in stock, and the file is saved once."""
        fridge = InventoryStore._read(_FRIDGE_FILE)
        chemistry = InventoryStore._read(_CHEMISTRY_FILE)
        inventory = Inventory(
            fridge=InventoryStore._records(fridge.get("stock"), FridgeItem),
            films=InventoryStore._records(fridge.get("films"), FilmRecord),
            chemistry=InventoryStore._records(chemistry.get("batches"), ChemistryBatch),
            **Inventory.fridge_settings_from(fridge),
        )
        restocked = restock_undeveloped(inventory)
        if restocked:
            logger.info("Put %d rolls that were not developed back in the Film Fridge.", restocked)
            try:
                InventoryStore.save_fridge(inventory)
            except OSError as error:
                # The next save writes the same stock: the fixup gives the same result on every load until then.
                logger.warning("Could not save the Film Fridge after the restock: %s", error)
        return inventory

    @staticmethod
    def save_fridge(inventory: Inventory) -> None:
        InventoryStore._write(
            _FRIDGE_FILE,
            {
                "stock": [item.to_dict() for item in inventory.fridge],
                "films": [film.to_dict() for film in inventory.films],
                **inventory.fridge_settings(),
            },
        )

    @staticmethod
    def save_chemistry(inventory: Inventory) -> None:
        InventoryStore._write(_CHEMISTRY_FILE, {"batches": [batch.to_dict() for batch in inventory.chemistry]})

    @staticmethod
    def save(inventory: Inventory) -> None:
        InventoryStore.save_fridge(inventory)
        InventoryStore.save_chemistry(inventory)
