"""Background thread that keeps every piece of glass in step with the screen."""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

import numpy as np
from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QImage

from .capture import Grabber
from .glass import Pane, Tone, render, render_still
from .layout import Rect

FAST = 1 / 30
IDLE = 1 / 8
IDLE_AFTER = 1.0
# Above this many pixels, panes are captured one by one instead of together.
MAX_SHARED_GRAB = 1_500_000


@dataclass(frozen=True)
class Placed:
    key: object
    x: int
    y: int
    pane: Pane

    @property
    def area(self) -> Rect:
        b = self.pane.bleed
        return Rect(self.x - b, self.y - b, self.pane.w + 2 * b, self.pane.h + 2 * b)


@dataclass
class _View:
    placed: list[Placed]
    interval: float
    due: float = 0.0
    tones: dict[object, Tone] = field(default_factory=dict)
    seen: dict[object, tuple] = field(default_factory=dict)


class Compositor(QThread):
    # view, pane key, premultiplied image, is the glass light
    painted = Signal(object, object, QImage, bool)

    def __init__(self, live: bool, grabber=Grabber, parent=None) -> None:
        super().__init__(parent)
        self._live = live
        self._grabber = grabber
        self._views: dict[object, _View] = {}
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stopping = False

    def place(self, view: object, placed: list[Placed], fps: int = 30) -> None:
        with self._lock:
            old = self._views.get(view)
            if old is None:
                self._views[view] = _View(placed, 1 / fps)
            else:
                keys = {p.key for p in placed}
                old.placed, old.due = placed, 0.0
                old.tones = {k: t for k, t in old.tones.items() if k in keys}
                old.seen = {k: s for k, s in old.seen.items() if k in keys}
        self._wake.set()

    def remove(self, view: object) -> None:
        with self._lock:
            self._views.pop(view, None)

    def set_live(self, live: bool) -> None:
        with self._lock:
            self._live = live
            for view in self._views.values():
                view.seen, view.due = {}, 0.0
        self._wake.set()

    def stop(self) -> None:
        self._stopping = True
        self._wake.set()
        self.wait()

    def run(self) -> None:
        grabber = self._grabber()
        last_change = time.monotonic()
        while not self._stopping:
            now = time.monotonic()
            with self._lock:
                live = self._live
                work = [(k, v, list(v.placed)) for k, v in self._views.items() if v.due <= now]
            for key, view, placed in work:
                if self._draw(grabber, key, view, placed, live):
                    last_change = now
                if view.placed == placed:
                    view.due = now + view.interval
            pause = FAST if now - last_change < IDLE_AFTER else IDLE
            if not live:
                pause = 1.0
            self._wake.wait(max(0.004, pause - (time.monotonic() - now)))
            self._wake.clear()
        grabber.close()

    def _draw(self, grabber, key, view: _View, placed: list[Placed], live: bool) -> bool:
        changed = False
        shared = None
        if live and len(placed) > 1:
            x, y = min(p.area.x for p in placed), min(p.area.y for p in placed)
            right, bottom = max(p.area.right for p in placed), max(p.area.bottom for p in placed)
            whole = Rect(x, y, right - x, bottom - y)
            if whole.w * whole.h <= MAX_SHARED_GRAB:
                shared = (whole, grabber.grab(whole))
        for item in placed:
            if not live:
                if view.seen.get(item.key) == (item.pane,):
                    continue
                view.seen[item.key] = (item.pane,)
                self._emit(key, item, render_still(item.pane), False)
                continue
            area = item.area
            if shared:
                whole, image = shared
                top, left = area.y - whole.y, area.x - whole.x
                backdrop = np.ascontiguousarray(image[top:top + area.h, left:left + area.w])
            else:
                backdrop = grabber.grab(area)
            before = view.seen.get(item.key)
            if before and before[0] == item.pane and np.array_equal(before[1], backdrop):
                # Same picture. Only keep going while the tint is still easing.
                if before[2]:
                    continue
            tone = view.tones.setdefault(item.key, Tone())
            strength = tone.strength
            image = render(backdrop, item.pane, tone)
            settled = strength is not None and abs(strength - tone.strength) < 0.004
            view.seen[item.key] = (item.pane, backdrop, settled)
            self._emit(key, item, image, tone.light)
            changed = True
        return changed

    def _emit(self, key, item: Placed, bgra: np.ndarray, light: bool) -> None:
        h, w = bgra.shape[:2]
        image = QImage(bgra.data, w, h, w * 4, QImage.Format.Format_ARGB32_Premultiplied).copy()
        self.painted.emit(key, item.key, image, light)
