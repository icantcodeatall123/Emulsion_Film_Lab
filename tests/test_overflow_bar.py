"""The right panel's tab strips: every tab always fits, named while every name fits, icons alone below that."""

import pytest

from negpy.desktop.view.widgets.overflow_bar import OverflowBar
from negpy.desktop.view.widgets.panel_tab import PanelTab

NAMED = 80


def _bar(named: int = 4, icons: int = 0) -> OverflowBar:
    bar = OverflowBar(height=38, min_item=NAMED)
    for i in range(named):
        bar.add_button(PanelTab("mdi6.crop", f"Tab {i}"))
    for i in range(icons):
        bar.add_button(PanelTab("mdi6.history", f"Icon {i}", icon_only=True))
    bar.show()
    return bar


def _resize(qapp, bar: OverflowBar, width: int) -> list[int]:
    bar.resize(width, bar._height)
    qapp.processEvents()
    return [btn.width() for btn in bar.buttons if not btn.isHidden()]


@pytest.fixture
def tabs(qapp):
    bar = _bar(named=4, icons=2)
    yield bar
    bar.hide()


def test_the_minimum_is_one_icon_per_tab_not_one_name(qapp):
    bar = _bar(named=6)
    assert bar.minimumSizeHint().width() == 6 * PanelTab.ICON_ONLY_WIDTH < 6 * NAMED
    assert bar.sizeHint().width() == 6 * NAMED
    bar.hide()


def test_wide_enough_every_tab_shows_its_name_and_an_icon_tab_keeps_its_width(qapp, tabs):
    widths = _resize(qapp, tabs, 4 * 100 + 2 * PanelTab.ICON_ONLY_WIDTH)

    assert widths == [100, 100, 100, 100, PanelTab.ICON_ONLY_WIDTH, PanelTab.ICON_ONLY_WIDTH]
    assert not tabs.is_compact() and not any(btn.is_compact() for btn in tabs.buttons)


def test_one_pixel_short_of_every_name_every_tab_shows_its_icon_and_all_share_evenly(qapp, tabs):
    room = tabs.sizeHint().width() - 1
    widths = _resize(qapp, tabs, room)

    assert len(widths) == 6 and sum(widths) == room
    assert max(widths) - min(widths) <= 1
    assert tabs.is_compact() and all(btn.is_compact() for btn in tabs.buttons)


def test_the_names_come_back_when_the_bar_widens_again(qapp, tabs):
    _resize(qapp, tabs, 200)
    _resize(qapp, tabs, tabs.sizeHint().width())
    assert not any(btn.is_compact() for btn in tabs.buttons)


@pytest.mark.parametrize("width", [600, 300, 6 * PanelTab.ICON_ONLY_WIDTH])
def test_the_tabs_fill_the_strip_without_gaps(qapp, tabs, width):
    _resize(qapp, tabs, width)
    edges = [(btn.geometry().x(), btn.geometry().right() + 1) for btn in tabs.buttons]

    assert edges[0][0] == 0 and edges[-1][1] == width
    assert all(left[1] == right[0] for left, right in zip(edges, edges[1:]))


def test_a_hidden_tab_takes_no_room(qapp, tabs):
    tabs.set_shown(4, False)
    widths = _resize(qapp, tabs, 4 * 100 + PanelTab.ICON_ONLY_WIDTH)

    assert tabs.buttons[4].isHidden() and not tabs.is_shown(4)
    assert widths == [100, 100, 100, 100, PanelTab.ICON_ONLY_WIDTH]
    assert tabs.sizeHint().width() == 4 * NAMED + PanelTab.ICON_ONLY_WIDTH

    tabs.set_shown(4, True)
    assert not tabs.buttons[4].isHidden() and len(_resize(qapp, tabs, 500)) == 6


def test_names_too_wide_for_equal_shares_keep_their_own_width(qapp):
    bar = OverflowBar(height=38, min_item=80)
    for i, least in enumerate((50, 80, 50)):
        bar.add_button(PanelTab("mdi6.crop", f"Tab {i}"), least)
    bar.show()

    assert _resize(qapp, bar, 210) == [60, 90, 60] and not bar.is_compact()
    assert _resize(qapp, bar, 270) == [90, 90, 90]
    _resize(qapp, bar, 179)
    assert bar.is_compact()
