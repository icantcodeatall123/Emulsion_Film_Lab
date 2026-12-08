"""Reads development.json: the bundled file, and the user's file of the same shape beside the gear library."""

from __future__ import annotations

import json
import logging
import os
from dataclasses import replace
from typing import Any, Callable, Optional

from negpy.kernel.system.config import APP_CONFIG
from negpy.kernel.system.paths import get_resource_path
from negpy.services.development.models import (
    AgitationScheme,
    DevelopmentData,
    DevTime,
    Kit,
    Product,
    Tank,
    TemperatureTable,
)

logger = logging.getLogger(__name__)

FILE_NAME = "development.json"


def bundled_path() -> str:
    return os.path.join(get_resource_path("gear"), FILE_NAME)


def user_path() -> str:
    return os.path.join(APP_CONFIG.gear_dir, FILE_NAME)


def _read(path: str) -> dict[str, Any]:
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError) as error:
        logger.warning("Could not read %s: %s", path, error)
        return {}
    return raw if isinstance(raw, dict) else {}


def _parse(raw: Any, factory: Callable[[dict[str, Any]], Any], bundled: bool) -> list[Any]:
    if not isinstance(raw, list):
        return []
    records = (factory(entry) for entry in raw if isinstance(entry, dict))
    return [replace(record, is_bundled=bundled) for record in records if record is not None]


def _merge(bundled: list[Any], user: list[Any]) -> tuple[Any, ...]:
    """Bundled entries, then the user's. An id the bundled file holds stays the bundled entry."""
    taken = {record.id for record in bundled}
    return tuple(bundled + [record for record in user if record.id not in taken])


def parse_development(bundled: dict[str, Any], user: Optional[dict[str, Any]] = None) -> DevelopmentData:
    user = user or {}

    def section(key: str, factory) -> tuple:
        return _merge(_parse(bundled.get(key), factory, True), _parse(user.get(key), factory, False))

    return DevelopmentData(
        tanks=section("tanks", Tank.from_dict),
        agitation=section("agitation", AgitationScheme.from_dict),
        products=section("products", Product.from_dict),
        kits=section("kits", Kit.from_dict),
        temperature_tables=section("temperatureTables", TemperatureTable.from_dict),
        times=section("times", DevTime.from_dict),
    )


class DevelopmentStore:
    """Disk I/O when the Develop tab opens, never per render. The bundled file is read-only."""

    # (user file path and its modification time, data)
    _cache: Optional[tuple[tuple, DevelopmentData]] = None

    @staticmethod
    def load() -> DevelopmentData:
        path = user_path()
        try:
            stamp = os.stat(path).st_mtime_ns
        except OSError:
            stamp = None
        key = (path, stamp)
        cached = DevelopmentStore._cache
        if cached is not None and cached[0] == key:
            return cached[1]
        data = parse_development(_read(bundled_path()), _read(path))
        DevelopmentStore._cache = (key, data)
        return data
