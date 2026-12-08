"""Prepare Roll's store: a prepared frame decodes and repairs to the same arrays as a cold one."""

from dataclasses import replace

import numpy as np
import pytest
import tifffile

from negpy.domain.models import WorkspaceConfig
from negpy.services.rendering import prepared_store as store_module
from negpy.services.rendering.image_processor import ImageProcessor
from negpy.services.rendering.prepared_store import PreparedStore, array_fingerprint
from negpy.services.rendering.preview_manager import PreviewManager


@pytest.fixture
def store(tmp_path, monkeypatch):
    s = PreparedStore(tmp_path / "prepared")
    monkeypatch.setattr(store_module, "_STORE", s)
    return s


def _dusty_scan(seed: int = 3) -> np.ndarray:
    rng = np.random.default_rng(seed)
    img = np.full((96, 128, 3), 0.45, np.float32) + rng.normal(0, 0.01, (96, 128, 3)).astype(np.float32)
    for y, x in ((20, 30), (60, 90), (40, 64)):
        img[y : y + 3, x : x + 3] = 0.02
    return np.clip(img, 0, 1)


def test_an_entry_round_trips_its_arrays_and_values(store):
    arrays = {"img": np.arange(12, dtype=np.float32).reshape(2, 2, 3), "mask": np.array([[True, False]])}
    assert store.put("repairs", "frame", ("k", 1), arrays, {"hairs": 0, "meta": {"cam": [1.0, 2.0], "space": None}})

    got = store.get("repairs", "frame", ("k", 1))

    assert got is not None
    assert np.array_equal(got[0]["img"], arrays["img"]) and got[0]["img"].dtype == np.float32
    assert np.array_equal(got[0]["mask"], arrays["mask"])
    assert got[1] == {"hairs": 0, "meta": {"cam": [1.0, 2.0], "space": None}}
    assert store.get("repairs", "frame", ("k", 2)) is None
    assert store.get("repairs", "other", ("k", 1)) is None


def test_a_value_that_is_not_plain_data_is_not_stored(store):
    assert not store.put("decode", "frame", "k", {}, {"lens": object()})
    assert not store.exists("decode", "frame", "k")


def test_the_oldest_entries_go_past_the_size_cap(tmp_path):
    s = PreparedStore(tmp_path, max_bytes=3_000)
    block = {"a": np.zeros(256, np.float32)}
    for i in range(4):
        assert s.put("decode", f"f{i}", i, block, {})
    assert s.size_bytes() <= 3_000
    assert not s.exists("decode", "f0", 0)
    assert s.exists("decode", "f3", 3)


def test_another_build_never_reads_the_entries(tmp_path, monkeypatch):
    s = PreparedStore(tmp_path)
    s.put("decode", "frame", "k", {"a": np.ones(3, np.float32)}, {})
    monkeypatch.setattr(store_module, "_store_version", lambda: "another build")
    assert PreparedStore(tmp_path).get("decode", "frame", "k") is None


def test_the_fingerprint_follows_every_byte():
    a = _dusty_scan()
    b = a.copy()
    b[95, 127, 2] += 1e-6
    assert array_fingerprint(a) == array_fingerprint(a.copy())
    assert array_fingerprint(a) != array_fingerprint(b)


def test_a_stored_decode_is_the_decode(store, tmp_path):
    path = tmp_path / "scan.tif"
    tifffile.imwrite(path, (_dusty_scan() * 65535).astype(np.uint16), photometric="rgb")
    kwargs = dict(use_camera_wb=False, file_hash="scan")
    cold, dims, meta = PreviewManager().load_linear_preview(str(path), "Adobe RGB", **kwargs)
    first = PreviewManager()
    first.load_linear_preview(str(path), "Adobe RGB", **kwargs)
    assert first.persist_linear_preview("Adobe RGB", **kwargs)

    warm, warm_dims, warm_meta = PreviewManager().load_linear_preview(str(path), "Adobe RGB", **kwargs)

    assert np.array_equal(cold, warm) and warm.dtype == cold.dtype
    assert warm_dims == tuple(dims)
    for name, value in meta.items():
        if name == "ir":
            continue
        assert np.array_equal(value, warm_meta[name]) if isinstance(value, np.ndarray) else value == warm_meta[name], name


def test_prepared_repairs_render_the_same_pixels(store):
    img = _dusty_scan()
    config = WorkspaceConfig()
    config = replace(config, retouch=replace(config.retouch, dust_remove=True))
    kwargs = dict(render_size_ref=128.0, prefer_gpu=False, readback_metrics=False, cache_stages=False)

    cold, cold_metrics = ImageProcessor(use_gpu=False).run_pipeline(img, config, "scan", **kwargs)
    preparer = ImageProcessor(use_gpu=False)
    preparer.store_repairs = True
    preparer.run_pipeline(img, config, "scan", repairs_only=True, **kwargs)
    assert store.has_owner("scan")
    warm, warm_metrics = ImageProcessor(use_gpu=False).run_pipeline(img.copy(), config, "scan", **kwargs)

    assert np.array_equal(cold, warm)
    for name in ("detected_dust_mask", "repair_fractions"):
        a, b = cold_metrics.get(name), warm_metrics.get(name)
        assert np.array_equal(a, b) if isinstance(a, np.ndarray) else a == b, name


def test_a_changed_setting_or_source_never_reads_stale_repairs(store):
    img = _dusty_scan()
    config = WorkspaceConfig()
    config = replace(config, retouch=replace(config.retouch, dust_remove=True))
    kwargs = dict(render_size_ref=128.0, prefer_gpu=False, readback_metrics=False, cache_stages=False)
    stronger = replace(config, retouch=replace(config.retouch, dust_threshold=config.retouch.dust_threshold * 0.5))
    cases = ((img, stronger), (_dusty_scan(seed=9), config))
    truths = [ImageProcessor(use_gpu=False).run_pipeline(source.copy(), settings, "scan", **kwargs)[0] for source, settings in cases]
    preparer = ImageProcessor(use_gpu=False)
    preparer.store_repairs = True
    preparer.run_pipeline(img, config, "scan", repairs_only=True, **kwargs)

    for (source, settings), truth in zip(cases, truths):
        warm, _ = ImageProcessor(use_gpu=False).run_pipeline(source.copy(), settings, "scan", **kwargs)
        assert np.array_equal(warm, truth)
