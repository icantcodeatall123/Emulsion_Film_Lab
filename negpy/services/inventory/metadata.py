"""What a film record says about the frames scanned from it."""

from __future__ import annotations

from dataclasses import replace

from negpy.features.metadata.gear_logic import metadata_from_gear
from negpy.features.metadata.gear_models import GearLibrary
from negpy.features.metadata.models import FORMAT_OPTIONS, MetadataConfig
from negpy.services.inventory.models import FILM_DEVELOPED, FilmRecord


def has_process(record: FilmRecord) -> bool:
    """Whether `record` says how the roll was developed. A roll set to Developed by hand says nothing."""
    return record.status == FILM_DEVELOPED and bool(record.chemistry_id or record.developer or record.time_seconds is not None)


def metadata_from_film(config: MetadataConfig, library: GearLibrary, record: FilmRecord) -> MetadataConfig:
    """Fill camera, film stock and format from `record`, and the process fields when it holds them.

    A camera or stock the gear library no longer holds keeps its name as text and clears the link.
    """
    camera = library.get_camera(record.camera_id) if record.camera_id else None
    stock = library.get_film_stock(record.film_stock_id) if record.film_stock_id else None
    meta = metadata_from_gear(
        config,
        library,
        camera_id=camera.id if camera else ("" if record.camera else None),
        film_stock_id=stock.id if stock else "",
    )
    if camera is None and record.camera:
        meta = replace(meta, camera_model=record.camera)
    if stock is None:
        meta = replace(meta, film=record.film)
    if record.format in FORMAT_OPTIONS[1:]:
        meta = replace(meta, format=record.format, format_other="" if record.format != "Other" else meta.format_other)
    meta = replace(meta, push_pull=record.push_pull)
    if not has_process(record):
        return meta
    return replace(
        meta,
        process_id=record.process_id if library.get_process(record.process_id) else "",
        developer=record.developer,
        process_dilution=record.dilution,
        process_time_seconds=record.time_seconds,
        process_temperature_c=record.temperature_c,
    )


def film_summary(record: FilmRecord) -> str:
    """One line that names a film record in a list: film, format, camera, and the date it was developed or else loaded."""
    day = record.developed_on.strip() or record.loaded_on.strip()
    return " · ".join(part for part in (record.label, record.format.strip(), record.camera.strip(), day) if part)
