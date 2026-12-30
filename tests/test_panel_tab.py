from PyQt6.QtGui import QColor, QFontMetrics

from negpy.desktop.view.styles.templates import caps_font
from negpy.desktop.view.styles.theme import THEME
from negpy.desktop.view.widgets.panel_tab import PanelTab


def test_an_icon_only_tab_keeps_its_name_for_the_tooltip_and_find(qapp):
    tab = PanelTab("mdi6.star-outline", "Favorites", icon_only=True)
    assert tab.text() == "Favorites" and not tab.icon().isNull()
    assert tab.icon_only and not PanelTab("mdi6.crop", "Geometry").icon_only


def test_a_compact_tab_draws_its_icon_alone_as_an_icon_only_tab_does(qapp):
    compact = PanelTab("mdi6.crop", "Geometry")
    compact.set_compact(True)
    named = _image(PanelTab("mdi6.crop", "Geometry"), PanelTab.ICON_ONLY_WIDTH)

    assert compact.is_compact()
    assert _image(compact, PanelTab.ICON_ONLY_WIDTH) == _image(PanelTab("mdi6.crop", "Geometry", icon_only=True), PanelTab.ICON_ONLY_WIDTH)
    assert _image(compact, PanelTab.ICON_ONLY_WIDTH) != named


def test_every_tab_but_the_first_draws_a_hairline_at_its_left_edge(qapp):
    tab = PanelTab("mdi6.history", "History", icon_only=True)
    line = QColor(THEME.border_primary).name()
    assert _image(tab, PanelTab.ICON_ONLY_WIDTH).pixelColor(0, 19).name() != line
    tab.set_leading(False)
    assert _image(tab, PanelTab.ICON_ONLY_WIDTH).pixelColor(0, 19).name() == line


def test_a_tab_draws_the_hairlines_over_and_under_its_cell(qapp):
    image = _image(PanelTab("mdi6.crop", "Geometry"), 105)
    line = QColor(THEME.border_primary).name()
    assert image.pixelColor(50, 0).name() == image.pixelColor(50, 37).name() == line


def test_a_page_tab_is_wide_enough_for_its_icon_and_its_name_in_capitals(qapp):
    assert PanelTab.min_width(["Geometry"]) > QFontMetrics(caps_font()).horizontalAdvance("GEOMETRY") + PanelTab.ICON_ONLY_WIDTH // 2


def test_a_mark_shows_edits_on_the_tab(qapp):
    tab = PanelTab("mdi6.crop", "Geometry")
    assert not tab.is_marked()
    tab.set_marked(True)
    assert tab.is_marked()


def _image(tab, width: int, height: int = 38):
    tab.resize(width, height)
    return tab.grab().toImage()


def test_the_tab_in_front_is_a_lighter_cell(qapp):
    tab = PanelTab("mdi6.crop", "Geometry")
    # Between the top hairline and the content: a wide font's name can cover any point of the middle row.
    probe = (50, 3)
    rest = _image(tab, 105).pixelColor(*probe).name()
    tab.setChecked(True)

    assert rest != QColor(THEME.bg_button).name()
    assert _image(tab, 105).pixelColor(*probe).name() == QColor(THEME.bg_button).name()


def test_the_edit_dot_stays_inside_a_narrow_tab(qapp):
    compact = PanelTab("mdi6.crop", "Geometry")
    compact.set_compact(True)
    for tab, width in (
        (PanelTab("mdi6.crop", "Geometry"), PanelTab.min_width(["Geometry"])),
        (PanelTab("mdi6.history", "History", icon_only=True), PanelTab.ICON_ONLY_WIDTH),
        (compact, PanelTab.ICON_ONLY_WIDTH),
    ):
        tab.setChecked(True)
        tab.set_marked(True)
        image = _image(tab, width)
        dot = QColor(THEME.mark_edited)
        xs = [
            x
            for x in range(width)
            for y in range(38)
            if max(abs((c := image.pixelColor(x, y)).red() - dot.red()), abs(c.green() - dot.green()), abs(c.blue() - dot.blue())) < 40
        ]

        assert xs and max(xs) < width - THEME.space_xs - 2, tab.text()
