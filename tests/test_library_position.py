"""Where the Library shows: the first tab of the Controls panel, or a panel of its own on the left."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QMainWindow

from conftest import FakeController, FakeRepo
from negpy.desktop.view.sidebar.right_panel import LIBRARY_LEFT, LIBRARY_POSITION_KEY, RightPanel, saved_group_key
from negpy.desktop.view.widgets.panel_tab import PanelTab
from negpy.desktop.view.widgets.preferences_dialog import PreferencesDialog


def test_by_default_the_library_is_the_first_tab():
    panel = RightPanel(FakeController(FakeRepo()))

    assert panel._group_keys[0] == "library"
    assert not panel.library_on_left
    assert panel.group_stack.isAncestorOf(panel.library_page)


def test_on_the_left_the_library_leaves_the_tab_bar_for_a_dock():
    panel = RightPanel(FakeController(FakeRepo(**{LIBRARY_POSITION_KEY: LIBRARY_LEFT})))

    assert panel.library_on_left
    assert panel._group_keys == ["roll", "frame", "metadata", "export", "scan", "inventory"]
    assert not panel.isAncestorOf(panel.library_page)
    assert panel.library_page.isAncestorOf(panel.library_tree)
    assert saved_group_key("library", panel._group_keys) == "roll"

    host = QMainWindow()
    host.setCentralWidget(panel)
    from negpy.desktop.view.widgets.pinnable_dock import PinnableDockWidget

    dock = PinnableDockWidget("Library", host, pin_tooltip="Dock", on_pin=lambda: None)
    dock.setWidget(panel.library_page)
    host.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, dock)
    assert host.dockWidgetArea(dock) == Qt.DockWidgetArea.LeftDockWidgetArea


def test_every_main_tab_takes_an_equal_share_of_the_bar():
    panel = RightPanel(FakeController(FakeRepo()))
    bar = panel.group_switcher
    panel.resize(bar.sizeHint().width(), 900)
    panel.show()
    QApplication.processEvents()

    assert bar.width() == bar.sizeHint().width()
    assert bar._hidden == []
    assert all(btn._stacked and not btn._icon_only for btn in panel._group_buttons)
    widths = {btn.width() for btn in panel._group_buttons}
    assert max(widths) - min(widths) <= 1
    assert min(widths) >= PanelTab.min_width([btn.text() for btn in panel._group_buttons], stacked=True)


def test_preferences_saves_the_position_and_asks_for_a_restart():
    repo = FakeRepo()
    dialog = PreferencesDialog(FakeController(repo), None, pinned_keys=set())
    assert dialog.library_choice.currentData() == "controls"

    dialog.library_choice.setCurrentIndex(dialog.library_choice.findData(LIBRARY_LEFT))

    assert repo.get_global_setting(LIBRARY_POSITION_KEY) == LIBRARY_LEFT
    assert not dialog._restart_hint.isHidden()
    reopened = PreferencesDialog(FakeController(repo), None, pinned_keys=set())
    assert reopened.library_choice.currentData() == LIBRARY_LEFT
