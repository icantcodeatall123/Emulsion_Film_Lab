"""Film Stats: how many rolls, and photos, the Library holds of each film stock, maker, camera, format, push and year."""

from __future__ import annotations

from typing import Callable, Optional

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QDialog, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from negpy.desktop.view.styles.templates import choice_label, hint_label, pin_dialog_default, section_subheader
from negpy.desktop.view.styles.theme import THEME
from negpy.desktop.view.widgets.dialog_geometry import remember_dialog_geometry
from negpy.kernel.system.i18n import tr
from negpy.kernel.system.text import count_of
from negpy.services.film.stats import NOT_SET, FilmStats, Tally


def summary_text(stats: FilmStats) -> str:
    parts = [count_of(stats.rolls, "roll")]
    if stats.frames is not None:
        parts.append(count_of(stats.frames, "photo"))
    parts.append(count_of(stats.stocks, "film stock"))
    return " · ".join(parts)


def _count_text(row: Tally) -> str:
    text = count_of(row.rolls, "roll")
    return text if row.frames is None else f"{text} · {count_of(row.frames, 'photo')}"


class FilmStatsDialog(QDialog):
    """View-only: one table per grouping, largest first, with the rolls that state no value last."""

    def __init__(self, parent: Optional[QWidget], stats: FilmStats, *, repo) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Film Stats"))
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.WindowCloseButtonHint)
        self.resize(440, 620)

        root = QVBoxLayout(self)
        root.setContentsMargins(THEME.space_2xl, THEME.space_2xl, THEME.space_2xl, THEME.space_2xl)
        root.setSpacing(THEME.space_xl)

        self.summary_label = QLabel(summary_text(stats))
        self.summary_label.setStyleSheet(
            f"color: {THEME.text_primary}; font-size: {THEME.font_size_header}px; font-weight: {THEME.weight_semibold};"
        )
        root.addWidget(self.summary_label)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        body = QWidget()
        col = QVBoxLayout(body)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(THEME.space_md)
        # A stock, maker or camera is the user's own name; a format and a push are stored English choices.
        groups: tuple[tuple[str, str, tuple[Tally, ...], Callable[[str], str]], ...] = (
            ("by_stock", tr("Film Stock"), stats.by_stock, str),
            ("by_maker", tr("Manufacturer"), stats.by_maker, str),
            ("by_camera", tr("Camera"), stats.by_camera, str),
            ("by_format", tr("Format"), stats.by_format, choice_label),
            ("by_push", tr("Push / Pull"), stats.by_push, choice_label),
            ("by_year", tr("Year"), stats.by_year, str),
        )
        self.tables: dict[str, QGridLayout] = {}
        for key, title, rows, label_of in groups:
            if not rows:
                continue
            col.addWidget(section_subheader(title))
            self.tables[key] = self._table(rows, label_of)
            col.addLayout(self.tables[key])
        if not stats.rolls:
            col.addWidget(hint_label(tr("No rolls yet")))
        col.addStretch(1)
        scroll.setWidget(body)
        root.addWidget(scroll, 1)

        footer = QHBoxLayout()
        footer.addStretch(1)
        close_btn = QPushButton(tr("Close"))
        close_btn.clicked.connect(self.accept)
        footer.addWidget(close_btn)
        root.addLayout(footer)
        pin_dialog_default(close_btn)
        remember_dialog_geometry(self, repo, "film_stats")

    @staticmethod
    def _table(rows: tuple[Tally, ...], label_of: Callable[[str], str]) -> QGridLayout:
        """The Manage Database dialog's rows: the name in secondary text, the count right-aligned beside it."""
        grid = QGridLayout()
        grid.setColumnStretch(0, 1)
        grid.setHorizontalSpacing(THEME.space_2xl)
        grid.setVerticalSpacing(THEME.space_sm)
        for i, row in enumerate(rows):
            name = QLabel(tr("Not set") if row.name == NOT_SET else label_of(row.name))
            name.setStyleSheet(f"color: {THEME.text_secondary}; font-size: {THEME.font_size_base}px;")
            name.setWordWrap(True)
            count = QLabel(_count_text(row))
            count.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            count.setStyleSheet(f"color: {THEME.text_primary}; font-size: {THEME.font_size_base}px; font-weight: {THEME.weight_medium};")
            grid.addWidget(name, i, 0)
            grid.addWidget(count, i, 1)
        return grid
