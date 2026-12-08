from datetime import datetime

import pytest
from PyQt6.QtWidgets import QPushButton

from negpy.desktop.view.widgets.film_stats_dialog import FilmStatsDialog, summary_text
from negpy.features.metadata.gear_models import Camera, FilmStock, GearLibrary
from negpy.infrastructure.storage.repository import StorageRepository
from negpy.services.assets import rolls
from negpy.services.film.stats import NOT_SET, PUSH_NORMAL, FilmStats, Tally, film_stats, push_label, stock_name

LIBRARY = GearLibrary(
    film_stocks=[
        FilmStock(id="portra", manufacturer="Kodak", stock_name="Portra 400"),
        FilmStock(id="hp5", manufacturer="Ilford", stock_name="HP5"),
    ],
    cameras=[Camera(id="f3", make="Nikon", model="F3")],
)


@pytest.fixture
def repo(tmp_path):
    repo = StorageRepository(str(tmp_path / "edits.db"), str(tmp_path / "settings.db"))
    repo.initialize()
    return repo


def _roll(repo, name: str, registered_at: float = 0.0, **defaults) -> str:
    roll_id = rolls.create_virtual_roll(repo, name, [])
    if defaults:
        rolls.set_roll_defaults(repo, roll_id, **defaults)
    if registered_at:
        rolls.set_registration(repo, roll_id, {"at": registered_at, "skipped": False, "fridge_film_id": ""})
    return roll_id


def _rows(rows: tuple[Tally, ...]) -> list[tuple]:
    return [(row.name, row.rolls, row.frames) for row in rows]


def test_rolls_and_photos_tally_by_stock_largest_first_with_not_set_last(repo):
    a = _roll(repo, "a", film_stock_id="portra", push_pull=1, camera_id="f3", format="35mm")
    b = _roll(repo, "b", film_stock_id="portra", push_pull=0, camera_make="Mamiya", camera_model="RB67", format="120")
    c = _roll(repo, "c", film_stock_id="hp5", push_pull=-1, format="Other", format_other="127")
    d = _roll(repo, "d")

    stats = film_stats(repo, LIBRARY, frame_counts={a: 36, b: 10, c: 24, d: 5})

    assert (stats.rolls, stats.frames, stats.stocks) == (4, 75, 2)
    assert _rows(stats.by_stock) == [("Kodak Portra 400", 2, 46), ("Ilford HP5", 1, 24), (NOT_SET, 1, 5)]
    assert _rows(stats.by_maker) == [("Kodak", 2, 46), ("Ilford", 1, 24), (NOT_SET, 1, 5)]
    assert [row.name for row in stats.by_camera] == ["Nikon F3", "Mamiya RB67", NOT_SET]
    assert [row.name for row in stats.by_format] == ["35mm", "127", "120", NOT_SET]
    assert [row.name for row in stats.by_push] == ["+1", "−1", PUSH_NORMAL, NOT_SET]


def test_without_frame_counts_no_photos_are_counted(repo):
    _roll(repo, "a", film="Tri-X 400")

    stats = film_stats(repo, None)

    assert stats.frames is None
    assert _rows(stats.by_stock) == [("Tri-X 400", 1, None)]


def test_a_stock_the_library_no_longer_holds_falls_back_to_the_film_text(repo):
    _roll(repo, "a", film_stock_id="gone", film="Gold 200", film_manufacturer="Kodak")
    _roll(repo, "b", film_stock_id="gone")

    stats = film_stats(repo, LIBRARY)

    assert [row.name for row in stats.by_stock] == ["Gold 200", NOT_SET]
    assert [row.name for row in stats.by_maker] == ["Kodak", NOT_SET]
    assert stats.stocks == 1


def test_film_text_groups_ignoring_case(repo):
    _roll(repo, "a", film="Portra 400")
    _roll(repo, "b", film="PORTRA 400")

    assert _rows(film_stats(repo, None).by_stock) == [("Portra 400", 2, None)]


def test_the_year_is_the_registration_date_else_the_import_date(repo):
    registered = datetime(2021, 6, 1).timestamp()
    _roll(repo, "a", registered_at=registered)
    imported = _roll(repo, "b")
    _roll(repo, "c")
    store = rolls.saved_rolls(repo)
    store[imported] = {**store[imported], "created_at": datetime(2019, 3, 1).timestamp()}
    repo.save_global_setting(rolls.ROLLS_KEY, store)

    years = {row.name: row.rolls for row in film_stats(repo, None).by_year}

    assert years == {"2021": 1, "2019": 1, str(datetime.now().year): 1}


def test_a_roll_a_discovery_filter_hides_is_not_counted(repo):
    roll_id = _roll(repo, "a", film="Portra 400")
    store = rolls.saved_rolls(repo)
    store[roll_id] = {**store[roll_id], rolls.FILTERED: True}
    repo.save_global_setting(rolls.ROLLS_KEY, store)

    assert film_stats(repo, None).rolls == 0


def test_push_labels():
    assert [push_label(p) for p in (2, 1, 0, -1, None, "x")] == ["+2", "+1", PUSH_NORMAL, "−1", NOT_SET, NOT_SET]


def test_stock_name_prefers_the_library_stock():
    assert stock_name({"film_stock_id": "portra", "film": "Other text"}, LIBRARY) == "Kodak Portra 400"
    assert stock_name({"film": "  "}, LIBRARY) == NOT_SET


def test_the_dialog_shows_the_summary_and_one_table_per_grouping(qapp, repo):
    a = _roll(repo, "a", film_stock_id="portra", push_pull=0, format="35mm")
    _roll(repo, "b")
    stats = film_stats(repo, LIBRARY, frame_counts={a: 36})

    dialog = FilmStatsDialog(None, stats, repo=repo)

    assert dialog.summary_label.text() == "2 rolls · 36 photos · 1 film stock"
    assert set(dialog.tables) == {"by_stock", "by_maker", "by_camera", "by_format", "by_push", "by_year"}
    stock = dialog.tables["by_stock"]
    cells = [[stock.itemAtPosition(r, c).widget().text() for c in range(2)] for r in range(stock.rowCount())]
    assert cells == [["Kodak Portra 400", "1 roll · 36 photos"], ["Not set", "1 roll · 0 photos"]]
    push = dialog.tables["by_push"]
    assert push.itemAtPosition(0, 0).widget().text() == "Normal"
    assert [b.text() for b in dialog.findChildren(QPushButton)] == ["Close"]
    dialog.deleteLater()


def test_the_dialog_says_when_the_library_is_empty(qapp, repo):
    dialog = FilmStatsDialog(None, film_stats(repo, None), repo=repo)

    assert dialog.tables == {}
    assert summary_text(FilmStats(rolls=0, frames=None)) == "0 rolls · 0 film stocks"
    dialog.deleteLater()
