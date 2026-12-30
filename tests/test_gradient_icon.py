from PyQt6.QtCore import QSize
from PyQt6.QtGui import QColor, QIcon

from negpy.desktop.view.styles.templates import Sweep, gradient_icon, tool_toggle
from negpy.desktop.view.styles.theme import THEME


def _opaque(image) -> list[QColor]:
    """The glyph's pixels, left to right."""
    return [image.pixelColor(x, y) for x in range(image.width()) for y in range(image.height()) if image.pixelColor(x, y).alpha() > 200]


def test_the_glyph_runs_red_on_the_left_to_blue_on_the_right():
    pixels = _opaque(gradient_icon("fa5s.square").pixmap(QSize(32, 32)).toImage())
    left, right = pixels[0], pixels[-1]

    assert left.red() > max(left.green(), left.blue())
    assert right.blue() > max(right.red(), right.green())


def _near(color: QColor, token: str) -> bool:
    """Equal within the rounding of an antialiased edge."""
    want = QColor(token)
    return max(abs(color.red() - want.red()), abs(color.green() - want.green()), abs(color.blue() - want.blue())) <= 1


def test_a_disabled_glyph_stays_flat_gray():
    image = gradient_icon("fa5s.square").pixmap(QSize(32, 32), QIcon.Mode.Disabled).toImage()

    pixels = _opaque(image)
    assert pixels and all(_near(c, THEME.text_muted) for c in pixels)


def test_a_sweep_at_90_degrees_runs_top_to_bottom():
    sweep = Sweep((THEME.channel_red_text, THEME.channel_blue_text), angle=90)
    image = gradient_icon("fa5s.square", sweep).pixmap(QSize(32, 32)).toImage()
    column = [image.pixelColor(16, y) for y in range(32) if image.pixelColor(16, y).alpha() > 200]
    top, bottom = column[0], column[-1]

    assert top.red() > top.blue()
    assert bottom.blue() > bottom.red()


def test_a_checked_glyph_is_flat():
    """A checked gradient toggle shows the flat glyph every other checked toggle shows."""
    image = gradient_icon("fa5s.square").pixmap(QSize(32, 32), QIcon.Mode.Normal, QIcon.State.On).toImage()

    pixels = _opaque(image)
    assert pixels and all(_near(c, THEME.text_primary) for c in pixels)


def test_a_toggle_icon_is_gray_while_off_and_brightens_when_checked(qapp):
    icon = tool_toggle("fa5s.square", "Square", "").icon()
    for state, token in ((QIcon.State.Off, THEME.text_hint), (QIcon.State.On, THEME.text_primary)):
        pixels = _opaque(icon.pixmap(QSize(32, 32), QIcon.Mode.Normal, state).toImage())
        assert pixels and all(_near(c, token) for c in pixels), state
