"""How much solution a tank needs, whether a mix holds enough developer, and a maker's per-liter rules at the mixed volume."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from datetime import date
from typing import Optional, Sequence

from negpy.kernel.system.i18n import tr
from negpy.kernel.system.text import count_of, plural
from negpy.services.development.dilution import chemical_share, format_ml, mix_amounts, parse_dilution
from negpy.services.development.models import SCALE_AMOUNT, Dilution, Kit, Product, ReuseRule, Tank
from negpy.services.inventory.logic import DEFAULT_EXPOSURES, remaining_rolls
from negpy.services.inventory.models import (
    CHEMISTRY_KINDS,
    COMP_NONE,
    COMP_PERCENT,
    KIND_DEVELOPER,
    ChemistryBatch,
    FilmRecord,
    FridgeItem,
)

AGITATION_HAND = "hand"
AGITATION_AGO = "ago"
AGITATION_ROTARY = "rotary"
AGITATIONS: tuple[str, ...] = (AGITATION_HAND, AGITATION_AGO, AGITATION_ROTARY)

FORMAT_35MM = "35mm"
FORMAT_120 = "120"


@dataclass(frozen=True)
class Load:
    """The films of one run, by the reel they take."""

    films_35mm: int = 0
    films_120: int = 0
    films_other: int = 0  # sheets and formats the tank figures do not cover

    @property
    def films(self) -> int:
        return self.films_35mm + self.films_120 + self.films_other


@dataclass(frozen=True)
class VolumeNeed:
    """The least solution for a load. `ml` is None where no verified figure exists, and `reason` says which one is missing."""

    ml: Optional[int]
    reason: str
    source: str = ""
    source_name: str = ""


def load_of(formats: list[str]) -> Load:
    return Load(
        films_35mm=sum(1 for fmt in formats if fmt == FORMAT_35MM),
        films_120=sum(1 for fmt in formats if fmt == FORMAT_120),
        films_other=sum(1 for fmt in formats if fmt not in (FORMAT_35MM, FORMAT_120)),
    )


def rolls_text(rolls: float) -> str:
    """A count of rolls with its noun: "1 roll", "2.5 rolls"."""
    return f"{rolls:g} {plural(1 if rolls == 1 else 2, 'roll')}"


def standard_rolls(entry: FridgeItem | FilmRecord) -> float:
    """A roll in the unit makers rate chemistry by: a 36-exposure 35mm roll is one, a shorter one its share."""
    if entry.format == FORMAT_35MM and entry.exposures:
        return entry.exposures / DEFAULT_EXPOSURES[FORMAT_35MM]
    return 1.0


def needed_volume(tank: Optional[Tank], agitation: str, load: Load) -> VolumeNeed:
    """AGO in roll mode needs the tank's own minimum, whatever the number of films. Upright, each film adds its share."""
    if tank is None:
        return VolumeNeed(None, tr("Choose a tank to see the volume it needs."))
    if agitation == AGITATION_AGO:
        if tank.ago_roll_ml is None:
            return VolumeNeed(None, tr("No AGO volume is known for this tank. Type the volume."))
        return VolumeNeed(
            tank.ago_roll_ml,
            tr("AGO in roll mode needs {volume} in this tank, for one film or a full tank.", volume=format_ml(tank.ago_roll_ml)),
            tank.source,
            tank.source_name,
        )
    if agitation == AGITATION_ROTARY:
        if tank.rotary_ml is None:
            return VolumeNeed(None, tr("No rotary volume is known for this tank. Type the volume from the processor's manual."))
        return VolumeNeed(
            tank.rotary_ml, tr("This tank needs {volume} for rotation.", volume=format_ml(tank.rotary_ml)), tank.source, tank.source_name
        )
    source, source_name = tank.upright_source or tank.source, tank.upright_source_name or tank.source_name
    if tank.upright_ml is not None:
        return VolumeNeed(tank.upright_ml, tr("This tank needs {volume} upright.", volume=format_ml(tank.upright_ml)), source, source_name)
    if load.films == 0:
        return VolumeNeed(None, tr("Choose the films to see the volume they need."))
    if load.films_other or (load.films_35mm and tank.upright_ml_per_35mm is None) or (load.films_120 and tank.upright_ml_per_120 is None):
        return VolumeNeed(None, tr("No verified upright volume for these films. Read it under the tank and type it."))
    total = load.films_35mm * (tank.upright_ml_per_35mm or 0) + load.films_120 * (tank.upright_ml_per_120 or 0)
    return VolumeNeed(total, tr("Upright, these films need {volume}.", volume=format_ml(total)), source, source_name)


def tank_fits(tank: Optional[Tank], load: Load) -> Optional[str]:
    """A plain warning when the load is more than the tank is known to hold, else None."""
    if tank is None:
        return None
    # A tank states one count for each format, so each format is checked on its own.
    if tank.films_35mm is not None and load.films_35mm > tank.films_35mm:
        return tr("This tank holds {value} of 35mm film at most.", value=count_of(tank.films_35mm, "roll"))
    if tank.films_120 is not None and load.films_120 > tank.films_120:
        return tr("This tank holds {value} of 120 film at most.", value=count_of(tank.films_120, "roll"))
    return None


# ── the developer in the mix ─────────────────────────────────────────────


@dataclass(frozen=True)
class MixCheck:
    """What a mix holds for each roll against the maker's minimum."""

    chemical_ml: float  # undiluted chemical in the mix
    per_roll_ml: Optional[float]
    minimum_ml: Optional[float]
    enough: bool = True
    extra_time_percent: float = 0.0  # the maker's price for a mix under its full minimum
    needed_volume_ml: Optional[int] = None  # the working solution that meets the minimum
    warnings: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()


def chemical_word(product: Optional[Product]) -> str:
    """What the undiluted chemical is called: stock for a developer mixed from powder, else concentrate."""
    return tr("stock") if product is not None and product.dilutes_from == "stock" else tr("concentrate")


def measure_text(product: Optional[Product], parts: Sequence[float], volume_ml: float) -> str:
    """One sentence that says what to measure for `volume_ml` of working solution."""
    amounts = mix_amounts(parts, volume_ml)
    if len(amounts) == 1:
        return tr("Use {volume} as it is, with no water.", volume=format_ml(amounts[0]))
    if len(amounts) == 2:
        return tr(
            "Measure {chemical} of {word} and {water} of water for {volume}.",
            chemical=format_ml(amounts[0]),
            word=chemical_word(product),
            water=format_ml(amounts[1]),
            volume=format_ml(volume_ml),
        )
    return tr(
        "Measure {parts}, then {water} of water for {volume}.",
        parts=" + ".join(format_ml(amount) for amount in amounts[:-1]),
        water=format_ml(amounts[-1]),
        volume=format_ml(volume_ml),
    )


def check_mix(product: Optional[Product], dilution: str, volume_ml: float, rolls: float) -> Optional[MixCheck]:
    """None when the dilution is unreadable or there is no volume."""
    parts = parse_dilution(dilution)
    if parts is None or volume_ml <= 0:
        return None
    share = chemical_share(parts)
    chemical = volume_ml * share
    per_roll = chemical / rolls if rolls > 0 else None
    if product is None:
        return MixCheck(chemical_ml=chemical, per_roll_ml=per_roll, minimum_ml=None)

    warnings: list[str] = []
    notes: list[str] = []
    word = chemical_word(product)
    if product.min_per_mix_ml and len(parts) > 1 and chemical < product.min_per_mix_ml - 1e-6:
        warnings.append(
            tr(
                "{maker} says not to measure less than {minimum} of {product}. This mix takes {amount}.",
                maker=product.maker,
                minimum=format_ml(product.min_per_mix_ml),
                product=product.name,
                amount=format_ml(chemical),
            )
        )

    rule = product.min_per_roll
    if rule is not None and rule.ratio and parse_dilution(rule.ratio) != parts:
        rule = None
    if rule is None or per_roll is None:
        return MixCheck(chemical_ml=chemical, per_roll_ml=per_roll, minimum_ml=None, warnings=tuple(warnings))

    needed = math.ceil(rule.ml * rolls / share - 1e-6)
    if per_roll >= rule.ml - 1e-6:
        return MixCheck(chemical_ml=chemical, per_roll_ml=per_roll, minimum_ml=rule.ml, needed_volume_ml=needed, warnings=tuple(warnings))

    values = {
        "product": product.name,
        "minimum": format_ml(rule.ml),
        "word": word,
        "amount": format_ml(per_roll),
        "volume": format_ml(needed),
    }
    extra = 0.0
    if rule.reduced_ml is not None and per_roll >= rule.reduced_ml - 1e-6:
        extra = rule.reduced_percent
        notes.append(
            tr(
                "{product} asks for {minimum} of {word} per roll. This mix holds {amount} per roll, which the maker allows with {percent}% more time.",
                percent=f"{extra:g}",
                **values,
            )
        )
    elif rule.derived:
        warnings.append(
            tr(
                "This mix holds {amount} of {word} per roll. The maker's capacity figures work out to {minimum} per roll: "
                "use {volume} of solution, a stronger dilution or fewer films.",
                **values,
            )
        )
    else:
        warnings.append(
            tr(
                "{product} needs at least {minimum} of {word} per roll. This mix holds {amount} per roll: "
                "use {volume} of solution, a stronger dilution or fewer films.",
                **values,
            )
        )
    return MixCheck(
        chemical_ml=chemical,
        per_roll_ml=per_roll,
        minimum_ml=rule.ml,
        enough=extra > 0,
        extra_time_percent=extra,
        needed_volume_ml=needed,
        warnings=tuple(warnings),
        notes=tuple(notes),
    )


# ── a maker's per-liter rules at the mixed volume ────────────────────────


def scaled_capacity(capacity_rolls: Optional[float], per_ml: float, volume_ml: float) -> Optional[float]:
    """The rolls a batch of `volume_ml` develops, from the maker's figure for `per_ml`. One decimal."""
    if not capacity_rolls or capacity_rolls <= 0 or per_ml <= 0 or volume_ml <= 0:
        return None
    return round(capacity_rolls * volume_ml / per_ml, 1)


def scaled_reuse(rule: Optional[ReuseRule], volume_ml: float) -> Optional[ReuseRule]:
    """`rule` for a batch of `volume_ml`: a rule for each group of rolls keeps its amount and shrinks the group,
    a rule for each roll keeps the roll and grows the amount."""
    if rule is None or rule.mode == COMP_NONE or volume_ml <= 0:
        return None
    ratio = volume_ml / rule.per_ml
    if rule.scale == SCALE_AMOUNT:
        return replace(rule, amount=round(rule.amount / ratio, 2), per_ml=volume_ml)
    return replace(rule, every_rolls=round(rule.every_rolls * ratio, 2), per_ml=volume_ml)


def reuse_text(rule: Optional[ReuseRule]) -> str:
    """The reuse step in plain words, or "" without one."""
    if rule is None or rule.mode == COMP_NONE or rule.amount <= 0:
        return ""
    amount, every = f"{rule.amount:g}", rolls_text(rule.every_rolls)
    if rule.mode == COMP_PERCENT:
        if rule.compound:
            return tr("{amount}% more time after every {every}, on top of the time before", amount=amount, every=every)
        return tr("{amount}% more time after every {every}", amount=amount, every=every)
    return tr("{amount} s more time after every {every}", amount=amount, every=every)


def rate_text(rule: Optional[ReuseRule]) -> str:
    """The reuse step as a rate: "10% per roll", "15 s per 4 rolls". "" without one."""
    if rule is None or rule.mode == COMP_NONE or rule.amount <= 0:
        return ""
    amount, every = f"{rule.amount:g}", rolls_text(rule.every_rolls)
    per_roll = abs(rule.every_rolls - 1.0) < 1e-9
    if rule.mode == COMP_PERCENT:
        rate = tr("{amount}% per roll", amount=amount) if per_roll else tr("{amount}% per {every}", amount=amount, every=every)
        return tr("{rate}, compounded", rate=rate) if rule.compound else rate
    return tr("{amount} s per roll", amount=amount) if per_roll else tr("{amount} s per {every}", amount=amount, every=every)


def scaled_rules_text(dilution: Optional[Dilution], kit: Optional[Kit], volume_ml: float) -> str:
    """The maker's per-liter capacity and reuse step at `volume_ml`, in plain words. "" for a one-shot dilution."""
    if kit is not None:
        capacity, rule = scaled_capacity(kit.capacity_rolls, kit.capacity_per_ml, volume_ml), scaled_reuse(kit.reuse, volume_ml)
    elif dilution is not None and not dilution.one_shot:
        capacity = scaled_capacity(dilution.capacity_rolls, dilution.capacity_per_ml, volume_ml)
        rule = scaled_reuse(dilution.reuse, volume_ml)
    else:
        return ""
    parts = []
    if capacity is not None:
        parts.append(tr("{volume} of it develops {rolls}.", volume=format_ml(volume_ml), rolls=rolls_text(capacity)))
    if rule is not None:
        parts.append(tr("Reuse step at {volume}: {rule}.", volume=format_ml(volume_ml), rule=reuse_text(rule)))
    return " ".join(parts)


def batch_rule(batch: ChemistryBatch) -> Optional[ReuseRule]:
    """The reuse rule a batch holds, as a ReuseRule."""
    if batch.comp_mode == COMP_NONE or batch.comp_amount <= 0:
        return None
    return ReuseRule(
        mode=batch.comp_mode,
        amount=batch.comp_amount,
        every_rolls=batch.comp_every,
        per_ml=float(batch.volume_ml or 1000),
        compound=batch.comp_compound,
    )


def _apply_rule(batch: ChemistryBatch, rule: Optional[ReuseRule]) -> None:
    if rule is None:
        return
    batch.comp_mode = rule.mode
    batch.comp_amount = rule.amount
    batch.comp_every = max(0.01, rule.every_rolls)
    batch.comp_compound = rule.compound


def batch_from_product(product: Product, dilution: Dilution, volume_ml: int, today: date) -> ChemistryBatch:
    """A Chemistry batch of `volume_ml`, with the maker's capacity and reuse rule at that volume."""
    batch = ChemistryBatch(
        name=" ".join(part for part in (product.name, dilution.label) if part),
        kind=product.kind if product.kind in CHEMISTRY_KINDS else "Other",
        process=product.process,
        dilution=dilution.ratio,
        volume_ml=volume_ml,
        mixed_on=today.isoformat(),
        shelf_life_days=product.shelf_life_days,
        one_shot=dilution.one_shot,
        capacity_rolls=None if dilution.one_shot else scaled_capacity(dilution.capacity_rolls, dilution.capacity_per_ml, volume_ml),
        product_id=product.id,
    )
    if not dilution.one_shot:
        _apply_rule(batch, scaled_reuse(dilution.reuse, volume_ml))
    return batch


def batch_from_kit(kit: Kit, volume_ml: int, today: date, rotary: bool = False) -> ChemistryBatch:
    """A Chemistry batch for the developer of `kit`, with the kit's time, capacity and reuse rule at `volume_ml`."""
    step = kit.developer_step()
    batch = ChemistryBatch(
        name=" ".join(part for part in (kit.name, step.name if step else "") if part),
        kind=KIND_DEVELOPER,
        process=kit.process,
        volume_ml=volume_ml,
        mixed_on=today.isoformat(),
        capacity_rolls=scaled_capacity(kit.capacity_rolls, kit.capacity_per_ml, volume_ml),
        base_time_seconds=kit.developer_seconds(rotary),
        temperature_c=kit.reference(rotary),
        product_id=kit.id,
    )
    _apply_rule(batch, scaled_reuse(kit.reuse, volume_ml))
    return batch


def over_capacity(batch: ChemistryBatch, rolls: float) -> Optional[str]:
    """A plain warning when this run takes a reusable batch past its capacity, else None."""
    left = remaining_rolls(batch)
    if left is None or rolls <= left + 1e-9:
        return None
    return tr("This run takes {rolls} and the batch has {left} left.", rolls=rolls_text(rolls), left=rolls_text(left))
