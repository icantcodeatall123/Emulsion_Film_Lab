"""Every edge a drag resizes carries a grip."""

import re
from pathlib import Path

from PyQt6.QtCore import QRect, Qt
from PyQt6.QtGui import QColor, QImage, QPainter

from negpy.desktop.view.styles.theme import THEME
from negpy.desktop.view.widgets.grip_splitter import HANDLE_WIDTH, GripSplitter, paint_grip

ROOT = Path(__file__).resolve().parents[1] / "negpy"


def test_the_app_builds_no_plain_splitter():
    offenders = [
        str(path.relative_to(ROOT))
        for path in ROOT.rglob("*.py")
        if path.name != "grip_splitter.py" and re.search(r"\bQSplitter\(", path.read_text(encoding="utf-8"))
    ]
    assert offenders == []


def _grip_pixels(rect: QRect, hovered: bool) -> set[str]:
    image = QImage(rect.width(), rect.height(), QImage.Format.Format_ARGB32)
    image.fill(QColor("#000000"))
    painter = QPainter(image)
    paint_grip(painter, rect, hovered)
    painter.end()
    return {image.pixelColor(x, y).name() for x in range(rect.width()) for y in range(rect.height())}


def test_the_grip_runs_along_the_longer_side_and_brightens_on_hover(qapp):
    tall = QRect(0, 0, HANDLE_WIDTH, 80)
    image = QImage(tall.width(), tall.height(), QImage.Format.Format_ARGB32)
    image.fill(QColor("#000000"))
    painter = QPainter(image)
    paint_grip(painter, tall, False)
    painter.end()
    assert image.pixelColor(HANDLE_WIDTH // 2, 40) == QColor(THEME.border_hover)
    assert image.pixelColor(HANDLE_WIDTH // 2, 2) == QColor("#000000")
    assert QColor(THEME.border_focus).name() in _grip_pixels(QRect(0, 0, 80, HANDLE_WIDTH), True)


def test_a_handle_takes_the_background_it_is_given(qapp):
    splitter = GripSplitter(Qt.Orientation.Vertical)
    splitter.set_handle_background("#123456")
    from PyQt6.QtWidgets import QWidget

    splitter.addWidget(QWidget())
    splitter.addWidget(QWidget())
    assert splitter.handleWidth() == HANDLE_WIDTH
    assert splitter.handle(1).background() == QColor("#123456")
