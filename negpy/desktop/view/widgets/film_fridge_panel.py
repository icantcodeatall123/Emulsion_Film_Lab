"""The Film Fridge: unexposed film in stock, one line per film and format. A roll leaves its line when the Develop tab logs its run."""

from __future__ import annotations

from datetime import date
from typing import Callable, Optional

import qtawesome as qta
from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QLabel, QLineEdit, QListWidget, QListWidgetItem, QSpinBox, QVBoxLayout, QWidget

from negpy.desktop.view.confirm import confirm_delete_named
from negpy.desktop.view.styles.templates import (
    add_choice_items,
    header_row,
    hint_label,
    icon_button,
    section_subheader,
    select_choice,
    wrap_tooltip,
)
from negpy.desktop.view.styles.theme import THEME
from negpy.desktop.view.widgets.fold import group_fold
from negpy.desktop.view.widgets.gear_item_form import add_custom_gear
from negpy.desktop.view.widgets.inventory_common import fit_list_height, form_row
from negpy.desktop.view.widgets.searchable_gear_combo import SearchableGearCombo
from negpy.desktop.view.widgets.segmented_choice import SegmentedChoice
from negpy.desktop.view.widgets.step_combo import StepCombo
from negpy.features.metadata.gear_models import GearLibrary
from negpy.features.metadata.models import FORMAT_OPTIONS, format_label, format_value
from negpy.kernel.system.i18n import tr
from negpy.kernel.system.text import count_of
from negpy.services.inventory.logic import (
    DEFAULT_EXPOSURES,
    EXPIRY_HINT,
    EXPIRY_PAST,
    EXPIRY_SOON,
    cost_per_frame,
    days_to_expiry,
    expiry_counts,
    expiry_state,
    exposures_per_roll,
    format_money,
    normalize_date,
    parse_expiry,
    parse_exposures,
    parse_price,
    stock_value,
    unpriced_lines,
)
from negpy.services.inventory.models import (
    STORAGE_FREEZER,
    STORAGE_FRIDGE,
    STORAGE_OPTIONS,
    FridgeItem,
    Inventory,
)
from negpy.services.inventory.store import InventoryStore

_LIST_MAX_HEIGHT = 180

_STORAGE_CHOICES = (
    ("mdi6.fridge-outline", tr("Fridge")),
    ("mdi6.snowflake", tr("Freezer")),
    ("mdi6.archive-outline", tr("Shelf")),
)


class FilmFridgePanel(QWidget):
    """The stock list over one inventory, and the selected line's form. Every edit saves."""

    inventory_changed = pyqtSignal()
    gear_library_saved = pyqtSignal()
    # (category, item id): the Gear Bag form for an item this panel just added blank.
    gear_edit_requested = pyqtSignal(str, str)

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
        self._stock_id = ""
        self._init_ui()
        self.refresh()

    # ── build ───────────────────────────────────────────────────────────

    def _init_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(THEME.space_lg)

        root.addWidget(
            hint_label(tr("Unexposed film you have in stock. When you log a run on the Develop tab, its rolls leave the fridge."))
        )

        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Search film…"))
        self.search.setToolTip(wrap_tooltip(tr("Filter the stock below by film name, format or note")))
        self.search.textChanged.connect(lambda _t: self._rebuild_stock())
        root.addWidget(self.search)

        self.alert_label = hint_label("", "warning")
        self.alert_label.setVisible(False)
        root.addWidget(self.alert_label)

        self.stock_list = QListWidget()
        self.stock_list.currentRowChanged.connect(self._on_stock_row)
        root.addWidget(self.stock_list)

        self.value_label = hint_label("")
        self.value_label.setVisible(False)
        root.addWidget(self.value_label)

        self.stock_empty = hint_label(tr("The fridge is empty. Add the film you have in stock."))
        self.stock_empty.setVisible(False)
        root.addWidget(self.stock_empty)

        self.add_btn = icon_button("mdi6.plus", tr("Add film to the fridge"))
        self.add_btn.clicked.connect(self._add_stock)
        self.dup_btn = icon_button("mdi6.content-copy", tr("Duplicate this line, for the same film in another format or batch"))
        self.dup_btn.clicked.connect(self._duplicate_stock)
        self.del_btn = icon_button("mdi6.trash-can-outline", tr("Remove this film from the fridge"))
        self.del_btn.clicked.connect(self._delete_stock)
        root.addLayout(header_row(section_subheader(tr("DETAILS")), self.add_btn, self.dup_btn, self.del_btn))

        self.details_hint = hint_label(tr("Click a film in the list to see its details."))
        root.addWidget(self.details_hint)
        self.stock_form = QWidget()
        form = QVBoxLayout(self.stock_form)
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(THEME.space_md)

        self.film_combo = SearchableGearCombo(placeholder=tr("Search film stocks…"))
        self.film_combo.selection_changed.connect(self._on_film_stock_picked)
        self.film_combo.add_custom_requested.connect(self._add_custom_film_stock)
        form_row(
            form,
            tr("Film stock"),
            self.film_combo,
            tr("The film on this line: every built-in film stock and your own, your recent picks first"),
        )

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
        self.storage_choice.set_choice_tooltip(
            STORAGE_OPTIONS.index(STORAGE_FREEZER),
            tr("Freezer: frozen film ages slowly, so it shows no warning before its expiry date"),
        )
        self.storage_choice.currentChanged.connect(self._on_stock_edited)
        form_row(form, tr("Stored in"), self.storage_choice)

        self.price_edit = QLineEdit()
        self.price_edit.textChanged.connect(self._on_stock_edited)
        form_row(
            form,
            tr("Price per roll"),
            self.price_edit,
            tr("The price of one roll or sheet of this film, which gives the cost of each frame"),
        )

        self.exposures_edit = QLineEdit()
        self.exposures_edit.setMaxLength(4)
        self.exposures_edit.textChanged.connect(self._on_stock_edited)
        form_row(
            form,
            tr("Exposures"),
            self.exposures_edit,
            tr("How many frames one roll gives, when it is not the usual number for the film format"),
        )

        self.stock_cost = hint_label("")
        form.addWidget(self.stock_cost)

        self.stock_notes = QLineEdit()
        self.stock_notes.textChanged.connect(self._on_stock_edited)
        form_row(form, tr("Notes"), self.stock_notes, tr("Your own notes on this film, such as where you bought it"))
        root.addWidget(self.stock_form)

        settings = QWidget()
        settings_form = QVBoxLayout(settings)
        settings_form.setContentsMargins(0, 0, 0, 0)
        settings_form.setSpacing(THEME.space_md)

        self.warning_spin = QSpinBox()
        self.warning_spin.setRange(0, 3650)
        self.warning_spin.setSuffix(f" {tr('days')}")
        self.warning_spin.setSpecialValueText(tr("Off"))
        self.warning_spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.warning_spin.setValue(self._inventory.expiry_warning_days)
        self.warning_spin.valueChanged.connect(self._on_settings_edited)
        form_row(
            settings_form,
            tr("Expiry alert"),
            self.warning_spin,
            tr("How many days before its expiry date a film shows a warning, except film in the Freezer, which ages slowly"),
        )

        self.currency_edit = QLineEdit()
        self.currency_edit.setMaxLength(8)
        self.currency_edit.setPlaceholderText(tr("e.g. $, € or EUR"))
        self.currency_edit.setText(self._inventory.currency)
        self.currency_edit.textChanged.connect(self._on_settings_edited)
        form_row(settings_form, tr("Currency"), self.currency_edit, tr("The currency of your prices, as a symbol or a code"))

        settings_row, self.settings_fold = group_fold("fridge_alerts_cost", tr("Alerts and Cost"), settings)
        root.addLayout(settings_row)
        root.addWidget(self.settings_fold)
        root.addStretch()

    # ── shared ──────────────────────────────────────────────────────────

    def inventory(self) -> Inventory:
        return self._inventory

    def link_roll(self, film_id: str, roll_id: str) -> None:
        """Record that the Library roll *roll_id* was scanned from the film record *film_id*."""
        record = self._inventory.get_film(film_id)
        if record is None or record.roll_id == roll_id:
            return
        for other in self._inventory.films:
            if other.roll_id == roll_id and other is not record:
                other.roll_id = ""
        record.roll_id = roll_id
        InventoryStore.save_fridge(self._inventory)

    def refresh(self) -> None:
        """Rebuild the stock list from the inventory, after an edit made in another panel."""
        self._rebuild_stock()

    def refresh_gear(self) -> None:
        """Reload the film stock picker after the gear library changed, and take the new name of renamed gear."""
        if self._rename_from_library():
            InventoryStore.save_fridge(self._inventory)
            self.refresh()
            return
        stock = self._stock()
        self._updating = True
        try:
            self._set_film_stocks(stock.film_stock_id if stock else "")
        finally:
            self._updating = False

    def _rename_from_library(self) -> bool:
        """Give every line and developed roll the current name of the gear it links. True when a name changed."""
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

    def _parsed_or_kept(self, edit: QLineEdit, parse, current):
        """The value typed into an optional field: None when empty, `current` while the text is unreadable."""
        text = edit.text().strip()
        if not text:
            self._mark_invalid(edit, False)
            return None
        value = parse(text)
        self._mark_invalid(edit, value is None)
        return current if value is None else value

    def _cost_text(self, entry: Optional[FridgeItem]) -> str:
        if entry is None or entry.price is None:
            return ""
        currency = self._inventory.currency
        # One frame per sheet: the price of the sheet is the price of the frame.
        parts = [] if exposures_per_roll(entry) == 1 else [tr("{value} per roll", value=format_money(entry.price, currency))]
        per_frame = cost_per_frame(entry)
        if per_frame is not None:
            parts.append(tr("{value} per frame", value=format_money(per_frame, currency)))
        return tr("Cost: {value}", value=" · ".join(parts))

    def _show_cost(self, label: QLabel, entry: Optional[FridgeItem]) -> None:
        text = self._cost_text(entry)
        label.setText(text)
        label.setVisible(bool(text))

    def _on_settings_edited(self, *_args) -> None:
        self._inventory.expiry_warning_days = self.warning_spin.value()
        self._inventory.currency = self.currency_edit.text().strip()
        self._save()
        for row, item in enumerate(self._stock_rows):
            entry = self.stock_list.item(row)
            if entry is not None:
                self._decorate_stock_row(entry, item)
        self._sync_summaries()
        self._show_cost(self.stock_cost, self._stock())

    def _sync_summaries(self) -> None:
        """The two lines around the stock list: what needs attention, and what the film in stock cost."""
        soon, past = expiry_counts(self._inventory, self._today())
        alerts = []
        if soon:
            films, days = count_of(soon, "film"), count_of(self._inventory.expiry_warning_days, "day")
            alerts.append(
                tr("{films} expires within {days}", films=films, days=days)
                if soon == 1
                else tr("{films} expire within {days}", films=films, days=days)
            )
        if past:
            films = count_of(past, "film")
            alerts.append(
                tr("{films} is past the expiry date", films=films) if past == 1 else tr("{films} are past the expiry date", films=films)
            )
        self.alert_label.setText(" · ".join(alerts))
        self.alert_label.setVisible(bool(alerts))

        value = stock_value(self._inventory)
        parts = []
        if value is not None:
            parts.append(tr("Value of the film in stock: {value}", value=format_money(value, self._inventory.currency)))
            unpriced = unpriced_lines(self._inventory)
            if unpriced:
                films = count_of(unpriced, "film")
                parts.append(tr("{films} has no price", films=films) if unpriced == 1 else tr("{films} have no price", films=films))
        self.value_label.setText(" · ".join(parts))
        self.value_label.setVisible(bool(parts))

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
        state = expiry_state(item, today, self._inventory.expiry_warning_days)
        entry.setText(self._stock_text(item))
        if state == EXPIRY_PAST:
            entry.setIcon(qta.icon("mdi6.alert-outline", color=THEME.warn_amber))
            entry.setToolTip(tr("This film is past its expiry date."))
        elif state == EXPIRY_SOON:
            days = days_to_expiry(item, today)
            entry.setIcon(qta.icon("mdi6.clock-alert-outline", color=THEME.warn_amber))
            entry.setToolTip(tr("This film expires in {days}.", days=count_of(days, "day")) if days else tr("This film expires today."))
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
        self._sync_summaries()
        self._on_stock_row(row)

    def _on_stock_row(self, row: int) -> None:
        item = self._stock_rows[row] if 0 <= row < len(self._stock_rows) else None
        self._stock_id = item.id if item else ""
        self.stock_form.setVisible(item is not None)
        # An empty fridge says so above the list; a hint here would point at no film.
        self.details_hint.setVisible(item is None and bool(self._inventory.fridge))
        self.dup_btn.setEnabled(item is not None)
        self.del_btn.setEnabled(item is not None)
        self._updating = True
        try:
            self._set_film_stocks(item.film_stock_id if item else "")
            select_choice(self.format_combo, format_label(item.format if item else ""))
            self.quantity_spin.setValue(item.quantity if item else 0)
            self.expires_edit.setText(item.expires if item else "")
            self.storage_choice.setCurrentIndex(max(0, self.storage_choice.findData(item.storage if item else STORAGE_FRIDGE)))
            self.price_edit.setText(format_money(item.price) if item and item.price is not None else "")
            self.exposures_edit.setText(str(item.exposures) if item and item.exposures else "")
            for edit in (self.expires_edit, self.price_edit, self.exposures_edit):
                self._mark_invalid(edit, False)
            self.stock_notes.setText(item.notes if item else "")
        finally:
            self._updating = False
        self._sync_stock_cost(item)

    def _sync_stock_cost(self, item: Optional[FridgeItem]) -> None:
        """What the cost fields read from the line: the usual count of its format, and the cost line."""
        usual = DEFAULT_EXPOSURES.get(item.format) if item else None
        self.exposures_edit.setPlaceholderText(tr("{count} for this format", count=usual) if usual else "")
        self._show_cost(self.stock_cost, item)

    def _set_film_stocks(self, selected_id: str) -> None:
        # A link the library no longer holds shows as no pick (set_gear_catalog): the picker then has
        # nothing to clear when the focus leaves it, and the line keeps the name it has.
        self.film_combo.set_gear_catalog("film_stocks", self._library.film_stocks, selected_id, repo=self._repo)

    def _on_film_stock_picked(self, _item_id: str) -> None:
        item = self._stock()
        if self._updating or item is None:
            return
        stock = self._library.get_film_stock(self.film_combo.selected_id())
        item.film_stock_id = stock.id if stock else ""
        if stock is not None:
            item.film = stock.full_film_label or stock.resolved_display_name
            item.format = stock.format.value
        else:
            item.film = ""
        self._save()
        self._rebuild_stock(select_id=item.id)

    def _add_custom_film_stock(self) -> None:
        """The film stock list's Add Custom…: a new film stock of the user's own, picked for this line."""
        item = self._stock()
        if item is None:
            return
        stock = add_custom_gear(self, "film_stocks", self._library, repo=self._repo)
        if stock is None:
            return
        self.gear_library_saved.emit()
        self._updating = True
        try:
            self._set_film_stocks(item.film_stock_id)
        finally:
            self._updating = False
        self.film_combo.pick(stock.id)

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
        item.price = self._parsed_or_kept(self.price_edit, parse_price, item.price)
        item.exposures = self._parsed_or_kept(self.exposures_edit, parse_exposures, item.exposures)
        item.notes = self.stock_notes.text().strip()
        self._save()
        row = self.stock_list.currentRow()
        entry = self.stock_list.item(row)
        if entry is not None:
            self._decorate_stock_row(entry, item)
        self._sync_summaries()
        self._sync_stock_cost(item)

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
