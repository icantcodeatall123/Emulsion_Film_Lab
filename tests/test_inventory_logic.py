"""The rules of the Film Fridge and the Chemistry shelf, without a window."""

from datetime import date

import pytest

from negpy.features.metadata.gear_models import Accessory, Camera, DevelopmentProcess, FilmStock, GearLibrary
from negpy.features.metadata.gear_logic import metadata_from_gear
from negpy.features.metadata.models import GEAR_FIELDS, MetadataConfig
from negpy.features.metadata.payload import build_image_description, build_metadata_payload
from negpy.services.inventory import logic
from negpy.services.inventory.logic import DevelopmentPlan
from negpy.services.inventory.metadata import film_summary, metadata_from_film
from negpy.services.inventory.models import (
    COMP_NONE,
    COMP_PERCENT,
    COMP_SECONDS,
    FILM_DEVELOPED,
    FILM_LOADED,
    ChemistryBatch,
    ChemistryUse,
    FilmRecord,
    FridgeItem,
    Inventory,
)

TODAY = date(2026, 11, 18)


def _developer(**kwargs) -> ChemistryBatch:
    defaults = dict(id="dev", name="C-41 Developer", kind="Developer", process="C-41", base_time_seconds=195)
    return ChemistryBatch(**{**defaults, **kwargs})


def _used(batch: ChemistryBatch, *rolls: float) -> ChemistryBatch:
    batch.uses = [ChemistryUse(rolls=r) for r in rolls]
    return batch


class TestDates:
    @pytest.mark.parametrize(("text", "expected"), [("2026-11-18", date(2026, 11, 18)), ("2026-2-3", date(2026, 2, 3))])
    def test_a_full_date_parses(self, text, expected):
        assert logic.parse_date(text) == expected

    @pytest.mark.parametrize("text", ["", "2026", "2026-11", "2026-13-01", "2026-02-30", "soon"])
    def test_anything_else_is_not_a_date(self, text):
        assert logic.parse_date(text) is None

    @pytest.mark.parametrize(
        ("text", "expected"),
        [("2027", date(2027, 12, 31)), ("2027-03", date(2027, 3, 31)), ("2028-02", date(2028, 2, 29)), ("2027-03-05", date(2027, 3, 5))],
    )
    def test_an_expiry_covers_the_whole_period_it_names(self, text, expected):
        assert logic.parse_expiry(text) == expected

    def test_film_is_expired_the_day_after_its_expiry(self):
        item = FridgeItem(expires="2026-11")
        assert not logic.is_expired(item, date(2026, 11, 30))
        assert logic.is_expired(item, date(2026, 12, 1))

    def test_film_without_an_expiry_never_expires(self):
        assert not logic.is_expired(FridgeItem(), TODAY)
        assert not logic.expires_soon(FridgeItem(), TODAY)

    def test_expires_soon_covers_the_warning_window_only(self):
        assert logic.expires_soon(FridgeItem(expires="2026-12"), TODAY)
        assert not logic.expires_soon(FridgeItem(expires="2027-06"), TODAY)
        assert not logic.expires_soon(FridgeItem(expires="2026-10"), TODAY)

    def test_a_typed_date_is_kept_cleared_or_refused(self):
        assert logic.normalize_date("2026-11-18") == "2026-11-18"
        assert logic.normalize_date("  ") == ""
        assert logic.normalize_date("2026-11") is None
        assert logic.normalize_date("2026-11", logic.parse_expiry) == "2026-11"


class TestFridgeMoves:
    def test_loading_a_roll_takes_one_from_the_stock_and_starts_its_record(self):
        inventory = Inventory(fridge=[FridgeItem(id="a", film_stock_id="film-x", film="Tri-X 400", format="120", quantity=2)])

        record = logic.load_film(inventory, "a", camera_id="cam-1", camera="Rolleiflex", today=TODAY)

        assert inventory.fridge[0].quantity == 1
        assert inventory.films == [record]
        assert (record.film_stock_id, record.film, record.format) == ("film-x", "Tri-X 400", "120")
        assert (record.camera_id, record.camera, record.loaded_on, record.status) == ("cam-1", "Rolleiflex", "2026-11-18", FILM_LOADED)

    def test_an_empty_line_loads_nothing(self):
        inventory = Inventory(fridge=[FridgeItem(id="a", quantity=0)])
        assert logic.load_film(inventory, "a", camera_id="", camera="", today=TODAY) is None
        assert inventory.films == []

    def test_returning_a_roll_puts_it_back_on_its_line(self):
        inventory = Inventory(fridge=[FridgeItem(id="a", film_stock_id="film-x", film="Tri-X 400", format="120", quantity=1)])
        record = logic.load_film(inventory, "a", camera_id="", camera="", today=TODAY)

        assert logic.return_film(inventory, record.id)

        assert inventory.fridge[0].quantity == 1
        assert inventory.films == []

    def test_returning_a_roll_whose_line_is_gone_makes_a_new_line(self):
        inventory = Inventory(films=[FilmRecord(id="f", film_stock_id="film-x", film="Tri-X 400", format="120")])

        assert logic.return_film(inventory, "f")

        assert [(item.film, item.format, item.quantity) for item in inventory.fridge] == [("Tri-X 400", "120", 1)]

    def test_a_developed_roll_does_not_go_back(self):
        inventory = Inventory(films=[FilmRecord(id="f", status=FILM_DEVELOPED)])
        assert not logic.return_film(inventory, "f")
        assert len(inventory.films) == 1

    def test_the_fridge_total_counts_every_line(self):
        assert logic.total_rolls(Inventory(fridge=[FridgeItem(quantity=5), FridgeItem(quantity=2)])) == 7


class TestCompensation:
    def test_a_fresh_batch_takes_its_base_time(self):
        assert logic.compensated_time(195, _developer(comp_mode=COMP_PERCENT, comp_amount=2)) == 195

    def test_no_rule_never_adds_time(self):
        assert logic.compensated_time(195, _used(_developer(comp_mode=COMP_NONE, comp_amount=2), 8)) == 195

    def test_percent_adds_a_share_of_the_base_time_per_roll(self):
        batch = _used(_developer(comp_mode=COMP_PERCENT, comp_amount=2), 2, 4)
        assert logic.compensation_steps(batch) == 6
        assert logic.compensated_time(195, batch) == 218

    def test_seconds_adds_a_fixed_time_per_step(self):
        batch = _used(_developer(comp_mode=COMP_SECONDS, comp_amount=15, comp_every=4), 4, 4, 1)
        assert logic.compensation_steps(batch) == 2
        assert logic.compensated_time(195, batch) == 225

    def test_a_step_starts_only_when_its_rolls_are_complete(self):
        batch = _used(_developer(comp_mode=COMP_SECONDS, comp_amount=15, comp_every=4), 3.75)
        assert logic.compensated_time(195, batch) == 195

    def test_quarter_rolls_add_up_to_a_whole_step(self):
        batch = _used(_developer(comp_mode=COMP_PERCENT, comp_amount=10), 0.25, 0.25, 0.25, 0.25)
        assert logic.compensation_steps(batch) == 1

    def test_a_half_second_rounds_up(self):
        assert logic.compensated_time(195, _used(_developer(comp_mode=COMP_PERCENT, comp_amount=2), 5)) == 215
        assert logic.compensated_time(30, _used(_developer(comp_mode=COMP_SECONDS, comp_amount=0.5), 1)) == 31

    def test_the_time_can_be_asked_for_any_use(self):
        batch = _developer(comp_mode=COMP_PERCENT, comp_amount=10)
        assert logic.compensated_time(600, batch, used=3) == 780

    @pytest.mark.parametrize("field", ["comp_amount", "comp_every"])
    def test_a_rule_without_an_amount_or_a_step_is_off(self, field):
        batch = _used(_developer(**{"comp_mode": COMP_PERCENT, "comp_amount": 2, field: 0}), 5)
        assert logic.compensation_steps(batch) == 0


class TestBatchStatus:
    def test_a_new_batch_is_fresh(self):
        assert logic.batch_status(_developer(mixed_on="2026-11-10", shelf_life_days=56, capacity_rolls=16), TODAY) == logic.STATUS_FRESH

    def test_low_near_the_end_of_its_capacity(self):
        batch = _used(_developer(capacity_rolls=16), 13)
        assert logic.batch_status(batch, TODAY) == logic.STATUS_LOW
        assert logic.remaining_rolls(batch) == 3

    def test_spent_at_capacity(self):
        assert logic.batch_status(_used(_developer(capacity_rolls=16), 16), TODAY) == logic.STATUS_SPENT

    def test_low_near_the_end_of_its_shelf_life(self):
        assert logic.batch_status(_developer(mixed_on="2026-10-01", shelf_life_days=56), TODAY) == logic.STATUS_LOW

    def test_expired_past_its_shelf_life(self):
        batch = _developer(mixed_on="2026-09-01", shelf_life_days=56)
        assert logic.expires_on(batch) == date(2026, 10, 27)
        assert logic.batch_status(batch, TODAY) == logic.STATUS_EXPIRED

    def test_retired_wins(self):
        assert logic.batch_status(_used(_developer(capacity_rolls=1, retired=True), 5), TODAY) == logic.STATUS_RETIRED

    def test_a_one_shot_batch_has_no_capacity(self):
        batch = _used(_developer(one_shot=True, capacity_rolls=1), 5)
        assert logic.remaining_rolls(batch) is None
        assert logic.batch_status(batch, TODAY) == logic.STATUS_FRESH

    def test_age_counts_from_the_day_it_was_mixed(self):
        assert logic.age_days(_developer(mixed_on="2026-11-01"), TODAY) == 17
        assert logic.age_days(_developer(), TODAY) is None


class TestLogDevelopment:
    def _inventory(self) -> Inventory:
        return Inventory(
            films=[FilmRecord(id="f", film="Gold 200", push_pull=1)],
            chemistry=[
                _used(_developer(comp_mode=COMP_PERCENT, comp_amount=2, dilution="stock", temperature_c=38.9), 5),
                ChemistryBatch(id="blix", name="Blix", kind="Blix", process="C-41"),
            ],
        )

    def test_every_bath_takes_the_rolls_and_the_developer_takes_the_time(self):
        inventory = self._inventory()
        plan = DevelopmentPlan(developer_id="dev", bath_ids=("blix",), rolls=2, film="Gold 200")

        assert logic.planned_time(inventory, plan) == 215
        assert logic.log_development(inventory, plan, TODAY)

        developer, blix = inventory.chemistry
        assert logic.rolls_used(developer) == 7
        assert developer.uses[-1].time_seconds == 215
        assert developer.uses[-1].date == "2026-11-18"
        assert logic.rolls_used(blix) == 2
        assert blix.uses[-1].time_seconds is None

    def test_the_time_is_set_before_this_run_counts(self):
        inventory = self._inventory()
        logic.log_development(inventory, DevelopmentPlan(developer_id="dev", rolls=4), TODAY)
        assert inventory.chemistry[0].uses[-1].time_seconds == 215

    def test_the_film_record_becomes_developed_with_what_developed_it(self):
        inventory = self._inventory()
        plan = DevelopmentPlan(developer_id="dev", rolls=1, film="Gold 200", film_record_id="f", base_seconds=210)

        logic.log_development(inventory, plan, TODAY)

        record = inventory.get_film("f")
        assert record.status == FILM_DEVELOPED
        assert (record.developed_on, record.chemistry_id, record.developer) == ("2026-11-18", "dev", "C-41 Developer")
        assert (record.dilution, record.temperature_c, record.time_seconds) == ("stock", 38.9, 231)
        assert record.push_pull == 1

    def test_the_plan_can_carry_a_recipe(self):
        inventory = self._inventory()
        plan = DevelopmentPlan(developer_id="dev", film_record_id="f", process_id="p", dilution="1+1", temperature_c=20.0, push_pull=2)

        logic.log_development(inventory, plan, TODAY)

        record = inventory.get_film("f")
        assert (record.process_id, record.dilution, record.temperature_c, record.push_pull) == ("p", "1+1", 20.0, 2)

    def test_a_run_without_a_base_time_still_counts(self):
        inventory = Inventory(chemistry=[_developer(base_time_seconds=None)])
        assert logic.log_development(inventory, DevelopmentPlan(developer_id="dev"), TODAY)
        assert inventory.chemistry[0].uses[-1].time_seconds is None

    def test_a_bath_named_twice_or_as_the_developer_counts_once(self):
        inventory = self._inventory()
        logic.log_development(inventory, DevelopmentPlan(developer_id="dev", bath_ids=("blix", "blix", "dev"), rolls=1), TODAY)
        assert len(inventory.chemistry[0].uses) == 2
        assert len(inventory.chemistry[1].uses) == 1

    def test_an_unknown_developer_logs_nothing(self):
        inventory = self._inventory()
        assert not logic.log_development(inventory, DevelopmentPlan(developer_id="nope", bath_ids=("blix",)), TODAY)
        assert inventory.chemistry[1].uses == []

    def test_a_use_can_be_removed(self):
        batch = _used(_developer(), 1, 2)
        assert logic.remove_use(batch, batch.uses[0].id)
        assert logic.rolls_used(batch) == 2
        assert not logic.remove_use(batch, "missing")


class TestFilmMetadata:
    def _library(self) -> GearLibrary:
        return GearLibrary(
            cameras=[Camera(id="cam", make="Leica", model="M6")],
            film_stocks=[FilmStock(id="film", manufacturer="Kodak", stock_name="Gold 200", iso=200)],
            processes=[DevelopmentProcess(id="proc", developer="C-41")],
        )

    def test_a_loaded_roll_fills_the_gear(self):
        record = FilmRecord(film_stock_id="film", film="Kodak Gold 200", format="35mm", camera_id="cam", camera="Leica M6", push_pull=1)

        meta = metadata_from_film(MetadataConfig(developer="keep"), self._library(), record)

        assert (meta.camera_id, meta.camera_make, meta.camera_model) == ("cam", "Leica", "M6")
        assert (meta.film_stock_id, meta.film, meta.film_iso, meta.format) == ("film", "Kodak Gold 200", 200, "35mm")
        assert meta.push_pull == 1
        assert meta.developer == "keep"

    def test_a_developed_roll_fills_the_process_too(self):
        record = FilmRecord(
            status=FILM_DEVELOPED, process_id="proc", developer="C-41 Developer", dilution="stock", time_seconds=214, temperature_c=38.9
        )

        meta = metadata_from_film(MetadataConfig(), self._library(), record)

        assert (meta.process_id, meta.developer, meta.process_dilution) == ("proc", "C-41 Developer", "stock")
        assert (meta.process_time_seconds, meta.process_temperature_c) == (214, 38.9)

    def test_gear_the_library_no_longer_holds_keeps_its_name(self):
        record = FilmRecord(
            film_stock_id="gone", film="Fomapan 100", camera_id="gone", camera="Pentax 67", process_id="gone", status=FILM_DEVELOPED
        )

        meta = metadata_from_film(MetadataConfig(), self._library(), record)

        assert (meta.camera_id, meta.camera_model) == ("", "Pentax 67")
        assert (meta.film_stock_id, meta.film) == ("", "Fomapan 100")
        assert meta.process_id == ""

    def test_a_roll_without_a_camera_leaves_the_camera_alone(self):
        meta = metadata_from_film(MetadataConfig(camera_id="cam", camera_model="M6"), self._library(), FilmRecord(film="Gold 200"))
        assert (meta.camera_id, meta.camera_model) == ("cam", "M6")

    def test_the_summary_names_film_camera_and_date(self):
        assert film_summary(FilmRecord(film="Gold 200", camera="Leica M6", loaded_on="2026-11-02")) == "Gold 200 · Leica M6 · 2026-11-02"
        assert film_summary(FilmRecord(film="Gold 200")) == "Gold 200"


class TestFlashAndFilter:
    def _library(self) -> GearLibrary:
        return GearLibrary(
            flashes=[Accessory(id="flash", make="Godox", model="V1")],
            filters=[Accessory(id="filter", display_name="Yellow 022")],
        )

    def test_a_pick_writes_the_link_and_the_name(self):
        meta = metadata_from_gear(MetadataConfig(), self._library(), flash_id="flash", filter_id="filter")
        assert (meta.gear_flash_id, meta.gear_flash) == ("flash", "Godox V1")
        assert (meta.gear_filter_id, meta.gear_filter) == ("filter", "Yellow 022")

    def test_another_pick_leaves_them_alone_and_a_clear_empties_them(self):
        library = self._library()
        meta = metadata_from_gear(MetadataConfig(), library, flash_id="flash", filter_id="filter")

        assert metadata_from_gear(meta, library, camera_id="").gear_flash == "Godox V1"
        cleared = metadata_from_gear(meta, library, flash_id="", filter_id="")
        assert (cleared.gear_flash_id, cleared.gear_flash, cleared.gear_filter_id, cleared.gear_filter) == ("", "", "", "")

    def test_they_travel_with_the_gear_and_reach_the_export(self):
        assert {"gear_flash_id", "gear_flash", "gear_filter_id", "gear_filter"} <= set(GEAR_FIELDS)
        payload = build_metadata_payload(MetadataConfig(gear_flash_id="flash", gear_filter="Yellow 022"), self._library())
        assert (payload.flash, payload.lens_filter) == ("Godox V1", "Yellow 022")
        assert ("Flash unit", "Godox V1") in payload.to_preview_pairs()
        assert build_image_description(payload, ("flash", "filter")) == "Godox V1 • Yellow 022"


class TestReviewedEdges:
    def test_removing_a_run_puts_its_roll_back_to_exposed(self):
        inventory = Inventory(films=[FilmRecord(id="f", film="Gold 200")], chemistry=[_developer(dilution="stock")])
        logic.log_development(inventory, DevelopmentPlan(developer_id="dev", film_record_id="f"), TODAY)
        batch = inventory.chemistry[0]

        assert logic.remove_use(batch, batch.uses[0].id, inventory)

        record = inventory.get_film("f")
        assert (record.status, record.developed_on, record.chemistry_id, record.developer, record.time_seconds) == (
            "Exposed",
            "",
            "",
            "",
            None,
        )

    def test_removing_a_run_leaves_a_roll_another_batch_developed(self):
        inventory = Inventory(films=[FilmRecord(id="f", status=FILM_DEVELOPED, chemistry_id="other")], chemistry=[_developer()])
        batch = _used(inventory.chemistry[0], 1)
        batch.uses[0].film_record_id = "f"

        logic.remove_use(batch, batch.uses[0].id, inventory)

        assert inventory.get_film("f").status == FILM_DEVELOPED

    def test_a_plan_that_owns_its_time_logs_none_for_a_blank_one(self):
        inventory = Inventory(chemistry=[_developer()])
        plan = DevelopmentPlan(developer_id="dev", batch_time=False)
        assert logic.planned_time(inventory, plan) is None
        logic.log_development(inventory, plan, TODAY)
        assert inventory.chemistry[0].uses[-1].time_seconds is None

    def test_a_roll_developed_by_hand_leaves_the_process_alone(self):
        meta = metadata_from_film(
            MetadataConfig(developer="Rodinal", process_time_seconds=660), GearLibrary(), FilmRecord(status=FILM_DEVELOPED)
        )
        assert (meta.developer, meta.process_time_seconds) == ("Rodinal", 660)

    def test_a_camera_kept_as_text_survives_a_pick_of_other_gear(self):
        library = GearLibrary(flashes=[Accessory(id="flash", make="Godox", model="V1")])
        meta = metadata_from_gear(MetadataConfig(camera_model="Nikon F3"), library, flash_id="flash")
        assert meta.camera_model == "Nikon F3"
        assert metadata_from_gear(meta, library, camera_id="").camera_model == ""

    def test_a_renamed_flash_exports_its_new_name(self):
        library = GearLibrary(flashes=[Accessory(id="flash", display_name="Godox TT350")])
        payload = build_metadata_payload(MetadataConfig(gear_flash_id="flash", gear_flash="New Flash Unit"), library)
        assert payload.flash == "Godox TT350"
