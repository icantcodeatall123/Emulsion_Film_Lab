from typing import Sequence

from PyQt6.QtCore import QEvent, QObject, QSize, Qt, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QScrollArea, QStackedWidget, QVBoxLayout, QWidget

from negpy.desktop.view.styles.templates import SCROLL_BAR_WIDTH
from negpy.desktop.view.styles.theme import THEME
from negpy.desktop.view.widgets.overflow_bar import TAB_STRIP_HEIGHT, OverflowBar
from negpy.desktop.view.widgets.panel_tab import PanelTab
from negpy.desktop.view.widgets.sliders import align_slider_columns


class _PageScroll(QScrollArea):
    """Never narrower than its page, so a narrow panel cannot cut off the cards' right edge."""

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        hint = super().minimumSizeHint()
        page = self.widget()
        if page is None:
            return hint
        width = page.minimumSizeHint().width() + self.verticalScrollBar().sizeHint().width() + 2 * self.frameWidth()
        return QSize(max(hint.width(), width), hint.height())

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
        # A card shown or hidden changes the page's minimum width, which the panel must read again.
        if obj is self.widget() and event.type() == QEvent.Type.LayoutRequest:
            self.updateGeometry()
        return super().eventFilter(obj, event)


def page_scroll(page: QWidget) -> QScrollArea:
    """A panel page in a scroll area whose bar always keeps its gutter: a page that fits shows an
    empty track, so card edges stay put from tab to tab."""
    scroll = _PageScroll()
    scroll.setWidgetResizable(True)
    scroll.setWidget(page)
    scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    bar = scroll.verticalScrollBar()

    def sync(_low: int, high: int) -> None:
        idle = high <= 0
        if bar.property("idle") != idle:
            bar.setProperty("idle", idle)
            bar.style().unpolish(bar)
            bar.style().polish(bar)

    bar.rangeChanged.connect(sync)
    sync(0, bar.maximum())
    return scroll


def above_pages(widget: QWidget) -> QHBoxLayout:
    """A row for a widget that sits over scrolling pages: it ends where their cards end, inboard of the scroll bar."""
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, SCROLL_BAR_WIDTH, 0)
    row.addWidget(widget)
    return row


def tab_page(*widgets: QWidget) -> QWidget:
    """A sub-tab's page: the widgets in a column, top-aligned."""
    page = QWidget()
    layout = QVBoxLayout(page)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(THEME.space_lg)
    for widget in widgets:
        layout.addWidget(widget)
    layout.addStretch()
    return page


class SubTabs(QWidget):
    """A tab's own strip of sub-tabs over a stack of scrolling pages, the Frame tab's look: named
    tabs first, then icon-only ones. The tab in front is kept under setting."""

    current_changed = pyqtSignal(str)

    def __init__(self, repo, setting: str, pages: Sequence[tuple[str, str, str, QWidget]], icon_only: Sequence[str] = ()):
        super().__init__()
        self._repo = repo
        self._setting = setting
        names = [title for key, title, _icon, _page in pages if key not in icon_only]
        self.bar = OverflowBar(height=TAB_STRIP_HEIGHT, min_item=PanelTab.min_width(names))
        self.stack = QStackedWidget()
        self.stack.setContentsMargins(0, THEME.space_md, 0, 0)
        self.keys: list[str] = []
        self.buttons: list[PanelTab] = []
        for i, (key, title, icon, page) in enumerate(pages):
            btn = PanelTab(icon, title, icon_only=key in icon_only)
            btn.setToolTip(title)
            btn.clicked.connect(lambda _checked=False, idx=i: self.switch(idx))
            self.bar.add_button(btn)
            # One label column for the whole page, not one per card.
            align_slider_columns(page)
            self.stack.addWidget(page_scroll(page))
            self.keys.append(key)
            self.buttons.append(btn)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(THEME.space_sm)
        layout.addLayout(above_pages(self.bar))
        layout.addWidget(self.stack, 1)

        saved = repo.get_global_setting(setting, self.keys[0])
        self._current = self.keys.index(saved) if saved in self.keys else 0
        self.switch(self._current)

    def switch(self, index: int) -> None:
        self._current = index
        self._repo.save_global_setting(self._setting, self.keys[index])
        self.stack.setCurrentIndex(index)
        for i, btn in enumerate(self.buttons):
            btn.setChecked(i == index)
        self.current_changed.emit(self.keys[index])

    def show_tab(self, key: str) -> None:
        self.switch(self.keys.index(key))

    def current_key(self) -> str:
        return self.keys[self._current]

    def button(self, key: str) -> PanelTab:
        return self.buttons[self.keys.index(key)]
