"""Watches the selected area: capture, wait for it to settle, read, translate."""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, replace

import cv2
import numpy as np
from PySide6.QtCore import QThread, Signal

from .capture import Grabber
from .languages import NAMES, SOURCES
from .layout import Block, Rect, group_lines, normalized, translatable
from .ocr import OcrUnavailable, Reader
from .translate import TranslateError, Translator, is_noop

log = logging.getLogger(__name__)

# Dialogue often types itself out. Reading waits until the picture holds still
# for one tick, but never longer than this, because video never holds still.
MAX_WAIT = 0.9
CELL = 8
CELL_CHANGED = 10
SCENE_CUT = 0.5
FIRST_BACKOFF = 5.0
MAX_BACKOFF = 120.0


@dataclass(frozen=True)
class Job:
    region: Rect | None = None
    live: bool = False
    source: str = "auto"
    target: str = "en"
    interval: float = 0.25
    translator: Translator | None = None
    # Tells a quick pause and resume apart from nothing having happened.
    serial: int = 0


def changed_cells(before: np.ndarray, after: np.ndarray) -> float:
    """Share of 8 px cells that differ. Small enough to notice a single letter."""
    if before.shape != after.shape:
        return 1.0
    diff = cv2.absdiff(before, after)
    h, w = diff.shape[:2]
    cells = cv2.resize(diff, (max(1, w // CELL), max(1, h // CELL)), interpolation=cv2.INTER_AREA)
    return float((cells > CELL_CHANGED).mean())


def steady(blocks: list[Block], previous: list[Block]) -> list[Block]:
    """Reuses the old position when a block only moved by OCR jitter."""
    out = []
    for block in blocks:
        for old in previous:
            slack = 0.35 * old.line_height
            if (normalized(old.text) == normalized(block.text)
                    and all(abs(a - b) <= slack for a, b in zip(old.box, block.box))):
                block = replace(block, text=old.text, box=old.box, line_height=old.line_height)
                break
        out.append(block)
    return out


class Pipeline(QThread):
    result = Signal(object, list)      # region, translated blocks
    status = Signal(str, str)          # "ok", "busy" or "problem", and a message

    def __init__(self, reader: Reader, grabber=Grabber, parent=None) -> None:
        super().__init__(parent)
        self._reader = reader
        self._grabber = grabber
        self._job = Job()
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stopping = False

    def update(self, **changes) -> None:
        with self._lock:
            self._job = replace(self._job, **changes, serial=self._job.serial + 1)
        self._wake.set()

    @property
    def job(self) -> Job:
        with self._lock:
            return self._job

    def stop(self) -> None:
        self._stopping = True
        self._wake.set()
        self.wait()

    def run(self) -> None:
        grabber = self._grabber()
        watch = _Watch(self, grabber)
        job = None
        while not self._stopping:
            latest = self.job
            if latest != job:
                watch.reset(latest, same_area=job is not None and job.region == latest.region)
                job = latest
            if job.live and job.region and job.translator:
                started = time.monotonic()
                try:
                    pause = watch.tick(started)
                except Exception:
                    log.exception("translation pass failed")
                    self.status.emit("problem", "Something went wrong while reading the screen. Trying again.")
                    pause = 2.0
                self._wake.wait(max(0.02, pause - (time.monotonic() - started)))
            else:
                self._wake.wait()
            self._wake.clear()
        grabber.close()


class _Watch:
    def __init__(self, pipeline: Pipeline, grabber) -> None:
        self.pipeline = pipeline
        self.grabber = grabber
        self.job = Job()
        self.frame: np.ndarray | None = None
        self.dirty_since: float | None = None
        self.shown: list[Block] = []
        self.announce = True  # the window side starts empty after every reset
        self.backoff = 0.0
        self.sleeping_until = 0.0

    def reset(self, job: Job, same_area: bool) -> None:
        self.job = job
        self.frame = None
        self.dirty_since = None
        self.backoff = self.sleeping_until = 0.0
        self.announce = True
        if not same_area:
            self.shown = []

    def tick(self, now: float) -> float:
        """One look at the screen. Returns how long to wait before the next."""
        if now < self.sleeping_until:
            return min(1.0, self.sleeping_until - now)
        frame = self.grabber.grab(self.job.region)
        first = self.frame is None
        change = 1.0 if first else changed_cells(self.frame, frame)
        self.frame = frame
        if first:
            self.dirty_since = now - MAX_WAIT
        elif change:
            if self.dirty_since is None:
                self.dirty_since = now
                if change > SCENE_CUT and self.shown:
                    self.shown = []
                    self.pipeline.result.emit(self.job.region, [])
        if self.dirty_since is None:
            return self.job.interval
        if change and now - self.dirty_since < MAX_WAIT:
            return self.job.interval
        self.dirty_since = None
        try:
            self._read(frame)
        except TranslateError as exc:
            self._back_off(exc)
        except OcrUnavailable as exc:
            self._back_off(TranslateError(str(exc)))
        return self.job.interval

    def _read(self, frame: np.ndarray) -> None:
        job, pipeline = self.job, self.pipeline
        pack = SOURCES[job.source]
        if not pipeline._reader.is_ready(pack):
            pipeline.status.emit("busy", "Starting the text reader…" if pack == "multi" else
                                 f"Getting the {NAMES[job.source]} text model. "
                                 "It downloads once, about 15\u00a0MB.")
            pipeline._reader.load(pack)
        lines = [line for line in pipeline._reader.read(frame) if translatable(line.text)]
        blocks = steady(group_lines(lines), self.shown)
        translations = job.translator.translate([b.text for b in blocks], job.source, job.target)
        for block, translation in zip(blocks, translations):
            block.translation = translation
        blocks = [b for b in blocks if not is_noop(b.text, b.translation)]
        # Settings may have changed while the request was out.
        if pipeline.job != job:
            return
        self.backoff = 0.0
        pipeline.status.emit("ok", "")
        if blocks != self.shown or self.announce:
            self.shown, self.announce = blocks, False
            pipeline.result.emit(job.region, blocks)

    def _back_off(self, exc: TranslateError) -> None:
        self.frame = None  # look again from scratch when we wake up
        if not exc.retry:
            self.sleeping_until = float("inf")
            self.pipeline.status.emit("problem", str(exc))
            return
        self.backoff = min(MAX_BACKOFF, self.backoff * 2 or FIRST_BACKOFF)
        self.sleeping_until = time.monotonic() + self.backoff
        hint = f" Trying again in {self.backoff:.0f}\u00a0s."
        if exc.limited and self.job.translator.backend.name == "web":
            hint += " An API key in Settings lifts the limit."
        self.pipeline.status.emit("problem", str(exc) + hint)
