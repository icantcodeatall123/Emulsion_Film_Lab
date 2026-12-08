"""Resolve library selections into MetadataConfig updates, and order the gear a picker lists."""

from __future__ import annotations

import copy
import re
import uuid
from dataclasses import dataclass, replace
from typing import Optional, Sequence, Union

from negpy.features.metadata.gear_models import Accessory, Camera, DevelopmentProcess, FilmStock, GearLibrary, Lens, ScanSetup
from negpy.features.metadata.models import PUSH_PULL_LABELS, MetadataConfig
from negpy.kernel.system.i18n import mark, tr

GearItem = Union[Camera, Lens, Accessory, FilmStock, DevelopmentProcess, ScanSetup]

CATEGORY_SINGULAR: dict[str, str] = {
    "cameras": mark("Camera"),
    "lenses": mark("Lens"),
    "flashes": mark("Flash Unit"),
    "filters": mark("Filter"),
    "accessories": mark("Accessory"),
    "film_stocks": mark("Film Stock"),
    "processes": mark("Process"),
    "scan_setups": mark("Scan Setup"),
}

CATEGORY_SEARCH_PLACEHOLDER: dict[str, str] = {
    "cameras": mark("Search cameras…"),
    "lenses": mark("Search lenses…"),
    "flashes": mark("Search flashes…"),
    "filters": mark("Search filters…"),
    "accessories": mark("Search accessories…"),
    "film_stocks": mark("Search film stocks…"),
    "processes": mark("Search processes…"),
    "scan_setups": mark("Search scan setups…"),
}

CATEGORY_YOURS: dict[str, str] = {
    "cameras": mark("Your cameras"),
    "lenses": mark("Your lenses"),
    "flashes": mark("Your flashes"),
    "filters": mark("Your filters"),
    "accessories": mark("Your accessories"),
    "film_stocks": mark("Your film stocks"),
    "processes": mark("Your processes"),
    "scan_setups": mark("Your scan setups"),
}

RECENT_LIMIT = 5

ROW_ITEM = "item"
ROW_HEADER = "header"
ROW_SEPARATOR = "separator"
ROW_ACTION = "action"
ADD_CUSTOM = "add_custom"
ADD_CUSTOM_LABEL = mark("Add Custom…")
ANY_FILM_LABEL = mark("Any film")


@dataclass(frozen=True)
class GearRow:
    """One row of a gear list: an item, a caption, a rule, or an action such as Add Custom… (`item_id` names the action)."""

    kind: str
    label: str = ""
    item_id: str = ""
    search: str = ""


def recent_setting_key(category: str) -> str:
    """The global setting that holds a category's recent picks, the newest first."""
    return f"gear_recent_{category}"


def with_recent(recent: Sequence[str], item_id: str, limit: int = RECENT_LIMIT) -> list[str]:
    """`item_id` first, then the other recent ids, at most `limit`."""
    return [item_id, *(other for other in recent if other != item_id)][:limit]


_DIGITS = re.compile(r"(\d+)")


def natural_key(text: str) -> tuple:
    """A sort key that orders the numbers in a name by value: 24mm before 100mm, EI 400 before EI 1600."""
    return tuple(int(part) if index % 2 else part for index, part in enumerate(_DIGITS.split(text.casefold())))


def _maker(item: GearItem) -> str:
    if isinstance(item, FilmStock):
        return item.manufacturer
    if isinstance(item, (Camera, Lens, Accessory)):
        return item.make
    return ""


def catalog_items(items: Sequence[GearItem]) -> list[GearItem]:
    """The built-in items by maker, then name; every film stock still made comes before the discontinued ones."""
    built_in = [item for item in items if item.is_bundled]
    return sorted(
        built_in,
        key=lambda item: (bool(getattr(item, "discontinued", False)), natural_key(_maker(item)), natural_key(item.resolved_display_name)),
    )


def own_items(items: Sequence[GearItem]) -> list[GearItem]:
    """The user's own items by name."""
    return sorted((item for item in items if not item.is_bundled), key=lambda item: natural_key(item.resolved_display_name))


def _item_row(item: GearItem) -> GearRow:
    return GearRow(ROW_ITEM, item.resolved_display_name, item.id, gear_search_text(item))


def catalog_rows(items: Sequence[GearItem]) -> list[GearRow]:
    """The built-in items of `items` in catalog order, with a Discontinued caption before the film stocks no longer made."""
    rows: list[GearRow] = []
    for item in catalog_items(items):
        if getattr(item, "discontinued", False) and not any(row.kind == ROW_HEADER for row in rows):
            rows.append(GearRow(ROW_HEADER, tr("Discontinued")))
        rows.append(_item_row(item))
    return rows


def gear_picker_rows(category: str, items: Sequence[GearItem], recent_ids: Sequence[str] = ()) -> list[GearRow]:
    """A gear picker's list: the recent picks, the built-in catalog, the user's own items, then Add Custom….
    Each item shows once. A caption names each group when there is more than one."""
    by_id = {item.id: item for item in items}
    recent = [by_id[item_id] for item_id in dict.fromkeys(recent_ids) if item_id in by_id][:RECENT_LIMIT]
    taken = {item.id for item in recent}
    rest = [item for item in items if item.id not in taken]
    groups = [
        (tr("Recent"), [_item_row(item) for item in recent]),
        (tr("Built-in"), catalog_rows(rest)),
        (tr(CATEGORY_YOURS[category]), [_item_row(item) for item in own_items(rest)]),
    ]
    groups = [(title, rows) for title, rows in groups if rows]
    out: list[GearRow] = []
    for title, rows in groups:
        if len(groups) > 1:
            out.append(GearRow(ROW_HEADER, title))
        out.extend(rows)
    if out:
        out.append(GearRow(ROW_SEPARATOR))
    out.append(GearRow(ROW_ACTION, tr(ADD_CUSTOM_LABEL), ADD_CUSTOM))
    return out


def recipe_name(film: str, developer: str, dilution: str, ei: Optional[int], temperature_c: Optional[float]) -> str:
    """A recipe's plain name: film · developer and dilution · EI, and the temperature when it is not 20 °C."""
    parts = [film or tr(ANY_FILM_LABEL), " ".join(part for part in (developer, dilution) if part)]
    if ei:
        parts.append(f"EI {ei}")
    if temperature_c is not None and temperature_c != 20:
        parts.append(f"{temperature_c:g} °C")
    return " · ".join(part for part in parts if part)


def gear_has_name(item: GearItem) -> bool:
    """True when the item has a name of its own or the fields its name is made of."""
    parts = [item.display_name]
    if isinstance(item, (Camera, Accessory)):
        parts += [item.make, item.model]
    elif isinstance(item, Lens):
        parts.append(item.lens_model)
    elif isinstance(item, FilmStock):
        parts += [item.manufacturer, item.stock_name]
    elif isinstance(item, DevelopmentProcess):
        parts.append(item.developer)
    elif isinstance(item, ScanSetup):
        parts.append(item.scanning)
    return any(part.strip() for part in parts)


def blank_gear_item(category: str) -> GearItem:
    """A personal item with no reference match. Real fields (make, model, ...) start
    empty -- they ride into EXIF verbatim, so a placeholder there would misdescribe
    the photo. display_name is UI-only, so it carries the placeholder instead, ready
    to be replaced by the name the user actually types."""
    placeholder = f"New {CATEGORY_SINGULAR[category]}"
    if category == "cameras":
        return Camera(display_name=placeholder)
    if category == "lenses":
        return Lens(display_name=placeholder)
    if category in ("flashes", "filters", "accessories"):
        return Accessory(display_name=placeholder)
    if category == "processes":
        return DevelopmentProcess(display_name=placeholder)
    if category == "scan_setups":
        return ScanSetup(display_name=placeholder)
    return FilmStock(display_name=placeholder)


def clone_into_personal(source: GearItem) -> GearItem:
    """A bundled item made editable: a new id and is_bundled cleared, so it saves to
    the user's own file instead of the read-only shipped one."""
    dup = copy.deepcopy(source)
    dup.id = uuid.uuid4().hex
    dup.is_bundled = False
    return dup


def gear_search_text(item: GearItem) -> str:
    """Lowercase searchable text for substring filtering."""
    parts: list[str] = []

    if isinstance(item, Camera):
        parts = [item.display_name, item.make, item.model, item.notes]
    elif isinstance(item, Lens):
        parts = [item.display_name, item.make, item.lens_model, item.notes]
        if item.focal_length_mm is not None:
            parts.append(f"{item.focal_length_mm:g}")
        if item.max_aperture is not None:
            parts.append(f"{item.max_aperture:g}")
    elif isinstance(item, Accessory):
        parts = [item.display_name, item.make, item.model, item.notes]
    elif isinstance(item, FilmStock):
        parts = [
            item.display_name,
            item.manufacturer,
            item.stock_name,
            item.notes,
            str(item.iso),
            item.format.value,
            item.color_type.value,
        ]
    elif isinstance(item, DevelopmentProcess):
        parts = [
            item.display_name,
            item.film,
            item.developer,
            item.dilution,
            f"EI {item.ei}" if item.ei else "",
            item.notes,
            PUSH_PULL_LABELS.get(item.push_pull, ""),
        ]
    elif isinstance(item, ScanSetup):
        parts = [item.display_name, item.scanning, item.notes]

    return " ".join(p.strip() for p in parts if p and str(p).strip()).lower()


def matches_gear_filter(item: GearItem, query: str) -> bool:
    needle = query.strip().lower()
    if not needle:
        return True
    return needle in gear_search_text(item)


def metadata_from_gear(
    config: MetadataConfig,
    library: GearLibrary,
    *,
    camera_id: Optional[str] = None,
    lens_id: Optional[str] = None,
    film_stock_id: Optional[str] = None,
    flash_id: Optional[str] = None,
    filter_id: Optional[str] = None,
) -> MetadataConfig:
    """Build updated MetadataConfig from gear library selections.

    Pass ``None`` (default) to leave an id unchanged; pass ``""`` to clear it.
    """
    flash_id_val = config.gear_flash_id if flash_id is None else flash_id
    filter_id_val = config.gear_filter_id if filter_id is None else filter_id
    flash = library.get_flash(flash_id_val) if flash_id_val else None
    lens_filter = library.get_filter(filter_id_val) if filter_id_val else None
    # A link the library no longer holds keeps the name it wrote; a cleared pick clears the name.
    flash_name = flash.resolved_display_name if flash else (config.gear_flash if flash_id is None else "")
    filter_name = lens_filter.resolved_display_name if lens_filter else (config.gear_filter if filter_id is None else "")
    cam_id = config.camera_id if camera_id is None else camera_id
    lens_id_val = config.lens_id if lens_id is None else lens_id
    film_id = config.film_stock_id if film_stock_id is None else film_stock_id

    # A camera kept as text has no id: a pick of other gear leaves it as it is.
    keep_camera = camera_id is None and not cam_id
    camera_make = config.camera_make if keep_camera else ""
    camera_model = config.camera_model if keep_camera else ""
    lens_make = ""
    lens_model = ""
    focal_length: Optional[float] = None
    max_aperture: Optional[float] = None
    film = config.film
    film_manufacturer = ""
    film_iso: Optional[int] = None
    film_format = config.format
    film_color_type = ""
    film_process = ""

    if cam_id:
        cam = library.get_camera(cam_id)
        if cam:
            camera_make = cam.make
            camera_model = cam.model

    if lens_id_val:
        lens = library.get_lens(lens_id_val)
        if lens:
            lens_make = lens.make
            lens_model = lens.lens_model or lens.resolved_display_name
            focal_length = lens.focal_length_mm
            max_aperture = lens.max_aperture

    if film_id:
        stock = library.get_film_stock(film_id)
        if stock:
            film = stock.full_film_label
            film_manufacturer = stock.manufacturer
            film_iso = stock.iso
            # A frame already in one of the stock's formats keeps it: a 120 roll stays 120.
            sold_in = {f.value for f in stock.all_formats}
            film_format = config.format if config.format in sold_in else stock.format.value
            film_color_type = stock.color_type.value
            film_process = stock.process

    return replace(
        config,
        camera_id=cam_id,
        lens_id=lens_id_val,
        film_stock_id=film_id,
        camera_make=camera_make,
        camera_model=camera_model,
        lens_make=lens_make,
        lens_model=lens_model,
        focal_length_mm=focal_length,
        max_aperture=max_aperture,
        film=film,
        film_manufacturer=film_manufacturer,
        film_iso=film_iso,
        format=film_format if film_id else config.format,
        film_color_type=film_color_type,
        film_process=film_process,
        gear_flash_id=flash_id_val,
        gear_flash=flash_name,
        gear_filter_id=filter_id_val,
        gear_filter=filter_name,
    )


def metadata_from_process(config: MetadataConfig, library: GearLibrary, process_id: str) -> MetadataConfig:
    """Apply a saved development recipe; an empty id clears the link, not the text."""
    process = library.get_process(process_id) if process_id else None
    if process is None:
        return replace(config, process_id="")
    return replace(
        config,
        process_id=process.id,
        developer=process.developer,
        process_dilution=process.dilution,
        push_pull=process.push_pull,
        process_time_seconds=process.time_seconds,
        process_temperature_c=process.temperature_c,
    )


def metadata_from_scan_setup(config: MetadataConfig, library: GearLibrary, scan_setup_id: str) -> MetadataConfig:
    """Apply a saved digitizing setup; an empty id clears the link, not the text."""
    setup = library.get_scan_setup(scan_setup_id) if scan_setup_id else None
    if setup is None:
        return replace(config, scanning_id="")
    return replace(config, scanning_id=setup.id, scanning=setup.scanning)
