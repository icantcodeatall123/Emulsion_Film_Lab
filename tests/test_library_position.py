"""Where the Library shows: the first tab of the Controls panel, or a panel of its own on the left."""

from PyQt6.QtWidgets import QApplication

from conftest import FakeController, FakeRepo
from negpy.desktop.view.sidebar.right_panel import LIBRARY_CONTROLS, LIBRARY_LEFT, LIBRARY_POSITION_KEY, RightPanel, saved_group_key
from negpy.desktop.view.styles.templates import SCROLL_BAR_WIDTH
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
    assert panel._group_keys == ["roll", "frame", "metadata", "export", "scan", "develop", "inventory"]
    assert not panel.isAncestorOf(panel.library_page)
    assert panel.library_page.isAncestorOf(panel.library_tree)
    assert saved_group_key("library", panel._group_keys) == "roll"


def test_every_main_tab_takes_an_equal_share_of_the_bar():
    panel = RightPanel(FakeController(FakeRepo(**{LIBRARY_POSITION_KEY: LIBRARY_CONTROLS})))
    bar = panel.group_switcher
    # The strip ends inboard of the pages' scroll bar.
    panel.resize(bar.sizeHint().width() + SCROLL_BAR_WIDTH, 900)
    panel.show()
    QApplication.processEvents()

    assert bar.width() == bar.sizeHint().width()
    assert not bar.is_compact() and not any(btn.isHidden() for btn in panel._group_buttons)
    assert not any(btn._icon_only for btn in panel._group_buttons)
    widths = {btn.width() for btn in panel._group_buttons}
    assert max(widths) - min(widths) <= 1
    assert min(widths) >= PanelTab.min_width([btn.text() for btn in panel._group_buttons])

    # Too narrow for every name: every tab stays, as an icon, with an equal share.
    panel.resize(bar.sizeHint().width() - 40, 900)
    QApplication.processEvents()
    assert bar.is_compact() and all(btn.is_compact() and not btn.isHidden() for btn in panel._group_buttons)
    widths = {btn.width() for btn in panel._group_buttons}
    assert max(widths) - min(widths) <= 1 and sum(btn.width() for btn in panel._group_buttons) == bar.width()
    panel.hide()


def test_preferences_saves_the_position_and_asks_for_a_restart():
    repo = FakeRepo()
    dialog = PreferencesDialog(FakeController(repo), None, pinned_keys=set())
    assert dialog.library_choice.currentData() == LIBRARY_LEFT

    dialog.library_choice.setCurrentIndex(dialog.library_choice.findData(LIBRARY_CONTROLS))

    assert repo.get_global_setting(LIBRARY_POSITION_KEY) == LIBRARY_CONTROLS
    assert not dialog._restart_hint.isHidden()
    reopened = PreferencesDialog(FakeController(repo), None, pinned_keys=set())
    assert reopened.library_choice.currentData() == LIBRARY_CONTROLS


def test_the_library_header_asks_to_hide_the_panel(qapp):
    from negpy.desktop.view.widgets.library_dock import LibraryDockContent

    panel = RightPanel(FakeController(FakeRepo()))
    content = LibraryDockContent(panel.library_page)
    asked = []
    content.collapse_requested.connect(lambda: asked.append("hide"))

    content.collapse_btn.click()

    assert asked == ["hide"]
    assert content.isAncestorOf(panel.library_page)
