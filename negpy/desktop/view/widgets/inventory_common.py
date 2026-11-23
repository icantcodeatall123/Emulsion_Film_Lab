"""Layout helpers the Inventory panels share."""

from PyQt6.QtWidgets import QListWidget, QVBoxLayout, QWidget

from negpy.desktop.view.styles.templates import field_row, wrap_tooltip


def form_row(layout: QVBoxLayout, label: str, widget: QWidget, tooltip: str = "") -> QWidget:
    """Add a labeled field to a form and return its label, so a caller can hide the row.
    An empty tooltip keeps the one the widget already has."""
    if tooltip:
        widget.setToolTip(wrap_tooltip(tooltip))
    row = field_row(label, widget)
    layout.addLayout(row)
    caption = row.itemAt(0).widget()
    assert caption is not None
    return caption


def fit_list_height(view: QListWidget, max_height: int) -> None:
    """Size a list to its rows, up to max_height: a short list leaves no empty box under it."""
    rows = view.count()
    row_height = view.sizeHintForRow(0) if rows else 0
    view.setFixedHeight(min(max_height, rows * row_height + 2 * view.frameWidth() + 2 * view.spacing()))
