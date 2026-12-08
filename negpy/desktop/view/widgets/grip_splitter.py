"""The grip on every edge a drag resizes: splitter handles, and dock separators through the app style."""

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import QSplitter, QSplitterHandle

from negpy.desktop.view.styles.theme import THEME

# Wide enough that the grip has room on both sides of it.
HANDLE_WIDTH = 8
GRIP_LENGTH = 28
GRIP_THICKNESS = 3


def paint_grip(painter: QPainter, rect, hovered: bool) -> None:
    """A short rounded bar across the middle of *rect*, along its longer side."""
    if rect.width() <= 0 or rect.height() <= 0:
        return
    tall = rect.height() > rect.width()
    w, h = (GRIP_THICKNESS, GRIP_LENGTH) if tall else (GRIP_LENGTH, GRIP_THICKNESS)
    w, h = min(w, rect.width()), min(h, rect.height())
    bar = QRectF(rect.x() + (rect.width() - w) / 2, rect.y() + (rect.height() - h) / 2, w, h)
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(THEME.border_focus if hovered else THEME.border_hover))
    painter.drawRoundedRect(bar, GRIP_THICKNESS / 2, GRIP_THICKNESS / 2)
    painter.restore()


class GripHandle(QSplitterHandle):
    def __init__(self, orientation: Qt.Orientation, parent: QSplitter) -> None:
        super().__init__(orientation, parent)
        self._background: QColor | None = None

    def set_background(self, color: str | None) -> None:
        self._background = QColor(color) if color else None
        self.update()

    def background(self) -> QColor | None:
        return self._background

    def enterEvent(self, event) -> None:  # noqa: N802
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event) -> None:  # noqa: N802
        super().leaveEvent(event)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        if self._background is not None:
            painter.fillRect(self.rect(), self._background)
        paint_grip(painter, self.rect(), self.underMouse())


class GripSplitter(QSplitter):
    """The app's one splitter: its handles carry the grip."""

    def __init__(self, orientation: Qt.Orientation, parent=None) -> None:
        super().__init__(orientation, parent)
        self.setHandleWidth(HANDLE_WIDTH)
        self._handle_background: str | None = None

    def createHandle(self) -> QSplitterHandle:  # noqa: N802
        handle = GripHandle(self.orientation(), self)
        handle.set_background(self._handle_background)
        return handle

    def set_handle_background(self, color: str | None) -> None:
        """Fill the handles with *color* under the grip; None leaves them clear."""
        self._handle_background = color
        for i in range(self.count()):
            handle = self.handle(i)
            if isinstance(handle, GripHandle):
                handle.set_background(color)
