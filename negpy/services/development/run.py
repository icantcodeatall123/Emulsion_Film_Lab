"""Logs one development run of several films through the inventory's own log."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional

from negpy.services.development.chemistry import standard_rolls
from negpy.services.inventory.logic import DevelopmentPlan, log_development
from negpy.services.inventory.models import Inventory


@dataclass(frozen=True)
class Run:
    """What was done: the developer, the other baths, the films, and the time and temperature they got."""

    developer_id: str = ""  # a Chemistry batch, or empty for a developer mixed for this run alone
    developer_name: str = ""
    bath_ids: tuple[str, ...] = ()
    lines: tuple[tuple[str, int], ...] = ()  # (Film Fridge line id, rolls taken off it)
    other_films: int = 0  # films that are not in the Film Fridge
    other_film_name: str = ""
    process_id: str = ""
    dilution: str = ""
    time_seconds: Optional[int] = None
    temperature_c: Optional[float] = None
    push_pull: Optional[int] = None


def _counts(run: Run) -> dict[str, int]:
    """The rolls of each line, a line named twice counted once with both counts."""
    counts: dict[str, int] = {}
    for item_id, count in run.lines:
        counts[item_id] = counts.get(item_id, 0) + max(0, count)
    return counts


def run_rolls(inventory: Inventory, run: Run) -> float:
    """The run in the unit a capacity counts in: each Fridge roll by its length, each other film as one roll.
    A line gives no more rolls than it holds."""
    total = 0.0
    for item_id, count in _counts(run).items():
        line = inventory.get_fridge_item(item_id)
        if line is not None:
            total += standard_rolls(line) * min(count, line.quantity)
    return total + max(0, run.other_films)


def log_run(inventory: Inventory, run: Run, today: date) -> int:
    """Log every film of `run`: each roll leaves its Film Fridge line as a developed record, and every bath counts the rolls.

    Returns the number of films logged. 0 means nothing was recorded.
    """
    logged = 0
    for item_id, count in _counts(run).items():
        line = inventory.get_fridge_item(item_id)
        if line is None:
            continue
        for _ in range(count):
            if not log_development(inventory, _plan(run, rolls=standard_rolls(line), film=line.label, fridge_item_id=line.id), today):
                break
            logged += 1
    if run.other_films > 0 and log_development(
        inventory, _plan(run, rolls=float(run.other_films), film=run.other_film_name.strip()), today
    ):
        logged += run.other_films
    return logged


def _plan(run: Run, *, rolls: float, film: str, fridge_item_id: str = "") -> DevelopmentPlan:
    return DevelopmentPlan(
        developer_id=run.developer_id,
        developer_name=run.developer_name,
        bath_ids=run.bath_ids,
        rolls=rolls,
        film=film,
        fridge_item_id=fridge_item_id,
        process_id=run.process_id,
        dilution=run.dilution,
        temperature_c=run.temperature_c,
        push_pull=run.push_pull,
        batch_time=False,
        time_seconds=run.time_seconds,
    )
