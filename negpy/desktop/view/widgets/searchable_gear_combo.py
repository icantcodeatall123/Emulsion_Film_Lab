"""Searchable gear picker — a line edit with a QCompleter dropdown.

Deliberately **not** a ``QComboBox``: editable combos constantly re-sync their
line-edit text to the current index (on focus-out, popup close, ``setCurrentIndex``),
which fought every attempt to keep search text / cleared state stable.

The popup is a :class:`QCompleter`, *not* a hand-rolled ``Qt.Popup`` window. A
``Qt.Popup`` grabs the keyboard when shown, so after the first keystroke typing
went to the popup instead of the field. ``QCompleter`` is built for this: its popup
leaves keyboard focus on the line edit, and handles Up/Down/Enter/positioning.

Single source of truth:
- ``_selected_id`` is the committed selection (``""`` means no selection).
- the :class:`QLineEdit` owns the visible text; nothing rewrites it behind the
  user's back, so clearing, re-searching and re-selecting all behave. An empty
  field *is* "no selection" — clearing the text and leaving the field removes the
  choice, so there is no separate "— None —" row.

A gear catalog list (``set_gear_catalog``) also holds captions, a rule and the Add Custom… row.
Captions and rules frame the full list only; a search shows the matching items and Add Custom….

Contract used by callers:
- ``selection_changed(str)`` — emitted only on a genuine user commit (never on
  programmatic ``set_gear_items`` / ``set_labeled_items`` / ``set_gear_catalog`` / ``set_selected_id``).
- ``add_custom_requested()`` — the Add Custom… row was picked; the selection is unchanged.
- ``selected_id()`` / ``set_selected_id()`` / ``pick()`` / ``set_gear_items()`` /
  ``set_labeled_items()`` / ``set_gear_catalog()`` / ``is_editing()``.
"""

from __future__ import annotations

from negpy.kernel.system.i18n import tr

from typing import Any, Callable, Optional, Sequence

import qtawesome as qta
from PyQt6.QtCore import QEvent, QModelIndex, QRect, QRectF, QSize, QSortFilterProxyModel, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPen, QStandardItem, QStandardItemModel
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QCompleter,
    QHBoxLayout,
    QItemDelegate,
    QLineEdit,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QToolButton,
    QWidget,
)

from negpy.desktop.view.styles.templates import HEADER_BUTTON_SIZE, default_button_height
from negpy.desktop.view.styles.theme import THEME
from negpy.features.metadata.gear_logic import ROW_ACTION, ROW_HEADER, ROW_ITEM, ROW_SEPARATOR, GearRow, gear_picker_rows, gear_search_text
from negpy.services.assets.gear import GearRecents


_NONE_LABEL = tr("— None —")

_ID_ROLE = Qt.ItemDataRole.UserRole
_SEARCH_ROLE = Qt.ItemDataRole.UserRole + 1
KIND_ROLE = Qt.ItemDataRole.UserRole + 2
_ACTION_ROLE = Qt.ItemDataRole.UserRole + 3

# Rows in view before the list scrolls, as many as a StepCombo list shows.
_VISIBLE_ROWS = 10


def _paint_caption(painter, option, text: str) -> None:
    """A group caption in the look of StepCombo's header rows."""
    font = QFont(option.font)
    font.setPixelSize(THEME.font_size_small)
    font.setWeight(QFont.Weight.DemiBold)
    painter.save()
    painter.setFont(font)
    painter.setPen(QColor(THEME.text_hint))
    painter.drawText(QRectF(option.rect).adjusted(THEME.space_xl, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, text)
    painter.restore()


def _paint_rule(painter, option) -> None:
    """A rule in the look of StepCombo's separator rows."""
    y = option.rect.center().y()
    painter.save()
    painter.setPen(QPen(QColor(THEME.border_color), 1))
    painter.drawLine(option.rect.left() + THEME.space_lg, y, option.rect.right() - THEME.space_lg, y)
    painter.restore()


def _rule_size(size: QSize) -> QSize:
    return QSize(size.width(), 2 * THEME.space_sm + 1)


class _PopupRowDelegate(QItemDelegate):
    """The completer popup's rows: an item as QCompleter draws it, a caption and a rule as StepCombo draws them."""

    def __init__(self, view: QAbstractItemView) -> None:
        super().__init__(view)
        self._view = view

    def sizeHint(self, option, index) -> QSize:  # noqa: N802
        size = super().sizeHint(option, index)
        return _rule_size(size) if index.data(KIND_ROLE) == ROW_SEPARATOR else size

    def paint(self, painter, option, index) -> None:
        kind = index.data(KIND_ROLE)
        if kind == ROW_HEADER:
            _paint_caption(painter, option, index.data() or "")
            return
        if kind == ROW_SEPARATOR:
            _paint_rule(painter, option)
            return
        opt = QStyleOptionViewItem(option)
        opt.showDecorationSelected = True
        if self._view.currentIndex() == index:
            opt.state |= QStyle.StateFlag.State_HasFocus
        super().paint(painter, opt, index)


class GearListDelegate(QStyledItemDelegate):
    """A gear QListWidget's rows: an item in the list's own look, a row whose KIND_ROLE is ROW_HEADER as a caption."""

    def paint(self, painter, option, index) -> None:
        if index.data(KIND_ROLE) == ROW_HEADER:
            _paint_caption(painter, option, index.data() or "")
            return
        super().paint(painter, option, index)


class _GearFilterProxy(QSortFilterProxyModel):
    """Filters rows by a hidden search string."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._query = ""

    def set_query(self, query: str) -> None:
        needle = (query or "").strip().casefold()
        if needle == self._query:
            return
        self._query = needle
        self.invalidateFilter()

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:  # noqa: N802
        if not self._query:
            return True
        model = self.sourceModel()
        if model is None:
            return True
        index = model.index(source_row, 0, source_parent)
        kind = model.data(index, KIND_ROLE) or ROW_ITEM
        if kind != ROW_ITEM:
            return kind == ROW_ACTION
        search_text = model.data(index, _SEARCH_ROLE) or ""
        return self._query in search_text


class SearchableGearCombo(QWidget):
    """Line-edit gear picker with a type-to-filter completer dropdown."""

    selection_changed = pyqtSignal(str)
    add_custom_requested = pyqtSignal()

    def __init__(
        self,
        *,
        none_label: str = _NONE_LABEL,
        placeholder: str = tr("Search…"),
        parent=None,
    ) -> None:
        super().__init__(parent)
        # One dropdown face around the text field and its chevron (QWidget#gear_combo).
        self.setObjectName("gear_combo")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(default_button_height())
        self._none_label = none_label
        self._entries: list[tuple[str, str, str]] = []  # the item rows: (label, id, search_text)
        self._selected_id = ""
        self._updating = False
        # (category, items, repo) of a catalog list, which rebuilds when its recent picks change.
        self._catalog: Optional[tuple[str, Sequence, Any]] = None
        self._recent: tuple[str, ...] = ()

        self._line = QLineEdit(self)
        self._line.setPlaceholderText(placeholder)
        self._line.textEdited.connect(self._on_text_edited)
        self._line.editingFinished.connect(self._on_editing_finished)
        self._line.installEventFilter(self)
        self._line.addAction(qta.icon("mdi6.magnify", color=THEME.text_secondary), QLineEdit.ActionPosition.LeadingPosition)

        self._arrow = QToolButton(self)
        self._arrow.setIcon(qta.icon("mdi6.chevron-down", color=THEME.text_secondary, color_disabled=THEME.text_muted))
        self._arrow.setIconSize(QSize(THEME.font_size_small, THEME.font_size_small))
        self._arrow.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._arrow.setCursor(Qt.CursorShape.ArrowCursor)
        self._arrow.setFixedWidth(HEADER_BUTTON_SIZE)
        self._arrow.clicked.connect(self._toggle_popup)
        self._arrow.setObjectName("gear_combo_arrow")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(1, 1, THEME.space_sm, 1)
        layout.setSpacing(0)
        layout.addWidget(self._line, 1)
        layout.addWidget(self._arrow)

        self._model = QStandardItemModel(self)
        self._proxy = _GearFilterProxy(self)
        self._proxy.setSourceModel(self._model)

        self._completer = QCompleter(self._proxy, self)
        self._completer.setCompletionMode(QCompleter.CompletionMode.UnfilteredPopupCompletion)
        self._completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._completer.setCompletionColumn(0)
        self._completer.setCompletionRole(Qt.ItemDataRole.DisplayRole)
        self._completer.setMaxVisibleItems(_VISIBLE_ROWS)
        self._completer.setWidget(self._line)
        self._completer.activated[QModelIndex].connect(self._on_completer_activated)
        popup = self._completer.popup()
        popup.setObjectName("gear_combo_popup")
        # Held here: QCompleter made the popup in C++, so nothing else keeps the delegate's Python side alive.
        self._popup_delegate = _PopupRowDelegate(popup)
        popup.setItemDelegate(self._popup_delegate)
        # A recipe's name ends in what tells it from its neighbors: the dilution and the EI.
        popup.setTextElideMode(Qt.TextElideMode.ElideMiddle)

        self._load_entries([])

    # ── public API ───────────────────────────────────────────────────────
    def set_gear_items(
        self,
        items: Sequence,
        selected_id: str,
        label_fn: Callable,
    ) -> None:
        """Replace list contents and selection from gear dataclasses."""
        entries: list[tuple[str, str, str]] = []
        for item in items:
            item_id = getattr(item, "id", "") or ""
            entries.append((label_fn(item), item_id, gear_search_text(item)))
        self._catalog = None
        self._selected_id = selected_id or ""
        self._load_entries(entries)

    def set_labeled_items(
        self,
        entries: Sequence[tuple[str, str]],
        selected_id: str,
        search_fn: Optional[Callable[[str, str], str]] = None,
    ) -> None:
        """Set (label, id) pairs — search text defaults to the label lowercased."""
        fn = search_fn or (lambda label, _item_id: label.casefold())
        built = [(label, item_id, fn(label, item_id).casefold()) for label, item_id in entries]
        self._catalog = None
        self._selected_id = selected_id or ""
        self._load_entries(built)

    def set_gear_catalog(self, category: str, items: Sequence, selected_id: str, *, repo=None) -> None:
        """Every item of one gear category, built-in and the user's own, under the category's recent picks
        (read from `repo`), and Add Custom… last. A pick joins the recent picks. An id `items` does not hold
        selects nothing, so leaving the field never clears a link it cannot show."""
        self._catalog = (category, items, repo)
        self._recent = tuple(GearRecents.load(repo, category))
        held = selected_id and any(getattr(item, "id", "") == selected_id for item in items)
        self._selected_id = selected_id if held else ""
        self._load_rows(gear_picker_rows(category, items, self._recent))

    def selected_id(self) -> str:
        return self._selected_id

    def set_selected_id(self, item_id: str) -> None:
        self._selected_id = item_id or ""
        self._proxy.set_query("")
        self._show_selected_text()

    def pick(self, item_id: str) -> None:
        """Commit `item_id` as the user's own pick: it emits selection_changed when the selection changes."""
        self._commit_id(item_id)

    def is_editing(self) -> bool:
        """True while the field has focus and shows something other than the committed label."""
        if not self._line.hasFocus():
            return False
        return self._line.text() != self._committed_text()

    def line_edit(self) -> QLineEdit:
        return self._line

    def setToolTip(self, text: str) -> None:  # noqa: N802
        super().setToolTip(text)
        self._line.setToolTip(text)

    # ── model construction ───────────────────────────────────────────────
    def _load_entries(self, entries: Sequence[tuple[str, str, str]]) -> None:
        self._load_rows([GearRow(ROW_ITEM, label, item_id, search) for label, item_id, search in entries])

    def _load_rows(self, rows: Sequence[GearRow]) -> None:
        self._entries = [(row.label, row.item_id, row.search.casefold()) for row in rows if row.kind == ROW_ITEM]
        self._model.clear()
        for row in rows:
            item = QStandardItem(row.label)
            item.setEditable(False)
            item.setData(row.kind, KIND_ROLE)
            if row.kind == ROW_ITEM:
                item.setData(row.item_id, _ID_ROLE)
                item.setData(row.search.casefold(), _SEARCH_ROLE)
                item.setToolTip(row.label)
            elif row.kind == ROW_ACTION:
                item.setData(row.item_id, _ACTION_ROLE)
                item.setIcon(qta.icon("mdi6.plus", color=THEME.text_secondary))
            else:
                item.setFlags(Qt.ItemFlag.NoItemFlags)
            self._model.appendRow(item)
        self._proxy.set_query("")
        self._show_selected_text()

    def _sync_recent(self) -> None:
        """Rebuild a catalog list whose recent picks changed since it was built, by a pick here or in another picker."""
        if self._catalog is None:
            return
        category, items, repo = self._catalog
        if repo is None:
            return
        recent = tuple(GearRecents.load(repo, category))
        if recent != self._recent:
            self._recent = recent
            self._load_rows(gear_picker_rows(category, items, recent))

    def _label_for_id(self, item_id: str) -> str:
        target = item_id or ""
        for label, entry_id, _search in self._entries:
            if entry_id == target:
                return label
        return ""

    def _committed_text(self) -> str:
        return self._label_for_id(self._selected_id) if self._selected_id else ""

    def _show_selected_text(self) -> None:
        """Reflect the committed selection in the field (blank => placeholder)."""
        self._updating = True
        try:
            self._line.setText(self._committed_text())
            # A long name shows its start, the maker, rather than its end.
            self._line.setCursorPosition(0)
        finally:
            self._updating = False

    # ── popup ─────────────────────────────────────────────────────────────
    def _popup_visible(self) -> bool:
        popup = self._completer.popup()
        return popup is not None and popup.isVisible()

    def _complete(self) -> None:
        """Open the list under the whole face, wide enough for its longest name, up to the window's width."""
        popup = self._completer.popup()
        content = popup.sizeHintForColumn(0) + popup.verticalScrollBar().sizeHint().width() + 2 * THEME.space_xl
        width = max(self.width(), min(content, self.window().width()))
        self._completer.complete(QRect(-self._line.x(), 0, width, self._line.height()))

    def _toggle_popup(self) -> None:
        if self._popup_visible():
            self._completer.popup().hide()
            return
        self._sync_recent()
        self._proxy.set_query("")
        self._line.setFocus()
        self._line.selectAll()
        self._complete()

    def _id_from_source_index(self, source_index: QModelIndex) -> str:
        item = self._model.itemFromIndex(source_index)
        return (item.data(_ID_ROLE) or "") if item is not None else ""

    def _first_match_id(self) -> Optional[str]:
        """First item row currently passing the filter, if any; captions, rules and actions have no id."""
        for row in range(self._proxy.rowCount()):
            source_index = self._proxy.mapToSource(self._proxy.index(row, 0))
            item_id = self._id_from_source_index(source_index)
            if item_id:
                return item_id
        return None

    def _hide_popup(self) -> None:
        popup = self._completer.popup()
        if popup is not None and popup.isVisible():
            popup.hide()

    def _on_completer_activated(self, index: QModelIndex) -> None:
        if self._updating:
            return
        if index.isValid():
            completion_model = self._completer.completionModel()
            proxy_index = completion_model.mapToSource(index)
            item = self._model.itemFromIndex(self._proxy.mapToSource(proxy_index))
            kind = item.data(KIND_ROLE) if item is not None else ROW_ITEM
            if kind == ROW_ACTION:
                self._request_add_custom()
                return
            if kind != ROW_ITEM:
                return
            self._commit_id((item.data(_ID_ROLE) or "") if item is not None else "")
            return
        self._commit_id("")

    def _request_add_custom(self) -> None:
        """Put the field back on the selection, then ask for a custom item once the popup's own event is done."""
        self._proxy.set_query("")
        self._hide_popup()
        self._show_selected_text()
        QTimer.singleShot(0, self.add_custom_requested.emit)

    # ── user interaction ─────────────────────────────────────────────────
    def _on_text_edited(self, text: str) -> None:
        if self._updating:
            return
        self._proxy.set_query(text)
        self._complete()

    def _on_editing_finished(self) -> None:
        if not self._popup_visible():
            QTimer.singleShot(0, self._finalize)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        # The collector clears attributes before Qt destroys the field, which still sends FocusOut.
        line = getattr(self, "_line", None)
        if line is not None and watched is line:
            etype = event.type()
            if etype in (QEvent.Type.FocusIn, QEvent.Type.FocusOut):
                # The face, not the borderless field, shows focus; QSS has no :focus-within.
                self.setProperty("focused", etype == QEvent.Type.FocusIn)
                self.style().unpolish(self)
                self.style().polish(self)
            if etype == QEvent.Type.FocusIn:
                self._sync_recent()
                if self._line.text():
                    QTimer.singleShot(0, self._line.selectAll)
            elif etype == QEvent.Type.FocusOut:
                if not self._popup_visible():
                    QTimer.singleShot(0, self._finalize)
            elif etype == QEvent.Type.KeyPress and event.key() in (
                Qt.Key.Key_Return,
                Qt.Key.Key_Enter,
            ):
                # Commit the highlighted or first match ourselves. When the completer popup is showing it
                # emits ``activated`` first and consumes the key, so this runs only when the popup is not
                # intercepting.
                self._commit_on_return()
                return True
        return super().eventFilter(watched, event)

    def _commit_on_return(self) -> None:
        text = self._line.text().strip()
        if not text or text.casefold() == self._none_label.casefold():
            self._commit_id("")
            return
        resolved = self._resolve_label(text)
        if resolved is not None:
            self._commit_id(resolved)
            return
        first = self._first_match_id()
        if first:
            self._commit_id(first)
        else:
            self._show_selected_text()

    def _finalize(self) -> None:
        """Settle the field: commit exact matches, clear on empty, else revert."""
        if self._updating:
            return
        text = self._line.text().strip()
        if not text or text.casefold() == self._none_label.casefold():
            self._commit_id("")
            return
        resolved = self._resolve_label(text)
        if resolved is not None:
            self._commit_id(resolved)
        else:
            self._show_selected_text()  # partial / unknown text reverts to selection

    def _resolve_label(self, text: str) -> Optional[str]:
        """The item a typed label names; the committed one when two items share the label (a built-in and its copy)."""
        needle = text.casefold()
        if needle == self._none_label.casefold():
            return ""
        matches = [item_id for label, item_id, _search in self._entries if label.casefold() == needle]
        if self._selected_id in matches:
            return self._selected_id
        return matches[0] if matches else None

    def _commit_id(self, item_id: str) -> None:
        new_id = item_id or ""
        changed = new_id != self._selected_id
        self._selected_id = new_id
        self._proxy.set_query("")
        self._hide_popup()
        self._show_selected_text()
        if changed and not self.signalsBlocked():
            if self._catalog is not None and new_id:
                GearRecents.remember(self._catalog[2], self._catalog[0], new_id)
            self.selection_changed.emit(new_id)
