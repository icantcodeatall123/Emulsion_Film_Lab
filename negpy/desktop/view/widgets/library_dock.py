"""The Library in a panel of its own on the left of the window. Folded, the panel hides; the
Library button on the canvas bar opens it again."""

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QWidget

from negpy.desktop.view.shortcut_registry import tooltip_with_shortcut
from negpy.desktop.view.widgets.collapsible import CollapsibleSection
from negpy.kernel.system.i18n import tr

_COLLAPSE_TIP = tr("Hide the Library panel")


class LibraryDockContent(QWidget):
    """The Library card, with a header button that hides the panel."""

    collapse_requested = pyqtSignal()

    def __init__(self, page: CollapsibleSection, parent=None):
        super().__init__(parent)
        self.page = page
        self.collapse_btn = page.add_header_button("mdi6.chevron-double-left", _COLLAPSE_TIP)
        self.collapse_btn.clicked.connect(self.collapse_requested.emit)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(page, 1)
        self.apply_shortcut_tooltips()

    def apply_shortcut_tooltips(self) -> None:
        self.collapse_btn.setToolTip(tooltip_with_shortcut(_COLLAPSE_TIP, "toggle_library_panel"))
