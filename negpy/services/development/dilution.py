"""Dilution math: read a ratio, measure its parts for a volume, and scale a kit to a smaller mix."""

from __future__ import annotations

import math
import re
from typing import Optional, Sequence

_UNDILUTED = frozenset({"stock", "full strength", "undiluted", "ready", "ready to use", "neat"})
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
# Amounts from here up are measured to the milliliter, smaller ones to a tenth.
_FINE_BELOW_ML = 5.0


def parse_dilution(text: str) -> Optional[tuple[float, ...]]:
    """The parts of a dilution, the chemical first and the water last. None when unreadable.

    "1+31" and "1:31" both read (1, 31): Kodak's 1:N is one part to N parts of water, as Ilford's 1+N is.
    "1+1+100" keeps its three parts, and "stock" is the one part (1,).
    """
    raw = (text or "").strip().casefold()
    if raw in _UNDILUTED:
        return (1.0,)
    pieces = re.split(r"\s*[+:]\s*", raw)
    if not raw or any(not _NUMBER.fullmatch(piece) for piece in pieces):
        return None
    parts = [float(piece.replace(",", ".")) for piece in pieces]
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    if parts[0] <= 0 or any(part <= 0 for part in parts):
        return None
    return tuple(parts)


def round_ml(ml: float) -> float:
    """An amount as it is measured: to the milliliter from 5 mL up, to a tenth below. A half rounds up."""
    step = 1.0 if ml >= _FINE_BELOW_ML else 0.1
    return round(math.floor(ml / step + 0.5 + 1e-9) * step, 1)


def exact_amounts(parts: Sequence[float], volume_ml: float) -> tuple[float, ...]:
    """Each part's share of `volume_ml` of working solution, not rounded."""
    total = sum(parts)
    return tuple(volume_ml * part / total for part in parts)


def mix_amounts(parts: Sequence[float], volume_ml: float) -> tuple[float, ...]:
    """What to measure of each part for `volume_ml` of working solution.

    Every part but the last is rounded by round_ml. The last part, the water, is the rest, so the amounts add up to the volume.
    """
    exact = exact_amounts(parts, volume_ml)
    if len(exact) == 1:
        return (round_ml(volume_ml),)
    measured = [round_ml(amount) for amount in exact[:-1]]
    return (*measured, round(max(0.0, volume_ml - sum(measured)), 1))


def working_volume(parts: Sequence[float], chemical_ml: float) -> float:
    """How much working solution `chemical_ml` of the first part makes."""
    return chemical_ml * sum(parts) / parts[0]


def chemical_share(parts: Sequence[float]) -> float:
    """The share of the working solution that is the first part."""
    return parts[0] / sum(parts)


def scale_kit(part_amounts: Sequence[float], makes_ml: float, want_ml: float) -> Optional[tuple[tuple[float, ...], float]]:
    """A kit that makes `makes_ml` from `part_amounts`, cut to `want_ml`: each part by round_ml, then the water that fills it up.

    None when the kit's own figures do not add up.
    """
    if makes_ml <= 0 or want_ml <= 0 or any(amount < 0 for amount in part_amounts) or sum(part_amounts) > makes_ml + 1e-6:
        return None
    scaled = tuple(round_ml(amount * want_ml / makes_ml) for amount in part_amounts)
    return scaled, round(max(0.0, want_ml - sum(scaled)), 1)


def format_ml(ml: float) -> str:
    """An amount with its unit: whole milliliters without a decimal, and at most two decimals."""
    return f"{ml:.2f}".rstrip("0").rstrip(".") + " mL"
