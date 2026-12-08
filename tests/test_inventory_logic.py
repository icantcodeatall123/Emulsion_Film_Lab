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

    def test_a_typed_date_is_kept_cleared_or_refused(self):
        assert logic.normalize_date("2026-11-18") == "2026-11-18"
        assert logic.normalize_date("  ") == ""
        assert logic.normalize_date("2026-11") is None
        assert logic.normalize_date("2026-11", logic.parse_expiry) == "2026-11"


class TestExpiryAlert:
    WINDOW = 90  # TODAY + 90 days is 2027-02-16

    def test_film_is_past_the_day_after_its_expiry(self):
        item = FridgeItem(expires="2026-11")
        assert logic.days_to_expiry(item, date(2026, 11, 30)) == 0
        assert logic.expiry_state(item, date(2026, 11, 30), self.WINDOW) == logic.EXPIRY_SOON
        assert logic.days_to_expiry(item, date(2026, 12, 1)) == -1
        assert logic.expiry_state(item, date(2026, 12, 1), self.WINDOW) == logic.EXPIRY_PAST

    @pytest.mark.parametrize("expires", ["", "next year", "2026-13"])
    def test_film_without_a_readable_expiry_never_expires(self, expires):
        item = FridgeItem(expires=expires)
        assert logic.days_to_expiry(item, TODAY) is None
        assert logic.expiry_state(item, TODAY, self.WINDOW) == logic.EXPIRY_OK

    @pytest.mark.parametrize(
        ("expires", "state"),
        [
            ("2026-11-17", "past"),
            ("2026-11-18", "soon"),
            ("2027-02-16", "soon"),
            ("2027-02-17", "ok"),
            ("2026-10", "past"),
            ("2026-11", "soon"),
            ("2027-01", "soon"),
            ("2027-02", "ok"),
            ("2025", "past"),
            ("2026", "soon"),
            ("2027", "ok"),
        ],
    )
    def test_the_state_follows_the_date_at_every_precision(self, expires, state):
        assert logic.expiry_state(FridgeItem(expires=expires), TODAY, self.WINDOW) == state

    @pytest.mark.parametrize(("expires", "days"), [("2026", 43), ("2027-01", 74), ("2027-02-16", 90)])
    def test_a_year_or_a_month_counts_to_its_last_day(self, expires, days):
        item = FridgeItem(expires=expires)
        assert logic.days_to_expiry(item, TODAY) == days
        assert logic.expiry_state(item, TODAY, days) == logic.EXPIRY_SOON
        assert logic.expiry_state(item, TODAY, days - 1) == logic.EXPIRY_OK

    def test_film_in_the_freezer_is_flagged_only_past_its_date(self):
        assert logic.expiry_state(FridgeItem(expires="2026-12", storage="Shelf"), TODAY, self.WINDOW) == logic.EXPIRY_SOON
        assert logic.expiry_state(FridgeItem(expires="2026-12", storage="Freezer"), TODAY, self.WINDOW) == logic.EXPIRY_OK
        assert logic.expiry_state(FridgeItem(expires="2026-10", storage="Freezer"), TODAY, self.WINDOW) == logic.EXPIRY_PAST

    def test_a_window_of_zero_days_warns_of_nothing_ahead(self):
        assert logic.expiry_state(FridgeItem(expires="2026-11-18"), TODAY, 0) == logic.EXPIRY_OK
        assert logic.expiry_state(FridgeItem(expires="2026-11-17"), TODAY, 0) == logic.EXPIRY_PAST

    def test_the_counts_cover_the_lines_that_hold_film(self):
        inventory = Inventory(
            fridge=[
                FridgeItem(expires="2026-12"),
                FridgeItem(expires="2027-01", quantity=4),
                FridgeItem(expires="2026-10"),
                FridgeItem(expires="2026-10", quantity=0),
                FridgeItem(expires="2026-12", quantity=0),
                FridgeItem(expires="2026-12", storage="Freezer"),
                FridgeItem(expires="2028"),
                FridgeItem(),
            ]
        )
        assert inventory.expiry_warning_days == 90
        assert logic.expiry_counts(inventory, TODAY) == (2, 1)

        inventory.expiry_warning_days = 30
        assert logic.expiry_counts(inventory, TODAY) == (0, 1)


class TestCost:
    @pytest.mark.parametrize(("film_format", "count"), [("35mm", 36), ("120", 12), ("4×5", 1), ("8×10", 1), ("Other", None), ("", None)])
    def test_a_line_without_a_count_takes_the_usual_one_of_its_format(self, film_format, count):
        assert logic.exposures_per_roll(FridgeItem(format=film_format)) == count
        assert logic.DEFAULT_EXPOSURES.get(film_format) == count

    def test_a_count_on_the_line_wins(self):
        assert logic.exposures_per_roll(FridgeItem(format="35mm", exposures=24)) == 24
        assert logic.exposures_per_roll(FridgeItem(format="Other", exposures=8)) == 8

    def test_the_cost_of_a_frame_divides_the_price_by_the_frames(self):
        assert logic.cost_per_frame(FridgeItem(format="35mm", price=18.0)) == 0.5
        assert logic.cost_per_frame(FridgeItem(format="35mm", price=18.0, exposures=24)) == 0.75
        assert logic.cost_per_frame(FridgeItem(format="4×5", price=5.0)) == 5.0
        assert logic.cost_per_frame(FilmRecord(format="120", price=9.0)) == 0.75

    def test_no_price_or_no_frame_count_gives_no_cost(self):
        assert logic.cost_per_frame(FridgeItem(format="35mm")) is None
        assert logic.cost_per_frame(FridgeItem(format="Other", price=18.0)) is None

    def test_the_stock_value_sums_the_lines_that_have_a_price(self):
        inventory = Inventory(
            fridge=[
                FridgeItem(price=10.0, quantity=3),
                FridgeItem(price=8.5, quantity=2),
                FridgeItem(price=20.0, quantity=0),
                FridgeItem(quantity=4),
                FridgeItem(quantity=0),
            ]
        )
        assert logic.stock_value(inventory) == 47.0
        assert logic.unpriced_lines(inventory) == 1

    def test_a_fridge_without_a_price_has_no_value(self):
        inventory = Inventory(fridge=[FridgeItem(quantity=4)])
        assert logic.stock_value(inventory) is None
        assert logic.stock_value(Inventory(fridge=[FridgeItem(price=0.0, quantity=2)])) == 0.0

    @pytest.mark.parametrize(
        ("amount", "currency", "text"),
        [
            (12.5, "", "12.50"),
            (12.5, "$", "$12.50"),
            (12.5, " € ", "€12.50"),
            (12.5, "US$", "US$12.50"),
            (12.5, "EUR", "12.50 EUR"),
            (12.5, "kr", "12.50 kr"),
            (1234.0, "$", "$1234.00"),
            (0.125, "", "0.13"),
            (0.0, "$", "$0.00"),
        ],
    )
    def test_money_has_two_decimals_and_the_currency_text(self, amount, currency, text):
        assert logic.format_money(amount, currency) == text

    @pytest.mark.parametrize(("text", "price"), [("12.5", 12.5), ("12,50", 12.5), (" 7 ", 7.0), ("0", 0.0), ("9.999", 10.0)])
    def test_a_typed_price_reads_with_a_point_or_a_comma(self, text, price):
        assert logic.parse_price(text) == price

    @pytest.mark.parametrize("text", ["", "abc", "-1", "nan", "inf", "1,234.50"])
    def test_an_unreadable_price_is_refused(self, text):
        assert logic.parse_price(text) is None

    def test_a_typed_count_is_a_whole_number_of_frames(self):
        assert logic.parse_exposures(" 24 ") == 24
        assert [logic.parse_exposures(text) for text in ("", "0", "-3", "3.5", "many")] == [None] * 5


class TestCostFields:
    def test_a_record_without_a_cost_keeps_the_file_shape(self):
        assert list(FridgeItem().to_dict()) == ["id", "filmStockId", "film", "format", "quantity", "expires", "storage", "notes"]
        assert not {"price", "exposures"} & set(FilmRecord().to_dict())

    def test_the_cost_round_trips(self):
        item = FridgeItem(price=12.5, exposures=24)
        assert item.to_dict()["price"] == 12.5
        assert FridgeItem.from_dict(item.to_dict()) == item

        record = FilmRecord(price=0.0, exposures=12)
        assert (record.to_dict()["price"], record.to_dict()["exposures"]) == (0.0, 12)
        assert FilmRecord.from_dict(record.to_dict()) == record

    @pytest.mark.parametrize("factory", [FridgeItem, FilmRecord])
    def test_an_unreadable_cost_reads_as_unknown(self, factory):
        assert (factory.from_dict({}).price, factory.from_dict({}).exposures) == (None, None)
        for data in ({"price": "free", "exposures": "many"}, {"price": -2, "exposures": 0}, {"price": float("nan"), "exposures": -1}):
            loaded = factory.from_dict(data)
            assert (loaded.price, loaded.exposures) == (None, None)
        loaded = factory.from_dict({"price": "12.5", "exposures": "36"})
        assert (loaded.price, loaded.exposures) == (12.5, 36)

    def test_the_fridge_settings_are_written_only_when_set(self):
        assert Inventory().fridge_settings() == {}
        assert Inventory(expiry_warning_days=30, currency="€").fridge_settings() == {"expiryWarningDays": 30, "currency": "€"}
        assert Inventory(expiry_warning_days=0).fridge_settings() == {"expiryWarningDays": 0}

    def test_unreadable_fridge_settings_take_their_defaults(self):
        assert Inventory.fridge_settings_from({}) == {"expiry_warning_days": 90, "currency": ""}
        assert Inventory.fridge_settings_from({"expiryWarningDays": "soon", "currency": None}) == {
            "expiry_warning_days": 90,
            "currency": "",
        }
        assert Inventory.fridge_settings_from({"expiryWarningDays": -5, "currency": " kr "}) == {"expiry_warning_days": 0, "currency": "kr"}


class TestFridgeMoves:
    def test_a_restocked_roll_goes_back_on_the_line_of_its_film_and_format(self):
        record = FilmRecord(id="f", film_stock_id="film-x", film="Tri-X 400", format="120")
        inventory = Inventory(
            fridge=[
                FridgeItem(id="35", film_stock_id="film-x", film="Tri-X 400", format="35mm", quantity=2),
                FridgeItem(id="a", film_stock_id="film-x", film="Tri-X 400", format="120", quantity=1),
            ],
            films=[record],
        )

        assert logic.restock(inventory, record).id == "a"

        assert [(item.id, item.quantity) for item in inventory.fridge] == [("35", 2), ("a", 2)]
        assert inventory.films == []

    def test_a_roll_whose_line_is_gone_makes_a_new_line_with_its_cost_and_notes(self):
        record = FilmRecord(id="f", film_stock_id="film-x", film="Tri-X 400", format="120", price=9.0, exposures=16, notes="bulk")
        inventory = Inventory(films=[record])

        logic.restock(inventory, record)

        assert [(item.film_stock_id, item.film, item.format, item.quantity) for item in inventory.fridge] == [
            ("film-x", "Tri-X 400", "120", 1)
        ]
        assert [(item.price, item.exposures, item.notes) for item in inventory.fridge] == [(9.0, 16, "bulk")]

    def test_every_roll_that_is_not_developed_goes_back_in_stock_once(self):
        inventory = Inventory(
            fridge=[FridgeItem(id="a", film_stock_id="gold", film="Kodak Gold 200", format="35mm", quantity=1)],
            films=[
                FilmRecord(id="loaded", film_stock_id="gold", film="Kodak Gold 200", format="35mm", status="Loaded", camera="Leica M6"),
                FilmRecord(id="exposed", film_stock_id="gold", film="Kodak Gold 200", format="35mm", status="Exposed"),
                FilmRecord(id="hp5", film="Ilford HP5 Plus", format="120", status="Exposed", price=7.5),
                FilmRecord(id="done", film="Kodak Gold 200", format="35mm", status=FILM_DEVELOPED),
            ],
        )

        assert logic.restock_undeveloped(inventory) == 3
        assert logic.restock_undeveloped(inventory) == 0

        assert [(item.film, item.format, item.quantity, item.price) for item in inventory.fridge] == [
            ("Kodak Gold 200", "35mm", 3, None),
            ("Ilford HP5 Plus", "120", 1, 7.5),
        ]
        assert [record.id for record in inventory.films] == ["done"]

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
            fridge=[FridgeItem(id="gold", film_stock_id="kodak-gold", film="Gold 200", format="35mm", quantity=2, price=8.0, exposures=24)],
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
        assert inventory.films == [] and inventory.get_fridge_item("gold").quantity == 2

    def test_the_time_is_set_before_this_run_counts(self):
        inventory = self._inventory()
        logic.log_development(inventory, DevelopmentPlan(developer_id="dev", rolls=4), TODAY)
        assert inventory.chemistry[0].uses[-1].time_seconds == 215

    def test_a_roll_off_a_fridge_line_becomes_a_developed_record(self):
        inventory = self._inventory()
        plan = DevelopmentPlan(developer_id="dev", bath_ids=("blix",), rolls=1, fridge_item_id="gold", base_seconds=210, push_pull=1)

        assert logic.log_development(inventory, plan, TODAY)

        assert inventory.get_fridge_item("gold").quantity == 1
        [record] = inventory.films
        assert (record.status, record.film_stock_id, record.film, record.format) == (FILM_DEVELOPED, "kodak-gold", "Gold 200", "35mm")
        assert (record.developed_on, record.chemistry_id, record.developer) == ("2026-11-18", "dev", "C-41 Developer")
        assert (record.dilution, record.temperature_c, record.time_seconds, record.push_pull) == ("stock", 38.9, 231, 1)
        assert (record.price, record.exposures, logic.cost_per_frame(record)) == (8.0, 24, 8.0 / 24)
        assert [use.film_record_id for use in inventory.chemistry[0].uses] == ["", record.id]
        assert [(use.film, use.film_record_id) for use in inventory.chemistry[1].uses] == [("Gold 200", record.id)]

    def test_the_record_keeps_the_cost_its_line_had(self):
        inventory = self._inventory()
        logic.log_development(inventory, DevelopmentPlan(developer_id="dev", fridge_item_id="gold"), TODAY)

        inventory.fridge[0].price = 14.0
        inventory.fridge.clear()

        assert (inventory.films[0].price, inventory.films[0].exposures) == (8.0, 24)

    def test_the_plan_can_carry_a_recipe(self):
        inventory = self._inventory()
        plan = DevelopmentPlan(developer_id="dev", fridge_item_id="gold", process_id="p", dilution="1+1", temperature_c=20.0, push_pull=2)

        logic.log_development(inventory, plan, TODAY)

        record = inventory.films[0]
        assert (record.process_id, record.dilution, record.temperature_c, record.push_pull) == ("p", "1+1", 20.0, 2)

    def test_a_line_without_a_roll_logs_nothing(self):
        inventory = self._inventory()
        inventory.fridge[0].quantity = 0
        for line in ("gold", "missing"):
            assert not logic.log_development(inventory, DevelopmentPlan(developer_id="dev", bath_ids=("blix",), fridge_item_id=line), TODAY)
        assert inventory.films == [] and inventory.chemistry[1].uses == []
        assert inventory.fridge[0].quantity == 0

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
        assert not logic.log_development(inventory, DevelopmentPlan(developer_id="nope", bath_ids=("blix",), fridge_item_id="gold"), TODAY)
        assert inventory.chemistry[1].uses == [] and inventory.get_fridge_item("gold").quantity == 2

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

    def test_a_roll_fills_the_gear(self):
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

    def test_the_summary_names_film_format_camera_and_date(self):
        assert film_summary(FilmRecord(film="Gold 200", camera="Leica M6", loaded_on="2026-11-02")) == "Gold 200 · Leica M6 · 2026-11-02"
        developed = FilmRecord(film="Gold 200", format="120", loaded_on="2026-11-02", developed_on="2026-11-20")
        assert film_summary(developed) == "Gold 200 · 120 · 2026-11-20"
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
    def test_removing_a_run_puts_its_roll_back_in_stock(self):
        inventory = Inventory(fridge=[FridgeItem(id="a", film="Gold 200", quantity=1)], chemistry=[_developer(dilution="stock")])
        logic.log_development(inventory, DevelopmentPlan(developer_id="dev", fridge_item_id="a"), TODAY)
        batch = inventory.chemistry[0]
        assert (len(inventory.films), inventory.fridge[0].quantity) == (1, 0)

        assert logic.remove_use(batch, batch.uses[0].id, inventory)

        assert (inventory.films, inventory.fridge[0].quantity, batch.uses) == ([], 1, [])

    def test_removing_a_run_keeps_a_scanned_roll_without_its_process(self):
        inventory = Inventory(fridge=[FridgeItem(id="a", film="Gold 200", quantity=1)], chemistry=[_developer(dilution="stock")])
        logic.log_development(inventory, DevelopmentPlan(developer_id="dev", fridge_item_id="a", time_seconds=200), TODAY)
        inventory.films[0].roll_id = "roll-1"
        batch = inventory.chemistry[0]

        assert logic.remove_use(batch, batch.uses[0].id, inventory)

        record = inventory.films[0]
        assert (record.status, record.roll_id, record.film) == (FILM_DEVELOPED, "roll-1", "Gold 200")
        assert (record.developed_on, record.chemistry_id, record.developer, record.dilution, record.time_seconds) == ("", "", "", "", None)
        assert inventory.fridge[0].quantity == 0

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
