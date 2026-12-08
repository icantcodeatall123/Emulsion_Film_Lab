"""The Toning card on its own: no other card grays or hides a toner."""

from dataclasses import replace
from unittest.mock import MagicMock

from negpy.desktop.session import AppState
from negpy.desktop.view.sidebar.toning import ToningSidebar
from negpy.features.process.models import ProcessMode


def _sidebar(mode: ProcessMode) -> ToningSidebar:
    controller = MagicMock()
    controller.state = AppState()
    cfg = controller.state.config
    controller.state.config = replace(cfg, process=replace(cfg.process, process_mode=mode))
    sidebar = ToningSidebar(controller)
    sidebar.sync_ui()
    return sidebar


def _toners(sidebar: ToningSidebar) -> tuple:
    return (
        sidebar.selenium_slider,
        sidebar.sepia_slider,
        sidebar.gold_slider,
        sidebar.blue_slider,
        sidebar.copper_slider,
        sidebar.vanadium_slider,
    )


def test_every_toner_is_live_on_a_bw_frame(qapp):
    sidebar = _sidebar(ProcessMode.BW)

    assert all(slider.isVisibleTo(sidebar) and slider.isEnabled() for slider in _toners(sidebar))
    assert not hasattr(sidebar, "alt_process_hint")


def test_a_color_frame_keeps_split_toning_alone(qapp):
    sidebar = _sidebar(ProcessMode.C41)

    assert not any(slider.isVisibleTo(sidebar) for slider in _toners(sidebar))
    assert sidebar.shadow_str_slider.isVisibleTo(sidebar) and sidebar.shadow_str_slider.isEnabled()


def test_a_toner_writes_the_toning_section(qapp):
    sidebar = _sidebar(ProcessMode.BW)
    written = []
    sidebar.update_config_section = lambda section, **kw: written.append((section, kw))

    sidebar.sepia_slider.valueCommitted.emit(0.5)

    assert written == [("toning", {"persist": True, "readback_metrics": True, "sepia_strength": 0.5})]
