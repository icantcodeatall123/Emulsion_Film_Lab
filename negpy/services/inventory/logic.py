"""Pure rules of the Film Fridge and the Chemistry shelf: dates, stock moves and the time a used batch needs."""

from __future__ import annotations

import calendar
import math
import re
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Optional

from negpy.kernel.system.i18n import mark
from negpy.services.inventory.models import (
    COMP_NONE,
    COMP_PERCENT,
    COMP_SECONDS,
    FILM_DEVELOPED,
    FILM_EXPOSED,
    FILM_LOADED,
    KIND_DEVELOPER,
    ChemistryBatch,
    ChemistryUse,
    FilmRecord,
    FridgeItem,
    Inventory,
)

DATE_HINT = mark("YYYY-MM-DD")
EXPIRY_HINT = mark("YYYY, YYYY-MM or YYYY-MM-DD")
# The unit every capacity and every use counts in: the film area makers rate their chemistry by.
ROLL_UNIT_HINT = mark("One roll is a 36-exposure 35mm roll, a 120 roll, one 8×10 sheet or four 4×5 sheets.")

# A batch this far through its capacity or its shelf life is flagged before it is spent.
NEAR_LIMIT = 0.8
EXPIRY_WARNING_DAYS = 60

STATUS_FRESH = "fresh"
STATUS_LOW = "low"
STATUS_SPENT = "spent"
STATUS_EXPIRED = "expired"
STATUS_RETIRED = "retired"

_DATE_RE = re.compile(r"^(\d{4})(?:-(\d{1,2}))?(?:-(\d{1,2}))?$")


def parse_date(text: str) -> Optional[date]:
    """A full YYYY-MM-DD date. None when unreadable."""
    match = _DATE_RE.match((text or "").strip())
    if not match or match.group(2) is None or match.group(3) is None:
        return None
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None


def parse_expiry(text: str) -> Optional[date]:
    """The last day a YYYY, YYYY-MM or YYYY-MM-DD expiry covers. None when unreadable."""
    match = _DATE_RE.match((text or "").strip())
    if not match:
        return None
    year = int(match.group(1))
    month = int(match.group(2)) if match.group(2) else 12
    try:
        day = int(match.group(3)) if match.group(3) else calendar.monthrange(year, month)[1]
        return date(year, month, day)
    except (ValueError, calendar.IllegalMonthError):
        return None


def normalize_date(text: str, parse=parse_date) -> Optional[str]:
    """The text as typed when it reads as a date, "" when blank, None when unreadable."""
    raw = (text or "").strip()
    if not raw:
        return ""
    return raw if parse(raw) is not None else None


def is_expired(item: FridgeItem, today: date) -> bool:
    expiry = parse_expiry(item.expires)
    return expiry is not None and expiry < today


def expires_soon(item: FridgeItem, today: date) -> bool:
    expiry = parse_expiry(item.expires)
    return expiry is not None and today <= expiry <= today + timedelta(days=EXPIRY_WARNING_DAYS)


def total_rolls(inventory: Inventory) -> int:
    return sum(item.quantity for item in inventory.fridge)


# ── fridge moves ────────────────────────────────────────────────────────


def load_film(inventory: Inventory, item_id: str, *, camera_id: str, camera: str, today: date) -> Optional[FilmRecord]:
    """Take one roll of a fridge item out and start its record. None when the item has none left."""
    item = inventory.get_fridge_item(item_id)
    if item is None or item.quantity < 1:
        return None
    item.quantity -= 1
    record = FilmRecord(
        film_stock_id=item.film_stock_id,
        film=item.film,
        format=item.format,
        camera_id=camera_id,
        camera=camera,
        loaded_on=today.isoformat(),
        status=FILM_LOADED,
    )
    inventory.films.insert(0, record)
    return record


def return_film(inventory: Inventory, film_id: str) -> bool:
    """Put an undeveloped roll back in stock, on the fridge line it came from when one still matches."""
    record = inventory.get_film(film_id)
    if record is None or record.status == FILM_DEVELOPED:
        return False
    line = next(
        (
            item
            for item in inventory.fridge
            if (item.film_stock_id, item.film, item.format) == (record.film_stock_id, record.film, record.format)
        ),
        None,
    )
    if line is not None:
        line.quantity += 1
    else:
        inventory.fridge.append(FridgeItem(film_stock_id=record.film_stock_id, film=record.film, format=record.format, quantity=1))
    inventory.films.remove(record)
    return True


# ── chemistry ───────────────────────────────────────────────────────────


def rolls_used(batch: ChemistryBatch) -> float:
    return sum(use.rolls for use in batch.uses)


def compensation_steps(batch: ChemistryBatch, used: Optional[float] = None) -> int:
    """How many times the batch's rule has applied after `used` rolls (the batch's own log by default)."""
    if batch.comp_mode == COMP_NONE or batch.comp_amount <= 0 or batch.comp_every <= 0:
        return 0
    used = rolls_used(batch) if used is None else used
    # The epsilon keeps a float sum such as 0.25 * 4 on its step.
    return max(0, math.floor(used / batch.comp_every + 1e-9))


def _whole_seconds(seconds: float) -> int:
    """A half second rounds up, on any float: the epsilon covers a product that lands just under it."""
    return math.floor(seconds + 0.5 + 1e-9)


def compensated_time(base_seconds: int, batch: ChemistryBatch, used: Optional[float] = None) -> int:
    """The time the next run needs: `base_seconds` lengthened once per step the batch has reached."""
    steps = compensation_steps(batch, used)
    if steps == 0:
        return int(base_seconds)
    if batch.comp_mode == COMP_PERCENT:
        return _whole_seconds(base_seconds * (1.0 + batch.comp_amount / 100.0 * steps))
    if batch.comp_mode == COMP_SECONDS:
        return _whole_seconds(base_seconds + batch.comp_amount * steps)
    return int(base_seconds)


def expires_on(batch: ChemistryBatch) -> Optional[date]:
    mixed = parse_date(batch.mixed_on)
    if mixed is None or not batch.shelf_life_days or batch.shelf_life_days <= 0:
        return None
    return mixed + timedelta(days=batch.shelf_life_days)


def age_days(batch: ChemistryBatch, today: date) -> Optional[int]:
    mixed = parse_date(batch.mixed_on)
    return None if mixed is None else max(0, (today - mixed).days)


def remaining_rolls(batch: ChemistryBatch) -> Optional[float]:
    if batch.one_shot or not batch.capacity_rolls or batch.capacity_rolls <= 0:
        return None
    return max(0.0, batch.capacity_rolls - rolls_used(batch))


def batch_status(batch: ChemistryBatch, today: date) -> str:
    """Retired, expired, spent, low or fresh, the first that holds."""
    if batch.retired:
        return STATUS_RETIRED
    expiry = expires_on(batch)
    if expiry is not None and expiry < today:
        return STATUS_EXPIRED
    remaining = remaining_rolls(batch)
    if remaining is not None and batch.capacity_rolls:
        if remaining <= 0:
            return STATUS_SPENT
        if rolls_used(batch) >= NEAR_LIMIT * batch.capacity_rolls:
            return STATUS_LOW
    mixed = parse_date(batch.mixed_on)
    if expiry is not None and mixed is not None and batch.shelf_life_days:
        if (today - mixed).days >= NEAR_LIMIT * batch.shelf_life_days:
            return STATUS_LOW
    return STATUS_FRESH


def is_developer(batch: ChemistryBatch) -> bool:
    return batch.kind == KIND_DEVELOPER


@dataclass(frozen=True)
class DevelopmentPlan:
    """One development run: the developer, the other baths it goes through, and what it does to them."""

    developer_id: str
    bath_ids: tuple[str, ...] = ()
    rolls: float = 1.0
    base_seconds: Optional[int] = None
    film: str = ""
    film_record_id: str = ""
    process_id: str = ""
    dilution: str = ""
    temperature_c: Optional[float] = None
    push_pull: Optional[int] = None
    # False when the plan's own base time is all there is: an empty one then means no time, not the batch's.
    batch_time: bool = True


def planned_time(inventory: Inventory, plan: DevelopmentPlan) -> Optional[int]:
    """The developer time for `plan`, from its base time or else the batch's own. None when neither is set."""
    batch = inventory.get_chemistry(plan.developer_id)
    if batch is None:
        return None
    base = plan.base_seconds
    if base is None and plan.batch_time:
        base = batch.base_time_seconds
    return None if base is None else compensated_time(base, batch)


def log_development(inventory: Inventory, plan: DevelopmentPlan, today: date) -> bool:
    """Record `plan`: every bath takes the rolls, and the film record, when one is named, becomes Developed.

    Returns False, and records nothing, when the plan names no known developer or no film.
    """
    developer = inventory.get_chemistry(plan.developer_id)
    if developer is None or plan.rolls <= 0:
        return False
    seconds = planned_time(inventory, plan)
    stamp = today.isoformat()
    developer.uses.append(
        ChemistryUse(date=stamp, rolls=plan.rolls, film=plan.film, film_record_id=plan.film_record_id, time_seconds=seconds)
    )
    for bath_id in dict.fromkeys(plan.bath_ids):
        bath = inventory.get_chemistry(bath_id)
        if bath is not None and bath is not developer:
            bath.uses.append(ChemistryUse(date=stamp, rolls=plan.rolls, film=plan.film, film_record_id=plan.film_record_id))
    record = inventory.get_film(plan.film_record_id) if plan.film_record_id else None
    if record is not None:
        index = inventory.films.index(record)
        inventory.films[index] = replace(
            record,
            status=FILM_DEVELOPED,
            developed_on=stamp,
            process_id=plan.process_id,
            chemistry_id=developer.id,
            developer=developer.label,
            dilution=plan.dilution or developer.dilution,
            time_seconds=seconds,
            temperature_c=plan.temperature_c if plan.temperature_c is not None else developer.temperature_c,
            push_pull=record.push_pull if plan.push_pull is None else plan.push_pull,
        )
    return True


def remove_use(batch: ChemistryBatch, use_id: str, inventory: Optional[Inventory] = None) -> bool:
    """Take one run off the log of `batch`. With `inventory`, the roll that run developed in this
    batch goes back to Exposed, without the process the run gave it."""
    use = next((entry for entry in batch.uses if entry.id == use_id), None)
    if use is None:
        return False
    batch.uses = [entry for entry in batch.uses if entry.id != use_id]
    record = inventory.get_film(use.film_record_id) if inventory is not None and use.film_record_id else None
    if record is not None and record.status == FILM_DEVELOPED and record.chemistry_id == batch.id:
        inventory.films[inventory.films.index(record)] = replace(
            record,
            status=FILM_EXPOSED,
            developed_on="",
            process_id="",
            chemistry_id="",
            developer="",
            dilution="",
            time_seconds=None,
            temperature_c=None,
        )
    return True
