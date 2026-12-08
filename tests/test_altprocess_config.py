"""A saved alternative process (lith, cyanotype, Sabattier) loads as a plain print: no card sets one."""

import logging
from dataclasses import replace

import pytest

from negpy.domain.models import WorkspaceConfig
from negpy.features.altprocess.models import AltProcess, AltProcessConfig, Sensitizer
from negpy.features.process.models import ProcessMode
from negpy.infrastructure.storage.repository import StorageRepository


def _saved(process: AltProcess) -> WorkspaceConfig:
    """A B&W edit that a version with the Alternative Processes card saved with *process* on."""
    base = WorkspaceConfig()
    return replace(
        base,
        process=replace(base.process, process_mode=ProcessMode.BW),
        exposure=replace(base.exposure, density=1.5),
        altproc=replace(
            base.altproc,
            alt_process=process,
            lith_snatch=0.8,
            cyano_sensitizer=Sensitizer.NEW,
            cyano_scale=2.4,
            sabattier_strength=1.8,
        ),
    )


def test_off_by_default():
    assert WorkspaceConfig().altproc.alt_process == AltProcess.NONE


@pytest.mark.parametrize("process", [AltProcess.LITH, AltProcess.CYANOTYPE, AltProcess.SABATTIER])
def test_a_saved_process_loads_off_with_every_setting_at_its_default(process):
    loaded = WorkspaceConfig.from_flat_dict(_saved(process).to_dict())

    assert loaded.altproc == AltProcessConfig()
    assert loaded.exposure.density == 1.5 and loaded.process.process_mode == ProcessMode.BW


def test_a_saved_edit_in_the_database_loads_off(tmp_path):
    repo = StorageRepository(str(tmp_path / "edits.db"), str(tmp_path / "settings.db"))
    repo.initialize()
    repo.save_file_settings("h1", _saved(AltProcess.LITH))

    loaded = repo.load_file_settings("h1")

    assert loaded is not None and loaded.altproc.alt_process == AltProcess.NONE


def test_a_legacy_lith_toggle_loads_off():
    assert WorkspaceConfig.from_flat_dict({"lith_enabled": True, "lith_snatch": 0.8}).altproc == AltProcessConfig()


def test_the_dropped_keys_raise_no_unknown_key_warning(caplog):
    with caplog.at_level(logging.WARNING, logger="negpy.domain.models"):
        WorkspaceConfig.from_flat_dict({"lith_enabled": True, **_saved(AltProcess.CYANOTYPE).to_dict()})
    assert "Dropping" not in caplog.text
