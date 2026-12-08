"""The Film Fridge and Chemistry panels, the Inventory tab that holds them, and their files on disk."""

import json
from datetime import date

import pytest
from PyQt6.QtWidgets import QDialog, QHBoxLayout, QListWidget

from conftest import FakeRepo
from negpy.desktop.view.sidebar.inventory import InventorySidebar
from negpy.desktop.view.widgets import chemistry_panel as chemistry_module
from negpy.desktop.view.widgets.chemistry_panel import AddChemistryDialog, ChemistryPanel, compensation_note
from negpy.desktop.view.widgets.film_fridge_panel import FilmFridgePanel
from negpy.desktop.view.widgets.gear_library_panel import GearLibraryPanel
from negpy.desktop.view.widgets.roll_settings_dialog import RollSettingsDialog
from negpy.domain.models import WorkspaceConfig
from negpy.features.metadata.gear_models import Accessory, Camera, DevelopmentProcess, FilmStock, GearLibrary
from negpy.kernel.system.config import APP_CONFIG
from negpy.services.assets.gear import GearProfiles
from negpy.services.development.models import Kit, Product
from negpy.services.development.store import DevelopmentStore
from negpy.services.inventory.logic import DevelopmentPlan, log_development
from negpy.services.inventory.models import (
    COMP_PERCENT,
    COMP_SECONDS,
    FILM_DEVELOPED,
    ChemistryBatch,
    ChemistryUse,
    FilmRecord,
    FridgeItem,
    Inventory,
)
from negpy.services.inventory.store import InventoryStore

TODAY = date(2026, 11, 18)


@pytest.fixture(autouse=True)
def gear_dir(monkeypatch, tmp_path):
    path = tmp_path / "gear"
    monkeypatch.setattr(APP_CONFIG, "gear_dir", str(path))
    monkeypatch.setattr(GearProfiles, "_library_cache", None)
    monkeypatch.setattr(DevelopmentStore, "_cache", None)
    return path


@pytest.fixture
def library() -> GearLibrary:
    return GearLibrary(
        cameras=[Camera(id="cam", make="Leica", model="M6"), Camera(id="cam-catalog", make="Nikon", model="FM2", is_bundled=True)],
        film_stocks=[FilmStock(id="film", manufacturer="Kodak", stock_name="Gold 200", iso=200)],
        processes=[DevelopmentProcess(id="proc", developer="C-41", dilution="stock", time_seconds=210, temperature_c=38.0)],
    )


def _inventory() -> Inventory:
    return Inventory(
        fridge=[
            FridgeItem(id="a", film_stock_id="film", film="Kodak Gold 200", format="35mm", quantity=3, expires="2027-03"),
            FridgeItem(id="b", film="Tri-X 400", format="120", quantity=0, expires="2026-06"),
        ],
        films=[FilmRecord(id="f", film_stock_id="film", film="Kodak Gold 200", format="35mm", camera="Leica M6", loaded_on="2026-11-02")],
        chemistry=[
            ChemistryBatch(
                id="dev",
                name="C-41 Developer",
                kind="Developer",
                process="C-41",
                mixed_on="2026-11-01",
                capacity_rolls=16,
                base_time_seconds=195,
                comp_mode=COMP_PERCENT,
                comp_amount=2,
                uses=[ChemistryUse(id="u", date="2026-11-05", rolls=5)],
            ),
            ChemistryBatch(id="blix", name="C-41 Blix", kind="Blix", process="C-41"),
            ChemistryBatch(id="fix", name="Fixer", kind="Fixer", process="B&W"),
        ],
    )


def _record(**fields) -> dict:
    """A fridge file's roll record with every key an earlier version wrote."""
    return {
        "id": "f",
        "filmStockId": "film",
        "film": "Kodak Gold 200",
        "format": "35mm",
        "cameraId": "",
        "camera": "Leica M6",
        "loadedOn": "2026-11-02",
        "status": "Developed",
        "pushPull": 0,
        "notes": "",
        "developedOn": "",
        "processId": "",
        "chemistryId": "",
        "developer": "",
        "dilution": "",
        "timeSeconds": None,
        "temperatureC": None,
        **fields,
    }


class TestStore:
    def test_an_inventory_round_trips_through_its_files(self, gear_dir):
        InventoryStore.save(_inventory())

        loaded = InventoryStore.load()

        assert loaded == _inventory()
        assert sorted(p.name for p in gear_dir.iterdir()) == ["chemistry.json", "film_fridge.json"]

    def test_no_files_is_an_empty_inventory(self):
        assert InventoryStore.load() == Inventory()

    def test_a_damaged_file_reads_as_empty(self, gear_dir):
        gear_dir.mkdir()
        (gear_dir / "film_fridge.json").write_text("{not json", encoding="utf-8")
        (gear_dir / "chemistry.json").write_text(json.dumps(["a list"]), encoding="utf-8")
        assert InventoryStore.load() == Inventory()

    def test_unknown_choices_fall_back_to_a_known_one(self, gear_dir):
        gear_dir.mkdir()
        (gear_dir / "film_fridge.json").write_text(
            json.dumps({"stock": [{"storage": "Garage", "quantity": -4}], "films": [{"status": "Lost"}]}), encoding="utf-8"
        )
        (gear_dir / "chemistry.json").write_text(
            json.dumps({"batches": [{"kind": "Soup", "compMode": "magic", "compEvery": 0}]}), encoding="utf-8"
        )

        loaded = InventoryStore.load()

        # A roll in an unknown state is not developed, so it goes back on the line of its (unnamed) film.
        assert (loaded.fridge[0].storage, loaded.fridge[0].quantity, loaded.films) == ("Fridge", 1, [])
        assert (loaded.chemistry[0].kind, loaded.chemistry[0].comp_mode, loaded.chemistry[0].comp_every) == ("Other", "none", 1.0)

    def test_a_roll_in_a_camera_goes_back_in_stock_once_and_never_loses_its_film(self, gear_dir):
        gear_dir.mkdir()
        before = {
            "stock": [{"id": "a", "filmStockId": "film", "film": "Kodak Gold 200", "format": "35mm", "quantity": 3}],
            "films": [
                _record(id="loaded", status="Loaded"),
                _record(id="exposed", status="Exposed", notes="Paris"),
                _record(id="hp5", filmStockId="", film="Ilford HP5 Plus", format="120", status="Exposed", price=7.5, exposures=10),
                _record(id="done", status="Developed", developer="C-41 Developer"),
            ],
        }
        (gear_dir / "film_fridge.json").write_text(json.dumps(before), encoding="utf-8")

        loaded = InventoryStore.load()

        assert [(item.film, item.format, item.quantity) for item in loaded.fridge] == [
            ("Kodak Gold 200", "35mm", 5),
            ("Ilford HP5 Plus", "120", 1),
        ]
        assert (loaded.fridge[1].price, loaded.fridge[1].exposures) == (7.5, 10)
        assert [record.id for record in loaded.films] == ["done"]
        assert InventoryStore.load() == loaded
        raw = json.loads((gear_dir / "film_fridge.json").read_text(encoding="utf-8"))
        assert [entry["quantity"] for entry in raw["stock"]] == [5, 1]
        assert [entry["id"] for entry in raw["films"]] == ["done"]

    def test_a_file_without_the_cost_and_alert_keys_loads_and_saves_unchanged(self, gear_dir):
        before = {
            "stock": [
                {
                    "id": "a",
                    "filmStockId": "film",
                    "film": "Kodak Gold 200",
                    "format": "35mm",
                    "quantity": 3,
                    "expires": "2027-03",
                    "storage": "Fridge",
                    "notes": "",
                }
            ],
            "films": [_record()],
        }
        gear_dir.mkdir()
        (gear_dir / "film_fridge.json").write_text(json.dumps(before), encoding="utf-8")

        loaded = InventoryStore.load()
        InventoryStore.save_fridge(loaded)

        assert (loaded.expiry_warning_days, loaded.currency) == (90, "")
        assert (loaded.fridge[0].price, loaded.fridge[0].exposures, loaded.films[0].price, loaded.films[0].exposures) == (None,) * 4
        assert json.loads((gear_dir / "film_fridge.json").read_text(encoding="utf-8")) == before

    def test_the_cost_and_the_fridge_settings_round_trip_through_the_file(self, gear_dir):
        inventory = _inventory()
        inventory.expiry_warning_days = 30
        inventory.currency = "€"
        inventory.fridge[0].price = 12.5
        inventory.fridge[0].exposures = 24
        inventory.films[0].price = 11.0
        InventoryStore.save(inventory)

        assert InventoryStore.load() == inventory
        raw = json.loads((gear_dir / "film_fridge.json").read_text(encoding="utf-8"))
        assert (raw["expiryWarningDays"], raw["currency"]) == (30, "€")
        assert (raw["stock"][0]["price"], raw["stock"][0]["exposures"], raw["films"][0]["price"]) == (12.5, 24, 11.0)
        assert not {"price", "exposures"} & set(raw["stock"][1])
        assert "exposures" not in raw["films"][0]

    def test_unreadable_fridge_settings_take_their_defaults(self, gear_dir):
        gear_dir.mkdir()
        (gear_dir / "film_fridge.json").write_text(json.dumps({"expiryWarningDays": "soon", "currency": None}), encoding="utf-8")

        loaded = InventoryStore.load()

        assert (loaded.expiry_warning_days, loaded.currency) == (90, "")

    def test_the_gear_library_keeps_flashes_filters_and_accessories(self):
        library = GearLibrary(
            flashes=[Accessory(id="fl", make="Godox", model="V1", serial_number="123")],
            filters=[Accessory(id="fi", display_name="Yellow 022")],
            accessories=[Accessory(id="ac", display_name="Sekonic L-308")],
        )
        GearProfiles.save_library(library)
        GearProfiles._library_cache = None

        loaded = GearProfiles.load_library()

        assert [(f.id, f.resolved_display_name, f.serial_number) for f in loaded.flashes] == [("fl", "Godox V1", "123")]
        assert [f.resolved_display_name for f in loaded.filters] == ["Yellow 022"]
        assert [a.id for a in loaded.accessories] == ["ac"]


class TestFilmFridgePanel:
    @pytest.fixture
    def panel(self, library) -> FilmFridgePanel:
        return FilmFridgePanel(_inventory(), library, repo=FakeRepo(), today=lambda: TODAY)

    def test_it_lists_the_stock_and_flags_expired_film(self, panel):
        rows = [panel.stock_list.item(i) for i in range(panel.stock_list.count())]
        assert [row.text() for row in rows] == ["3 × Kodak Gold 200 · 35mm · expires 2027-03", "0 × Tri-X 400 · 120 · expires 2026-06"]
        assert rows[0].toolTip() == ""
        assert "expiry" in rows[1].toolTip()

    def test_the_panel_holds_the_stock_and_no_rolls_out_of_it(self, panel):
        assert panel.findChildren(QListWidget) == [panel.stock_list]
        assert "Develop tab" in panel.findChildren(type(panel.stock_empty))[0].text()

    def test_search_filters_the_stock(self, panel):
        panel.search.setText("tri")
        assert panel.stock_list.count() == 1
        assert panel.stock_list.item(0).text().startswith("0 × Tri-X")

    def test_an_empty_fridge_says_so(self, library):
        panel = FilmFridgePanel(Inventory(), library, repo=FakeRepo(), today=lambda: TODAY)
        assert not panel.stock_empty.isHidden()
        assert panel.stock_list.isHidden()
        assert panel.stock_form.isHidden() and panel.details_hint.isHidden()

    def test_a_search_that_hides_every_film_hides_the_form_under_a_hint(self, panel):
        assert not panel.stock_form.isHidden() and panel.details_hint.isHidden()
        panel.search.setText("no such film")
        assert panel.stock_form.isHidden() and not panel.details_hint.isHidden()
        assert not panel.dup_btn.isEnabled() and panel.add_btn.isEnabled()

    def test_the_list_actions_sit_on_the_details_row(self, panel):
        row = next(
            layout
            for layout in panel.findChildren(QHBoxLayout)
            if any(layout.itemAt(k).widget() and layout.itemAt(k).widget().text() == "DETAILS" for k in range(layout.count()))
        )
        buttons = [row.itemAt(k).layout().itemAt(0).widget() for k in range(1, row.count())]
        assert buttons == [panel.add_btn, panel.dup_btn, panel.del_btn]

    def test_editing_the_form_writes_the_line(self, panel):
        panel.quantity_spin.setValue(7)
        panel.expires_edit.setText("2028-01")
        panel.storage_choice.setCurrentIndex(panel.storage_choice.findData("Freezer"))
        panel.stock_notes.setText("bulk")

        item = InventoryStore.load().get_fridge_item("a")
        assert (item.quantity, item.expires, item.storage, item.notes) == (7, "2028-01", "Freezer", "bulk")
        assert panel.stock_list.item(0).text() == "7 × Kodak Gold 200 · 35mm · expires 2028-01"

    def test_a_half_typed_expiry_keeps_the_stored_one(self, panel):
        panel.expires_edit.setText("2028-1x")
        assert panel.inventory().get_fridge_item("a").expires == "2027-03"
        assert panel.expires_edit.styleSheet()

    def test_picking_a_film_stock_names_the_line(self, panel):
        panel.add_btn.click()
        panel.film_combo._commit_id("film")

        item = panel.inventory().fridge[-1]
        assert (item.film_stock_id, item.film, item.format) == ("film", "Kodak Gold 200", "35mm")

    def test_duplicate_and_delete(self, panel, monkeypatch):
        panel.dup_btn.click()
        assert [item.film for item in panel.inventory().fridge] == ["Kodak Gold 200", "Kodak Gold 200", "Tri-X 400"]
        assert len({item.id for item in panel.inventory().fridge}) == 3

        monkeypatch.setattr("negpy.desktop.view.widgets.film_fridge_panel.confirm_delete_named", lambda *a, **k: True)
        panel.del_btn.click()
        assert [item.film for item in panel.inventory().fridge] == ["Kodak Gold 200", "Tri-X 400"]

    def test_a_scanned_roll_links_its_developed_record(self, panel):
        panel.inventory().films.append(FilmRecord(id="g", film="Kodak Gold 200", roll_id="roll-1"))

        panel.link_roll("f", "roll-1")

        stored = InventoryStore.load()
        assert (stored.get_film("f").roll_id, stored.get_film("g").roll_id) == ("roll-1", "")


class TestFridgeAlerts:
    def _panel(self, library, *items: FridgeItem, **settings) -> FilmFridgePanel:
        return FilmFridgePanel(Inventory(fridge=list(items), **settings), library, repo=FakeRepo(), today=lambda: TODAY)

    def test_all_is_well_shows_no_alert_line(self, library):
        panel = FilmFridgePanel(_inventory(), library, repo=FakeRepo(), today=lambda: TODAY)
        assert panel.alert_label.isHidden()
        assert panel.warning_spin.value() == 90

    def test_a_line_inside_the_window_shows_an_advisory(self, library):
        panel = self._panel(library, FridgeItem(film="Gold 200", expires="2026-12"), FridgeItem(film="HP5", expires="2026-11-18"))

        assert panel.stock_list.item(0).toolTip() == "This film expires in 43 days."
        assert panel.stock_list.item(1).toolTip() == "This film expires today."
        assert not panel.alert_label.isHidden()
        assert panel.alert_label.text() == "2 films expire within 90 days"
        assert panel.alert_label.property("hint") == "warning"

    def test_the_alert_line_counts_soon_and_past(self, library):
        panel = self._panel(
            library,
            FridgeItem(expires="2026-12"),
            FridgeItem(expires="2026-10", quantity=2),
            FridgeItem(expires="2026-09", quantity=0),
        )
        assert panel.alert_label.text() == "1 film expires within 90 days · 1 film is past the expiry date"
        assert "expiry" in panel.stock_list.item(2).toolTip()

    def test_an_edit_shows_and_hides_the_alert_line(self, library):
        panel = FilmFridgePanel(_inventory(), library, repo=FakeRepo(), today=lambda: TODAY)

        panel.expires_edit.setText("2026-12")
        assert panel.alert_label.text() == "1 film expires within 90 days"

        panel.storage_choice.setCurrentIndex(panel.storage_choice.findData("Freezer"))
        assert panel.alert_label.isHidden()
        assert panel.stock_list.item(0).toolTip() == ""

        panel.expires_edit.setText("2026-10")
        assert panel.alert_label.text() == "1 film is past the expiry date"

        panel.quantity_spin.setValue(0)
        assert panel.alert_label.isHidden()

    def test_the_window_is_edited_in_the_panel_and_saved_with_the_fridge(self, library):
        panel = FilmFridgePanel(_inventory(), library, repo=FakeRepo(), today=lambda: TODAY)

        panel.warning_spin.setValue(200)

        assert InventoryStore.load().expiry_warning_days == 200
        assert panel.stock_list.item(0).toolTip() == "This film expires in 133 days."
        assert panel.alert_label.text() == "1 film expires within 200 days"

        panel.warning_spin.setValue(0)
        assert panel.alert_label.isHidden()
        assert panel.stock_list.item(0).toolTip() == ""

    def test_a_stored_window_loads_into_the_panel(self, library):
        panel = self._panel(library, FridgeItem(expires="2026-12"), expiry_warning_days=30, currency="kr")
        assert (panel.warning_spin.value(), panel.currency_edit.text()) == (30, "kr")
        assert panel.alert_label.isHidden()

    def test_the_freezer_choice_says_it_gets_no_early_warning(self, library):
        panel = self._panel(library)
        assert "no warning before its expiry date" in panel.storage_choice._tips[panel.storage_choice.findData("Freezer")]


class TestFridgeCost:
    @pytest.fixture
    def panel(self, library) -> FilmFridgePanel:
        return FilmFridgePanel(_inventory(), library, repo=FakeRepo(), today=lambda: TODAY)

    def test_a_fridge_without_prices_shows_no_cost(self, panel):
        assert (panel.price_edit.text(), panel.exposures_edit.text()) == ("", "")
        assert panel.exposures_edit.placeholderText() == "36 for this format"
        assert panel.stock_cost.isHidden()
        assert panel.value_label.isHidden()

    def test_price_and_exposures_save_and_load(self, panel):
        panel.price_edit.setText("7,2")
        assert InventoryStore.load().get_fridge_item("a").price == 7.2
        assert panel.stock_cost.text() == "Cost: 7.20 per roll · 0.20 per frame"

        panel.exposures_edit.setText("24")
        assert InventoryStore.load().get_fridge_item("a").exposures == 24
        assert panel.stock_cost.text() == "Cost: 7.20 per roll · 0.30 per frame"

        panel.stock_list.setCurrentRow(1)
        assert (panel.price_edit.text(), panel.exposures_edit.text()) == ("", "")
        assert panel.exposures_edit.placeholderText() == "12 for this format"
        assert panel.stock_cost.isHidden()

        panel.stock_list.setCurrentRow(0)
        assert (panel.price_edit.text(), panel.exposures_edit.text()) == ("7.20", "24")
        assert not panel.stock_cost.isHidden()

    def test_an_empty_field_clears_the_value(self, panel):
        panel.price_edit.setText("12")
        panel.exposures_edit.setText("24")
        panel.price_edit.setText("")
        panel.exposures_edit.setText("")

        item = InventoryStore.load().get_fridge_item("a")
        assert (item.price, item.exposures) == (None, None)
        assert panel.stock_cost.isHidden()

    def test_a_half_typed_price_keeps_the_stored_one(self, panel):
        panel.price_edit.setText("12")
        panel.price_edit.setText("12x")
        panel.exposures_edit.setText("0")

        item = panel.inventory().get_fridge_item("a")
        assert (item.price, item.exposures) == (12.0, None)
        assert panel.price_edit.styleSheet() and panel.exposures_edit.styleSheet()

    def test_the_usual_count_follows_the_format(self, panel):
        panel.price_edit.setText("12")
        panel.format_combo.setCurrentIndex(panel.format_combo.findData("120"))
        assert panel.exposures_edit.placeholderText() == "12 for this format"
        assert panel.stock_cost.text() == "Cost: 12.00 per roll · 1.00 per frame"

        panel.format_combo.setCurrentIndex(panel.format_combo.findData("Other"))
        assert panel.exposures_edit.placeholderText() == ""
        assert panel.stock_cost.text() == "Cost: 12.00 per roll"

        panel.format_combo.setCurrentIndex(panel.format_combo.findData("4×5"))
        assert panel.stock_cost.text() == "Cost: 12.00 per frame"

    def test_the_value_line_sums_the_priced_lines_and_counts_the_rest(self, panel):
        panel.price_edit.setText("10")
        assert not panel.value_label.isHidden()
        assert panel.value_label.text() == "Value of the film in stock: 30.00"

        panel.stock_list.setCurrentRow(1)
        panel.quantity_spin.setValue(2)
        assert panel.value_label.text() == "Value of the film in stock: 30.00 · 1 film has no price"

        panel.price_edit.setText("8.5")
        assert panel.value_label.text() == "Value of the film in stock: 47.00"

        panel.price_edit.setText("")
        panel.stock_list.setCurrentRow(0)
        panel.price_edit.setText("")
        assert panel.value_label.isHidden()

    def test_the_currency_is_saved_with_the_fridge_and_shown_with_every_price(self, panel):
        panel.price_edit.setText("18")

        panel.currency_edit.setText("$")
        assert InventoryStore.load().currency == "$"
        assert panel.stock_cost.text() == "Cost: $18.00 per roll · $0.50 per frame"
        assert panel.value_label.text() == "Value of the film in stock: $54.00"

        panel.currency_edit.setText("EUR")
        assert panel.stock_cost.text() == "Cost: 18.00 EUR per roll · 0.50 EUR per frame"

    def test_the_fridge_settings_sit_behind_a_fold(self, panel):
        assert not panel.settings_fold.is_open()
        assert panel.settings_fold.isAncestorOf(panel.warning_spin) and panel.settings_fold.isAncestorOf(panel.currency_edit)


class _Dialog:
    """AddChemistryDialog's stand-in: accepts at once and gives the batch it was handed."""

    made: list = []

    def __init__(self, batch, accepted=True):
        self._batch, self._accepted = batch, accepted

    def __call__(self, *args, **kwargs):
        _Dialog.made.append(kwargs)
        return self

    def exec(self):
        return QDialog.DialogCode.Accepted if self._accepted else QDialog.DialogCode.Rejected

    def batch(self):
        return self._batch


class TestChemistryPanel:
    @pytest.fixture
    def panel(self, library) -> ChemistryPanel:
        return ChemistryPanel(_inventory(), library, repo=FakeRepo(), today=lambda: TODAY)

    def test_it_lists_the_batches_with_their_use(self, panel):
        assert [panel.batch_list.item(i).text() for i in range(panel.batch_list.count())] == [
            "C-41 Developer · 5 of 16 rolls",
            "C-41 Blix",
            "Fixer",
        ]

    def test_a_developer_shows_the_time_the_next_run_needs(self, panel):
        assert panel.next_label.text() == "Next development: 3:35"
        assert "10%" in panel.note_label.text()
        assert "17 days" in panel.status_label.text()

    def test_the_note_explains_the_time(self):
        fresh = ChemistryBatch(comp_mode=COMP_PERCENT, comp_amount=2)
        assert compensation_note(fresh, None) == "Enter a base time to see the time this run needs."
        assert "No time is added yet" in compensation_note(fresh, 195)
        used = ChemistryBatch(comp_mode="seconds", comp_amount=15, comp_every=4, uses=[ChemistryUse(rolls=8)])
        assert compensation_note(used, 195) == "Base time 3:15, plus 30 s for the 8 rolls through this batch."

    def test_a_bath_that_is_not_a_developer_has_no_time_fields(self, panel):
        panel.batch_list.setCurrentRow(1)
        assert panel.time_box.isHidden()
        assert panel.next_label.isHidden()

    def test_editing_the_rule_updates_the_time_and_saves(self, panel):
        panel.amount_spin.setValue(4)
        assert panel.next_label.text() == "Next development: 3:54"
        assert InventoryStore.load().get_chemistry("dev").comp_amount == 4

        panel.comp_choice.setCurrentIndex(panel.comp_choice.findData("none"))
        assert panel.next_label.text() == "Next development: 3:15"
        assert panel.comp_box.isHidden()

    def test_a_half_typed_time_keeps_the_stored_one(self, panel):
        panel.base_time_edit.setText("3:")
        assert panel.inventory().get_chemistry("dev").base_time_seconds == 195
        panel.base_time_edit.setText("")
        assert panel.inventory().get_chemistry("dev").base_time_seconds is None

    def test_one_shot_hides_the_capacity(self, panel):
        panel.one_shot_btn.setChecked(True)
        assert panel.capacity_spin.isHidden()
        assert panel.batch_list.item(0).text() == "C-41 Developer · 5 rolls"

    def test_add_takes_the_batch_the_makers_list_gives(self, panel, monkeypatch):
        batch = ChemistryBatch(name="Ilford ID-11 stock", product_id="ilford-id11", mixed_on="2026-11-18", capacity_rolls=5)
        monkeypatch.setattr(chemistry_module, "AddChemistryDialog", _Dialog(batch))

        panel.add_btn.click()

        assert panel.inventory().chemistry[-1] is batch
        assert panel.batch_list.currentRow() == 3 and panel.name_edit.text() == "Ilford ID-11 stock"
        assert InventoryStore.load().get_chemistry(batch.id) == batch
        assert _Dialog.made[-1]["repo"] is panel._repo and _Dialog.made[-1]["today"] == TODAY

    def test_a_custom_batch_is_blank_and_mixed_today(self, panel, monkeypatch):
        monkeypatch.setattr(chemistry_module, "AddChemistryDialog", _Dialog(None))
        panel.add_btn.click()
        batch = panel.inventory().chemistry[-1]
        assert (batch.name, batch.product_id, batch.mixed_on) == ("", "", "2026-11-18")
        assert panel.batch_list.currentRow() == 3

    def test_a_canceled_add_adds_nothing(self, panel, monkeypatch):
        monkeypatch.setattr(chemistry_module, "AddChemistryDialog", _Dialog(None, accepted=False))
        panel.add_btn.click()
        assert len(panel.inventory().chemistry) == 3

    def test_duplicate_mixes_a_fresh_batch_with_an_empty_log(self, panel):
        panel.dup_btn.click()
        fresh = panel.inventory().chemistry[1]
        assert (fresh.name, fresh.comp_amount, fresh.uses, fresh.mixed_on) == ("C-41 Developer", 2, [], "2026-11-18")
        assert fresh.id != "dev"

    def test_a_retired_batch_leaves_the_list_until_asked_for(self, panel):
        assert panel.show_retired_btn.isHidden()
        panel.retired_btn.setChecked(True)
        assert panel.batch_list.count() == 2
        assert not panel.show_retired_btn.isHidden() and panel.show_retired_btn.text().strip() == "Show Retired"
        panel.show_retired_btn.setChecked(True)
        assert panel.batch_list.count() == 3

    def test_an_empty_shelf_shows_no_form_and_no_use_log(self, library):
        panel = ChemistryPanel(Inventory(), library, repo=FakeRepo(), today=lambda: TODAY)
        assert not panel.empty_hint.isHidden()
        for widget in (panel.form, panel.details_hint, panel.use_header, panel.use_del_btn, panel.show_retired_btn):
            assert widget.isHidden()

    def test_a_shelf_of_retired_batches_says_where_they_are(self, library):
        inventory = Inventory(chemistry=[ChemistryBatch(name="Old", retired=True)])
        panel = ChemistryPanel(inventory, library, repo=FakeRepo(), today=lambda: TODAY)
        assert "Show Retired" in panel.empty_hint.text() and not panel.show_retired_btn.isHidden()

    def test_removing_a_use_takes_its_rolls_back(self, panel):
        panel.use_list.setCurrentRow(0)
        panel.use_del_btn.click()
        assert panel.inventory().get_chemistry("dev").uses == []
        assert panel.next_label.text() == "Next development: 3:15"

    def test_develop_opens_the_develop_tab_even_without_a_developer(self, library):
        panel = ChemistryPanel(Inventory(chemistry=[ChemistryBatch(kind="Fixer")]), library, repo=FakeRepo(), today=lambda: TODAY)
        asked = []
        panel.develop_requested.connect(lambda: asked.append(True))

        assert panel.develop_btn.isEnabled()
        panel.develop_btn.click()

        assert asked == [True]


class TestAddChemistryDialog:
    @pytest.fixture
    def data(self):
        return DevelopmentStore.load()

    def _dialog(self, data, repo=None, **kwargs) -> AddChemistryDialog:
        return AddChemistryDialog(None, data, today=TODAY, repo=repo or FakeRepo(), **kwargs)

    def _pick(self, dialog, product_id: str, dilution: str = "", volume: int = 0) -> None:
        dialog.product_combo.setCurrentIndex(dialog.product_combo.findData(product_id))
        if dilution:
            dialog.dilution_combo.setCurrentIndex(dialog.dilution_combo.findData(dilution))
        if volume:
            dialog.volume_spin.setValue(volume)

    def test_the_list_holds_the_known_products_then_the_color_kits(self, data):
        dialog = self._dialog(data)
        ids = [dialog.product_combo.itemData(i) for i in range(dialog.product_combo.count())]
        assert ids[: len(data.products)] == [product.id for product in data.products]
        assert {"tetenal-colortec-c41", "kodak-e6"} <= set(ids) and "ilford-bw" not in ids
        assert dialog.product_combo.currentIndex() == 0 and dialog.volume_spin.value() == 1000
        assert all(isinstance(entry, (Product, Kit)) for entry in dialog._entries)

    def test_a_product_brings_its_makers_rules_at_the_mixed_volume(self, data):
        dialog = self._dialog(data)
        self._pick(dialog, "ilford-id11", "stock", 500)

        assert "500 mL of it develops 5 rolls." in " ".join(dialog.messages.texts())
        assert "ILFORD_Powder_Developer" in dialog.source_label.url
        batch = dialog.batch()
        assert (batch.name, batch.kind, batch.process, batch.dilution, batch.volume_ml) == (
            "Ilford ID-11 stock",
            "Developer",
            "B&W",
            "stock",
            500,
        )
        assert (batch.capacity_rolls, batch.comp_mode, batch.comp_amount, batch.comp_every) == (5, COMP_PERCENT, 10, 0.5)
        assert (batch.shelf_life_days, batch.mixed_on, batch.product_id, batch.one_shot) == (180, "2026-11-18", "ilford-id11", False)

    def test_a_color_kit_gives_its_developer_with_the_kits_time(self, data):
        dialog = self._dialog(data)
        self._pick(dialog, "tetenal-colortec-c41", volume=1000)

        assert dialog.dilution_combo.isHidden()
        batch = dialog.batch()
        assert (batch.process, batch.base_time_seconds, batch.temperature_c, batch.capacity_rolls) == ("C-41", 195, 38, 16)
        assert (batch.comp_mode, batch.comp_amount, batch.comp_every, batch.product_id) == (COMP_SECONDS, 15, 4, "tetenal-colortec-c41")

    def test_a_one_shot_dilution_has_no_capacity(self, data):
        dialog = self._dialog(data)
        self._pick(dialog, "adox-rodinal", "1+50", 300)

        assert dialog.messages.texts()[0] == "This dilution is used once and discarded, so the batch has no capacity."
        batch = dialog.batch()
        assert (batch.one_shot, batch.capacity_rolls, batch.comp_mode) == (True, None, "none")

    def test_without_a_volume_nothing_is_added(self, data):
        dialog = self._dialog(data)
        dialog.volume_spin.setValue(0)
        assert not dialog.add_btn.isEnabled() and dialog.batch() is None
        assert dialog.messages.texts("warning") == ["Type the volume you mixed."]

    def test_add_custom_asks_for_a_blank_batch(self, data):
        dialog = self._dialog(data)
        dialog.custom_btn.click()
        assert dialog.result() == QDialog.DialogCode.Accepted
        assert dialog.wants_custom() and dialog.batch() is None

    def test_the_last_product_and_volume_come_back(self, data):
        repo = FakeRepo()
        first = self._dialog(data, repo)
        self._pick(first, "kodak-d76", "stock", 750)
        first.add_btn.click()

        again = self._dialog(data, repo)

        assert (again.product_combo.currentData(), again.volume_spin.value()) == ("kodak-d76", 750)


class TestInventorySidebar:
    @pytest.fixture
    def sidebar(self, library) -> InventorySidebar:
        InventoryStore.save(_inventory())
        return InventorySidebar(FakeRepo(), GearLibraryPanel(library, repo=FakeRepo()))

    def test_three_tabs_over_one_inventory(self, sidebar):
        assert sidebar.tabs.keys == ["gear", "film_fridge", "chemistry"]
        assert [btn.text() for btn in sidebar.tabs.buttons] == ["Gear Bag", "Film Fridge", "Chemistry"]
        assert sidebar.fridge.inventory() is sidebar.chemistry.inventory()
        assert sidebar.sections["gear"].isAncestorOf(sidebar._gear_panel.items)

    def test_develop_on_the_chemistry_shelf_opens_the_develop_tab_with_nothing_chosen(self, sidebar):
        asked = []
        sidebar.develop_requested.connect(asked.append)
        sidebar.chemistry.develop_btn.click()
        assert asked == [""]

    def test_a_run_taken_off_a_log_puts_its_roll_back_on_the_fridge_list(self, sidebar):
        inventory = sidebar.inventory
        log_development(inventory, DevelopmentPlan(developer_id="dev", fridge_item_id="a"), TODAY)
        sidebar.refresh_inventory()
        assert sidebar.fridge.stock_list.item(0).text().startswith("2 × Kodak Gold 200")

        sidebar.chemistry.use_list.setCurrentRow(0)
        sidebar.chemistry.use_del_btn.click()

        assert sidebar.fridge.stock_list.item(0).text().startswith("3 × Kodak Gold 200")
        assert InventoryStore.load().get_fridge_item("a").quantity == 3

    def test_gear_renamed_in_the_gear_bag_reaches_the_fridge(self, sidebar):
        sidebar.inventory.get_fridge_item("a").film = "Old Name"
        sidebar._gear_panel.library_changed.emit()
        assert sidebar.inventory.get_fridge_item("a").film == "Kodak Gold 200"


class TestRollSettingsFromTheFridge:
    def _dialog(self, library) -> RollSettingsDialog:
        return RollSettingsDialog(None, WorkspaceConfig(), library, sel_count=0, roll_count=3, repo=FakeRepo())

    def test_without_developed_rolls_the_row_is_absent(self, library):
        assert not hasattr(self._dialog(library), "film_record_combo")

    def test_loading_a_developed_roll_fills_gear_and_process(self, library):
        inventory = _inventory()
        inventory.films[0] = FilmRecord(
            id="f",
            film_stock_id="film",
            film="Kodak Gold 200",
            format="35mm",
            camera_id="cam",
            camera="Leica M6",
            status=FILM_DEVELOPED,
            developer="C-41 Developer",
            dilution="stock",
            time_seconds=214,
            temperature_c=38.9,
        )
        InventoryStore.save(inventory)
        dialog = self._dialog(library)

        dialog.film_record_combo._commit_id("f")
        dialog._on_load_film()

        meta = dialog.selected_config().metadata
        assert (meta.camera_id, meta.film_stock_id, meta.format) == ("cam", "film", "35mm")
        assert (meta.developer, meta.process_dilution, meta.process_time_seconds, meta.process_temperature_c) == (
            "C-41 Developer",
            "stock",
            214,
            38.9,
        )
        assert {row.label for row in dialog.selected_rows()} >= {"Analog Gear", "Process"}

    def test_loading_a_roll_without_a_process_leaves_the_process_off(self, library):
        InventoryStore.save(_inventory())
        dialog = self._dialog(library)

        dialog.film_record_combo._commit_id("f")
        dialog._on_load_film()

        assert dialog._checks["Analog Gear"].isChecked()
        assert not dialog._checks["Process"].isChecked()


class TestReviewedEdges:
    def _fridge(self, inventory, library) -> FilmFridgePanel:
        return FilmFridgePanel(inventory, library, repo=FakeRepo(), today=lambda: TODAY)

    def test_a_line_whose_stock_was_deleted_keeps_its_name_when_the_focus_leaves_the_picker(self, library):
        inventory = Inventory(fridge=[FridgeItem(id="a", film_stock_id="deleted", film="Fuji Superia 400", quantity=3)])
        panel = self._fridge(inventory, library)

        panel.film_combo._finalize()

        assert inventory.get_fridge_item("a").film == "Fuji Superia 400"

    def test_an_edit_that_takes_a_line_out_of_the_search_keeps_it_selected(self, library):
        library.film_stocks.append(FilmStock(id="portra", manufacturer="Kodak", stock_name="Portra 400"))
        inventory = Inventory(
            fridge=[
                FridgeItem(id="a", film_stock_id="portra", film="Kodak Portra 400", quantity=1),
                FridgeItem(id="b", film="Kodak Portra 160", quantity=1),
            ]
        )
        panel = self._fridge(inventory, library)
        panel.search.setText("portra")
        panel.stock_list.setCurrentRow(0)

        panel.film_combo._commit_id("film")
        panel.quantity_spin.setValue(9)

        assert (inventory.get_fridge_item("a").film, inventory.get_fridge_item("a").quantity) == ("Kodak Gold 200", 9)
        assert inventory.get_fridge_item("b").quantity == 1

    def test_gear_renamed_in_the_gear_bag_renames_the_lines_and_rolls(self, library):
        inventory = Inventory(
            fridge=[FridgeItem(id="a", film_stock_id="film", film="New Film Stock")],
            films=[FilmRecord(id="f", film_stock_id="film", film="New Film Stock", camera_id="cam", camera="New Camera")],
        )
        panel = self._fridge(inventory, library)

        panel.refresh_gear()

        assert inventory.get_fridge_item("a").film == "Kodak Gold 200"
        assert (inventory.get_film("f").film, inventory.get_film("f").camera) == ("Kodak Gold 200", "Leica M6")
        assert InventoryStore.load().get_fridge_item("a").film == "Kodak Gold 200"

    def test_removing_a_run_in_the_panel_puts_its_roll_back_in_stock(self, library):
        inventory = _inventory()
        log_development(inventory, DevelopmentPlan(developer_id="dev", fridge_item_id="a"), TODAY)
        panel = ChemistryPanel(inventory, library, repo=FakeRepo(), today=lambda: TODAY)
        assert (inventory.get_fridge_item("a").quantity, len(inventory.films)) == (2, 2)
        removed = []
        panel.run_removed.connect(lambda: removed.append(True))
        panel.use_list.setCurrentRow(0)

        panel.use_del_btn.click()

        stored = InventoryStore.load()
        assert (stored.get_fridge_item("a").quantity, [record.id for record in stored.films]) == (3, ["f"])
        assert removed == [True]

    def test_a_damaged_file_is_kept_beside_the_new_one(self, gear_dir):
        gear_dir.mkdir()
        (gear_dir / "film_fridge.json").write_text('{"stock": [{"film": "Tri-X"', encoding="utf-8")

        inventory = InventoryStore.load()
        inventory.fridge.append(FridgeItem(film="HP5"))
        InventoryStore.save_fridge(inventory)

        assert (gear_dir / "film_fridge.json.corrupt").read_text(encoding="utf-8") == '{"stock": [{"film": "Tri-X"'
        assert [item.film for item in InventoryStore.load().fridge] == ["HP5"]

    def test_a_file_that_could_not_be_read_is_not_replaced(self, gear_dir, monkeypatch):
        InventoryStore.save(_inventory())
        monkeypatch.setattr(InventoryStore, "_unread", {"film_fridge.json"})

        InventoryStore.save_fridge(Inventory())

        monkeypatch.setattr(InventoryStore, "_unread", set())
        assert len(InventoryStore.load().fridge) == 2
