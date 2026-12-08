"""Every gear picker lists the built-in catalog and the user's own gear under the recent picks, with Add Custom… last;
the Gear Bag shows the catalog first; the development times table gives the built-in recipes."""

import json
import os
from dataclasses import replace
from datetime import date

import pytest
from PyQt6.QtWidgets import QDialog

from conftest import FakeController, FakeRepo
from negpy.desktop.view.sidebar import metadata as metadata_module
from negpy.desktop.view.sidebar.metadata import MetadataSidebar
from negpy.desktop.view.widgets.film_fridge_panel import FilmFridgePanel
from negpy.desktop.view.widgets.gear_item_form import CustomGearDialog
from negpy.desktop.view.widgets.gear_library_panel import GearLibraryPanel
from negpy.desktop.view.widgets.roll_film_dialog import RollFilmDialog
from negpy.desktop.view.widgets.roll_settings_dialog import RollSettingsDialog
from negpy.desktop.view.widgets.searchable_gear_combo import KIND_ROLE, SearchableGearCombo
from negpy.domain.models import WorkspaceConfig
from negpy.features.metadata.gear_logic import (
    ADD_CUSTOM,
    RECENT_LIMIT,
    ROW_ACTION,
    ROW_HEADER,
    ROW_ITEM,
    ROW_SEPARATOR,
    gear_picker_rows,
    natural_key,
    with_recent,
)
from negpy.features.metadata.gear_models import Camera, DevelopmentProcess, FilmStock, GearLibrary
from negpy.features.metadata.payload import build_metadata_payload
from negpy.kernel.system.config import APP_CONFIG
from negpy.kernel.system.paths import get_resource_path
from negpy.services.assets.gear import RECIPE_ID_PREFIX, GearProfiles, GearRecents, development_recipes
from negpy.services.development.store import DevelopmentStore
from negpy.services.film.registration import RollFilm
from negpy.services.film_edge.edge import edge_style
from negpy.services.inventory.models import FridgeItem, Inventory


@pytest.fixture
def gear_dir(monkeypatch, tmp_path):
    path = tmp_path / "gear"
    monkeypatch.setattr(APP_CONFIG, "gear_dir", str(path))
    monkeypatch.setattr(GearProfiles, "_library_cache", None)
    return path


@pytest.fixture
def library(gear_dir) -> GearLibrary:
    """The bundled catalog, the derived recipes and nothing of the user's own."""
    return GearProfiles.load_library()


def _item_ids(combo: SearchableGearCombo) -> list[str]:
    return [item_id for _label, item_id, _search in combo._entries]


def _kinds(combo: SearchableGearCombo) -> list[str]:
    return [combo._model.item(row).data(KIND_ROLE) for row in range(combo._model.rowCount())]


def _accept_custom(monkeypatch, **fields) -> None:
    def fill_and_add(dialog) -> int:
        for name, value in fields.items():
            getattr(dialog.form, name).setText(value)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(CustomGearDialog, "exec", fill_and_add)


class TestRecentPicks:
    def test_a_pick_goes_first_and_the_list_keeps_five(self):
        recent: list[str] = []
        for item_id in ("a", "b", "c", "d", "e", "f", "c"):
            recent = with_recent(recent, item_id)
        assert recent == ["c", "f", "e", "d", "b"]
        assert len(recent) == RECENT_LIMIT

    def test_the_setting_holds_the_newest_first(self):
        repo = FakeRepo()
        GearRecents.remember(repo, "cameras", "a")
        GearRecents.remember(repo, "cameras", "b")
        GearRecents.remember(repo, "cameras", "a")
        assert repo.get_global_setting("gear_recent_cameras") == ["a", "b"]
        assert GearRecents.load(repo, "lenses") == []
        assert GearRecents.load(None, "cameras") == []

    def test_a_damaged_setting_reads_as_no_recent_picks(self):
        assert GearRecents.load(FakeRepo(gear_recent_cameras="nope"), "cameras") == []
        assert GearRecents.load(FakeRepo(gear_recent_cameras=["a", 3, ""]), "cameras") == ["a"]

    def test_the_recent_group_comes_first_capped_and_each_item_shows_once(self):
        items = [Camera(id=f"c{i}", make="Make", model=f"M{i}", is_bundled=True) for i in range(8)]
        rows = gear_picker_rows("cameras", items, ["c7", "gone", "c6", "c5", "c4", "c3", "c2"])
        assert [(row.kind, row.label) for row in rows[:1]] == [(ROW_HEADER, "Recent")]
        assert [row.item_id for row in rows[1:6]] == ["c7", "c6", "c5", "c4", "c3"]
        items_shown = [row.item_id for row in rows if row.kind == ROW_ITEM]
        assert sorted(items_shown) == sorted(item.id for item in items)
        assert (rows[-2].kind, rows[-1].kind, rows[-1].item_id) == (ROW_SEPARATOR, ROW_ACTION, ADD_CUSTOM)

    def test_a_pick_in_one_picker_reaches_the_recent_group_of_another(self):
        repo = FakeRepo()
        items = [Camera(id="a", make="A", model="1", is_bundled=True), Camera(id="b", make="B", model="1", is_bundled=True)]
        first, second = SearchableGearCombo(), SearchableGearCombo()
        for combo in (first, second):
            combo.set_gear_catalog("cameras", items, "", repo=repo)
        first.pick("b")
        assert repo.get_global_setting("gear_recent_cameras") == ["b"]
        second._sync_recent()
        assert second._model.item(0).text() == "Recent" and second._model.item(1).text() == "B 1"


class TestPickerList:
    def test_built_in_then_your_own_then_add_custom(self):
        items = [
            Camera(id="mine", display_name="Mine", is_bundled=False),
            Camera(id="leica", make="Leica", model="M6", is_bundled=True),
        ]
        combo = SearchableGearCombo()
        combo.set_gear_catalog("cameras", items, "", repo=None)
        labels = [combo._model.item(row).text() for row in range(combo._model.rowCount())]
        assert labels == ["Built-in", "Leica M6", "Your cameras", "Mine", "", "Add Custom…"]

    def test_film_stocks_still_made_come_first_by_maker_then_name(self):
        items = [
            FilmStock(id="old", manufacturer="Agfa", stock_name="APX 100", discontinued=True, is_bundled=True),
            FilmStock(id="p400", manufacturer="Kodak", stock_name="Portra 400", is_bundled=True),
            FilmStock(id="hp5", manufacturer="Ilford", stock_name="HP5 Plus", is_bundled=True),
            FilmStock(id="g200", manufacturer="Kodak", stock_name="Gold 200", is_bundled=True),
        ]
        rows = gear_picker_rows("film_stocks", items)
        assert [row.item_id or row.label for row in rows if row.kind in (ROW_ITEM, ROW_HEADER)] == [
            "hp5",
            "g200",
            "p400",
            "Discontinued",
            "old",
        ]

    def test_numbers_in_a_name_sort_by_value(self):
        assert sorted(["FD 100mm", "FD 24mm", "FD 50mm"], key=natural_key) == ["FD 24mm", "FD 50mm", "FD 100mm"]

    def test_a_search_hides_the_captions_but_keeps_add_custom(self):
        items = [Camera(id="a", make="Leica", model="M6", is_bundled=True), Camera(id="b", display_name="Mine")]
        combo = SearchableGearCombo()
        combo.set_gear_catalog("cameras", items, "", repo=None)
        combo._proxy.set_query("leica")
        shown = [combo._proxy.index(row, 0).data() for row in range(combo._proxy.rowCount())]
        assert shown == ["Leica M6", "Add Custom…"]
        assert combo._first_match_id() == "a"

    def test_the_add_custom_row_asks_and_keeps_the_selection(self, qapp):
        items = [Camera(id="a", make="Leica", model="M6", is_bundled=True)]
        combo = SearchableGearCombo()
        combo.set_gear_catalog("cameras", items, "a", repo=None)
        asked, picked = [], []
        combo.add_custom_requested.connect(lambda: asked.append(True))
        combo.selection_changed.connect(picked.append)
        completion = combo._completer.completionModel()
        combo._on_completer_activated(completion.index(completion.rowCount() - 1, 0))
        qapp.processEvents()
        assert asked == [True] and picked == [] and combo.selected_id() == "a"

    def test_the_popup_keeps_its_caption_look_after_a_garbage_collection(self):
        import gc

        combo = SearchableGearCombo()
        combo.set_gear_catalog("cameras", [Camera(id="a", make="Leica", model="M6", is_bundled=True)], "", repo=None)
        gc.collect()
        assert type(combo._completer.popup().itemDelegate()).__name__ == "_PopupRowDelegate"

    def test_a_caption_row_never_commits(self):
        items = [Camera(id="a", make="Leica", model="M6", is_bundled=True), Camera(id="b", display_name="Mine")]
        combo = SearchableGearCombo()
        combo.set_gear_catalog("cameras", items, "b", repo=None)
        completion = combo._completer.completionModel()
        combo._on_completer_activated(completion.index(0, 0))
        assert combo.selected_id() == "b"

    def test_a_label_shared_by_a_built_in_item_and_your_copy_keeps_your_pick(self):
        items = [Camera(id="built-in", make="Leica", model="M6", is_bundled=True), Camera(id="copy", make="Leica", model="M6")]
        combo = SearchableGearCombo()
        combo.set_gear_catalog("cameras", items, "copy", repo=None)
        combo._finalize()
        assert combo.selected_id() == "copy"

    def test_an_id_the_list_does_not_hold_selects_nothing(self):
        combo = SearchableGearCombo()
        combo.set_gear_catalog("cameras", [Camera(id="a", make="Leica", model="M6")], "deleted", repo=None)
        assert combo.selected_id() == "" and combo.line_edit().text() == ""


class TestEveryPickerListsTheWholeCatalog:
    def _metadata(self, monkeypatch, library) -> MetadataSidebar:
        monkeypatch.setattr(metadata_module.GearProfiles, "load_library", staticmethod(lambda: library))
        controller = FakeController()
        controller.session.update_config = lambda config, **_kwargs: setattr(controller.state, "config", config)
        return MetadataSidebar(controller)

    def test_the_metadata_tab(self, monkeypatch, library):
        sidebar = self._metadata(monkeypatch, library)
        assert len(_item_ids(sidebar.camera_combo)) == len(library.cameras) > 50
        assert len(_item_ids(sidebar.lens_combo)) == len(library.lenses) > 100
        assert len(_item_ids(sidebar.film_stock_combo)) == len(library.film_stocks) > 400
        assert len(_item_ids(sidebar.process_combo)) == len(library.processes) > 200
        assert _kinds(sidebar.flash_combo) == [ROW_ACTION]

    def test_the_roll_settings_dialog(self, library):
        dialog = RollSettingsDialog(None, WorkspaceConfig(), library, sel_count=0, roll_count=3, repo=FakeRepo())
        for combo, items in (
            (dialog.camera_combo, library.cameras),
            (dialog.lens_combo, library.lenses),
            (dialog.film_stock_combo, library.film_stocks),
            (dialog.process_combo, library.processes),
        ):
            assert sorted(_item_ids(combo)) == sorted(item.id for item in items)
            assert _kinds(combo)[-1] == ROW_ACTION

    def test_the_roll_film_sheet(self, library):
        dialog = RollFilmDialog(None, film=RollFilm(), library=library, repo=FakeRepo())
        assert sorted(_item_ids(dialog.stock_combo)) == sorted(stock.id for stock in library.film_stocks)
        assert sorted(_item_ids(dialog.camera_combo)) == sorted(camera.id for camera in library.cameras)
        assert sorted(_item_ids(dialog.lens_combo)) == sorted(lens.id for lens in library.lenses)

    def test_the_film_fridge(self, library):
        inventory = Inventory(fridge=[FridgeItem(id="a", film="Some film", quantity=1)])
        panel = FilmFridgePanel(inventory, library, repo=FakeRepo(), today=lambda: date(2026, 11, 18))
        assert sorted(_item_ids(panel.film_combo)) == sorted(stock.id for stock in library.film_stocks)

    def test_the_presets_card(self, library, monkeypatch, tmp_path):
        from negpy.desktop.settings_catalog import CATALOG, selected_flat_dict
        from negpy.services.assets.presets import MetadataPresets

        monkeypatch.setattr(APP_CONFIG, "presets_dir", str(tmp_path / "presets"))
        panel = GearLibraryPanel(library)
        rows = [row for title, rows in CATALOG if title == "Metadata" for row in rows if row.label == "Analog Gear"]
        MetadataPresets.save_preset("Kit", selected_flat_dict(WorkspaceConfig(), rows))
        panel.presets._rebuild_item_list(select_id="Kit")
        assert len(_item_ids(panel.presets.preset_film_combo)) == len(library.film_stocks)


class TestBuiltInPicksKeepTheirIds:
    def test_a_built_in_stock_picked_on_the_metadata_tab_resolves_everywhere(self, monkeypatch, library):
        monkeypatch.setattr(metadata_module.GearProfiles, "load_library", staticmethod(lambda: library))
        controller = FakeController()
        controller.session.update_config = lambda config, **_kwargs: setattr(controller.state, "config", config)
        sidebar = MetadataSidebar(controller)
        stock = next(s for s in library.film_stocks if s.edge is not None and s.edge.dx and not s.discontinued)

        sidebar.film_stock_combo.pick(stock.id)

        meta = controller.state.config.metadata
        assert meta.film_stock_id == stock.id and library.get_film_stock(meta.film_stock_id).is_bundled
        assert meta.film == stock.full_film_label
        assert build_metadata_payload(meta, library, None).film_stock
        assert edge_style(library.get_film_stock(meta.film_stock_id), library).dx_number is not None
        assert not os.path.exists(os.path.join(APP_CONFIG.gear_dir, "film_stocks.json"))
        assert controller.session.repo.get_global_setting("gear_recent_film_stocks") == [stock.id]

    def test_a_copy_made_before_keeps_working(self, gear_dir):
        os.makedirs(gear_dir, exist_ok=True)
        with open(gear_dir / "cameras.json", "w", encoding="utf-8") as f:
            json.dump([{"id": "my-m6", "make": "Leica", "model": "M6", "serialNumber": "123"}], f)
        library = GearProfiles.load_library()
        combo = SearchableGearCombo()
        combo.set_gear_catalog("cameras", library.cameras, "my-m6", repo=None)
        assert combo.selected_id() == "my-m6" and library.get_camera("my-m6").serial_number == "123"
        assert _item_ids(combo)[-1] == "my-m6"


class TestAddCustom:
    def test_the_fridge_adds_a_film_stock_of_your_own_and_names_the_line(self, gear_dir, monkeypatch):
        library = GearProfiles.load_library()
        inventory = Inventory(fridge=[FridgeItem(id="a", quantity=1)])
        panel = FilmFridgePanel(inventory, library, repo=FakeRepo(), today=lambda: date(2026, 11, 18))
        saved = []
        panel.gear_library_saved.connect(lambda: saved.append(True))
        _accept_custom(monkeypatch, manufacturer_edit="Foma", stock_name_edit="Retropan 320")

        panel.film_combo.add_custom_requested.emit()

        line = inventory.get_fridge_item("a")
        added = library.get_film_stock(line.film_stock_id)
        assert added is not None and not added.is_bundled and line.film == "Foma Retropan 320"
        assert saved == [True]
        with open(gear_dir / "film_stocks.json", encoding="utf-8") as f:
            assert [entry["id"] for entry in json.load(f)] == [added.id]

    def test_the_dialog_asks_for_a_name_before_add(self, qapp):
        dialog = CustomGearDialog(None, "cameras", repo=FakeRepo())
        assert not dialog.add_btn.isEnabled()
        dialog.form.model_edit.setText("FM2")
        assert dialog.add_btn.isEnabled()
        assert dialog.item().model == "FM2" and not dialog.item().is_bundled

    def test_a_save_elsewhere_survives_an_edit_in_the_gear_bag(self, gear_dir, monkeypatch):
        GearProfiles.save_library(GearLibrary(cameras=[Camera(id="mine", display_name="Mine")]))
        panel = GearLibraryPanel(GearProfiles.load_library())
        # The picker saves from a library of its own, which the Gear Bag does not hold.
        monkeypatch.setattr(GearProfiles, "_library_cache", None)
        GearProfiles.add_item("cameras", Camera(id="other", display_name="From a picker"))
        assert panel.library().get_camera("other") is None

        panel.items.form.display_name_edit.setText("Mine, renamed")

        with open(gear_dir / "cameras.json", encoding="utf-8") as f:
            saved = {entry["id"]: entry["displayName"] for entry in json.load(f)}
        assert saved == {"mine": "Mine, renamed", "other": "From a picker"}


class TestBuiltInRecipes:
    def _usable_rows(self) -> list[dict]:
        with open(os.path.join(get_resource_path("gear"), "development.json"), encoding="utf-8") as f:
            times = json.load(f)["times"]
        return [row for row in times if row.get("film") and row.get("developer") and (row.get("seconds") or 0) > 0]

    def test_one_recipe_per_usable_row_each_with_its_source(self, library):
        recipes = [p for p in library.processes if p.is_bundled]
        assert len(recipes) == len(self._usable_rows()) == len(DevelopmentStore.load().times)
        assert all(recipe.source and recipe.source_name for recipe in recipes)
        assert all(recipe.id.startswith(RECIPE_ID_PREFIX) for recipe in recipes)
        assert len({recipe.resolved_display_name for recipe in recipes}) == len(recipes)

    def test_a_recipe_names_its_film_developer_and_ei(self, library):
        recipe = next(p for p in library.processes if p.film == "Ilford HP5 Plus" and p.dilution == "1+1" and p.ei == 400)
        assert recipe.resolved_display_name == "Ilford HP5 Plus · Ilford ID-11 1+1 · EI 400"
        assert (recipe.developer, recipe.push_pull, recipe.temperature_c) == ("Ilford ID-11", 0, 20.0)
        assert recipe.time_seconds and recipe.agitation

    def test_a_push_reads_from_the_ei(self, library):
        pushed = next(p for p in library.processes if p.film == "Ilford HP5 Plus" and p.ei == 1600)
        assert pushed.push_pull == 2

    def test_recipes_never_reach_the_users_file(self, gear_dir, library):
        GearProfiles.save_library(library)
        assert json.loads((gear_dir / "processes.json").read_text(encoding="utf-8")) == []

    def test_a_recipe_fills_the_process_card(self, monkeypatch, library):
        monkeypatch.setattr(metadata_module.GearProfiles, "load_library", staticmethod(lambda: library))
        controller = FakeController()
        controller.session.update_config = lambda config, **_kwargs: setattr(controller.state, "config", config)
        sidebar = MetadataSidebar(controller)
        recipe = next(p for p in library.processes if p.is_bundled and p.film == "Kodak Tri-X 400")

        sidebar.process_combo.pick(recipe.id)

        meta = controller.state.config.metadata
        assert (meta.process_id, meta.developer, meta.process_dilution, meta.process_time_seconds) == (
            recipe.id,
            recipe.developer,
            recipe.dilution,
            recipe.time_seconds,
        )

    def test_the_derivation_reads_the_table_it_is_given(self):
        data = replace(DevelopmentStore.load(), times=DevelopmentStore.load().times[:2])
        assert [recipe.id for recipe in development_recipes(data)] == [RECIPE_ID_PREFIX + row.id for row in data.times]

    def test_a_recipe_round_trips_its_new_fields(self):
        recipe = DevelopmentProcess(id="p", film="HP5", ei=800, agitation="Inversions", source="https://x", source_name="Doc")
        assert DevelopmentProcess.from_dict(recipe.to_dict()) == recipe


class TestGearBagShowsTheCatalogFirst:
    def test_the_built_in_group_sits_above_your_own(self, library):
        outer = GearLibraryPanel(library)  # holds the panel: Qt deletes a child with its parent
        panel = outer.items
        layout = panel.layout()
        order = [layout.indexOf(widget) for widget in (panel.catalog_fold, panel.item_list, panel.details)]
        assert order == sorted(order) and -1 not in order
        assert panel.catalog_list.count() == len(library.cameras)
        assert panel.own_header.text() == "YOUR CAMERAS"
        assert panel.add_custom_btn.text().strip() == "Add Custom"

    def test_the_catalog_shortcut_button_folds_the_built_in_list(self, library):
        outer = GearLibraryPanel(library)  # holds the panel: Qt deletes a child with its parent
        panel = outer.items
        assert panel.catalog_fold.is_open()
        panel.show_catalog_btn.click()
        assert not panel.catalog_fold.is_open()

    def test_a_category_without_a_catalog_shows_only_your_own(self, library):
        outer = GearLibraryPanel(library)  # holds the panel: Qt deletes a child with its parent
        panel = outer.items
        panel._select_category("flashes")
        assert panel.catalog_fold.content.isHidden()
        assert panel.own_header.text() == "YOUR FLASHES"

    def test_discontinued_film_stocks_sit_under_a_caption_no_click_picks(self, library):
        outer = GearLibraryPanel(library)  # holds the panel: Qt deletes a child with its parent
        panel = outer.items
        panel._select_category("film_stocks")
        captions = [row for row in range(panel.catalog_list.count()) if panel.catalog_list.item(row).data(KIND_ROLE) == ROW_HEADER]
        assert [panel.catalog_list.item(row).text() for row in captions] == ["Discontinued"]
        panel.catalog_list.setCurrentRow(captions[0])
        assert panel._selected_item() is None

    def test_a_built_in_recipe_reads_with_its_source(self, library):
        from PyQt6.QtWidgets import QLabel

        outer = GearLibraryPanel(library)  # holds the panel: Qt deletes a child with its parent
        panel = outer.items
        panel._select_category("processes")
        panel.item_search.setText("HP5")
        row = next(
            r for r in range(panel.catalog_list.count()) if panel.catalog_list.item(r).text().startswith("Ilford HP5 Plus · Ilford ID-11")
        )
        panel.catalog_list.setCurrentRow(row)
        texts = [label.text() for label in panel.details.findChildren(QLabel)]
        assert any(text.startswith("Source: <a href=") for text in texts)
        assert panel.form.isHidden() and not panel.del_btn.isEnabled()
