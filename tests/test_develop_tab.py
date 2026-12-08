"""The Develop tab: its cards over a scratch inventory, from the plan to the log on disk."""

from datetime import date

import pytest

from PyQt6.QtWidgets import QDialog, QLabel

from conftest import FakeController, FakeRepo
from negpy.desktop.view.sidebar.develop import DevelopSidebar
from negpy.desktop.view.styles.templates import FieldLabel, default_button_height
from negpy.desktop.view.widgets import chemistry_panel as chemistry_module
from negpy.desktop.view.widgets.develop_cards import BASE_BATCH, BASE_RECIPE, BASE_TYPED, USE_BATCH, USE_MIX
from negpy.desktop.view.widgets.develop_mixing import MODE_KIT
from negpy.desktop.view.widgets.develop_timer import clock_text
from negpy.features.metadata.gear_models import DevelopmentProcess, GearLibrary
from negpy.kernel.system.config import APP_CONFIG
from negpy.services.assets.gear import GearProfiles
from negpy.services.development.store import DevelopmentStore
from negpy.services.inventory.models import (
    COMP_PERCENT,
    FILM_DEVELOPED,
    ChemistryBatch,
    ChemistryUse,
    FilmRecord,
    FridgeItem,
    Inventory,
)
from negpy.services.inventory.store import InventoryStore

TODAY = date(2026, 11, 24)


@pytest.fixture(autouse=True)
def gear_dir(monkeypatch, tmp_path):
    path = tmp_path / "gear"
    monkeypatch.setattr(APP_CONFIG, "gear_dir", str(path))
    monkeypatch.setattr(GearProfiles, "_library_cache", None)
    monkeypatch.setattr(DevelopmentStore, "_cache", None)
    return path


def _inventory() -> Inventory:
    return Inventory(
        fridge=[
            FridgeItem(id="hp5", film_stock_id="ilford-hp5", film="Ilford HP5 Plus", format="35mm", quantity=3, price=8.0),
            FridgeItem(id="trix", film="Kodak Tri-X 400", format="120", quantity=2),
            FridgeItem(id="gone", film="Fomapan 100", format="35mm", quantity=0),
        ],
        films=[FilmRecord(id="old", film="Old Roll", status=FILM_DEVELOPED)],
        chemistry=[
            ChemistryBatch(
                id="dev",
                name="ID-11 Bottle",
                dilution="stock",
                volume_ml=1000,
                capacity_rolls=10,
                base_time_seconds=450,
                temperature_c=20.0,
                comp_mode=COMP_PERCENT,
                comp_amount=10,
                uses=[ChemistryUse(rolls=2)],
            ),
            ChemistryBatch(id="fix", name="Rapid Fixer", kind="Fixer"),
            ChemistryBatch(id="c41", name="C-41 Developer", process="C-41"),
        ],
    )


def _library() -> GearLibrary:
    return GearLibrary(
        processes=[DevelopmentProcess(id="recipe", developer="Rodinal", dilution="1+50", time_seconds=660, temperature_c=20.0, push_pull=0)]
    )


class _Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> _Clock:
    return _Clock()


@pytest.fixture
def side(clock) -> DevelopSidebar:
    library = _library()
    return DevelopSidebar(FakeRepo(), _inventory(), lambda: library, today=lambda: TODAY, clock=clock)


def _pick(combo, data) -> None:
    index = combo.findData(data)
    assert index >= 0, data
    combo.setCurrentIndex(index)


def _mix(side: DevelopSidebar, product_id: str, dilution: str = "") -> None:
    _pick(side.chemistry.use_choice, USE_MIX)
    _pick(side.chemistry.product_combo, product_id)
    if dilution:
        _pick(side.chemistry.dilution_combo, dilution)


class TestEmpty:
    def test_the_tab_works_with_an_empty_shelf_and_an_empty_fridge(self, clock):
        side = DevelopSidebar(FakeRepo(), Inventory(), lambda: GearLibrary(), today=lambda: TODAY, clock=clock)

        assert not side.session.rolls_empty.isHidden() and side.session.rolls_box.isHidden()
        assert not side.finish.log_btn.isEnabled()
        assert side.finish.missing_label.text() == "Choose the rolls of this run on the Session card."
        assert side.finish.summary_label.isHidden() and not side.finish.missing_label.isHidden()
        assert side.time.plan().seconds is None
        _pick(side.chemistry.use_choice, USE_BATCH)
        assert not side.chemistry.batch_empty.isHidden()

        side.session.other_spin.setValue(2)
        _mix(side, "ilford-id11", "1+1")
        _pick(side.time.film_combo, "Ilford HP5 Plus")

        assert side.time.result_label.text() == "Develop for 13:00"
        assert side.finish.log_btn.isEnabled()

    def test_every_card_is_a_section_with_its_guide_key(self, side):
        assert list(side.sections) == ["session", "tank", "chemistry", "time", "steps", "mixing", "finish"]
        assert [section.title_label.text() for section in side.sections.values()] == [
            "Session",
            "Tank and Agitation",
            "Chemistry",
            "Time",
            "Steps and Timer",
            "Mixing Calculator",
            "Log the Run",
        ]

    def test_every_card_shares_one_label_column(self, side):
        widths = {label.width() for label in side.findChildren(FieldLabel) if label.minimumWidth() == label.maximumWidth()}
        assert len(widths) == 1
        # A film line's name takes the room of its row and stays out of that column.
        assert not any(isinstance(label, FieldLabel) for label in side.session.rolls_box.findChildren(QLabel))

    def test_every_text_field_is_as_tall_as_a_combo(self, side):
        edits = [side.session.other_name, side.chemistry.name_edit, side.time.time_edit, side.mixing.dilution_edit, *side.steps._edits]
        height = default_button_height()
        assert side.steps._edits and {(edit.minimumHeight(), edit.maximumHeight()) for edit in edits} == {(height, height)}
        assert {edit.placeholderText() for edit in side.steps._edits} == {"mm:ss"}


class TestPlan:
    def test_by_hand_the_plan_reads_line_by_line_to_one_result(self, side):
        side.session.set_count("hp5", 1)
        _mix(side, "ilford-id11", "1+1")
        side.time.temperature_spin.setValue(24)

        assert side.tank.volume() == 290
        assert side.tank.need_label.text() == "Upright, these films need 290 mL."
        assert side.chemistry.amounts_label.text() == "Measure 145 mL of stock and 145 mL of water for 290 mL."
        assert side.time.film_combo.currentData() == "Ilford HP5 Plus"
        assert side.time.plan_view.rows == [
            ("Data-sheet time: Ilford HP5 Plus · Ilford ID-11 1+1 · EI 400 · 20 °C", "", "13:00"),
            ("Ilford's chart for 24 °C", "−4:00", "9:00"),
        ]
        assert side.time.result_label.text() == "Develop for 9:00"
        assert not side.time.temperature_btn.isHidden() and side.time.reuse_btn.isHidden()
        assert [name for name, _url in side.time.plan().sources] == [
            "Ilford film processing chart, 2015",
            "Ilford time and temperature compensation chart, April 2002 (copy)",
        ]
        assert "ilfordphoto.com" in side.time.source_label.text() and not side.time.source_label.isHidden()

        side.time.temperature_btn.setChecked(False)
        assert side.time.result_label.text() == "Develop for 13:00"

    def test_ago_shows_only_the_time_to_enter(self, side):
        side.session.set_count("hp5", 1)
        _mix(side, "ilford-id11", "1+1")
        _pick(side.tank.agitation_choice, "ago")

        assert side.tank.volume() == 250 and not side.tank.ago_hint.isHidden() and side.tank.rotary_box.isHidden()
        assert "for one film or a full tank" in side.tank.need_label.text()
        assert side.time.plan_view.rows == [("Data-sheet time: Ilford HP5 Plus · Ilford ID-11 1+1 · EI 400", "", "13:00")]
        assert side.time.result_label.text() == "Enter in AGO: 13:00"
        assert side.time.messages.texts() == []
        assert not hasattr(side.tank, "reduction_spin") and not hasattr(side.time, "run_label")

    def test_ago_shows_no_temperature(self, side):
        side.session.set_count("hp5", 1)
        _mix(side, "ilford-id11", "1+1")
        _pick(side.tank.agitation_choice, "ago")
        side.time.temperature_spin.setValue(24)

        assert side.time.result_label.text() == "Enter in AGO: 13:00"
        assert side.time.temperature_spin.isHidden() and side.time._temperature_label.isHidden()
        assert side.time.temperature_btn.isHidden() and side.time.low_volume_btn.isHidden()
        assert side.finish.summary_label.text() == "1 film · Ilford ID-11 1+1 · 13:00"
        _pick(side.time.source_combo, BASE_TYPED)
        assert not side.time.time_edit.isHidden() and side.time.base_temperature_spin.isHidden()

        _pick(side.tank.agitation_choice, "hand")
        assert not side.time.temperature_spin.isHidden() and not side.time.base_temperature_spin.isHidden()

    def test_ago_adds_the_reuse_percent_for_each_roll_the_batch_developed(self, side):
        side.session.set_count("hp5", 1)
        _pick(side.tank.agitation_choice, "ago")
        _pick(side.chemistry.use_choice, USE_BATCH)
        _pick(side.time.source_combo, BASE_BATCH)
        side.time.temperature_spin.setValue(26)

        assert side.time.plan_view.rows == [
            ("Base time of the batch: ID-11 Bottle", "", "7:30"),
            ("Reuse: 2 rolls through this batch at 10% per roll", "+20%", "9:00"),
        ]
        assert side.time.result_label.text() == "Enter in AGO: 9:00"
        assert not side.time.reuse_btn.isHidden()
        side.time.reuse_btn.setChecked(False)
        assert side.time.result_label.text() == "Enter in AGO: 7:30"

    def test_another_rotary_processor_reduces_only_by_the_users_percent(self, side):
        side.session.set_count("hp5", 1)
        _mix(side, "ilford-id11", "1+1")
        _pick(side.tank.agitation_choice, "rotary")

        assert side.time.result_label.text() == "Develop for 13:00"
        assert not side.tank.rotary_box.isHidden()
        assert side.tank.volume() == 0 and "rotary volume" in side.tank.need_label.text()
        side.tank.rotary_spin.setValue(15)
        assert side.time.result_label.text() == "Develop for 11:03"

    def test_the_push_picks_the_makers_row_for_the_exposure_index(self, side):
        side.session.set_count("hp5", 1)
        _mix(side, "ilford-id11", "1+1")
        _pick(side.session.push_combo, "Push +1")

        assert side.time.row_combo.currentText() == "EI 800 · 16:30"
        assert side.time.result_label.text() == "Develop for 16:30"
        assert side.time.messages.texts("warning") == []

        _pick(side.session.push_combo, "Push +2")
        assert side.time.row_combo.currentText() == "EI 800 · 16:30"
        assert "No general push factor exists" in side.time.messages.texts("warning")[0]

    def test_a_printed_range_asks_for_the_time(self, side):
        side.session.other_spin.setValue(1)
        _mix(side, "kodak-xtol", "stock")
        _pick(side.time.film_combo, "Foma Fomapan 100 Classic")

        assert side.time.row_combo.currentText() == "EI 100 · 5:00 to 6:00"
        assert side.time.sheet_hint.text() == "The maker prints 5:00 to 6:00. Type the time you want."
        assert not side.time.time_edit.isHidden() and side.time.plan().seconds is None
        side.time.time_edit.setText("5:30")
        assert side.time.result_label.text() == "Develop for 5:30"

    def test_the_base_time_can_be_typed_or_come_from_a_recipe_or_the_batch(self, side):
        side.session.set_count("hp5", 1)
        _pick(side.time.source_combo, BASE_TYPED)
        side.time.time_edit.setText("9:30")
        assert side.time.result_label.text() == "Develop for 9:30"
        assert not side.time.base_temperature_spin.isHidden() and side.time.film_combo.isHidden()

        _pick(side.time.source_combo, BASE_RECIPE)
        assert side.time.sheet_hint.text() == "Choose a saved process that holds a time."
        _pick(side.time.recipe_combo, "recipe")
        assert side.time.result_label.text() == "Develop for 11:00"
        assert side.time.recipe_id() == "recipe"

        _pick(side.time.source_combo, BASE_BATCH)
        assert "Choose a Shelf Batch" in side.time.sheet_hint.text()
        _pick(side.chemistry.use_choice, USE_BATCH)
        assert side.time.plan_view.rows == [
            ("Base time of the batch: ID-11 Bottle", "", "7:30"),
            ("Reuse: 2 rolls through this batch", "+20%", "9:00"),
        ]
        assert not side.time.reuse_btn.isHidden()
        side.time.reuse_btn.setChecked(False)
        assert side.time.result_label.text() == "Develop for 7:30"

    def test_a_c41_kit_reads_its_own_time_for_30_degrees(self, side):
        side.session.set_count("hp5", 1)
        _pick(side.session.process_choice, "C-41")
        _mix(side, "tetenal-colortec-c41")

        assert side.time.temperature() == 38
        assert side.time.result_label.text() == "Develop for 3:15"
        assert side.chemistry.amounts_label.text().startswith("Each bath takes 290 mL.")
        side.time.temperature_spin.setValue(30)
        assert side.time.result_label.text() == "Develop for 8:00"
        assert [(step.name, step.seconds) for step in side.steps._steps] == [
            ("Pre-Heat", 300),
            ("Developer", 480),
            ("Blix", 360),
            ("Wash", 360),
            ("Stabilizer", 60),
        ]
        side.time.temperature_spin.setValue(34)
        assert side.time.result_label.text() == "No time for these settings"
        assert "Bring the developer to 38 °C" in side.time.messages.texts("warning")[0]

    def test_color_grays_out_the_rotary_reduction(self, side):
        _pick(side.tank.agitation_choice, "rotary")
        assert side.tank.rotary_spin.isEnabled()
        _pick(side.session.process_choice, "E-6")
        assert not side.tank.rotary_spin.isEnabled()


class TestTankAndChemistry:
    def test_the_volume_follows_the_tank_until_it_is_typed_over(self, side):
        side.session.set_count("hp5", 1)
        assert side.tank.volume() == 290 and side.tank.minimum_btn.isHidden()

        side.tank.volume_spin.setValue(200)
        assert side.tank.messages.texts("warning") == ["This is under the 290 mL the tank needs."]
        assert not side.tank.minimum_btn.isHidden()
        side.session.other_spin.setValue(1)
        assert side.tank.volume() == 200

        side.tank.minimum_btn.click()
        assert side.tank.volume() == 580 and side.tank.minimum_btn.isHidden()
        assert "holds 1 roll of 35mm film" in side.tank.messages.texts()[0]

    def test_a_120_film_upright_asks_for_the_volume(self, side):
        side.session.set_count("trix", 1)
        assert side.tank.volume() == 0
        assert side.tank.need_label.text() == "No verified upright volume for these films. Read it under the tank and type it."
        assert side.tank.films_label.text() == "1 film in this run"

    def test_xtol_one_to_one_warns_at_an_ago_volume(self, side):
        _pick(side.tank.tank_combo, "paterson-multi-8")
        _pick(side.tank.agitation_choice, "ago")
        side.session.other_spin.setValue(8)
        _mix(side, "kodak-xtol", "1:1")

        assert side.tank.volume() == 950
        warning = side.chemistry.messages.texts("warning")[0]
        assert "at least 100 mL of stock per roll" in warning and "1600 mL" in warning
        assert "j109" in side.chemistry.source_label.url.lower() or "J-109" in side.chemistry.source_label.text()

    def test_a_small_d76_mix_adds_kodaks_ten_percent_as_a_line(self, side):
        side.session.other_spin.setValue(1)
        side.tank.volume_spin.setValue(237)
        _mix(side, "kodak-d76", "1:1")
        _pick(side.time.film_combo, "Kodak Tri-X 400")

        assert [row[1] for row in side.time.plan_view.rows] == ["", "+10%"]
        assert not side.time.low_volume_btn.isHidden()
        side.time.low_volume_btn.setChecked(False)
        assert side.time.result_label.text() == "Develop for 9:45"

    def test_add_to_shelf_keeps_the_mix_as_a_batch_at_its_volume(self, side):
        saved = []
        side.inventory_saved.connect(lambda: saved.append(True))
        side.session.other_spin.setValue(1)
        side.tank.volume_spin.setValue(500)
        _mix(side, "ilford-id11", "stock")
        assert "500 mL of it develops 5 rolls." in " ".join(side.chemistry.messages.texts("muted"))

        side.chemistry.shelf_btn.click()

        batch = side._inventory.chemistry[-1]
        assert (batch.name, batch.volume_ml, batch.capacity_rolls, batch.comp_amount, batch.comp_every) == (
            "Ilford ID-11 stock",
            500,
            5,
            10,
            0.5,
        )
        assert (batch.mixed_on, batch.product_id) == ("2026-11-24", "ilford-id11")
        assert InventoryStore.load().get_chemistry(batch.id) == batch
        assert saved == [True]
        assert side.chemistry.use_choice.currentData() == USE_BATCH and side.chemistry.batch_combo.currentData() == batch.id
        assert side.chemistry.state().batch is batch and side.chemistry.state().product.id == "ilford-id11"
        assert side.chemistry.product_combo.isHidden()
        assert "0 rolls developed so far, 5 rolls left." in side.chemistry.batch_status.text()

    def test_a_one_shot_dilution_is_not_kept_on_the_shelf(self, side):
        side.session.other_spin.setValue(1)
        _mix(side, "adox-rodinal", "1+50")
        assert not side.chemistry.shelf_btn.isEnabled()
        _mix(side, "ilford-ddx", "1+4")
        assert side.chemistry.shelf_btn.isEnabled()

    def test_a_shelf_batch_shows_its_use_and_warns_past_its_capacity(self, side):
        side.session.set_count("hp5", 1)
        _pick(side.chemistry.use_choice, USE_BATCH)

        assert [side.chemistry.batch_combo.itemText(i) for i in range(side.chemistry.batch_combo.count())] == ["ID-11 Bottle"]
        assert side.chemistry.batch_status.text() == "2 rolls developed so far, 8 rolls left. Reuse step: 10% more time after every 1 roll."
        side.session.other_spin.setValue(9)
        assert side.chemistry.messages.texts("warning") == ["This run takes 10 rolls and the batch has 8 rolls left."]

    def test_another_developer_is_named_for_the_log(self, side):
        side.session.set_count("hp5", 1)
        _mix(side, "")
        assert not side.chemistry.name_edit.isHidden() and not side.chemistry.dilution_edit.isHidden()
        assert not side.finish.log_btn.isEnabled()
        side.chemistry.name_edit.setText("Caffenol")
        side.chemistry.dilution_edit.setText("stock")
        assert side.finish.log_btn.isEnabled()
        assert side.chemistry.amounts_label.text() == "Use 290 mL as it is, with no water."


class TestSession:
    def test_each_fridge_line_with_film_shows_its_film_format_and_count(self, side):
        session = side.session
        labels = [label.text() for label in session.rolls_box.findChildren(QLabel)]
        assert labels == ["Ilford HP5 Plus · 35mm · 3 in stock", "Kodak Tri-X 400 · 120 · 2 in stock"]
        assert list(session.count_fields) == ["hp5", "trix"]
        assert [field.maximum() for field in session.count_fields.values()] == [3, 2]
        assert session.rolls_empty.isHidden() and session.counts() == {}

    def test_the_counts_make_the_run(self, side):
        session = side.session
        session.set_count("hp5", 2)
        session.set_count("trix", 9)

        assert session.counts() == {"hp5": 2, "trix": 2}
        assert session.load().films_35mm == 2 and session.load().films_120 == 2
        assert session.rolls() == 4
        assert side.tank.films_label.text() == "4 films in this run"
        assert session.film_names() == ["Ilford HP5 Plus", "Kodak Tri-X 400"]

    def test_a_refresh_keeps_the_counts_up_to_the_rolls_left(self, side):
        session = side.session
        session.set_count("hp5", 3)
        session.set_count("trix", 1)
        side._inventory.get_fridge_item("hp5").quantity = 1
        side._inventory.get_fridge_item("trix").quantity = 0

        side.refresh_inventory()

        assert session.counts() == {"hp5": 1} and list(session.count_fields) == ["hp5"]
        assert side.tank.films_label.text() == "1 film in this run"

    def test_the_develop_tab_opens_on_a_line_or_on_the_run_as_it_is(self, side):
        side.develop_roll("")
        assert side.session.counts() == {}
        side.develop_roll("trix")
        side.develop_roll("trix")
        side.develop_roll("missing")
        assert side.session.counts() == {"trix": 1}


class TestLog:
    def test_logging_takes_the_rolls_off_their_lines_as_developed_records(self, side):
        saved = []
        side.inventory_saved.connect(lambda: saved.append(True))
        side.session.set_count("hp5", 2)
        side.session.set_count("trix", 1)
        _pick(side.chemistry.use_choice, USE_BATCH)
        _pick(side.time.source_combo, BASE_BATCH)
        side.time.temperature_spin.setValue(20)
        assert side.finish.summary_label.text() == "3 films · ID-11 Bottle · 9:00 · 20 °C"
        assert list(side.finish._bath_toggles) == ["fix"]

        side.finish.log_btn.click()

        stored = InventoryStore.load()
        assert [(item.id, item.quantity) for item in stored.fridge] == [("hp5", 1), ("trix", 1), ("gone", 0)]
        developed = [record for record in stored.films if record.id != "old"]
        assert sorted((record.film, record.format, record.price) for record in developed) == [
            ("Ilford HP5 Plus", "35mm", 8.0),
            ("Ilford HP5 Plus", "35mm", 8.0),
            ("Kodak Tri-X 400", "120", None),
        ]
        for record in developed:
            assert (record.status, record.developed_on, record.chemistry_id, record.developer) == (
                FILM_DEVELOPED,
                "2026-11-24",
                "dev",
                "ID-11 Bottle",
            )
            assert (record.dilution, record.time_seconds, record.temperature_c, record.push_pull) == ("stock", 540, 20.0, 0)
        assert [use.rolls for use in stored.get_chemistry("dev").uses] == [2, 1, 1, 1]
        assert [use.time_seconds for use in stored.get_chemistry("dev").uses[1:]] == [540, 540, 540]
        assert len(stored.get_chemistry("fix").uses) == 3
        assert saved == [True]
        assert side.finish.status_label.text() == "Logged 3 films."
        assert side.session.counts() == {} and side.session.count_fields["hp5"].maximum() == 1
        assert "trix" in side.session.count_fields
        assert not side.finish.log_btn.isEnabled()

    def test_a_bath_can_be_left_out_of_the_log(self, side):
        side.session.set_count("hp5", 1)
        _pick(side.chemistry.use_choice, USE_BATCH)
        side.finish._bath_toggles["fix"].setChecked(False)
        side.finish.log_btn.click()
        assert side._inventory.get_chemistry("fix").uses == []

    def test_a_fresh_mix_and_a_film_outside_the_fridge_log_without_a_batch(self, side):
        side.session.set_count("hp5", 1)
        side.session.other_spin.setValue(1)
        side.session.other_name.setText("Fomapan 400")
        _pick(side.session.push_combo, "Push +1")
        _mix(side, "adox-rodinal", "1+50")
        _pick(side.time.source_combo, BASE_TYPED)
        side.time.time_edit.setText("11")

        side.finish.log_btn.click()

        stored = InventoryStore.load()
        record = stored.films[0]
        assert (record.status, record.chemistry_id, record.developer, record.dilution, record.time_seconds, record.push_pull) == (
            FILM_DEVELOPED,
            "",
            "Adox Rodinal",
            "1+50",
            660,
            1,
        )
        assert [record.id for record in stored.films[1:]] == ["old"]
        assert stored.get_fridge_item("hp5").quantity == 2
        assert len(side._inventory.get_chemistry("dev").uses) == 1
        assert [use.film for use in side._inventory.get_chemistry("fix").uses] == ["Ilford HP5 Plus", "Fomapan 400"]
        assert side.session.other_films() == 0

    def test_with_ago_the_log_holds_the_time_entered_and_the_temperature_it_is_for(self, side):
        side.session.set_count("hp5", 1)
        _mix(side, "ilford-id11", "1+1")
        _pick(side.tank.agitation_choice, "ago")
        side.time.temperature_spin.setValue(24)
        side.finish.log_btn.click()
        record = side._inventory.films[0]
        assert (record.time_seconds, record.temperature_c) == (780, 20.0)


class TestRemembered:
    def test_the_tank_the_agitation_and_the_volume_come_back(self, clock):
        repo = FakeRepo()
        first = DevelopSidebar(repo, _inventory(), _library, today=lambda: TODAY, clock=clock)
        _pick(first.tank.tank_combo, "paterson-multi-3")
        _pick(first.tank.agitation_choice, "rotary")
        first.tank.rotary_spin.setValue(12)
        _pick(first.tank.agitation_choice, "ago")
        first.tank.volume_spin.setValue(500)
        _pick(first.session.process_choice, "C-41")
        _mix(first, "cinestill-cs41")

        again = DevelopSidebar(repo, _inventory(), _library, today=lambda: TODAY, clock=clock)

        assert again.tank.tank_combo.currentData() == "paterson-multi-3"
        assert (again.tank.agitation(), again.tank.rotary_percent()) == ("ago", 12)
        assert again.tank.volume() == 500 and not again.tank.minimum_btn.isHidden()
        assert again.session.process() == "C-41"
        assert again.chemistry.product_combo.currentData() == "cinestill-cs41"

    def test_the_first_run_starts_from_the_makers_defaults(self, side):
        assert (side.tank.agitation(), side.tank.rotary_percent()) == ("hand", 0)


class TestStepsAndTimer:
    def _ready(self, side) -> None:
        side.session.set_count("hp5", 1)
        _mix(side, "ilford-id11", "1+1")

    def test_the_steps_follow_the_developer_and_show_the_agitation_its_time_assumes(self, side):
        self._ready(side)
        assert side.steps.kit_combo.currentData() == "ilford-bw"
        assert side.steps.durations() == [780, 10, 300, 600, None]
        assert "first 10 seconds of each minute" in side.steps.cue_label.text()
        assert "Film-processing-chart" in side.steps.source_label.url

        _mix(side, "kodak-d76", "stock")
        _pick(side.time.film_combo, "Kodak Tri-X 400")
        assert side.steps.kit_combo.currentData() == "kodak-bw"
        assert "every 30 seconds" in side.steps.cue_label.text()

        _pick(side.tank.agitation_choice, "ago")
        assert side.steps.cue_label.isHidden()

    @staticmethod
    def _step_hints(side) -> list[str]:
        return [label.text() for label in side.steps.rows_box.findChildren(QLabel) if label.property("hint")]

    def test_with_ago_the_steps_show_their_times_and_no_temperature(self, side):
        self._ready(side)
        assert any("°C" in text for text in self._step_hints(side))

        _pick(side.tank.agitation_choice, "ago")

        assert self._step_hints(side) == ["The maker's range is 2:00 to 5:00.", "The maker's range is 5:00 to 10:00."]
        assert side.steps.durations() == [780, 10, 300, 600, None]

        _pick(side.session.process_choice, "C-41")
        _mix(side, "tetenal-colortec-c41")
        assert not any("°C" in text for text in self._step_hints(side)) and side.steps.kit_note.isHidden()
        _pick(side.tank.agitation_choice, "hand")
        assert not side.steps.kit_note.isHidden()

    def test_a_typed_step_time_stays_when_the_plan_changes(self, side):
        self._ready(side)
        side.steps._edits[2].setText("4:00")
        side.time.temperature_spin.setValue(24)
        assert side.steps.durations() == [540, 10, 240, 600, None]

    def test_the_countdown_rings_once_and_moves_through_the_steps(self, side, clock, monkeypatch):
        rings = []
        monkeypatch.setattr("negpy.desktop.view.widgets.develop_timer.QApplication.beep", lambda: rings.append(True))
        self._ready(side)
        steps = side.steps
        assert steps.step_label.text() == "Step 1 of 5: Developer" and steps.clock_label.text() == "13:00"
        assert steps.start_btn.isEnabled() and not steps.pause_btn.isEnabled() and steps._edits[0].isEnabled()

        steps.start_btn.click()
        clock.now += 5
        steps.tick()
        assert steps.clock_label.text() == "12:55"
        assert not steps.agitate_label.isHidden()
        assert not steps._edits[0].isEnabled() and not steps.kit_combo.isEnabled()
        clock.now += 15
        steps.tick()
        assert steps.agitate_label.isHidden()

        steps.pause_btn.click()
        clock.now += 1000
        steps.tick()
        assert steps.clock_label.text() == "12:40" and rings == []
        side.time.temperature_spin.setValue(24)
        assert steps.durations()[0] == 780

        steps.start_btn.click()
        clock.now += 770
        steps.tick()
        steps.tick()
        assert rings == [True] and steps.clock_label.text() == "+0:10"

        steps.next_btn.click()
        assert steps.step_label.text() == "Step 2 of 5: Stop Bath" and steps.clock_label.text() == "0:10"
        clock.now += 11
        steps.tick()
        assert rings == [True, True]
        for _ in range(4):
            steps.next_btn.click()
        assert steps.step_label.text() == "All steps are done." and not steps.next_btn.isEnabled()

        steps.reset_btn.click()
        assert steps.step_label.text() == "Step 1 of 5: Developer"
        assert steps.durations()[0] == 540 and steps._edits[0].isEnabled()

    def test_the_clock_reads_time_left_time_over_and_time_gone(self):
        assert (clock_text(59.2, 0.8), clock_text(0.0, 60), clock_text(-12.4, 72.4), clock_text(None, 75)) == (
            "1:00",
            "0:00",
            "+0:12",
            "1:15",
        )


class TestMixingCalculator:
    def test_a_dilution_for_any_volume_and_its_inverse(self, side):
        mixing = side.mixing
        mixing.dilution_edit.setText("1+9")
        assert mixing.amounts_label.text() == "Measure 30 mL of concentrate and 270 mL of water for 300 mL."

        _pick(mixing.product_combo, "kodak-hc110")
        _pick(mixing.dilution_combo, "1:31")
        mixing.volume_spin.setValue(500)
        assert mixing.amounts_label.text() == "Measure 16 mL of concentrate and 484 mL of water for 500 mL."
        assert mixing.dilution_edit.isHidden() and "j24" in mixing.source_label.url

        mixing.have_spin.setValue(31.3)
        assert mixing.makes_label.text() == "31.3 mL of concentrate makes 1001.6 mL at this dilution."

        _pick(mixing.product_combo, "")
        mixing.dilution_edit.setText("1+1+100")
        mixing.volume_spin.setValue(510)
        assert mixing.amounts_label.text() == "Measure 5 mL + 5 mL, then 500 mL of water for 510 mL."
        assert mixing.amounts_hint.isHidden()
        mixing.dilution_edit.setText("soup")
        assert mixing.amounts_label.isHidden() and not mixing.amounts_hint.isHidden()
        assert mixing.amounts_hint.text() == "Type a dilution such as 1+31, 1:31 or 1+1+100."

    def test_a_kit_is_cut_to_a_smaller_volume(self, side):
        mixing = side.mixing
        _pick(mixing.mode_choice, MODE_KIT)
        assert mixing.dilution_box.isHidden() and not mixing.kit_box.isHidden()
        for spin, amount in zip(mixing.part_spins, (100, 100, 50)):
            spin.setValue(amount)

        assert mixing.kit_label.text() == "Part A: 30 mL\nPart B: 30 mL\nPart C: 15 mL\nWater: 225 mL"

        mixing.part_spins[3].setValue(900)
        assert mixing.kit_label.text() == ""
        assert mixing.messages.texts("warning") == ["The parts add up to more than the kit makes. Check the figures from the kit's sheet."]


class TestInTheRightPanel:
    def test_develop_sits_after_scan_and_shares_the_inventory(self, qapp):
        from negpy.desktop.view.sidebar.right_panel import RightPanel

        panel = RightPanel(FakeController(FakeRepo()))

        assert panel._group_keys == ["roll", "frame", "metadata", "export", "scan", "develop", "inventory"]
        assert panel.develop_sidebar._inventory is panel.inventory_sidebar.inventory
        assert panel.inventory_sidebar.fridge.inventory() is panel.inventory_sidebar.inventory
        panel.show_tab_by_key("develop")
        assert panel.group_stack.currentWidget().isAncestorOf(panel.develop_sidebar)

    def test_the_chemistry_form_keeps_a_rule_scaled_to_a_small_batch(self, qapp):
        from negpy.desktop.view.sidebar.right_panel import RightPanel

        panel = RightPanel(FakeController(FakeRepo()))
        develop, chemistry = panel.develop_sidebar, panel.inventory_sidebar.chemistry
        _pick(develop.session.process_choice, "C-41")
        develop.tank.volume_spin.setValue(150)
        _mix(develop, "cinestill-cs41")
        develop.chemistry.shelf_btn.click()
        batch = develop.chemistry.state().batch
        assert (batch.comp_amount, batch.comp_every) == (13.33, 1)

        chemistry.notes_edit.setText("small batch")

        assert (batch.notes, batch.comp_amount, batch.comp_every) == ("small batch", 13.33, 1)
        _pick(develop.session.process_choice, "B&W")
        _mix(develop, "ilford-id11", "stock")
        develop.chemistry.shelf_btn.click()
        small = develop.chemistry.state().batch
        assert small.comp_every == 0.15
        chemistry.batch_list.setCurrentRow(1)
        chemistry.notes_edit.setText("small stock")
        assert (small.notes, small.comp_every) == ("small stock", 0.15)

    def test_a_change_on_one_tab_shows_on_the_other(self, qapp, monkeypatch):
        from negpy.desktop.view.sidebar.right_panel import RightPanel

        panel = RightPanel(FakeController(FakeRepo()))
        develop, chemistry = panel.develop_sidebar, panel.inventory_sidebar.chemistry

        monkeypatch.setattr(chemistry_module, "AddChemistryDialog", _CustomBatch())
        chemistry.add_btn.click()
        chemistry.name_edit.setText("Fresh Developer")
        _pick(develop.chemistry.use_choice, USE_BATCH)
        assert develop.chemistry.batch_combo.currentText() == "Fresh Developer"

        develop.session.other_spin.setValue(1)
        develop.finish.log_btn.click()
        assert chemistry.use_list.count() == 1

    def test_the_chemistry_shelf_opens_the_develop_tab(self, qapp):
        from negpy.desktop.view.sidebar.right_panel import RightPanel

        panel = RightPanel(FakeController(FakeRepo()))
        panel.show_tab_by_key("inventory")

        panel.inventory_sidebar.chemistry.develop_btn.click()

        assert panel.group_stack.currentWidget().isAncestorOf(panel.develop_sidebar)
        assert panel.develop_sidebar.session.counts() == {}

    def test_a_line_edited_in_the_fridge_shows_on_the_session_card(self, qapp, monkeypatch):
        from negpy.desktop.view.sidebar.right_panel import RightPanel

        panel = RightPanel(FakeController(FakeRepo()))
        fridge, session = panel.inventory_sidebar.fridge, panel.develop_sidebar.session
        panel.inventory_sidebar.inventory.fridge.append(FridgeItem(id="line", film="Ilford HP5 Plus", format="35mm", quantity=0))
        fridge.refresh()
        assert "line" not in session.count_fields

        fridge.stock_list.setCurrentRow(fridge.stock_list.count() - 1)
        fridge.quantity_spin.setValue(4)

        assert session.count_fields["line"].maximum() == 4


class _CustomBatch:
    """AddChemistryDialog's stand-in for the custom path: accepts at once and gives no batch."""

    def __call__(self, *args, **kwargs):
        return self

    def exec(self):
        return QDialog.DialogCode.Accepted

    def batch(self):
        return None


def test_the_saved_process_list_holds_only_the_users_own_recipes(side):
    """The built-in recipes are the Data Sheet rows, so the recipe list does not repeat them."""
    from negpy.features.metadata.gear_models import DevelopmentProcess, GearLibrary

    library = GearLibrary(
        processes=[
            DevelopmentProcess(id="devtime:x", display_name="Built-in", time_seconds=600, is_bundled=True),
            DevelopmentProcess(id="mine", display_name="My HP5", time_seconds=660),
        ]
    )
    side.time._library = lambda: library
    side.time.refresh_library()
    combo = side.time.recipe_combo
    assert [combo.itemData(i) for i in range(combo.count())] == ["", "mine"]
