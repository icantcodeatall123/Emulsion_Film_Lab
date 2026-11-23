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
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from negpy.desktop.view.confirm import confirm_delete_named
from negpy.desktop.view.styles.templates import (
    add_choice_items,
    hint_label,
    icon_button,
    labeled_action,
    labeled_toggle,
    section_subheader,
    select_choice,
    set_hint_kind,
    tool_toggle,
)
from negpy.desktop.view.styles.theme import THEME
from negpy.desktop.view.widgets.develop_dialog import LogDevelopmentDialog, compensation_note
from negpy.desktop.view.widgets.inventory_common import fit_list_height, form_row
from negpy.desktop.view.widgets.segmented_choice import SegmentedChoice
from negpy.desktop.view.widgets.step_combo import StepCombo
from negpy.features.metadata.capture import DEV_TIME_HINT, format_dev_time, format_temperature, parse_dev_time, parse_temperature
from negpy.features.metadata.gear_models import GearLibrary
from negpy.kernel.system.i18n import mark, tr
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
    expires_on,
    is_developer,
    log_development,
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


class ChemistryPanel(QWidget):
    """One list of batches over the inventory, the selected batch's form and its use log. Every edit saves."""

    inventory_changed = pyqtSignal()
    development_logged = pyqtSignal()

    def __init__(
        self,
        inventory: Inventory,
        library: GearLibrary,
        parent=None,
        *,
        repo=None,
        today: Callable[[], date] = date.today,
    ):
        super().__init__(parent)
        self._inventory = inventory
        self._library = library
        self._repo = repo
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
                tr("The chemistry you have mixed. Log each development here to count its use and read the time the next roll needs.")
            )
        )

        self.batch_list = QListWidget()
        self.batch_list.currentRowChanged.connect(self._on_row)
        root.addWidget(self.batch_list)

        self.empty_hint = hint_label(tr("No chemistry yet. Add the first batch you mix."))
        self.empty_hint.setVisible(False)
        root.addWidget(self.empty_hint)

        row = QHBoxLayout()
        row.setSpacing(THEME.space_sm)
        self.add_btn = icon_button("fa5s.plus", tr("Add a batch of chemistry"))
        self.add_btn.clicked.connect(self._add_batch)
        self.dup_btn = icon_button("fa5s.copy", tr("Mix a fresh batch with the same settings and an empty use log"))
        self.dup_btn.clicked.connect(self._duplicate_batch)
        self.del_btn = icon_button("fa5s.trash-alt", tr("Delete this batch and its use log"))
        self.del_btn.clicked.connect(self._delete_batch)
        for btn in (self.add_btn, self.dup_btn, self.del_btn):
            row.addWidget(btn)
        row.addStretch()
        self.show_retired_btn = tool_toggle(
            "mdi6.archive-outline", tr("Retired"), tr("Show the batches you retired, beside the batches in use")
        )
        self.show_retired_btn.toggled.connect(lambda _on: self._rebuild())
        row.addWidget(self.show_retired_btn)
        root.addLayout(row)

        self.status_label = hint_label("")
        root.addWidget(self.status_label)
        self.next_label = QLabel()
        self.next_label.setStyleSheet(f"color: {THEME.text_primary}; font-size: {THEME.font_size_title}px; font-weight: bold;")
        root.addWidget(self.next_label)
        self.note_label = hint_label("")
        root.addWidget(self.note_label)
        self.develop_btn = labeled_action(
            "mdi6.timer-outline",
            tr("Log Development…"),
            tr("Log Development: count a run on this batch and on the other baths, and read the time it needs"),
            primary=True,
        )
        self.develop_btn.clicked.connect(lambda: self.open_development())
        root.addWidget(self.develop_btn)

        root.addWidget(section_subheader(tr("DETAILS")))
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
        self.amount_spin.setDecimals(1)
        self.amount_spin.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        self.amount_spin.valueChanged.connect(self._on_edited)
        form_row(comp_form, tr("Add"), self.amount_spin, tr("How much time one step adds, from the data sheet of the chemistry"))
        self.every_spin = QDoubleSpinBox()
        self.every_spin.setRange(0.25, 999)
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
        )
        self.retired_btn.toggled.connect(self._on_edited)
        form.addWidget(self.retired_btn)
        root.addWidget(self.form)

        root.addWidget(section_subheader(tr("USE LOG")))
        self.use_list = QListWidget()
        self.use_list.currentRowChanged.connect(lambda row: self.use_del_btn.setEnabled(row >= 0))
        root.addWidget(self.use_list)
        self.use_empty = hint_label(tr("No development is logged on this batch."))
        root.addWidget(self.use_empty)
        use_row = QHBoxLayout()
        self.use_del_btn = icon_button("fa5s.trash-alt", tr("Remove this entry from the use log, when it was logged by mistake"))
        self.use_del_btn.clicked.connect(self._delete_use)
        use_row.addWidget(self.use_del_btn)
        use_row.addStretch()
        root.addLayout(use_row)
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
        self.empty_hint.setVisible(empty)
        self.batch_list.setVisible(not empty)
        self._on_row(row)

    def _on_row(self, row: int) -> None:
        batch = self._rows[row] if 0 <= row < len(self._rows) else None
        self._batch_id = batch.id if batch else ""
        self.form.setEnabled(batch is not None)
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
        reusable = batch is not None and not batch.one_shot
        for widget in (self.capacity_label, self.capacity_spin, self.capacity_hint):
            widget.setVisible(reusable)

        self.status_label.setVisible(batch is not None)
        self.next_label.setVisible(developer)
        self.note_label.setVisible(developer)
        self.develop_btn.setEnabled(any(is_developer(b) and not b.retired for b in self._inventory.chemistry))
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
        batch = ChemistryBatch(mixed_on=self._today().isoformat())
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
            self.development_logged.emit()
            self._rebuild(select_id=batch.id)

    # ── development ─────────────────────────────────────────────────────

    def open_development(self, film_record_id: str = "") -> bool:
        """Open the Log Development dialog, on the selected developer when it is one. True when a run was logged."""
        batch = self._batch()
        developer_id = batch.id if batch is not None and is_developer(batch) and not batch.retired else ""
        dialog = LogDevelopmentDialog(
            self, self._inventory, self._library, developer_id=developer_id, film_record_id=film_record_id, repo=self._repo
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return False
        plan = dialog.plan()
        if not log_development(self._inventory, plan, self._today()):
            return False
        InventoryStore.save(self._inventory)
        self.inventory_changed.emit()
        self.development_logged.emit()
        self._rebuild(select_id=plan.developer_id)
        return True
