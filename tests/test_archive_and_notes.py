"""The archive sheet number and the roll and frame notes: the model, the roll card and the sheet field."""

from dataclasses import replace
from unittest.mock import MagicMock

import pytest
from PyQt6.QtTest import QTest

from negpy.desktop.controller import AppController
from negpy.desktop.settings_catalog import CATALOG, ROLL_CARD_LABELS, roll_card_rows
from negpy.desktop.view.widgets.archive_sheet_field import ArchiveSheetField
from negpy.domain.models import WorkspaceConfig
from negpy.features.metadata.models import ARCHIVE_FIELDS, MetadataConfig, join_archive_sheets, split_archive_sheets
from negpy.features.metadata.payload import build_metadata_payload
from negpy.infrastructure.storage.repository import StorageRepository
from negpy.services.assets import rolls


def _repo() -> MagicMock:
    repo = MagicMock(spec=StorageRepository)
    store: dict = {}
    repo.get_global_setting.side_effect = lambda key, default=None: store.get(key, default)
    repo.save_global_setting.side_effect = lambda key, value: store.__setitem__(key, value)
    return repo


def _config(**metadata) -> WorkspaceConfig:
    base = WorkspaceConfig()
    return replace(base, metadata=replace(base.metadata, **metadata))


@pytest.mark.parametrize(
    ("stored", "numbers"),
    [
        ("", ()),
        ("A-0123", ("A-0123",)),
        ("A-0123 / A-0124", ("A-0123", "A-0124")),
        ("  A-0123  /  ", ("A-0123",)),
        (" / A-0124", ("A-0124",)),
        ("2024/12", ("2024/12",)),
        ("A / B / C", ("A", "B")),
    ],
)
def test_split_archive_sheets_drops_blanks_and_keeps_two(stored, numbers):
    assert split_archive_sheets(stored) == numbers


@pytest.mark.parametrize(
    ("typed", "stored"),
    [
        (("", ""), ""),
        (("A-0123", ""), "A-0123"),
        (("", "A-0124"), "A-0124"),
        ((" A-0123 ", " A-0124 "), "A-0123 / A-0124"),
        (("A / B", "C"), "A / B"),
        (("A", "B", "C"), "A / B"),
    ],
)
def test_join_archive_sheets_drops_blanks_and_keeps_two(typed, stored):
    assert join_archive_sheets(*typed) == stored


def test_a_joined_value_splits_back_to_its_numbers():
    assert split_archive_sheets(join_archive_sheets("A-0123", "A-0124")) == ("A-0123", "A-0124")


def test_the_fields_round_trip_through_the_flat_config():
    config = _config(archive_sheet="A-0123 / A-0124", roll_note="Lisbon, spring", frame_note="Tram 28 at dusk")

    flat = config.to_dict()
    restored = WorkspaceConfig.from_flat_dict(dict(flat))

    assert (flat["archive_sheet"], flat["roll_note"], flat["frame_note"]) == ("A-0123 / A-0124", "Lisbon, spring", "Tram 28 at dusk")
    assert restored.metadata == config.metadata


def test_the_new_field_names_are_unique_in_the_flat_namespace():
    config = WorkspaceConfig()
    owners = [
        section
        for section in ("process", "exposure", "flatfield", "rgbscan", "stitch", "hdr", "geometry", "lab", "retouch", "altproc", "toning")
        for name in ("archive_sheet", "roll_note", "frame_note")
        if hasattr(getattr(config, section), name)
    ]
    assert owners == []


def test_the_archive_card_holds_the_sheet_and_the_roll_note_only():
    assert rolls.ROLL_DEFAULT_FIELDS["metadata_archive"] == ("metadata", ARCHIVE_FIELDS)
    assert ARCHIVE_FIELDS == ("archive_sheet", "roll_note")
    assert "metadata_archive" in AppController.METADATA_CARDS and "metadata_archive" in AppController._ROLL_CARDS
    assert ROLL_CARD_LABELS["metadata_archive"] == "Archive and Notes"
    every = {name for _section, names in rolls.ROLL_DEFAULT_FIELDS.values() for name in names}
    assert "frame_note" not in every


def test_the_catalog_lists_the_roll_fields_and_not_the_frame_note():
    rows = {row.label: row.fields for title, rows in CATALOG if title == "Metadata" for row in rows}
    assert rows["Archive Sheet"] == ("archive_sheet",) and rows["Roll Note"] == ("roll_note",)
    assert "frame_note" not in {name for fields in rows.values() for name in fields}
    assert {row.label for row in roll_card_rows("metadata_archive")} == {"Archive Sheet", "Roll Note"}


def test_a_roll_default_reaches_an_unlocked_frame():
    repo = _repo()
    roll_id = rolls.create_virtual_roll(repo, "Lisbon", [])
    rolls.set_roll_defaults(repo, roll_id, archive_sheet="A-0123", roll_note="Lisbon, spring")

    resolved = rolls.resolve_roll_config(repo, roll_id, "h1", _config(frame_note="Tram 28"))

    assert (resolved.metadata.archive_sheet, resolved.metadata.roll_note) == ("A-0123", "Lisbon, spring")
    assert resolved.metadata.frame_note == "Tram 28", "the frame note is the frame's own"


def test_a_frame_locked_on_the_card_keeps_its_own_sheet_and_note():
    repo = _repo()
    roll_id = rolls.create_virtual_roll(repo, "Lisbon", [])
    rolls.set_roll_defaults(repo, roll_id, archive_sheet="A-0123", roll_note="Lisbon, spring")
    rolls.set_frame_override(repo, roll_id, "h1", "metadata_archive", locked=True)

    own = _config(archive_sheet="B-0001", roll_note="A stray frame")
    resolved = rolls.resolve_roll_config(repo, roll_id, "h1", own)

    assert resolved.metadata == own.metadata
    assert rolls.resolve_roll_config(repo, roll_id, "h2", own).metadata.archive_sheet == "A-0123"


def test_a_roll_never_holds_a_frame_note_for_its_frames():
    repo = _repo()
    roll_id = rolls.create_virtual_roll(repo, "Lisbon", [])
    rolls.set_roll_defaults(repo, roll_id, frame_note="not a roll fact")

    assert rolls.resolve_roll_config(repo, roll_id, "h1", WorkspaceConfig()).metadata.frame_note == ""


def test_a_typed_sheet_locks_the_card_and_the_rolls_value_unlocks_it():
    repo = _repo()
    roll_id = rolls.create_virtual_roll(repo, "Lisbon", [])
    rolls.set_roll_defaults(repo, roll_id, archive_sheet="A-0123", roll_note="")

    rolls.settle_card_lock(repo, roll_id, "h1", "metadata_archive", {"archive_sheet": "B-0001", "roll_note": ""})
    assert rolls.frame_override_cards(repo, roll_id, "h1") == {"metadata_archive"}

    rolls.settle_card_lock(repo, roll_id, "h1", "metadata_archive", {"archive_sheet": "A-0123", "roll_note": ""})
    assert rolls.frame_override_cards(repo, roll_id, "h1") == set()


def test_the_payload_carries_the_sheet_and_both_notes():
    payload = build_metadata_payload(MetadataConfig(archive_sheet=" A-0123 ", roll_note="Lisbon, spring", frame_note="Tram 28"))

    assert payload.archive_sheet == "A-0123"
    assert payload.notes == "Lisbon, spring\nTram 28"
    assert ("Archive and Notes", [("Archive sheet", "A-0123"), ("Notes", "Lisbon, spring\nTram 28")]) in payload.to_preview_sections()


def test_the_payload_has_no_archive_rows_when_nothing_is_set():
    payload = build_metadata_payload(MetadataConfig())

    assert (payload.archive_sheet, payload.notes) == ("", "")
    assert "Archive and Notes" not in [title for title, _rows in payload.to_preview_sections()]


class TestArchiveSheetField:
    def test_one_sheet_shows_one_field_and_the_add_button(self, qapp):
        field = ArchiveSheetField()
        field.set_value("A-0123")

        assert field.first_edit.text() == "A-0123"
        assert not field.second_shown() and not field.add_btn.isHidden()
        assert field.value() == "A-0123"

    def test_two_sheets_show_both_fields(self, qapp):
        field = ArchiveSheetField()
        field.set_value("A-0123 / A-0124")

        assert (field.first_edit.text(), field.second_edit.text()) == ("A-0123", "A-0124")
        assert field.second_shown() and field.add_btn.isHidden()
        assert field.value() == "A-0123 / A-0124"

    def test_the_add_button_opens_the_second_field(self, qapp):
        field = ArchiveSheetField()
        field.set_value("A-0123")

        field.add_btn.click()
        QTest.keyClicks(field.second_edit, "A-0124")

        assert field.second_shown() and field.add_btn.isHidden()
        assert field.value() == "A-0123 / A-0124"

    def test_typing_reports_an_edit_and_loading_does_not(self, qapp):
        field = ArchiveSheetField()
        edits = []
        field.edited.connect(lambda: edits.append(1))

        field.set_value("A-0123 / A-0124")
        assert edits == []

        QTest.keyClicks(field.first_edit, "x")
        assert edits == [1]

    def test_an_opened_empty_field_stays_through_a_reload_until_it_is_collapsed(self, qapp):
        field = ArchiveSheetField()
        field.add_btn.click()

        field.set_value("A-0123")
        assert field.second_shown(), "a sync while the user is about to type keeps the field"

        field.collapse()
        assert not field.second_shown() and not field.add_btn.isHidden()

    def test_leaving_the_second_field_empty_closes_it(self, qapp):
        field = ArchiveSheetField()
        field.set_value("A-0123 / A-0124")

        field.second_edit.clear()
        field.second_edit.editingFinished.emit()

        assert not field.second_shown() and field.value() == "A-0123"

    def test_a_filled_second_field_survives_a_collapse(self, qapp):
        field = ArchiveSheetField()
        field.set_value("A-0123 / A-0124")

        field.collapse()

        assert field.second_shown()

    def test_the_add_button_has_a_tooltip_and_an_icon(self, qapp):
        field = ArchiveSheetField()

        assert field.add_btn.text() == "" and not field.add_btn.icon().isNull()
        assert "second archive sheet" in field.add_btn.toolTip()

    def test_the_fields_are_as_tall_as_a_combo_or_button(self, qapp):
        from negpy.desktop.view.styles.templates import default_button_height

        field = ArchiveSheetField()

        assert field.first_edit.height() == field.second_edit.height() == default_button_height()
