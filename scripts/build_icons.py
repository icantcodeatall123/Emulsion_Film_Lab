"""Render media/icons/icon.svg to the PNG and ICO files the app, the build and the installer read.

Run it after a change to icon.svg: uv run python scripts/build_icons.py
"""

import io
import pathlib
import sys

from PIL import Image
from PyQt6.QtCore import QBuffer, QByteArray, Qt
from PyQt6.QtGui import QGuiApplication, QImage, QPainter
from PyQt6.QtSvg import QSvgRenderer

ICONS = pathlib.Path(__file__).resolve().parent.parent / "media" / "icons"
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)


def render(renderer: QSvgRenderer, size: int) -> Image.Image:
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter)
    painter.end()
    buffer = QBuffer()
    buffer.open(QBuffer.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return Image.open(io.BytesIO(bytes(buffer.data()))).convert("RGBA")


def main() -> None:
    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1] + ["-platform", "offscreen"])
    renderer = QSvgRenderer(QByteArray((ICONS / "icon.svg").read_bytes()))
    large = render(renderer, 512)
    large.save(ICONS / "icon.png")
    large.save(ICONS / "512x512.png")
    render(renderer, 48).save(ICONS / "48x48.png")
    frames = [render(renderer, size) for size in ICO_SIZES]
    frames[-1].save(ICONS / "icon.ico", format="ICO", append_images=frames[:-1], sizes=[(s, s) for s in ICO_SIZES])
    del app


if __name__ == "__main__":
    main()
