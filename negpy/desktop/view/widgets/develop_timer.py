"""The Steps and Timer card of the Develop tab: the baths of the run with their times, and a countdown through them."""

from __future__ import annotations

import math
import time
from typing import Callable, Optional

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication, QHBoxLayout, QLineEdit, QVBoxLayout, QWidget

from negpy.desktop.view.styles.templates import (
    FIELD_LABEL_WIDTH,
    default_button_height,
    hint_label,
    icon_button,
    labeled_action,
    wrap_tooltip,
)
from negpy.desktop.view.styles.theme import THEME
from negpy.desktop.view.widgets.develop_cards import SourceLabel, body_label, clear_layout, row_name_label, value_label
from negpy.desktop.view.widgets.inventory_common import form_row
from negpy.desktop.view.widgets.step_combo import StepCombo
from negpy.features.metadata.capture import format_dev_time, parse_dev_time
from negpy.kernel.system.i18n import mark, tr
from negpy.services.development.models import AgitationScheme, DevelopmentData, Kit
from negpy.services.development.steps import RunStep, StepTimer, agitate_now, run_steps

_TICK_MS = 200

# The step names of the bundled step lists, marked so that a step shows translated.
_STEP_NAMES = (
    mark("Developer"),
    mark("First Developer"),
    mark("Color Developer"),
    mark("Stop Bath"),
    mark("Fixer"),
    mark("Bleach Bath"),
    mark("Blix"),
    mark("Pre-Bleach"),
    mark("Reversal Bath"),
    mark("Wash"),
    mark("Final Rinse"),
    mark("Stabilizer"),
    mark("Warm-Up"),
    mark("Pre-Heat"),
    mark("Pre-Soak"),
)


def clock_text(remaining: Optional[float], elapsed: float) -> str:
    """The countdown as it shows: time left, time over with a plus sign, or time gone by for a step without a time."""
    if remaining is None:
        return format_dev_time(int(elapsed))
    if remaining >= 0:
        return format_dev_time(math.ceil(remaining - 1e-9))
    return "+" + format_dev_time(int(-remaining))


class StepsCard(QWidget):
    """Step times are typed over while the timer is at rest. A running timer keeps the times it started with.
    Without notes (an AGO run) the card shows each step and its time, and none of the makers' temperatures."""

    def __init__(self, data: DevelopmentData, parent=None, *, clock: Callable[[], float] = time.monotonic) -> None:
        super().__init__(parent)
        self._data = data
        self._clock = clock
        self._process = ""
        self._kit_followed = True
        self._notes = True
        self._notes_shown = True
        self._steps: list[RunStep] = []
        self._edits: list[QLineEdit] = []
        self._timer = StepTimer([])
        self._rung = False
        self._scheme: Optional[AgitationScheme] = None
        self._base_agitation = ""
        self._by_hand = True
        self._context: tuple = ()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(THEME.space_md)

        self.kit_combo = StepCombo()
        self.kit_combo.currentIndexChanged.connect(self._on_kit)
        form_row(layout, tr("Steps"), self.kit_combo, tr("The step list of this run, from a maker's data sheet"))
        self.rows_box = QWidget()
        self._rows_layout = QVBoxLayout(self.rows_box)
        self._rows_layout.setContentsMargins(0, 0, 0, 0)
        self._rows_layout.setSpacing(THEME.space_sm)
        layout.addWidget(self.rows_box)

        self.step_label = body_label()
        layout.addWidget(self.step_label)
        self.clock_label = value_label()
        layout.addWidget(self.clock_label)
        self.agitate_label = hint_label(tr("Agitate now"), "success")
        self.agitate_label.setVisible(False)
        layout.addWidget(self.agitate_label)

        buttons = QHBoxLayout()
        buttons.setSpacing(THEME.space_sm)
        self.start_btn = labeled_action("mdi6.play", tr("Start Timer"), tr("Start Timer: run the countdown of this step"))
        self.start_btn.clicked.connect(self.start)
        self.pause_btn = labeled_action("mdi6.pause", tr("Pause"), tr("Pause: hold the countdown where it is"))
        self.pause_btn.clicked.connect(self.pause)
        self.next_btn = labeled_action("mdi6.skip-next", tr("Next Step"), tr("Next Step: start the countdown of the next step"))
        self.next_btn.clicked.connect(self.next_step)
        self.reset_btn = icon_button("mdi6.restore", tr("Stop the timer and go back to the first step"))
        self.reset_btn.clicked.connect(self.reset)
        for button in (self.start_btn, self.pause_btn, self.next_btn):
            buttons.addWidget(button, 1)
        buttons.addWidget(self.reset_btn)
        layout.addLayout(buttons)

        self.cue_label = hint_label("")
        layout.addWidget(self.cue_label)
        self.kit_note = hint_label("")
        layout.addWidget(self.kit_note)
        self.source_label = SourceLabel()
        layout.addWidget(self.source_label)

        self._ticker = QTimer(self)
        self._ticker.setInterval(_TICK_MS)
        self._ticker.timeout.connect(self.tick)
        self._show()

    # ── context ─────────────────────────────────────────────────────────

    def set_context(
        self,
        process: str,
        default_kit: Optional[Kit],
        developer_seconds: Optional[int],
        *,
        rotary: bool,
        temperature_c: Optional[float],
        use: int,
        base_agitation: str,
        notes: bool = True,
    ) -> None:
        if process != self._process:
            self._process = process
            self._kit_followed = True
            blocked = self.kit_combo.blockSignals(True)
            self.kit_combo.clear()
            for kit in self._data.kits_for(process):
                self.kit_combo.addItem(kit.name, kit.id)
            self.kit_combo.blockSignals(blocked)
        if self._kit_followed and default_kit is not None:
            blocked = self.kit_combo.blockSignals(True)
            self.kit_combo.setCurrentIndex(max(0, self.kit_combo.findData(default_kit.id)))
            self.kit_combo.blockSignals(blocked)
        self._context = (developer_seconds, rotary, temperature_c, use)
        self._base_agitation = base_agitation
        self._by_hand = not rotary
        self._notes = notes
        self._rebuild()

    def kit(self) -> Optional[Kit]:
        return self._data.kit(self.kit_combo.currentData() or "")

    def _on_kit(self, _index: int) -> None:
        self._kit_followed = False
        self._rebuild()

    def _rebuild(self) -> None:
        """Lay the steps out again when they changed, unless the timer is in use."""
        kit = self.kit()
        developer_seconds, rotary, temperature_c, use = self._context or (None, False, None, 0)
        steps = run_steps(kit, rotary=rotary, developer_seconds=developer_seconds, temperature_c=temperature_c, use=use)
        scheme_id = self._base_agitation or (kit.agitation if kit is not None else "")
        self._scheme = self._data.scheme(scheme_id) if self._by_hand else None
        self.cue_label.setText(self._scheme.text if self._scheme is not None else "")
        self.cue_label.setVisible(self._scheme is not None)
        self.kit_note.setText(kit.note if kit is not None else "")
        self.kit_note.setVisible(bool(self.kit_note.text()) and self._notes)
        sources = [(kit.source_name, kit.source)] if kit is not None else []
        if self._scheme is not None and self._scheme.source not in [url for _name, url in sources]:
            sources.append((self._scheme.source_name, self._scheme.source))
        self.source_label.show_sources(sources)
        if (steps == self._steps and self._notes == self._notes_shown) or self.in_use():
            return
        self._notes_shown = self._notes
        # A time the user typed over stays while its step stays. The developer always takes the planned time.
        typed = {
            index: edit.text()
            for index, (edit, old) in enumerate(zip(self._edits, self._steps))
            if index < len(steps) and steps[index].name == old.name and not old.developer and parse_dev_time(edit.text()) != old.seconds
        }
        self._steps = steps
        clear_layout(self._rows_layout)
        self._edits = []
        for index, step in enumerate(steps):
            edit = QLineEdit(typed.get(index, format_dev_time(step.seconds)))
            # DEV_TIME_HINT clips in a field this narrow, so the tooltip names the formats.
            edit.setPlaceholderText(tr("mm:ss"))
            edit.setFixedSize(FIELD_LABEL_WIDTH, default_button_height())
            edit.setToolTip(wrap_tooltip(tr("The time of this step, which you can type over as mm:ss or in minutes")))
            edit.textChanged.connect(lambda _text: self._show())
            # The name takes the room and the time a fixed width: a step name is longer than a field label.
            row = QHBoxLayout()
            row.addWidget(row_name_label(tr(step.name)), 1)
            row.addWidget(edit)
            self._rows_layout.addLayout(row)
            self._edits.append(edit)
            note = step.note if self._notes else ""
            if step.min_seconds and step.seconds:
                span = tr(
                    "The maker's range is {low} to {high}.", low=format_dev_time(step.min_seconds), high=format_dev_time(step.seconds)
                )
                note = f"{span} {note}".strip()
            if note:
                self._rows_layout.addWidget(hint_label(note))
        self._show()

    # ── timer ───────────────────────────────────────────────────────────

    def durations(self) -> list[Optional[int]]:
        return [parse_dev_time(edit.text()) or None for edit in self._edits]

    def in_use(self) -> bool:
        return self._timer.running or self._timer.index > 0 or self._timer.elapsed(self._clock()) > 0

    def start(self) -> None:
        self._timer.start(self._clock())
        self._ticker.start()
        self._show()

    def pause(self) -> None:
        self._timer.pause(self._clock())
        self._ticker.stop()
        self._show()

    def next_step(self) -> None:
        if not self._timer.next(self._clock()):
            self._ticker.stop()
        else:
            self._ticker.start()
        self._rung = False
        self._show()

    def reset(self) -> None:
        self._ticker.stop()
        self._timer = StepTimer(self.durations())
        self._rung = False
        self._show()
        self._rebuild()

    def tick(self) -> None:
        """Ring once when a step reaches its end, and redraw."""
        remaining = self._timer.remaining(self._clock())
        if self._timer.running and remaining is not None and remaining <= 0 and not self._rung:
            self._rung = True
            QApplication.beep()
        self._show()

    def _show(self) -> None:
        if not self.in_use():
            self._timer = StepTimer(self.durations())
        timer, now = self._timer, self._clock()
        steps = len(timer.durations)
        active = self.in_use()
        for edit in self._edits:
            edit.setEnabled(not active)
        self.kit_combo.setEnabled(not active)
        if timer.finished and steps:
            self.step_label.setText(tr("All steps are done."))
            self.clock_label.setText("")
        elif not steps:
            self.step_label.setText(tr("No step list for this process."))
            self.clock_label.setText("")
        else:
            name = tr(self._steps[timer.index].name) if timer.index < len(self._steps) else ""
            self.step_label.setText(tr("Step {index} of {count}: {name}", index=timer.index + 1, count=steps, name=name))
            self.clock_label.setText(clock_text(timer.remaining(now), timer.elapsed(now)))
        developer = not timer.finished and timer.index < len(self._steps) and self._steps[timer.index].developer
        self.agitate_label.setVisible(bool(timer.running and developer and agitate_now(self._scheme, timer.elapsed(now))))
        self.start_btn.setEnabled(bool(steps) and not timer.running and not timer.finished)
        self.pause_btn.setEnabled(timer.running)
        self.next_btn.setEnabled(bool(steps) and not timer.finished)
        self.reset_btn.setEnabled(active or timer.finished)
