"""Pure rules of the Film Fridge and the Chemistry shelf: dates, stock moves, cost and the time a used batch needs."""

from __future__ import annotations

import calendar
import math
import re
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional

from negpy.kernel.system.i18n import mark
from negpy.services.inventory.models import (
    COMP_NONE,
    COMP_PERCENT,
    COMP_SECONDS,
    FILM_DEVELOPED,
    KIND_DEVELOPER,
    STORAGE_FREEZER,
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

EXPIRY_OK = "ok"
EXPIRY_SOON = "soon"
EXPIRY_PAST = "past"

# Frames on one roll or sheet of a format, for a line that states no count of its own.
DEFAULT_EXPOSURES: dict[str, int] = {"35mm": 36, "120": 12, "110": 24, "4×5": 1, "8×10": 1}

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


def days_to_expiry(item: FridgeItem, today: date) -> Optional[int]:
    """Days from `today` to the last day the expiry covers, negative once that day is past. None without a readable expiry."""
    expiry = parse_expiry(item.expires)
    return None if expiry is None else (expiry - today).days


def expiry_state(item: FridgeItem, today: date, warning_days: int) -> str:
    """EXPIRY_PAST after the expiry, EXPIRY_SOON within `warning_days` of it, else EXPIRY_OK.

    Film in the Freezer is never soon, because it ages slowly there. A window of 0 days warns of nothing ahead.
    """
    days = days_to_expiry(item, today)
    if days is None:
        return EXPIRY_OK
    if days < 0:
        return EXPIRY_PAST
    return EXPIRY_SOON if days <= warning_days and warning_days > 0 and item.storage != STORAGE_FREEZER else EXPIRY_OK


def expiry_counts(inventory: Inventory, today: date) -> tuple[int, int]:
    """How many lines that hold film expire soon, and how many are past their date."""
    states = [expiry_state(item, today, inventory.expiry_warning_days) for item in inventory.fridge if item.quantity > 0]
    return states.count(EXPIRY_SOON), states.count(EXPIRY_PAST)


def total_rolls(inventory: Inventory) -> int:
    return sum(item.quantity for item in inventory.fridge)


# ── cost ────────────────────────────────────────────────────────────────


def parse_price(text: str) -> Optional[float]:
    """A price typed with a point or a comma before the decimals, to two decimals. None when unreadable or negative."""
    try:
        price = float((text or "").strip().replace(",", "."))
    except ValueError:
        return None
    return round(price, 2) if math.isfinite(price) and price >= 0 else None


def parse_exposures(text: str) -> Optional[int]:
    """A whole number of frames, one or more. None when unreadable."""
    raw = (text or "").strip()
    return int(raw) if raw.isdecimal() and int(raw) > 0 else None


def exposures_per_roll(entry: FridgeItem | FilmRecord) -> Optional[int]:
    """The count the line or roll states, else the usual one of its format. None for a format without one."""
    return entry.exposures or DEFAULT_EXPOSURES.get(entry.format)


def cost_per_frame(entry: FridgeItem | FilmRecord) -> Optional[float]:
    """None without a price or without a number of frames to divide it by."""
    exposures = exposures_per_roll(entry)
    return None if entry.price is None or not exposures else entry.price / exposures


def stock_value(inventory: Inventory) -> Optional[float]:
    """What the film in stock cost, over the lines that have a price. None when no line has one."""
    priced = [item.price * item.quantity for item in inventory.fridge if item.price is not None]
    return math.fsum(priced) if priced else None


def unpriced_lines(inventory: Inventory) -> int:
    """How many lines hold film that the stock value leaves out, because they have no price."""
    return sum(1 for item in inventory.fridge if item.price is None and item.quantity > 0)


def format_money(amount: float, currency: str = "") -> str:
    """`amount` with two decimals and the currency text: a symbol goes before the number, a code of letters after it."""
    number = str(Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    currency = currency.strip()
    if not currency:
        return number
    return f"{number} {currency}" if currency.isalpha() else f"{currency}{number}"


# ── fridge moves ────────────────────────────────────────────────────────


def restock(inventory: Inventory, record: FilmRecord) -> FridgeItem:
    """Put the roll of `record` back in stock and drop the record. The roll joins the first line of its
    film and format, or a new line that keeps the record's cost and notes. Returns that line."""
    line = next(
        (
            item
            for item in inventory.fridge
            if (item.film_stock_id, item.film, item.format) == (record.film_stock_id, record.film, record.format)
        ),
        None,
    )
    if line is None:
        line = FridgeItem(
            film_stock_id=record.film_stock_id,
            film=record.film,
            format=record.format,
            quantity=0,
            notes=record.notes,
            price=record.price,
            exposures=record.exposures,
        )
        inventory.fridge.append(line)
    line.quantity += 1
    inventory.films.remove(record)
    return line


def restock_undeveloped(inventory: Inventory) -> int:
    """Put every roll that is not developed back in stock, so the records hold developed rolls only.
    Returns how many rolls went back."""
    undeveloped = [record for record in inventory.films if record.status != FILM_DEVELOPED]
    for record in undeveloped:
        restock(inventory, record)
    return len(undeveloped)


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


def compensation_factor(batch: ChemistryBatch, used: Optional[float] = None) -> float:
    """What a percent rule multiplies the base time by after `used` rolls: the steps add, or compound when the batch says so."""
    steps = compensation_steps(batch, used)
    if batch.comp_mode != COMP_PERCENT or steps == 0:
        return 1.0
    step = batch.comp_amount / 100.0
    return (1.0 + step) ** steps if batch.comp_compound else 1.0 + step * steps


def _whole_seconds(seconds: float) -> int:
    """A half second rounds up, on any float: the epsilon covers a product that lands just under it."""
    return math.floor(seconds + 0.5 + 1e-9)


def compensated_time(base_seconds: int, batch: ChemistryBatch, used: Optional[float] = None) -> int:
    """The time the next run needs: `base_seconds` lengthened once per step the batch has reached."""
    steps = compensation_steps(batch, used)
    if steps == 0:
        return int(base_seconds)
    if batch.comp_mode == COMP_PERCENT:
        return _whole_seconds(base_seconds * compensation_factor(batch, used))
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
    """One film of a development run: the developer, the other baths it goes through, and what it does to them."""

    developer_id: str
    bath_ids: tuple[str, ...] = ()
    rolls: float = 1.0
    base_seconds: Optional[int] = None
    film: str = ""
    # The Film Fridge line the roll comes off. Empty for a film that is not in the fridge.
    fridge_item_id: str = ""
    process_id: str = ""
    dilution: str = ""
    temperature_c: Optional[float] = None
    push_pull: Optional[int] = None
    # False when the plan's own base time is all there is: an empty one then means no time, not the batch's.
    batch_time: bool = True
    # The time the run took, when the caller worked it out: it is logged in place of the batch's own.
    time_seconds: Optional[int] = None
    # A developer mixed for this run alone, which has no batch to count the run on.
    developer_name: str = ""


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
    """Record `plan`: every bath takes the rolls, and a roll taken off its Film Fridge line becomes a developed
    record with the line's cost and what was done to it.

    Returns False, and records nothing, when the plan has no film, names neither a known batch nor a developer
    mixed for the run, or names a fridge line with no roll left.
    """
    developer = inventory.get_chemistry(plan.developer_id)
    if plan.rolls <= 0 or (developer is None and not plan.developer_name.strip()):
        return False
    line = inventory.get_fridge_item(plan.fridge_item_id) if plan.fridge_item_id else None
    if plan.fridge_item_id and (line is None or line.quantity < 1):
        return False
    seconds = plan.time_seconds if plan.time_seconds is not None else planned_time(inventory, plan)
    stamp = today.isoformat()
    record = None
    if line is not None:
        line.quantity -= 1
        record = FilmRecord(
            film_stock_id=line.film_stock_id,
            film=line.film,
            format=line.format,
            status=FILM_DEVELOPED,
            push_pull=plan.push_pull or 0,
            developed_on=stamp,
            process_id=plan.process_id,
            chemistry_id=developer.id if developer else "",
            developer=developer.label if developer else plan.developer_name.strip(),
            dilution=plan.dilution or (developer.dilution if developer else ""),
            time_seconds=seconds,
            temperature_c=plan.temperature_c if plan.temperature_c is not None or developer is None else developer.temperature_c,
            price=line.price,
            exposures=line.exposures,
        )
        inventory.films.insert(0, record)
    film = record.label if record is not None else plan.film
    record_id = record.id if record is not None else ""
    if developer is not None:
        developer.uses.append(ChemistryUse(date=stamp, rolls=plan.rolls, film=film, film_record_id=record_id, time_seconds=seconds))
    for bath_id in dict.fromkeys(plan.bath_ids):
        bath = inventory.get_chemistry(bath_id)
        if bath is not None and bath is not developer:
            bath.uses.append(ChemistryUse(date=stamp, rolls=plan.rolls, film=film, film_record_id=record_id))
    return True


def remove_use(batch: ChemistryBatch, use_id: str, inventory: Optional[Inventory] = None) -> bool:
    """Take one run off the log of `batch`. With `inventory`, the roll that run developed in this batch goes back
    in stock. A roll the Library holds a scan of stays developed, without the process the run gave it."""
    use = next((entry for entry in batch.uses if entry.id == use_id), None)
    if use is None:
        return False
    batch.uses = [entry for entry in batch.uses if entry.id != use_id]
    if inventory is None or not use.film_record_id:
        return True
    record = inventory.get_film(use.film_record_id)
    if record is None or record.chemistry_id != batch.id:
        return True
    if not record.roll_id:
        restock(inventory, record)
        return True
    inventory.films[inventory.films.index(record)] = replace(
        record,
        developed_on="",
        process_id="",
        chemistry_id="",
        developer="",
        dilution="",
        time_seconds=None,
        temperature_c=None,
    )
    return True
