from PyQt6.QtCore import QEvent, QPoint, QRect, QSize, Qt
from PyQt6.QtGui import QAction, QHelpEvent
from PyQt6.QtWidgets import QApplication, QMenu, QPushButton, QToolTip, QWidget

from negpy.desktop.main import AppEventFilter
from negpy.desktop.view.widgets.popups import GAP, _explicit_tooltip, _tip_label, beside, below_or_above, round_corners, wants_round_corners

BOUNDS = QRect(0, 0, 1920, 1080)


def test_a_tip_sits_centered_under_its_button() -> None:
    pos = below_or_above(QRect(100, 100, 40, 30), QSize(80, 24), BOUNDS, centered=True)
    assert pos == QPoint(100 + (40 - 80) // 2, 130 + GAP)


def test_a_popup_opens_above_when_the_window_ends_below() -> None:
    pos = below_or_above(QRect(100, 1000, 40, 30), QSize(80, 400), BOUNDS, centered=False)
    assert pos == QPoint(100, 1000 - GAP - 400)


def test_a_popup_stays_inside_the_window_sideways() -> None:
    assert below_or_above(QRect(0, 100, 20, 30), QSize(80, 24), BOUNDS, centered=True).x() == 0
    assert below_or_above(QRect(1900, 100, 20, 30), QSize(80, 24), BOUNDS, centered=True).x() == 1920 - 80


def test_a_menu_tip_sits_beside_the_menu_never_over_it() -> None:
    menu, row = QRect(100, 100, 200, 400), QRect(100, 160, 200, 30)
    assert beside(menu, row, QSize(300, 30), BOUNDS) == QPoint(300 + GAP, 160)
    right_edge = QRect(1700, 100, 200, 400)
    assert beside(right_edge, QRect(1700, 160, 200, 30), QSize(300, 30), BOUNDS) == QPoint(1700 - GAP - 300, 160)


def test_a_menu_row_without_its_own_tooltip_shows_none(qapp: QApplication) -> None:
    assert _explicit_tooltip(QAction("Save &As...")) == ""
    action = QAction("Crop")
    action.setToolTip("Drag a box over the frame")
    assert _explicit_tooltip(action) == "Drag a box over the frame"


def test_a_button_tooltip_opens_under_the_button(qapp: QApplication) -> None:
    window = QWidget()
    window.setGeometry(200, 200, 400, 400)
    button = QPushButton("Inventory", window)
    button.setToolTip("Inventory")
    button.setGeometry(100, 100, 80, 36)
    window.show()
    qapp.processEvents()
    mid = QPoint(40, 18)
    try:
        assert AppEventFilter().eventFilter(button, QHelpEvent(QEvent.Type.ToolTip, mid, button.mapToGlobal(mid)))
        label = _tip_label()
        assert label is not None
        assert label.y() == button.mapToGlobal(QPoint(0, button.height())).y() + GAP
    finally:
        QToolTip.hideText()
        window.close()


def test_popups_draw_their_round_corners_on_a_see_through_window(qapp: QApplication) -> None:
    menu = QMenu()
    assert wants_round_corners(menu)
    round_corners(menu)
    assert menu.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    # Windows makes only an explicitly frameless window see-through.
    assert menu.windowFlags() & Qt.WindowType.FramelessWindowHint
    assert menu.windowFlags() & Qt.WindowType.NoDropShadowWindowHint
    assert not wants_round_corners(QPushButton())
