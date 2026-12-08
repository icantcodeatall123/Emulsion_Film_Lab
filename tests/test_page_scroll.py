"""A panel page never gets narrower than its cards, so a narrow panel cuts nothing off."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QVBoxLayout, QWidget

from negpy.desktop.view.widgets.sub_tabs import page_scroll


def _page(width: int) -> tuple[QWidget, QVBoxLayout]:
    page = QWidget()
    column = QVBoxLayout(page)
    card = QWidget()
    card.setMinimumWidth(width)
    column.addWidget(card)
    return page, column


def test_a_page_is_never_narrower_than_its_widest_card(qapp):
    page, _column = _page(300)
    scroll = page_scroll(page)

    assert scroll.minimumSizeHint().width() >= 300 + scroll.verticalScrollBar().sizeHint().width()
    assert scroll.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff


def test_a_wider_card_that_shows_raises_the_minimum(qapp):
    page, column = _page(200)
    wide = QWidget()
    wide.setMinimumWidth(420)
    wide.setVisible(False)
    column.addWidget(wide)
    host = QWidget()
    QVBoxLayout(host).addWidget(scroll := page_scroll(page))
    host.show()
    qapp.processEvents()
    narrow = scroll.minimumSizeHint().width()

    wide.setVisible(True)
    qapp.processEvents()

    assert narrow < 420 <= scroll.minimumSizeHint().width() - scroll.verticalScrollBar().sizeHint().width()
    assert host.minimumSizeHint().width() >= scroll.minimumSizeHint().width()
    host.close()
