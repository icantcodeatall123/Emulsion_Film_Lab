"""The right panel's tabs."""

from PyQt6.QtCore import QPointF, QRect, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter
from PyQt6.QtWidgets import QAbstractButton
import qtawesome as qta

from negpy.desktop.view.styles.templates import caps, caps_font
from negpy.desktop.view.styles.theme import THEME

_ICON = 17
_DOT = 5


def _font(checked: bool) -> QFont:
    return caps_font()


class PanelTab(QAbstractButton):
    """A right-panel tab: a cell of its strip, lighter while in front. Its name sits beside the icon,
    or it shows only the icon and keeps the name for the tooltip and Find. A compact tab shows only
    its icon, in a bar too narrow for every name. A dot marks a tab with edits."""

    # An icon-only tab's width, and the narrowest a compact tab gets.
    ICON_ONLY_WIDTH = 38

    def __init__(self, icon: str, text: str, *, icon_only: bool = False, parent=None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setText(text)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self._icon_only = icon_only
        self._compact = False
        # The strip's first tab: it draws no hairline at its left edge.
        self._leading = True
        self._marked = False
        self.setIcon(
            qta.icon(
                icon,
                color=THEME.text_hint,
                color_active=THEME.text_primary,
                color_on=THEME.text_primary,
                color_on_active=THEME.text_primary,
            )
        )

    @property
    def icon_only(self) -> bool:
        return self._icon_only

    @staticmethod
    def min_width(labels: list[str]) -> int:
        """Widest name at the checked weight; in a narrower tab the bar shows icons only, so no name or edit
        dot clips. The dot overhangs the centered name by space_xs + _DOT / 2, so each side keeps that room."""
        text = max(QFontMetrics(_font(True)).horizontalAdvance(caps(label)) for label in labels)
        return text + _ICON + THEME.space_md + 2 * (THEME.space_sm + THEME.space_sm + _DOT // 2)

    def set_compact(self, compact: bool) -> None:
        if compact != self._compact:
            self._compact = compact
            self.update()

    def is_compact(self) -> bool:
        return self._compact

    def set_leading(self, leading: bool) -> None:
        if leading != self._leading:
            self._leading = leading
            self.update()

    def set_marked(self, marked: bool) -> None:
        if marked != self._marked:
            self._marked = marked
            self.update()

    def is_marked(self) -> bool:
        return self._marked

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        checked, hover = self.isChecked(), self.underMouse()
        # The tab in front is a lighter cell of the strip, between the hairlines round every cell.
        if checked:
            p.fillRect(self.rect(), QColor(THEME.bg_button))
        elif hover:
            p.fillRect(self.rect(), QColor(THEME.bg_hover))
        line = QColor(THEME.border_primary)
        p.fillRect(0, 0, w, 1, line)
        p.fillRect(0, h - 1, w, 1, line)
        if not self._leading:
            p.fillRect(0, 0, 1, h, line)

        font = _font(checked)
        fm = QFontMetrics(font)
        name = caps(self.text())
        text_w = 0 if self._icon_only or self._compact else fm.horizontalAdvance(name)
        size = _ICON
        left = (w - size - (THEME.space_md + text_w if text_w else 0)) // 2
        icon_rect = QRect(left, (h - size) // 2, size, size)
        text_rect = QRect(left + size + THEME.space_md, (h - fm.height()) // 2, text_w, fm.height())
        mode = QIcon.Mode.Active if hover else QIcon.Mode.Normal
        self.icon().paint(p, icon_rect, Qt.AlignmentFlag.AlignCenter, mode, QIcon.State.On if checked else QIcon.State.Off)
        if text_w:
            p.setFont(font)
            p.setPen(QColor(THEME.text_primary if checked or hover else THEME.text_hint))
            # Wider than the measured name: the tracking after the last letter must not wrap it.
            p.drawText(text_rect.adjusted(0, 0, THEME.space_sm, 0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, name)

        p.setPen(Qt.PenStyle.NoPen)
        if self._marked:
            anchor = text_rect if text_w else icon_rect
            p.setBrush(QColor(THEME.mark_edited))
            p.drawEllipse(QPointF(anchor.right() + THEME.space_sm, anchor.top() + THEME.space_xs), _DOT / 2, _DOT / 2)
        if self.hasFocus():
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QColor(THEME.border_focus))
            p.drawRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5))
