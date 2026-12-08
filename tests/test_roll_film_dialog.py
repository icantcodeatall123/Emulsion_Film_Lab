from unittest.mock import MagicMock

from negpy.desktop.view.widgets.roll_film_dialog import RollFilmDialog
from negpy.features.metadata.gear_models import Camera, FilmColorType, FilmFormat, FilmStock, GearLibrary
from negpy.infrastructure.storage.repository import StorageRepository
from negpy.services.assets import rolls
from negpy.services.film.registration import RollFilm, mark_registered
from negpy.services.inventory.models import FILM_DEVELOPED, FilmRecord


def _repo() -> MagicMock:
    repo = MagicMock(spec=StorageRepository)
    store: dict = {}
    repo.get_global_setting.side_effect = lambda key, default=None: store.get(key, default)
    repo.save_global_setting.side_effect = lambda key, value: store.__setitem__(key, value)
    return repo


def _library() -> GearLibrary:
    return GearLibrary(
        cameras=[Camera(id="f3", make="Nikon", model="F3")],
        film_stocks=[
            FilmStock(
                id="portra",
                manufacturer="Kodak",
                stock_name="Portra 400",
                iso=400,
                process="C-41",
                formats=(FilmFormat.FORMAT_35MM, FilmFormat.FORMAT_120),
            ),
            FilmStock(id="hp5", manufacturer="Ilford", stock_name="HP5 Plus", iso=400, color_type=FilmColorType.BW_NEGATIVE, process="B&W"),
        ],
    )


def _dialog(qapp, film=RollFilm(), **kw) -> RollFilmDialog:
    kw.setdefault("repo", _repo())
    return RollFilmDialog(None, film=film, library=_library(), title_name="Roll 8", **kw)


def test_a_stock_sets_the_type_and_hides_the_typed_name(qapp):
    dlg = _dialog(qapp)
    # A typed film name is the stock list's Add Custom…, not a field in the first view.
    assert dlg.type_choice.isEnabled() and dlg.custom_box.isHidden()
    dlg.stock_combo.add_custom_requested.emit()
    assert not dlg.custom_box.isHidden()
    dlg.stock_combo.set_selected_id("hp5")
    dlg._on_stock_changed("hp5")
    assert not dlg.type_choice.isEnabled()
    assert dlg.type_choice.currentData() == "B&W Negative"
    assert dlg.custom_box.isHidden()


def test_a_typed_film_name_shows_with_its_roll(qapp):
    dlg = _dialog(qapp, RollFilm(film_name="Mystery 100", iso=100))
    assert not dlg.custom_box.isHidden()


def test_add_custom_drops_the_stock_for_a_typed_name(qapp):
    dlg = _dialog(qapp, RollFilm(film_stock_id="portra"))
    dlg.stock_combo.add_custom_requested.emit()
    assert dlg.stock_combo.selected_id() == "" and not dlg.custom_box.isHidden()


def test_the_lists_hold_every_stock_and_camera_with_add_custom_last(qapp):
    dlg = _dialog(qapp)
    assert [item_id for _label, item_id, _search in dlg.stock_combo._entries] == ["hp5", "portra"]
    assert [item_id for _label, item_id, _search in dlg.camera_combo._entries] == ["f3"]
    model = dlg.stock_combo._model
    assert model.item(model.rowCount() - 1).text() == "Add Custom…"


def test_the_developed_roll_row(qapp):
    from PyQt6.QtWidgets import QLabel

    record = FilmRecord(id="r1", film_stock_id="hp5", film="Ilford HP5 Plus", status=FILM_DEVELOPED)
    dlg = _dialog(qapp, films=[record])
    assert "Developed roll" in [label.text() for label in dlg.findChildren(QLabel)]
    assert "Develop tab" in dlg.fridge_combo.toolTip()


def test_the_exposure_index_follows_push(qapp):
    dlg = _dialog(qapp, RollFilm(film_stock_id="portra", push_pull=2))
    assert dlg.ei_hint.text() == "Exposure index: EI 1600"
    dlg.push_combo.setCurrentIndex(dlg.push_combo.findData(0))
    assert dlg.ei_hint.isHidden()


def test_a_fridge_pick_fills_the_stock_and_camera(qapp):
    record = FilmRecord(id="r1", film_stock_id="hp5", film="Ilford HP5 Plus", camera_id="f3", push_pull=1, status=FILM_DEVELOPED)
    dlg = _dialog(qapp, films=[record])
    dlg.fridge_combo.setCurrentIndex(dlg.fridge_combo.findData("r1"))
    film = dlg.film()
    assert (film.film_stock_id, film.camera_id, film.push_pull, film.fridge_film_id) == ("hp5", "f3", 1, "r1")


def test_a_linked_fridge_roll_is_not_offered_for_another_roll(qapp):
    linked = FilmRecord(id="r1", film="HP5", roll_id="other")
    assert _dialog(qapp, films=[linked], roll_id="this").fridge_combo is None


def test_film_round_trips(qapp):
    film = RollFilm(film_stock_id="portra", format="120", push_pull=-1, camera_id="f3")
    assert _dialog(qapp, film).film() == RollFilm(
        film_stock_id="portra", color_type="ColorNegative", format="120", push_pull=-1, camera_id="f3"
    )
    typed = RollFilm(color_type="ColorSlide", film_name="Mystery 100", iso=100)
    assert _dialog(qapp, typed).film() == typed


def test_memory_offers_the_last_roll_of_the_stock(qapp):
    repo = _repo()
    old = rolls.recognize_folder(repo, "/scans/old")
    new = rolls.recognize_folder(repo, "/scans/new")
    rolls.set_roll_defaults(repo, old, film_stock_id="portra", crosstalk_strength=0.6)
    mark_registered(repo, old, skipped=False)
    dlg = _dialog(qapp, RollFilm(film_stock_id="portra"), repo=repo, roll_id=new)
    assert not dlg.memory_btn.isHidden() and dlg.memory_hint.text() == "From “old”"
    assert dlg.film().copy_from_roll_id == old
    dlg.memory_btn.setChecked(False)
    assert dlg.film().copy_from_roll_id == ""


def test_the_one_fridge_roll_of_the_stock_is_picked(qapp):
    record = FilmRecord(id="r1", film_stock_id="hp5", film="Ilford HP5 Plus", camera_id="f3", push_pull=1)
    other = FilmRecord(id="r2", film_stock_id="portra", film="Kodak Portra 400")
    dlg = _dialog(qapp, RollFilm(film_stock_id="hp5"), films=[record, other])
    assert dlg.film().fridge_film_id == "r1" and dlg.film().camera_id == "f3"


def test_a_stock_fills_its_format_when_none_is_stated(qapp):
    assert _dialog(qapp, RollFilm(film_stock_id="hp5")).film().format == "35mm"


def test_one_archive_sheet_round_trips(qapp):
    dlg = _dialog(qapp, RollFilm(film_stock_id="portra", archive_sheet="A-0123"))
    assert dlg.archive_sheet_field.first_edit.text() == "A-0123"
    assert not dlg.archive_sheet_field.second_shown() and not dlg.archive_sheet_field.add_btn.isHidden()
    assert dlg.film().archive_sheet == "A-0123"


def test_two_archive_sheets_round_trip(qapp):
    dlg = _dialog(qapp, RollFilm(film_stock_id="portra", archive_sheet="A-0123 / A-0124"))
    field = dlg.archive_sheet_field
    assert (field.first_edit.text(), field.second_edit.text()) == ("A-0123", "A-0124")
    assert field.second_shown()
    assert dlg.film().archive_sheet == "A-0123 / A-0124"


def test_the_add_button_takes_a_second_archive_sheet(qapp):
    dlg = _dialog(qapp, RollFilm(archive_sheet="A-0123"))
    dlg.archive_sheet_field.add_btn.click()
    dlg.archive_sheet_field.second_edit.setText("A-0124")
    assert dlg.film().archive_sheet == "A-0123 / A-0124"
    assert not dlg.archive_sheet_field.add_btn.autoDefault(), "Enter saves the sheet, it does not press +"


def test_a_fridge_pick_keeps_the_typed_archive_sheet(qapp):
    record = FilmRecord(id="r1", film_stock_id="hp5", film="Ilford HP5 Plus", camera_id="f3", push_pull=1, status=FILM_DEVELOPED)
    dlg = _dialog(qapp, RollFilm(archive_sheet="A-0123"), films=[record])
    dlg.fridge_combo.setCurrentIndex(dlg.fridge_combo.findData("r1"))
    assert dlg.film().archive_sheet == "A-0123"
