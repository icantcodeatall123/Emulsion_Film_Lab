"""The development time for one run: the base time, then each change as its own line, then the result.

A change is applied once, by whoever owns it. An AGO applies its own rotation and temperature compensation,
so its plan holds the base time and the time added for reuse, and its result is the time to enter in it.
No push factor exists for black and white: the base time is the maker's time for the exposure index.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Mapping, Optional

from negpy.features.metadata.capture import format_dev_time
from negpy.features.metadata.models import PUSH_PULL_LABELS
from negpy.kernel.system.i18n import tr
from negpy.services.development.chemistry import (
    AGITATION_AGO,
    AGITATION_HAND,
    AGITATION_ROTARY,
    batch_rule,
    rate_text,
    rolls_text,
    scaled_reuse,
)
from negpy.services.development.models import PROCESS_BW, DevTime, Kit, Product, TemperatureTable
from negpy.services.inventory.logic import compensated_time, compensation_factor, compensation_steps, rolls_used
from negpy.services.inventory.models import COMP_PERCENT, ChemistryBatch

LINE_BASE = "base"
LINE_PUSH = "push"
LINE_REUSE = "reuse"
LINE_LOW_VOLUME = "low_volume"
LINE_ROTARY = "rotary"
LINE_TEMPERATURE = "temperature"

# Ilford and Kodak both warn of uneven development under this.
SHORT_TIME_SECONDS = 300
# Two temperatures this close are the same temperature.
SAME_TEMPERATURE_C = 0.25
# A chart column holds for a temperature this close to it. A chart is never read between its columns.
CHART_TOLERANCE_C = 0.5


@dataclass(frozen=True)
class BaseTime:
    """A development time and what it assumes."""

    seconds: Optional[int] = None
    temperature_c: Optional[float] = 20.0
    label: str = ""
    push: Optional[int] = None  # the push the time is for. None when the time says nothing about it.
    by_temperature: Mapping[float, int] = field(default_factory=dict)  # the maker's own times at other temperatures
    agitation: str = ""  # the agitation scheme the time assumes
    source: str = ""
    source_name: str = ""


@dataclass(frozen=True)
class PlanInput:
    process: str = PROCESS_BW
    base: BaseTime = BaseTime()
    temperature_c: Optional[float] = None
    push: int = 0
    agitation: str = AGITATION_HAND
    rotary_percent: float = 0.0  # the user's own reduction for another rotary processor
    compensate_temperature: bool = True
    add_reuse_time: bool = True
    add_low_volume_time: bool = True
    low_volume_percent: float = 0.0  # chemistry.MixCheck.extra_time_percent
    batch: Optional[ChemistryBatch] = None
    product: Optional[Product] = None
    kit: Optional[Kit] = None
    table: Optional[TemperatureTable] = None


@dataclass(frozen=True)
class PlanLine:
    """One line of the plan: what changed, by how much, and the time after it."""

    key: str
    text: str
    change: str = ""
    seconds: Optional[int] = None


@dataclass(frozen=True)
class TimePlan:
    """`seconds` is the time to develop for, or with an AGO the time to enter in it. None when no time can be given."""

    lines: tuple[PlanLine, ...] = ()
    seconds: Optional[int] = None
    ago: bool = False
    warnings: tuple[str, ...] = ()
    optional: tuple[str, ...] = ()  # the keys of the changes the user can turn off
    sources: tuple[tuple[str, str], ...] = ()  # (name, URL) of each document a figure of the plan comes from


def _whole(seconds: float) -> int:
    return math.floor(seconds + 0.5 + 1e-9)


def format_c(celsius: float) -> str:
    return f"{celsius:g} °C"


def push_label(push: int) -> str:
    return tr(PUSH_PULL_LABELS.get(push, PUSH_PULL_LABELS[0]))


def _signed(seconds: int) -> str:
    return ("+" if seconds >= 0 else "−") + format_dev_time(abs(seconds))


def _percent(percent: float) -> str:
    return f"{round(percent, 2):g}%"


# ── base times ───────────────────────────────────────────────────────────


def base_from_row(row: DevTime, temperature: bool = True) -> BaseTime:
    """A row of the times table. A row that prints a range has no single time. `temperature` names it in the label."""
    parts = [row.film if row.film != "*" else "", " ".join(part for part in (row.developer, row.dilution) if part)]
    if row.ei:
        parts.append(tr("EI {value}", value=row.ei))
    if temperature:
        parts.append(format_c(row.temperature_c))
    return BaseTime(
        seconds=None if row.max_seconds else row.seconds,
        temperature_c=row.temperature_c,
        label=tr("Data-sheet time: {label}", label=" · ".join(part for part in parts if part)),
        push=row.push,
        by_temperature=row.by_temperature,
        agitation=row.agitation,
        source=row.source,
        source_name=row.source_name,
    )


def base_from_kit(kit: Kit, rotary: bool, temperature: bool = True) -> BaseTime:
    """The kit's developer time. `temperature` names its reference temperature in the label."""
    reference = kit.reference(rotary)
    label = " · ".join(part for part in (kit.name, format_c(reference) if reference is not None and temperature else "") if part)
    return BaseTime(
        seconds=kit.developer_seconds(rotary),
        temperature_c=reference,
        label=tr("Data-sheet time: {label}", label=label),
        push=0,
        agitation=kit.agitation,
        source=kit.source,
        source_name=kit.source_name,
    )


def base_from_batch(batch: ChemistryBatch) -> BaseTime:
    return BaseTime(
        seconds=batch.base_time_seconds,
        temperature_c=batch.temperature_c,
        label=tr("Base time of the batch: {label}", label=batch.label),
    )


# ── temperature ──────────────────────────────────────────────────────────


def _between(low: float, high: float, at: float) -> float:
    return 0.0 if high == low else (at - low) / (high - low)


def table_time(table: TemperatureTable, base_seconds: float, temperature_c: float) -> Optional[int]:
    """The chart's time for a base time at the chart's base temperature.

    Read between two rows and two columns in a straight line, then rounded as the chart rounds.
    None outside the rows or the columns, and where a cell the reading needs is blank.
    """
    columns = sorted({*table.columns_c, table.base_c})
    bases = [base for base, _cells in table.rows]
    if not bases[0] <= base_seconds <= bases[-1] or not columns[0] <= temperature_c <= columns[-1]:
        return None

    def cell(row: int, c: float) -> Optional[float]:
        base, cells = table.rows[row]
        return float(base) if c == table.base_c else cells[table.columns_c.index(c)]

    def at_temperature(row: int) -> Optional[float]:
        low = max(c for c in columns if c <= temperature_c)
        high = min(c for c in columns if c >= temperature_c)
        first, second = cell(row, low), cell(row, high)
        if first is None or second is None:
            return None
        return first + (second - first) * _between(low, high, temperature_c)

    lower = max(i for i, base in enumerate(bases) if base <= base_seconds)
    upper = min(i for i, base in enumerate(bases) if base >= base_seconds)
    first, second = at_temperature(lower), at_temperature(upper)
    if first is None or second is None:
        return None
    seconds = first + (second - first) * _between(bases[lower], bases[upper], base_seconds)
    step = table.round_seconds
    return int(math.floor(seconds / step + 0.5 + 1e-9) * step)


def own_temperature_factor(base: BaseTime, temperature_c: float) -> Optional[float]:
    """The ratio of the maker's own time at `temperature_c` to the base time, read between the printed temperatures."""
    if not base.by_temperature or not base.seconds or base.temperature_c is None:
        return None
    points = sorted({**base.by_temperature, base.temperature_c: base.seconds}.items())
    if not points[0][0] <= temperature_c <= points[-1][0]:
        return None
    low = max((point for point in points if point[0] <= temperature_c), key=lambda point: point[0])
    high = min((point for point in points if point[0] >= temperature_c), key=lambda point: point[0])
    seconds = low[1] + (high[1] - low[1]) * _between(low[0], high[0], temperature_c)
    return seconds / base.seconds


def use_group(kit: Optional[Kit], batch: Optional[ChemistryBatch]) -> int:
    """Which use of a reused kit bath this run is, from 0: the kit's group of rolls at the batch's volume."""
    if kit is None or batch is None or kit.reuse is None:
        return 0
    rule = scaled_reuse(kit.reuse, float(batch.volume_ml or kit.reuse.per_ml))
    if rule is None or rule.every_rolls <= 0:
        return 0
    return max(0, math.floor(rolls_used(batch) / rule.every_rolls + 1e-9))


def chart_time(kit: Optional[Kit], temperature_c: float, push: int, use: int) -> Optional[tuple[int, bool]]:
    """The kit's printed developer time for one temperature and push, and whether it already counts the bath's use.

    None between the chart's temperatures, and past the uses a chart lists.
    """
    if kit is None:
        return None
    column = [entry for entry in kit.chart if entry.push == push and abs(entry.c - temperature_c) <= CHART_TOLERANCE_C]
    if not column:
        return None
    nearest = min(abs(entry.c - temperature_c) for entry in column)
    column = [entry for entry in column if abs(entry.c - temperature_c) == nearest]
    by_use = {entry.use: entry.seconds for entry in column}
    if len(by_use) > 1:
        return (by_use[use], True) if use in by_use else None
    return next(iter(by_use.values())), False


# ── the plan ─────────────────────────────────────────────────────────────


class _Plan:
    def __init__(self, inp: PlanInput) -> None:
        self.inp = inp
        self.lines: list[PlanLine] = []
        self.warnings: list[str] = []
        self.optional: list[str] = []
        self.sources: list[tuple[str, str]] = []
        self.current = inp.base.seconds or 0
        self.no_time = False
        self.cite(inp.base.source_name, inp.base.source)

    def cite(self, name: str, url: str) -> None:
        if url and (name, url) not in self.sources:
            self.sources.append((name, url))

    def line(self, key: str, text: str, seconds: int, change: str = "") -> None:
        self.current = seconds
        self.lines.append(PlanLine(key, text, change, seconds))

    def note(self, key: str, text: str) -> None:
        self.lines.append(PlanLine(key, text, "", self.current))

    def reuse(self, rate: bool = False) -> None:
        """The time the batch's own rule adds for the rolls it has developed. `rate` names the rule in the line."""
        batch = self.inp.batch
        if batch is None or compensation_steps(batch) == 0:
            return
        self.optional.append(LINE_REUSE)
        if not self.inp.add_reuse_time:
            return
        seconds = compensated_time(self.current, batch)
        if batch.comp_mode == COMP_PERCENT:
            change = "+" + _percent((compensation_factor(batch) - 1.0) * 100.0)
        else:
            change = _signed(seconds - self.current)
        used = rolls_text(rolls_used(batch))
        text = (
            tr("Reuse: {rolls} through this batch at {rate}", rolls=used, rate=rate_text(batch_rule(batch)))
            if rate
            else tr("Reuse: {rolls} through this batch", rolls=used)
        )
        self.line(LINE_REUSE, text, seconds, change)

    def bw_push_warning(self) -> None:
        if self.inp.push and self.inp.base.push != self.inp.push:
            self.warnings.append(
                tr(
                    "The base time is not marked as a {push} time. No general push factor exists for black and white: "
                    "use the time the maker lists for your exposure index.",
                    push=push_label(self.inp.push),
                )
            )

    def reused_push_warning(self) -> None:
        batch = self.inp.batch
        if self.inp.push > 0 and batch is not None and not batch.one_shot and rolls_used(batch) > 0:
            self.warnings.append(tr("Makers advise against push processing in reused developer."))

    def short_time_warning(self) -> None:
        product = self.inp.product
        if not self.no_time and self.current < SHORT_TIME_SECONDS and (product is None or product.short_time_warning):
            self.warnings.append(tr("Ilford and Kodak warn that a time under 5 minutes can develop unevenly."))

    def fold_push(self) -> None:
        """Make the maker's push line part of the base line, which then holds the data-sheet time for the push."""
        if len(self.lines) == 2 and self.lines[1].key == LINE_PUSH and self.lines[1].seconds is not None:
            base, push = self.lines
            self.lines = [PlanLine(LINE_BASE, f"{base.text}, {push_label(self.inp.push)}", "", push.seconds)]

    def result(self) -> TimePlan:
        return TimePlan(
            lines=tuple(self.lines),
            seconds=None if self.no_time else self.current,
            ago=self.inp.agitation == AGITATION_AGO,
            warnings=tuple(self.warnings),
            optional=tuple(self.optional),
            sources=tuple(self.sources),
        )


def plan_time(inp: PlanInput) -> TimePlan:
    if inp.base.seconds is None or inp.base.seconds <= 0:
        return TimePlan(ago=inp.agitation == AGITATION_AGO)
    plan = _Plan(inp)
    plan.line(LINE_BASE, inp.base.label or tr("Your base time"), inp.base.seconds)
    if inp.agitation == AGITATION_AGO:
        return _ago(plan)
    return _black_and_white(plan) if inp.process == PROCESS_BW else _color(plan)


def _maker(kit: Optional[Kit]) -> str:
    return (kit.maker or kit.name) if kit is not None else tr("The maker")


def _ago(plan: _Plan) -> TimePlan:
    """The time to enter in an AGO: the base time, then the time the batch adds for the rolls it has developed.
    The AGO applies its own rotation and temperature compensation, so the plan has no other line."""
    inp = plan.inp
    if inp.process == PROCESS_BW:
        plan.bw_push_warning()
    elif inp.push != 0 and inp.base.push != inp.push:
        _color_push(plan, _maker(inp.kit), temperature=False)
        plan.fold_push()
    if not plan.no_time:
        plan.reuse(rate=True)
    plan.reused_push_warning()
    if inp.process == PROCESS_BW:
        plan.short_time_warning()
    return plan.result()


def _black_and_white(plan: _Plan) -> TimePlan:
    inp, base = plan.inp, plan.inp.base
    plan.bw_push_warning()
    plan.reuse()
    if inp.low_volume_percent > 0:
        plan.optional.append(LINE_LOW_VOLUME)
        if inp.add_low_volume_time:
            plan.line(
                LINE_LOW_VOLUME,
                tr("Less developer per roll than the maker's full amount"),
                _whole(plan.current * (1.0 + inp.low_volume_percent / 100.0)),
                "+" + _percent(inp.low_volume_percent),
            )

    reducible = inp.product is None or inp.product.rotary_reduction
    if inp.agitation == AGITATION_ROTARY and inp.rotary_percent > 0 and reducible:
        rotary = max(0.0, min(inp.rotary_percent, 90.0))
        plan.line(
            LINE_ROTARY, tr("Rotary agitation, your own setting"), _whole(plan.current * (1.0 - rotary / 100.0)), "−" + _percent(rotary)
        )

    off_base = (
        inp.temperature_c is not None
        and base.temperature_c is not None
        and abs(inp.temperature_c - base.temperature_c) >= SAME_TEMPERATURE_C
    )
    if off_base:
        plan.optional.append(LINE_TEMPERATURE)
        if inp.compensate_temperature:
            _bw_temperature(plan)

    plan.reused_push_warning()
    plan.short_time_warning()
    return plan.result()


def _bw_temperature(plan: _Plan) -> None:
    inp, base = plan.inp, plan.inp.base
    assert inp.temperature_c is not None and base.temperature_c is not None
    at = format_c(inp.temperature_c)
    if inp.product is not None and not inp.product.temperature_table:
        plan.warnings.append(
            tr("This developer has its own time for each temperature. Pick or type the time for {temperature}.", temperature=at)
        )
        plan.no_time = True
        return
    factor = own_temperature_factor(base, inp.temperature_c)
    if factor is not None:
        plan.line(
            LINE_TEMPERATURE,
            tr("The maker's own times for this film and developer at {temperature}", temperature=at),
            _whole(plan.current * factor),
            f"×{factor:.2f}",
        )
        return
    table = inp.table
    if table is None or abs(base.temperature_c - table.base_c) >= SAME_TEMPERATURE_C:
        plan.warnings.append(
            tr(
                "Ilford's chart starts from the 20 °C time. This base time is for {temperature}: enter the 20 °C time.",
                temperature=format_c(base.temperature_c),
            )
        )
        plan.no_time = True
        return
    seconds = table_time(table, plan.current, inp.temperature_c)
    if seconds is None:
        low, high = table.rows[0][0], table.rows[-1][0]
        plan.warnings.append(
            tr(
                "No time is suggested for {time} at {temperature}. The bundled rows of Ilford's chart cover {low} to {high} "
                "at {cold} to {warm}, and the chart leaves the shortest times blank.",
                time=format_dev_time(plan.current),
                temperature=at,
                low=format_dev_time(low),
                high=format_dev_time(high),
                cold=format_c(min(table.columns_c)),
                warm=format_c(max(table.columns_c)),
            )
        )
        plan.no_time = True
        return
    plan.line(LINE_TEMPERATURE, tr("Ilford's chart for {temperature}", temperature=at), seconds, _signed(seconds - plan.current))
    plan.cite(table.source_name, table.source)


def _color(plan: _Plan) -> TimePlan:
    inp, base, kit = plan.inp, plan.inp.base, plan.inp.kit
    maker = _maker(kit)
    tolerance = kit.tolerance_c if kit is not None else CHART_TOLERANCE_C
    push_needed = inp.push != 0 and base.push != inp.push
    off_reference = (
        inp.temperature_c is not None and base.temperature_c is not None and abs(inp.temperature_c - base.temperature_c) > tolerance + 1e-9
    )
    reuse_counted = False

    if off_reference:
        assert inp.temperature_c is not None and base.temperature_c is not None
        plan.optional.append(LINE_TEMPERATURE)
        if inp.compensate_temperature:
            at = format_c(inp.temperature_c)
            found = chart_time(kit, inp.temperature_c, inp.push, use_group(kit, inp.batch))
            if found is None:
                plan.warnings.append(
                    tr(
                        "{maker} prints no time for this run at {temperature}. Bring the developer to {reference}, "
                        "or type the data-sheet time for {temperature}.",
                        maker=maker,
                        temperature=at,
                        reference=format_c(base.temperature_c),
                    )
                )
                plan.no_time = True
            else:
                seconds, reuse_counted = found
                text = tr("{maker}'s own time for {temperature}", maker=maker, temperature=at)
                if inp.push:
                    text = f"{text}, {push_label(inp.push)}"
                plan.line(LINE_TEMPERATURE, text, seconds, _signed(seconds - plan.current))
                push_needed = False

    if push_needed and not plan.no_time:
        _color_push(plan, maker)
    if not reuse_counted and not plan.no_time:
        plan.reuse()
    plan.reused_push_warning()
    return plan.result()


def _color_push(plan: _Plan, maker: str, temperature: bool = True) -> None:
    """The maker's rule for the push. Without `temperature`, a rule that changes only the temperature gives no time."""
    inp, kit = plan.inp, plan.inp.kit
    label, rule = push_label(inp.push), kit.push if kit is not None else None
    if rule is not None and inp.push in rule.add_seconds:
        added = rule.add_seconds[inp.push]
        plan.line(LINE_PUSH, tr("{push}, {maker}'s rule", push=label, maker=maker), plan.current + added, _signed(added))
        return
    if rule is not None and inp.push in rule.factor:
        factor = rule.factor[inp.push]
        plan.line(LINE_PUSH, tr("{push}, {maker}'s rule", push=label, maker=maker), _whole(plan.current * factor), f"×{factor:.2f}")
        return
    printed = chart_time(kit, inp.base.temperature_c, inp.push, 0) if inp.base.temperature_c is not None else None
    if printed is not None:
        plan.line(LINE_PUSH, tr("{push}, {maker}'s rule", push=label, maker=maker), printed[0], _signed(printed[0] - plan.current))
        return
    if temperature and rule is not None and inp.push in rule.set_temperature_c:
        plan.note(
            LINE_PUSH,
            tr(
                "{push}: {maker} keeps the time and sets the developer to {temperature}.",
                push=label,
                maker=maker,
                temperature=format_c(rule.set_temperature_c[inp.push]),
            ),
        )
        return
    plan.warnings.append(tr("{maker} prints no time for {push}. Type the time from the kit's data sheet.", maker=maker, push=label))
    plan.no_time = True
