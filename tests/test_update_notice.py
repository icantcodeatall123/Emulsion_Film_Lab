from unittest.mock import MagicMock

import pytest
from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtWidgets import QDialog, QWidget

from negpy.desktop.view import update_notice
from negpy.desktop.view.update_notice import CHECK_INTERVAL_MS, UpdateNotice
from negpy.kernel.system.updater import UpdateInfo


def _update(version: str = "9.9.9") -> UpdateInfo:
    return UpdateInfo(
        version=version,
        notes="## What's new",
        page_url="https://example.test/release",
        asset_name="EmulsionFilmLab-Setup.exe",
        download_url="https://example.test/asset",
        size=1,
    )


class _Window(QObject):
    """Stands in for UpdateDialog: records each window that opens."""

    finished = pyqtSignal(int)
    opened: list = []

    def __init__(self, info, parent, repo=None):
        super().__init__()
        self.info = info

    def setAttribute(self, *_args):  # noqa: N802
        pass

    def open(self):
        _Window.opened.append(self.info.version)

    def raise_(self):
        pass

    def activateWindow(self):  # noqa: N802
        pass


@pytest.fixture
def checks(monkeypatch):
    started = []
    monkeypatch.setattr(update_notice, "start_update_check", started.append)
    return started


@pytest.fixture
def notice(qapp, monkeypatch, checks):
    _Window.opened = []
    monkeypatch.setattr(update_notice, "UpdateDialog", _Window)
    window = QWidget()
    window.show()
    yield UpdateNotice(window, MagicMock())
    window.close()


def test_the_check_runs_at_start_and_every_hour(notice, checks):
    assert len(checks) == 1
    assert notice._timer.isActive() and notice._timer.interval() == CHECK_INTERVAL_MS


def test_nothing_happens_while_the_running_version_is_current(notice):
    seen = []
    notice.update_found.connect(seen.append)

    notice._on_update_checked(None)

    assert notice.update_info is None and seen == [] and _Window.opened == []


def test_a_new_release_opens_the_update_window_by_itself(notice):
    seen = []
    notice.update_found.connect(seen.append)

    notice._on_update_checked(_update())

    assert seen == ["9.9.9"] and _Window.opened == ["9.9.9"]


def test_the_window_opens_once_per_version(notice):
    notice._on_update_checked(_update())
    notice._dialog.finished.emit(QDialog.DialogCode.Rejected)  # Later

    notice._on_update_checked(_update())
    assert _Window.opened == ["9.9.9"]

    notice._on_update_checked(_update("10.0.0"))
    assert _Window.opened == ["9.9.9", "10.0.0"]


def test_the_window_waits_for_another_dialog_to_close(notice, monkeypatch):
    monkeypatch.setattr(update_notice.QApplication, "activeModalWidget", lambda: QWidget())

    notice._on_update_checked(_update())

    assert _Window.opened == [] and notice._retry.isActive()
    monkeypatch.setattr(update_notice.QApplication, "activeModalWidget", lambda: None)
    notice._retry.timeout.emit()
    assert _Window.opened == ["9.9.9"]


def test_the_ellipsis_menu_opens_the_window_again_after_later(notice):
    notice._on_update_checked(_update())
    notice._dialog.finished.emit(QDialog.DialogCode.Rejected)

    notice.check_for_updates()

    assert _Window.opened == ["9.9.9", "9.9.9"]


def test_a_check_by_hand_says_when_this_version_is_current(notice, checks, monkeypatch):
    said = []
    monkeypatch.setattr(update_notice.QMessageBox, "information", lambda *a, **k: said.append(a[2]))
    notice._on_update_checked(None)
    assert said == []

    notice.check_for_updates()
    notice._on_update_checked(None)

    assert len(checks) == 2 and said and "up to date" in said[0]


def test_one_check_runs_at_a_time(notice, checks):
    notice.check_for_updates()
    notice._timer.timeout.emit()

    assert len(checks) == 1
