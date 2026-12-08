"""The form of one item of the user's own gear: the Gear Bag edits with it, and a picker's Add Custom… asks with it."""

from __future__ import annotations

from typing import Optional

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QDialog, QDoubleSpinBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSpinBox, QVBoxLayout, QWidget

from negpy.desktop.view.styles.templates import add_choice_items, field_row, hint_label, pin_dialog_default, wrap_tooltip
from negpy.desktop.view.styles.theme import THEME
from negpy.desktop.view.widgets.dialog_geometry import remember_dialog_geometry
from negpy.desktop.view.widgets.sliders import align_slider_columns
from negpy.desktop.view.widgets.step_combo import StepCombo
from negpy.features.metadata.capture import DEV_TIME_HINT, format_dev_time, format_temperature, parse_dev_time, parse_temperature
from negpy.features.metadata.gear_logic import CATEGORY_SINGULAR, GearItem, blank_gear_item, gear_has_name
from negpy.features.metadata.gear_models import (
    Accessory,
    Camera,
    DevelopmentProcess,
    FilmColorType,
    FilmFormat,
    FilmStock,
    GearLibrary,
    Lens,
    ScanSetup,
)
from negpy.features.metadata.models import PUSH_PULL_LABELS, PUSH_PULL_VALUES
from negpy.kernel.system.i18n import tr
from negpy.services.assets.gear import GearProfiles

_EI_MAX = 25600

CATEGORY_FIELDS: dict[str, tuple[str, ...]] = {
    "cameras": ("display_name", "make", "model", "serial", "notes"),
    "lenses": ("display_name", "make", "lens_model", "focal", "aperture", "serial", "notes"),
    "flashes": ("display_name", "make", "model", "serial", "notes"),
    "filters": ("display_name", "make", "model", "notes"),
    "accessories": ("display_name", "make", "model", "serial", "notes"),
    "film_stocks": ("display_name", "manufacturer", "stock_name", "iso", "format", "color_type", "notes"),
    "processes": ("display_name", "film", "developer", "dilution", "ei", "push_pull", "dev_time", "dev_temp", "agitation", "notes"),
    "scan_setups": ("display_name", "scanning", "notes"),
}


def _push_pull_index(value: int) -> int:
    return PUSH_PULL_VALUES.index(value) if value in PUSH_PULL_VALUES else PUSH_PULL_VALUES.index(0)


class GearItemForm(QWidget):
    """One category's fields; the other categories' rows stay hidden. `changed` follows every edit."""

    changed = pyqtSignal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._updating = False

        self.display_name_edit = QLineEdit()
        self.make_edit = QLineEdit()
        self.model_edit = QLineEdit()
        self.lens_model_edit = QLineEdit()
        self.focal_spin = QDoubleSpinBox()
        self.focal_spin.setRange(0, 2000)
        self.focal_spin.setSuffix(" mm")
        self.focal_spin.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        self.aperture_spin = QDoubleSpinBox()
        self.aperture_spin.setRange(0, 64)
        self.aperture_spin.setDecimals(1)
        self.aperture_spin.setPrefix("f/")
        self.aperture_spin.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        self.manufacturer_edit = QLineEdit()
        self.stock_name_edit = QLineEdit()
        self.iso_spin = QSpinBox()
        self.iso_spin.setRange(1, 12800)
        self.iso_spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.format_combo = StepCombo()
        add_choice_items(self.format_combo, [e.value for e in FilmFormat])
        self.color_combo = StepCombo()
        add_choice_items(self.color_combo, [e.value for e in FilmColorType])
        self.film_edit = QLineEdit()
        self.film_edit.setPlaceholderText(tr("e.g. Ilford HP5 Plus"))
        self.developer_edit = QLineEdit()
        self.developer_edit.setPlaceholderText(tr("e.g. D-76"))
        self.dilution_edit = QLineEdit()
        self.dilution_edit.setPlaceholderText(tr("e.g. 1+50, stock"))
        self.ei_spin = QSpinBox()
        self.ei_spin.setRange(0, _EI_MAX)
        self.ei_spin.setSpecialValueText("—")
        self.ei_spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.push_pull_combo = StepCombo()
        add_choice_items(self.push_pull_combo, [PUSH_PULL_LABELS[v] for v in PUSH_PULL_VALUES])
        self.dev_time_edit = QLineEdit()
        self.dev_time_edit.setPlaceholderText(tr(DEV_TIME_HINT))
        self.dev_temp_edit = QLineEdit()
        self.dev_temp_edit.setPlaceholderText(tr("e.g. 20"))
        self.agitation_edit = QLineEdit()
        self.scanning_edit = QLineEdit()
        self.scanning_edit.setPlaceholderText(tr("e.g. DSLR copy-stand scan"))
        self.serial_edit = QLineEdit()
        self.notes_edit = QLineEdit()

        self._texts = (
            self.display_name_edit,
            self.make_edit,
            self.model_edit,
            self.lens_model_edit,
            self.manufacturer_edit,
            self.stock_name_edit,
            self.film_edit,
            self.developer_edit,
            self.dilution_edit,
            self.dev_time_edit,
            self.dev_temp_edit,
            self.agitation_edit,
            self.scanning_edit,
            self.serial_edit,
            self.notes_edit,
        )
        for edit in self._texts:
            edit.textChanged.connect(self._emit_changed)
        for spin in (self.focal_spin, self.aperture_spin, self.iso_spin, self.ei_spin):
            spin.valueChanged.connect(self._emit_changed)
        for combo in (self.format_combo, self.color_combo, self.push_pull_combo):
            combo.currentIndexChanged.connect(self._emit_changed)

        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(THEME.space_md)
        self._rows: dict[str, tuple[QLabel, QWidget]] = {}
        row = self._register_row
        row("display_name", tr("Display name"), self.display_name_edit, tr("The name this item shows in every gear list"))
        row("make", tr("Make"), self.make_edit, tr("The maker of the item, written to the photo's metadata for a camera or a lens"))
        row("model", tr("Model"), self.model_edit, tr("The model of the item, written to the photo's metadata for a camera"))
        row("lens_model", tr("Lens model"), self.lens_model_edit, tr("The lens model, written to the photo's metadata"))
        row("focal", tr("Focal length"), self.focal_spin, tr("The focal length of the lens"))
        row("aperture", tr("Max aperture"), self.aperture_spin, tr("The widest aperture of the lens"))
        row("manufacturer", tr("Manufacturer"), self.manufacturer_edit, tr("The company that makes the film"))
        row("stock_name", tr("Stock name"), self.stock_name_edit, tr("The name of the film, for example Portra 400"))
        row("iso", tr("ISO"), self.iso_spin, tr("The box speed of the film"))
        row("format", tr("Film format"), self.format_combo, tr("The film size this stock comes in"))
        row("color_type", tr("Color type"), self.color_combo, tr("Color or black and white, negative or slide"))
        row("film", tr("Film"), self.film_edit, tr("The film this process is for"))
        row("developer", tr("Developer"), self.developer_edit, tr("The developer this process uses"))
        row("dilution", tr("Dilution"), self.dilution_edit, tr("Working strength, for example 1+1, 1+50 or stock"))
        row("ei", tr("EI"), self.ei_spin, tr("The exposure index the film was rated at, which can differ from its box speed"))
        row("push_pull", tr("Push / Pull"), self.push_pull_combo, tr("How many stops this process pushes or pulls the film"))
        row("dev_time", tr("Time"), self.dev_time_edit, tr("Development time, as mm:ss or plain minutes"))
        row("dev_temp", tr("Temperature (°C)"), self.dev_temp_edit, tr("Developer temperature in degrees Celsius"))
        row("agitation", tr("Agitation"), self.agitation_edit, tr("How the tank is turned or shaken while the film develops"))
        row("scanning", tr("Scanning"), self.scanning_edit, tr("How the film is digitized, for example a DSLR on a copy stand"))
        row("serial", tr("Serial"), self.serial_edit, tr("The serial number of your copy, which tells two of the same model apart"))
        row("notes", tr("Notes"), self.notes_edit, tr("Your own notes on this item"))

    def _register_row(self, key: str, label_text: str, widget: QWidget, tooltip: str) -> None:
        widget.setToolTip(wrap_tooltip(tooltip))
        row = field_row(label_text, widget)
        self._layout.addLayout(row)
        self._rows[key] = (row.itemAt(0).widget(), widget)

    def _emit_changed(self, *_args) -> None:
        if not self._updating:
            self.changed.emit()

    def set_category(self, category: str) -> None:
        visible = CATEGORY_FIELDS[category]
        for key, (label, widget) in self._rows.items():
            label.setVisible(key in visible)
            widget.setVisible(key in visible)

    def populate(self, item: GearItem) -> None:
        self._updating = True
        try:
            self.clear()
            self.display_name_edit.setText(item.display_name)
            self.notes_edit.setText(item.notes)
            if isinstance(item, (Camera, Accessory)):
                self.make_edit.setText(item.make)
                self.model_edit.setText(item.model)
                self.serial_edit.setText(item.serial_number)
            elif isinstance(item, Lens):
                self.make_edit.setText(item.make)
                self.lens_model_edit.setText(item.lens_model)
                self.focal_spin.setValue(item.focal_length_mm or 0)
                self.aperture_spin.setValue(item.max_aperture or 0)
                self.serial_edit.setText(item.serial_number)
            elif isinstance(item, DevelopmentProcess):
                self.film_edit.setText(item.film)
                self.developer_edit.setText(item.developer)
                self.dilution_edit.setText(item.dilution)
                self.ei_spin.setValue(item.ei or 0)
                self.push_pull_combo.setCurrentIndex(_push_pull_index(item.push_pull))
                self.dev_time_edit.setText(format_dev_time(item.time_seconds))
                self.dev_temp_edit.setText(format_temperature(item.temperature_c))
                self.agitation_edit.setText(item.agitation)
            elif isinstance(item, ScanSetup):
                self.scanning_edit.setText(item.scanning)
            elif isinstance(item, FilmStock):
                self.manufacturer_edit.setText(item.manufacturer)
                self.stock_name_edit.setText(item.stock_name)
                self.iso_spin.setValue(item.iso)
                self.format_combo.setCurrentIndex(max(0, self.format_combo.findData(item.format.value)))
                self.color_combo.setCurrentIndex(max(0, self.color_combo.findData(item.color_type.value)))
        finally:
            self._updating = False

    def clear(self) -> None:
        updating, self._updating = self._updating, True
        try:
            for edit in self._texts:
                edit.clear()
                self._mark_invalid(edit, False)
            self.focal_spin.setValue(0)
            self.aperture_spin.setValue(0)
            self.iso_spin.setValue(100)
            self.ei_spin.setValue(0)
            self.push_pull_combo.setCurrentIndex(_push_pull_index(0))
        finally:
            self._updating = updating

    def write_into(self, item: GearItem) -> None:
        """Every field of the item's category, read from the form. A half-typed time or temperature keeps the stored one."""
        item.display_name = self.display_name_edit.text().strip()
        item.notes = self.notes_edit.text().strip()
        if isinstance(item, (Camera, Accessory)):
            item.make = self.make_edit.text().strip()
            item.model = self.model_edit.text().strip()
            item.serial_number = self.serial_edit.text().strip()
        elif isinstance(item, Lens):
            item.make = self.make_edit.text().strip()
            item.lens_model = self.lens_model_edit.text().strip()
            item.focal_length_mm = self.focal_spin.value() or None
            item.max_aperture = self.aperture_spin.value() or None
            item.serial_number = self.serial_edit.text().strip()
        elif isinstance(item, DevelopmentProcess):
            item.film = self.film_edit.text().strip()
            item.developer = self.developer_edit.text().strip()
            item.dilution = self.dilution_edit.text().strip()
            item.ei = self.ei_spin.value() or None
            item.push_pull = PUSH_PULL_VALUES[self.push_pull_combo.currentIndex()]
            item.time_seconds = self._parsed_or_kept(self.dev_time_edit, parse_dev_time, item.time_seconds)
            item.temperature_c = self._parsed_or_kept(self.dev_temp_edit, parse_temperature, item.temperature_c)
            item.agitation = self.agitation_edit.text().strip()
        elif isinstance(item, ScanSetup):
            item.scanning = self.scanning_edit.text().strip()
        elif isinstance(item, FilmStock):
            item.manufacturer = self.manufacturer_edit.text().strip()
            item.stock_name = self.stock_name_edit.text().strip()
            item.iso = self.iso_spin.value()
            item.format = FilmFormat(self.format_combo.currentData())
            item.color_type = FilmColorType(self.color_combo.currentData())

    def _parsed_or_kept(self, edit: QLineEdit, parse, current):
        """Every keystroke saves, so a half-typed "9:" must not erase the stored value.
        Blank is an explicit clear; unreadable text keeps what is stored and marks the field."""
        text = edit.text().strip()
        if not text:
            self._mark_invalid(edit, False)
            return None
        value = parse(text)
        self._mark_invalid(edit, value is None)
        return current if value is None else value

    def _mark_invalid(self, edit: QLineEdit, invalid: bool) -> None:
        edit.setStyleSheet(f"border: 1px solid {THEME.error};" if invalid else "")


class CustomGearDialog(QDialog):
    """A new item of the user's own for one gear category, in the Gear Bag's form. Add keeps it."""

    def __init__(self, parent, category: str, *, repo=None) -> None:
        super().__init__(parent)
        singular = tr(CATEGORY_SINGULAR[category])
        self.setWindowTitle(tr("Add Custom {singular}", singular=singular))
        self.setMinimumWidth(420)
        self._item = blank_gear_item(category)
        self._item.display_name = ""

        root = QVBoxLayout(self)
        root.setContentsMargins(THEME.space_2xl, THEME.space_2xl, THEME.space_2xl, THEME.space_2xl)
        root.setSpacing(THEME.space_xl)
        root.addWidget(hint_label(tr("For gear the built-in list does not have. It joins your Gear Bag and every gear list.")))
        self.form = GearItemForm()
        self.form.set_category(category)
        self.form.populate(self._item)
        self.form.changed.connect(self._sync_add)
        # No card around the form here to give its labels one column.
        align_slider_columns(self.form)
        root.addWidget(self.form)
        root.addStretch()

        footer = QHBoxLayout()
        footer.addStretch()
        cancel_btn = QPushButton(tr("Cancel"))
        cancel_btn.clicked.connect(self.reject)
        self.add_btn = QPushButton(tr("Add"))
        self.add_btn.setToolTip(wrap_tooltip(tr("Add this {value} to your Gear Bag and pick it", value=singular.lower())))
        self.add_btn.clicked.connect(self.accept)
        footer.addWidget(cancel_btn)
        footer.addWidget(self.add_btn)
        root.addLayout(footer)
        pin_dialog_default(self.add_btn, cancel_btn)
        self._sync_add()
        remember_dialog_geometry(self, repo, "gear_custom")

    def _sync_add(self) -> None:
        self.form.write_into(self._item)
        self.add_btn.setEnabled(gear_has_name(self._item))

    def item(self) -> GearItem:
        self.form.write_into(self._item)
        return self._item


def add_custom_gear(parent, category: str, library: GearLibrary, *, repo=None) -> Optional[GearItem]:
    """A gear picker's Add Custom… row: the custom-item form in a dialog. The new item is saved to the user's
    gear and added to `library`; None when cancelled. The caller picks the item."""
    dlg = CustomGearDialog(parent, category, repo=repo)
    if dlg.exec() != QDialog.DialogCode.Accepted:
        return None
    item = dlg.item()
    GearProfiles.add_item(category, item, library)
    return item
