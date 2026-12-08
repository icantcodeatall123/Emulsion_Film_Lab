"""Preferences > Keep Cards Open: no card or fold closes, and none shows a chevron."""

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QLabel

from negpy.desktop.view.widgets import expand_policy
from negpy.desktop.view.widgets.collapsible import CollapsibleSection
from negpy.desktop.view.widgets.fold import group_fold


@pytest.fixture
def held_open():
    expand_policy.set_always_open(True)
    yield
    expand_policy.set_always_open(False)


def test_a_held_card_opens_and_stays_open(qapp, held_open):
    section = CollapsibleSection("Crop", expanded=False)
    section.set_content(QLabel("body"))
    assert section.chevron_label is None
    assert not section.content_area.isHidden()

    section.toggle_button.click()
    section.set_expanded(False)

    assert section.toggle_button.isChecked()
    assert not section.content_area.isHidden()


def test_a_held_fold_opens_and_takes_no_click(qapp, held_open):
    _row, fold = group_fold("held_fold", "Pick by Hand", QLabel("body"))
    assert fold.is_open()
    fold.set_open(False)
    assert fold.is_open()
    assert fold.button.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)


def test_cards_fold_as_before_without_the_preference(qapp):
    section = CollapsibleSection("Crop", expanded=True)
    section.set_content(QLabel("body"))
    section.set_expanded(False)
    assert section.content_area.isHidden() and section.chevron_label is not None


def test_preferences_saves_the_choice_for_the_next_start(qapp):
    from conftest import FakeController, FakeRepo
    from negpy.desktop.view.widgets.preferences_dialog import PreferencesDialog

    repo = FakeRepo()
    dialog = PreferencesDialog(FakeController(repo), None, pinned_keys=set())
    dialog.always_open_box.setChecked(True)

    assert repo.get_global_setting(expand_policy.ALWAYS_OPEN_KEY) is True
    assert not dialog._restart_hint.isHidden()
    assert not expand_policy.always_open()
