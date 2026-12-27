from PyQt6.QtCore import QSize
from PyQt6.QtWidgets import QWidget

from negpy.desktop.view.widgets.panel_tab import PanelTab

# Every tab strip is one row of this height.
TAB_STRIP_HEIGHT = 44


class OverflowBar(QWidget):
    """The right panel's tab strips: a row of cells that always fits; each tab draws the hairlines round its cell.
    While every name fits, the named tabs share the room evenly, or by their own widths where an even share
    would cut a name, and an icon-only tab keeps its width.
    In a narrower bar, every tab shows only its icon, and all tabs share the room evenly.

    Geometry is placed by hand: a QHBoxLayout's minimum is the sum of its children's hints, so the
    names would set the panel's floor."""

    def __init__(self, *, height: int = TAB_STRIP_HEIGHT, min_item: int = 36, parent=None):
        """*min_item* is the width of a named tab added without its own (PanelTab.min_width)."""
        super().__init__(parent)
        self._height = height
        self._min_item = min_item
        self._items: list[PanelTab] = []
        self._mins: dict[PanelTab, int] = {}
        self._shown: list[bool] = []
        self._compact = False
        self.setFixedHeight(height)

    def add_button(self, btn: PanelTab, min_width: int = 0) -> None:
        """*min_width* is the width at which this tab's name fits; without it, the bar's min_item."""
        btn.setParent(self)
        self._mins[btn] = min_width or self._min_item
        self._items.append(btn)
        self._shown.append(True)

    @property
    def buttons(self) -> list[PanelTab]:
        return list(self._items)

    def set_shown(self, index: int, shown: bool) -> None:
        """Show or hide one tab; a hidden tab takes no room."""
        self._shown[index] = shown
        self._relayout()
        self.updateGeometry()

    def is_shown(self, index: int) -> bool:
        return self._shown[index]

    def is_compact(self) -> bool:
        """True while the tabs show their icons only."""
        return self._compact

    def _visible(self) -> list[PanelTab]:
        return [btn for btn, shown in zip(self._items, self._shown) if shown]

    def _named_width(self, items: list[PanelTab]) -> int:
        """The width at which every name fits."""
        return sum(PanelTab.ICON_ONLY_WIDTH if btn.icon_only else self._mins[btn] for btn in items)

    def minimumSizeHint(self) -> QSize:
        return QSize(len(self._visible()) * PanelTab.ICON_ONLY_WIDTH, self._height)

    def sizeHint(self) -> QSize:
        return QSize(self._named_width(self._visible()), self._height)

    def resizeEvent(self, event) -> None:
        self._relayout()
        super().resizeEvent(event)

    def _relayout(self) -> None:
        items = self._visible()
        avail = self.width()
        self._compact = avail < self._named_width(items)
        own = [0 if self._compact or not btn.icon_only else PanelTab.ICON_ONLY_WIDTH for btn in items]
        room = avail - sum(own)
        share = max(1, own.count(0))
        least = [0 if self._compact or width else self._mins[btn] for btn, width in zip(items, own)]
        if room // share >= max(least, default=0):
            least = [0] * len(items)
        room -= sum(least)
        x = slot = 0
        for btn, width, floor in zip(items, own, least):
            if not width:
                width = floor + room // share + (1 if slot < room % share else 0)
                slot += 1
            btn.set_compact(self._compact)
            btn.set_leading(x == 0)
            btn.setGeometry(x, 0, width, self._height)
            x += width
        for btn, shown in zip(self._items, self._shown):
            btn.setVisible(shown)
