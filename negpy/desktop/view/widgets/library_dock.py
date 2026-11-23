"""The Library in a panel of its own on the left of the window, which folds to a thin strip."""

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from negpy.desktop.view.shortcut_registry import tooltip_with_shortcut
from negpy.desktop.view.styles.templates import ICON_BUTTON_WIDTH, icon_button
from negpy.desktop.view.styles.theme import THEME
from negpy.desktop.view.widgets.collapsible import CollapsibleSection
from negpy.kernel.system.i18n import tr

_EXPAND_TIP = tr("Show the Library panel")
_COLLAPSE_TIP = tr("Fold the Library panel to a thin strip")


class LibraryDockContent(QWidget):
    """The Library card, or in its place a strip with one button that opens it again."""

    expand_requested = pyqtSignal()
    collapse_requested = pyqtSignal()

    def __init__(self, page: CollapsibleSection, parent=None):
        super().__init__(parent)
        self.page = page
        self.collapse_btn = page.add_header_button("mdi6.chevron-double-left", _COLLAPSE_TIP)
        self.collapse_btn.clicked.connect(self.collapse_requested.emit)

        self.rail = QWidget()
        rail_layout = QVBoxLayout(self.rail)
        rail_layout.setContentsMargins(THEME.space_sm, THEME.space_sm, THEME.space_sm, THEME.space_sm)
        rail_layout.setSpacing(THEME.space_sm)
        self.expand_btn = icon_button("mdi6.bookshelf", _EXPAND_TIP)
        self.expand_btn.clicked.connect(self.expand_requested.emit)
        rail_layout.addWidget(self.expand_btn)
        rail_layout.addStretch(1)
        self.rail.setFixedWidth(self.rail_width())
        self.rail.hide()

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(page, 1)
        layout.addWidget(self.rail)
        self.apply_shortcut_tooltips()

    @staticmethod
    def rail_width() -> int:
        return ICON_BUTTON_WIDTH + 2 * THEME.space_sm

    def is_expanded(self) -> bool:
        return not self.page.isHidden()

    def set_expanded(self, expanded: bool) -> None:
        self.page.setVisible(expanded)
        self.rail.setVisible(not expanded)

    def apply_shortcut_tooltips(self) -> None:
        self.expand_btn.setToolTip(tooltip_with_shortcut(_EXPAND_TIP, "show_library"))
        self.collapse_btn.setToolTip(tooltip_with_shortcut(_COLLAPSE_TIP, "toggle_library_panel"))
