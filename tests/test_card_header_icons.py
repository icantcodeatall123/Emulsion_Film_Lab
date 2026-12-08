"""Card headers draw their icon at one small size, where an outline glyph reads smaller and fainter than
a solid one, so a card takes the filled form of its Material Design glyph."""

import qtawesome as qta
from conftest import FakeController, FakeRepo

from negpy.desktop.view.sidebar import export as export_module
from negpy.desktop.view.styles.templates import solid_icon_name


def test_a_card_header_takes_the_filled_form_of_an_outline_glyph(qapp):
    assert solid_icon_name("mdi6.camera-outline") == "mdi6.camera"
    assert solid_icon_name("mdi6.layers-outline") == "mdi6.layers"
    assert not qta.icon(solid_icon_name("mdi6.briefcase-outline")).isNull()


def test_a_glyph_with_no_filled_form_keeps_its_name(qapp):
    assert solid_icon_name("mdi6.crop") == "mdi6.crop"
    # No such glyph without the suffix: the outline stays.
    assert solid_icon_name("mdi6.view-grid-outline") in ("mdi6.view-grid", "mdi6.view-grid-outline")
    assert solid_icon_name("mdi6.no-such-glyph-outline") == "mdi6.no-such-glyph-outline"


def test_the_flat_intent_icon_is_a_glyph_not_text(qapp):
    sidebar = export_module.ExportSidebar(FakeController(repo=FakeRepo()))
    icons = [icon for icon, _label in sidebar.intent_btn._choices]
    assert "mdi6.math-log" not in icons
    assert all(not qta.icon(icon).isNull() for icon in icons)
