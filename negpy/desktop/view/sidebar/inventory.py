"""The Inventory tab: the Gear Bag, the Film Fridge and the Chemistry shelf, each on a sub-tab of its own."""

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QVBoxLayout, QWidget

from negpy.desktop.view.widgets.chemistry_panel import ChemistryPanel
from negpy.desktop.view.widgets.collapsible import CollapsibleSection, make_section
from negpy.desktop.view.widgets.film_fridge_panel import FilmFridgePanel
from negpy.desktop.view.widgets.gear_library_panel import GearLibraryPanel
from negpy.desktop.view.widgets.sub_tabs import SubTabs, tab_page
from negpy.kernel.system.i18n import tr
from negpy.services.inventory.store import InventoryStore

_TAB_ICONS = {
    "gear": "mdi6.bag-personal-outline",
    "film_fridge": "mdi6.fridge-outline",
    "chemistry": "mdi6.flask-outline",
}
# A card header takes a solid glyph, as every other card does; the tab strip keeps the outline set.
_CARD_ICONS = {"film_fridge": "mdi6.snowflake", "chemistry": "mdi6.flask-outline"}


class InventorySidebar(QWidget):
    """One inventory and one gear library under three sub-tabs. The Gear Bag card is the gear panel's own:
    what it lists is what the Film Fridge, the Chemistry shelf and the Metadata pickers offer."""

    gear_library_saved = pyqtSignal()
    # The Develop tab, with one roll of a Film Fridge line in the run, or with the run as it is for "".
    develop_requested = pyqtSignal(str)

    def __init__(self, repo, gear_panel: GearLibraryPanel):
        super().__init__()
        self._gear_panel = gear_panel
        self.inventory = InventoryStore.load()
        library = gear_panel.library()
        self.fridge = FilmFridgePanel(self.inventory, library, repo=repo)
        self.chemistry = ChemistryPanel(self.inventory, library, repo=repo)

        self.sections: dict[str, CollapsibleSection] = {
            "gear": gear_panel.sections["items"],
            "film_fridge": make_section(repo, tr("Film Fridge"), "film_fridge", self.fridge, _CARD_ICONS["film_fridge"], collapsible=False),
            "chemistry": make_section(repo, tr("Chemistry"), "chemistry", self.chemistry, _CARD_ICONS["chemistry"], collapsible=False),
        }
        titles = {"gear": tr("Gear Bag"), "film_fridge": tr("Film Fridge"), "chemistry": tr("Chemistry")}
        self.tabs = SubTabs(repo, "inventory_tab", [(key, titles[key], _TAB_ICONS[key], tab_page(self.sections[key])) for key in titles])

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.tabs)

        self.chemistry.develop_requested.connect(lambda: self.develop_requested.emit(""))
        self.chemistry.run_removed.connect(self.fridge.refresh)
        self.fridge.gear_library_saved.connect(gear_panel.reload_library)
        self.fridge.gear_library_saved.connect(self.gear_library_saved.emit)
        self.fridge.gear_edit_requested.connect(self._edit_gear_item)
        gear_panel.library_changed.connect(self.fridge.refresh_gear)

    def show_tab(self, key: str) -> None:
        self.tabs.show_tab(key)

    def refresh_inventory(self) -> None:
        """Show the inventory again, after the Develop tab changed it."""
        self.fridge.refresh()
        self.chemistry.refresh()

    def _edit_gear_item(self, category: str, item_id: str) -> None:
        self.tabs.show_tab("gear")
        self._gear_panel.items.edit_item(category, item_id)
