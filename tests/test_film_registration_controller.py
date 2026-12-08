"""The controller asks for a roll's film once, after the roll's first frame loads."""

import gc
import os
from unittest.mock import MagicMock, patch

import pytest
from PyQt6.QtCore import QThread

from negpy.desktop.controller import AppController
from negpy.desktop.session import AppState, DesktopSessionManager
from negpy.features.metadata.gear_models import FilmColorType, FilmStock, GearLibrary
from negpy.features.process.models import ProcessMode
from negpy.services.assets import rolls
from negpy.services.film.registration import RollFilm, is_registered
from negpy.services.rendering.preview_manager import PreviewManager


@pytest.fixture
def controller(qapp):
    session = MagicMock(spec=DesktopSessionManager)
    session.state = AppState()
    session.repo = MagicMock()
    store: dict = {}
    session.repo.get_global_setting.side_effect = lambda key, default=None: store.get(key, default)
    session.repo.save_global_setting.side_effect = lambda key, value: store.__setitem__(key, value)
    session.asset_model = MagicMock()
    session.update_config.side_effect = lambda cfg, **kwargs: setattr(session.state, "config", cfg)
    session.stored_process_mode.return_value = ""
    with (
        patch("negpy.desktop.controller.RenderWorker") as rw,
        patch("negpy.desktop.controller.PreviewManager") as pm,
    ):
        rw.return_value = MagicMock()
        pm.return_value = MagicMock(spec=PreviewManager)
        ctl = AppController(session)
    ctl.request_asset_discovery = MagicMock()
    ctl.request_render = MagicMock()
    ctl.load_file = MagicMock()
    yield ctl
    for thread in [v for v in vars(ctl).values() if isinstance(v, QThread)]:
        if thread.isRunning():
            thread.quit()
            thread.wait()
    del ctl
    gc.collect()


def _library() -> GearLibrary:
    return GearLibrary(
        film_stocks=[
            FilmStock(id="hp5", manufacturer="Ilford", stock_name="HP5 Plus", iso=400, color_type=FilmColorType.BW_NEGATIVE, process="B&W")
        ]
    )


def _open_frame(ctl, roll_id, path="/scans/roll/a.dng"):
    state = ctl.state
    state.active_roll_id = roll_id
    state.uploaded_files = [{"name": os.path.basename(path), "path": path, "hash": "h1"}]
    state.selected_file_idx = 0
    state.current_file_hash = "h1"
    state.current_file_path = path
    ctl._requested_file_path = path


def _loaded(ctl, path="/scans/roll/a.dng", detected=""):
    with patch("negpy.desktop.controller.QTimer.singleShot", side_effect=lambda _ms, fn: fn()):
        ctl._on_preview_loaded(path, None, (10, 10), "Adobe RGB", None, detected)


def test_a_new_folder_asks_once_after_its_first_frame(controller, tmp_path):
    asked = []
    controller.roll_registration_requested.connect(lambda roll_id, first: asked.append((roll_id, first)))
    controller.open_library_folder(str(tmp_path))
    roll_id = controller.state.active_roll_id
    assert controller._registering_roll() == roll_id

    _open_frame(controller, roll_id)
    _loaded(controller)
    assert asked == [(roll_id, True)]
    assert "process_mode" not in rolls.roll_defaults(controller.session.repo, roll_id), "asking changes nothing"

    _loaded(controller)
    assert len(asked) == 1, "a second load does not ask again"


def test_a_registered_roll_does_not_ask(controller, tmp_path):
    roll_id = rolls.recognize_folder(controller.session.repo, str(tmp_path))
    controller.skip_registration(roll_id)
    assert is_registered(controller.session.repo, roll_id)
    controller.open_library_folder(str(tmp_path))
    assert controller._registering_roll() is None


def test_restoring_the_session_never_asks(controller, tmp_path):
    roll_id = rolls.recognize_folder(controller.session.repo, str(tmp_path))
    controller.session.repo.get_global_setting.side_effect = None
    controller.session.repo.get_global_setting.return_value = None
    controller.saved_session_paths = MagicMock(return_value=[str(tmp_path / "a.dng")])
    controller._restored_roll_id = MagicMock(return_value=roll_id)
    controller.restore_session()
    assert controller._registering_roll() is None


def test_the_ask_preference_off_marks_the_roll_skipped(controller, tmp_path):
    controller.open_library_folder(str(tmp_path))
    roll_id = controller.state.active_roll_id
    controller.session.repo.save_global_setting(controller.ASK_FILM_KEY, False)
    asked = []
    controller.roll_registration_requested.connect(lambda *a: asked.append(a))
    _open_frame(controller, roll_id)
    _loaded(controller)
    assert asked == [] and rolls.registration(controller.session.repo, roll_id)["skipped"] is True


def test_applying_a_bw_stock_sets_the_roll_to_bw(controller, tmp_path):
    controller.open_library_folder(str(tmp_path))
    roll_id = controller.state.active_roll_id
    _open_frame(controller, roll_id)
    with patch("negpy.desktop.controller.GearProfiles.load_library", return_value=_library()):
        controller.apply_roll_film(roll_id, RollFilm(film_stock_id="hp5", push_pull=1))
    defaults = rolls.roll_defaults(controller.session.repo, roll_id)
    assert defaults["process_mode"] == ProcessMode.BW
    assert defaults["film_stock_id"] == "hp5" and defaults["film_process"] == "B&W" and defaults["push_pull"] == 1
    assert controller.state.config.process.process_mode == ProcessMode.BW
    record = rolls.registration(controller.session.repo, roll_id)
    assert record["skipped"] is False


def test_loose_files_without_film_ask_for_those_files(controller):
    asked = []
    controller.file_registration_requested.connect(asked.append)
    controller.request_asset_discovery = AppController.request_asset_discovery.__get__(controller)
    controller._start_asset_discovery = MagicMock()
    controller.request_asset_discovery(["/loose/a.tif"], auto_open=True, user_add=True)
    _open_frame(controller, None, "/loose/a.tif")
    with patch("negpy.services.assets.rolls.home_roll", return_value=None):
        _loaded(controller, "/loose/a.tif")
    assert asked == [["/loose/a.tif"]]
    controller.skip_registration(paths=["/loose/a.tif"])
    controller.request_asset_discovery(["/loose/a.tif"], auto_open=True, user_add=True)
    asked.clear()
    with patch("negpy.services.assets.rolls.home_roll", return_value=None):
        _loaded(controller, "/loose/a.tif")
    assert asked == [], "a skipped file is not asked again"


def test_a_first_open_never_changes_the_film_type(controller, tmp_path):
    """A scanner file reads as a slide or a negative alike, so the first load measures nothing into the roll."""
    controller.open_library_folder(str(tmp_path))
    roll_id = controller.state.active_roll_id
    _open_frame(controller, roll_id)
    controller.load_file = AppController.load_file.__get__(controller)
    emitted = []
    controller.preview_load_requested.connect(emitted.append)
    controller.session.config_for_asset = MagicMock(return_value=controller.state.config)
    try:
        controller.load_file("/scans/roll/a.dng")
    except Exception:
        pass
    assert all(task.detect_mode is False for task in emitted)
    _loaded(controller)
    assert "process_mode" not in rolls.roll_defaults(controller.session.repo, roll_id)
    assert controller.state.config.process.process_mode == ProcessMode.C41


def test_a_scan_with_no_color_suggests_bw_in_the_sheet(controller, tmp_path):
    controller.open_library_folder(str(tmp_path))
    roll_id = controller.state.active_roll_id
    controller.state.measured_color = False
    with patch("negpy.desktop.controller.GearProfiles.load_library", return_value=_library()):
        assert controller.roll_film_start(roll_id, True).color_type == "B&W Negative"
        controller.state.measured_color = True
        assert controller.roll_film_start(roll_id, True).color_type == "ColorNegative"


def test_a_folder_opened_from_outside_the_library_shows_up_in_it(controller, tmp_path):
    cleared = []
    controller.library_cleared.connect(lambda: cleared.append(1))
    controller.open_library_folder(str(tmp_path))
    assert cleared == [1]
    controller.open_library_folder(str(tmp_path))
    assert cleared == [1], "a known roll does not reload the Library"


def test_the_archive_sheet_becomes_a_roll_default(controller, tmp_path):
    controller.open_library_folder(str(tmp_path))
    roll_id = controller.state.active_roll_id
    _open_frame(controller, roll_id)
    with patch("negpy.desktop.controller.GearProfiles.load_library", return_value=_library()):
        controller.apply_roll_film(roll_id, RollFilm(film_stock_id="hp5", archive_sheet="A-0123 / A-0124"))
    repo = controller.session.repo
    assert rolls.roll_defaults(repo, roll_id)["archive_sheet"] == "A-0123 / A-0124"
    assert controller.state.config.metadata.archive_sheet == "A-0123 / A-0124"
    assert "metadata_archive" not in rolls.frame_override_cards(repo, roll_id, "h1"), "the open frame follows the roll"


def test_the_archive_sheet_reaches_a_roll_that_is_not_open(controller, tmp_path):
    repo = controller.session.repo
    roll_id = rolls.recognize_folder(repo, str(tmp_path))
    rolls.set_roll_defaults(repo, roll_id, roll_note="Lisbon, spring")
    with patch("negpy.desktop.controller.GearProfiles.load_library", return_value=_library()):
        controller.apply_roll_film(roll_id, RollFilm(archive_sheet="A-0123"))
    defaults = rolls.roll_defaults(repo, roll_id)
    assert defaults["archive_sheet"] == "A-0123"
    assert defaults["roll_note"] == "Lisbon, spring", "the sheet leaves the roll note as it is"
