"""The Archive sheet field: the file number of a roll's archive sheet, and a second number behind a + button."""

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLineEdit, QWidget

from negpy.desktop.view.styles.templates import default_button_height, icon_button, wrap_tooltip
from negpy.desktop.view.styles.theme import THEME
from negpy.features.metadata.models import join_archive_sheets, split_archive_sheets
from negpy.kernel.system.i18n import tr


class ArchiveSheetField(QWidget):
    """One archive_sheet value in one or two fields. The second field shows while it holds a
    number or the + button opened it; the + button shows while the second field is hidden."""

    edited = pyqtSignal()  # the user typed in either field

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._opened = False
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        # The gap a field_row in a card keeps between a field and its button.
        row.setSpacing(THEME.space_md)

        self.first_edit = QLineEdit()
        self.first_edit.setPlaceholderText(tr("e.g. A-0123"))
        self.first_edit.setToolTip(wrap_tooltip(tr("The file number of the sleeve page that holds this roll in your negative archive.")))
        self.second_edit = QLineEdit()
        self.second_edit.setPlaceholderText(tr("Second sheet"))
        self.second_edit.setToolTip(wrap_tooltip(tr("The file number of a second sleeve page, for a roll that fills more than one.")))
        self.add_btn = icon_button("mdi6.plus", tr("Add a second archive sheet"))
        for edit in (self.first_edit, self.second_edit):
            edit.setFixedHeight(default_button_height())

        row.addWidget(self.first_edit, 1)
        row.addWidget(self.second_edit, 1)
        row.addWidget(self.add_btn)
        self._show_second(False)

        self.add_btn.clicked.connect(self._open_second)
        self.first_edit.textEdited.connect(lambda _text: self.edited.emit())
        self.second_edit.textEdited.connect(lambda _text: self.edited.emit())
        self.second_edit.editingFinished.connect(self._close_empty_second)

    def value(self) -> str:
        return join_archive_sheets(self.first_edit.text(), self.second_edit.text())

    def set_value(self, value: str) -> None:
        first, second = (*split_archive_sheets(value), "", "")[:2]
        self.first_edit.setText(first)
        self.second_edit.setText(second)
        self._show_second(bool(second) or self._opened)

    def collapse(self) -> None:
        """Forget that the + button opened the second field: empty, it hides again."""
        self._opened = False
        self._show_second(bool(self.second_edit.text().strip()))

    def second_shown(self) -> bool:
        return not self.second_edit.isHidden()

    def _open_second(self) -> None:
        self._opened = True
        self._show_second(True)
        self.second_edit.setFocus()

    def _close_empty_second(self) -> None:
        if not self.second_edit.text().strip():
            self.collapse()

    def _show_second(self, shown: bool) -> None:
        self.second_edit.setVisible(shown)
        self.add_btn.setVisible(not shown)
