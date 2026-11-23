"""Log one development run: pick the developer and the film, read the time, and count the rolls on every bath."""

from __future__ import annotations

from typing import Optional

from PyQt6.QtWidgets import QDialog, QDoubleSpinBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea, QVBoxLayout, QWidget

from negpy.desktop.view.styles.templates import (
    field_label,
    hint_label,
    pin_dialog_default,
    section_subheader,
    set_hint_kind,
    tool_toggle,
    wrap_tooltip,
)
from negpy.desktop.view.styles.theme import THEME
from negpy.desktop.view.widgets.dialog_geometry import remember_dialog_geometry
from negpy.desktop.view.widgets.searchable_gear_combo import SearchableGearCombo
from negpy.desktop.view.widgets.step_combo import StepCombo
from negpy.features.metadata.capture import DEV_TIME_HINT, format_dev_time, parse_dev_time
from negpy.features.metadata.gear_models import GearLibrary
from negpy.kernel.system.i18n import tr
from negpy.services.inventory.logic import ROLL_UNIT_HINT, DevelopmentPlan, compensated_time, compensation_steps, is_developer, rolls_used
from negpy.services.inventory.metadata import film_summary
from negpy.services.inventory.models import COMP_PERCENT, FILM_DEVELOPED, ChemistryBatch, Inventory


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
    amount = f"{batch.comp_amount * steps:g}"
    if batch.comp_mode == COMP_PERCENT:
        return tr(
            "Base time {base}, plus {amount}% for the {used} rolls through this batch.",
            base=format_dev_time(base_seconds),
            amount=amount,
            used=used,
        )
    return tr(
        "Base time {base}, plus {amount} s for the {used} rolls through this batch.",
        base=format_dev_time(base_seconds),
        amount=amount,
        used=used,
    )


class LogDevelopmentDialog(QDialog):
    """Edits nothing: `plan()` is what the caller hands to logic.log_development on accept."""

    def __init__(self, parent, inventory: Inventory, library: GearLibrary, *, developer_id: str = "", film_record_id: str = "", repo=None):
        super().__init__(parent)
        self._inventory = inventory
        self._library = library
        self._process_id = ""
        self._dilution = ""
        self._temperature_c: Optional[float] = None
        self._push_pull: Optional[int] = None
        self._time_edited = False
        self._bath_toggles: dict[str, QPushButton] = {}
        self.setWindowTitle(tr("Log Development"))
        self.resize(440, 620)

        root = QVBoxLayout(self)
        root.setContentsMargins(THEME.space_2xl, THEME.space_2xl, THEME.space_2xl, THEME.space_2xl)
        root.setSpacing(THEME.space_xl)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        body = QWidget()
        col = QVBoxLayout(body)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(THEME.space_md)

        col.addWidget(field_label(tr("Developer")))
        self.developer_combo = StepCombo()
        self.developer_combo.setToolTip(wrap_tooltip(tr("The developer batch this run goes through")))
        for batch in self._developers():
            self.developer_combo.addItem(batch.label, batch.id)
        self.developer_combo.setCurrentIndex(max(0, self.developer_combo.findData(developer_id)))
        self.developer_combo.currentIndexChanged.connect(self._on_developer_changed)
        col.addWidget(self.developer_combo)

        col.addWidget(field_label(tr("Film")))
        self.film_combo = StepCombo()
        self.film_combo.setToolTip(wrap_tooltip(tr("The roll you develop, from the rolls out of the Film Fridge")))
        self.film_combo.addItem(tr("Another film"), "")
        for record in inventory.films:
            if record.status != FILM_DEVELOPED:
                self.film_combo.addItem(film_summary(record), record.id)
        self.film_combo.setCurrentIndex(max(0, self.film_combo.findData(film_record_id)))
        self.film_combo.currentIndexChanged.connect(self._on_film_changed)
        col.addWidget(self.film_combo)

        self.film_edit = QLineEdit()
        self.film_edit.setPlaceholderText(tr("e.g. Tri-X 400"))
        self.film_edit.setToolTip(wrap_tooltip(tr("The name of a film that is not in the Film Fridge, for the use log")))
        col.addWidget(self.film_edit)

        col.addWidget(field_label(tr("Rolls")))
        self.rolls_spin = QDoubleSpinBox()
        self.rolls_spin.setRange(0.25, 99.0)
        self.rolls_spin.setDecimals(2)
        self.rolls_spin.setSingleStep(0.25)
        self.rolls_spin.setValue(1.0)
        self.rolls_spin.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        self.rolls_spin.setToolTip(wrap_tooltip(tr("How much film this run develops, counted in standard rolls")))
        col.addWidget(self.rolls_spin)
        col.addWidget(hint_label(tr(ROLL_UNIT_HINT)))

        col.addWidget(field_label(tr("Saved process")))
        self.process_combo = SearchableGearCombo(placeholder=tr("Search processes…"))
        self.process_combo.setToolTip(wrap_tooltip(tr("A saved development recipe from your Gear Bag that fills the base time")))
        self.process_combo.set_gear_items(library.processes, "", lambda p: p.resolved_display_name)
        self.process_combo.selection_changed.connect(self._on_process_picked)
        col.addWidget(self.process_combo)

        col.addWidget(field_label(tr("Base time")))
        self.time_edit = QLineEdit()
        self.time_edit.setPlaceholderText(tr(DEV_TIME_HINT))
        self.time_edit.setToolTip(wrap_tooltip(tr("The time fresh developer needs for this film, before any time is added for use")))
        self.time_edit.textEdited.connect(self._on_time_edited)
        col.addWidget(self.time_edit)

        self.result_label = QLabel()
        self.result_label.setStyleSheet(f"color: {THEME.text_primary}; font-size: {THEME.font_size_title}px; font-weight: bold;")
        col.addSpacing(THEME.space_md)
        col.addWidget(self.result_label)
        self.note_label = hint_label("")
        col.addWidget(self.note_label)

        self.baths_header = section_subheader(tr("ALSO USED"))
        col.addSpacing(THEME.space_md)
        col.addWidget(self.baths_header)
        self.baths_box = QWidget()
        self.baths_layout = QVBoxLayout(self.baths_box)
        self.baths_layout.setContentsMargins(0, 0, 0, 0)
        self.baths_layout.setSpacing(THEME.space_sm)
        col.addWidget(self.baths_box)
        col.addStretch()
        scroll.setWidget(body)
        root.addWidget(scroll, 1)

        footer = QHBoxLayout()
        footer.addStretch()
        cancel_btn = QPushButton(tr("Cancel"))
        cancel_btn.clicked.connect(self.reject)
        self.log_btn = QPushButton(tr("Save"))
        self.log_btn.clicked.connect(self.accept)
        footer.addWidget(cancel_btn)
        footer.addWidget(self.log_btn)
        root.addLayout(footer)
        pin_dialog_default(self.log_btn, cancel_btn)

        self._on_film_changed()
        self._on_developer_changed()
        remember_dialog_geometry(self, repo, "log_development")

    def _developers(self) -> list[ChemistryBatch]:
        return [batch for batch in self._inventory.chemistry if is_developer(batch) and not batch.retired]

    def _developer(self) -> Optional[ChemistryBatch]:
        return self._inventory.get_chemistry(self.developer_combo.currentData() or "")

    def _base_seconds(self) -> Optional[int]:
        return parse_dev_time(self.time_edit.text())

    def _on_developer_changed(self, *_args) -> None:
        batch = self._developer()
        if batch is not None and not self._time_edited:
            self.time_edit.setText(format_dev_time(batch.base_time_seconds))
        self._rebuild_baths(batch)
        self._update_result()

    def _on_film_changed(self, *_args) -> None:
        self.film_edit.setVisible(not self.film_combo.currentData())

    def _on_process_picked(self, _item_id: str) -> None:
        process = self._library.get_process(self.process_combo.selected_id())
        self._process_id = process.id if process else ""
        self._dilution = process.dilution if process else ""
        self._temperature_c = process.temperature_c if process else None
        # A recipe at Normal says nothing about the roll: the push the roll was shot at stays.
        self._push_pull = process.push_pull if process is not None and process.push_pull else None
        if process is not None and process.time_seconds is not None:
            self.time_edit.setText(format_dev_time(process.time_seconds))
            self._time_edited = True
        self._update_result()

    def _on_time_edited(self, _text: str) -> None:
        self._time_edited = True
        self._update_result()

    def _rebuild_baths(self, developer: Optional[ChemistryBatch]) -> None:
        while self.baths_layout.count():
            widget = self.baths_layout.takeAt(0).widget()
            if widget is not None:
                widget.deleteLater()
        self._bath_toggles = {}
        baths = [
            batch
            for batch in self._inventory.chemistry
            if developer is not None and not is_developer(batch) and not batch.retired and batch.process == developer.process
        ]
        for batch in baths:
            toggle = tool_toggle("", batch.label, tr("Count this run on {value} as well", value=batch.label), align_left=True)
            toggle.setChecked(True)
            self.baths_layout.addWidget(toggle)
            self._bath_toggles[batch.id] = toggle
        self.baths_header.setVisible(bool(baths))
        self.baths_box.setVisible(bool(baths))

    def _update_result(self) -> None:
        batch = self._developer()
        base = self._base_seconds()
        self.log_btn.setEnabled(batch is not None)
        if batch is None:
            self.result_label.setText("")
            self.note_label.setText(tr("Add a developer on the Chemistry tab first."))
            set_hint_kind(self.note_label, "warning")
            return
        set_hint_kind(self.note_label, "muted")
        self.note_label.setText(compensation_note(batch, base))
        self.result_label.setText("" if base is None else tr("Develop for {value}", value=format_dev_time(compensated_time(base, batch))))

    def plan(self) -> DevelopmentPlan:
        record = self._inventory.get_film(self.film_combo.currentData() or "")
        return DevelopmentPlan(
            developer_id=self.developer_combo.currentData() or "",
            bath_ids=tuple(batch_id for batch_id, toggle in self._bath_toggles.items() if toggle.isChecked()),
            rolls=self.rolls_spin.value(),
            base_seconds=self._base_seconds(),
            batch_time=False,
            film=record.label if record else self.film_edit.text().strip(),
            film_record_id=record.id if record else "",
            process_id=self._process_id,
            dilution=self._dilution,
            temperature_c=self._temperature_c,
            push_pull=self._push_pull,
        )
