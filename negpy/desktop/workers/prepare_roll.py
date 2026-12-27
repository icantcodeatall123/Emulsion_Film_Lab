"""Prepare Roll: decode each plain frame of the Film Strip, detect its film and run its dust and IR
repairs ahead of a click, and store the results where the next open of that frame reads them."""

from __future__ import annotations

import threading
from dataclasses import dataclass

import negpy_core
from PyQt6.QtCore import QObject, pyqtSignal, pyqtSlot

from negpy.desktop.workers.render import PreviewLoadTask
from negpy.domain.models import WorkspaceConfig
from negpy.kernel.system.config import APP_CONFIG
from negpy.kernel.system.logging import get_logger
from negpy.services.rendering.image_processor import ImageProcessor
from negpy.services.rendering.lens import lens_decode_token
from negpy.services.rendering.prepared_store import prepared_store
from negpy.services.rendering.preview_manager import PreviewManager

logger = get_logger(__name__)


@dataclass(frozen=True)
class PrepareFrame:
    name: str
    # The decode the live load of this frame asks for, so the stored one is what it finds.
    load: PreviewLoadTask
    # The edit its render reads, with the source identity and slice cuts the render passes.
    config: WorkspaceConfig
    source_hash: str
    gain_slices: tuple


@dataclass(frozen=True)
class PrepareRollTask:
    frames: tuple[PrepareFrame, ...]
    generation: int


def detection_key(task: PreviewLoadTask) -> tuple:
    """What film detection reads: the decode itself, or with camera WB a neutral re-decode of the file."""
    return (
        task.use_camera_wb,
        task.full_resolution,
        task.positive_decode,
        str(task.demosaic),
        task.highlight_mode,
        task.bake_camera_wb,
        lens_decode_token(task.lens_corrections, task.lens_flatfield),
        task.half_slice,
        task.workspace_color_space,
        int(APP_CONFIG.preview_render_size),
    )


def stored_detection(task: PreviewLoadTask) -> tuple[str, bool | None] | None:
    """(mode, source is color film) Prepare Roll measured for this load, or None."""
    if not task.file_hash:
        return None
    hit = prepared_store().get("detect", task.file_hash, detection_key(task))
    if hit is None:
        return None
    values = hit[1]
    source_color = values.get("source_color")
    return str(values.get("mode") or ""), (None if source_color is None else bool(source_color))


class PrepareRollWorker(QObject):
    """Runs on its own thread in negpy_core's background pool, with its own decoder and CPU
    processor, so the live preview keeps most of the cores and its navigation cache."""

    progress = pyqtSignal(int, int, int, str)  # generation, done, total, name
    finished = pyqtSignal(int, int)  # generation, frames prepared
    cancelled = pyqtSignal(int)
    error = pyqtSignal(int, str)

    def __init__(self) -> None:
        super().__init__()
        self._preview = PreviewManager()
        self._processor = ImageProcessor(use_gpu=False)
        self._processor.store_repairs = True
        self._lock = threading.Lock()
        self._cancelled: set[int] = set()

    def cancel(self, generation: int) -> None:
        with self._lock:
            self._cancelled.add(int(generation))

    def _is_cancelled(self, generation: int) -> bool:
        with self._lock:
            return generation in self._cancelled

    @pyqtSlot(object)
    def process(self, task: PrepareRollTask) -> None:
        generation = int(task.generation)
        negpy_core.set_background_thread(True)
        prepared = 0
        total = len(task.frames)
        try:
            for done, frame in enumerate(task.frames, 1):
                if self._is_cancelled(generation):
                    self.cancelled.emit(generation)
                    return
                try:
                    self._prepare(frame)
                    prepared += 1
                except Exception:
                    logger.exception("Prepare Roll skipped %s", frame.load.file_path)
                finally:
                    self._preview.forget(frame.load.file_hash)
                    self._processor.cleanup(release_source_cache=True, collect=False)
                self.progress.emit(generation, done, total, frame.name)
            self.finished.emit(generation, prepared)
        except Exception as exc:
            logger.exception("Prepare Roll failed")
            self.error.emit(generation, str(exc))
        finally:
            with self._lock:
                self._cancelled.discard(generation)

    def _prepare(self, frame: PrepareFrame) -> None:
        load = frame.load
        decode = dict(
            use_camera_wb=load.use_camera_wb,
            file_hash=load.file_hash,
            half_slice=load.half_slice,
            demosaic=load.demosaic,
            positive_decode=load.positive_decode,
            highlight_mode=load.highlight_mode,
            bake_camera_wb=load.bake_camera_wb,
            lens_corrections=load.lens_corrections,
            lens_flatfield=load.lens_flatfield,
        )
        buffer, _dims, metadata = self._preview.load_linear_preview(load.file_path, load.workspace_color_space, **decode)
        self._preview.persist_linear_preview(load.workspace_color_space, **decode)
        if load.detect_source and stored_detection(load) is None:
            from negpy.features.process.logic import detect_process_and_source

            film = metadata.get("film")
            if film is None:
                scan = self._preview.decode_for_detection(load.file_path) if load.use_camera_wb else buffer
                film = None if scan is None else detect_process_and_source(scan)
            if film is not None:
                mode, source_color = film
                values = {"mode": str(mode), "source_color": None if source_color is None else bool(source_color)}
                prepared_store().put("detect", load.file_hash, detection_key(load), {}, values)
        self._processor.run_pipeline(
            buffer,
            frame.config,
            frame.source_hash,
            render_size_ref=float(APP_CONFIG.preview_render_size),
            prefer_gpu=False,
            readback_metrics=False,
            wants_uv_grid=False,
            cache_stages=False,
            ir_buffer=metadata.get("ir_preview"),
            detect_buffer=metadata.get("detect_preview"),
            gain_slices=frame.gain_slices,
            source_orientation=metadata.get("orientation", 1),
            repairs_only=True,
        )
