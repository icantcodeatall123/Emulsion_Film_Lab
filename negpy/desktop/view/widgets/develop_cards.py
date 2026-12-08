"""The cards of the Develop tab that plan a run: the session, the tank, the chemistry, the time and the log."""

from __future__ import annotations

import html
from dataclasses import dataclass, replace
from datetime import date
from typing import Callable, Optional, Sequence

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QDoubleSpinBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from negpy.desktop.view.styles.templates import (
    FIELD_LABEL_WIDTH,
    add_choice_items,
    choice_label,
    field_label_qss,
    hint_label,
    icon_button,
    labeled_action,
    labeled_toggle,
    section_subheader,
    set_hint_kind,
    tool_toggle,
    wrap_tooltip,
)
from negpy.desktop.view.styles.theme import THEME
from negpy.desktop.view.widgets.inventory_common import form_row
from negpy.desktop.view.widgets.segmented_choice import SegmentedChoice
from negpy.desktop.view.widgets.step_combo import StepCombo
from negpy.features.metadata.capture import DEV_TIME_HINT, format_dev_time, parse_dev_time
from negpy.features.metadata.gear_models import GearLibrary
from negpy.features.metadata.models import PUSH_PULL_LABELS, PUSH_PULL_VALUES
from negpy.kernel.system.i18n import tr
from negpy.kernel.system.text import count_of
from negpy.services.development.chemistry import (
    AGITATION_AGO,
    AGITATION_HAND,
    AGITATION_ROTARY,
    AGITATIONS,
    FORMAT_35MM,
    FORMAT_120,
    Load,
    MixCheck,
    VolumeNeed,
    batch_from_kit,
    batch_from_product,
    batch_rule,
    check_mix,
    load_of,
    measure_text,
    over_capacity,
    reuse_text,
    rolls_text,
    scaled_rules_text,
    standard_rolls,
)
from negpy.services.development.dilution import format_ml, parse_dilution
from negpy.services.development.models import PROCESS_BW, PROCESSES, DevelopmentData, DevTime, Dilution, Kit, Product, Tank
from negpy.services.development.plan import (
    LINE_LOW_VOLUME,
    LINE_REUSE,
    LINE_TEMPERATURE,
    BaseTime,
    PlanInput,
    TimePlan,
    base_from_batch,
    base_from_kit,
    base_from_row,
    format_c,
    plan_time,
)
from negpy.services.inventory.logic import (
    STATUS_EXPIRED,
    STATUS_SPENT,
    batch_status,
    is_developer,
    remaining_rolls,
    rolls_used,
)
from negpy.services.inventory.models import ChemistryBatch, FridgeItem, Inventory
from negpy.services.inventory.store import InventoryStore

USE_MIX = "mix"
USE_BATCH = "batch"

BASE_SHEET = "sheet"
BASE_RECIPE = "recipe"
BASE_BATCH = "batch"
BASE_TYPED = "typed"

_DEFAULT_TEMPERATURE_C = 20.0
AGITATION_SETTING = "develop_agitation"


def saved_rotary(repo) -> bool:
    """Whether the agitation last chosen on the Tank and Agitation card turns the tank, so a kit batch takes its rotary time."""
    return repo is not None and repo.get_global_setting(AGITATION_SETTING, AGITATION_HAND) != AGITATION_HAND


def int_field(low: int, high: int, suffix: str, tooltip: str, empty_at_zero: bool = False) -> QSpinBox:
    """A whole number that is typed in."""
    spin = QSpinBox()
    spin.setRange(low, high)
    spin.setSuffix(suffix)
    if empty_at_zero:
        spin.setSpecialValueText("—")
    spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
    spin.setToolTip(wrap_tooltip(tooltip))
    return spin


def decimal_field(low: float, high: float, suffix: str, tooltip: str, decimals: int = 1) -> QDoubleSpinBox:
    """A number with decimals that is typed in."""
    spin = QDoubleSpinBox()
    spin.setRange(low, high)
    spin.setDecimals(decimals)
    spin.setSuffix(suffix)
    spin.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
    spin.setToolTip(wrap_tooltip(tooltip))
    return spin


def value_label() -> QLabel:
    """The one figure a card works out, in the look of the Chemistry shelf's next time."""
    label = QLabel()
    label.setWordWrap(True)
    label.setStyleSheet(f"color: {THEME.text_primary}; font-size: {THEME.font_size_title}px; font-weight: {THEME.weight_semibold};")
    return label


def body_label() -> QLabel:
    label = QLabel()
    label.setWordWrap(True)
    label.setStyleSheet(f"color: {THEME.text_primary}; font-size: {THEME.font_size_base}px;")
    return label


def row_name_label(text: str) -> QLabel:
    """A row's name in the look of a field label. Not a FieldLabel: a film or step name takes the
    room of its row, and as one it would widen the label column of every card."""
    label = QLabel(text)
    label.setStyleSheet(field_label_qss())
    label.setWordWrap(True)
    return label


def clear_layout(layout: QLayout) -> None:
    """Empty a layout. A widget leaves its parent at once, so it is gone before the event loop deletes it."""
    while layout.count():
        item = layout.takeAt(0)
        if item is None:
            continue
        widget, child = item.widget(), item.layout()
        if widget is not None:
            widget.setParent(None)
            widget.deleteLater()
        elif child is not None:
            clear_layout(child)


class HintList(QWidget):
    """A column of hint lines that comes and goes with what a card has to say."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(THEME.space_sm)
        self._shown: tuple[tuple[str, str], ...] = ()
        self.setVisible(False)

    def set_lines(self, lines: Sequence[tuple[str, str]]) -> None:
        """`lines` are (kind, text) pairs, the kinds of hint_label."""
        lines = tuple((kind, text) for kind, text in lines if text)
        if lines == self._shown:
            return
        self._shown = lines
        clear_layout(self._layout)
        for kind, text in lines:
            self._layout.addWidget(hint_label(text, kind))
        self.setVisible(bool(lines))

    def texts(self, kind: str = "") -> list[str]:
        return [text for line_kind, text in self._shown if not kind or line_kind == kind]


class SourceLabel(QLabel):
    """Where a bundled figure comes from: the document's name as a link to it."""

    def __init__(self) -> None:
        super().__init__()
        self.setWordWrap(True)
        self.setProperty("hint", "muted")
        self.setOpenExternalLinks(True)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        self.url = ""
        self.setVisible(False)

    def show_source(self, name: str, url: str) -> None:
        self.show_sources([(name, url)])

    def show_sources(self, sources: Sequence[tuple[str, str]]) -> None:
        """`sources` are (name, URL) pairs. One without a URL is left out."""
        sources = [(name, url) for name, url in sources if url]
        self.url = sources[0][1] if sources else ""
        self.setVisible(bool(sources))
        if sources:
            links = [f'<a href="{html.escape(url, quote=True)}">{html.escape(name or url)}</a>' for name, url in sources]
            self.setText(tr("Source: {link}", link=", ".join(links)))
            self.setToolTip("\n".join(url for _name, url in sources))


# ── session ──────────────────────────────────────────────────────────────


class SessionCard(QWidget):
    """What is developed: the process, the rolls from the Film Fridge and other films, and how far they were pushed."""

    changed = pyqtSignal()

    def __init__(self, inventory: Inventory, repo, parent=None) -> None:
        super().__init__(parent)
        self._inventory = inventory
        self._repo = repo
        self.count_fields: dict[str, QSpinBox] = {}  # by Film Fridge line id
        self._shown: Optional[tuple[tuple[str, str, int], ...]] = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(THEME.space_md)

        self.process_choice = SegmentedChoice(
            tuple(("", choice_label(process)) for process in PROCESSES), tr("The process the films of this run take"), data=PROCESSES
        )
        self.process_choice.setCurrentIndex(max(0, self.process_choice.findData(repo.get_global_setting("develop_process", PROCESS_BW))))
        self.process_choice.currentChanged.connect(self._on_process)
        form_row(layout, tr("Process"), self.process_choice)

        self.push_combo = StepCombo()
        add_choice_items(self.push_combo, [PUSH_PULL_LABELS[value] for value in PUSH_PULL_VALUES])
        self.push_combo.setCurrentIndex(PUSH_PULL_VALUES.index(0))
        self.push_combo.currentIndexChanged.connect(lambda _index: self.changed.emit())
        form_row(layout, tr("Push / Pull"), self.push_combo, tr("How many stops under or over the film speed you exposed these rolls"))

        layout.addWidget(section_subheader(tr("ROLLS")))
        self.rolls_box = QWidget()
        self._rolls_layout = QVBoxLayout(self.rolls_box)
        self._rolls_layout.setContentsMargins(0, 0, 0, 0)
        self._rolls_layout.setSpacing(THEME.space_sm)
        layout.addWidget(self.rolls_box)
        self.rolls_empty = hint_label(tr("The Film Fridge has no film in stock. Count the films of this run below."))
        layout.addWidget(self.rolls_empty)

        self.other_spin = int_field(0, 99, "", tr("How many films of this run are not in the Film Fridge"))
        self.other_spin.valueChanged.connect(self._on_other)
        form_row(layout, tr("Other films"), self.other_spin)
        self.other_format = SegmentedChoice(
            (("", FORMAT_35MM), ("", FORMAT_120)),
            tr("The format of the films that are not in the Film Fridge"),
            data=(FORMAT_35MM, FORMAT_120),
        )
        self.other_format.currentChanged.connect(lambda _index: self.changed.emit())
        self._other_format_label = form_row(layout, tr("Film format"), self.other_format)
        self.other_name = QLineEdit()
        self.other_name.setPlaceholderText(tr("e.g. Tri-X 400"))
        self.other_name.textChanged.connect(lambda _text: self.changed.emit())
        self._other_name_label = form_row(
            layout, tr("Film"), self.other_name, tr("The name of a film that is not in the Film Fridge, for the use log")
        )
        self.refresh()
        self._on_other()

    def refresh(self) -> None:
        """Read the Film Fridge again. A line that still holds film keeps its count, up to the rolls it has left."""
        lines = [item for item in self._inventory.fridge if item.quantity > 0]
        shown = tuple((item.id, self._line_text(item), item.quantity) for item in lines)
        if shown == self._shown:
            return
        self._shown = shown
        counts = {item_id: field.value() for item_id, field in self.count_fields.items()}
        clear_layout(self._rolls_layout)
        self.count_fields = {}
        for item in lines:
            field = int_field(0, item.quantity, "", tr("How many rolls of this line go into this run"))
            field.setValue(min(counts.get(item.id, 0), item.quantity))
            field.setFixedWidth(FIELD_LABEL_WIDTH)
            field.valueChanged.connect(lambda _value: self.changed.emit())
            # The line takes the room and the count a fixed width: a film name is longer than a field label.
            row = QHBoxLayout()
            row.addWidget(row_name_label(self._line_text(item)), 1)
            row.addWidget(field)
            self._rolls_layout.addLayout(row)
            self.count_fields[item.id] = field
        self.rolls_box.setVisible(bool(lines))
        self.rolls_empty.setVisible(not lines)

    @staticmethod
    def _line_text(item: FridgeItem) -> str:
        return " · ".join(part for part in (item.label, item.format, tr("{count} in stock", count=item.quantity)) if part)

    def _on_process(self, _index: int) -> None:
        self._repo.save_global_setting("develop_process", self.process())
        self.changed.emit()

    def _on_other(self, *_args) -> None:
        shown = self.other_spin.value() > 0
        for widget in (self.other_format, self._other_format_label, self.other_name, self._other_name_label):
            widget.setVisible(shown)
        self.changed.emit()

    def process(self) -> str:
        return self.process_choice.currentData()

    def push(self) -> int:
        return PUSH_PULL_VALUES[self.push_combo.currentIndex()]

    def counts(self) -> dict[str, int]:
        """The rolls each Film Fridge line gives this run, for the lines that give any."""
        return {item_id: field.value() for item_id, field in self.count_fields.items() if field.value() > 0}

    def set_count(self, item_id: str, count: int) -> None:
        field = self.count_fields.get(item_id)
        if field is not None:
            field.setValue(count)

    def clear(self) -> None:
        """Take every film out of the run."""
        for field in (*self.count_fields.values(), self.other_spin):
            blocked = field.blockSignals(True)
            field.setValue(0)
            field.blockSignals(blocked)
        self._on_other()

    def picks(self) -> list[tuple[FridgeItem, int]]:
        """Each Film Fridge line in the run, with its count."""
        picks = [(self._inventory.get_fridge_item(item_id), count) for item_id, count in self.counts().items()]
        return [(item, count) for item, count in picks if item is not None]

    def other_films(self) -> int:
        return self.other_spin.value()

    def load(self) -> Load:
        formats = [item.format for item, count in self.picks() for _ in range(count)]
        return load_of(formats + [self.other_format.currentData()] * self.other_films())

    def rolls(self) -> float:
        """The run in standard rolls, the unit a capacity and a minimum count in."""
        return sum(standard_rolls(item) * count for item, count in self.picks()) + self.other_films()

    def film_names(self) -> list[str]:
        names = [item.label for item, _count in self.picks()]
        return names + ([self.other_name.text().strip()] if self.other_films() and self.other_name.text().strip() else [])


# ── tank and agitation ───────────────────────────────────────────────────

_AGITATION_CHOICES = (
    ("mdi6.hand-back-right-outline", tr("By Hand")),
    ("mdi6.rotate-3d-variant", tr("AGO")),
    ("mdi6.sync", tr("Other Rotary")),
)


class TankCard(QWidget):
    """The tank, how the film is agitated, and the volume that takes."""

    changed = pyqtSignal()

    def __init__(self, data: DevelopmentData, repo, parent=None) -> None:
        super().__init__(parent)
        self._data = data
        self._repo = repo
        self._minimum: Optional[int] = None
        saved_volume = repo.get_global_setting("develop_volume_ml", 0)
        self._own_volume = int(saved_volume) if isinstance(saved_volume, (int, float)) and saved_volume > 0 else 0
        self._updating = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(THEME.space_md)

        self.tank_combo = StepCombo()
        for tank in data.tanks:
            self.tank_combo.addItem(tank.name, tank.id)
        self.tank_combo.setCurrentIndex(max(0, self.tank_combo.findData(repo.get_global_setting("develop_tank", ""))))
        self.tank_combo.currentIndexChanged.connect(lambda _index: self._saved("develop_tank", self.tank_combo.currentData()))
        form_row(layout, tr("Tank"), self.tank_combo, tr("The developing tank of this run"))

        self.agitation_choice = SegmentedChoice(_AGITATION_CHOICES, tr("How the film is agitated in the developer"), data=AGITATIONS)
        self.agitation_choice.set_choice_tooltip(0, tr("By Hand: inversions in an upright tank, also the choice for the AGO in stick mode"))
        self.agitation_choice.set_choice_tooltip(1, tr("AGO: the AGO Film Processor in roll mode, with the tank on its side"))
        self.agitation_choice.set_choice_tooltip(2, tr("Other Rotary: another processor that turns the tank without a stop"))
        self.agitation_choice.setCurrentIndex(
            max(0, self.agitation_choice.findData(repo.get_global_setting(AGITATION_SETTING, AGITATION_HAND)))
        )
        self.agitation_choice.currentChanged.connect(lambda _index: self._saved(AGITATION_SETTING, self.agitation()))
        layout.addWidget(self.agitation_choice)

        self.ago_hint = hint_label(
            tr("The AGO applies its own rotation and temperature compensation. Enter the time from the Time card as it is.")
        )
        layout.addWidget(self.ago_hint)

        self.rotary_box = QWidget()
        rotary = QVBoxLayout(self.rotary_box)
        rotary.setContentsMargins(0, 0, 0, 0)
        rotary.setSpacing(THEME.space_md)
        self.rotary_spin = decimal_field(0, 50, " %", tr("The share you take off a B&W developer time for rotation, from your own tests"))
        self.rotary_spin.setValue(float(repo.get_global_setting("develop_rotary_percent", 0.0)))
        self.rotary_spin.valueChanged.connect(lambda value: self._saved("develop_rotary_percent", value))
        form_row(rotary, tr("Reduction"), self.rotary_spin)
        rotary.addWidget(
            hint_label(
                tr(
                    "Ilford says to reduce a B&W time by up to 15% in a rotary processor without a pre-rinse. "
                    "Kodak's current film sheets print the same time for a rotary tube."
                )
            )
        )
        layout.addWidget(self.rotary_box)

        self.volume_spin = int_field(0, 20000, " mL", tr("The working solution each bath of this run takes"), empty_at_zero=True)
        self.volume_spin.valueChanged.connect(self._on_volume)
        self.minimum_btn = icon_button("mdi6.undo", tr("Go back to the least volume this tank needs"))
        self.minimum_btn.clicked.connect(self._use_minimum)
        row = QHBoxLayout()
        row.addWidget(self.volume_spin, 1)
        row.addWidget(self.minimum_btn)
        holder = QWidget()
        holder.setLayout(row)
        row.setContentsMargins(0, 0, 0, 0)
        form_row(layout, tr("Volume"), holder)

        self.films_label = hint_label("")
        layout.addWidget(self.films_label)
        self.need_label = hint_label("")
        layout.addWidget(self.need_label)
        self.messages = HintList()
        layout.addWidget(self.messages)
        self.source_label = SourceLabel()
        layout.addWidget(self.source_label)
        self._sync_boxes()

    def _saved(self, key: str, value) -> None:
        self._repo.save_global_setting(key, value)
        self._sync_boxes()
        self.changed.emit()

    def _sync_boxes(self) -> None:
        self.ago_hint.setVisible(self.agitation() == AGITATION_AGO)
        self.rotary_box.setVisible(self.agitation() == AGITATION_ROTARY)

    def tank(self) -> Optional[Tank]:
        return self._data.tank(self.tank_combo.currentData() or "")

    def agitation(self) -> str:
        return self.agitation_choice.currentData()

    def rotary(self) -> bool:
        return self.agitation() != AGITATION_HAND

    def rotary_percent(self) -> float:
        return self.rotary_spin.value()

    def volume(self) -> int:
        return self.volume_spin.value()

    def _on_volume(self, value: int) -> None:
        if self._updating:
            return
        self._own_volume = 0 if value == (self._minimum or 0) else value
        self._repo.save_global_setting("develop_volume_ml", self._own_volume)
        self.changed.emit()

    def _use_minimum(self) -> None:
        self._own_volume = 0
        self._repo.save_global_setting("develop_volume_ml", 0)
        self.changed.emit()

    def show_need(self, need: VolumeNeed, fit_warning: Optional[str], films: int, process: str) -> None:
        """Show what the tank needs for the load. The volume follows it until the user types another."""
        self._minimum = need.ml
        self._updating = True
        try:
            self.volume_spin.setValue(self._own_volume or need.ml or 0)
        finally:
            self._updating = False
        self.minimum_btn.setVisible(bool(self._own_volume) and need.ml is not None)
        self.films_label.setText(tr("{value} in this run", value=count_of(films, "film")))
        self.need_label.setText(need.reason)
        warnings = [fit_warning or ""]
        if need.ml is not None and 0 < self.volume() < need.ml:
            warnings.append(tr("This is under the {volume} the tank needs.", volume=format_ml(need.ml)))
        tank = self.tank()
        self.messages.set_lines([("warning", text) for text in warnings] + [("muted", tank.note if tank is not None else "")])
        self.source_label.show_source(need.source_name, need.source)
        self.rotary_spin.setEnabled(process == PROCESS_BW)


# ── chemistry ────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class ChemistryState:
    """The developer of the run as the Chemistry card holds it."""

    product: Optional[Product] = None
    kit: Optional[Kit] = None
    dilution: str = ""
    batch: Optional[ChemistryBatch] = None
    developer_name: str = ""
    check: Optional[MixCheck] = None


class ChemistryCard(QWidget):
    """The developer: a batch from the Chemistry shelf, or a mix for this run from a product and a dilution."""

    changed = pyqtSignal()
    inventory_saved = pyqtSignal()

    def __init__(self, data: DevelopmentData, inventory: Inventory, repo, parent=None, *, today: Callable[[], date] = date.today) -> None:
        super().__init__(parent)
        self._data = data
        self._inventory = inventory
        self._repo = repo
        self._today = today
        self._process = ""
        self._volume = 0
        self._rolls = 0.0
        self._rotary = False
        self._state = ChemistryState()
        self._updating = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(THEME.space_md)

        self.use_choice = SegmentedChoice(
            (("mdi6.cup-water", tr("Fresh Mix")), ("mdi6.bottle-tonic-outline", tr("Shelf Batch"))),
            tr("Where the developer of this run comes from"),
            data=(USE_MIX, USE_BATCH),
        )
        self.use_choice.set_choice_tooltip(0, tr("Fresh Mix: developer you mix for this run from a product and a dilution"))
        self.use_choice.set_choice_tooltip(1, tr("Shelf Batch: a batch on the Chemistry shelf, which counts its use"))
        self.use_choice.setCurrentIndex(max(0, self.use_choice.findData(repo.get_global_setting("develop_chemistry_use", USE_MIX))))
        self.use_choice.currentChanged.connect(self._on_use)
        layout.addWidget(self.use_choice)

        self.batch_combo = StepCombo()
        self.batch_combo.currentIndexChanged.connect(self._on_edit)
        self._batch_label = form_row(layout, tr("Shelf batch"), self.batch_combo, tr("The developer batch this run goes through"))
        self.batch_empty = hint_label(
            tr("No developer for this process is on the Chemistry shelf. Mix one here, or add it on the Chemistry tab.")
        )
        layout.addWidget(self.batch_empty)

        self.product_combo = StepCombo()
        self.product_combo.currentIndexChanged.connect(self._on_product)
        self._product_label = form_row(
            layout, tr("Developer"), self.product_combo, tr("The developer or kit, which sets its dilutions and rules")
        )
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText(tr("e.g. Rodinal"))
        self.name_edit.textChanged.connect(self._on_edit)
        self._name_label = form_row(layout, tr("Name"), self.name_edit, tr("The name of a developer that is not in the list, for the log"))
        self.dilution_combo = StepCombo()
        self.dilution_combo.currentIndexChanged.connect(self._on_edit)
        self._dilution_label = form_row(
            layout, tr("Dilution"), self.dilution_combo, tr("The working strength, from the dilutions the maker lists")
        )
        self.dilution_edit = QLineEdit()
        self.dilution_edit.setPlaceholderText(tr("e.g. 1+50, stock"))
        self.dilution_edit.textChanged.connect(self._on_edit)
        self._dilution_edit_label = form_row(
            layout, tr("Dilution"), self.dilution_edit, tr("Working strength, for example 1+1, 1+50 or stock")
        )

        self.amounts_label = body_label()
        layout.addWidget(self.amounts_label)
        self.batch_status = body_label()
        layout.addWidget(self.batch_status)
        self.shelf_btn = labeled_action(
            "mdi6.plus",
            tr("Add to Chemistry Shelf"),
            tr("Add to Chemistry Shelf: keep this mix as a batch with the maker's capacity and reuse rule at this volume"),
        )
        self.shelf_btn.clicked.connect(self._add_to_shelf)
        layout.addWidget(self.shelf_btn)
        self.messages = HintList()
        layout.addWidget(self.messages)
        self.source_label = SourceLabel()
        layout.addWidget(self.source_label)

    # ── context ─────────────────────────────────────────────────────────

    def set_context(self, process: str, volume_ml: int, rolls: float, rotary: bool) -> None:
        self._volume, self._rolls, self._rotary = volume_ml, rolls, rotary
        if process != self._process:
            self._process = process
            self._fill_products()
            self._fill_batches()
        self._sync()

    def refresh(self) -> None:
        """Read the Chemistry shelf again, after another panel changed it."""
        self._fill_batches()
        self._sync()

    def state(self) -> ChemistryState:
        return self._state

    def _fill_products(self) -> None:
        blocked = self.product_combo.blockSignals(True)
        self.product_combo.clear()
        entries = self._data.developers(self._process) if self._process == PROCESS_BW else self._data.kits_for(self._process)
        for entry in entries:
            self.product_combo.addItem(entry.name, entry.id)
        self.product_combo.addItem(tr("Other"), "")
        saved = self._repo.get_global_setting(f"develop_product_{self._process}", "")
        self.product_combo.setCurrentIndex(max(0, self.product_combo.findData(saved)))
        self.product_combo.blockSignals(blocked)
        if isinstance(self._product_label, QLabel):
            self._product_label.setText(tr("Developer") if self._process == PROCESS_BW else tr("Kit"))
        self._fill_dilutions()

    def _fill_dilutions(self) -> None:
        product = self._data.product(self.product_combo.currentData() or "")
        blocked = self.dilution_combo.blockSignals(True)
        self.dilution_combo.clear()
        for entry in product.dilutions if product else ():
            self.dilution_combo.addItem(entry.label, entry.ratio)
        if product is not None:
            saved = self._repo.get_global_setting(f"develop_dilution_{product.id}", "")
            self.dilution_combo.setCurrentIndex(max(0, self.dilution_combo.findData(saved)))
        self.dilution_combo.blockSignals(blocked)

    def _fill_batches(self) -> None:
        wanted = self.batch_combo.currentData()
        blocked = self.batch_combo.blockSignals(True)
        self.batch_combo.clear()
        for batch in self._inventory.chemistry:
            if is_developer(batch) and not batch.retired and batch.process == self._process:
                self.batch_combo.addItem(batch.label, batch.id)
        self.batch_combo.setCurrentIndex(max(0, self.batch_combo.findData(wanted)) if self.batch_combo.count() else -1)
        self.batch_combo.blockSignals(blocked)

    # ── edits ───────────────────────────────────────────────────────────

    def _on_use(self, _index: int) -> None:
        self._repo.save_global_setting("develop_chemistry_use", self.use_choice.currentData())
        self._on_edit()

    def _on_product(self, _index: int) -> None:
        self._repo.save_global_setting(f"develop_product_{self._process}", self.product_combo.currentData() or "")
        self._fill_dilutions()
        self._on_edit()

    def _on_edit(self, *_args) -> None:
        if self._updating:
            return
        product = self._data.product(self.product_combo.currentData() or "")
        if product is not None and self.dilution_combo.currentData():
            self._repo.save_global_setting(f"develop_dilution_{product.id}", self.dilution_combo.currentData())
        self._sync()
        self.changed.emit()

    def select_batch(self, batch_id: str) -> None:
        self._updating = True
        try:
            self.use_choice.setCurrentIndex(self.use_choice.findData(USE_BATCH))
            self._fill_batches()
            self.batch_combo.setCurrentIndex(max(0, self.batch_combo.findData(batch_id)))
        finally:
            self._updating = False
        self._on_edit()

    def _add_to_shelf(self) -> None:
        state = self._state
        dilution = state.product.dilution(state.dilution) if state.product else None
        if state.product is not None and dilution is not None:
            batch = batch_from_product(state.product, dilution, self._volume, self._today())
        elif state.kit is not None:
            batch = batch_from_kit(state.kit, self._volume, self._today(), self._rotary)
        else:
            return
        self._inventory.chemistry.append(batch)
        InventoryStore.save_chemistry(self._inventory)
        self.select_batch(batch.id)
        self.inventory_saved.emit()

    # ── what the card shows ─────────────────────────────────────────────

    def _sync(self) -> None:
        from_shelf = self.use_choice.currentData() == USE_BATCH
        batch = self._inventory.get_chemistry(self.batch_combo.currentData() or "") if from_shelf else None
        linked_product = self._data.product(batch.product_id) if batch is not None and batch.product_id else None
        linked_kit = self._data.kit(batch.product_id) if batch is not None and batch.product_id else None
        linked = linked_product is not None or linked_kit is not None
        color = self._process != PROCESS_BW
        chosen = self.product_combo.currentData() or ""
        product = linked_product or (None if linked or color else self._data.product(chosen))
        kit = linked_kit or (self._data.kit(chosen) if color and not linked else None)
        if batch is not None and (batch.dilution or linked):
            dilution_text = batch.dilution
        elif product is not None:
            dilution_text = self.dilution_combo.currentData() or ""
        else:
            dilution_text = "" if color else self.dilution_edit.text().strip()
        other = product is None and kit is None
        if batch is not None:
            name = batch.label
        elif product is not None:
            name = product.name
        else:
            name = kit.name if kit is not None else self.name_edit.text().strip()
        check = None if color else check_mix(product, dilution_text, self._volume, self._rolls)
        self._state = ChemistryState(product, kit, dilution_text, batch, name, check)

        for widget in (self.batch_combo, self._batch_label):
            widget.setVisible(from_shelf and self.batch_combo.count() > 0)
        self.batch_empty.setVisible(from_shelf and self.batch_combo.count() == 0)
        for widget in (self.product_combo, self._product_label):
            widget.setVisible(not linked)
        listed = product is not None and not linked and not (batch is not None and batch.dilution)
        for widget in (self.dilution_combo, self._dilution_label):
            widget.setVisible(listed)
        typed = other and not color and not (batch is not None and batch.dilution)
        for widget in (self.dilution_edit, self._dilution_edit_label):
            widget.setVisible(typed)
        for widget in (self.name_edit, self._name_label):
            widget.setVisible(other and batch is None)

        self.amounts_label.setText(self._amounts_text(product, kit, dilution_text, batch))
        self.amounts_label.setVisible(bool(self.amounts_label.text()))
        self.batch_status.setText(self._batch_text(batch) if batch is not None else "")
        self.batch_status.setVisible(batch is not None)
        dilution = product.dilution(dilution_text) if product is not None else None
        reusable = (dilution is not None and not dilution.one_shot) or kit is not None
        self.shelf_btn.setVisible(not from_shelf)
        self.shelf_btn.setEnabled(reusable and self._volume > 0)
        self.messages.set_lines(self._messages(product, kit, dilution, batch, check, from_shelf))
        record = product or kit
        self.source_label.show_source(record.source_name if record else "", record.source if record else "")

    def _amounts_text(self, product: Optional[Product], kit: Optional[Kit], dilution_text: str, batch: Optional[ChemistryBatch]) -> str:
        if self._volume <= 0:
            return ""
        if batch is not None:
            return tr("This run takes {volume} of the batch.", volume=format_ml(self._volume))
        if kit is not None:
            return tr(
                "Each bath takes {volume}. Mix the kit as its sheet says: the Mixing Calculator scales a kit.",
                volume=format_ml(self._volume),
            )
        parts = parse_dilution(dilution_text)
        return "" if parts is None else measure_text(product, parts, self._volume)

    def _batch_text(self, batch: ChemistryBatch) -> str:
        used, left = rolls_used(batch), remaining_rolls(batch)
        if batch.one_shot:
            parts = [tr("Used once, then discarded.")]
        elif left is None:
            parts = [tr("{rolls} developed so far. The batch has no capacity set.", rolls=rolls_text(used))]
        else:
            parts = [tr("{rolls} developed so far, {left} left.", rolls=rolls_text(used), left=rolls_text(left))]
        rule = reuse_text(batch_rule(batch))
        if rule:
            parts.append(tr("Reuse step: {rule}.", rule=rule))
        return " ".join(parts)

    def _messages(
        self,
        product: Optional[Product],
        kit: Optional[Kit],
        dilution: Optional[Dilution],
        batch: Optional[ChemistryBatch],
        check: Optional[MixCheck],
        from_shelf: bool,
    ) -> list[tuple[str, str]]:
        lines: list[tuple[str, str]] = []
        if check is not None:
            lines += [("warning", text) for text in check.warnings] + [("muted", text) for text in check.notes]
        if batch is not None:
            lines.append(("warning", over_capacity(batch, self._rolls) or ""))
            status = batch_status(batch, self._today())
            if status == STATUS_EXPIRED:
                lines.append(("warning", tr("Past its shelf life. Mix a fresh batch.")))
            elif status == STATUS_SPENT:
                lines.append(("warning", tr("At capacity. Mix a fresh batch.")))
        elif not from_shelf and self._volume > 0:
            lines.append(("muted", scaled_rules_text(dilution, kit, self._volume)))
        notes = [dilution.note if dilution else "", dilution.capacity_note if dilution else ""]
        notes += [dilution.reuse.note if dilution and dilution.reuse else "", product.note if product else ""]
        if kit is not None:
            notes += [kit.capacity_note, kit.reuse.note if kit.reuse else "", kit.note]
        return lines + [("muted", text) for text in notes]


# ── time ─────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class TimeContext:
    """What the Time card needs from the cards above it."""

    process: str = PROCESS_BW
    push: int = 0
    agitation: str = AGITATION_HAND
    rotary_percent: float = 0.0
    chemistry: ChemistryState = ChemistryState()
    film_names: tuple[str, ...] = ()


class PlanView(QWidget):
    """The plan line by line: what changed, by how much, and the time after it."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setHorizontalSpacing(THEME.space_lg)
        self._grid.setVerticalSpacing(THEME.space_sm)
        self._grid.setColumnStretch(0, 1)
        self.rows: list[tuple[str, str, str]] = []

    def set_plan(self, plan: TimePlan) -> None:
        rows = [(line.text, line.change, format_dev_time(line.seconds)) for line in plan.lines]
        if rows == self.rows:
            return
        self.rows = rows
        clear_layout(self._grid)
        for row, (text, change, seconds) in enumerate(rows):
            for column, (value, color) in enumerate(
                ((text, THEME.text_secondary), (change, THEME.text_hint), (seconds, THEME.text_primary))
            ):
                label = QLabel(value)
                label.setWordWrap(column == 0)
                label.setStyleSheet(f"color: {color}; font-size: {THEME.font_size_base}px;")
                label.setAlignment((Qt.AlignmentFlag.AlignLeft if column == 0 else Qt.AlignmentFlag.AlignRight) | Qt.AlignmentFlag.AlignTop)
                self._grid.addWidget(label, row, column)
        self.setVisible(bool(rows))


class TimeCard(QWidget):
    """The base time and what it assumes, the temperature, and the plan that ends in the time to develop for.
    With an AGO the card shows no temperature: the AGO compensates for it."""

    changed = pyqtSignal()

    def __init__(self, data: DevelopmentData, library: Callable[[], GearLibrary], repo, parent=None) -> None:
        super().__init__(parent)
        self._data = data
        self._library = library
        self._repo = repo
        self._context = TimeContext()
        self._plan = TimePlan()
        self._base = BaseTime()
        self._rows: list[DevTime] = []
        self._row_push: Optional[int] = None
        self._film_followed = True
        self._updating = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(THEME.space_md)

        self.source_combo = StepCombo.of(
            [tr("Data Sheet"), tr("Saved Process"), tr("Shelf Batch"), tr("Typed")],
            tr("Where the base time comes from: the maker's sheet, a saved recipe, the batch or your own entry"),
            data=(BASE_SHEET, BASE_RECIPE, BASE_BATCH, BASE_TYPED),
        )
        self.source_combo.currentIndexChanged.connect(self._on_edit)
        form_row(layout, tr("Base time"), self.source_combo)

        self.film_combo = StepCombo()
        self.film_combo.addItem(tr("Choose a film"), "")
        for film in data.films():
            self.film_combo.addItem(film, film)
        self.film_combo.currentIndexChanged.connect(self._on_film)
        self._film_label = form_row(layout, tr("Film"), self.film_combo, tr("The film whose data-sheet time to look up"))
        self.row_combo = StepCombo()
        self.row_combo.currentIndexChanged.connect(self._on_edit)
        self._row_label = form_row(layout, tr("Listed time"), self.row_combo, tr("The maker's time for the exposure index you shot at"))

        self.recipe_combo = StepCombo()
        self.recipe_combo.currentIndexChanged.connect(self._on_edit)
        self._recipe_label = form_row(
            layout, tr("Saved process"), self.recipe_combo, tr("A saved development recipe from your Gear Bag that fills the base time")
        )

        self.time_edit = QLineEdit()
        self.time_edit.setPlaceholderText(tr(DEV_TIME_HINT))
        self.time_edit.textChanged.connect(self._on_edit)
        self._time_label = form_row(layout, tr("Time"), self.time_edit, tr("Your own development time for this film and exposure index"))
        self.base_temperature_spin = decimal_field(5, 50, " °C", tr("The temperature your typed time is for"))
        self.base_temperature_spin.setValue(_DEFAULT_TEMPERATURE_C)
        self.base_temperature_spin.valueChanged.connect(self._on_edit)
        self._base_temperature_label = form_row(layout, tr("Time is for"), self.base_temperature_spin)

        self.temperature_spin = decimal_field(5, 50, "", tr("The temperature of the developer when you pour it in"))
        self.temperature_spin.setValue(_DEFAULT_TEMPERATURE_C)
        self.temperature_spin.valueChanged.connect(self._on_edit)
        self._temperature_label = form_row(layout, tr("Temperature (°C)"), self.temperature_spin)

        self.temperature_btn = labeled_toggle(
            "mdi6.thermometer",
            tr("Compensate for Temperature"),
            True,
            tr("Compensate for Temperature: change the time for a developer that is warmer or colder than the base time assumes"),
            align_left=True,
        )
        self.reuse_btn = labeled_toggle(
            "mdi6.recycle",
            tr("Add Time for Reuse"),
            True,
            tr("Add Time for Reuse: lengthen the time by the batch's own rule for the film it has developed"),
            align_left=True,
        )
        self.low_volume_btn = labeled_toggle(
            "mdi6.cup-outline",
            tr("Add Time for Small Volume"),
            True,
            tr("Add Time for Small Volume: lengthen the time as the maker says when a roll gets less developer than the full amount"),
            align_left=True,
        )
        for button in (self.temperature_btn, self.reuse_btn, self.low_volume_btn):
            button.toggled.connect(self._on_edit)
            layout.addWidget(button)

        self.sheet_hint = hint_label("")
        layout.addWidget(self.sheet_hint)
        self.plan_view = PlanView()
        layout.addWidget(self.plan_view)
        self.result_label = value_label()
        layout.addWidget(self.result_label)
        self.messages = HintList()
        layout.addWidget(self.messages)
        self.source_label = SourceLabel()
        layout.addWidget(self.source_label)
        self.refresh_library()

    # ── context ─────────────────────────────────────────────────────────

    def refresh_library(self) -> None:
        """Read the user's own processes again, after the Gear Bag changed. The built-in ones are the
        Data Sheet rows, which the Data Sheet base already lists."""
        wanted = self.recipe_combo.currentData()
        blocked = self.recipe_combo.blockSignals(True)
        self.recipe_combo.clear()
        self.recipe_combo.addItem(tr("Choose a saved process"), "")
        for process in self._library().processes:
            if not process.is_bundled:
                self.recipe_combo.addItem(process.resolved_display_name, process.id)
        self.recipe_combo.setCurrentIndex(max(0, self.recipe_combo.findData(wanted)))
        self.recipe_combo.blockSignals(blocked)

    def set_context(self, context: TimeContext) -> None:
        previous, self._context = self._context, context
        self._updating = True
        try:
            if context.process != previous.process or self._reference(context) != self._reference(previous):
                reference = self._reference(context)
                self.temperature_spin.setValue(reference if reference is not None else _DEFAULT_TEMPERATURE_C)
            if self._film_followed:
                match = next((film for film in map(self._data.match_film, context.film_names) if film), "")
                self.film_combo.setCurrentIndex(max(0, self.film_combo.findData(match)))
            self._fill_rows()
        finally:
            self._updating = False
        self._sync()

    def _reference(self, context: TimeContext) -> Optional[float]:
        """The temperature the developer is brought to: 20 °C for black and white, the kit's own for color."""
        if context.process == PROCESS_BW:
            return _DEFAULT_TEMPERATURE_C
        kit = context.chemistry.kit
        return kit.reference(context.agitation != AGITATION_HAND) if kit is not None else None

    def _fill_rows(self) -> None:
        chemistry = self._context.chemistry
        film = self.film_combo.currentData() or ""
        rows = []
        if self._context.process == PROCESS_BW and chemistry.product is not None and chemistry.dilution:
            rows = self._data.times_for(film, chemistry.product.id, chemistry.dilution)
        fresh = [row.id for row in rows] != [row.id for row in self._rows]
        blocked = self.row_combo.blockSignals(True)
        if fresh:
            self._rows = rows
            self.row_combo.clear()
            for row in rows:
                self.row_combo.addItem(self._row_text(row), row.id)
        # The row follows the push until the user picks another one for the same push.
        if fresh or self._row_push != self._context.push:
            self._row_push = self._context.push
            wanted = next((row.id for row in rows if row.push == self._context.push), None)
            if wanted is not None:
                self.row_combo.setCurrentIndex(self.row_combo.findData(wanted))
        self.row_combo.blockSignals(blocked)

    def _row_text(self, row: DevTime) -> str:
        parts = [tr("EI {value}", value=row.ei) if row.ei else format_c(row.temperature_c)]
        if row.max_seconds:
            parts.append(tr("{low} to {high}", low=format_dev_time(row.seconds), high=format_dev_time(row.max_seconds)))
        else:
            parts.append(format_dev_time(row.seconds))
        return " · ".join(parts)

    def _on_film(self, _index: int) -> None:
        if self._updating:
            return
        self._film_followed = False
        self._fill_rows()
        self._on_edit()

    def _on_edit(self, *_args) -> None:
        if self._updating:
            return
        self._sync()
        self.changed.emit()

    # ── the plan ────────────────────────────────────────────────────────

    def plan(self) -> TimePlan:
        return self._plan

    def base(self) -> BaseTime:
        return self._base

    def temperature(self) -> float:
        return self.temperature_spin.value()

    def ago(self) -> bool:
        return self._context.agitation == AGITATION_AGO

    def run_temperature(self) -> Optional[float]:
        """The temperature a run logs. With an AGO it is the one the base time is for, which the AGO compensates to."""
        return self._base.temperature_c if self.ago() else self.temperature()

    def recipe_id(self) -> str:
        return (self.recipe_combo.currentData() or "") if self.source_combo.currentData() == BASE_RECIPE else ""

    def _row(self) -> Optional[DevTime]:
        row_id = self.row_combo.currentData()
        return next((row for row in self._rows if row.id == row_id), None)

    def _typed(self, temperature_c: Optional[float], label: str = "") -> BaseTime:
        return BaseTime(seconds=parse_dev_time(self.time_edit.text()), temperature_c=temperature_c, label=label, push=self._context.push)

    def _base_time(self) -> tuple[BaseTime, str, bool]:
        """The base time, a line that says what is missing, and whether the time is typed."""
        context, source = self._context, self.source_combo.currentData()
        chemistry, named = context.chemistry, not self.ago()
        if source == BASE_TYPED:
            return self._typed(self.base_temperature_spin.value()), "", True
        if source == BASE_BATCH:
            if chemistry.batch is None:
                return BaseTime(), tr("Choose a Shelf Batch on the Chemistry card to use its base time."), False
            if chemistry.batch.base_time_seconds is None:
                return BaseTime(), tr("This batch has no base time. Set one on the Chemistry tab, or choose Typed as the base time."), False
            return base_from_batch(chemistry.batch), "", False
        if source == BASE_RECIPE:
            recipe = self._library().get_process(self.recipe_combo.currentData() or "")
            if recipe is None or recipe.time_seconds is None:
                return BaseTime(), tr("Choose a saved process that holds a time."), False
            base = BaseTime(
                seconds=recipe.time_seconds,
                temperature_c=recipe.temperature_c if recipe.temperature_c is not None else self._reference(context),
                label=tr("Saved process: {label}", label=recipe.resolved_display_name),
                push=recipe.push_pull,
            )
            return base, "", False
        if context.process != PROCESS_BW:
            if chemistry.kit is None:
                return BaseTime(), tr("No data-sheet time for this kit. Choose Shelf Batch or Typed as the base time."), False
            return base_from_kit(chemistry.kit, context.agitation != AGITATION_HAND, temperature=named), "", False
        row = self._row()
        if row is None:
            if chemistry.product is None:
                return (
                    BaseTime(),
                    tr("Choose a developer on the Chemistry card to look up its time, or choose Typed as the base time."),
                    False,
                )
            if not self.film_combo.currentData() and not self._rows:
                return BaseTime(), tr("Choose a film to look up its data-sheet time."), False
            return (
                BaseTime(),
                tr("The starter table has no time for this film in this developer and dilution. Choose Typed as the base time."),
                False,
            )
        base = base_from_row(row, temperature=named)
        if row.max_seconds:
            hint = tr(
                "The maker prints {low} to {high}. Type the time you want.",
                low=format_dev_time(row.seconds),
                high=format_dev_time(row.max_seconds),
            )
            typed = self._typed(row.temperature_c, base.label)
            return replace(typed, push=row.push, agitation=row.agitation, source=row.source, source_name=row.source_name), hint, True
        # A row the user picked for an exposure index between whole stops is the time for this run.
        return (base if row.push is not None else replace(base, push=context.push)), row.note, False

    def _sync(self) -> None:
        context, source = self._context, self.source_combo.currentData()
        sheet_bw = source == BASE_SHEET and context.process == PROCESS_BW
        self._base, hint, typed = self._base_time()
        for widget in (self.film_combo, self._film_label):
            widget.setVisible(sheet_bw)
        for widget in (self.row_combo, self._row_label):
            widget.setVisible(sheet_bw and bool(self._rows))
        for widget in (self.recipe_combo, self._recipe_label):
            widget.setVisible(source == BASE_RECIPE)
        for widget in (self.time_edit, self._time_label):
            widget.setVisible(typed)
        for widget in (self.base_temperature_spin, self._base_temperature_label):
            widget.setVisible(source == BASE_TYPED and not self.ago())
        for widget in (self.temperature_spin, self._temperature_label):
            widget.setVisible(not self.ago())

        chemistry = context.chemistry
        self._plan = plan_time(
            PlanInput(
                process=context.process,
                base=self._base,
                temperature_c=self.temperature(),
                push=context.push,
                agitation=context.agitation,
                rotary_percent=context.rotary_percent,
                compensate_temperature=self.temperature_btn.isChecked(),
                add_reuse_time=self.reuse_btn.isChecked(),
                add_low_volume_time=self.low_volume_btn.isChecked(),
                low_volume_percent=chemistry.check.extra_time_percent if chemistry.check is not None else 0.0,
                batch=chemistry.batch,
                product=chemistry.product,
                kit=chemistry.kit,
                table=self._data.temperature_table(),
            )
        )
        plan = self._plan
        if not plan.lines and not hint:
            hint = tr("Enter a base time to see the time this run needs.")
        self.sheet_hint.setText(hint)
        self.sheet_hint.setVisible(bool(hint))
        for key, button in ((LINE_TEMPERATURE, self.temperature_btn), (LINE_REUSE, self.reuse_btn), (LINE_LOW_VOLUME, self.low_volume_btn)):
            button.setVisible(key in plan.optional)
        self.plan_view.set_plan(plan)
        self.result_label.setText(self._result_text(plan))
        self.result_label.setVisible(bool(self.result_label.text()))
        self.messages.set_lines([("warning", text) for text in plan.warnings])
        self.source_label.show_sources(plan.sources)

    def _result_text(self, plan: TimePlan) -> str:
        if not plan.lines:
            return ""
        if plan.seconds is None:
            return tr("No time for these settings")
        if plan.ago:
            return tr("Enter in AGO: {value}", value=format_dev_time(plan.seconds))
        return tr("Develop for {value}", value=format_dev_time(plan.seconds))


# ── finish ───────────────────────────────────────────────────────────────


class FinishCard(QWidget):
    """Logs the run: the developer and the other baths count the films, and each Fridge roll becomes a developed record."""

    log_requested = pyqtSignal()

    def __init__(self, inventory: Inventory, parent=None) -> None:
        super().__init__(parent)
        self._inventory = inventory
        self._bath_toggles: dict[str, QPushButton] = {}
        self._baths_shown: tuple[str, ...] = ()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(THEME.space_md)
        self.summary_label = body_label()
        layout.addWidget(self.summary_label)
        self.missing_label = hint_label()
        layout.addWidget(self.missing_label)
        self.baths_header = section_subheader(tr("ALSO USED"))
        layout.addWidget(self.baths_header)
        self.baths_box = QWidget()
        self._baths_layout = QVBoxLayout(self.baths_box)
        self._baths_layout.setContentsMargins(0, 0, 0, 0)
        self._baths_layout.setSpacing(THEME.space_sm)
        layout.addWidget(self.baths_box)
        self.log_btn = labeled_action(
            "mdi6.clipboard-check-outline",
            tr("Log Development"),
            tr("Log Development: count this run on its chemistry and take its rolls off their Film Fridge lines"),
            primary=True,
        )
        self.log_btn.clicked.connect(self.log_requested)
        layout.addWidget(self.log_btn)
        self.status_label = hint_label("")
        self.status_label.setVisible(False)
        layout.addWidget(self.status_label)

    def show_run(self, process: str, developer: Optional[ChemistryBatch], summary: str, missing: str) -> None:
        """The run as it would be logged. `missing` says what stops it, or is empty."""
        baths = tuple(
            batch.id
            for batch in self._inventory.chemistry
            if not is_developer(batch) and not batch.retired and batch.process == process and batch is not developer
        )
        if baths != self._baths_shown:
            self._baths_shown = baths
            clear_layout(self._baths_layout)
            self._bath_toggles = {}
            for batch_id in baths:
                batch = self._inventory.get_chemistry(batch_id)
                assert batch is not None
                toggle = tool_toggle("", batch.label, tr("Count this run on {value} as well", value=batch.label), align_left=True)
                toggle.setChecked(True)
                self._baths_layout.addWidget(toggle)
                self._bath_toggles[batch_id] = toggle
        self.baths_header.setVisible(bool(baths))
        self.baths_box.setVisible(bool(baths))
        self.summary_label.setText("" if missing else summary)
        self.summary_label.setVisible(not missing)
        self.missing_label.setText(missing)
        self.missing_label.setVisible(bool(missing))
        self.log_btn.setEnabled(not missing)

    def bath_ids(self) -> tuple[str, ...]:
        return tuple(batch_id for batch_id, toggle in self._bath_toggles.items() if toggle.isChecked())

    def show_status(self, text: str, kind: str = "success") -> None:
        set_hint_kind(self.status_label, kind)
        self.status_label.setText(text)
        self.status_label.setVisible(bool(text))
