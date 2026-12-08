"""Panel for managing the analog gear library -- a persistent tab, not a dialog: the
library is reference data you build up over time, reached exactly as often as Export
or Metadata, not something opened, changed once and dismissed.

Two sections: Gear Bag (the built-in catalog and the gear the user adds) and Presets (saved
metadata field sets). They share one GearLibrary but otherwise diverge -- Gear Bag has
categories and a catalog a preset has no equivalent for -- so each gets its own widget."""

from __future__ import annotations

from negpy.desktop.view.styles.templates import add_choice_items

from negpy.kernel.system.i18n import tr

import html
from dataclasses import fields, replace
from typing import Callable, Optional

import qtawesome as qta
from PyQt6.QtCore import QRect, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPainter
from PyQt6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

from negpy.desktop.settings_catalog import (
    NON_METADATA_SECTIONS,
    preset_config,
    preset_values,
    rows_by_id,
    rows_for_keys,
    selected_flat_dict,
)
from negpy.desktop.view.confirm import confirm_delete_named
from negpy.desktop.view.shortcut_registry import tooltip_with_shortcut
from negpy.desktop.view.styles.templates import (
    choice_label,
    default_button_height,
    field_label_qss,
    field_row,
    header_actions,
    header_row,
    hint_label,
    icon_button,
    labeled_action,
    section_subheader,
    wrap_tooltip,
)
from negpy.desktop.view.styles.theme import THEME
from negpy.desktop.view.widgets.collapsible import CollapsibleSection, make_section
from negpy.desktop.view.widgets.flat_rows import ICON, RowList, more_rect, paint_fill, paint_more, two_line_rects
from negpy.desktop.view.widgets.fold import group_fold
from negpy.desktop.view.widgets.gear_item_form import GearItemForm, add_custom_gear
from negpy.desktop.view.widgets.granular_settings_dialog import GranularSettingsDialog
from negpy.desktop.view.widgets.inventory_common import fit_list_height
from negpy.desktop.view.widgets.searchable_gear_combo import KIND_ROLE, GearListDelegate, SearchableGearCombo
from negpy.desktop.view.widgets.sliders import align_slider_columns
from negpy.desktop.view.widgets.step_combo import StepCombo
from negpy.domain.models import WorkspaceConfig
from negpy.features.metadata.gear_logic import (
    ANY_FILM_LABEL,
    CATEGORY_SEARCH_PLACEHOLDER,
    CATEGORY_SINGULAR,
    CATEGORY_YOURS,
    ROW_HEADER,
    ROW_ITEM,
    GearItem,
    GearRow,
    blank_gear_item,
    catalog_rows,
    clone_into_personal,
    matches_gear_filter,
    metadata_from_gear,
    metadata_from_process,
    metadata_from_scan_setup,
    own_items,
)
from negpy.features.metadata.capture import DEV_TIME_HINT, format_dev_time, format_temperature, parse_dev_time, parse_temperature
from negpy.features.metadata.gear_models import (
    Accessory,
    Camera,
    DevelopmentProcess,
    FilmStock,
    GearLibrary,
    Lens,
    ScanSetup,
)
from negpy.features.metadata.models import FORMAT_OPTIONS, PUSH_PULL_LABELS, PUSH_PULL_VALUES, format_label, format_value
from negpy.services.assets.gear import GearProfiles
from negpy.services.assets.presets import MetadataPresets, is_valid_preset_name, preset_fields, preset_notes, with_preset_notes

_CATEGORIES = [
    ("cameras", tr("Cameras")),
    ("lenses", tr("Lenses")),
    ("flashes", tr("Flashes")),
    ("filters", tr("Filters")),
    ("accessories", tr("Accessories")),
    ("film_stocks", tr("Film Stocks")),
    ("processes", tr("Processes")),
    ("scan_setups", tr("Scan Setups")),
]

_CATEGORY_ICONS: dict[str, str] = {
    "cameras": "mdi6.camera-outline",
    "lenses": "mdi6.camera-iris",
    "flashes": "mdi6.flash",
    "filters": "mdi6.circle-opacity",
    "accessories": "mdi6.bag-personal-outline",
    "film_stocks": "mdi6.filmstrip",
    "processes": "mdi6.flask-outline",
    "scan_setups": "mdi6.scanner",
}

_CATEGORY_PLURAL_NOUN = {
    "cameras": tr("cameras"),
    "lenses": tr("lenses"),
    "flashes": tr("flashes"),
    "filters": tr("filters"),
    "accessories": tr("accessories"),
    "film_stocks": tr("film stocks"),
    "processes": tr("processes"),
    "scan_setups": tr("scan setups"),
}

_ADD_TOOLTIPS = {
    "cameras": tr("Add a camera the built-in list does not have, and fill it in by hand"),
    "lenses": tr("Add a lens the built-in list does not have, and fill it in by hand"),
    "flashes": tr("Add a flash you own, and fill it in by hand"),
    "filters": tr("Add a lens filter you own, and fill it in by hand"),
    "accessories": tr("Add another item you own, such as a light meter or a film back"),
    "film_stocks": tr("Add a film stock the built-in list does not have, and fill it in by hand"),
    "processes": tr("Add a development process of your own, and fill it in by hand"),
    "scan_setups": tr("Add a scan setup, and fill it in by hand"),
}

_DELETE_TOOLTIPS = {
    "cameras": tr("Remove this camera from your gear"),
    "lenses": tr("Remove this lens from your gear"),
    "flashes": tr("Remove this flash from your gear"),
    "filters": tr("Remove this filter from your gear"),
    "accessories": tr("Remove this item from your gear"),
    "film_stocks": tr("Remove this film stock from your gear"),
    "processes": tr("Remove this process from your gear"),
    "scan_setups": tr("Remove this scan setup from your gear"),
}
_DELETE_BUNDLED_TOOLTIP = tr("Built-in gear cannot be removed, only duplicated")
_DUPLICATE_TOOLTIP = tr("Duplicate this item")
_DUPLICATE_BUNDLED_TOOLTIP = tr("Copy this built-in item into your own gear, to change it")


_PRESET_ROW_WIDGETS: dict[str, tuple[str, ...]] = {
    "metadata.camera_id": ("camera", "lens", "flash", "filter", "film_stock", "format", "format_other"),
    "metadata.developer": ("process", "developer", "dilution", "push_pull", "dev_time", "dev_temp"),
    "metadata.scanning": ("scan_setup", "scanning"),
    "metadata.capture_roll": ("roll",),
    "metadata.exposure_override": ("exposure",),
}


def _push_pull_index(value: int) -> int:
    return PUSH_PULL_VALUES.index(value) if value in PUSH_PULL_VALUES else PUSH_PULL_VALUES.index(0)


# Gear list panes: tall enough for a handful of rows, short enough to leave the
# detail form on screen beside them.
_LIST_MAX_HEIGHT = 160

_PRESET_ROW = 46
_DETAIL_ROLE = Qt.ItemDataRole.UserRole
_APPLY_TOOLTIP = tr("Write the selected preset's fields onto this frame")


def _details(item: GearItem) -> list[tuple[str, str]]:
    """A built-in item's fields as (label, value) rows, in the form's words; an empty field has no row."""
    rows = [(tr("Display name"), item.resolved_display_name)]
    if isinstance(item, (Camera, Accessory)):
        rows += [(tr("Make"), item.make), (tr("Model"), item.model)]
    elif isinstance(item, Lens):
        rows += [
            (tr("Make"), item.make),
            (tr("Lens model"), item.lens_model),
            (tr("Focal length"), f"{item.focal_length_mm:g} mm" if item.focal_length_mm else ""),
            (tr("Max aperture"), f"f/{item.max_aperture:g}" if item.max_aperture else ""),
        ]
    elif isinstance(item, FilmStock):
        rows += [
            (tr("Manufacturer"), item.manufacturer),
            (tr("Stock name"), item.stock_name),
            (tr("ISO"), str(item.iso)),
            (tr("Film format"), ", ".join(choice_label(f.value) for f in item.all_formats)),
            (tr("Color type"), choice_label(item.color_type.value)),
            (tr("Process"), item.process),
            (tr("Status"), tr("Discontinued") if item.discontinued else tr("Still made")),
        ]
    elif isinstance(item, DevelopmentProcess):
        rows += [
            (tr("Film"), item.film or tr(ANY_FILM_LABEL)),
            (tr("Developer"), item.developer),
            (tr("Dilution"), item.dilution),
            (tr("EI"), str(item.ei) if item.ei else ""),
            (tr("Push / Pull"), choice_label(PUSH_PULL_LABELS.get(item.push_pull, ""))),
            (tr("Time"), format_dev_time(item.time_seconds)),
            (tr("Temperature (°C)"), format_temperature(item.temperature_c)),
            (tr("Agitation"), item.agitation),
        ]
    elif isinstance(item, ScanSetup):
        rows.append((tr("Scanning"), item.scanning))
    rows.append((tr("Notes"), item.notes))
    return [(label, value) for label, value in rows if value]


class _ItemDetails(QWidget):
    """A built-in item's fields, read-only, and the maker's document a built-in recipe comes from."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._body: Optional[QWidget] = None

    def show_item(self, item: GearItem) -> None:
        if self._body is not None:
            self._layout.removeWidget(self._body)
            self._body.deleteLater()
        self._body = QWidget()
        rows = QVBoxLayout(self._body)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(THEME.space_md)
        for label, value in _details(item):
            value_label = QLabel(value)
            value_label.setTextFormat(Qt.TextFormat.PlainText)
            value_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            rows.addLayout(self._row(label, value_label))
        if isinstance(item, DevelopmentProcess) and item.source:
            # The Develop tab's source line: the document's name as a link to it.
            link = f'<a href="{html.escape(item.source, quote=True)}">{html.escape(item.source_name or item.source)}</a>'
            source = hint_label(tr("Source: {link}", link=link))
            source.setTextFormat(Qt.TextFormat.RichText)
            source.setOpenExternalLinks(True)
            source.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
            source.setToolTip(item.source)
            rows.addWidget(source)
        self._layout.addWidget(self._body)

    @staticmethod
    def _row(label: str, value: QLabel) -> QHBoxLayout:
        value.setWordWrap(True)
        row = field_row(label, value)
        # A value that wraps keeps its name level with its first line.
        for i in range(row.count()):
            widget = row.itemAt(i).widget()
            if widget is not None:
                row.setAlignment(widget, Qt.AlignmentFlag.AlignTop)
        return row


class _PresetDelegate(QStyledItemDelegate):
    """A preset: its name over the fields it stores, the selected one on the warm chip, ⋮ on hover."""

    def sizeHint(self, option, index) -> QSize:  # noqa: N802
        return QSize(option.rect.width(), _PRESET_ROW)

    def paint(self, p: QPainter, option, index) -> None:
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = option.rect.adjusted(0, 1, 0, -1)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        paint_fill(p, rect, current=selected, hover=hover)

        font = QFont(option.font)
        font.setPixelSize(THEME.font_size_base)
        small = QFont(font)
        small.setPixelSize(THEME.font_size_small)
        x = rect.left() + THEME.space_lg
        index.data(Qt.ItemDataRole.DecorationRole).paint(p, QRect(x, rect.center().y() - ICON // 2, ICON, ICON))
        x += ICON + THEME.space_lg
        right = more_rect(option.rect).left() - THEME.space_md
        name_font = QFont(font)
        name_font.setWeight(QFont.Weight(THEME.weight_semibold if selected else THEME.weight_regular))
        name_metrics, small_metrics = QFontMetrics(name_font), QFontMetrics(small)
        name_line, detail_line = two_line_rects(rect, x, right, name_metrics, small_metrics)
        p.setFont(name_font)
        p.setPen(QColor(THEME.text_primary))
        name = index.data(Qt.ItemDataRole.DisplayRole) or ""
        p.drawText(name_line, Qt.AlignmentFlag.AlignVCenter, name_metrics.elidedText(name, Qt.TextElideMode.ElideRight, name_line.width()))
        p.setFont(small)
        p.setPen(QColor(THEME.text_hint))
        detail = index.data(_DETAIL_ROLE) or ""
        p.drawText(
            detail_line, Qt.AlignmentFlag.AlignVCenter, small_metrics.elidedText(detail, Qt.TextElideMode.ElideRight, detail_line.width())
        )
        if hover:
            paint_more(p, option.rect)
        p.restore()


class GearItemsPanel(QWidget):
    """One gear category at a time: the built-in catalog to browse and read, and the items of the user's
    own to edit. Every gear picker in the app lists both, so a built-in item needs no copy; Add Custom adds
    what the catalog does not have."""

    library_changed = pyqtSignal()

    def __init__(self, library: GearLibrary, parent=None, *, repo=None):
        super().__init__(parent)
        self._repo = repo
        self._library = library
        self._category = "cameras"
        self._selected_id = ""
        self._catalog_ids: list[str] = []
        self._own_ids: list[str] = []
        # The gear files as this panel last read or wrote them: a newer save elsewhere is read before an edit here.
        self._stamp = GearProfiles.files_stamp()

        self._init_ui()
        self._select_category("cameras")

    def library(self) -> GearLibrary:
        return self._library

    def _init_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(THEME.space_lg)

        root.addWidget(
            hint_label(tr("The built-in catalog first, then the gear you add yourself. Every gear list in the app offers both."))
        )

        self.category_list = StepCombo()
        self.category_list.setToolTip(wrap_tooltip(tr("Which kind of gear this pane lists")))
        for key, label in _CATEGORIES:
            self.category_list.addItem(qta.icon(_CATEGORY_ICONS[key], color=THEME.text_primary), label, key)
        category_row = field_row(tr("Category"), self.category_list)
        # The item form's gap, so Category starts on the same field column as the form below.
        category_row.setSpacing(THEME.space_md)
        root.addLayout(category_row)

        self.item_search = QLineEdit()
        self.item_search.setPlaceholderText(tr("Search cameras…"))
        self.item_search.setToolTip(wrap_tooltip(tr("Filter both lists below by name")))
        self.item_search.textChanged.connect(lambda _text: self._rebuild_lists())
        self.item_search.setFixedHeight(default_button_height())
        root.addWidget(self.item_search)

        self.catalog_list = QListWidget()
        self._catalog_delegate = GearListDelegate(self.catalog_list)
        self.catalog_list.setItemDelegate(self._catalog_delegate)
        self.catalog_list.setMaximumHeight(_LIST_MAX_HEIGHT)
        # The list sizes to its rows, so the fold around it never takes the panel's spare height.
        self.catalog_list.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.catalog_list.setToolTip(wrap_tooltip(tr("The gear the app knows. Click an item to read its details")))
        self.catalog_list.currentRowChanged.connect(self._on_catalog_row)
        self.catalog_hint = hint_label()
        self.catalog_hint.setVisible(False)
        catalog_row, self.catalog_fold = group_fold("gear_catalog", tr("Built-in"), self.catalog_list, self.catalog_hint, default_open=True)
        if self._repo is not None:
            self.catalog_fold.bind(self._repo)
        root.addLayout(catalog_row)
        root.addWidget(self.catalog_fold)
        # The gear catalog shortcut folds the built-in list away, and back.
        self.show_catalog_btn = self.catalog_fold.button

        self.own_header = section_subheader(tr("Your cameras"))
        self.add_custom_btn = labeled_action("mdi6.plus", tr("Add Custom"), _ADD_TOOLTIPS["cameras"])
        self.add_custom_btn.clicked.connect(self._add_custom_item)
        root.addLayout(header_actions(self.own_header, self.add_custom_btn))

        self.item_list = QListWidget()
        self.item_list.setMaximumHeight(_LIST_MAX_HEIGHT)
        self.item_list.currentRowChanged.connect(self._on_own_row)
        root.addWidget(self.item_list)

        self.empty_hint = hint_label()
        self.empty_hint.setVisible(False)
        root.addWidget(self.empty_hint)

        self.dup_btn = icon_button("mdi6.content-copy", _DUPLICATE_TOOLTIP)
        self.dup_btn.clicked.connect(self._duplicate_item)
        self.del_btn = icon_button("mdi6.trash-can-outline", tr("Delete"))
        self.del_btn.clicked.connect(self._delete_item)
        root.addLayout(header_row(section_subheader(tr("DETAILS")), self.dup_btn, self.del_btn))

        self.details_hint = hint_label(tr("Click an item in a list to see its details."))
        root.addWidget(self.details_hint)
        self.details = _ItemDetails()
        root.addWidget(self.details)
        self.form = GearItemForm()
        self.form.changed.connect(self._on_form_changed)
        root.addWidget(self.form)
        root.addStretch()

        self.category_list.currentIndexChanged.connect(self._on_category_changed)

    def _current_items(self) -> list:
        return getattr(self._library, self._category)

    def _set_current_items(self, items: list) -> None:
        setattr(self._library, self._category, items)

    def _selected_item(self) -> Optional[GearItem]:
        if not self._selected_id:
            return None
        return next((item for item in self._current_items() if item.id == self._selected_id), None)

    def _select_category(self, key: str) -> None:
        idx = self.category_list.findData(key)
        if idx < 0:
            return
        if self.category_list.currentIndex() == idx:
            self._on_category_changed(idx)
        else:
            self.category_list.setCurrentIndex(idx)

    def _on_category_changed(self, index: int) -> None:
        if index < 0:
            return
        self._category = self.category_list.itemData(index)
        self._selected_id = ""
        self.item_search.blockSignals(True)
        self.item_search.clear()
        self.item_search.setPlaceholderText(tr(CATEGORY_SEARCH_PLACEHOLDER[self._category]))
        self.item_search.blockSignals(False)
        self.own_header.setText(tr(CATEGORY_YOURS[self._category]).upper())
        self.add_custom_btn.setToolTip(wrap_tooltip(_ADD_TOOLTIPS[self._category]))
        self.form.set_category(self._category)
        # Flashes, filters, accessories and scan setups have no catalog, and show no Built-in group.
        self.catalog_fold.content.setVisible(any(item.is_bundled for item in self._current_items()))
        self._rebuild_lists()

    def _fill_list(self, view: QListWidget, rows: list[GearRow]) -> list[str]:
        """Fill one list; returns each row's item id, "" for a caption."""
        view.blockSignals(True)
        view.clear()
        for row in rows:
            entry = QListWidgetItem(row.label)
            if row.kind == ROW_HEADER:
                entry.setFlags(Qt.ItemFlag.NoItemFlags)
                entry.setData(KIND_ROLE, ROW_HEADER)
            view.addItem(entry)
        view.blockSignals(False)
        fit_list_height(view, _LIST_MAX_HEIGHT)
        return [row.item_id for row in rows]

    def _rebuild_lists(self, *, select_id: Optional[str] = None) -> None:
        """Both lists under the search. The item in Details stays there when the search hides its row."""
        if select_id is not None:
            self._selected_id = select_id
        query = self.item_search.text().strip()
        items = self._current_items()
        built_in = [item for item in items if item.is_bundled and matches_gear_filter(item, query)]
        own = [item for item in own_items(items) if matches_gear_filter(item, query)]
        self._catalog_ids = self._fill_list(self.catalog_list, catalog_rows(built_in))
        self._own_ids = self._fill_list(self.item_list, [GearRow(ROW_ITEM, item.resolved_display_name, item.id) for item in own])

        plural = _CATEGORY_PLURAL_NOUN[self._category]
        self.catalog_list.setVisible(bool(built_in))
        self.catalog_hint.setText(tr("No built-in {value} match the search.", value=plural))
        self.catalog_hint.setVisible(not built_in)
        has_own = any(not item.is_bundled for item in items)
        self.item_list.setVisible(bool(own))
        self.empty_hint.setText(
            tr("None of your {value} match the search.", value=plural)
            if has_own
            else tr("You have not added any {value} yet.", value=plural)
        )
        self.empty_hint.setVisible(not own)

        if self._selected_item() is None:
            self._selected_id = own[0].id if own and not query else ""
        self._show_selection()

    def _show_selection(self) -> None:
        item = self._selected_item()
        for view, ids in ((self.catalog_list, self._catalog_ids), (self.item_list, self._own_ids)):
            row = ids.index(item.id) if item is not None and item.id in ids else -1
            view.blockSignals(True)
            view.setCurrentRow(row)
            if row < 0:
                view.clearSelection()
            view.blockSignals(False)
        built_in = item is not None and item.is_bundled
        self.details_hint.setVisible(item is None)
        self.details.setVisible(built_in)
        self.form.setVisible(item is not None and not built_in)
        if item is not None and built_in:
            self.details.show_item(item)
            # Rows made after the card aligned its label column take that column too.
            align_slider_columns(self)
        elif item is not None:
            self.form.populate(item)
        self.dup_btn.setEnabled(item is not None)
        self.del_btn.setEnabled(item is not None and not built_in)
        self.dup_btn.setToolTip(wrap_tooltip(_DUPLICATE_BUNDLED_TOOLTIP if built_in else _DUPLICATE_TOOLTIP))
        self.del_btn.setToolTip(wrap_tooltip(_DELETE_BUNDLED_TOOLTIP if built_in else _DELETE_TOOLTIPS[self._category]))

    def _on_catalog_row(self, row: int) -> None:
        item_id = self._catalog_ids[row] if 0 <= row < len(self._catalog_ids) else ""
        if item_id:
            self._selected_id = item_id
            self._show_selection()

    def _on_own_row(self, row: int) -> None:
        item_id = self._own_ids[row] if 0 <= row < len(self._own_ids) else ""
        if item_id:
            self._selected_id = item_id
            self._show_selection()

    def _take_library(self, fresh: GearLibrary) -> None:
        if fresh is not self._library:
            for f in fields(GearLibrary):
                setattr(self._library, f.name, list(getattr(fresh, f.name)))

    def _sync_from_disk(self) -> bool:
        """Read the gear again when a save elsewhere, such as a picker's Add Custom…, is newer than this
        panel's last read or write, so that its next write keeps that gear. True when it read."""
        stamp = GearProfiles.files_stamp()
        if stamp == self._stamp:
            return False
        self._stamp = stamp
        self._take_library(GearProfiles.load_library())
        return True

    def reload_from_disk(self) -> None:
        """Take the gear saved elsewhere, in place: every panel holds this one library object."""
        self._take_library(GearProfiles.load_library())
        self._stamp = GearProfiles.files_stamp()
        self._rebuild_lists()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if self._sync_from_disk():
            self._rebuild_lists()
            self.library_changed.emit()

    def _save(self) -> None:
        GearProfiles.save_library(self._library)
        self._stamp = GearProfiles.files_stamp()
        self.library_changed.emit()

    def _on_form_changed(self) -> None:
        # The form keeps what is typed, and writes it over the item as the disk holds it now.
        self._sync_from_disk()
        item = self._selected_item()
        if item is None or item.is_bundled:
            return
        self.form.write_into(item)
        self._save()
        if item.id in self._own_ids:
            entry = self.item_list.item(self._own_ids.index(item.id))
            if entry is not None:
                entry.setText(item.resolved_display_name)

    def _add_custom_item(self) -> None:
        """A blank item of the user's own, shown in the form with its name selected."""
        self._sync_from_disk()
        item = blank_gear_item(self._category)
        self._set_current_items([*self._current_items(), item])
        self._save()
        self.edit_item(self._category, item.id)

    def edit_item(self, category: str, item_id: str) -> None:
        """Show one item's form with its name selected, ready to type over."""
        self._sync_from_disk()
        self._select_category(category)
        self._rebuild_lists(select_id=item_id)
        self.form.display_name_edit.setFocus()
        self.form.display_name_edit.selectAll()

    def _duplicate_item(self) -> None:
        self._sync_from_disk()
        source = self._selected_item()
        if source is None:
            return
        dup = clone_into_personal(source)
        self._set_current_items([*self._current_items(), dup])
        self._save()
        self.item_search.blockSignals(True)
        self.item_search.clear()
        self.item_search.blockSignals(False)
        self._rebuild_lists(select_id=dup.id)

    def _delete_item(self) -> None:
        item = self._selected_item()
        if item is None or item.is_bundled:
            return
        if not confirm_delete_named(self, tr(CATEGORY_SINGULAR[self._category]), item.resolved_display_name):
            return
        self._sync_from_disk()
        self._set_current_items([other for other in self._current_items() if other.id != item.id])
        self._save()
        self._selected_id = ""
        self._rebuild_lists()


class GearPresetsPanel(QWidget):
    """Saved metadata field sets, stored as files rather than library records: the form
    pane shows what one holds and the field picker edits it. Its gear pickers list the
    built-in catalog and the user's own gear, as the Metadata tab's do."""

    # An Add Custom… pick saved a new item of the user's own.
    library_changed = pyqtSignal()
    presets_changed = pyqtSignal()
    apply_requested = pyqtSignal(str)

    def __init__(
        self,
        library: GearLibrary,
        current_config_fn: Optional[Callable[[], Optional[WorkspaceConfig]]] = None,
        parent=None,
        *,
        repo=None,
    ):
        super().__init__(parent)
        self._repo = repo
        self._library = library
        # A getter, not a snapshot: this panel is built once and stays live for the
        # whole session, so "save preset from the current frame" needs whichever frame
        # is current *when Add is clicked*, not whichever was current at construction.
        self._current_config_fn = current_config_fn or (lambda: None)
        self._selected_idx = -1
        self._list_items: list[str] = []
        self._updating = False

        self._init_ui()
        self._rebuild_item_list()

    def library(self) -> GearLibrary:
        return self._library

    def _init_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(THEME.space_lg)

        root.addWidget(hint_label(tr("Saved sets of metadata values. Apply one to write its fields onto this frame.")))

        search_row = QHBoxLayout()
        search_row.setSpacing(THEME.space_md)
        self.item_search = QLineEdit()
        self.item_search.setPlaceholderText(tr("Search presets…"))
        self.item_search.setToolTip(wrap_tooltip(tr("Filter the list below by name")))
        self.item_search.textChanged.connect(self._on_item_search_changed)
        self.item_search.setFixedHeight(default_button_height())
        search_row.addWidget(self.item_search, 1)
        self.add_btn = icon_button("mdi6.plus", tr("Store the current frame's metadata as a preset"))
        self.add_btn.clicked.connect(self._add_item)
        search_row.addWidget(self.add_btn)
        root.addLayout(search_row)

        self.item_list = RowList(_PresetDelegate, _PRESET_ROW)
        self.item_list.setToolTip(tr("Click a preset to see what it stores, or right-click it for more"))
        self.item_list.currentRowChanged.connect(self._on_item_changed)
        self.item_list.menu_requested.connect(self._on_preset_menu)
        root.addWidget(self.item_list)

        self.empty_hint = hint_label()
        self.empty_hint.setVisible(False)
        root.addWidget(self.empty_hint)

        self.apply_btn = labeled_action("mdi6.auto-fix", tr("Apply to This Frame"), _APPLY_TOOLTIP, primary=True)
        self.apply_btn.clicked.connect(lambda: self.apply_requested.emit(self._selected_preset()))
        root.addWidget(self.apply_btn)
        self._apply_allowed = True

        self.edit_btn = labeled_action("mdi6.pencil-outline", tr("Edit"), tr("Rename the preset, or change which fields it stores"))
        self.edit_btn.clicked.connect(self._edit_preset)
        root.addLayout(header_actions(section_subheader(tr("DETAILS")), self.edit_btn))

        self.preset_panel = QWidget()
        preset_layout = QVBoxLayout(self.preset_panel)
        preset_layout.setContentsMargins(0, 0, 0, 0)
        preset_layout.setSpacing(THEME.space_lg)
        self.preset_name_label = QLabel()
        self.preset_name_label.setStyleSheet(f"color: {THEME.text_primary}; font-weight: {THEME.weight_semibold};")
        self.preset_form_layout = QVBoxLayout()
        self.preset_form_layout.setSpacing(THEME.space_md)
        self._preset_rows: dict[str, tuple[QLabel, QWidget]] = {}
        self._build_preset_form()
        self.preset_fields_layout = QVBoxLayout()
        self.preset_fields_layout.setSpacing(THEME.space_md)
        self.preset_empty_label = QLabel(tr("This preset stores nothing."))
        self.preset_empty_label.setStyleSheet(f"color: {THEME.text_secondary};")
        preset_layout.addWidget(self.preset_name_label)
        preset_layout.addLayout(self.preset_form_layout)
        preset_layout.addLayout(self.preset_fields_layout)
        preset_layout.addWidget(self.preset_empty_label)
        self.preset_notes_edit = QLineEdit()
        self.preset_notes_edit.setPlaceholderText(tr("Notes for this preset"))
        self.preset_notes_edit.textChanged.connect(self._on_preset_notes_changed)
        notes_row = field_row(tr("Notes"), self.preset_notes_edit)
        # The form's gap, not this layout's wider one, so Notes starts on the form's field column.
        notes_row.setSpacing(self.preset_form_layout.spacing())
        preset_layout.addLayout(notes_row)
        preset_layout.addWidget(hint_label(tr("The pen chooses which fields a preset stores; these edit their values.")))
        root.addWidget(self.preset_panel)
        root.addStretch()

        self._sync_buttons()

    def _build_preset_form(self) -> None:
        self.preset_camera_combo = SearchableGearCombo(placeholder=tr("Search cameras…"))
        self.preset_lens_combo = SearchableGearCombo(placeholder=tr("Search lenses…"))
        self.preset_flash_combo = SearchableGearCombo(placeholder=tr("Search flashes…"))
        self.preset_filter_combo = SearchableGearCombo(placeholder=tr("Search filters…"))
        self.preset_film_combo = SearchableGearCombo(placeholder=tr("Search film stocks…"))
        self.preset_process_combo = SearchableGearCombo(placeholder=tr("Search processes…"))
        self.preset_scan_combo = SearchableGearCombo(placeholder=tr("Search scan setups…"))
        self.preset_format_combo = StepCombo()
        add_choice_items(self.preset_format_combo, FORMAT_OPTIONS)
        self.preset_format_other_edit = QLineEdit()
        self.preset_format_other_edit.setPlaceholderText(tr("e.g. 6×7"))
        self.preset_developer_edit = QLineEdit()
        self.preset_developer_edit.setPlaceholderText(tr("e.g. D-76"))
        self.preset_dilution_edit = QLineEdit()
        self.preset_dilution_edit.setPlaceholderText(tr("e.g. 1+50"))
        self.preset_push_combo = StepCombo()
        add_choice_items(self.preset_push_combo, [PUSH_PULL_LABELS[v] for v in PUSH_PULL_VALUES])
        self.preset_time_edit = QLineEdit()
        self.preset_time_edit.setPlaceholderText(tr(DEV_TIME_HINT))
        self.preset_temp_edit = QLineEdit()
        self.preset_temp_edit.setPlaceholderText(tr("e.g. 20"))
        self.preset_scanning_edit = QLineEdit()
        self.preset_scanning_edit.setPlaceholderText(tr("e.g. DSLR copy-stand scan"))
        self.preset_roll_edit = QLineEdit()
        self.preset_roll_edit.setPlaceholderText(tr("e.g. Roll001"))
        self.preset_exposure_edit = QLineEdit()
        self.preset_exposure_edit.setPlaceholderText(tr("e.g. 1/125s f/2.8 ISO 400"))

        for key, label, widget, tip in (
            ("camera", tr("Camera"), self.preset_camera_combo, tr("The camera this preset writes onto a frame")),
            ("lens", tr("Lens"), self.preset_lens_combo, tr("The lens this preset writes onto a frame")),
            ("flash", tr("Flash unit"), self.preset_flash_combo, tr("The flash this preset writes onto a frame")),
            ("filter", tr("Filter"), self.preset_filter_combo, tr("The lens filter this preset writes onto a frame")),
            ("film_stock", tr("Film stock"), self.preset_film_combo, tr("The film stock this preset writes onto a frame")),
            ("format", tr("Film format"), self.preset_format_combo, tr("Film format written to the frame's metadata")),
            ("format_other", tr("Other format"), self.preset_format_other_edit, tr("The film format, when the list does not have it")),
            (
                "process",
                tr("Saved process"),
                self.preset_process_combo,
                tr("A development recipe, built-in or your own, which fills the fields below"),
            ),
            ("developer", tr("Developer"), self.preset_developer_edit, tr("The developer the film was processed in")),
            ("dilution", tr("Dilution"), self.preset_dilution_edit, tr("Working strength, for example 1+1, 1+50 or stock")),
            ("push_pull", tr("Push / Pull"), self.preset_push_combo, tr("How many stops the film was pushed or pulled in development")),
            ("dev_time", tr("Time"), self.preset_time_edit, tr("Development time, as mm:ss or plain minutes")),
            ("dev_temp", tr("Temperature (°C)"), self.preset_temp_edit, tr("Developer temperature in degrees Celsius")),
            ("scan_setup", tr("Saved setup"), self.preset_scan_combo, tr("A saved digitizing setup that fills Scanning")),
            ("scanning", tr("Scanning"), self.preset_scanning_edit, tr("How the film was digitized, for example a DSLR on a copy stand")),
            ("roll", tr("Roll"), self.preset_roll_edit, tr("Roll name, used in export file name templates as {{ roll }}")),
            (
                "exposure",
                tr("Exposure"),
                self.preset_exposure_edit,
                tr("The exposure written to the frame, for example 1/125s f/2.8 ISO 400"),
            ),
        ):
            widget.setToolTip(wrap_tooltip(tip))
            row = field_row(label, widget)
            self.preset_form_layout.addLayout(row)
            self._preset_rows[key] = (row.itemAt(0).widget(), widget)

        self._preset_combo_category = {
            id(self.preset_camera_combo): "cameras",
            id(self.preset_lens_combo): "lenses",
            id(self.preset_flash_combo): "flashes",
            id(self.preset_filter_combo): "filters",
            id(self.preset_film_combo): "film_stocks",
            id(self.preset_process_combo): "processes",
            id(self.preset_scan_combo): "scan_setups",
        }

        # A library pick re-resolves everything read from it; a typed value unlinks the pick,
        # exactly as the Metadata panel behaves.
        for combo, handler in (
            (self.preset_camera_combo, self._on_preset_gear_changed),
            (self.preset_lens_combo, self._on_preset_gear_changed),
            (self.preset_flash_combo, self._on_preset_gear_changed),
            (self.preset_filter_combo, self._on_preset_gear_changed),
            (self.preset_film_combo, self._on_preset_gear_changed),
            (self.preset_process_combo, self._on_preset_process_picked),
            (self.preset_scan_combo, self._on_preset_scan_picked),
        ):
            combo.selection_changed.connect(handler)
            combo.add_custom_requested.connect(lambda c=combo: self._add_custom_gear(c))
        for edit in (
            self.preset_format_other_edit,
            self.preset_developer_edit,
            self.preset_dilution_edit,
            self.preset_time_edit,
            self.preset_temp_edit,
            self.preset_scanning_edit,
            self.preset_roll_edit,
            self.preset_exposure_edit,
        ):
            edit.textChanged.connect(self._on_preset_value_changed)
        self.preset_format_combo.currentIndexChanged.connect(self._on_preset_value_changed)
        self.preset_push_combo.currentIndexChanged.connect(self._on_preset_value_changed)

    def on_activated(self) -> None:
        """Re-check whether a frame is open every time this tab is shown, since it may
        have changed while another tab was in front."""
        self._sync_buttons()

    def set_apply_allowed(self, allowed: bool) -> None:
        """False while Protect Original Metadata is on: the frame's own fields are ignored then."""
        self._apply_allowed = allowed
        self._sync_buttons()

    def _sync_buttons(self) -> None:
        has_frame = self._current_config_fn() is not None
        self.add_btn.setEnabled(has_frame)
        self.apply_btn.setEnabled(has_frame and self._apply_allowed and bool(self._selected_preset()))
        self.edit_btn.setEnabled(bool(self._selected_preset()))

    def _on_preset_menu(self, pos) -> None:
        item = self.item_list.itemAt(pos)
        if item is None:
            return
        self.item_list.setCurrentItem(item)
        menu = QMenu(self)
        apply_action = menu.addAction(tr("Apply to This Frame"))
        apply_action.setEnabled(self.apply_btn.isEnabled())
        duplicate_action = menu.addAction(tr("Duplicate"))
        edit_action = menu.addAction(tr("Edit Preset…"))
        delete_action = menu.addAction(tr("Delete…"))
        chosen = menu.exec(self.item_list.mapToGlobal(pos))
        if chosen is apply_action:
            self.apply_btn.click()
        elif chosen is duplicate_action:
            self._duplicate_item()
        elif chosen is edit_action:
            self._edit_preset()
        elif chosen is delete_action:
            self._delete_item()

    def refresh_gear_combos(self) -> None:
        """Personal gear added on Items must reach an already-open preset's combos
        without the user reselecting it."""
        name = self._selected_preset()
        if name:
            self._populate_preset(name)

    def _current_items(self) -> list[str]:
        return sorted(MetadataPresets.list_presets())

    def _on_item_search_changed(self, _text: str) -> None:
        self._rebuild_item_list()

    def _rebuild_item_list(self, *, select_id: str | None = None) -> None:
        all_items = self._current_items()
        selected_id = select_id
        if selected_id is None and 0 <= self._selected_idx < len(all_items):
            selected_id = all_items[self._selected_idx]

        query = self.item_search.text().strip()
        visible = [name for name in all_items if query.casefold() in name.casefold()]

        self._list_items = visible
        self.item_list.blockSignals(True)
        self.item_list.clear()
        icon = qta.icon("mdi6.auto-fix", color=THEME.text_secondary)
        for name in visible:
            item = QListWidgetItem(icon, name)
            rows = rows_for_keys(MetadataPresets.load_preset(name) or {}, "metadata")
            item.setData(_DETAIL_ROLE, ", ".join(tr(r.label) for r in rows) or tr("Stores nothing"))
            self.item_list.addItem(item)
        self.item_list.fit()

        row = -1
        if visible:
            if selected_id:
                row = next((i for i, name in enumerate(visible) if name == selected_id), -1)
            if row < 0 and select_id is not None:
                row = next((i for i, name in enumerate(visible) if name == select_id), 0)
            elif row < 0 and not query:
                row = 0
        self.item_list.setCurrentRow(row)
        self.item_list.blockSignals(False)

        no_presets = not all_items and not query
        self.empty_hint.setVisible(no_presets)
        if no_presets:
            self.empty_hint.setText(tr("You have not added any presets yet."))
        self.item_list.setVisible(not no_presets)

        if not visible and not query:
            self._selected_idx = -1
            self._clear_form()
        elif row >= 0:
            self._on_item_changed(row)
        self._sync_buttons()

    def _on_item_changed(self, row: int) -> None:
        if row < 0 or row >= len(self._list_items):
            self._selected_idx = -1
            self._clear_form()
        else:
            name = self._list_items[row]
            all_items = self._current_items()
            self._selected_idx = next(i for i, candidate in enumerate(all_items) if candidate == name)
            self._populate_preset(name)
        self._sync_buttons()

    def _selected_preset(self) -> str:
        items = self._current_items()
        return items[self._selected_idx] if 0 <= self._selected_idx < len(items) else ""

    def _parsed_or_kept(self, edit: QLineEdit, parse, current):
        text = edit.text().strip()
        if not text:
            self._mark_invalid(edit, False)
            return None
        value = parse(text)
        self._mark_invalid(edit, value is None)
        return current if value is None else value

    def _mark_invalid(self, edit: QLineEdit, invalid: bool) -> None:
        edit.setStyleSheet(f"border: 1px solid {THEME.error};" if invalid else "")

    def _populate_preset(self, name: str) -> None:
        data = MetadataPresets.load_preset(name) or {}
        stored = {r.id for r in rows_for_keys(data, "metadata")}
        editable = {w for row_id in stored for w in _PRESET_ROW_WIDGETS.get(row_id, ())}
        meta = preset_config(data).metadata

        self._updating = True
        try:
            self.preset_name_label.setText(name)
            self.preset_notes_edit.setText(preset_notes(data))
            for combo, selected_id in (
                (self.preset_camera_combo, meta.camera_id),
                (self.preset_lens_combo, meta.lens_id),
                (self.preset_flash_combo, meta.gear_flash_id),
                (self.preset_filter_combo, meta.gear_filter_id),
                (self.preset_film_combo, meta.film_stock_id),
                (self.preset_process_combo, meta.process_id),
                (self.preset_scan_combo, meta.scanning_id),
            ):
                self._fill_gear_combo(combo, selected_id)
            self.preset_format_combo.setCurrentIndex(max(0, self.preset_format_combo.findData(format_label(meta.format))))
            self.preset_format_other_edit.setText(meta.format_other)
            self.preset_developer_edit.setText(meta.developer)
            self.preset_dilution_edit.setText(meta.process_dilution)
            self.preset_push_combo.setCurrentIndex(_push_pull_index(meta.push_pull))
            self.preset_time_edit.setText(format_dev_time(meta.process_time_seconds))
            self.preset_temp_edit.setText(format_temperature(meta.process_temperature_c))
            self.preset_scanning_edit.setText(meta.scanning)
            self.preset_roll_edit.setText(meta.capture_roll)
            self.preset_exposure_edit.setText(meta.exposure_override)
            for key, (row_label, widget) in self._preset_rows.items():
                show = key in editable and (key != "format_other" or self.preset_format_combo.currentData() == "Other")
                row_label.setVisible(show)
                widget.setVisible(show)
            self._mark_invalid(self.preset_time_edit, False)
            self._mark_invalid(self.preset_temp_edit, False)
        finally:
            self._updating = False

        # Rows with no editor: per-frame decisions, shown as they are stored.
        self._clear_preset_fields_layout()
        read_only = [(label, value) for label, value in preset_values(data, "metadata") if not self._is_editable_row(label, stored)]
        for label, value in read_only:
            value_label = QLabel(value)
            value_label.setWordWrap(True)
            value_label.setStyleSheet(f"color: {THEME.text_secondary};")
            # A field label's look, not its type: a long stored name must not widen the form's label column.
            name_label = QLabel(tr(label))
            name_label.setStyleSheet(field_label_qss())
            self.preset_fields_layout.addWidget(name_label)
            self.preset_fields_layout.addWidget(value_label)
        self.preset_empty_label.setVisible(not stored)

    def _clear_preset_fields_layout(self) -> None:
        while self.preset_fields_layout.count():
            item = self.preset_fields_layout.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.deleteLater()

    def _is_editable_row(self, label: str, stored: set[str]) -> bool:
        for row in rows_by_id().values():
            if row.label == label and row.section == "metadata":
                return row.id in _PRESET_ROW_WIDGETS and row.id in stored
        return False

    def _preset_field_update(self, data: dict, meta) -> dict:
        """The stored rows' fields, re-read from one edited MetadataConfig."""
        out = dict(data)
        for row in rows_for_keys(data, "metadata"):
            for f in row.fields:
                out[f] = getattr(meta, f)
        return out

    def _write_preset(self, meta, refresh: bool = True) -> None:
        """refresh redraws the form from what was stored, which a library pick needs (it
        resolves other fields) and typing must not have — it would rewrite the text mid-edit."""
        name = self._selected_preset()
        data = MetadataPresets.load_preset(name) if name else None
        if data is None:
            return
        fields = self._preset_field_update(preset_fields(data), meta)
        MetadataPresets.save_preset(name, with_preset_notes(fields, preset_notes(data)))
        self.presets_changed.emit()
        if refresh:
            self._populate_preset(name)

    def _preset_meta(self):
        name = self._selected_preset()
        data = MetadataPresets.load_preset(name) if name else None
        return preset_config(data).metadata if data else None

    def _on_preset_gear_changed(self, *_args) -> None:
        # No sender-based dispatch: called directly (no live signal) by callers that
        # just set a combo's id and want the write-through, not just a real pick.
        meta = None if self._updating else self._preset_meta()
        if meta is None:
            return
        self._write_preset(
            metadata_from_gear(
                meta,
                self._library,
                camera_id=self.preset_camera_combo.selected_id(),
                lens_id=self.preset_lens_combo.selected_id(),
                film_stock_id=self.preset_film_combo.selected_id(),
                flash_id=self.preset_flash_combo.selected_id(),
                filter_id=self.preset_filter_combo.selected_id(),
            )
        )

    def _on_preset_process_picked(self, *_args) -> None:
        meta = None if self._updating else self._preset_meta()
        if meta is not None:
            self._write_preset(metadata_from_process(meta, self._library, self.preset_process_combo.selected_id()))

    def _on_preset_scan_picked(self, *_args) -> None:
        meta = None if self._updating else self._preset_meta()
        if meta is not None:
            self._write_preset(metadata_from_scan_setup(meta, self._library, self.preset_scan_combo.selected_id()))

    def _fill_gear_combo(self, combo: SearchableGearCombo, selected_id: str) -> None:
        category = self._preset_combo_category[id(combo)]
        combo.set_gear_catalog(category, getattr(self._library, category), selected_id, repo=self._repo)

    def _add_custom_gear(self, combo: SearchableGearCombo) -> None:
        """Add Custom…: a new item of the user's own, picked for the preset."""
        item = add_custom_gear(self, self._preset_combo_category[id(combo)], self._library, repo=self._repo)
        if item is None:
            return
        name = self._selected_preset()
        if name:
            self._populate_preset(name)
        self.library_changed.emit()
        combo.pick(item.id)

    def _on_preset_value_changed(self, *_args) -> None:
        meta = None if self._updating else self._preset_meta()
        if meta is None:
            return
        fmt = format_value(self.preset_format_combo.currentData())
        if "format_other" in self._preset_rows and self._preset_rows["format"][1].isVisibleTo(self.preset_panel):
            other_label, other_widget = self._preset_rows["format_other"]
            other_label.setVisible(fmt == "Other")
            other_widget.setVisible(fmt == "Other")
        developer = self.preset_developer_edit.text().strip()
        dilution = self.preset_dilution_edit.text().strip()
        push = PUSH_PULL_VALUES[self.preset_push_combo.currentIndex()]
        time_seconds = self._parsed_or_kept(self.preset_time_edit, parse_dev_time, meta.process_time_seconds)
        temperature = self._parsed_or_kept(self.preset_temp_edit, parse_temperature, meta.process_temperature_c)
        scanning = self.preset_scanning_edit.text().strip()
        # A typed value unlinks the pick it came from, as it does on the panel.
        process_id = meta.process_id
        if (developer, dilution, push, time_seconds, temperature) != (
            meta.developer,
            meta.process_dilution,
            meta.push_pull,
            meta.process_time_seconds,
            meta.process_temperature_c,
        ):
            process_id = ""
        self._write_preset(
            replace(
                meta,
                format=fmt,
                format_other=self.preset_format_other_edit.text().strip() if fmt == "Other" else "",
                developer=developer,
                process_dilution=dilution,
                push_pull=push,
                process_time_seconds=time_seconds,
                process_temperature_c=temperature,
                process_id=process_id,
                scanning=scanning,
                scanning_id="" if scanning != meta.scanning else meta.scanning_id,
                capture_roll=self.preset_roll_edit.text().strip(),
                exposure_override=self.preset_exposure_edit.text().strip(),
            ),
            refresh=False,
        )

    def _on_preset_notes_changed(self, text: str) -> None:
        name = self._selected_preset()
        data = MetadataPresets.load_preset(name) if name else None
        if self._updating or data is None:
            return
        MetadataPresets.save_preset(name, with_preset_notes(data, text))
        self.presets_changed.emit()

    def _clear_form(self) -> None:
        self.preset_name_label.setText(tr("No preset selected"))
        self._updating = True
        try:
            self.preset_notes_edit.clear()
        finally:
            self._updating = False
        self._clear_preset_fields_layout()
        self.preset_empty_label.setVisible(False)

    def _name_is_usable(self, name: str, replacing: str = "") -> bool:
        """A preset name is a filename, and a rename onto another preset would replace it."""
        if not is_valid_preset_name(name):
            QMessageBox.warning(
                self,
                tr("Preset Name"),
                tr('A preset name cannot contain / \\ : * ? " < > | or start or end with a dot.'),
            )
            return False
        if name.casefold() == replacing.casefold() or not MetadataPresets.exists(name):
            return True
        return (
            QMessageBox.question(self, tr("Replace Preset"), tr("A preset named '{name}' already exists. Replace it?", name=name))
            == QMessageBox.StandardButton.Yes
        )

    def _add_item(self) -> None:
        """A preset is the current frame's metadata, minus the fields turned off."""
        current_config = self._current_config_fn()
        if current_config is None:
            return
        dlg = GranularSettingsDialog(
            self, current_config, tr("current metadata"), ask_name=True, exclude_sections=NON_METADATA_SECTIONS, repo=self._repo
        )
        dlg.setWindowTitle(tr("New Metadata Preset"))
        # As when editing: which fields to store is the choice, so every row is on offer.
        dlg.show_unchanged_settings()
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        name = dlg.name().strip()
        if not self._name_is_usable(name):
            return
        MetadataPresets.save_preset(name, selected_flat_dict(current_config, dlg.selected()))
        self._rebuild_item_list(select_id=name)
        self.presets_changed.emit()

    def _edit_preset(self) -> None:
        name = self._selected_preset()
        data = MetadataPresets.load_preset(name) if name else None
        if not data:
            return
        cfg = preset_config(data)
        dlg = GranularSettingsDialog(self, cfg, name, ask_name=True, exclude_sections=NON_METADATA_SECTIONS, repo=self._repo)
        dlg.setWindowTitle(tr("Edit Metadata Preset"))
        dlg.set_name(name)
        # Editing is about which fields the preset holds, so show every row, default-valued
        # ones included, rather than making the user reveal them to add one.
        dlg.show_unchanged_settings()
        # What the preset stores, not what differs from default: a row deliberately holding
        # a default value would otherwise arrive off and be dropped on save.
        dlg.set_checked_rows(r.id for r in rows_for_keys(data, "metadata"))
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        new_name = dlg.name().strip()
        if not self._name_is_usable(new_name, replacing=name):
            return
        # Fields first, under the name that exists; the rename is then one atomic move.
        MetadataPresets.save_preset(name, with_preset_notes(selected_flat_dict(cfg, dlg.selected()), preset_notes(data)))
        if new_name != name:
            MetadataPresets.rename_preset(name, new_name)
        self._rebuild_item_list(select_id=new_name)
        self.presets_changed.emit()

    def _duplicate_item(self) -> None:
        if self._selected_idx < 0:
            return
        name = self._selected_preset()
        data = MetadataPresets.load_preset(name) if name else None
        if data is None:
            return
        existing = set(MetadataPresets.list_presets())
        copy_name = next(
            f"{name} copy{'' if i == 1 else f' {i}'}" for i in range(1, 100) if f"{name} copy{'' if i == 1 else f' {i}'}" not in existing
        )
        MetadataPresets.save_preset(copy_name, data)
        self._rebuild_item_list(select_id=copy_name)
        self.presets_changed.emit()

    def _delete_item(self) -> None:
        if self._selected_idx < 0:
            return
        name = self._selected_preset()
        if not confirm_delete_named(self, tr("Preset"), name):
            return
        MetadataPresets.delete_preset(name)
        self._rebuild_item_list()
        self.presets_changed.emit()


class GearLibraryPanel(QWidget):
    """Gear Bag and Presets over one gear library, each a card: the Inventory tab shows the Gear
    Bag, the Metadata tab the Presets. Gear Bag holds the built-in catalog and the user's own gear,
    film stocks, processes and scan setups; Presets holds saved metadata field sets, which have no
    built-in counterpart."""

    library_changed = pyqtSignal()
    presets_changed = pyqtSignal()

    def __init__(
        self,
        library: GearLibrary | None = None,
        parent=None,
        current_config_fn: Optional[Callable[[], Optional[WorkspaceConfig]]] = None,
        repo=None,
    ):
        super().__init__(parent)
        self._library = library or GearProfiles.load_library()
        self._repo = repo

        self.items = GearItemsPanel(self._library, repo=self._repo)
        self.presets = GearPresetsPanel(self._library, current_config_fn, repo=self._repo)
        self.items.library_changed.connect(self.library_changed.emit)
        self.items.library_changed.connect(self.presets.refresh_gear_combos)
        self.presets.library_changed.connect(self._on_presets_added_gear)
        self.presets.presets_changed.connect(self.presets_changed.emit)

        self.sections: dict[str, CollapsibleSection] = {
            "items": make_section(self._repo, tr("Gear Bag"), "gear_items", self.items, "mdi6.briefcase-outline", collapsible=False),
            "presets": make_section(self._repo, tr("Presets"), "gear_presets", self.presets, "mdi6.auto-fix", collapsible=False),
        }
        self.apply_shortcut_tooltips()

    def library(self) -> GearLibrary:
        return self._library

    def reload_library(self) -> None:
        """Re-read the library saved elsewhere, in place: both panels hold this one object."""
        self.items.reload_from_disk()
        self.presets.refresh_gear_combos()

    def _on_presets_added_gear(self) -> None:
        self.items.reload_from_disk()
        self.library_changed.emit()

    def apply_shortcut_tooltips(self) -> None:
        self.presets.apply_btn.setToolTip(tooltip_with_shortcut(_APPLY_TOOLTIP, "metadata_preset_load"))
