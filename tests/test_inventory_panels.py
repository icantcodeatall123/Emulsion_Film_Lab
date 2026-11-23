"""The Film Fridge and Chemistry panels, the Inventory tab that holds them, and their files on disk."""

import json
from datetime import date

import pytest
from PyQt6.QtWidgets import QDialog

from conftest import FakeRepo
from negpy.desktop.view.sidebar.inventory import InventorySidebar
from negpy.desktop.view.widgets import chemistry_panel as chemistry_module
from negpy.desktop.view.widgets.chemistry_panel import ChemistryPanel
from negpy.desktop.view.widgets.develop_dialog import LogDevelopmentDialog, compensation_note
from negpy.desktop.view.widgets.film_fridge_panel import FilmFridgePanel
from negpy.desktop.view.widgets.gear_library_panel import GearLibraryPanel
from negpy.desktop.view.widgets.roll_settings_dialog import RollSettingsDialog
from negpy.domain.models import WorkspaceConfig
from negpy.features.metadata.gear_models import Accessory, Camera, DevelopmentProcess, FilmStock, GearLibrary
from negpy.kernel.system.config import APP_CONFIG
from negpy.services.assets.gear import GearProfiles
from negpy.services.inventory.logic import DevelopmentPlan
from negpy.services.inventory.models import (
    COMP_PERCENT,
    FILM_DEVELOPED,
    FILM_EXPOSED,
    FILM_LOADED,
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

        assert (loaded.fridge[0].storage, loaded.fridge[0].quantity) == ("Fridge", 0)
        assert loaded.films[0].status == FILM_LOADED
        assert (loaded.chemistry[0].kind, loaded.chemistry[0].comp_mode, loaded.chemistry[0].comp_every) == ("Other", "none", 1.0)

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

    def test_search_filters_the_stock(self, panel):
        panel.search.setText("tri")
        assert panel.stock_list.count() == 1
        assert panel.stock_list.item(0).text().startswith("0 × Tri-X")

    def test_an_empty_fridge_says_so(self, library):
        panel = FilmFridgePanel(Inventory(), library, repo=FakeRepo(), today=lambda: TODAY)
        assert not panel.stock_empty.isHidden()
        assert panel.stock_list.isHidden()
        assert not panel.load_btn.isEnabled()
        assert not panel.stock_form.isEnabled()

    def test_load_roll_moves_one_roll_out_and_saves(self, panel):
        panel.load_btn.click()

        inventory = panel.inventory()
        assert inventory.get_fridge_item("a").quantity == 2
        assert len(inventory.films) == 2
        assert inventory.films[0].loaded_on == "2026-11-18"
        assert panel.film_list.count() == 2
        assert InventoryStore.load().get_fridge_item("a").quantity == 2

    def test_a_line_without_rolls_cannot_load(self, panel):
        panel.stock_list.setCurrentRow(1)
        assert not panel.load_btn.isEnabled()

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

    def test_the_camera_picker_offers_only_gear_you_own(self, panel):
        assert [entry[1] for entry in panel.camera_combo._entries] == ["cam"]

    def test_a_camera_pick_and_a_status_change_write_the_record(self, panel):
        panel.camera_combo._commit_id("cam")
        panel.status_choice.setCurrentIndex(panel.status_choice.findData(FILM_EXPOSED))

        record = InventoryStore.load().get_film("f")
        assert (record.camera_id, record.camera, record.status) == ("cam", "Leica M6", FILM_EXPOSED)
        assert panel.film_list.item(0).text().endswith("Exposed")

    def test_a_roll_marked_developed_leaves_the_list_until_asked_for(self, panel):
        panel.status_choice.setCurrentIndex(panel.status_choice.findData(FILM_DEVELOPED))

        assert panel.inventory().get_film("f").developed_on == "2026-11-18"
        assert panel.film_list.count() == 1  # kept in view while it is the row being edited
        panel.refresh()
        assert panel.film_list.count() == 0
        panel.show_developed_btn.setChecked(True)
        assert panel.film_list.count() == 1
        assert not panel.develop_btn.isEnabled()
        assert not panel.return_btn.isEnabled()

    def test_return_puts_the_roll_back_in_stock(self, panel):
        panel.return_btn.click()
        assert panel.inventory().films == []
        assert panel.inventory().get_fridge_item("a").quantity == 4

    def test_develop_asks_for_the_dialog_on_this_roll(self, panel):
        asked = []
        panel.develop_requested.connect(asked.append)
        panel.develop_btn.click()
        assert asked == ["f"]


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

    def test_a_new_batch_is_mixed_today(self, panel):
        panel.add_btn.click()
        batch = panel.inventory().chemistry[-1]
        assert batch.mixed_on == "2026-11-18"
        assert panel.batch_list.currentRow() == 3

    def test_duplicate_mixes_a_fresh_batch_with_an_empty_log(self, panel):
        panel.dup_btn.click()
        fresh = panel.inventory().chemistry[1]
        assert (fresh.name, fresh.comp_amount, fresh.uses, fresh.mixed_on) == ("C-41 Developer", 2, [], "2026-11-18")
        assert fresh.id != "dev"

    def test_a_retired_batch_leaves_the_list_until_asked_for(self, panel):
        panel.retired_btn.setChecked(True)
        assert panel.batch_list.count() == 2
        panel.show_retired_btn.setChecked(True)
        assert panel.batch_list.count() == 3

    def test_removing_a_use_takes_its_rolls_back(self, panel):
        panel.use_list.setCurrentRow(0)
        panel.use_del_btn.click()
        assert panel.inventory().get_chemistry("dev").uses == []
        assert panel.next_label.text() == "Next development: 3:15"

    def test_logging_a_development_counts_it_and_tells_the_fridge(self, panel, monkeypatch):
        plan = DevelopmentPlan(developer_id="dev", bath_ids=("blix",), rolls=1, film="Kodak Gold 200", film_record_id="f")

        class _Accepted:
            def __init__(self, *args, **kwargs):
                self.kwargs = kwargs

            def exec(self):
                return QDialog.DialogCode.Accepted

            def plan(self):
                return plan

        monkeypatch.setattr(chemistry_module, "LogDevelopmentDialog", _Accepted)
        logged = []
        panel.development_logged.connect(lambda: logged.append(True))

        assert panel.open_development("f")

        saved = InventoryStore.load()
        assert [use.rolls for use in saved.get_chemistry("dev").uses] == [5, 1]
        assert [use.rolls for use in saved.get_chemistry("blix").uses] == [1]
        assert saved.get_film("f").status == FILM_DEVELOPED
        assert logged == [True]
        assert panel.batch_list.item(0).text() == "C-41 Developer · 6 of 16 rolls"

    def test_no_developer_no_development(self, library):
        panel = ChemistryPanel(Inventory(chemistry=[ChemistryBatch(kind="Fixer")]), library, repo=FakeRepo(), today=lambda: TODAY)
        assert not panel.develop_btn.isEnabled()


class TestLogDevelopmentDialog:
    def _dialog(self, library, **kwargs) -> LogDevelopmentDialog:
        return LogDevelopmentDialog(None, _inventory(), library, repo=FakeRepo(), **kwargs)

    def test_it_opens_on_the_developer_and_the_film_asked_for(self, library):
        dialog = self._dialog(library, developer_id="dev", film_record_id="f")
        assert dialog.developer_combo.currentData() == "dev"
        assert dialog.film_combo.currentData() == "f"
        assert dialog.film_edit.isHidden()
        assert dialog.time_edit.text() == "3:15"
        assert dialog.result_label.text() == "Develop for 3:35"

    def test_it_offers_the_other_baths_of_the_same_process(self, library):
        dialog = self._dialog(library, developer_id="dev")
        assert list(dialog._bath_toggles) == ["blix"]
        assert dialog.plan().bath_ids == ("blix",)
        dialog._bath_toggles["blix"].setChecked(False)
        assert dialog.plan().bath_ids == ()

    def test_a_saved_process_fills_the_base_time_and_the_recipe(self, library):
        dialog = self._dialog(library, developer_id="dev", film_record_id="f")
        dialog.process_combo._commit_id("proc")

        plan = dialog.plan()
        assert dialog.time_edit.text() == "3:30"
        assert (plan.base_seconds, plan.process_id, plan.dilution, plan.temperature_c, plan.push_pull) == (210, "proc", "stock", 38.0, None)
        assert dialog.result_label.text() == "Develop for 3:51"

    def test_another_film_is_named_by_hand(self, library):
        dialog = self._dialog(library, developer_id="dev")
        dialog.film_edit.setText("HP5 Plus")
        dialog.rolls_spin.setValue(2.5)

        plan = dialog.plan()
        assert (plan.film, plan.film_record_id, plan.rolls) == ("HP5 Plus", "", 2.5)

    def test_without_a_developer_it_cannot_save(self, library):
        dialog = LogDevelopmentDialog(None, Inventory(), library, repo=FakeRepo())
        assert not dialog.log_btn.isEnabled()

    def test_the_note_explains_the_time(self):
        fresh = ChemistryBatch(comp_mode=COMP_PERCENT, comp_amount=2)
        assert compensation_note(fresh, None) == "Enter a base time to see the time this run needs."
        assert "No time is added yet" in compensation_note(fresh, 195)
        used = ChemistryBatch(comp_mode="seconds", comp_amount=15, comp_every=4, uses=[ChemistryUse(rolls=8)])
        assert compensation_note(used, 195) == "Base time 3:15, plus 30 s for the 8 rolls through this batch."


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

    def test_develop_on_a_roll_opens_the_chemistry_tab_on_it(self, sidebar, monkeypatch):
        opened = []
        monkeypatch.setattr(sidebar.chemistry, "open_development", lambda film_id="": opened.append(film_id))
        sidebar.fridge.develop_requested.emit("f")
        assert sidebar.tabs.current_key() == "chemistry"
        assert opened == ["f"]

    def test_a_logged_development_refreshes_the_fridge(self, sidebar):
        sidebar.fridge.inventory().get_film("f").status = FILM_DEVELOPED
        sidebar.chemistry.development_logged.emit()
        assert sidebar.fridge.film_list.count() == 0

    def test_gear_added_in_the_gear_bag_reaches_the_fridge(self, sidebar, library):
        library.cameras.append(Camera(id="new", make="Pentax", model="67"))
        sidebar._gear_panel.library_changed.emit()
        assert "new" in [entry[1] for entry in sidebar.fridge.camera_combo._entries]


class TestRollSettingsFromTheFridge:
    def _dialog(self, library) -> RollSettingsDialog:
        return RollSettingsDialog(None, WorkspaceConfig(), library, sel_count=0, roll_count=3, repo=FakeRepo())

    def test_without_rolls_out_of_the_fridge_the_row_is_absent(self, library):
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

    def test_loading_a_roll_still_in_the_camera_leaves_the_process_off(self, library):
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
        inventory = Inventory(
            fridge=[FridgeItem(id="a", film_stock_id="deleted", film="Fuji Superia 400", quantity=3)],
            films=[FilmRecord(id="f", film="Fuji Superia 400", camera_id="deleted", camera="Nikon F3")],
        )
        panel = self._fridge(inventory, library)

        panel.film_combo._finalize()
        panel.camera_combo._finalize()

        assert inventory.get_fridge_item("a").film == "Fuji Superia 400"
        assert inventory.get_film("f").camera == "Nikon F3"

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

    def test_removing_a_run_in_the_panel_reverts_its_roll(self, library):
        inventory = _inventory()
        panel = ChemistryPanel(inventory, library, repo=FakeRepo(), today=lambda: TODAY)
        from negpy.services.inventory.logic import log_development

        log_development(inventory, DevelopmentPlan(developer_id="dev", film_record_id="f"), TODAY)
        panel.refresh()
        panel.use_list.setCurrentRow(0)

        panel.use_del_btn.click()

        assert InventoryStore.load().get_film("f").status == FILM_EXPOSED

    def test_a_blank_base_time_in_the_dialog_logs_no_time(self, library):
        dialog = LogDevelopmentDialog(None, _inventory(), library, developer_id="dev", repo=FakeRepo())
        dialog.time_edit.setText("")
        dialog._on_time_edited("")
        plan = dialog.plan()
        assert (plan.base_seconds, plan.batch_time) == (None, False)
        assert dialog.result_label.text() == ""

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
