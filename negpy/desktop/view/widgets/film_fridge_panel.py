"""The Film Fridge: unexposed film in stock, and the rolls taken out of it until they are developed."""

from __future__ import annotations

from datetime import date
from typing import Callable, Optional

import qtawesome as qta
from PyQt6.QtCore import QTimer, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QSpinBox, QVBoxLayout, QWidget

from negpy.desktop.view.confirm import confirm_delete_named
from negpy.desktop.view.styles.templates import (
    add_choice_items,
    hint_label,
    icon_button,
    labeled_action,
    section_subheader,
    select_choice,
    tool_toggle,
    wrap_tooltip,
)
from negpy.desktop.view.styles.theme import THEME
from negpy.desktop.view.widgets.gear_catalog_dialog import resolve_other_gear_pick
from negpy.desktop.view.widgets.inventory_common import fit_list_height, form_row
from negpy.desktop.view.widgets.searchable_gear_combo import SearchableGearCombo
from negpy.desktop.view.widgets.segmented_choice import SegmentedChoice
from negpy.desktop.view.widgets.step_combo import StepCombo
from negpy.features.metadata.gear_logic import OTHER_ID, own_gear_entries
from negpy.features.metadata.gear_models import GearLibrary
from negpy.features.metadata.models import FORMAT_OPTIONS, PUSH_PULL_LABELS, PUSH_PULL_VALUES, format_label, format_value
from negpy.kernel.system.i18n import tr
from negpy.services.assets.gear import GearProfiles
from negpy.services.inventory.logic import (
    DATE_HINT,
    EXPIRY_HINT,
    expires_soon,
    is_expired,
    load_film,
    normalize_date,
    parse_date,
    parse_expiry,
    return_film,
)
from negpy.services.inventory.metadata import film_summary
from negpy.services.inventory.models import (
    FILM_DEVELOPED,
    FILM_LOADED,
    FILM_STATUSES,
    STORAGE_FRIDGE,
    STORAGE_OPTIONS,
    FilmRecord,
    FridgeItem,
    Inventory,
)
from negpy.services.inventory.store import InventoryStore

_LIST_MAX_HEIGHT = 180
_NO_CAMERA = tr("No camera")

_STORAGE_CHOICES = (
    ("mdi6.fridge-outline", tr("Fridge")),
    ("mdi6.snowflake", tr("Freezer")),
    ("mdi6.archive-outline", tr("Shelf")),
)
_STATUS_CHOICES = (
    ("mdi6.camera-outline", tr("Loaded")),
    ("mdi6.film", tr("Exposed")),
    ("mdi6.flask-outline", tr("Developed")),
)


def _push_pull_index(value: int) -> int:
    return PUSH_PULL_VALUES.index(value) if value in PUSH_PULL_VALUES else PUSH_PULL_VALUES.index(0)


class FilmFridgePanel(QWidget):
    """Two lists over one inventory: the stock, and the rolls out of it. Every edit saves."""

    inventory_changed = pyqtSignal()
    gear_library_saved = pyqtSignal()
    # (category, item id): the Gear Bag form for an item this panel just added blank.
    gear_edit_requested = pyqtSignal(str, str)
    develop_requested = pyqtSignal(str)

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
        self._stock_rows: list[FridgeItem] = []
        self._film_rows: list[FilmRecord] = []
        self._stock_id = ""
        self._film_id = ""
        self._init_ui()
        self.refresh()

    # ── build ───────────────────────────────────────────────────────────

    def _init_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(THEME.space_lg)

        root.addWidget(hint_label(tr("Unexposed film you have in stock. Load a roll to move it out of the fridge and into a camera.")))

        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Search film…"))
        self.search.setToolTip(wrap_tooltip(tr("Filter the stock below by film name, format or note")))
        self.search.textChanged.connect(lambda _t: self._rebuild_stock())
        root.addWidget(self.search)

        self.stock_list = QListWidget()
        self.stock_list.currentRowChanged.connect(self._on_stock_row)
        root.addWidget(self.stock_list)

        self.stock_empty = hint_label(tr("The fridge is empty. Add the film you have in stock."))
        self.stock_empty.setVisible(False)
        root.addWidget(self.stock_empty)

        row = QHBoxLayout()
        row.setSpacing(THEME.space_sm)
        self.add_btn = icon_button("fa5s.plus", tr("Add film to the fridge"))
        self.add_btn.clicked.connect(self._add_stock)
        self.dup_btn = icon_button("fa5s.copy", tr("Duplicate this line, for the same film in another format or batch"))
        self.dup_btn.clicked.connect(self._duplicate_stock)
        self.del_btn = icon_button("fa5s.trash-alt", tr("Remove this film from the fridge"))
        self.del_btn.clicked.connect(self._delete_stock)
        for btn in (self.add_btn, self.dup_btn, self.del_btn):
            row.addWidget(btn)
        row.addStretch()
        self.load_btn = labeled_action(
            "mdi6.camera-plus-outline", tr("Load Film"), tr("Load Film: take one roll of this film out of the fridge and start its record")
        )
        self.load_btn.clicked.connect(self._load_roll)
        row.addWidget(self.load_btn)
        root.addLayout(row)

        root.addWidget(section_subheader(tr("DETAILS")))
        self.stock_form = QWidget()
        form = QVBoxLayout(self.stock_form)
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(THEME.space_md)

        self.film_combo = SearchableGearCombo(placeholder=tr("Search film stocks…"))
        self.film_combo.selection_changed.connect(self._on_film_stock_picked)
        form_row(form, tr("Film stock"), self.film_combo, tr("The film on this line, from the film stocks in your Gear Bag"))

        self.format_combo = StepCombo()
        add_choice_items(self.format_combo, FORMAT_OPTIONS)
        self.format_combo.currentIndexChanged.connect(self._on_stock_edited)
        form_row(form, tr("Film format"), self.format_combo, tr("The film size of the rolls or sheets on this line"))

        self.quantity_spin = QSpinBox()
        self.quantity_spin.setRange(0, 9999)
        self.quantity_spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.quantity_spin.valueChanged.connect(self._on_stock_edited)
        form_row(form, tr("In stock"), self.quantity_spin, tr("How many rolls or sheets of this film you have left"))

        self.expires_edit = QLineEdit()
        self.expires_edit.setPlaceholderText(tr(EXPIRY_HINT))
        self.expires_edit.textChanged.connect(self._on_stock_edited)
        form_row(form, tr("Expires"), self.expires_edit, tr("The expiry date on the box, which flags this film when it is close or past"))

        self.storage_choice = SegmentedChoice(_STORAGE_CHOICES, tr("Where this film is kept"), data=STORAGE_OPTIONS)
        self.storage_choice.currentChanged.connect(self._on_stock_edited)
        form_row(form, tr("Stored in"), self.storage_choice)

        self.stock_notes = QLineEdit()
        self.stock_notes.textChanged.connect(self._on_stock_edited)
        form_row(form, tr("Notes"), self.stock_notes, tr("Your own notes on this film, such as where you bought it"))
        root.addWidget(self.stock_form)

        # Rolls taken out of the fridge.
        root.addWidget(section_subheader(tr("OUT OF THE FRIDGE")))
        self.film_list = QListWidget()
        self.film_list.currentRowChanged.connect(self._on_film_row)
        root.addWidget(self.film_list)

        self.film_empty = hint_label(tr("No rolls are out of the fridge."))
        self.film_empty.setVisible(False)
        root.addWidget(self.film_empty)

        film_row = QHBoxLayout()
        film_row.setSpacing(THEME.space_sm)
        self.return_btn = icon_button("mdi6.undo-variant", tr("Put this roll back in the fridge, unused"))
        self.return_btn.clicked.connect(self._return_film)
        self.film_del_btn = icon_button("fa5s.trash-alt", tr("Delete the record of this roll"))
        self.film_del_btn.clicked.connect(self._delete_film)
        film_row.addWidget(self.return_btn)
        film_row.addWidget(self.film_del_btn)
        film_row.addStretch()
        self.show_developed_btn = tool_toggle(
            "mdi6.history", tr("Developed"), tr("Show the rolls that are developed, beside the rolls in use")
        )
        self.show_developed_btn.toggled.connect(lambda _on: self._rebuild_films())
        film_row.addWidget(self.show_developed_btn)
        self.develop_btn = labeled_action(
            "mdi6.flask-outline", tr("Develop…"), tr("Develop: log this roll through your chemistry and read the time it needs")
        )
        self.develop_btn.clicked.connect(self._request_develop)
        film_row.addWidget(self.develop_btn)
        root.addLayout(film_row)

        self.film_form = QWidget()
        film_form = QVBoxLayout(self.film_form)
        film_form.setContentsMargins(0, 0, 0, 0)
        film_form.setSpacing(THEME.space_md)

        self.status_choice = SegmentedChoice(
            _STATUS_CHOICES, tr("Where this roll is: in the camera, shot, or developed"), data=FILM_STATUSES
        )
        self.status_choice.currentChanged.connect(self._on_film_edited)
        form_row(film_form, tr("Status"), self.status_choice)

        self.camera_combo = SearchableGearCombo(none_label=_NO_CAMERA, placeholder=tr("Search cameras…"))
        self.camera_combo.selection_changed.connect(self._on_camera_picked)
        form_row(film_form, tr("Camera"), self.camera_combo, tr("The camera from your Gear Bag that this roll is loaded in"))

        self.loaded_edit = QLineEdit()
        self.loaded_edit.setPlaceholderText(tr(DATE_HINT))
        self.loaded_edit.textChanged.connect(self._on_film_edited)
        form_row(film_form, tr("Loaded on"), self.loaded_edit, tr("The date this roll went into the camera"))

        self.push_pull_combo = StepCombo()
        add_choice_items(self.push_pull_combo, [PUSH_PULL_LABELS[v] for v in PUSH_PULL_VALUES])
        self.push_pull_combo.currentIndexChanged.connect(self._on_film_edited)
        form_row(film_form, tr("Push / Pull"), self.push_pull_combo, tr("How many stops you rate this roll above or below its box speed"))

        self.film_notes = QLineEdit()
        self.film_notes.textChanged.connect(self._on_film_edited)
        form_row(film_form, tr("Notes"), self.film_notes, tr("Your own notes on this roll, such as what is on it"))

        self.film_process = hint_label("")
        film_form.addWidget(self.film_process)
        root.addWidget(self.film_form)
        root.addStretch()

    # ── shared ──────────────────────────────────────────────────────────

    def inventory(self) -> Inventory:
        return self._inventory

    def refresh(self) -> None:
        """Rebuild both lists from the inventory, after an edit made in another panel."""
        self._rebuild_stock()
        self._rebuild_films()

    def refresh_gear(self) -> None:
        """Reload the gear pickers after the gear library changed, and take the new name of renamed gear."""
        if self._rename_from_library():
            InventoryStore.save_fridge(self._inventory)
            self.refresh()
            return
        stock = self._stock()
        film = self._film()
        self._updating = True
        try:
            self._set_film_stocks(stock.film_stock_id if stock else "")
            self._set_cameras(film.camera_id if film else "")
        finally:
            self._updating = False

    def _rename_from_library(self) -> bool:
        """Give every line and roll the current name of the gear it links. True when a name changed."""
        changed = False
        for entry in (*self._inventory.fridge, *self._inventory.films):
            stock = self._library.get_film_stock(entry.film_stock_id) if entry.film_stock_id else None
            name = (stock.full_film_label or stock.resolved_display_name) if stock else entry.film
            if name != entry.film:
                entry.film = name
                changed = True
        for record in self._inventory.films:
            camera = self._library.get_camera(record.camera_id) if record.camera_id else None
            if camera is not None and camera.resolved_display_name != record.camera:
                record.camera = camera.resolved_display_name
                changed = True
        return changed

    def _save(self) -> None:
        InventoryStore.save_fridge(self._inventory)
        self.inventory_changed.emit()

    def _mark_invalid(self, edit: QLineEdit, invalid: bool) -> None:
        edit.setStyleSheet(f"border: 1px solid {THEME.error};" if invalid else "")

    # ── stock ───────────────────────────────────────────────────────────

    def _stock(self) -> Optional[FridgeItem]:
        return self._inventory.get_fridge_item(self._stock_id) if self._stock_id else None

    def _stock_text(self, item: FridgeItem) -> str:
        parts = [f"{item.quantity} × {item.label}"]
        if item.format:
            parts.append(item.format)
        if item.expires:
            parts.append(tr("expires {value}", value=item.expires))
        return " · ".join(parts)

    def _stock_matches(self, item: FridgeItem, query: str) -> bool:
        return not query or query in " ".join((item.film, item.format, item.notes, item.storage, item.expires)).lower()

    def _decorate_stock_row(self, entry: QListWidgetItem, item: FridgeItem) -> None:
        today = self._today()
        entry.setText(self._stock_text(item))
        if is_expired(item, today):
            entry.setIcon(qta.icon("mdi6.alert-outline", color=THEME.warn_amber))
            entry.setToolTip(tr("This film is past its expiry date."))
        elif expires_soon(item, today):
            entry.setIcon(qta.icon("mdi6.clock-alert-outline", color=THEME.text_hint))
            entry.setToolTip(tr("This film expires soon."))
        else:
            entry.setIcon(qta.icon("mdi6.film", color=THEME.text_hint))
            entry.setToolTip("")

    def _rebuild_stock(self, select_id: Optional[str] = None) -> None:
        query = self.search.text().strip().lower()
        wanted = select_id or self._stock_id
        # The line being edited stays in view when an edit takes it out of the search.
        self._stock_rows = [item for item in self._inventory.fridge if self._stock_matches(item, query) or item.id == select_id]
        self.stock_list.blockSignals(True)
        self.stock_list.clear()
        for item in self._stock_rows:
            entry = QListWidgetItem()
            self._decorate_stock_row(entry, item)
            self.stock_list.addItem(entry)
        row = next((i for i, item in enumerate(self._stock_rows) if item.id == wanted), 0 if self._stock_rows else -1)
        self.stock_list.setCurrentRow(row)
        self.stock_list.blockSignals(False)
        fit_list_height(self.stock_list, _LIST_MAX_HEIGHT)
        empty = not self._inventory.fridge
        self.stock_empty.setVisible(empty)
        self.stock_list.setVisible(not empty)
        self._on_stock_row(row)

    def _on_stock_row(self, row: int) -> None:
        item = self._stock_rows[row] if 0 <= row < len(self._stock_rows) else None
        self._stock_id = item.id if item else ""
        self.stock_form.setEnabled(item is not None)
        self.dup_btn.setEnabled(item is not None)
        self.del_btn.setEnabled(item is not None)
        self.load_btn.setEnabled(item is not None and item.quantity > 0)
        self._updating = True
        try:
            self._set_film_stocks(item.film_stock_id if item else "")
            select_choice(self.format_combo, format_label(item.format if item else ""))
            self.quantity_spin.setValue(item.quantity if item else 0)
            self.expires_edit.setText(item.expires if item else "")
            self._mark_invalid(self.expires_edit, False)
            self.storage_choice.setCurrentIndex(max(0, self.storage_choice.findData(item.storage if item else STORAGE_FRIDGE)))
            self.stock_notes.setText(item.notes if item else "")
        finally:
            self._updating = False

    def _set_film_stocks(self, selected_id: str) -> None:
        # A link the library no longer holds shows as no pick: the picker then has nothing to clear
        # when the focus leaves it, and the line keeps the name it has.
        selected_id = selected_id if self._library.get_film_stock(selected_id) else ""
        entries, search_text = own_gear_entries(self._library.film_stocks, selected_id)
        self.film_combo.set_labeled_items(entries, selected_id, search_fn=lambda label, item_id: search_text.get(item_id, label.casefold()))

    def _on_film_stock_picked(self, _item_id: str) -> None:
        item = self._stock()
        if self._updating or item is None:
            return
        if self.film_combo.selected_id() == OTHER_ID:
            picked = resolve_other_gear_pick(self, "film_stocks", self._library, repo=self._repo)
            if picked is None:
                self.film_combo.set_selected_id(item.film_stock_id)
                return
            stock, blank = picked
            self._library.film_stocks = [*self._library.film_stocks, stock]
            GearProfiles.save_library(self._library)
            self.gear_library_saved.emit()
            self._updating = True
            try:
                self._set_film_stocks(stock.id)
            finally:
                self._updating = False
            if blank:
                QTimer.singleShot(0, lambda: self.gear_edit_requested.emit("film_stocks", stock.id))
        stock = self._library.get_film_stock(self.film_combo.selected_id())
        item.film_stock_id = stock.id if stock else ""
        if stock is not None:
            item.film = stock.full_film_label or stock.resolved_display_name
            item.format = stock.format.value
        else:
            item.film = ""
        self._save()
        self._rebuild_stock(select_id=item.id)

    def _on_stock_edited(self, *_args) -> None:
        item = self._stock()
        if self._updating or item is None:
            return
        item.format = format_value(self.format_combo.currentData())
        item.quantity = self.quantity_spin.value()
        expires = normalize_date(self.expires_edit.text(), parse_expiry)
        self._mark_invalid(self.expires_edit, expires is None)
        if expires is not None:
            item.expires = expires
        item.storage = self.storage_choice.currentData()
        item.notes = self.stock_notes.text().strip()
        self._save()
        row = self.stock_list.currentRow()
        entry = self.stock_list.item(row)
        if entry is not None:
            self._decorate_stock_row(entry, item)
        self.load_btn.setEnabled(item.quantity > 0)

    def _add_stock(self) -> None:
        item = FridgeItem()
        self._inventory.fridge.append(item)
        self._save()
        self.search.clear()
        self._rebuild_stock(select_id=item.id)
        self.film_combo.line_edit().setFocus()

    def _duplicate_stock(self) -> None:
        source = self._stock()
        if source is None:
            return
        copy = FridgeItem.from_dict({**source.to_dict(), "id": ""})
        self._inventory.fridge.insert(self._inventory.fridge.index(source) + 1, copy)
        self._save()
        self._rebuild_stock(select_id=copy.id)

    def _delete_stock(self) -> None:
        item = self._stock()
        if item is None or not confirm_delete_named(self, tr("Film"), self._stock_text(item)):
            return
        self._inventory.fridge.remove(item)
        self._save()
        self._rebuild_stock()

    def _load_roll(self) -> None:
        item = self._stock()
        if item is None:
            return
        record = load_film(self._inventory, item.id, camera_id="", camera="", today=self._today())
        if record is None:
            return
        self._save()
        self._rebuild_stock(select_id=item.id)
        self._rebuild_films(select_id=record.id)
        self.camera_combo.line_edit().setFocus()

    # ── rolls out of the fridge ─────────────────────────────────────────

    def _film(self) -> Optional[FilmRecord]:
        return self._inventory.get_film(self._film_id) if self._film_id else None

    def _film_text(self, record: FilmRecord) -> str:
        return f"{film_summary(record)} · {tr(record.status)}"

    def _rebuild_films(self, select_id: Optional[str] = None) -> None:
        wanted = select_id or self._film_id
        show_developed = self.show_developed_btn.isChecked()
        self._film_rows = [
            film for film in self._inventory.films if show_developed or film.status != FILM_DEVELOPED or film.id == select_id
        ]
        self.film_list.blockSignals(True)
        self.film_list.clear()
        for record in self._film_rows:
            self.film_list.addItem(QListWidgetItem(self._film_text(record)))
        row = next((i for i, film in enumerate(self._film_rows) if film.id == wanted), 0 if self._film_rows else -1)
        self.film_list.setCurrentRow(row)
        self.film_list.blockSignals(False)
        fit_list_height(self.film_list, _LIST_MAX_HEIGHT)
        empty = not self._film_rows
        self.film_empty.setVisible(empty)
        self.film_list.setVisible(not empty)
        self._on_film_row(row)

    def _on_film_row(self, row: int) -> None:
        record = self._film_rows[row] if 0 <= row < len(self._film_rows) else None
        self._film_id = record.id if record else ""
        developed = record is not None and record.status == FILM_DEVELOPED
        self.film_form.setVisible(record is not None)
        self.return_btn.setEnabled(record is not None and not developed)
        self.film_del_btn.setEnabled(record is not None)
        self.develop_btn.setEnabled(record is not None and not developed)
        self._updating = True
        try:
            self._set_cameras(record.camera_id if record else "")
            self.status_choice.setCurrentIndex(max(0, self.status_choice.findData(record.status if record else FILM_LOADED)))
            self.loaded_edit.setText(record.loaded_on if record else "")
            self._mark_invalid(self.loaded_edit, False)
            self.push_pull_combo.setCurrentIndex(_push_pull_index(record.push_pull if record else 0))
            self.film_notes.setText(record.notes if record else "")
        finally:
            self._updating = False
        self._show_process(record)

    def _show_process(self, record: Optional[FilmRecord]) -> None:
        if record is None or record.status != FILM_DEVELOPED or not (record.developer or record.developed_on):
            self.film_process.setVisible(False)
            return
        from negpy.features.metadata.capture import format_dev_time

        parts = [record.developer, record.dilution, format_dev_time(record.time_seconds)]
        if record.temperature_c is not None:
            parts.append(f"{record.temperature_c:g} °C")
        parts.append(record.developed_on)
        self.film_process.setText(tr("Developed: {value}", value=" · ".join(part for part in parts if part)))
        self.film_process.setVisible(True)

    def _set_cameras(self, selected_id: str) -> None:
        selected_id = selected_id if self._library.get_camera(selected_id) else ""
        own = [camera for camera in self._library.cameras if not camera.is_bundled or camera.id == selected_id]
        self.camera_combo.set_gear_items(own, selected_id, lambda camera: camera.resolved_display_name)

    def _on_camera_picked(self, _item_id: str) -> None:
        record = self._film()
        if self._updating or record is None:
            return
        camera = self._library.get_camera(self.camera_combo.selected_id())
        record.camera_id = camera.id if camera else ""
        record.camera = camera.resolved_display_name if camera else ""
        self._save_film(record)

    def _on_film_edited(self, *_args) -> None:
        record = self._film()
        if self._updating or record is None:
            return
        status = self.status_choice.currentData()
        status_changed = status != record.status
        record.status = status
        if status == FILM_DEVELOPED and not record.developed_on:
            record.developed_on = self._today().isoformat()
        loaded = normalize_date(self.loaded_edit.text(), parse_date)
        self._mark_invalid(self.loaded_edit, loaded is None)
        if loaded is not None:
            record.loaded_on = loaded
        record.push_pull = PUSH_PULL_VALUES[self.push_pull_combo.currentIndex()]
        record.notes = self.film_notes.text().strip()
        self._save_film(record, rebuild=status_changed)

    def _save_film(self, record: FilmRecord, *, rebuild: bool = False) -> None:
        self._save()
        if rebuild:
            self._rebuild_films(select_id=record.id)
            return
        entry = self.film_list.item(self.film_list.currentRow())
        if entry is not None:
            entry.setText(self._film_text(record))

    def _return_film(self) -> None:
        record = self._film()
        if record is None or not return_film(self._inventory, record.id):
            return
        self._save()
        self.refresh()

    def _delete_film(self) -> None:
        record = self._film()
        if record is None or not confirm_delete_named(self, tr("Roll"), film_summary(record)):
            return
        self._inventory.films.remove(record)
        self._save()
        self._rebuild_films()

    def _request_develop(self) -> None:
        record = self._film()
        if record is not None:
            self.develop_requested.emit(record.id)
