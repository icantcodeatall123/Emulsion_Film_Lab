from typing import Optional

from PyQt6.QtCore import QObject, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import QApplication, QMessageBox, QWidget

from negpy.desktop.view.widgets.update_dialog import UpdateDialog, start_update_check
from negpy.kernel.system.i18n import tr
from negpy.kernel.system.updater import UpdateInfo
from negpy.kernel.system.version import get_app_version

# GitHub serves 60 unauthenticated API requests an hour to one address.
CHECK_INTERVAL_MS = 60 * 60 * 1000
# The update window never opens over another dialog or before the main window: it waits this long and tries again.
RETRY_MS = 30 * 1000


class UpdateNotice(QObject):
    """The release check at startup, every hour and on demand.

    A newer release opens the update window by itself, once per version. After Later,
    the toolbar's ⋯ menu leads back to it.
    """

    update_found = pyqtSignal(str)

    def __init__(self, window: QWidget, repo) -> None:
        super().__init__(window)
        self._window = window
        self._repo = repo
        self.update_info: Optional[UpdateInfo] = None
        self._announced = ""
        self._checking = False
        self._report = False
        self._dialog: Optional[UpdateDialog] = None

        self._retry = QTimer(self)
        self._retry.setSingleShot(True)
        self._retry.setInterval(RETRY_MS)
        self._retry.timeout.connect(self._announce)
        self._timer = QTimer(self)
        self._timer.setInterval(CHECK_INTERVAL_MS)
        self._timer.timeout.connect(self._check)
        self._timer.start()
        self._check()

    def _check(self) -> None:
        if self._checking:
            return
        self._checking = True
        start_update_check(self._on_update_checked)

    def _on_update_checked(self, info: Optional[UpdateInfo]) -> None:
        self._checking = False
        report, self._report = self._report, False
        if info is None:
            if report:
                QMessageBox.information(
                    self._window, tr("Check for Updates"), tr("Emulsion Film Lab {value} is up to date.", value=get_app_version())
                )
            return
        self.update_info = info
        self.update_found.emit(info.version)
        if report:
            self._announced = info.version
            self.show_update_dialog()
        else:
            self._announce()

    def _announce(self) -> None:
        """Open the update window for a version it has not opened for yet."""
        info = self.update_info
        if info is None or info.version == self._announced or self._dialog is not None:
            return
        if not self._window.isVisible() or QApplication.activeModalWidget() is not None:
            self._retry.start()
            return
        self._announced = info.version
        self.show_update_dialog()

    def show_update_dialog(self) -> None:
        """Open the update window, or bring it to the front. Silent while no update is known."""
        if self.update_info is None:
            return
        if self._dialog is not None:
            self._dialog.raise_()
            self._dialog.activateWindow()
            return
        self._dialog = UpdateDialog(self.update_info, self._window, repo=self._repo)
        self._dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self._dialog.finished.connect(self._on_dialog_closed)
        self._dialog.open()

    def _on_dialog_closed(self) -> None:
        self._dialog = None

    def check_for_updates(self) -> None:
        """Help's Check for Updates: open the window, or say that this version is current."""
        if self.update_info is not None:
            self.show_update_dialog()
            return
        self._report = True
        self._check()
