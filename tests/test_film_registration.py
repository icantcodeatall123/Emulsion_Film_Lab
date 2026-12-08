from dataclasses import replace
from unittest.mock import MagicMock

from negpy.domain.models import WorkspaceConfig
from negpy.features.metadata.gear_models import Camera, FilmColorType, FilmFormat, FilmStock, GearLibrary
from negpy.features.process.models import ProcessMode
from negpy.infrastructure.storage.repository import StorageRepository
from negpy.services.assets import rolls
from negpy.services.film.registration import (
    REGISTRATION_CARDS,
    RollFilm,
    film_from_config,
    format_from_folder_name,
    is_registered,
    mark_registered,
    memory_source,
    prefill,
    skip_files,
    unasked_files,
    with_roll_film,
)


def _repo() -> MagicMock:
    repo = MagicMock(spec=StorageRepository)
    store: dict = {}
    repo.get_global_setting.side_effect = lambda key, default=None: store.get(key, default)
    repo.save_global_setting.side_effect = lambda key, value: store.__setitem__(key, value)
    return repo


def _library() -> GearLibrary:
    return GearLibrary(
        cameras=[Camera(id="f3", make="Nikon", model="F3", is_bundled=True)],
        film_stocks=[
            FilmStock(
                id="portra",
                manufacturer="Kodak",
                stock_name="Portra 400",
                iso=400,
                process="C-41",
                formats=(FilmFormat.FORMAT_35MM, FilmFormat.FORMAT_120),
                is_bundled=True,
            ),
            FilmStock(
                id="hp5",
                manufacturer="Ilford",
                stock_name="HP5 Plus",
                iso=400,
                color_type=FilmColorType.BW_NEGATIVE,
                process="B&W",
                is_bundled=True,
            ),
            FilmStock(
                id="scala",
                manufacturer="Agfa",
                stock_name="Scala 200x",
                iso=200,
                color_type=FilmColorType.BW_SLIDE,
                process="B&W",
                is_bundled=True,
            ),
        ],
    )


def test_a_registration_is_stored_on_the_roll():
    repo = _repo()
    roll_id = rolls.recognize_folder(repo, "/scans/roll")
    assert not is_registered(repo, roll_id)
    mark_registered(repo, roll_id, skipped=True)
    record = rolls.registration(repo, roll_id)
    assert record["skipped"] is True and record["at"] > 0
    assert is_registered(repo, roll_id)


def test_the_folder_name_prefills_the_sheet():
    film = prefill("S - MOBOT - 35-0008 - PORTRA 400", _library())
    assert film.film_stock_id == "portra" and film.format == "35mm"
    assert prefill("Nikon F3 HP5", _library()).camera_id == "f3"
    assert prefill("roll 7", _library(), measured_mode=str(ProcessMode.BW)).color_type == "B&W Negative"


def test_format_tokens():
    assert format_from_folder_name("120-0003 - HP5") == "120"
    assert format_from_folder_name("4x5 sheets") == "4×5"
    assert format_from_folder_name("Portra 400") == ""
    assert format_from_folder_name("35 and 120") == "", "two formats state nothing"


def test_a_bw_stock_sets_the_render_mode_and_turns_ir_off():
    base = WorkspaceConfig()
    config = replace(base, retouch=replace(base.retouch, ir_dust_remove=True))
    out = with_roll_film(config, RollFilm(film_stock_id="hp5", push_pull=1, camera_id="f3"), _library())
    assert out.process.process_mode == ProcessMode.BW
    assert out.metadata.film_process == "B&W" and out.metadata.push_pull == 1
    assert out.metadata.camera_model == "F3"
    assert out.retouch.ir_dust_remove is False


def test_a_bw_slide_stock_sets_slide_bw():
    out = with_roll_film(WorkspaceConfig(), RollFilm(film_stock_id="scala"), _library())
    assert out.process.process_mode == ProcessMode.E6 and out.process.slide_bw


def test_a_type_without_a_stock_still_sets_the_mode():
    out = with_roll_film(WorkspaceConfig(), RollFilm(color_type="ColorSlide", format="120"), _library())
    assert out.process.process_mode == ProcessMode.E6
    assert out.metadata.film_color_type == "ColorSlide" and out.metadata.format == "120"


def test_memory_prefers_the_same_scan_setup():
    repo = _repo()
    older = rolls.recognize_folder(repo, "/a")
    newer = rolls.recognize_folder(repo, "/b")
    target = rolls.recognize_folder(repo, "/c")
    rolls.set_roll_defaults(repo, older, film_stock_id="portra", scanning_id="coolscan", crosstalk_strength=0.5)
    rolls.set_roll_defaults(repo, newer, film_stock_id="portra", scanning_id="dslr", crosstalk_strength=0.7)
    mark_registered(repo, older, skipped=False)
    mark_registered(repo, newer, skipped=False)
    assert memory_source(repo, "portra", "coolscan", exclude=target) == older
    assert memory_source(repo, "portra", "", exclude=target) == newer
    assert memory_source(repo, "hp5", "", exclude=target) is None


def test_copy_roll_cards_copies_only_the_named_cards():
    repo = _repo()
    source = rolls.recognize_folder(repo, "/a")
    target = rolls.recognize_folder(repo, "/b")
    rolls.set_roll_defaults(repo, source, crosstalk_strength=0.5, film_stock_id="portra")
    rolls.set_roll_defaults(repo, target, film_stock_id="hp5")
    rolls.copy_roll_cards(repo, source, target, ("sensor",))
    assert rolls.roll_defaults(repo, target) == {"film_stock_id": "hp5", "crosstalk_strength": 0.5}


def test_skipped_files_are_not_asked_again():
    repo = _repo()
    skip_files(repo, ["a", "b"])
    assert unasked_files(repo, ["a", "c"]) == ["c"]


def test_the_archive_sheet_reaches_the_config_and_reads_back():
    out = with_roll_film(WorkspaceConfig(), RollFilm(film_stock_id="portra", archive_sheet=" A-0123 / A-0124 "), _library())
    assert out.metadata.archive_sheet == "A-0123 / A-0124"
    assert film_from_config(out).archive_sheet == "A-0123 / A-0124"


def test_an_empty_archive_sheet_clears_the_configs_own():
    base = WorkspaceConfig()
    config = replace(base, metadata=replace(base.metadata, archive_sheet="A-0123", roll_note="Lisbon"))
    out = with_roll_film(config, RollFilm(film_stock_id="portra"), _library())
    assert out.metadata.archive_sheet == ""
    assert out.metadata.roll_note == "Lisbon", "the sheet does not ask for the note"


def test_the_sheet_answers_for_the_archive_card():
    assert "metadata_archive" in REGISTRATION_CARDS
    assert RollFilm(archive_sheet="A-0123").any() and not RollFilm().any()


def test_the_folder_name_prefills_the_archive_file_number():
    from negpy.services.film.registration import file_number_from_folder_name

    assert prefill("S - MOBOT - 35-0008 - PORTRA 400", _library()).archive_sheet == "35-0008"
    assert file_number_from_folder_name("2024-10 portra") == "", "a date is not a file number"
    assert file_number_from_folder_name("35-0008 and 35-0009") == "", "two numbers state nothing"
    kept = prefill("S - MOBOT - 35-0008", _library(), base=RollFilm(archive_sheet="A-12"))
    assert kept.archive_sheet == "A-12", "a number already set stays"
