"""Where the Library shows: the first tab of the Controls panel, or a panel of its own on the left."""

from PyQt6.QtWidgets import QApplication

from conftest import FakeController, FakeRepo
from negpy.desktop.view.sidebar.right_panel import LIBRARY_CONTROLS, LIBRARY_LEFT, LIBRARY_POSITION_KEY, RightPanel, saved_group_key
from negpy.desktop.view.widgets.panel_tab import PanelTab
from negpy.desktop.view.widgets.preferences_dialog import PreferencesDialog


def test_in_the_controls_panel_the_library_is_the_first_tab():
    panel = RightPanel(FakeController(FakeRepo(**{LIBRARY_POSITION_KEY: LIBRARY_CONTROLS})))

    assert panel._group_keys[0] == "library"
    assert not panel.library_on_left
    assert panel.group_stack.isAncestorOf(panel.library_page)


def test_by_default_the_library_leaves_the_tab_bar_for_a_dock_on_the_left():
    panel = RightPanel(FakeController(FakeRepo()))

    assert panel.library_on_left
    assert panel._group_keys == ["roll", "frame", "metadata", "export", "scan", "inventory"]
    assert not panel.isAncestorOf(panel.library_page)
    assert panel.library_page.isAncestorOf(panel.library_tree)
    assert saved_group_key("library", panel._group_keys) == "roll"


def test_every_main_tab_takes_an_equal_share_of_the_bar():
    panel = RightPanel(FakeController(FakeRepo(**{LIBRARY_POSITION_KEY: LIBRARY_CONTROLS})))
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
    assert dialog.library_choice.currentData() == LIBRARY_LEFT

    dialog.library_choice.setCurrentIndex(dialog.library_choice.findData(LIBRARY_CONTROLS))

    assert repo.get_global_setting(LIBRARY_POSITION_KEY) == LIBRARY_CONTROLS
    assert not dialog._restart_hint.isHidden()
    reopened = PreferencesDialog(FakeController(repo), None, pinned_keys=set())
    assert reopened.library_choice.currentData() == LIBRARY_CONTROLS


def test_the_library_dock_folds_to_a_strip_and_opens_again(qapp):
    from negpy.desktop.view.widgets.library_dock import LibraryDockContent

    panel = RightPanel(FakeController(FakeRepo()))
    content = LibraryDockContent(panel.library_page)
    asked = []
    content.collapse_requested.connect(lambda: asked.append("fold"))
    content.expand_requested.connect(lambda: asked.append("open"))

    content.collapse_btn.click()
    content.set_expanded(False)
    assert not content.is_expanded() and not content.rail.isHidden()
    content.expand_btn.click()
    content.set_expanded(True)

    assert asked == ["fold", "open"]
    assert content.is_expanded() and content.rail.isHidden()
