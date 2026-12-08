"""Edit Panels: a removed card or row stays hidden, shows in place while editing, and comes back."""

import pytest
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from negpy.desktop.view.styles.templates import field_row, labeled_action, section_subheader
from negpy.desktop.view.widgets.collapsible import make_section
from negpy.desktop.view.widgets.panel_editor import REMOVED_ITEMS_KEY, PanelEditor, card_item, section_items
from negpy.desktop.view.widgets.sliders import CompactSlider
from negpy.desktop.view.widgets.step_combo import StepCombo


class _Repo:
    def __init__(self, **saved):
        self.saved = dict(saved)

    def get_global_setting(self, key, default=None):
        return self.saved.get(key, default)

    def save_global_setting(self, key, value):
        self.saved[key] = value


class _Card(QWidget):
    """A card's content, built as a sidebar builds it: controls kept as attributes."""

    def __init__(self):
        super().__init__()
        self.layout_ = QVBoxLayout(self)
        self.density_slider = CompactSlider("Density", 0.0, 2.0, 1.0)
        self.grade_slider = CompactSlider("Grade", 50.0, 180.0, 115.0)
        self.stock_combo = StepCombo.of(["Digital", "Paper"], "The paper")
        self.reanalyze_btn = labeled_action("", "Reanalyze", "Measure again")
        self.use_frame_btn = labeled_action("", "Use Frame", "Take this frame's values")
        self.layout_.addWidget(self.density_slider)
        self.layout_.addWidget(self.grade_slider)
        self.layout_.addLayout(field_row("Print stock", self.stock_combo))
        self.layout_.addWidget(section_subheader("Baseline"))
        buttons = QHBoxLayout()
        buttons.addWidget(self.reanalyze_btn)
        buttons.addWidget(self.use_frame_btn)
        self.layout_.addLayout(buttons)


@pytest.fixture
def panel(qapp):
    host = QWidget()
    card = _Card()
    section = make_section(None, "Tone", "tone", card, "fa5s.sun", default_expanded=True)
    QVBoxLayout(host).addWidget(section)
    host.resize(420, 400)
    host.show()
    qapp.processEvents()
    yield host, section, card
    host.close()


def _editor(host, repo=None, resync=lambda: None) -> PanelEditor:
    return PanelEditor(host, repo or _Repo(), resync)


def test_a_cards_rows_are_named_after_the_controls_that_hold_them(panel):
    _host, section, card = panel
    items = section_items(section)

    assert [i.item_id for i in items] == [
        "tone/density_slider",
        "tone/grade_slider",
        "tone/stock_combo",
        "tone/baseline",
        "tone/reanalyze_btn",
        "tone/use_frame_btn",
    ]
    assert [i.name for i in items][:3] == ["Density", "Grade", "Print stock"]
    # A labeled field is one item: its label goes with its field.
    assert len(items[2].widgets) == 2 and card.stock_combo in items[2].widgets
    assert card_item(section).item_id == "card:tone"


def test_a_removed_row_hides_and_stays_hidden_when_the_panel_shows_it(panel, qapp):
    host, section, card = panel
    repo = _Repo()
    editor = _editor(host, repo)
    grade = editor.items(section)[1]

    editor.toggle(grade)
    assert card.grade_slider.isHidden() and not card.density_slider.isHidden()
    assert repo.saved[REMOVED_ITEMS_KEY] == ["tone/grade_slider"]

    card.grade_slider.setVisible(True)  # as a sidebar's sync_ui does for a mode that has the control
    assert card.grade_slider.isHidden()


def test_edit_mode_shows_a_removed_row_in_place_and_leaving_hides_it(panel, qapp):
    host, section, card = panel
    editor = _editor(host)
    editor.toggle(editor.items(section)[1])

    editor.set_editing(True)
    assert not card.grade_slider.isHidden()
    editor.set_editing(False)
    assert card.grade_slider.isHidden()


def test_bringing_a_row_back_shows_it_and_runs_the_panels_own_rules(panel):
    host, section, card = panel
    calls = []
    editor = _editor(host, resync=lambda: calls.append(1))
    grade = editor.items(section)[1]
    editor.toggle(grade)
    calls.clear()

    editor.toggle(grade)

    assert not card.grade_slider.isHidden() and calls == [1]
    assert not editor.is_removed(grade.item_id)
    card.grade_slider.setVisible(False)  # the guard is gone: the panel's rules own the row again
    card.grade_slider.setVisible(True)
    assert not card.grade_slider.isHidden()


def test_saved_removals_apply_at_start_to_rows_and_cards(panel):
    host, section, card = panel
    editor = _editor(host, _Repo(**{REMOVED_ITEMS_KEY: ["tone/use_frame_btn"]}))
    editor.apply_saved()
    assert card.use_frame_btn.isHidden() and not card.reanalyze_btn.isHidden()

    whole = _editor(host, _Repo(**{REMOVED_ITEMS_KEY: ["card:tone"]}))
    whole.apply_saved()
    assert section.isHidden()


def test_a_click_on_a_rows_box_removes_it_and_a_second_click_brings_it_back(panel, qapp):
    host, section, card = panel
    editor = _editor(host)
    editor.set_editing(True)
    qapp.processEvents()
    overlay = editor._overlays[0]
    box = next(box for box, _area, item in overlay._boxes() if item.item_id == "tone/density_slider")

    QTest.mouseClick(overlay, Qt.MouseButton.LeftButton, pos=box.center())
    assert editor.is_removed("tone/density_slider")
    # Still in view while editing, so the user finds it where it was.
    assert not card.density_slider.isHidden()

    QTest.mouseClick(overlay, Qt.MouseButton.LeftButton, pos=box.center())
    assert not editor.is_removed("tone/density_slider")


def test_while_editing_a_click_on_a_control_does_nothing(panel, qapp):
    host, section, card = panel
    editor = _editor(host)
    clicked = []
    card.reanalyze_btn.clicked.connect(lambda: clicked.append(1))
    editor.set_editing(True)
    qapp.processEvents()

    spot = card.reanalyze_btn.mapTo(section, card.reanalyze_btn.rect().center())
    QTest.mouseClick(editor._overlays[0], Qt.MouseButton.LeftButton, pos=QPoint(spot.x() + 20, spot.y()))

    assert clicked == []


def test_a_removed_card_shows_only_its_own_box_while_editing(panel, qapp):
    host, section, _card = panel
    editor = _editor(host)
    editor.toggle(card_item(section))
    assert section.isHidden()

    editor.set_editing(True)
    qapp.processEvents()

    assert not section.isHidden()
    assert [item.item_id for _box, _area, item in editor._overlays[0]._boxes()] == ["card:tone"]
