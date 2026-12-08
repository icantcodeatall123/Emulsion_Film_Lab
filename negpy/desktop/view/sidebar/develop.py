"""The Develop tab: plan one development run, time it, and log it on the Film Fridge and the Chemistry shelf."""

from __future__ import annotations

import time
from datetime import date
from typing import Callable, Optional

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QVBoxLayout, QWidget

from negpy.desktop.view.styles.theme import THEME
from negpy.desktop.view.widgets.collapsible import CollapsibleSection, make_section
from negpy.desktop.view.widgets.develop_cards import ChemistryCard, FinishCard, SessionCard, TankCard, TimeCard, TimeContext
from negpy.desktop.view.widgets.develop_mixing import MixingCard
from negpy.desktop.view.widgets.develop_timer import StepsCard
from negpy.desktop.view.widgets.sliders import align_slider_columns
from negpy.features.metadata.capture import format_dev_time
from negpy.features.metadata.gear_models import GearLibrary
from negpy.kernel.system.i18n import tr
from negpy.kernel.system.text import count_of
from negpy.services.development.chemistry import needed_volume, tank_fits
from negpy.services.development.models import DevelopmentData
from negpy.services.development.plan import format_c, use_group
from negpy.services.development.run import Run, log_run
from negpy.services.development.store import DevelopmentStore
from negpy.services.inventory.models import Inventory
from negpy.services.inventory.store import InventoryStore


class DevelopSidebar(QWidget):
    """Seven cards over the inventory and the gear library the Inventory tab shows. The cards plan top to bottom:
    each one reads the cards above it."""

    inventory_saved = pyqtSignal()

    def __init__(
        self,
        repo,
        inventory: Inventory,
        library: Callable[[], GearLibrary],
        parent=None,
        *,
        data: Optional[DevelopmentData] = None,
        today: Callable[[], date] = date.today,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        super().__init__(parent)
        self._inventory = inventory
        self._today = today
        self._data = data if data is not None else DevelopmentStore.load()
        self._busy = False

        self.session = SessionCard(inventory, repo)
        self.tank = TankCard(self._data, repo)
        self.chemistry = ChemistryCard(self._data, inventory, repo, today=today)
        self.time = TimeCard(self._data, library, repo)
        self.steps = StepsCard(self._data, clock=clock)
        self.mixing = MixingCard(self._data)
        self.finish = FinishCard(inventory)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(THEME.space_lg)
        self.sections: dict[str, CollapsibleSection] = {
            "session": make_section(repo, tr("Session"), "develop_session", self.session, "mdi6.filmstrip", True),
            "tank": make_section(repo, tr("Tank and Agitation"), "develop_tank", self.tank, "mdi6.sync", True),
            "chemistry": make_section(repo, tr("Chemistry"), "develop_chemistry", self.chemistry, "mdi6.flask-outline", True),
            "time": make_section(repo, tr("Time"), "develop_time", self.time, "mdi6.timer-outline", True),
            "steps": make_section(repo, tr("Steps and Timer"), "develop_steps", self.steps, "mdi6.format-list-numbered", True),
            "mixing": make_section(repo, tr("Mixing Calculator"), "develop_mixing", self.mixing, "mdi6.calculator-variant-outline"),
            "finish": make_section(repo, tr("Log the Run"), "develop_finish", self.finish, "mdi6.clipboard-check-outline", True),
        }
        for section in self.sections.values():
            layout.addWidget(section)
        layout.addStretch(1)
        # One label column across the tab's cards: make_section aligns each card on its own.
        align_slider_columns(self)

        for card in (self.session, self.tank, self.chemistry, self.time):
            card.changed.connect(self._recompute)
        self.chemistry.inventory_saved.connect(self.inventory_saved)
        self.finish.log_requested.connect(self.log)
        self._recompute()

    def refresh_inventory(self) -> None:
        """Read the Film Fridge and the Chemistry shelf again, after another panel changed them."""
        self.session.refresh()
        self.chemistry.refresh()
        self._recompute()

    def refresh_library(self) -> None:
        self.time.refresh_library()
        self._recompute()

    def develop_roll(self, line_id: str = "") -> None:
        """Put one roll of a Film Fridge line in the run. An empty id leaves the run as it is."""
        if line_id and not self.session.counts().get(line_id):
            self.session.set_count(line_id, 1)

    def _recompute(self) -> None:
        if self._busy:
            return
        self._busy = True
        try:
            session, tank = self.session, self.tank
            process, load = session.process(), session.load()
            need = needed_volume(tank.tank(), tank.agitation(), load)
            tank.show_need(need, tank_fits(tank.tank(), load), load.films, process)
            self.chemistry.set_context(process, tank.volume(), session.rolls(), tank.rotary())
            chemistry = self.chemistry.state()
            self.time.set_context(
                TimeContext(
                    process=process,
                    push=session.push(),
                    agitation=tank.agitation(),
                    rotary_percent=tank.rotary_percent(),
                    chemistry=chemistry,
                    film_names=tuple(session.film_names()),
                )
            )
            plan, base, ago = self.time.plan(), self.time.base(), self.time.ago()
            self.steps.set_context(
                process,
                chemistry.kit or self._data.step_list(process, chemistry.product, base.agitation),
                plan.seconds,
                rotary=tank.rotary(),
                temperature_c=None if ago else self.time.temperature(),
                use=use_group(chemistry.kit, chemistry.batch),
                base_agitation=base.agitation,
                notes=not ago,
            )
            self.finish.show_run(process, chemistry.batch, self._summary(), self._missing())
        finally:
            self._busy = False

    def _missing(self) -> str:
        if self.session.load().films == 0:
            return tr("Choose the rolls of this run on the Session card.")
        if not self.chemistry.state().developer_name:
            return tr("Choose or name the developer on the Chemistry card.")
        return ""

    def _summary(self) -> str:
        chemistry, seconds = self.chemistry.state(), self.time.plan().seconds
        parts = [
            count_of(self.session.load().films, "film"),
            " ".join(part for part in (chemistry.developer_name, "" if chemistry.batch else chemistry.dilution) if part),
            format_dev_time(seconds) if seconds is not None else tr("no time"),
            "" if self.time.ago() else format_c(self.time.temperature()),
        ]
        return " · ".join(part for part in parts if part)

    def log(self) -> None:
        """Log the run as planned, save it, and tell the panels that show the inventory."""
        chemistry, session = self.chemistry.state(), self.session
        if self._missing():
            return
        run = Run(
            developer_id=chemistry.batch.id if chemistry.batch else "",
            developer_name=chemistry.developer_name,
            bath_ids=self.finish.bath_ids(),
            lines=tuple(session.counts().items()),
            other_films=session.other_films(),
            other_film_name=session.other_name.text(),
            process_id=self.time.recipe_id(),
            dilution=chemistry.dilution,
            time_seconds=self.time.plan().seconds,
            temperature_c=self.time.run_temperature(),
            push_pull=session.push(),
        )
        logged = log_run(self._inventory, run, self._today())
        if not logged:
            self.finish.show_status(tr("Nothing was logged. Check the rolls and the developer."), "warning")
            return
        InventoryStore.save(self._inventory)
        session.clear()
        self.refresh_inventory()
        self.finish.show_status(tr("Logged {value}.", value=count_of(logged, "film")))
        self.inventory_saved.emit()
