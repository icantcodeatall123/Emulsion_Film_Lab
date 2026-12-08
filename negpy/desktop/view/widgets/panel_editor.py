"""Edit Panels: the user takes a card, a tool or a setting out of the right panel, and brings it back.

A removed item is hidden, not unbuilt: the panel's own code still shows and hides it by mode, and the
guard here hides it again each time. While editing, every removed item shows in its place under a
scrim, so the user finds it where it was."""

import re
from dataclasses import dataclass
from typing import Callable

import qtawesome as qta
from PyQt6.QtCore import QEvent, QObject, QPoint, QRect, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import (
    QAbstractButton,
    QAbstractScrollArea,
    QAbstractSlider,
    QAbstractSpinBox,
    QBoxLayout,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QProgressBar,
    QSplitter,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from negpy.desktop.view.styles.templates import HEADER_HEIGHT, FieldLabel, with_alpha
from negpy.desktop.view.styles.theme import THEME
from negpy.desktop.view.widgets.collapsible import CollapsibleSection
from negpy.desktop.view.widgets.popups import show_below
from negpy.desktop.view.widgets.segmented_choice import SegmentedChoice
from negpy.desktop.view.widgets.sliders import CompactSlider
from negpy.kernel.system.i18n import tr

REMOVED_ITEMS_KEY = "removed_panel_items"

_BOX = 16
_GLYPH = 10
_SCRIM_ALPHA = 190
_TAG = re.compile(r"<[^>]+>")

# A widget the user sees as one tool or setting, whatever it holds inside.
_CONTROLS = (
    QAbstractButton,
    QLabel,
    QLineEdit,
    QComboBox,
    QAbstractSpinBox,
    QAbstractSlider,
    QAbstractScrollArea,
    QProgressBar,
    QStackedWidget,
    QTabWidget,
    QSplitter,
    CompactSlider,
    SegmentedChoice,
    CollapsibleSection,
)


@dataclass(frozen=True)
class PanelItem:
    """A card, or one row of a card: the widgets that go and come back together."""

    item_id: str
    name: str
    widgets: tuple[QWidget, ...]
    card: bool = False


def _layout_widgets(layout: QLayout) -> list[QWidget]:
    """Every widget a layout places, through its nested layouts."""
    found: list[QWidget] = []
    for i in range(layout.count()):
        item = layout.itemAt(i)
        if item.widget() is not None:
            found.append(item.widget())
        elif item.layout() is not None:
            found.extend(_layout_widgets(item.layout()))
    return found


def _is_container(widget: QWidget) -> bool:
    """A widget that only stacks or lines up other rows: its rows are the items, not the widget."""
    inner = QWidget.layout(widget)
    if inner is None or isinstance(widget, _CONTROLS):
        return False
    if isinstance(inner, QVBoxLayout):
        return True
    return isinstance(inner, QHBoxLayout) and type(widget) in (QWidget, QFrame)


def _collect_rows(layout: QLayout, rows: list[tuple[QWidget, ...]]) -> None:
    # A labeled field is one item: its label, its field and the buttons on its row.
    if isinstance(layout, QHBoxLayout):
        widgets = _layout_widgets(layout)
        if any(isinstance(w, FieldLabel) for w in widgets):
            rows.append(tuple(widgets))
            return
    if not isinstance(layout, QBoxLayout):
        widgets = _layout_widgets(layout)
        if widgets:
            rows.append(tuple(widgets))
        return
    for i in range(layout.count()):
        item = layout.itemAt(i)
        widget = item.widget()
        if widget is not None:
            if _is_container(widget):
                _collect_rows(QWidget.layout(widget), rows)
            elif not (isinstance(widget, CollapsibleSection) and getattr(widget, "key", "")):
                rows.append((widget,))
        elif item.layout() is not None:
            _collect_rows(item.layout(), rows)


def _attribute_names(section: CollapsibleSection) -> dict[QWidget, str]:
    """The name each widget has on the panel that built it (`cyan_slider`): an id that holds from one start to the next."""
    owners: list[QWidget] = [section, *section.findChildren(QWidget)]
    parent = section.parentWidget()
    while parent is not None:
        owners.append(parent)
        parent = parent.parentWidget()
    names: dict[QWidget, str] = {}
    for owner in owners:
        for name, value in vars(owner).items():
            if isinstance(value, QWidget):
                names.setdefault(value, name.strip("_"))
    return names


def _text(widget: QWidget) -> str:
    """What the user reads on a widget, for a row's name."""
    if isinstance(widget, CompactSlider):
        return widget.label.text()
    if isinstance(widget, SegmentedChoice):
        return " / ".join(widget.choice_text(i) for i in range(widget.count()))
    if isinstance(widget, QLabel):
        return _TAG.sub("", widget.text())
    if isinstance(widget, QAbstractButton) and widget.text().strip():
        return widget.text().strip()
    # A tooltip opens with the control's name: "Paper Black: show the black of real paper".
    return str(getattr(widget, "plain_tooltip", "") or "").split(":")[0]


def section_items(section: CollapsibleSection) -> list[PanelItem]:
    """The rows of a card, in the order the card shows them."""
    rows: list[tuple[QWidget, ...]] = []
    _collect_rows(section.content_layout, rows)
    names = _attribute_names(section)
    items: list[PanelItem] = []
    used: dict[str, int] = {}
    for position, widgets in enumerate(rows):
        attribute = next((names[w] for w in widgets if w in names), "")
        text = " ".join(next((t for w in widgets if (t := _text(w).strip())), "").split())
        slug = attribute or re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_") or f"row{position}"
        used[slug] = used.get(slug, 0) + 1
        if used[slug] > 1:
            slug = f"{slug}#{used[slug]}"
        items.append(PanelItem(f"{section.key}/{slug}", text[:48] or attribute.replace("_", " ").title(), widgets))
    return items


def card_item(section: CollapsibleSection) -> PanelItem:
    return PanelItem(f"card:{section.key}", section._title_text, (section,), card=True)


class _Guard(QObject):
    """Holds removed widgets hidden. The panel's own code shows a widget when a mode brings it in;
    outside edit mode the guard hides it again in the same call, so it never paints."""

    def __init__(self, parent: QObject) -> None:
        super().__init__(parent)
        self._held: set[QWidget] = set()
        self._editing = False

    def hold(self, widget: QWidget) -> None:
        if widget in self._held:
            return
        self._held.add(widget)
        widget.installEventFilter(self)
        if not self._editing:
            widget.hide()

    def release(self, widget: QWidget) -> None:
        if widget in self._held:
            self._held.discard(widget)
            widget.removeEventFilter(self)
            widget.show()

    def set_editing(self, editing: bool) -> None:
        self._editing = editing
        for widget in self._held:
            widget.setVisible(editing)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.ShowToParent and not self._editing and obj in self._held:
            obj.hide()
        return False


class _CardOverlay(QWidget):
    """Over one card while editing: a box beside the card's header and beside each row. × takes the
    item out, + brings it back, and a removed item sits under a scrim. Nothing under it takes a click."""

    def __init__(self, section: CollapsibleSection, editor: "PanelEditor") -> None:
        super().__init__(section)
        self._section = section
        self._editor = editor
        self._hover = ""
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        section.installEventFilter(self)
        self._fit()
        self.show()

    def _fit(self) -> None:
        self.setGeometry(self._section.rect())
        self.raise_()
        self.update()

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if event.type() in (QEvent.Type.Resize, QEvent.Type.LayoutRequest):
            self._fit()
        return False

    def _area(self, item: PanelItem) -> QRect:
        """The item's place in the card; empty while the mode or a folded card keeps it out of view."""
        area = QRect()
        for widget in item.widgets:
            if widget.isVisibleTo(self._section) or widget is self._section:
                area = area.united(QRect(widget.mapTo(self._section, QPoint(0, 0)), widget.size()))
        return area

    def _boxes(self) -> list[tuple[QRect, QRect, PanelItem]]:
        """(box, area, item) for the card and for each row in view."""
        card = card_item(self._section)
        gutter = (THEME.space_2xl - _BOX) // 2
        boxes = [(QRect(gutter, (HEADER_HEIGHT - _BOX) // 2, _BOX, _BOX), self.rect(), card)]
        if self._editor.is_removed(card.item_id):
            return boxes
        for item in self._editor.items(self._section):
            area = self._area(item)
            if not area.isEmpty():
                box = QRect(max(gutter, area.left() - _BOX - gutter), area.center().y() - _BOX // 2, _BOX, _BOX)
                boxes.append((box, area, item))
        return boxes

    def _box_at(self, pos: QPoint):
        return next(((box, item) for box, _area, item in self._boxes() if box.contains(pos)), None)

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        boxes = self._boxes()
        scrim = with_alpha(THEME.bg_panel, _SCRIM_ALPHA)
        for _box, area, item in boxes:
            if self._editor.is_removed(item.item_id):
                p.fillRect(area, scrim)
        for box, _area, item in boxes:
            removed = self._editor.is_removed(item.item_id)
            hover = self._hover == item.item_id
            if removed:
                fill, edge, ink = (THEME.bg_primary_hover if hover else THEME.bg_primary), THEME.bg_primary, THEME.text_on_primary
            else:
                fill, edge, ink = (THEME.bg_checked_hover if hover else THEME.bg_button), THEME.border_checked_hover, THEME.text_primary
            p.setPen(QPen(QColor(edge), 1))
            p.setBrush(QColor(fill))
            p.drawRect(box.adjusted(0, 0, -1, -1))
            glyph = qta.icon("mdi6.plus" if removed else "mdi6.close", color=ink).pixmap(_GLYPH, _GLYPH)
            p.drawPixmap(box.center().x() - _GLYPH // 2 + 1, box.center().y() - _GLYPH // 2 + 1, glyph)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        hit = self._box_at(event.position().toPoint())
        hover = hit[1].item_id if hit else ""
        if hover != self._hover:
            self._hover = hover
            self.setCursor(Qt.CursorShape.PointingHandCursor if hover else Qt.CursorShape.ArrowCursor)
            self.update()

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = ""
        self.update()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        hit = self._box_at(event.position().toPoint())
        if hit and event.button() == Qt.MouseButton.LeftButton:
            self._editor.toggle(hit[1])
        event.accept()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        event.accept()

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        event.accept()

    def event(self, e) -> bool:
        if e.type() == QEvent.Type.ToolTip:
            hit = self._box_at(e.pos())
            if hit:
                box, item = hit
                text = (
                    tr("Bring back {name}", name=item.name)
                    if self._editor.is_removed(item.item_id)
                    else tr("Remove {name}", name=item.name)
                )
                show_below(self, text, box)
            return True
        return super().event(e)


class PanelEditor(QObject):
    """The removed items of one panel: kept under REMOVED_ITEMS_KEY, held hidden, and edited in place."""

    editing_changed = pyqtSignal(bool)

    def __init__(self, panel: QWidget, repo, resync: Callable[[], None]) -> None:
        """*resync* runs the panel's own show and hide rules again, after an item comes back into view."""
        super().__init__(panel)
        self._panel = panel
        self._repo = repo
        self._resync = resync
        saved = repo.get_global_setting(REMOVED_ITEMS_KEY, []) if repo is not None else []
        self._removed: set[str] = {str(v) for v in saved} if isinstance(saved, (list, tuple, set)) else set()
        self._guard = _Guard(self)
        self._overlays: list[_CardOverlay] = []
        self._items: dict[CollapsibleSection, list[PanelItem]] = {}
        self._editing = False

    def sections(self) -> list[CollapsibleSection]:
        """Every card of the panel that has a key, so its place in the saved list holds."""
        return [s for s in self._panel.findChildren(CollapsibleSection) if getattr(s, "key", "")]

    def items(self, section: CollapsibleSection) -> list[PanelItem]:
        if section not in self._items:
            self._items[section] = section_items(section)
        return self._items[section]

    def is_removed(self, item_id: str) -> bool:
        return item_id in self._removed

    def is_editing(self) -> bool:
        return self._editing

    def removed_ids(self) -> set[str]:
        return set(self._removed)

    def apply_saved(self) -> None:
        """Hide what the user removed in an earlier session."""
        if not self._removed:
            return
        for section in self.sections():
            for item in (card_item(section), *self.items(section)):
                if item.item_id in self._removed:
                    for widget in item.widgets:
                        self._guard.hold(widget)

    def toggle(self, item: PanelItem) -> None:
        """Take *item* out, or bring it back."""
        if item.item_id in self._removed:
            self._removed.discard(item.item_id)
            for widget in item.widgets:
                self._guard.release(widget)
            self._resync()
        else:
            self._removed.add(item.item_id)
            for widget in item.widgets:
                self._guard.hold(widget)
        if self._repo is not None:
            self._repo.save_global_setting(REMOVED_ITEMS_KEY, sorted(self._removed))
        for overlay in self._overlays:
            overlay.update()

    def set_editing(self, editing: bool) -> None:
        if editing == self._editing:
            return
        self._editing = editing
        for overlay in self._overlays:
            overlay._section.removeEventFilter(overlay)
            overlay.deleteLater()
        self._overlays = []
        self._guard.set_editing(editing)
        if editing:
            self._items.clear()
            # The panel's rules settle which removed items the open frame's mode has room for.
            self._resync()
            self._overlays = [_CardOverlay(section, self) for section in self.sections()]
        self.editing_changed.emit(editing)
