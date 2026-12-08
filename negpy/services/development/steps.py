"""The baths of one run with their times, the countdown through them, and the agitation cue for work by hand."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence

from negpy.services.development.models import ONLY_HAND, ONLY_ROTARY, ROLE_DEVELOPER, AgitationScheme, Kit, Step
from negpy.services.development.plan import CHART_TOLERANCE_C


@dataclass(frozen=True)
class RunStep:
    """One bath as this run takes it. `seconds` is None where the maker prints no time."""

    name: str
    seconds: Optional[int] = None
    min_seconds: Optional[int] = None  # the short end of the maker's range
    developer: bool = False
    note: str = ""


def _step_seconds(step: Step, rotary: bool, temperature_c: Optional[float], use: int) -> Optional[int]:
    seconds, by_use = step.seconds, step.by_use
    if rotary and step.rotary_seconds is not None:
        seconds = step.rotary_seconds
    if temperature_c is not None:
        for at in step.at:
            if abs(at.c - temperature_c) <= CHART_TOLERANCE_C:
                seconds = at.seconds if at.seconds is not None else seconds
                by_use = at.by_use or by_use
    if by_use:
        # Past the uses the maker lists, the last listed time stands.
        seconds = by_use[min(max(use, 0), len(by_use) - 1)]
    return seconds


def run_steps(
    kit: Optional[Kit],
    *,
    rotary: bool,
    developer_seconds: Optional[int],
    temperature_c: Optional[float] = None,
    use: int = 0,
) -> list[RunStep]:
    """The steps of `kit` for one run: the developer takes the planned time, a reused bath the time of its use."""
    if kit is None:
        return []
    steps = []
    for step in kit.steps:
        if step.only == (ONLY_HAND if rotary else ONLY_ROTARY):
            continue
        developer = step.role == ROLE_DEVELOPER
        seconds = developer_seconds if developer else _step_seconds(step, rotary, temperature_c, use)
        steps.append(RunStep(step.name, seconds, None if developer else step.min_seconds, developer, step.note))
    return steps


def agitate_now(scheme: Optional[AgitationScheme], elapsed: float) -> bool:
    """Whether `elapsed` seconds into the developer falls in one of the scheme's agitation windows."""
    if scheme is None or elapsed < 0:
        return False
    if elapsed < scheme.initial_seconds:
        return True
    if scheme.every_seconds <= 0 or scheme.for_seconds <= 0:
        return False
    return elapsed % scheme.every_seconds < scheme.for_seconds


class StepTimer:
    """A countdown through a list of step times, on a clock the caller reads. A step without a time counts up."""

    def __init__(self, durations: Sequence[Optional[int]]) -> None:
        self.durations = list(durations)
        self.index = 0
        self.running = False
        self._banked = 0.0
        self._since: Optional[float] = None

    @property
    def finished(self) -> bool:
        return self.index >= len(self.durations)

    def elapsed(self, now: float) -> float:
        return self._banked + (now - self._since if self.running and self._since is not None else 0.0)

    def remaining(self, now: float) -> Optional[float]:
        """Seconds left in the step, negative once it has run over. None for a step without a time, and at the end."""
        duration = None if self.finished else self.durations[self.index]
        return None if duration is None else duration - self.elapsed(now)

    def start(self, now: float) -> None:
        if not self.finished and not self.running:
            self.running = True
            self._since = now

    def pause(self, now: float) -> None:
        if self.running:
            self._banked = self.elapsed(now)
            self.running = False
            self._since = None

    def next(self, now: float) -> bool:
        """Move to the next step and start it. False once the last step is done."""
        if self.finished:
            return False
        self.index += 1
        self._banked = 0.0
        self.running = not self.finished
        self._since = now if self.running else None
        return not self.finished

    def reset(self) -> None:
        self.index = 0
        self.running = False
        self._banked = 0.0
        self._since = None
