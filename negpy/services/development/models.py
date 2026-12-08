"""Records of development.json: tanks, chemistry products, step lists, the temperature chart and development times."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Mapping, Optional

from negpy.services.development.dilution import parse_dilution
from negpy.services.inventory.models import COMP_NONE, COMP_PERCENT, COMP_SECONDS

PROCESS_BW = "B&W"
PROCESS_C41 = "C-41"
PROCESS_E6 = "E-6"
PROCESSES: tuple[str, ...] = (PROCESS_BW, PROCESS_C41, PROCESS_E6)

ROLE_DEVELOPER = "developer"
ONLY_HAND = "hand"
ONLY_ROTARY = "rotary"

# Which side of a reuse rule grows with the mixed volume: the rolls in one step, or the amount per step.
SCALE_EVERY = "every"
SCALE_AMOUNT = "amount"

ANY_FILM = "*"


def _text(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def _number(value: Any) -> Optional[float]:
    if isinstance(value, bool):
        return None
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _whole(value: Any) -> Optional[int]:
    number = _number(value)
    return None if number is None else int(round(number))


def _records(raw: Any) -> list[dict[str, Any]]:
    return [entry for entry in raw if isinstance(entry, dict)] if isinstance(raw, list) else []


def _keyed(raw: Any, value) -> dict[int, Any]:
    """A JSON object keyed by a whole number of stops."""
    out: dict[int, Any] = {}
    if isinstance(raw, dict):
        for key, entry in raw.items():
            stop, parsed = _whole(key), value(entry)
            if stop is not None and parsed is not None:
                out[stop] = parsed
    return out


@dataclass(frozen=True)
class Tank:
    """A developing tank and the least solution it needs, upright and on a rotary processor."""

    id: str
    name: str
    maker: str = ""
    films_35mm: Optional[int] = None
    films_120: Optional[int] = None
    upright_ml_per_35mm: Optional[int] = None
    upright_ml_per_120: Optional[int] = None
    upright_ml: Optional[int] = None  # for the whole tank, where the maker states it that way
    rotary_ml: Optional[int] = None
    ago_roll_ml: Optional[int] = None
    note: str = ""
    source: str = ""
    source_name: str = ""
    upright_source: str = ""
    upright_source_name: str = ""
    is_bundled: bool = False

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Optional["Tank"]:
        if not _text(data.get("id")) or not _text(data.get("name")):
            return None
        return cls(
            id=_text(data.get("id")),
            name=_text(data.get("name")),
            maker=_text(data.get("maker")),
            films_35mm=_whole(data.get("films35mm")),
            films_120=_whole(data.get("films120")),
            upright_ml_per_35mm=_whole(data.get("uprightMlPer35mm")),
            upright_ml_per_120=_whole(data.get("uprightMlPer120")),
            upright_ml=_whole(data.get("uprightMl")),
            rotary_ml=_whole(data.get("rotaryMl")),
            ago_roll_ml=_whole(data.get("agoRollMl")),
            note=_text(data.get("note")),
            source=_text(data.get("source")),
            source_name=_text(data.get("sourceName")),
            upright_source=_text(data.get("uprightSource")),
            upright_source_name=_text(data.get("uprightSourceName")),
        )


@dataclass(frozen=True)
class ReuseRule:
    """How the time grows with use: `amount` (percent or seconds) once per `every_rolls` in `per_ml` of solution."""

    mode: str = COMP_NONE
    amount: float = 0.0
    every_rolls: float = 1.0
    per_ml: float = 1000.0
    scale: str = SCALE_EVERY
    compound: bool = False
    note: str = ""

    @classmethod
    def from_dict(cls, data: Any) -> Optional["ReuseRule"]:
        if not isinstance(data, dict) or data.get("mode") not in (COMP_PERCENT, COMP_SECONDS):
            return None
        amount, every, per_ml = _number(data.get("amount")), _number(data.get("everyRolls")), _number(data.get("perMl"))
        if not amount or amount <= 0:
            return None
        return cls(
            mode=data["mode"],
            amount=amount,
            every_rolls=every if every and every > 0 else 1.0,
            per_ml=per_ml if per_ml and per_ml > 0 else 1000.0,
            scale=SCALE_AMOUNT if data.get("scale") == SCALE_AMOUNT else SCALE_EVERY,
            compound=bool(data.get("compound")),
            note=_text(data.get("note")),
        )


@dataclass(frozen=True)
class Dilution:
    """One working strength the maker lists, and what the maker says about its reuse."""

    ratio: str
    name: str = ""
    one_shot: bool = True
    capacity_rolls: Optional[float] = None
    capacity_per_ml: float = 1000.0
    capacity_note: str = ""
    reuse: Optional[ReuseRule] = None
    note: str = ""

    @property
    def label(self) -> str:
        return f"{self.name} ({self.ratio})" if self.name else self.ratio

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Optional["Dilution"]:
        ratio = _text(data.get("ratio"))
        if parse_dilution(ratio) is None:
            return None
        per_ml = _number(data.get("capacityPerMl"))
        return cls(
            ratio=ratio,
            name=_text(data.get("name")),
            one_shot=bool(data.get("oneShot", True)),
            capacity_rolls=_number(data.get("capacityRolls")),
            capacity_per_ml=per_ml if per_ml and per_ml > 0 else 1000.0,
            capacity_note=_text(data.get("capacityNote")),
            reuse=ReuseRule.from_dict(data.get("reuse")),
            note=_text(data.get("note")),
        )


@dataclass(frozen=True)
class MinPerRoll:
    """The least undiluted chemical one roll needs. `ratio` limits it to one dilution."""

    ml: float
    ratio: str = ""
    reduced_ml: Optional[float] = None  # allowed with `reduced_percent` more time
    reduced_percent: float = 0.0
    derived: bool = False  # worked out from the maker's figures, not printed by the maker
    note: str = ""

    @classmethod
    def from_dict(cls, data: Any) -> Optional["MinPerRoll"]:
        ml = _number(data.get("ml")) if isinstance(data, dict) else None
        if not ml or ml <= 0:
            return None
        return cls(
            ml=ml,
            ratio=_text(data.get("ratio")),
            reduced_ml=_number(data.get("reducedMl")),
            reduced_percent=_number(data.get("reducedPercent")) or 0.0,
            derived=bool(data.get("derived")),
            note=_text(data.get("note")),
        )


@dataclass(frozen=True)
class Product:
    """One chemical as its maker sells it."""

    id: str
    name: str
    maker: str = ""
    process: str = PROCESS_BW
    kind: str = "Developer"
    dilutes_from: str = "concentrate"  # concentrate | stock | ready
    dilutions: tuple[Dilution, ...] = ()
    min_per_roll: Optional[MinPerRoll] = None
    min_per_mix_ml: Optional[float] = None
    rotary_reduction: bool = True  # False where the maker of a rotary processor excludes it
    temperature_table: bool = True  # False where the time is not a 20 °C time to compensate
    short_time_warning: bool = True
    shelf_life_days: Optional[int] = None
    note: str = ""
    source: str = ""
    source_name: str = ""
    is_bundled: bool = False

    def dilution(self, text: str) -> Optional[Dilution]:
        """The listed dilution `text` names, by its ratio in either notation or by its letter."""
        wanted, parts = _text(text).casefold(), parse_dilution(text)
        for entry in self.dilutions:
            if (entry.name and entry.name.casefold() == wanted) or (parts is not None and parse_dilution(entry.ratio) == parts):
                return entry
        return None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Optional["Product"]:
        if not _text(data.get("id")) or not _text(data.get("name")):
            return None
        dilutions = tuple(d for d in (Dilution.from_dict(entry) for entry in _records(data.get("dilutions"))) if d is not None)
        return cls(
            id=_text(data.get("id")),
            name=_text(data.get("name")),
            maker=_text(data.get("maker")),
            process=_text(data.get("process")) or PROCESS_BW,
            kind=_text(data.get("kind")) or "Developer",
            dilutes_from=_text(data.get("dilutesFrom")) or "concentrate",
            dilutions=dilutions,
            min_per_roll=MinPerRoll.from_dict(data.get("minPerRoll")),
            min_per_mix_ml=_number(data.get("minPerMixMl")),
            rotary_reduction=bool(data.get("rotaryReduction", True)),
            temperature_table=bool(data.get("temperatureTable", True)),
            short_time_warning=bool(data.get("shortTimeWarning", True)),
            shelf_life_days=_whole(data.get("shelfLifeDays")),
            note=_text(data.get("note")),
            source=_text(data.get("source")),
            source_name=_text(data.get("sourceName")),
        )


@dataclass(frozen=True)
class StepAt:
    """A step's time at a temperature other than the kit's reference."""

    c: float
    seconds: Optional[int] = None
    by_use: tuple[int, ...] = ()


@dataclass(frozen=True)
class Step:
    """One bath of a step list. `seconds` of a printed range is its long end, `min_seconds` its short end."""

    name: str
    role: str = ""
    seconds: Optional[int] = None
    min_seconds: Optional[int] = None
    rotary_seconds: Optional[int] = None
    only: str = ""  # ONLY_HAND or ONLY_ROTARY for a step one method leaves out
    by_use: tuple[int, ...] = ()  # the time for each use of a reused bath, the first use first
    at: tuple[StepAt, ...] = ()
    note: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Optional["Step"]:
        if not _text(data.get("name")):
            return None
        at = []
        for entry in _records(data.get("atTemperature")):
            c = _number(entry.get("c"))
            if c is not None:
                at.append(StepAt(c=c, seconds=_whole(entry.get("seconds")), by_use=_seconds_list(entry.get("byUse"))))
        only = _text(data.get("only"))
        return cls(
            name=_text(data.get("name")),
            role=_text(data.get("role")),
            seconds=_whole(data.get("seconds")),
            min_seconds=_whole(data.get("minSeconds")),
            rotary_seconds=_whole(data.get("rotarySeconds")),
            only=only if only in (ONLY_HAND, ONLY_ROTARY) else "",
            by_use=_seconds_list(data.get("byUse")),
            at=tuple(at),
            note=_text(data.get("note")),
        )


def _seconds_list(raw: Any) -> tuple[int, ...]:
    values = [_whole(value) for value in raw] if isinstance(raw, list) else []
    return tuple(value for value in values if value is not None)


@dataclass(frozen=True)
class PushRule:
    """What the maker does to the developer time for each stop of push (positive) or pull (negative)."""

    add_seconds: Mapping[int, int] = field(default_factory=dict)
    factor: Mapping[int, float] = field(default_factory=dict)
    set_temperature_c: Mapping[int, float] = field(default_factory=dict)  # same time, another temperature
    note: str = ""

    @classmethod
    def from_dict(cls, data: Any) -> Optional["PushRule"]:
        if not isinstance(data, dict):
            return None
        rule = cls(
            add_seconds=_keyed(data.get("addSeconds"), _whole),
            factor=_keyed(data.get("factor"), _number),
            set_temperature_c=_keyed(data.get("setTemperatureC"), _number),
            note=_text(data.get("note")),
        )
        return rule if rule.add_seconds or rule.factor or rule.set_temperature_c else None


@dataclass(frozen=True)
class ChartEntry:
    """A developer time the maker prints for one temperature, push and use of the bath."""

    c: float
    seconds: int
    push: int = 0
    use: int = 0


@dataclass(frozen=True)
class Kit:
    """The step list of a process or of one maker's kit, and that maker's rules for its developer."""

    id: str
    name: str
    maker: str = ""
    process: str = PROCESS_BW
    product_id: str = ""  # the one developer this step list is for
    reference_c: Optional[float] = None
    rotary_reference_c: Optional[float] = None
    tolerance_c: float = 0.5
    agitation: str = ""
    push: Optional[PushRule] = None
    chart: tuple[ChartEntry, ...] = ()
    capacity_rolls: Optional[float] = None
    capacity_per_ml: float = 1000.0
    capacity_note: str = ""
    reuse: Optional[ReuseRule] = None
    steps: tuple[Step, ...] = ()
    note: str = ""
    source: str = ""
    source_name: str = ""
    is_bundled: bool = False

    def developer_step(self) -> Optional[Step]:
        return next((step for step in self.steps if step.role == ROLE_DEVELOPER), None)

    def developer_seconds(self, rotary: bool) -> Optional[int]:
        step = self.developer_step()
        if step is None:
            return None
        return step.rotary_seconds if rotary and step.rotary_seconds is not None else step.seconds

    def reference(self, rotary: bool) -> Optional[float]:
        return self.rotary_reference_c if rotary and self.rotary_reference_c is not None else self.reference_c

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Optional["Kit"]:
        if not _text(data.get("id")) or not _text(data.get("name")):
            return None
        chart = []
        for entry in _records(data.get("chart")):
            c, seconds = _number(entry.get("c")), _whole(entry.get("seconds"))
            if c is not None and seconds is not None:
                chart.append(ChartEntry(c=c, seconds=seconds, push=_whole(entry.get("push")) or 0, use=_whole(entry.get("use")) or 0))
        per_ml, tolerance = _number(data.get("capacityPerMl")), _number(data.get("toleranceC"))
        return cls(
            id=_text(data.get("id")),
            name=_text(data.get("name")),
            maker=_text(data.get("maker")),
            process=_text(data.get("process")) or PROCESS_BW,
            product_id=_text(data.get("productId")),
            reference_c=_number(data.get("referenceC")),
            rotary_reference_c=_number(data.get("rotaryReferenceC")),
            tolerance_c=tolerance if tolerance and tolerance > 0 else 0.5,
            agitation=_text(data.get("agitation")),
            push=PushRule.from_dict(data.get("push")),
            chart=tuple(chart),
            capacity_rolls=_number(data.get("capacityRolls")),
            capacity_per_ml=per_ml if per_ml and per_ml > 0 else 1000.0,
            capacity_note=_text(data.get("capacityNote")),
            reuse=ReuseRule.from_dict(data.get("reuse")),
            steps=tuple(s for s in (Step.from_dict(entry) for entry in _records(data.get("steps"))) if s is not None),
            note=_text(data.get("note")),
            source=_text(data.get("source")),
            source_name=_text(data.get("sourceName")),
        )


@dataclass(frozen=True)
class TemperatureTable:
    """A maker's printed times at other temperatures, one row per base time."""

    id: str
    name: str = ""
    base_c: float = 20.0
    columns_c: tuple[float, ...] = ()
    rows: tuple[tuple[int, tuple[Optional[int], ...]], ...] = ()  # (base seconds, seconds per column), by base time
    round_seconds: int = 15
    note: str = ""
    source: str = ""
    source_name: str = ""
    is_bundled: bool = False

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Optional["TemperatureTable"]:
        columns = tuple(c for c in (_number(value) for value in data.get("columnsC") or []) if c is not None)
        rows = []
        for entry in _records(data.get("rows")):
            base, cells = _whole(entry.get("baseSeconds")), entry.get("seconds")
            if base is not None and isinstance(cells, list) and len(cells) == len(columns):
                rows.append((base, tuple(_whole(cell) for cell in cells)))
        if not _text(data.get("id")) or not columns or len(rows) < 2 or list(columns) != sorted(columns):
            return None
        return cls(
            id=_text(data.get("id")),
            name=_text(data.get("name")),
            base_c=_number(data.get("baseC")) or 20.0,
            columns_c=columns,
            rows=tuple(sorted(rows)),
            round_seconds=max(1, _whole(data.get("roundSeconds")) or 1),
            note=_text(data.get("note")),
            source=_text(data.get("source")),
            source_name=_text(data.get("sourceName")),
        )


@dataclass(frozen=True)
class AgitationScheme:
    """The agitation by hand that a maker's times assume."""

    id: str
    name: str = ""
    text: str = ""
    initial_seconds: int = 0  # agitation without a stop at the start
    every_seconds: int = 0
    for_seconds: int = 0
    source: str = ""
    source_name: str = ""
    is_bundled: bool = False

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Optional["AgitationScheme"]:
        if not _text(data.get("id")) or not _text(data.get("text")):
            return None
        return cls(
            id=_text(data.get("id")),
            name=_text(data.get("name")),
            text=_text(data.get("text")),
            initial_seconds=max(0, _whole(data.get("initialSeconds")) or 0),
            every_seconds=max(0, _whole(data.get("everySeconds")) or 0),
            for_seconds=max(0, _whole(data.get("forSeconds")) or 0),
            source=_text(data.get("source")),
            source_name=_text(data.get("sourceName")),
        )


@dataclass(frozen=True)
class DevTime:
    """One development time a maker prints for a film, a developer and an exposure index."""

    id: str
    film: str
    developer: str
    seconds: int
    film_maker: str = ""
    iso: Optional[int] = None
    ei: Optional[int] = None
    product_id: str = ""
    dilution: str = ""
    max_seconds: Optional[int] = None  # the long end, where the maker prints a range
    temperature_c: float = 20.0
    agitation: str = ""
    by_temperature: Mapping[float, int] = field(default_factory=dict)  # the maker's own times at other temperatures
    note: str = ""
    source: str = ""
    source_name: str = ""
    is_bundled: bool = False

    @property
    def push(self) -> Optional[int]:
        """Whole stops between the film's speed and this row's exposure index. None where they are not whole stops apart."""
        if not self.iso or not self.ei or self.iso <= 0 or self.ei <= 0:
            return None
        stops = math.log2(self.ei / self.iso)
        return round(stops) if abs(stops - round(stops)) < 1e-6 else None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Optional["DevTime"]:
        film, developer, seconds = _text(data.get("film")), _text(data.get("developer")), _whole(data.get("seconds"))
        if not film or not developer or seconds is None or seconds <= 0:
            return None
        ei, dilution, temperature = _whole(data.get("ei")), _text(data.get("dilution")), _number(data.get("temperatureC"))
        by_temperature = {}
        if isinstance(data.get("byTemperature"), dict):
            for key, value in data["byTemperature"].items():
                c, at = _number(key), _whole(value)
                if c is not None and at is not None and at > 0:
                    by_temperature[c] = at
        temperature = 20.0 if temperature is None else temperature
        return cls(
            id=_text(data.get("id")) or "|".join((film, developer, dilution, str(ei or ""), f"{temperature:g}")),
            film=film,
            developer=developer,
            seconds=seconds,
            film_maker=_text(data.get("filmMaker")),
            iso=_whole(data.get("iso")),
            ei=ei,
            product_id=_text(data.get("productId")),
            dilution=dilution,
            max_seconds=_whole(data.get("maxSeconds")),
            temperature_c=temperature,
            agitation=_text(data.get("agitation")),
            by_temperature=by_temperature,
            note=_text(data.get("note")),
            source=_text(data.get("source")),
            source_name=_text(data.get("sourceName")),
        )


@dataclass(frozen=True)
class DevelopmentData:
    """Everything development.json holds, the bundled entries first."""

    tanks: tuple[Tank, ...] = ()
    agitation: tuple[AgitationScheme, ...] = ()
    products: tuple[Product, ...] = ()
    kits: tuple[Kit, ...] = ()
    temperature_tables: tuple[TemperatureTable, ...] = ()
    times: tuple[DevTime, ...] = ()

    def tank(self, tank_id: str) -> Optional[Tank]:
        return next((tank for tank in self.tanks if tank.id == tank_id), None)

    def scheme(self, scheme_id: str) -> Optional[AgitationScheme]:
        return next((scheme for scheme in self.agitation if scheme.id == scheme_id), None)

    def product(self, product_id: str) -> Optional[Product]:
        return next((product for product in self.products if product.id == product_id), None)

    def kit(self, kit_id: str) -> Optional[Kit]:
        return next((kit for kit in self.kits if kit.id == kit_id), None)

    def temperature_table(self) -> Optional[TemperatureTable]:
        return self.temperature_tables[0] if self.temperature_tables else None

    def developers(self, process: str) -> list[Product]:
        return [product for product in self.products if product.process == process and product.kind == "Developer"]

    def kits_for(self, process: str) -> list[Kit]:
        return [kit for kit in self.kits if kit.process == process]

    def shelf_entries(self) -> list[Product | Kit]:
        """What a Chemistry batch is mixed from: every product, then each color kit, whose batch is the kit's developer."""
        return [*self.products, *(kit for kit in self.kits if kit.process != PROCESS_BW)]

    def films(self) -> list[str]:
        """The films the times table names, in its order."""
        return list(dict.fromkeys(row.film for row in self.times if row.film != ANY_FILM))

    def match_film(self, name: str) -> str:
        """The film of the times table that `name` means: the one whose name, with or without its maker, `name` holds.
        The longest such name wins. "" without a match."""
        wanted = " ".join(name.casefold().split())
        best = ""
        for row in self.times:
            if row.film == ANY_FILM:
                continue
            full = row.film.casefold()
            short = full.removeprefix(row.film_maker.casefold()).strip() if row.film_maker else full
            if (full in wanted or (short and short in wanted)) and len(row.film) > len(best):
                best = row.film
        return best

    def times_for(self, film: str, product_id: str = "", dilution: str = "") -> list[DevTime]:
        """The rows for `film`, and the rows that hold for every film, narrowed to one developer and dilution when given."""
        parts = parse_dilution(dilution) if dilution else None
        return [
            row
            for row in self.times
            if row.film in (film, ANY_FILM)
            and (not product_id or row.product_id == product_id)
            and (parts is None or parse_dilution(row.dilution) == parts)
        ]

    def step_list(self, process: str, product: Optional[Product] = None, agitation: str = "") -> Optional[Kit]:
        """The step list to start from: the one made for `product`, else the one whose times assume `agitation`, else the first."""
        kits = self.kits_for(process)
        if product is not None:
            own = next((kit for kit in kits if kit.product_id == product.id), None)
            if own is not None:
                return own
        general = [kit for kit in kits if not kit.product_id]
        match = next((kit for kit in general if agitation and kit.agitation == agitation), None)
        if match is None and product is not None:
            match = next((kit for kit in general if kit.maker and kit.maker == product.maker), None)
        return match or (general[0] if general else None)
