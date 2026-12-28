from __future__ import annotations

import sys

import cv2
import mss
import numpy as np

from .layout import Rect

if sys.platform == "win32":
    import mss.windows.gdi
    # With this flag on, every grab makes the mouse cursor blink.
    mss.windows.gdi.CAPTUREBLT = 0


class Grabber:
    """Screen capture in physical pixels. Create it on the thread that uses it."""

    def __init__(self) -> None:
        self._mss = mss.MSS()

    def grab(self, rect: Rect) -> np.ndarray:
        """BGR pixels for rect. Parts that fall off the desktop repeat its edge."""
        desk = self._mss.monitors[0]
        left = max(rect.x, desk["left"])
        top = max(rect.y, desk["top"])
        right = min(rect.right, desk["left"] + desk["width"])
        bottom = min(rect.bottom, desk["top"] + desk["height"])
        if right <= left or bottom <= top:
            return np.zeros((rect.h, rect.w, 3), np.uint8)
        shot = self._mss.grab(
            {"left": left, "top": top, "width": right - left, "height": bottom - top})
        image = np.frombuffer(shot.bgra, np.uint8).reshape(shot.height, shot.width, 4)[:, :, :3]
        if (right - left, bottom - top) == (rect.w, rect.h):
            return np.ascontiguousarray(image)
        return cv2.copyMakeBorder(
            image, top - rect.y, rect.bottom - bottom, left - rect.x, rect.right - right,
            cv2.BORDER_REPLICATE)

    def close(self) -> None:
        self._mss.close()


def to_physical(x: float, y: float, w: float, h: float, origin: tuple[int, int], dpr: float) -> Rect:
    """Qt logical rect to desktop pixels.

    Qt keeps each screen's top-left at its native position and scales only the
    distance from it, so the origin is not multiplied.
    """
    left = round(origin[0] + (x - origin[0]) * dpr)
    top = round(origin[1] + (y - origin[1]) * dpr)
    return Rect(left, top, round(w * dpr), round(h * dpr))


def to_logical(rect: Rect, origin: tuple[int, int], dpr: float) -> tuple[float, float, float, float]:
    return (origin[0] + (rect.x - origin[0]) / dpr, origin[1] + (rect.y - origin[1]) / dpr,
            rect.w / dpr, rect.h / dpr)
