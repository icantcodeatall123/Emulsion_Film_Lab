from negpy.features.metadata.gear_logic import metadata_from_gear
from negpy.features.metadata.gear_models import FilmColorType, FilmFormat, FilmStock, GearLibrary
from negpy.features.metadata.models import GEAR_FIELDS, MetadataConfig
from negpy.features.process.models import ProcessMode
from negpy.services.film.kind import (
    color_type_for,
    exposure_index,
    film_mismatch,
    ir_blocked,
    ir_usable,
    process_mode_for,
)


def _stock(**kw) -> FilmStock:
    base = dict(id="s", manufacturer="Kodak", stock_name="Portra 400", iso=400, color_type=FilmColorType.COLOR_NEGATIVE)
    base.update(kw)
    return FilmStock(**base)


def test_new_stock_keys_round_trip():
    stock = _stock(process="C-41", formats=(FilmFormat.FORMAT_35MM, FilmFormat.FORMAT_120), discontinued=True)
    again = FilmStock.from_dict(stock.to_dict())
    assert (again.process, again.formats, again.discontinued) == ("C-41", stock.formats, True)


def test_unset_keys_stay_out_of_the_file():
    data = _stock().to_dict()
    assert "process" not in data and "formats" not in data and "discontinued" not in data
    assert FilmStock.from_dict(data).all_formats == (FilmFormat.FORMAT_35MM,)


def test_a_stock_pick_fills_the_process_and_keeps_a_sold_format():
    stock = _stock(process="C-41", formats=(FilmFormat.FORMAT_35MM, FilmFormat.FORMAT_120))
    library = GearLibrary(film_stocks=[stock])
    meta = metadata_from_gear(MetadataConfig(format="120"), library, film_stock_id="s")
    assert meta.film_process == "C-41" and meta.format == "120"
    assert metadata_from_gear(MetadataConfig(format="4×5"), library, film_stock_id="s").format == "35mm"
    assert metadata_from_gear(meta, library, film_stock_id="").film_process == ""
    assert "film_process" in GEAR_FIELDS


def test_ir_use_follows_the_dye_image():
    assert ir_usable("C-41", "B&W Negative"), "chromogenic B&W such as XP2 has a dye image"
    assert not ir_usable("K-14", "ColorSlide"), "Kodachrome blocks infrared"
    assert not ir_usable("B&W", "B&W Negative")
    assert not ir_usable("", "B&W Negative")
    assert ir_usable("", "ColorNegative")
    assert ir_usable("", ""), "unknown film keeps the toggle"
    assert ir_blocked(MetadataConfig(film_color_type="B&W Negative", film_process="B&W"))


def test_film_type_maps_to_a_render_mode():
    assert process_mode_for("B&W Negative") == (ProcessMode.BW, False)
    assert process_mode_for("B&W Slide") == (ProcessMode.E6, True)
    assert process_mode_for("Other") is None
    assert color_type_for(ProcessMode.E6, True) == FilmColorType.BW_SLIDE
    assert color_type_for(ProcessMode.C41, False) == FilmColorType.COLOR_NEGATIVE


def test_exposure_index_reads_as_a_meter_speed():
    assert exposure_index(400, 2) == 1600
    assert exposure_index(400, -1) == 200
    assert exposure_index(160, 1) == 320
    assert exposure_index(None, 1) is None


def test_mismatch_compares_the_scan_with_the_stated_film():
    hp5 = MetadataConfig(film_color_type="B&W Negative", film_process="B&W")
    portra = MetadataConfig(film_color_type="ColorNegative", film_process="C-41")
    xp2 = MetadataConfig(film_color_type="B&W Negative", film_process="C-41")
    assert film_mismatch(hp5, True) == "color"
    assert film_mismatch(portra, False) == "mono"
    assert film_mismatch(xp2, True) == ""
    assert film_mismatch(portra, True) == ""
    assert film_mismatch(portra, None) == ""
    assert film_mismatch(MetadataConfig(), False) == ""
