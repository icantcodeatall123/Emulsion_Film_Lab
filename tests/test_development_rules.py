"""The development rules against the worked numbers of the research file. A test names the research section it reads."""

import json
from datetime import date

import pytest

from negpy.kernel.system.config import APP_CONFIG
from negpy.services.development.chemistry import (
    AGITATION_AGO,
    AGITATION_HAND,
    AGITATION_ROTARY,
    Load,
    batch_from_kit,
    batch_from_product,
    check_mix,
    load_of,
    needed_volume,
    over_capacity,
    rate_text,
    scaled_capacity,
    scaled_reuse,
    standard_rolls,
    tank_fits,
)
from negpy.services.development.dilution import format_ml, mix_amounts, parse_dilution, round_ml, scale_kit, working_volume
from negpy.services.development.models import PROCESS_C41, PROCESS_E6, DevelopmentData, ReuseRule
from negpy.services.development.plan import (
    LINE_BASE,
    LINE_LOW_VOLUME,
    LINE_PUSH,
    LINE_REUSE,
    LINE_ROTARY,
    LINE_TEMPERATURE,
    BaseTime,
    PlanInput,
    base_from_batch,
    base_from_kit,
    base_from_row,
    chart_time,
    plan_time,
    table_time,
    use_group,
)
from negpy.services.development.run import Run, log_run, run_rolls
from negpy.services.development.steps import StepTimer, agitate_now, run_steps
from negpy.services.development.store import DevelopmentStore, bundled_path, parse_development
from negpy.services.inventory.logic import DevelopmentPlan, compensated_time, log_development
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

TODAY = date(2026, 11, 24)


@pytest.fixture(scope="module")
def data() -> DevelopmentData:
    with open(bundled_path(), encoding="utf-8") as f:
        return parse_development(json.load(f))


def _used(batch: ChemistryBatch, rolls: float) -> ChemistryBatch:
    batch.uses = [ChemistryUse(rolls=rolls)] if rolls else []
    return batch


def _row(data: DevelopmentData, film: str, product_id: str, dilution: str, ei: int):
    return next(row for row in data.times_for(film, product_id, dilution) if row.ei == ei)


def _keys(plan) -> list[str]:
    return [line.key for line in plan.lines]


class TestData:
    def test_the_bundled_file_loads_and_every_record_has_a_source(self, data):
        groups = (data.tanks, data.agitation, data.products, data.kits, data.temperature_tables, data.times)
        assert all(groups)
        for record in (record for group in groups for record in group):
            assert record.source.startswith("https://"), record
            assert record.source_name, record
            assert record.is_bundled

    def test_ago_roll_minimums_belong_to_the_tank(self, data):
        """Research 1.3: 250, 350, 450, 650 and 950 mL, one figure per tank."""
        minimums = {tank.id: tank.ago_roll_ml for tank in data.tanks if tank.maker == "Paterson"}
        assert minimums == {
            "paterson-35mm": 250,
            "paterson-universal": 350,
            "paterson-multi-3": 450,
            "paterson-multi-5": 650,
            "paterson-multi-8": 950,
        }
        tank = data.tank("paterson-universal")
        assert needed_volume(tank, AGITATION_AGO, Load(films_35mm=1)).ml == 350
        assert needed_volume(tank, AGITATION_AGO, Load(films_35mm=2)).ml == 350

    def test_upright_volumes_use_only_the_verified_figure(self, data):
        """Research 1.3 and 9.1: 290 mL for each 35mm reel. The 120 figure is unverified, so it is not bundled."""
        tank = data.tank("paterson-multi-8")
        assert needed_volume(tank, AGITATION_HAND, Load(films_35mm=2)).ml == 580
        assert needed_volume(tank, AGITATION_HAND, Load(films_35mm=8)).ml == 2320
        assert tank.upright_ml_per_120 is None
        assert needed_volume(tank, AGITATION_HAND, Load(films_120=1)).ml is None
        assert needed_volume(tank, AGITATION_HAND, Load(films_35mm=1, films_other=1)).ml is None
        assert needed_volume(tank, AGITATION_ROTARY, Load(films_35mm=1)).ml is None
        assert needed_volume(None, AGITATION_HAND, Load(films_35mm=1)).ml is None

    def test_jobo_tanks_state_one_minimum_for_each_method(self, data):
        """Research 9.2: 1520 needs 485 mL for inversion and 240 mL for rotation."""
        tank = data.tank("jobo-1520")
        assert needed_volume(tank, AGITATION_HAND, Load(films_120=2)).ml == 485
        assert needed_volume(tank, AGITATION_ROTARY, Load(films_35mm=1)).ml == 240
        assert needed_volume(tank, AGITATION_AGO, Load(films_35mm=1)).ml is None

    def test_a_load_over_the_tank_is_flagged(self, data):
        assert tank_fits(data.tank("paterson-universal"), Load(films_35mm=2)) is None
        assert tank_fits(data.tank("paterson-universal"), Load(films_35mm=3)) == "This tank holds 2 rolls of 35mm film at most."
        assert tank_fits(data.tank("paterson-multi-8"), Load(films_120=6)) == "This tank holds 5 rolls of 120 film at most."
        assert load_of(["35mm", "120", "4×5", "35mm"]) == Load(films_35mm=2, films_120=1, films_other=1)

    def test_times_come_from_the_makers_tables(self, data):
        """Research 10.1 and 10.3."""
        assert _row(data, "Ilford HP5 Plus", "ilford-id11", "1+1", 400).seconds == 13 * 60
        assert _row(data, "Ilford Delta 3200", "ilford-ddx", "1+4", 6400).seconds == 12 * 60 + 30
        assert _row(data, "Kodak Tri-X 400", "kodak-d76", "stock", 400).seconds == 6 * 60 + 45
        assert _row(data, "Kodak Tri-X 400", "kodak-d76", "stock", 800).seconds == 6 * 60 + 45
        assert _row(data, "Kodak T-MAX 400", "kodak-hc110", "1:31", 1600).seconds == 7 * 60 + 30
        assert {row.agitation for row in data.times_for("Kodak Tri-X 400") if row.film != "*"} == {"kodak"}

    def test_a_row_knows_its_push_only_in_whole_stops(self, data):
        pushes = {row.ei: row.push for row in data.times_for("Ilford FP4 Plus", "ilford-id11", "stock")}
        assert pushes == {125: 0, 200: None, 50: None}
        assert _row(data, "Ilford HP5 Plus", "ilford-ddx", "1+4", 3200).push == 3
        assert _row(data, "Ilford Delta 3200", "ilford-ddx", "1+4", 1600).push == -1

    def test_unverified_values_are_left_out(self, data):
        """Research 10.1: the Rodinal cells Ilford took from the Massive Dev Chart. Research 5.1: Kodak's E-6 push times."""
        assert not [row for row in data.times_for("Ilford HP5 Plus", "adox-rodinal", "1+50") if row.ei == 800]
        assert data.kit("kodak-e6").push is None
        assert data.kit("bellini-c41").push is None

    def test_a_printed_range_gives_no_single_time(self, data):
        """Research 10.4: Foma prints 7 to 8 minutes."""
        row = _row(data, "Foma Fomapan 100 Classic", "ilford-id11", "stock", 100)
        assert (row.seconds, row.max_seconds) == (360, 420)
        assert base_from_row(row).seconds is None
        assert plan_time(PlanInput(base=base_from_row(row))).seconds is None

    def test_conflicting_capacities_stay_empty_and_show_both(self, data):
        """Research, open question 9: XTOL 15 against 5 per liter, T-MAX 48 against 8 per gallon."""
        for product_id, values in (("kodak-xtol", ("15", "5")), ("kodak-tmax", ("48", "8"))):
            dilution = data.product(product_id).dilutions[0]
            assert dilution.capacity_rolls is None
            assert all(value in dilution.capacity_note for value in values)

    def test_a_user_file_adds_entries_and_a_bundled_id_stays_bundled(self, data):
        bundled = {"tanks": [{"id": "a", "name": "Bundled", "agoRollMl": 250, "source": "https://x"}]}
        user = {
            "tanks": [
                {"id": "a", "name": "Mine", "agoRollMl": 1},
                {"id": "b", "name": "Steel Tank", "uprightMlPer120": 500},
                {"name": "no id"},
            ],
            "times": [{"film": "My Film", "developer": "My Soup", "dilution": "1+9", "ei": 100, "seconds": 600}],
            "products": "not a list",
        }

        merged = parse_development(bundled, user)

        assert [(tank.id, tank.name, tank.is_bundled) for tank in merged.tanks] == [("a", "Bundled", True), ("b", "Steel Tank", False)]
        assert needed_volume(merged.tank("b"), AGITATION_HAND, Load(films_120=2)).ml == 1000
        assert merged.times[0].film == "My Film" and not merged.times[0].is_bundled
        assert merged.products == ()

    def test_the_store_reads_the_users_file_beside_the_gear_library(self, monkeypatch, tmp_path):
        monkeypatch.setattr(APP_CONFIG, "gear_dir", str(tmp_path))
        monkeypatch.setattr(DevelopmentStore, "_cache", None)
        (tmp_path / "development.json").write_text(json.dumps({"tanks": [{"id": "mine", "name": "My Tank", "uprightMl": 600}]}), "utf-8")

        loaded = DevelopmentStore.load()

        assert loaded.tank("mine").upright_ml == 600
        assert loaded.tank("paterson-universal").is_bundled
        assert DevelopmentStore.load() is loaded
        monkeypatch.setattr(DevelopmentStore, "_cache", None)

    def test_a_step_list_follows_the_developer_or_its_agitation(self, data):
        assert data.step_list("B&W", data.product("cinestill-df96")).id == "cinestill-df96"
        assert data.step_list("B&W", data.product("kodak-d76"), "kodak").id == "kodak-bw"
        assert data.step_list("B&W", data.product("kodak-xtol"), "foma").id == "foma-bw"
        assert data.step_list("B&W", data.product("kodak-hc110")).id == "kodak-bw"
        assert data.step_list("B&W").id == "ilford-bw"


class TestDilution:
    def test_kodaks_colon_is_ilfords_plus(self):
        """Research 6.1: Kodak 1:31 is 1 part to 31 parts of water."""
        assert parse_dilution("1+31") == parse_dilution("1:31") == parse_dilution(" 1 + 31 ") == (1.0, 31.0)
        assert parse_dilution("1:1") == (1.0, 1.0)
        assert parse_dilution("1+1+100") == (1.0, 1.0, 100.0)
        assert parse_dilution("stock") == parse_dilution("Full Strength") == parse_dilution("1+0") == (1.0,)
        assert parse_dilution("1,5+10") == (1.5, 10.0)

    @pytest.mark.parametrize("text", ["", "B", "1+", "+3", "0+3", "abc", "1+x", "1-3", "1+0+5"])
    def test_an_unreadable_dilution_is_none(self, text):
        assert parse_dilution(text) is None

    def test_hc110_dilution_b_matches_kodaks_printed_rows(self):
        """Research 6.1: 300 mL = 9 + 291, 500 mL = 16 + 484, 1 L = 31 + 969."""
        parts = parse_dilution("1:31")
        assert mix_amounts(parts, 300) == (9.0, 291.0)
        assert mix_amounts(parts, 500) == (16.0, 484.0)
        assert mix_amounts(parts, 1000) == (31.0, 969.0)

    def test_amounts_round_to_what_a_cylinder_reads_and_add_up(self):
        """Research 6.1 and 7: Kentmere 1+9 is 10 + 90, Ilfotol is 5 mL per liter."""
        assert mix_amounts(parse_dilution("1+9"), 100) == (10.0, 90.0)
        assert mix_amounts(parse_dilution("1+200"), 1000) == (5.0, 995.0)
        assert mix_amounts(parse_dilution("1+50"), 250) == (4.9, 245.1)
        assert mix_amounts(parse_dilution("1+1+100"), 510) == (5.0, 5.0, 500.0)
        assert mix_amounts(parse_dilution("stock"), 350) == (350.0,)
        assert (round_ml(4.94), round_ml(4.95), round_ml(9.5), round_ml(9.49)) == (4.9, 5.0, 10.0, 9.0)
        assert (format_ml(9.0), format_ml(4.9), format_ml(6.25)) == ("9 mL", "4.9 mL", "6.25 mL")

    def test_the_inverse_says_how_much_a_given_amount_makes(self):
        assert working_volume(parse_dilution("1:31"), 31.25) == 1000
        assert working_volume(parse_dilution("1+1"), 150) == 300
        assert working_volume(parse_dilution("stock"), 400) == 400

    def test_a_kit_scales_to_a_smaller_mix(self):
        assert scale_kit((100, 100, 50), 1000, 300) == ((30.0, 30.0, 15.0), 225.0)
        assert scale_kit((200,), 1000, 250) == ((50.0,), 200.0)
        assert scale_kit((600, 600), 1000, 300) is None
        assert scale_kit((100,), 0, 300) is None

    def test_a_product_finds_its_dilution_by_ratio_or_letter(self, data):
        hc110 = data.product("kodak-hc110")
        assert hc110.dilution("B").ratio == hc110.dilution("1+31").ratio == hc110.dilution("1:31").ratio == "1:31"
        assert hc110.dilution("1+31").label == "B (1:31)"
        assert hc110.dilution("1+7") is None


class TestMinimumPerRoll:
    def test_xtol_one_to_one_does_not_fit_an_ago_fill(self, data):
        """Research, open question 11: 8 rolls need 800 mL of stock, so 1:1 needs 1600 mL, more than the 950 mL fill."""
        check = check_mix(data.product("kodak-xtol"), "1:1", 950, 8)
        assert not check.enough
        assert (check.minimum_ml, check.needed_volume_ml, round(check.per_roll_ml, 1)) == (100, 1600, 59.4)
        assert "at least 100 mL of stock per roll" in check.warnings[0] and "1600 mL" in check.warnings[0]
        assert check_mix(data.product("kodak-xtol"), "stock", 950, 8).enough
        assert check_mix(data.product("kodak-xtol"), "1:1", 800, 4).warnings == ()

    def test_d76_one_to_one_follows_kodaks_two_levels(self, data):
        """Research 6.2: one roll in 473 mL of 1:1, or in 237 mL with 10% more time."""
        d76 = data.product("kodak-d76")
        assert check_mix(d76, "1:1", 473, 1).extra_time_percent == 0 and check_mix(d76, "1:1", 473, 1).enough
        assert check_mix(d76, "1:1", 946, 2).warnings == ()
        half = check_mix(d76, "1:1", 237, 1)
        assert (half.extra_time_percent, half.enough, half.warnings) == (10, True, ())
        assert "10% more time" in half.notes[0]
        assert check_mix(d76, "1:1", 473, 2).extra_time_percent == 10
        assert not check_mix(d76, "1:1", 350, 2).enough
        assert check_mix(d76, "stock", 250, 2).minimum_ml is None

    def test_hc110s_minimum_is_labeled_as_derived(self, data):
        """Research, open question 10: 350 mL of B for two films is 5.5 mL per film, 950 mL for eight is 3.7 mL."""
        hc110 = data.product("kodak-hc110")
        assert hc110.min_per_roll.derived
        two = check_mix(hc110, "1:31", 350, 2)
        assert round(two.per_roll_ml, 1) == 5.5 and not two.enough
        assert "capacity figures work out to 6.25 mL" in two.warnings[0]
        assert round(check_mix(hc110, "1:31", 950, 8).per_roll_ml, 1) == 3.7
        assert check_mix(hc110, "1:31", 400, 2).enough

    def test_rodinal_needs_five_milliliters_for_each_film(self, data):
        """Research 6.2: at least 5 mL of concentrate on each film."""
        check = check_mix(data.product("adox-rodinal"), "1+50", 250, 1)
        assert not check.enough and check.needed_volume_ml == 255
        assert check_mix(data.product("adox-rodinal"), "1+25", 250, 1).enough

    def test_kentmere_warns_of_a_measure_under_ten_milliliters(self, data):
        """Research 6.2: a note on measuring accuracy, for the whole mix."""
        assert "less than 10 mL" in check_mix(data.product("kentmere-developer"), "1+9", 80, 1).warnings[0]
        assert check_mix(data.product("kentmere-developer"), "1+9", 250, 2).warnings == ()

    def test_a_mix_without_a_rule_only_reports_its_amounts(self, data):
        check = check_mix(None, "1+9", 300, 2)
        assert (check.chemical_ml, check.per_roll_ml, check.minimum_ml, check.enough) == (30, 15, None, True)
        assert check_mix(None, "soup", 300, 2) is None
        assert check_mix(data.product("ilford-id11"), "1+1", 300, 2).warnings == ()


class TestReuseAtTheMixedVolume:
    def test_cinestills_percent_per_roll_grows_in_a_smaller_mix(self, data):
        """Research 4.2: 2% per roll in 1000 mL, 4% in 500 mL, 1% in 2 liters."""
        rule = data.kit("cinestill-cs41").reuse
        assert (scaled_reuse(rule, 1000).amount, scaled_reuse(rule, 500).amount, scaled_reuse(rule, 2000).amount) == (2, 4, 1)
        assert scaled_reuse(rule, 500).every_rolls == 1

    def test_cinestills_worked_example_adds_the_percent(self, data):
        """Research 4.2: after 4 rolls, 3.5 minutes times 1.08."""
        batch = _used(batch_from_kit(data.kit("cinestill-cs41"), 1000, TODAY), 4)
        assert (batch.comp_mode, batch.comp_amount, batch.comp_every) == (COMP_PERCENT, 2, 1)
        assert compensated_time(210, batch) == round(210 * 1.08)
        half = _used(batch_from_kit(data.kit("cinestill-cs41"), 500, TODAY), 2)
        assert compensated_time(210, half) == round(210 * 1.08)

    def test_tetenals_fifteen_seconds_per_four_films_follows_the_volume(self, data):
        """Research 4.2: 3:15, 3:30, 3:45, 4:00 for films 1-4, 5-8, 9-12, 13-16 per liter. In 500 mL the groups are 2 films."""
        liter = batch_from_kit(data.kit("tetenal-colortec-c41"), 1000, TODAY)
        assert (liter.comp_mode, liter.comp_amount, liter.comp_every, liter.capacity_rolls) == (COMP_SECONDS, 15, 4, 16)
        assert (liter.base_time_seconds, liter.temperature_c, liter.product_id) == (195, 38, "tetenal-colortec-c41")
        assert [compensated_time(195, _used(liter, used)) for used in (0, 3, 4, 8, 12)] == [195, 195, 210, 225, 240]
        half = batch_from_kit(data.kit("adox-ctec-c41"), 500, TODAY)
        assert (half.comp_every, half.capacity_rolls) == (2, 8)
        assert [compensated_time(195, _used(half, used)) for used in (0, 2, 4, 6)] == [195, 210, 225, 240]

    def test_ilfords_ten_percent_per_film_adds(self, data):
        """Research 6.2: film 2 takes N + 10%, film 10 takes N + 90%. In 5 liters the step comes after every 5 films."""
        id11 = data.product("ilford-id11")
        batch = batch_from_product(id11, id11.dilution("stock"), 1000, TODAY)
        assert (batch.capacity_rolls, batch.one_shot, batch.comp_compound, batch.shelf_life_days) == (10, False, False, 180)
        assert [compensated_time(600, _used(batch, used)) for used in (0, 1, 9)] == [600, 660, 1140]
        assert scaled_reuse(id11.dilution("stock").reuse, 5000).every_rolls == 5
        assert batch_from_product(id11, id11.dilution("stock"), 500, TODAY).capacity_rolls == 5

    def test_xtols_second_step_compounds(self, data):
        """Research 6.2: rolls 6 to 10 take 15% more, rolls 11 to 15 take 15% more again (x1.3225)."""
        xtol = data.product("kodak-xtol")
        batch = batch_from_product(xtol, xtol.dilution("stock"), 1000, TODAY)
        assert (batch.comp_mode, batch.comp_amount, batch.comp_every, batch.comp_compound) == (COMP_PERCENT, 15, 5, True)
        assert batch.capacity_rolls is None
        assert [compensated_time(480, _used(batch, used)) for used in (4, 5, 10)] == [480, 552, round(480 * 1.3225)]

    def test_kodaks_per_gallon_rules_scale_to_a_liter(self, data):
        """Research 6.2: D-76 16 rolls and +15% per 4 rolls per gallon, T-MAX +1 minute per 16 rolls per gallon."""
        d76 = data.product("kodak-d76")
        batch = batch_from_product(d76, d76.dilution("stock"), 1000, TODAY)
        assert (batch.capacity_rolls, batch.comp_every) == (4.2, 1.06)
        tmax = data.product("kodak-tmax")
        liter = batch_from_product(tmax, tmax.dilution("1:4"), 1000, TODAY)
        assert (liter.comp_mode, liter.comp_amount, liter.comp_every) == (COMP_SECONDS, 60, 4.23)
        gallon = batch_from_product(tmax, tmax.dilution("1:4"), 3785, TODAY)
        assert [compensated_time(360, _used(gallon, used)) for used in (15, 16, 32)] == [360, 420, 480]

    def test_a_one_shot_dilution_has_no_capacity_and_no_rule(self, data):
        rodinal = data.product("adox-rodinal")
        batch = batch_from_product(rodinal, rodinal.dilution("1+50"), 300, TODAY)
        assert (batch.one_shot, batch.capacity_rolls, batch.comp_mode, batch.dilution, batch.name) == (
            True,
            None,
            "none",
            "1+50",
            "Adox Rodinal 1+50",
        )

    def test_hc110_has_a_capacity_and_no_added_time(self, data):
        """Research 6.2: dilution B develops 5 rolls per liter, then it is discarded."""
        hc110 = data.product("kodak-hc110")
        batch = batch_from_product(hc110, hc110.dilution("B"), 500, TODAY)
        assert (batch.capacity_rolls, batch.comp_mode, batch.name) == (2.5, "none", "Kodak HC-110 B (1:31)")
        assert over_capacity(_used(batch, 2), 1) == "This run takes 1 roll and the batch has 0.5 rolls left."
        assert over_capacity(_used(batch, 1), 1) is None

    def test_scaling_needs_a_rule_and_a_volume(self):
        assert scaled_reuse(None, 500) is None
        assert scaled_reuse(ReuseRule(mode=COMP_PERCENT, amount=10), 0) is None
        assert scaled_capacity(None, 1000, 500) is None
        assert scaled_capacity(16, 1000, 250) == 4

    def test_a_short_roll_counts_as_its_share(self):
        assert standard_rolls(FilmRecord(format="35mm", exposures=24)) == pytest.approx(2 / 3)
        assert standard_rolls(FridgeItem(format="35mm", exposures=24)) == pytest.approx(2 / 3)
        assert standard_rolls(FilmRecord(format="35mm")) == 1
        assert standard_rolls(FilmRecord(format="120", exposures=12)) == 1

    def test_the_rate_reads_per_roll_or_per_group(self):
        assert rate_text(ReuseRule(mode=COMP_PERCENT, amount=10)) == "10% per roll"
        assert rate_text(ReuseRule(mode=COMP_SECONDS, amount=15, every_rolls=4)) == "15 s per 4 rolls"
        assert rate_text(ReuseRule(mode=COMP_PERCENT, amount=15, every_rolls=5, compound=True)) == "15% per 5 rolls, compounded"
        assert rate_text(ReuseRule(mode=COMP_PERCENT, amount=10, every_rolls=0.5)) == "10% per 0.5 rolls"
        assert rate_text(None) == ""


class TestIlfordTemperatureChart:
    """Research 3.1."""

    @pytest.mark.parametrize(
        "base, celsius, expected",
        [
            ("8:00", 24, "5:30"),  # Ilford's own worked example
            ("10:00", 18, "12:30"),
            ("15:00", 27, "8:00"),
            ("20:00", 19, "22:15"),
            ("12:00", 20, "12:00"),
            ("8:00", 23, "6:00"),  # between the 22 and 24 °C columns
            ("7:00", 24, "4:45"),  # between the 6:00 and 8:00 rows
        ],
    )
    def test_a_time_inside_the_chart(self, data, base, celsius, expected):
        m, s = base.split(":")
        seconds = table_time(data.temperature_table(), int(m) * 60 + int(s), celsius)
        assert f"{seconds // 60}:{seconds % 60:02d}" == expected

    @pytest.mark.parametrize("base, celsius", [(240, 22), (1260, 22), (480, 17), (480, 28), (300, 25), (360, 27), (330, 26)])
    def test_no_time_outside_the_chart_or_on_a_blank_cell(self, data, base, celsius):
        assert table_time(data.temperature_table(), base, celsius) is None

    def test_by_hand_the_chart_is_one_line_of_the_plan(self, data):
        row = _row(data, "Ilford HP5 Plus", "ilford-id11", "1+1", 400)
        plan = plan_time(PlanInput(base=base_from_row(row), temperature_c=24, table=data.temperature_table()))
        assert _keys(plan) == [LINE_BASE, LINE_TEMPERATURE]
        assert [line.seconds for line in plan.lines] == [780, 540]
        assert plan.lines[1].change == "−4:00"
        assert (plan.seconds, plan.ago, plan.warnings, plan.optional) == (540, False, (), (LINE_TEMPERATURE,))

    def test_at_the_base_temperature_there_is_no_line(self, data):
        row = _row(data, "Ilford HP5 Plus", "ilford-id11", "1+1", 400)
        plan = plan_time(PlanInput(base=base_from_row(row), temperature_c=20, table=data.temperature_table()))
        assert (_keys(plan), plan.seconds, plan.optional) == ([LINE_BASE], 780, ())

    def test_outside_the_chart_no_time_is_suggested(self, data):
        base = BaseTime(seconds=480, temperature_c=20)
        plan = plan_time(PlanInput(base=base, temperature_c=29, table=data.temperature_table()))
        assert plan.seconds is None
        assert "No time is suggested for 8:00 at 29 °C" in plan.warnings[0]
        off = plan_time(PlanInput(base=base, temperature_c=29, table=data.temperature_table(), compensate_temperature=False))
        assert (off.seconds, off.warnings, off.optional) == (480, (), (LINE_TEMPERATURE,))

    def test_the_chart_starts_from_a_20_degree_time(self, data):
        plan = plan_time(PlanInput(base=BaseTime(seconds=480, temperature_c=24), temperature_c=22, table=data.temperature_table()))
        assert plan.seconds is None and "enter the 20 °C time" in plan.warnings[0]
        same = plan_time(PlanInput(base=BaseTime(seconds=480, temperature_c=24), temperature_c=24, table=data.temperature_table()))
        assert (same.seconds, same.warnings) == (480, ())

    def test_a_kodak_row_uses_kodaks_own_column(self, data):
        """Research 3.2: Tri-X in D-76 is 6 3/4 at 20 °C and 4 3/4 at 24 °C."""
        row = _row(data, "Kodak Tri-X 400", "kodak-d76", "stock", 400)
        plan = plan_time(PlanInput(base=base_from_row(row), temperature_c=24, table=data.temperature_table()))
        assert plan.seconds == 4 * 60 + 45
        assert "maker's own times" in plan.lines[1].text and plan.lines[1].change == "×0.70"
        between = plan_time(PlanInput(base=base_from_row(row), temperature_c=23, table=data.temperature_table()))
        assert between.seconds == 308  # halfway between 5:30 and 4:45
        beyond = plan_time(PlanInput(base=base_from_row(row), temperature_c=25, table=data.temperature_table()))
        assert "Ilford's chart" in beyond.lines[1].text

    def test_a_time_under_five_minutes_carries_the_makers_warning(self, data):
        """Research 2.1 and 10.3: Tri-X in HC-110 B is 3 3/4 minutes."""
        row = _row(data, "Kodak Tri-X 400", "kodak-hc110", "1:31", 400)
        assert "under 5 minutes" in plan_time(PlanInput(base=base_from_row(row))).warnings[0]
        long_row = _row(data, "Ilford HP5 Plus", "ilford-id11", "1+1", 400)
        assert plan_time(PlanInput(base=base_from_row(long_row))).warnings == ()


class TestAgo:
    """Research 1.5 and 1.6. The AGO applies its own rotation and temperature compensation, so the plan gives
    only the base time and the time the batch adds for the rolls it has developed."""

    def _base(self, data):
        return base_from_row(_row(data, "Ilford HP5 Plus", "ilford-id11", "1+1", 400), temperature=False)

    def test_the_time_to_enter_is_the_data_sheet_time(self, data):
        plan = plan_time(PlanInput(base=self._base(data), agitation=AGITATION_AGO, temperature_c=20, table=data.temperature_table()))
        assert plan.ago and _keys(plan) == [LINE_BASE]
        assert (plan.seconds, plan.warnings, plan.optional) == (780, (), ())
        assert plan.lines[0].text == "Data-sheet time: Ilford HP5 Plus · Ilford ID-11 1+1 · EI 400"

    @pytest.mark.parametrize("celsius", [18, 20, 22, 26])
    def test_no_temperature_reduction_or_small_volume_reaches_the_plan(self, data, celsius):
        plan = plan_time(
            PlanInput(
                base=self._base(data),
                agitation=AGITATION_AGO,
                temperature_c=celsius,
                table=data.temperature_table(),
                rotary_percent=15,
                low_volume_percent=10,
            )
        )
        assert (_keys(plan), plan.seconds, plan.optional, plan.warnings) == ([LINE_BASE], 780, (), ())
        assert [name for name, _url in plan.sources] == ["Ilford film processing chart, 2015"]
        assert not any("°C" in line.text for line in plan.lines)

    def test_reuse_adds_the_percent_per_roll_for_the_rolls_the_batch_developed(self, data):
        id11 = data.product("ilford-id11")
        batch = _used(batch_from_product(id11, id11.dilution("stock"), 1000, TODAY), 3)
        base = BaseTime(seconds=600, temperature_c=20, label="Typed")
        plan = plan_time(PlanInput(base=base, agitation=AGITATION_AGO, temperature_c=24, batch=batch, product=id11))
        assert _keys(plan) == [LINE_BASE, LINE_REUSE]
        assert plan.lines[1].text == "Reuse: 3 rolls through this batch at 10% per roll"
        assert (plan.lines[1].change, plan.seconds) == ("+30%", 780)
        assert plan.optional == (LINE_REUSE,)
        off = plan_time(PlanInput(base=base, agitation=AGITATION_AGO, batch=batch, add_reuse_time=False))
        assert (_keys(off), off.seconds) == ([LINE_BASE], 600)

    def test_a_rule_in_seconds_or_compounded_reads_as_the_batch_holds_it(self, data):
        tetenal = data.kit("tetenal-colortec-c41")
        batch = _used(batch_from_kit(tetenal, 1000, TODAY, True), 8)
        plan = plan_time(
            PlanInput(
                process=PROCESS_C41,
                base=base_from_kit(tetenal, True, temperature=False),
                agitation=AGITATION_AGO,
                temperature_c=30,
                kit=tetenal,
                batch=batch,
            )
        )
        assert [line.text for line in plan.lines] == [
            "Data-sheet time: Tetenal Colortec C-41 Rapid",
            "Reuse: 8 rolls through this batch at 15 s per 4 rolls",
        ]
        assert (plan.lines[1].change, plan.seconds) == ("+0:30", 225)
        xtol = data.product("kodak-xtol")
        compound = _used(batch_from_product(xtol, xtol.dilution("stock"), 1000, TODAY), 10)
        plan = plan_time(PlanInput(base=BaseTime(seconds=480), agitation=AGITATION_AGO, batch=compound, product=xtol))
        assert plan.lines[1].text == "Reuse: 10 rolls through this batch at 15% per 5 rolls, compounded"
        assert (plan.lines[1].change, plan.seconds) == ("+32.25%", round(480 * 1.3225))

    def test_df96_takes_its_own_time(self, data):
        """Research 1.6: the AGO reduces every DEV step of a B&W program except CineStill Df96."""
        df96 = data.product("cinestill-df96")
        row = next(row for row in data.times_for("Ilford HP5 Plus", "cinestill-df96") if row.temperature_c == 24)
        plan = plan_time(
            PlanInput(
                base=base_from_row(row, temperature=False),
                agitation=AGITATION_AGO,
                temperature_c=27,
                product=df96,
                table=data.temperature_table(),
            )
        )
        assert (_keys(plan), plan.seconds, plan.warnings) == ([LINE_BASE], 240, ())
        by_hand = plan_time(PlanInput(base=base_from_row(row), temperature_c=27, product=df96, table=data.temperature_table()))
        assert by_hand.seconds is None and "its own time for each temperature" in by_hand.warnings[0]

    def test_color_takes_the_kits_time_and_its_push_rule_as_the_base(self, data):
        """Research 1.6: the AGO takes nothing off a color developer time."""
        kit = data.kit("tetenal-colortec-c41")
        base = base_from_kit(kit, True, temperature=False)
        plan = plan_time(PlanInput(process=PROCESS_C41, base=base, agitation=AGITATION_AGO, temperature_c=36, kit=kit))
        assert (_keys(plan), plan.seconds, plan.warnings) == ([LINE_BASE], 195, ())
        pushed = plan_time(PlanInput(process=PROCESS_C41, base=base, agitation=AGITATION_AGO, push=1, kit=kit))
        assert (_keys(pushed), pushed.seconds) == ([LINE_BASE], 225)
        assert pushed.lines[0].text == "Data-sheet time: Tetenal Colortec C-41 Rapid, Push +1"

    def test_a_push_the_maker_makes_with_temperature_gives_no_ago_time(self, data):
        """Research 5.2: Tetenal keeps the time for Pull 2 and sets the developer to 31 °C."""
        kit = data.kit("tetenal-colortec-e6")
        plan = plan_time(
            PlanInput(process=PROCESS_E6, base=base_from_kit(kit, True, temperature=False), agitation=AGITATION_AGO, push=-2, kit=kit)
        )
        assert plan.seconds is None and "prints no time for Pull -2" in plan.warnings[0]
        assert not any("°C" in text for text in (*plan.warnings, *(line.text for line in plan.lines)))

    def test_a_push_in_reused_developer_keeps_the_makers_advice(self, data):
        kit = data.kit("cinestill-cs41")
        batch = _used(batch_from_kit(kit, 1000, TODAY), 2)
        plan = plan_time(
            PlanInput(
                process=PROCESS_C41, base=base_from_kit(kit, True, temperature=False), agitation=AGITATION_AGO, push=1, kit=kit, batch=batch
            )
        )
        assert _keys(plan) == [LINE_BASE, LINE_REUSE]
        assert "against push processing in reused developer" in plan.warnings[0]

    def test_stop_and_fix_keep_their_times_on_a_rotary_processor(self, data):
        """Research 1.6: stop, fix and wash are not reduced."""
        kit = data.kit("ilford-bw")
        by_hand = run_steps(kit, rotary=False, developer_seconds=780)
        rotary = run_steps(kit, rotary=True, developer_seconds=663)
        assert [(step.name, step.seconds) for step in by_hand[1:]] == [(step.name, step.seconds) for step in rotary[1:]]
        assert [(step.name, step.seconds) for step in by_hand] == [
            ("Developer", 780),
            ("Stop Bath", 10),
            ("Fixer", 300),
            ("Wash", 600),
            ("Final Rinse", None),
        ]
        assert by_hand[2].min_seconds == 120


class TestOtherRotary:
    def test_the_default_is_no_reduction(self, data):
        """Research 2.4: Ilford says up to 15%, Kodak's current sheets print equal times, so the user sets the percent."""
        base = base_from_row(_row(data, "Ilford HP5 Plus", "ilford-id11", "1+1", 400))
        assert plan_time(PlanInput(base=base, agitation=AGITATION_ROTARY)).seconds == 780
        own = plan_time(PlanInput(base=base, agitation=AGITATION_ROTARY, rotary_percent=15))
        assert (_keys(own), own.seconds, own.lines[1].change, own.ago) == ([LINE_BASE, LINE_ROTARY], 663, "−15%", False)


class TestPush:
    def test_black_and_white_gets_no_factor(self, data):
        """Research 8: no primary source gives a percentage per stop."""
        normal = base_from_row(_row(data, "Ilford HP5 Plus", "ilford-ddx", "1+4", 400))
        plan = plan_time(PlanInput(base=normal, push=1))
        assert (plan.seconds, _keys(plan)) == (540, [LINE_BASE])
        assert "No general push factor exists" in plan.warnings[0]
        pushed = base_from_row(_row(data, "Ilford HP5 Plus", "ilford-ddx", "1+4", 800))
        assert plan_time(PlanInput(base=pushed, push=1)).warnings == ()
        assert plan_time(PlanInput(base=pushed, push=1)).seconds == 600

    @pytest.mark.parametrize(
        "kit_id, push, expected",
        [
            ("kodak-flexicolor-c41", 1, 225),  # 3:45
            ("kodak-flexicolor-c41", 2, 255),  # 4:15
            ("kodak-flexicolor-c41", 3, None),
            ("cinestill-cs41", 1, 273),  # 3:30 x 1.30
            ("cinestill-cs41", 2, 368),  # x 1.75
            ("cinestill-cs41", 3, 525),  # x 2.50
            ("cinestill-cs41", -1, 165),  # 2.75 minutes on the chart
            ("tetenal-colortec-c41", 1, 225),
            ("tetenal-colortec-c41", 2, 255),
            ("adox-ctec-c41", 1, 225),
            ("unicolor-c41", 1, 263),  # 3:30 x 1.25
            ("unicolor-c41", 2, 315),
            ("bellini-c41", 1, None),
            ("calbe-c41", 1, None),
        ],
    )
    def test_c41_push_follows_each_maker(self, data, kit_id, push, expected):
        """Research 4.3."""
        kit = data.kit(kit_id)
        plan = plan_time(PlanInput(process=PROCESS_C41, base=base_from_kit(kit, False), push=push, kit=kit))
        assert plan.seconds == expected
        if expected is None:
            assert "prints no time for" in plan.warnings[0]
        else:
            assert _keys(plan) == [LINE_BASE, LINE_PUSH]

    @pytest.mark.parametrize("kit_id", ["tetenal-colortec-e6", "adox-ctec-e6"])
    def test_e6_push_and_pull_change_the_first_developer(self, data, kit_id):
        """Research 5.2: Push 1 plus 2:00, Push 2 plus 5:30, Pull 1 minus 2:00, Pull 2 the same time at 31 °C."""
        kit = data.kit(kit_id)
        times = [
            plan_time(PlanInput(process=PROCESS_E6, base=base_from_kit(kit, False), push=push, kit=kit)).seconds for push in (0, 1, 2, -1)
        ]
        assert times == [375, 495, 705, 255]
        pull_two = plan_time(PlanInput(process=PROCESS_E6, base=base_from_kit(kit, False), push=-2, kit=kit))
        assert pull_two.seconds == 375 and "31 °C" in pull_two.lines[1].text and pull_two.lines[1].change == ""

    def test_kodak_e6_and_bellini_print_no_push_time(self, data):
        for kit_id in ("kodak-e6", "bellini-e6"):
            kit = data.kit(kit_id)
            assert plan_time(PlanInput(process=PROCESS_E6, base=base_from_kit(kit, False), push=1, kit=kit)).seconds is None

    def test_a_typed_time_for_the_push_needs_no_rule(self, data):
        kit = data.kit("bellini-c41")
        plan = plan_time(PlanInput(process=PROCESS_C41, base=BaseTime(seconds=230, temperature_c=38, push=1), push=1, kit=kit))
        assert (plan.seconds, plan.warnings) == (230, ())

    def test_push_in_reused_developer_carries_the_makers_advice(self, data):
        """Research 4.2 and 6.2: CineStill and Ilford advise against it."""
        kit = data.kit("cinestill-cs41")
        batch = _used(batch_from_kit(kit, 1000, TODAY), 2)
        plan = plan_time(PlanInput(process=PROCESS_C41, base=base_from_kit(kit, False), push=1, kit=kit, batch=batch))
        assert "against push processing in reused developer" in plan.warnings[0]


class TestColorTemperature:
    def test_cinestills_chart_is_read_only_at_its_printed_temperatures(self, data):
        """Research 4.2: 5.75 minutes at 35 °C, 7.5 with Push +1. No column exists for 37 °C."""
        kit = data.kit("cinestill-cs41")
        base = base_from_kit(kit, False)
        assert plan_time(PlanInput(process=PROCESS_C41, base=base, temperature_c=39, kit=kit)).seconds == 210
        assert plan_time(PlanInput(process=PROCESS_C41, base=base, temperature_c=35, kit=kit)).seconds == 345
        pushed = plan_time(PlanInput(process=PROCESS_C41, base=base, temperature_c=35, push=1, kit=kit))
        assert (pushed.seconds, _keys(pushed)) == (450, [LINE_BASE, LINE_TEMPERATURE])
        between = plan_time(PlanInput(process=PROCESS_C41, base=base, temperature_c=37, kit=kit))
        assert between.seconds is None and "Bring the developer to 39 °C" in between.warnings[0]
        assert plan_time(PlanInput(process=PROCESS_C41, base=base, temperature_c=22, push=1, kit=kit)).seconds is None

    def test_a_kit_without_a_chart_needs_its_data_sheet_time(self, data):
        """Research 4.2: Bellini prints no lower-temperature time."""
        kit = data.kit("bellini-c41")
        plan = plan_time(PlanInput(process=PROCESS_C41, base=base_from_kit(kit, False), temperature_c=30, kit=kit))
        assert plan.seconds is None and "Bellini prints no time for this run at 30 °C" in plan.warnings[0]
        assert plan_time(PlanInput(process=PROCESS_C41, base=base_from_kit(kit, False), temperature_c=38.1, kit=kit)).seconds == 195

    def test_tetenal_at_30_degrees_reads_the_time_of_the_use(self, data):
        """Research 4.2: 8:00, 9:00, 10:00, 11:00 for films 1-4, 5-8, 9-12, 13-16. The 38 °C step of 15 seconds does not apply."""
        kit = data.kit("tetenal-colortec-c41")
        times = []
        for used in (0, 4, 8, 12):
            batch = _used(batch_from_kit(kit, 1000, TODAY), used)
            plan = plan_time(PlanInput(process=PROCESS_C41, base=base_from_kit(kit, False), temperature_c=30, kit=kit, batch=batch))
            assert LINE_REUSE not in _keys(plan)
            times.append(plan.seconds)
        assert times == [480, 540, 600, 660]
        spent = _used(batch_from_kit(kit, 1000, TODAY), 16)
        assert (
            plan_time(PlanInput(process=PROCESS_C41, base=base_from_kit(kit, False), temperature_c=30, kit=kit, batch=spent)).seconds
            is None
        )
        assert use_group(kit, _used(batch_from_kit(kit, 500, TODAY), 2)) == 1
        assert chart_time(kit, 30, 0, 2) == (600, True)

    def test_reuse_is_its_own_line_and_can_be_turned_off(self, data):
        kit = data.kit("tetenal-colortec-c41")
        batch = _used(batch_from_kit(kit, 1000, TODAY), 4)
        plan = plan_time(PlanInput(process=PROCESS_C41, base=base_from_kit(kit, False), temperature_c=38, kit=kit, batch=batch))
        assert (_keys(plan), plan.seconds, plan.lines[1].change, plan.optional) == ([LINE_BASE, LINE_REUSE], 210, "+0:15", (LINE_REUSE,))
        off = plan_time(PlanInput(process=PROCESS_C41, base=base_from_kit(kit, False), kit=kit, batch=batch, add_reuse_time=False))
        assert (_keys(off), off.seconds, off.optional) == ([LINE_BASE], 195, (LINE_REUSE,))

    def test_unicolor_and_kodak_e6_have_a_rotary_time(self, data):
        """Research 4.2: Unicolor 3:15 at 38 °C in an automatic rotary processor. Research 5.1: Kodak first developer 7:00 in a tube."""
        unicolor = data.kit("unicolor-c41")
        assert (base_from_kit(unicolor, False).seconds, base_from_kit(unicolor, False).temperature_c) == (210, 38.9)
        assert (base_from_kit(unicolor, True).seconds, base_from_kit(unicolor, True).temperature_c) == (195, 38)
        e6 = data.kit("kodak-e6")
        assert (base_from_kit(e6, False).seconds, base_from_kit(e6, True).seconds) == (375, 420)


class TestSmallVolume:
    def test_kodaks_ten_percent_is_a_line_the_user_can_turn_off(self, data):
        row = _row(data, "Kodak Tri-X 400", "kodak-d76", "1:1", 400)
        plan = plan_time(PlanInput(base=base_from_row(row), low_volume_percent=10))
        assert (_keys(plan), plan.seconds, plan.lines[1].change) == ([LINE_BASE, LINE_LOW_VOLUME], round(585 * 1.1), "+10%")
        off = plan_time(PlanInput(base=base_from_row(row), low_volume_percent=10, add_low_volume_time=False))
        assert (off.seconds, off.optional) == (585, (LINE_LOW_VOLUME,))


class TestBatchBase:
    def test_a_batch_gives_its_base_time_and_its_reuse_line(self, data):
        batch = ChemistryBatch(name="ID-11", base_time_seconds=600, temperature_c=20, comp_mode=COMP_PERCENT, comp_amount=10)
        batch.uses = [ChemistryUse(rolls=2)]
        plan = plan_time(PlanInput(base=base_from_batch(batch), batch=batch, temperature_c=20))
        assert (_keys(plan), plan.seconds, plan.lines[1].change) == ([LINE_BASE, LINE_REUSE], 720, "+20%")
        assert plan.lines[1].text == "Reuse: 2 rolls through this batch"

    def test_no_base_time_is_no_plan(self):
        plan = plan_time(PlanInput(base=BaseTime()))
        assert (plan.lines, plan.seconds) == ((), None)


class TestSteps:
    def test_kodak_c41_by_hand_and_in_a_tube(self, data):
        """Research 4.1: the tube adds a warm-up, drops the wash after the bleach and washes 3:00 at the end."""
        kit = data.kit("kodak-flexicolor-c41")
        by_hand = [(step.name, step.seconds) for step in run_steps(kit, rotary=False, developer_seconds=195)]
        assert by_hand == [("Developer", 195), ("Bleach Bath", 390), ("Wash", 195), ("Fixer", 390), ("Wash", 195), ("Stabilizer", 90)]
        tube = [(step.name, step.seconds) for step in run_steps(kit, rotary=True, developer_seconds=195)]
        assert tube == [("Warm-Up", 360), ("Developer", 195), ("Bleach Bath", 390), ("Fixer", 390), ("Wash", 180), ("Stabilizer", 90)]

    def test_a_reused_bath_takes_the_time_of_its_use(self, data):
        """Research 4.2: Tetenal bleach fix 4:00, 6:00, 10:00, 15:00 at 38 °C and 6:00, 8:00, 12:00, 20:00 at 30 °C."""
        kit = data.kit("tetenal-colortec-c41")

        def blix(use, celsius=38.0):
            return next(
                step.seconds
                for step in run_steps(kit, rotary=True, developer_seconds=195, temperature_c=celsius, use=use)
                if step.name == "Blix"
            )

        assert [blix(use) for use in range(5)] == [240, 360, 600, 900, 900]
        assert [blix(use, 30) for use in range(4)] == [360, 480, 720, 1200]
        cold = run_steps(kit, rotary=True, developer_seconds=480, temperature_c=30)
        assert [step.seconds for step in cold if step.name == "Wash"] == [360]

    def test_the_developer_step_takes_the_planned_time(self, data):
        steps = run_steps(data.kit("tetenal-colortec-e6"), rotary=False, developer_seconds=495, use=1)
        assert [(step.name, step.seconds) for step in steps if step.developer] == [("First Developer", 495)]
        assert [step.seconds for step in steps if step.name in ("Color Developer", "Blix")] == [420, 420]
        assert run_steps(None, rotary=False, developer_seconds=1) == []

    def test_ilford_and_kodak_times_assume_different_agitation(self, data):
        """Research 2.2: Ilford 10 seconds each minute, Kodak 5 seconds every 30 seconds."""
        ilford, kodak = data.scheme("ilford"), data.scheme("kodak")
        assert [agitate_now(ilford, t) for t in (0, 9, 10, 30, 60, 69, 70)] == [True, True, False, False, True, True, False]
        assert [agitate_now(kodak, t) for t in (0, 4, 5, 30, 34, 35, 60)] == [True, True, False, True, True, False, True]
        assert [agitate_now(data.scheme("foma"), t) for t in (0, 29, 30, 60, 69, 70)] == [True, True, False, True, True, False]
        assert not agitate_now(None, 5) and not agitate_now(data.scheme("cinestill-color"), 5)

    def test_the_timer_counts_down_pauses_and_moves_on(self):
        timer = StepTimer([60, None, 30])
        assert (timer.remaining(0), timer.running) == (60, False)
        timer.start(100)
        assert timer.remaining(110) == 50
        timer.pause(110)
        assert timer.remaining(500) == 50
        timer.start(500)
        assert timer.remaining(560) == -10
        assert timer.next(560) and timer.index == 1 and timer.running
        assert timer.remaining(570) is None and timer.elapsed(570) == 10
        assert timer.next(570) and timer.remaining(580) == 20
        assert not timer.next(600) and timer.finished and not timer.running
        assert timer.remaining(600) is None
        timer.reset()
        assert (timer.index, timer.running, timer.remaining(0)) == (0, False, 60)


class TestRunLog:
    def _inventory(self) -> Inventory:
        return Inventory(
            fridge=[
                FridgeItem(id="hp5", film_stock_id="ilford-hp5", film="HP5 Plus", format="35mm", quantity=3, price=9.0),
                FridgeItem(id="short", film="HP5 Plus", format="35mm", quantity=1, exposures=24),
                FridgeItem(id="empty", film="Old Stock", format="120", quantity=0),
            ],
            films=[FilmRecord(id="done", film="Old", status=FILM_DEVELOPED, developer="Before")],
            chemistry=[
                ChemistryBatch(id="dev", name="ID-11", dilution="stock", base_time_seconds=450, temperature_c=20, capacity_rolls=10),
                ChemistryBatch(id="fix", name="Rapid Fixer", kind="Fixer"),
            ],
        )

    def test_a_run_takes_its_rolls_off_their_lines_as_developed_records(self):
        inventory = self._inventory()
        run = Run(
            developer_id="dev",
            bath_ids=("fix",),
            lines=(("hp5", 2), ("short", 1), ("empty", 1), ("missing", 1)),
            other_films=1,
            other_film_name="Tri-X",
            dilution="1+1",
            time_seconds=663,
            temperature_c=22.0,
            push_pull=1,
        )
        assert run_rolls(inventory, run) == pytest.approx(2 + 2 / 3 + 1)

        assert log_run(inventory, run, TODAY) == 4

        assert [(item.id, item.quantity) for item in inventory.fridge] == [("hp5", 1), ("short", 0), ("empty", 0)]
        developed = [record for record in inventory.films if record.id != "done"]
        assert len(developed) == 3
        for record in developed:
            assert (record.status, record.developed_on, record.chemistry_id, record.developer) == (
                FILM_DEVELOPED,
                "2026-11-24",
                "dev",
                "ID-11",
            )
            assert (record.dilution, record.time_seconds, record.temperature_c, record.push_pull) == ("1+1", 663, 22.0, 1)
            assert (record.film, record.format, record.camera, record.loaded_on) == ("HP5 Plus", "35mm", "", "")
        assert sorted((record.film_stock_id, record.price, record.exposures) for record in developed) == [
            ("", None, 24),
            ("ilford-hp5", 9.0, None),
            ("ilford-hp5", 9.0, None),
        ]
        developer = inventory.get_chemistry("dev")
        assert [(use.film, round(use.rolls, 2), use.time_seconds) for use in developer.uses] == [
            ("HP5 Plus", 1.0, 663),
            ("HP5 Plus", 1.0, 663),
            ("HP5 Plus", 0.67, 663),
            ("Tri-X", 1.0, 663),
        ]
        assert {use.film_record_id for use in developer.uses[:3]} == {record.id for record in developed}
        assert developer.uses[3].film_record_id == ""
        assert [round(use.rolls, 2) for use in inventory.get_chemistry("fix").uses] == [1.0, 1.0, 0.67, 1.0]
        assert inventory.get_film("done").developer == "Before"

    def test_a_line_named_twice_gives_both_counts_and_never_goes_below_zero(self):
        inventory = self._inventory()
        run = Run(developer_id="dev", lines=(("hp5", 2), ("hp5", 2)), time_seconds=450)

        assert run_rolls(inventory, run) == 3
        assert log_run(inventory, run, TODAY) == 3
        assert inventory.get_fridge_item("hp5").quantity == 0

    def test_a_one_shot_mix_needs_no_batch(self):
        inventory = self._inventory()
        run = Run(developer_name="Adox Rodinal", lines=(("hp5", 1),), dilution="1+50", time_seconds=660, temperature_c=20.0)

        assert log_run(inventory, run, TODAY) == 1

        record = inventory.films[0]
        assert (record.status, record.chemistry_id, record.developer, record.dilution, record.time_seconds) == (
            FILM_DEVELOPED,
            "",
            "Adox Rodinal",
            "1+50",
            660,
        )
        assert (record.push_pull, record.temperature_c) == (0, 20.0)
        assert inventory.get_chemistry("dev").uses == []
        assert inventory.get_fridge_item("hp5").quantity == 2

    def test_a_run_without_a_developer_or_a_film_logs_nothing(self):
        inventory = self._inventory()
        assert log_run(inventory, Run(lines=(("hp5", 1),)), TODAY) == 0
        assert log_run(inventory, Run(developer_id="dev"), TODAY) == 0
        assert inventory.get_fridge_item("hp5").quantity == 3
        assert [record.id for record in inventory.films] == ["done"]

    def test_the_inventory_log_keeps_its_own_time_without_one_from_the_caller(self):
        inventory = self._inventory()
        assert log_development(inventory, DevelopmentPlan(developer_id="dev", fridge_item_id="hp5"), TODAY)
        assert inventory.films[0].time_seconds == 450
