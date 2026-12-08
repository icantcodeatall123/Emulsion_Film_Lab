"""Rules that follow from a film's color type and development process."""

from __future__ import annotations

import math
from typing import Optional

from negpy.features.metadata.gear_models import FilmColorType
from negpy.features.metadata.models import MetadataConfig
from negpy.features.process.models import ProcessMode

PROCESSES: tuple[str, ...] = ("C-41", "E-6", "B&W", "ECN-2", "K-14", "Instant")

# Dye images let infrared through; silver, Kodachrome's dyes and instant film block it.
_IR_CLEAN_PROCESSES = frozenset({"C-41", "E-6", "ECN-2"})
_IR_BLOCKED_PROCESSES = frozenset({"B&W", "K-14", "Instant"})
_MONO_TYPES = frozenset({FilmColorType.BW_NEGATIVE, FilmColorType.BW_SLIDE})

# ISO speeds in third stops, so a pushed EI reads as the number on a light meter.
_SPEEDS: tuple[int, ...] = (
    3, 4, 5, 6, 8, 10, 12, 16, 20, 25, 32, 40, 50, 64, 80, 100, 125, 160, 200, 250, 320, 400,
    500, 640, 800, 1000, 1250, 1600, 2000, 2500, 3200, 4000, 5000, 6400, 8000, 10000, 12800,
    16000, 20000, 25600, 51200,
)  # fmt: skip


def process_mode_for(color_type: str) -> Optional[tuple[ProcessMode, bool]]:
    """The (process mode, B&W slide) a film type renders with, or None when the type says nothing."""
    kind = FilmColorType.from_storage(color_type) if color_type else FilmColorType.OTHER
    return {
        FilmColorType.COLOR_NEGATIVE: (ProcessMode.C41, False),
        FilmColorType.BW_NEGATIVE: (ProcessMode.BW, False),
        FilmColorType.COLOR_SLIDE: (ProcessMode.E6, False),
        FilmColorType.BW_SLIDE: (ProcessMode.E6, True),
    }.get(kind)


def color_type_for(mode: ProcessMode, slide_bw: bool) -> FilmColorType:
    if mode == ProcessMode.E6:
        return FilmColorType.BW_SLIDE if slide_bw else FilmColorType.COLOR_SLIDE
    return FilmColorType.BW_NEGATIVE if mode == ProcessMode.BW else FilmColorType.COLOR_NEGATIVE


def ir_usable(film_process: str, film_color_type: str) -> bool:
    """Whether an infrared dust scan sees through this film. Unknown film counts as usable."""
    if film_process in _IR_CLEAN_PROCESSES:
        return True
    if film_process in _IR_BLOCKED_PROCESSES:
        return False
    if not film_color_type:
        return True
    return FilmColorType.from_storage(film_color_type) not in _MONO_TYPES


def ir_blocked(meta: MetadataConfig) -> bool:
    """True when the frame's stated film cannot use infrared dust removal."""
    return not ir_usable(meta.film_process, meta.film_color_type)


def is_mono_film(meta: MetadataConfig) -> bool:
    return bool(meta.film_color_type) and FilmColorType.from_storage(meta.film_color_type) in _MONO_TYPES


def exposure_index(iso: Optional[int], push_pull: int) -> Optional[int]:
    """The speed a roll was exposed at: box ISO moved by whole stops, read as the nearest meter speed."""
    if not iso or iso <= 0:
        return None
    if push_pull == 0:
        return iso
    target = math.log2(iso) + push_pull
    return min(_SPEEDS, key=lambda s: abs(math.log2(s) - target))


def film_mismatch(meta: MetadataConfig, measured_color: Optional[bool]) -> str:
    """How the measured scan disagrees with the stated film: "color", "mono" or "".

    Chromogenic B&W film carries a dye image on a colored base, so its color reading proves nothing.
    Negative against slide is not compared: a scanner file reads as either.
    """
    if measured_color is None or not meta.film_color_type:
        return ""
    kind = FilmColorType.from_storage(meta.film_color_type)
    if kind == FilmColorType.OTHER:
        return ""
    mono = kind in _MONO_TYPES
    if mono and meta.film_process == "C-41":
        return ""
    if mono and measured_color:
        return "color"
    if not mono and not measured_color:
        return "mono"
    return ""
