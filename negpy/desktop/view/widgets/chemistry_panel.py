"""The Chemistry shelf: mixed batches, how much film each has developed, and the time the next run needs."""

from __future__ import annotations

from datetime import date
from typing import Callable, Optional

import qtawesome as qta
from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import (
    QDialog,
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from negpy.desktop.view.confirm import confirm_delete_named
from negpy.desktop.view.styles.templates import (
    add_choice_items,
    header_row,
    hint_label,
    icon_button,
    labeled_action,
    labeled_toggle,
    pin_dialog_default,
    section_subheader,
    select_choice,
    set_hint_kind,
    tool_toggle,
    wrap_tooltip,
)
from negpy.desktop.view.styles.theme import THEME
from negpy.desktop.view.widgets.develop_cards import HintList, SourceLabel, int_field, saved_rotary
from negpy.desktop.view.widgets.dialog_geometry import remember_dialog_geometry
from negpy.desktop.view.widgets.inventory_common import fit_list_height, form_row
from negpy.desktop.view.widgets.segmented_choice import SegmentedChoice
from negpy.desktop.view.widgets.step_combo import StepCombo
from negpy.features.metadata.capture import DEV_TIME_HINT, format_dev_time, format_temperature, parse_dev_time, parse_temperature
from negpy.features.metadata.gear_models import GearLibrary
from negpy.kernel.system.i18n import mark, tr
from negpy.services.development.chemistry import batch_from_kit, batch_from_product, scaled_rules_text
from negpy.services.development.models import DevelopmentData, Dilution, Kit, Product
from negpy.services.development.store import DevelopmentStore
from negpy.services.inventory.logic import (
    DATE_HINT,
    ROLL_UNIT_HINT,
    STATUS_EXPIRED,
    STATUS_FRESH,
    STATUS_LOW,
    STATUS_RETIRED,
    STATUS_SPENT,
    age_days,
    batch_status,
    compensated_time,
    compensation_factor,
    compensation_steps,
    expires_on,
    is_developer,
    normalize_date,
    parse_date,
    remove_use,
    rolls_used,
)
from negpy.services.inventory.models import (
    CHEMISTRY_KINDS,
    CHEMISTRY_PROCESSES,
    COMP_MODES,
    COMP_NONE,
    COMP_PERCENT,
    ChemistryBatch,
    ChemistryUse,
    Inventory,
)
from negpy.services.inventory.store import InventoryStore

_LIST_MAX_HEIGHT = 180
_LOG_MAX_HEIGHT = 140
_DEFAULT_VOLUME_ML = 1000

_COMP_CHOICES = (("", tr("Off")), ("", tr("Percent")), ("", tr("Seconds")))
# The stored kinds, marked so that the Kind list shows them translated.
_KIND_LABELS = (
    mark("Developer"),
    mark("Stop Bath"),
    mark("Fixer"),
    mark("Bleach Bath"),
    mark("Blix"),
    mark("Stabilizer"),
    mark("Wash Aid"),
)

_STATUS_ICONS = {
    STATUS_FRESH: ("mdi6.flask-outline", "text_hint"),
    STATUS_LOW: ("mdi6.alert-outline", "warn_amber"),
    STATUS_SPENT: ("mdi6.alert-circle-outline", "error_text"),
    STATUS_EXPIRED: ("mdi6.alert-circle-outline", "error_text"),
    STATUS_RETIRED: ("mdi6.archive-outline", "text_muted"),
}
_STATUS_HINT_KINDS = {STATUS_FRESH: "muted", STATUS_LOW: "warning", STATUS_SPENT: "error", STATUS_EXPIRED: "error", STATUS_RETIRED: "muted"}


def _status_text(status: str) -> str:
    return {
        STATUS_FRESH: tr("Good to use."),
        STATUS_LOW: tr("Near the end of its capacity or shelf life."),
        STATUS_SPENT: tr("At capacity. Mix a fresh batch."),
        STATUS_EXPIRED: tr("Past its shelf life. Mix a fresh batch."),
        STATUS_RETIRED: tr("Retired."),
    }[status]


def compensation_note(batch: ChemistryBatch, base_seconds: Optional[int]) -> str:
    """Why the next run through `batch` takes the time it does, in one sentence."""
    if base_seconds is None:
        return tr("Enter a base time to see the time this run needs.")
    used = f"{rolls_used(batch):g}"
    steps = compensation_steps(batch)
    if steps == 0:
        return tr(
            "Base time {base}. No time is added yet, with {used} rolls through this batch.", base=format_dev_time(base_seconds), used=used
        )
    if batch.comp_mode == COMP_PERCENT:
        return tr(
            "Base time {base}, plus {amount}% for the {used} rolls through this batch.",
            base=format_dev_time(base_seconds),
            amount=f"{round((compensation_factor(batch) - 1.0) * 100.0, 2):g}",
            used=used,
        )
    amount = f"{batch.comp_amount * steps:g}"
    return tr(
        "Base time {base}, plus {amount} s for the {used} rolls through this batch.",
        base=format_dev_time(base_seconds),
        amount=amount,
        used=used,
    )


class AddChemistryDialog(QDialog):
    """The "+" flow of the Chemistry shelf: a product its maker lists, one of its dilutions, and the volume mixed.
    Add gives batch() with the maker's rules at that volume; Add Custom accepts with none, for a blank batch."""

    def __init__(self, parent, data: DevelopmentData, *, today: date, rotary: bool = False, repo=None) -> None:
        super().__init__(parent)
        self._today = today
        self._rotary = rotary
        self._repo = repo
        self._custom = False
        self._entries: list[Product | Kit] = data.shelf_entries()
        self.setWindowTitle(tr("Add Chemistry"))
        self.setMinimumWidth(420)

        root = QVBoxLayout(self)
        root.setContentsMargins(THEME.space_2xl, THEME.space_2xl, THEME.space_2xl, THEME.space_2xl)
        root.setSpacing(THEME.space_xl)
        form = QVBoxLayout()
        form.setSpacing(THEME.space_md)

        self.product_combo = StepCombo()
        for entry in self._entries:
            self.product_combo.addItem(self._entry_label(entry), entry.id)
        saved = repo.get_global_setting("chemistry_add_product", "") if repo is not None else ""
        self.product_combo.setCurrentIndex(max(0, self.product_combo.findData(saved)))
        self.product_combo.currentIndexChanged.connect(self._on_product)
        form_row(form, tr("Product"), self.product_combo, tr("The developer, bath or kit you mixed, from the makers' data sheets"))

        self.dilution_combo = StepCombo()
        self.dilution_combo.currentIndexChanged.connect(self._sync)
        self._dilution_label = form_row(
            form, tr("Dilution"), self.dilution_combo, tr("The working strength, from the dilutions the maker lists")
        )

        self.volume_spin = int_field(0, 20000, " mL", tr("How much working solution you mixed"), empty_at_zero=True)
        volume = repo.get_global_setting("chemistry_add_volume_ml", _DEFAULT_VOLUME_ML) if repo is not None else _DEFAULT_VOLUME_ML
        self.volume_spin.setValue(int(volume) if isinstance(volume, (int, float)) and volume > 0 else _DEFAULT_VOLUME_ML)
        self.volume_spin.valueChanged.connect(self._sync)
        form_row(form, tr("Volume"), self.volume_spin)
        root.addLayout(form)

        self.messages = HintList()
        root.addWidget(self.messages)
        self.source_label = SourceLabel()
        root.addWidget(self.source_label)
        root.addWidget(hint_label(tr("Pick the chemistry you mixed from the makers' list, or add a custom batch.")))
        root.addStretch()
        root.addLayout(self._build_footer())
        self._on_product()
        remember_dialog_geometry(self, repo, "add_chemistry")

    def _build_footer(self) -> QHBoxLayout:
        row = QHBoxLayout()
        self.custom_btn = QPushButton(tr("Add Custom"))
        self.custom_btn.setToolTip(wrap_tooltip(tr("Add a blank batch to fill in by hand, for chemistry the list does not carry")))
        self.custom_btn.clicked.connect(self._pick_custom)
        row.addWidget(self.custom_btn)
        row.addStretch()
        cancel_btn = QPushButton(tr("Cancel"))
        cancel_btn.setToolTip(wrap_tooltip(tr("Close without adding anything")))
        cancel_btn.clicked.connect(self.reject)
        self.add_btn = QPushButton(tr("Add"))
        self.add_btn.setToolTip(wrap_tooltip(tr("Add the batch with the maker's shelf life, capacity and reuse step for this volume")))
        self.add_btn.clicked.connect(self._accept_product)
        row.addWidget(cancel_btn)
        row.addWidget(self.add_btn)
        pin_dialog_default(self.add_btn, cancel_btn, self.custom_btn)
        return row

    @staticmethod
    def _entry_label(entry: Product | Kit) -> str:
        """A product by its name, a kit by the developer its batch holds."""
        if isinstance(entry, Kit):
            step = entry.developer_step()
            return " ".join(part for part in (entry.name, tr(step.name) if step else "") if part)
        return entry.name

    def _entry(self) -> Optional[Product | Kit]:
        index = self.product_combo.currentIndex()
        return self._entries[index] if 0 <= index < len(self._entries) else None

    def _dilution(self) -> Optional[Dilution]:
        entry = self._entry()
        return entry.dilution(self.dilution_combo.currentData() or "") if isinstance(entry, Product) else None

    def _on_product(self, *_args) -> None:
        entry = self._entry()
        blocked = self.dilution_combo.blockSignals(True)
        self.dilution_combo.clear()
        for dilution in entry.dilutions if isinstance(entry, Product) else ():
            self.dilution_combo.addItem(dilution.label, dilution.ratio)
        self.dilution_combo.blockSignals(blocked)
        self._sync()

    def _ready(self) -> bool:
        entry = self._entry()
        if entry is None or self.volume_spin.value() <= 0:
            return False
        return isinstance(entry, Kit) or self._dilution() is not None

    def _sync(self, *_args) -> None:
        entry = self._entry()
        product = entry if isinstance(entry, Product) else None
        kit = entry if isinstance(entry, Kit) else None
        dilution = self._dilution()
        for widget in (self.dilution_combo, self._dilution_label):
            widget.setVisible(product is not None)
        volume = self.volume_spin.value()
        if volume <= 0:
            lines = [("warning", tr("Type the volume you mixed."))]
        elif dilution is not None and dilution.one_shot:
            lines = [("muted", tr("This dilution is used once and discarded, so the batch has no capacity."))]
        else:
            lines = [("muted", scaled_rules_text(dilution, kit, volume))]
        notes = [dilution.note if dilution else "", dilution.capacity_note if dilution else ""]
        notes += [dilution.reuse.note if dilution and dilution.reuse else "", product.note if product else ""]
        if kit is not None:
            notes += [kit.capacity_note, kit.reuse.note if kit.reuse else "", kit.note]
        self.messages.set_lines(lines + [("muted", text) for text in notes])
        self.source_label.show_source(entry.source_name if entry else "", entry.source if entry else "")
        self.add_btn.setEnabled(self._ready())

    def _accept_product(self) -> None:
        entry = self._entry()
        if self._repo is not None and entry is not None:
            self._repo.save_global_setting("chemistry_add_product", entry.id)
            self._repo.save_global_setting("chemistry_add_volume_ml", self.volume_spin.value())
        self.accept()

    def _pick_custom(self) -> None:
        self._custom = True
        self.accept()

    def wants_custom(self) -> bool:
        return self._custom

    def batch(self) -> Optional[ChemistryBatch]:
        """The batch the picks make, mixed today. None for a custom batch."""
        entry = self._entry()
        if self._custom or entry is None or not self._ready():
            return None
        if isinstance(entry, Kit):
            return batch_from_kit(entry, self.volume_spin.value(), self._today, self._rotary)
        dilution = self._dilution()
        return batch_from_product(entry, dilution, self.volume_spin.value(), self._today) if dilution is not None else None


class ChemistryPanel(QWidget):
    """One list of batches over the inventory, the selected batch's form and its use log. Every edit saves."""

    inventory_changed = pyqtSignal()
    # A run left a batch's log, which can put its roll back in the Film Fridge.
    run_removed = pyqtSignal()
    # The Develop tab, where a run is timed and logged.
    develop_requested = pyqtSignal()

    def __init__(
        self,
        inventory: Inventory,
        library: GearLibrary,
        parent=None,
        *,
        repo=None,
        data: Optional[DevelopmentData] = None,
        today: Callable[[], date] = date.today,
    ):
        super().__init__(parent)
        self._inventory = inventory
        self._library = library
        self._repo = repo
        self._data = data if data is not None else DevelopmentStore.load()
        self._today = today
        self._updating = False
        self._rows: list[ChemistryBatch] = []
        self._uses: list[ChemistryUse] = []
        self._batch_id = ""
        self._init_ui()
        self.refresh()

    # ── build ───────────────────────────────────────────────────────────

    def _init_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(THEME.space_lg)

        root.addWidget(
            hint_label(
                tr("The chemistry you have mixed. Log each run on the Develop tab to count its use and read the time the next roll needs.")
            )
        )

        # A filter of the list, above it like the Film Fridge's search.
        self.show_retired_btn = tool_toggle(
            "mdi6.archive-outline", tr("Show Retired"), tr("Show the batches you retired, beside the batches in use"), align_left=True
        )
        self.show_retired_btn.toggled.connect(lambda _on: self._rebuild())
        root.addWidget(self.show_retired_btn)

        self.batch_list = QListWidget()
        self.batch_list.currentRowChanged.connect(self._on_row)
        root.addWidget(self.batch_list)

        self.empty_hint = hint_label(tr("No chemistry yet. Add the first batch you mix."))
        self.empty_hint.setVisible(False)
        root.addWidget(self.empty_hint)

        self.status_label = hint_label("")
        root.addWidget(self.status_label)
        self.next_label = QLabel()
        self.next_label.setStyleSheet(
            f"color: {THEME.text_primary}; font-size: {THEME.font_size_title}px; font-weight: {THEME.weight_semibold};"
        )
        root.addWidget(self.next_label)
        self.note_label = hint_label("")
        root.addWidget(self.note_label)
        self.develop_btn = labeled_action(
            "mdi6.beaker-outline",
            tr("Develop"),
            tr("Develop: open the Develop tab to time a run and log it on your chemistry"),
            primary=True,
        )
        self.develop_btn.clicked.connect(self.develop_requested)
        root.addWidget(self.develop_btn)

        self.add_btn = icon_button("mdi6.plus", tr("Add a batch from the makers' list of chemistry, or a custom one"))
        self.add_btn.clicked.connect(self._add_batch)
        self.dup_btn = icon_button("mdi6.content-copy", tr("Mix a fresh batch with the same settings and an empty use log"))
        self.dup_btn.clicked.connect(self._duplicate_batch)
        self.del_btn = icon_button("mdi6.trash-can-outline", tr("Delete this batch and its use log"))
        self.del_btn.clicked.connect(self._delete_batch)
        root.addLayout(header_row(section_subheader(tr("DETAILS")), self.add_btn, self.dup_btn, self.del_btn))

        self.details_hint = hint_label(tr("Click a batch in the list to see its details."))
        root.addWidget(self.details_hint)
        self.form = QWidget()
        form = QVBoxLayout(self.form)
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(THEME.space_md)

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText(tr("e.g. C-41 Developer, batch 3"))
        self.name_edit.textChanged.connect(self._on_edited)
        form_row(form, tr("Name"), self.name_edit, tr("The name this batch shows in every list"))

        self.kind_combo = StepCombo()
        add_choice_items(self.kind_combo, CHEMISTRY_KINDS)
        self.kind_combo.currentIndexChanged.connect(self._on_edited)
        form_row(form, tr("Kind"), self.kind_combo, tr("What this bath does. Only a developer sets the development time"))

        self.process_combo = StepCombo()
        add_choice_items(self.process_combo, CHEMISTRY_PROCESSES)
        self.process_combo.currentIndexChanged.connect(self._on_edited)
        form_row(form, tr("Process"), self.process_combo, tr("The process this batch belongs to, which groups the baths of one kit"))

        self.dilution_edit = QLineEdit()
        self.dilution_edit.setPlaceholderText(tr("e.g. 1+50, stock"))
        self.dilution_edit.textChanged.connect(self._on_edited)
        form_row(form, tr("Dilution"), self.dilution_edit, tr("Working strength, for example 1+1, 1+50 or stock"))

        self.volume_spin = QSpinBox()
        self.volume_spin.setRange(0, 100000)
        self.volume_spin.setSuffix(" mL")
        self.volume_spin.setSpecialValueText("—")
        self.volume_spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.volume_spin.valueChanged.connect(self._on_edited)
        form_row(form, tr("Volume"), self.volume_spin, tr("How much working solution you mixed"))

        self.mixed_edit = QLineEdit()
        self.mixed_edit.setPlaceholderText(tr(DATE_HINT))
        self.mixed_edit.textChanged.connect(self._on_edited)
        form_row(form, tr("Mixed on"), self.mixed_edit, tr("The date you mixed this batch, which starts its shelf life"))

        self.shelf_spin = QSpinBox()
        self.shelf_spin.setRange(0, 3650)
        self.shelf_spin.setSuffix(f" {tr('days')}")
        self.shelf_spin.setSpecialValueText("—")
        self.shelf_spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.shelf_spin.valueChanged.connect(self._on_edited)
        form_row(form, tr("Shelf life"), self.shelf_spin, tr("How long the mixed batch keeps, from its data sheet"))

        self.one_shot_btn = labeled_toggle(
            "mdi6.numeric-1-circle-outline",
            tr("One-Shot"),
            False,
            tr("One-Shot: this chemistry is used once and discarded, so it has no capacity"),
            align_left=True,
        )
        self.one_shot_btn.toggled.connect(self._on_edited)
        form.addWidget(self.one_shot_btn)

        self.capacity_spin = QDoubleSpinBox()
        self.capacity_spin.setRange(0, 9999)
        self.capacity_spin.setDecimals(1)
        self.capacity_spin.setSpecialValueText("—")
        self.capacity_spin.setSuffix(f" {tr('rolls')}")
        self.capacity_spin.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        self.capacity_spin.valueChanged.connect(self._on_edited)
        self.capacity_label = form_row(
            form, tr("Capacity"), self.capacity_spin, tr("How many rolls this batch develops before it is spent, from its data sheet")
        )
        self.capacity_hint = hint_label(tr(ROLL_UNIT_HINT))
        form.addWidget(self.capacity_hint)

        self.time_header = section_subheader(tr("DEVELOPMENT TIME"))
        form.addWidget(self.time_header)
        self.time_box = QWidget()
        time_form = QVBoxLayout(self.time_box)
        time_form.setContentsMargins(0, 0, 0, 0)
        time_form.setSpacing(THEME.space_md)

        self.base_time_edit = QLineEdit()
        self.base_time_edit.setPlaceholderText(tr(DEV_TIME_HINT))
        self.base_time_edit.textChanged.connect(self._on_edited)
        form_row(
            time_form, tr("Base time"), self.base_time_edit, tr("The time the fresh developer needs, before any time is added for use")
        )

        self.temp_edit = QLineEdit()
        self.temp_edit.setPlaceholderText(tr("e.g. 20"))
        self.temp_edit.textChanged.connect(self._on_edited)
        form_row(time_form, tr("Temperature (°C)"), self.temp_edit, tr("The temperature you develop at, in degrees Celsius"))

        self.comp_choice = SegmentedChoice(_COMP_CHOICES, tr("How the time grows as the batch develops more film"), data=COMP_MODES)
        self.comp_choice.set_choice_tooltip(0, tr("Off: every run takes the base time"))
        self.comp_choice.set_choice_tooltip(1, tr("Percent: each step adds a share of the base time"))
        self.comp_choice.set_choice_tooltip(2, tr("Seconds: each step adds a fixed number of seconds"))
        self.comp_choice.currentChanged.connect(self._on_edited)
        form_row(time_form, tr("Added time"), self.comp_choice)

        self.comp_box = QWidget()
        comp_form = QVBoxLayout(self.comp_box)
        comp_form.setContentsMargins(0, 0, 0, 0)
        comp_form.setSpacing(THEME.space_md)
        self.amount_spin = QDoubleSpinBox()
        self.amount_spin.setRange(0, 600)
        self.amount_spin.setDecimals(2)
        self.amount_spin.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        self.amount_spin.valueChanged.connect(self._on_edited)
        form_row(comp_form, tr("Add"), self.amount_spin, tr("How much time one step adds, from the data sheet of the chemistry"))
        self.every_spin = QDoubleSpinBox()
        self.every_spin.setRange(0.01, 999)
        self.every_spin.setDecimals(2)
        self.every_spin.setSuffix(f" {tr('rolls')}")
        self.every_spin.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        self.every_spin.valueChanged.connect(self._on_edited)
        form_row(
            comp_form,
            tr("For every"),
            self.every_spin,
            tr("How many rolls make one step: one for a rule per roll, four for a rule per four rolls"),
        )
        self.compound_btn = labeled_toggle(
            "mdi6.plus-box-multiple-outline",
            tr("Compound Steps"),
            False,
            tr("Compound Steps: each step adds its percent to the time the step before it gave, as Kodak XTOL asks"),
            align_left=True,
        )
        self.compound_btn.toggled.connect(self._on_edited)
        comp_form.addWidget(self.compound_btn)
        time_form.addWidget(self.comp_box)
        form.addWidget(self.time_box)

        self.notes_edit = QLineEdit()
        self.notes_edit.textChanged.connect(self._on_edited)
        form_row(form, tr("Notes"), self.notes_edit, tr("Your own notes on this batch"))

        self.retired_btn = labeled_toggle(
            "mdi6.archive-outline",
            tr("Retired"),
            False,
            tr("Retired: this batch is used up or poured out, and leaves the list of batches in use"),
            align_left=True,
        )
        self.retired_btn.toggled.connect(self._on_edited)
        form.addWidget(self.retired_btn)
        root.addWidget(self.form)

        self.use_header = section_subheader(tr("USE LOG"))
        self.use_del_btn = icon_button(
            "mdi6.trash-can-outline",
            tr("Remove this run from the use log when it was logged by mistake, and put its roll back in the Film Fridge"),
        )
        self.use_del_btn.clicked.connect(self._delete_use)
        root.addLayout(header_row(self.use_header, self.use_del_btn))
        self.use_list = QListWidget()
        self.use_list.currentRowChanged.connect(lambda row: self.use_del_btn.setEnabled(row >= 0))
        root.addWidget(self.use_list)
        self.use_empty = hint_label(tr("No development is logged on this batch."))
        root.addWidget(self.use_empty)
        root.addStretch()

    # ── shared ──────────────────────────────────────────────────────────

    def inventory(self) -> Inventory:
        return self._inventory

    def refresh(self) -> None:
        self._rebuild()

    def _save(self) -> None:
        InventoryStore.save_chemistry(self._inventory)
        self.inventory_changed.emit()

    def _batch(self) -> Optional[ChemistryBatch]:
        return self._inventory.get_chemistry(self._batch_id) if self._batch_id else None

    def _mark_invalid(self, edit: QLineEdit, invalid: bool) -> None:
        edit.setStyleSheet(f"border: 1px solid {THEME.error};" if invalid else "")

    def _row_text(self, batch: ChemistryBatch) -> str:
        used = rolls_used(batch)
        parts = [batch.label]
        if batch.capacity_rolls and not batch.one_shot:
            parts.append(tr("{used} of {capacity} rolls", used=f"{used:g}", capacity=f"{batch.capacity_rolls:g}"))
        elif used:
            parts.append(tr("{used} rolls", used=f"{used:g}"))
        return " · ".join(parts)

    def _decorate_row(self, entry: QListWidgetItem, batch: ChemistryBatch) -> None:
        status = batch_status(batch, self._today())
        icon, token = _STATUS_ICONS[status]
        entry.setText(self._row_text(batch))
        entry.setIcon(qta.icon(icon, color=getattr(THEME, token)))
        entry.setToolTip(_status_text(status))

    def _rebuild(self, select_id: Optional[str] = None) -> None:
        wanted = select_id or self._batch_id
        show_retired = self.show_retired_btn.isChecked()
        self._rows = [batch for batch in self._inventory.chemistry if show_retired or not batch.retired or batch.id == select_id]
        self.batch_list.blockSignals(True)
        self.batch_list.clear()
        for batch in self._rows:
            entry = QListWidgetItem()
            self._decorate_row(entry, batch)
            self.batch_list.addItem(entry)
        row = next((i for i, batch in enumerate(self._rows) if batch.id == wanted), 0 if self._rows else -1)
        self.batch_list.setCurrentRow(row)
        self.batch_list.blockSignals(False)
        fit_list_height(self.batch_list, _LIST_MAX_HEIGHT)
        empty = not self._rows
        self.empty_hint.setText(
            tr("Every batch is retired. Turn on Show Retired to see them.")
            if self._inventory.chemistry
            else tr("No chemistry yet. Add the first batch you mix.")
        )
        self.empty_hint.setVisible(empty)
        self.batch_list.setVisible(not empty)
        self.show_retired_btn.setVisible(any(batch.retired for batch in self._inventory.chemistry))
        self._on_row(row)

    def _on_row(self, row: int) -> None:
        batch = self._rows[row] if 0 <= row < len(self._rows) else None
        self._batch_id = batch.id if batch else ""
        self.form.setVisible(batch is not None)
        # An empty list says so above it; a hint here would point at no batch.
        self.details_hint.setVisible(batch is None and bool(self._rows))
        self.use_header.setVisible(batch is not None)
        self.dup_btn.setEnabled(batch is not None)
        self.del_btn.setEnabled(batch is not None)
        self._updating = True
        try:
            self.name_edit.setText(batch.name if batch else "")
            select_choice(self.kind_combo, batch.kind if batch else CHEMISTRY_KINDS[0])
            select_choice(self.process_combo, batch.process if batch else CHEMISTRY_PROCESSES[0])
            self.dilution_edit.setText(batch.dilution if batch else "")
            self.volume_spin.setValue((batch.volume_ml or 0) if batch else 0)
            self.mixed_edit.setText(batch.mixed_on if batch else "")
            self.shelf_spin.setValue((batch.shelf_life_days or 0) if batch else 0)
            self.one_shot_btn.setChecked(bool(batch and batch.one_shot))
            self.capacity_spin.setValue((batch.capacity_rolls or 0) if batch else 0)
            self.base_time_edit.setText(format_dev_time(batch.base_time_seconds) if batch else "")
            self.temp_edit.setText(format_temperature(batch.temperature_c) if batch else "")
            self.comp_choice.setCurrentIndex(max(0, self.comp_choice.findData(batch.comp_mode if batch else COMP_NONE)))
            self.amount_spin.setValue(batch.comp_amount if batch else 0)
            self.every_spin.setValue(batch.comp_every if batch else 1)
            self.compound_btn.setChecked(bool(batch and batch.comp_compound))
            self.notes_edit.setText(batch.notes if batch else "")
            self.retired_btn.setChecked(bool(batch and batch.retired))
            for edit in (self.mixed_edit, self.base_time_edit, self.temp_edit):
                self._mark_invalid(edit, False)
        finally:
            self._updating = False
        self._sync(batch)

    def _sync(self, batch: Optional[ChemistryBatch]) -> None:
        """Everything read from the batch rather than typed: which rows show, the status, the next time, the log."""
        developer = batch is not None and is_developer(batch)
        self.time_header.setVisible(developer)
        self.time_box.setVisible(developer)
        mode = batch.comp_mode if batch else COMP_NONE
        self.comp_box.setVisible(mode != COMP_NONE)
        self.amount_spin.setSuffix(" %" if mode == COMP_PERCENT else " s")
        self.compound_btn.setVisible(mode == COMP_PERCENT)
        reusable = batch is not None and not batch.one_shot
        for widget in (self.capacity_label, self.capacity_spin, self.capacity_hint):
            widget.setVisible(reusable)

        self.status_label.setVisible(batch is not None)
        self.next_label.setVisible(developer)
        self.note_label.setVisible(developer)
        if batch is not None:
            status = batch_status(batch, self._today())
            set_hint_kind(self.status_label, _STATUS_HINT_KINDS[status])
            self.status_label.setText(" ".join(part for part in (_status_text(status), self._age_text(batch)) if part))
            if developer:
                base = batch.base_time_seconds
                self.next_label.setText(
                    tr("Next development: {value}", value=format_dev_time(compensated_time(base, batch))) if base is not None else ""
                )
                self.next_label.setVisible(base is not None)
                self.note_label.setText(compensation_note(batch, base))
        self._rebuild_uses(batch)

    def _age_text(self, batch: ChemistryBatch) -> str:
        age = age_days(batch, self._today())
        parts = []
        if age is not None:
            parts.append(tr("Mixed {days} days ago.", days=age))
        expiry = expires_on(batch)
        if expiry is not None:
            parts.append(tr("Keeps until {date}.", date=expiry.isoformat()))
        return " ".join(parts)

    def _rebuild_uses(self, batch: Optional[ChemistryBatch]) -> None:
        self._uses = list(reversed(batch.uses)) if batch else []
        self.use_list.clear()
        for use in self._uses:
            parts = [use.date, tr("{used} rolls", used=f"{use.rolls:g}"), use.film, format_dev_time(use.time_seconds)]
            self.use_list.addItem(QListWidgetItem(" · ".join(part for part in parts if part)))
        fit_list_height(self.use_list, _LOG_MAX_HEIGHT)
        self.use_list.setVisible(bool(self._uses))
        self.use_empty.setVisible(batch is not None and not self._uses)
        self.use_del_btn.setEnabled(False)
        self.use_del_btn.setVisible(bool(self._uses))

    # ── edits ───────────────────────────────────────────────────────────

    def _parsed_or_kept(self, edit: QLineEdit, parse, current):
        text = edit.text().strip()
        if not text:
            self._mark_invalid(edit, False)
            return None
        value = parse(text)
        self._mark_invalid(edit, value is None)
        return current if value is None else value

    def _on_edited(self, *_args) -> None:
        batch = self._batch()
        if self._updating or batch is None:
            return
        was_retired = batch.retired
        batch.name = self.name_edit.text().strip()
        batch.kind = self.kind_combo.currentData()
        batch.process = self.process_combo.currentData()
        batch.dilution = self.dilution_edit.text().strip()
        batch.volume_ml = self.volume_spin.value() or None
        mixed = normalize_date(self.mixed_edit.text(), parse_date)
        self._mark_invalid(self.mixed_edit, mixed is None)
        if mixed is not None:
            batch.mixed_on = mixed
        batch.shelf_life_days = self.shelf_spin.value() or None
        batch.one_shot = self.one_shot_btn.isChecked()
        batch.capacity_rolls = self.capacity_spin.value() or None
        batch.base_time_seconds = self._parsed_or_kept(self.base_time_edit, parse_dev_time, batch.base_time_seconds)
        batch.temperature_c = self._parsed_or_kept(self.temp_edit, parse_temperature, batch.temperature_c)
        batch.comp_mode = self.comp_choice.currentData()
        batch.comp_amount = self.amount_spin.value()
        batch.comp_every = self.every_spin.value()
        batch.comp_compound = self.compound_btn.isChecked()
        batch.notes = self.notes_edit.text().strip()
        batch.retired = self.retired_btn.isChecked()
        self._save()
        if batch.retired != was_retired and not self.show_retired_btn.isChecked():
            self._rebuild()
            return
        entry = self.batch_list.item(self.batch_list.currentRow())
        if entry is not None:
            self._decorate_row(entry, batch)
        self._sync(batch)

    def _add_batch(self) -> None:
        """Add a batch from the makers' list, or a blank one when the dialog asks for a custom batch."""
        today = self._today()
        dialog = AddChemistryDialog(self, self._data, today=today, rotary=saved_rotary(self._repo), repo=self._repo)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        batch = dialog.batch() or ChemistryBatch(mixed_on=today.isoformat())
        self._inventory.chemistry.append(batch)
        self._save()
        self._rebuild(select_id=batch.id)
        self.name_edit.setFocus()

    def _duplicate_batch(self) -> None:
        source = self._batch()
        if source is None:
            return
        fresh = ChemistryBatch.from_dict({**source.to_dict(), "id": "", "uses": [], "retired": False, "mixedOn": self._today().isoformat()})
        self._inventory.chemistry.insert(self._inventory.chemistry.index(source) + 1, fresh)
        self._save()
        self._rebuild(select_id=fresh.id)
        self.name_edit.setFocus()
        self.name_edit.selectAll()

    def _delete_batch(self) -> None:
        batch = self._batch()
        if batch is None or not confirm_delete_named(self, tr("Chemistry"), batch.label):
            return
        self._inventory.chemistry.remove(batch)
        self._save()
        self._rebuild()

    def _delete_use(self) -> None:
        batch = self._batch()
        row = self.use_list.currentRow()
        if batch is None or not 0 <= row < len(self._uses):
            return
        if remove_use(batch, self._uses[row].id, self._inventory):
            InventoryStore.save(self._inventory)
            self.inventory_changed.emit()
            self.run_removed.emit()
            self._rebuild(select_id=batch.id)
