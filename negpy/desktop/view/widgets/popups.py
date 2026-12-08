"""Where tooltips and menus open, and their round corners. AppEventFilter calls these for every popup."""

from PyQt6.QtCore import QPoint, QRect, QSize, Qt
from PyQt6.QtGui import QCursor
from PyQt6.QtWidgets import QAbstractButton, QApplication, QMenu, QToolTip, QWidget

from negpy.desktop.view.styles.theme import THEME

# The gap between a popup and the control or menu it belongs to.
GAP = THEME.space_md

_POPUP_TYPES = (Qt.WindowType.Popup, Qt.WindowType.ToolTip)
# The popup windows whose style sheet draws round corners: menus, tooltips, combo and completer lists.
_ROUNDED = ("QMenu", "QTipLabel", "QComboBoxPrivateContainer")


def _tip_label() -> QWidget | None:
    return next((w for w in QApplication.topLevelWidgets() if w.objectName() == "qtooltip_label"), None)


def is_tip_label(widget: QWidget) -> bool:
    return widget.objectName() == "qtooltip_label" and widget.isWindow()


def window_bounds(widget: QWidget) -> QRect:
    """The app window that *widget* belongs to, on its screen: a popup stays inside it."""
    window = widget.window()
    while window.windowType() in _POPUP_TYPES and window.parentWidget() is not None:
        window = window.parentWidget().window()
    screen = (window.screen() or QApplication.primaryScreen()).availableGeometry()
    if window.windowType() in _POPUP_TYPES or not window.isVisible():
        return screen
    return window.geometry().intersected(screen)


def _clamp(start: int, length: int, low: int, high: int) -> int:
    """*start* moved so that [start, start + length) lies in [low, high), if it fits."""
    if length > high - low:
        return start
    return max(low, min(start, high - length))


def below_or_above(anchor: QRect, size: QSize, bounds: QRect, *, centered: bool) -> QPoint:
    """Under *anchor* when it fits in *bounds*, else above it; never over it."""
    x = anchor.left() + (anchor.width() - size.width()) // 2 if centered else anchor.left()
    below = anchor.bottom() + 1 + GAP
    above = anchor.top() - GAP - size.height()
    if below + size.height() <= bounds.bottom() + 1:
        y = below
    elif above >= bounds.top():
        y = above
    else:
        room_below = bounds.bottom() + 1 - below
        y = below if room_below >= anchor.top() - bounds.top() else above
    return QPoint(_clamp(x, size.width(), bounds.left(), bounds.right() + 1), y)


def beside(panel: QRect, row: QRect, size: QSize, bounds: QRect, gap: int = GAP) -> QPoint:
    """Right of *panel* at *row*'s height when it fits in *bounds*, else left of it; never over it."""
    right = panel.right() + 1 + gap
    left = panel.left() - gap - size.width()
    if right + size.width() <= bounds.right() + 1 or left < bounds.left():
        x = right
    else:
        x = left
    return QPoint(x, _clamp(row.top(), size.height(), bounds.top(), bounds.bottom() + 1))


def _show_placed(widget: QWidget, text: str, rect: QRect, place) -> None:
    """Show *text* for *rect* of *widget*, then move it to place(size).

    Qt places a tooltip at the cursor plus the cursor's height, so the label is moved once it exists."""
    QToolTip.showText(widget.mapToGlobal(rect.bottomLeft()), text, widget, rect)
    label = _tip_label()
    if label is not None:
        label.move(place(label.size()))


def show_below(widget: QWidget, text: str, rect: QRect | None = None) -> None:
    """Show *text* under *rect* of *widget* (the whole widget by default), so it never covers it."""
    rect = rect or widget.rect()
    anchor = QRect(widget.mapToGlobal(rect.topLeft()), rect.size())
    _show_placed(widget, text, rect, lambda size: below_or_above(anchor, size, window_bounds(widget), centered=True))


def _explicit_tooltip(action) -> str:
    """The tooltip set on *action*; Qt makes one up from the text when none is, and QMenu never shows that."""
    tip = action.toolTip()
    made_up = action.text().replace("." * 3, "")
    made_up = "".join(ch for i, ch in enumerate(made_up) if ch != "&" or made_up[i - 1 : i] == "&").strip()
    return "" if tip == made_up else tip


def show_menu_tip(menu: QMenu, pos: QPoint) -> bool:
    """The tooltip of the menu row at *pos*, beside the menu so it never covers a row. False leaves it to Qt."""
    if not menu.toolTipsVisible():
        return False
    action = menu.actionAt(pos)
    text = _explicit_tooltip(action) if action is not None else ""
    if not text:
        QToolTip.hideText()
        return True
    row = menu.actionGeometry(action)
    global_row = QRect(menu.mapToGlobal(row.topLeft()), row.size())
    _show_placed(menu, text, row, lambda size: beside(menu.geometry(), global_row, size, window_bounds(menu)))
    return True


def place_tip_label(label: QWidget) -> None:
    """A tooltip Qt placed at the cursor: moved inside the app window under the cursor."""
    target = QApplication.widgetAt(QCursor.pos())
    if target is None or target.window() is label:
        return
    bounds = window_bounds(target)
    size = label.size()
    pos = QPoint(
        _clamp(label.x(), size.width(), bounds.left(), bounds.right() + 1),
        _clamp(label.y(), size.height(), bounds.top(), bounds.bottom() + 1),
    )
    if pos != label.pos():
        label.move(pos)


def place_menu(menu: QMenu) -> None:
    """A menu about to show: inside the app window, beside its parent menu or clear of its button."""
    parent = menu.parentWidget()
    bounds = window_bounds(parent if parent is not None else menu)
    size = menu.size()
    if isinstance(parent, QMenu) and parent.isVisible():
        active = parent.activeAction()
        row = parent.actionGeometry(active) if active is not None else QRect()
        pos = beside(parent.geometry(), QRect(parent.mapToGlobal(row.topLeft()), row.size()), size, bounds, gap=0)
    elif isinstance(parent, QAbstractButton) and parent.isVisible() and _opened_from(parent, menu):
        anchor = QRect(parent.mapToGlobal(QPoint(0, 0)), parent.size())
        pos = below_or_above(anchor, size, bounds, centered=False)
    else:
        pos = QPoint(
            _clamp(menu.x(), size.width(), bounds.left(), bounds.right() + 1),
            _clamp(menu.y(), size.height(), bounds.top(), bounds.bottom() + 1),
        )
    if pos != menu.pos():
        menu.move(pos)


def _opened_from(button: QAbstractButton, menu: QMenu) -> bool:
    """True for a menu its button opened at its own left edge, not one a shortcut opened at the cursor."""
    return button.underMouse() or menu.x() == button.mapToGlobal(QPoint(0, 0)).x()


def wants_round_corners(widget: QWidget) -> bool:
    return widget.isWindow() and (
        any(widget.inherits(name) for name in _ROUNDED)
        or (widget.windowType() == Qt.WindowType.Popup and widget.inherits("QAbstractItemView"))
    )


def round_corners(widget: QWidget) -> None:
    """Draw the popup's round corners on a see-through window, so its square box never shows.

    Set at polish, before Qt creates the native window, or the window stays opaque."""
    if widget.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground):
        return
    widget.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    if not widget.testAttribute(Qt.WidgetAttribute.WA_WState_Created):
        # Windows makes only an explicitly frameless window see-through; its shadow is a square box.
        widget.setWindowFlags(widget.windowFlags() | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint)
