"""Drives the real app on a real Windows desktop, with real mouse and key input.

Covers what the offscreen tests can't: capture exclusion, global shortcuts,
click-through and the layered windows. Leaves screenshots in the folder given
as the first argument.
"""
import ctypes
import os
import subprocess
import sys
import tempfile
import time
from ctypes import wintypes
from pathlib import Path

root = Path(__file__).parents[1]
sys.path.insert(0, str(root))
os.environ["LOCALAPPDATA"] = tempfile.mkdtemp()

import cv2
import numpy as np
from PySide6.QtWidgets import QApplication

from hudtranslator import win32
from hudtranslator.app import HudTranslator
from hudtranslator.capture import Grabber
from hudtranslator.config import Config
from hudtranslator.layout import Rect
from hudtranslator.translate import TranslateError, WebBackend
from tools.demo_scene import MENU, STORY

user32 = ctypes.WinDLL("user32")
user32.WindowFromPoint.argtypes = [wintypes.POINT]
user32.WindowFromPoint.restype = wintypes.HWND
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetAncestor.restype = wintypes.HWND
user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]

out = Path(sys.argv[1] if len(sys.argv) > 1 else "shots")
out.mkdir(parents=True, exist_ok=True)
failures = []


def check(name: str, passed: bool, detail="") -> None:
    print(("ok    " if passed else "FAIL  ") + name, detail, flush=True)
    if not passed:
        failures.append(name)


def pump(seconds: float, until=None) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        if until and until():
            return True
        time.sleep(0.005)
    return False


class Canned:
    """Used when Google blocks the build machine, so the rest can still be checked."""
    name = "web"
    known = dict(zip((*MENU, "".join(STORY)), (
        "New game", "Continue", "Settings",
        "Once upon a time, a hero lived in a small village. One day, monsters came from the northern forest.")))

    def translate(self, texts, source, target):
        return [self.known.get(t, t) for t in texts]


def pick_backend():
    try:
        web = WebBackend()
        print("live  Google said:", web.translate([*MENU, "".join(STORY)], "auto", "en"), flush=True)
        return web
    except TranslateError as exc:
        print("skip  live Google call:", exc, flush=True)
        return Canned()


def scene_is_up() -> bool:
    """The menu panel fills its corner and the sky is above it, not some other window."""
    panel = grabber.grab(Rect(64, 134, 290, 14)).reshape(-1, 3).astype(int)
    sky = grabber.grab(Rect(64, 4, 290, 14)).reshape(-1, 3).astype(int)
    return bool((abs(panel - (0xE4, 0xEF, 0xF3)) < 4).all() and (abs(sky - (0x5E, 0x36, 0x24)) < 14).all())


def mouse(x: int, y: int, flags: int = 0) -> None:
    user32.SetCursorPos(x, y)
    if flags:
        user32.mouse_event(flags, 0, 0, 0, 0)
    pump(0.08)


def press(*keys: int) -> None:
    for key in keys:
        user32.keybd_event(key, 0, 0, 0)
    for key in reversed(keys):
        user32.keybd_event(key, 0, 2, 0)


def windows():
    return [w for w in (hud.overlay, hud.captions, hud.notice, hud.bar, hud.settings) if w and w.isVisible()]


def photograph(name: str) -> None:
    """Lets the app's windows into the capture for one picture."""
    pump(0.6)
    hud.compositor.stop()
    for window in windows():
        user32.SetWindowDisplayAffinity(int(window.winId()), 0)
    pump(0.3)
    cv2.imwrite(str(out / name), grabber.grab(full))
    for window in windows():
        win32.hide_from_capture(window)
    pump(0.2)
    hud.compositor._stopping = False
    hud.compositor.start()


app = QApplication(sys.argv)
app.setQuitOnLastWindowClosed(False)
print("windows build", sys.getwindowsversion().build, "screen", app.primaryScreen().geometry(),
      "scale", app.primaryScreen().devicePixelRatio(), flush=True)
scene = subprocess.Popen([sys.executable, str(root / "tools/demo_scene.py")])
grabber = Grabber()
geometry = app.primaryScreen().geometry()
full = Rect(0, 0, geometry.width(), geometry.height())
hud = None
try:
    if not pump(30, until=scene_is_up):
        sys.exit("the demo scene never appeared")
    pump(0.5)
    before = grabber.grab(full)
    cv2.imwrite(str(out / "0-original.png"), before)

    hud = HudTranslator(app, Config(), backend=pick_backend())
    check("windows can be left out of captures", hud.sees_behind)
    hud.start()
    pump(1)
    photograph("1-bar.png")

    press(0x11, 0x12, ord("R"))
    check("Ctrl+Alt+R opens the selector", pump(3, until=lambda: hud.selector.active))
    pump(0.4)
    x, y, right, bottom = 40, 110, full.w - 40, full.h - 60
    mouse(x, y, 0x2)
    mouse(400, 400)
    mouse(right, bottom)
    mouse(right, bottom, 0x4)
    check("dragging picks an area", pump(3, until=lambda: hud.region is not None), hud.region)
    mouse(full.w // 2, full.h - 20)

    started = time.monotonic()
    pump(30, until=lambda: len(hud.blocks) >= 4)
    check("text is read and translated", len(hud.blocks) == 4, [(b.text, b.translation) for b in hud.blocks])
    print(f"      first result after {time.monotonic() - started:.1f}s", flush=True)
    check("glass is drawn on every plate", pump(5, until=lambda: hud.overlay._plates and all(
        p.image is not None and p.opacity == 1 for p in hud.overlay._plates.values())))

    after = grabber.grab(full)
    changed = int((cv2.absdiff(before, after).max(axis=2) > 8).sum())
    check("captures don't contain the overlay", changed < 400, f"{changed} px differ")

    plate = next(iter(hud.overlay._plates.values())).fit.rect.center()
    spot = wintypes.POINT(int(hud.overlay.x() + plate.x()), int(hud.overlay.y() + plate.y()))
    under = user32.GetAncestor(user32.WindowFromPoint(spot), 2)
    check("clicks pass through the plates", under != int(hud.overlay.winId()))
    photograph("2-in-place.png")

    press(0x11, 0x12, ord("D"))
    check("Ctrl+Alt+D switches to captions", pump(3, until=lambda: hud.captions.isVisible()))
    photograph("3-captions.png")
    press(0x11, 0x12, ord("D"))
    pump(0.5)
    press(0x11, 0x12, ord("T"))
    check("Ctrl+Alt+T pauses", pump(3, until=lambda: not hud.live and not hud.overlay._plates))
    hud.open_settings()
    pump(0.5)
    photograph("4-settings.png")
    hud.settings.close()

    cpu, wall = time.process_time(), time.monotonic()
    hud.toggle_live()
    pump(5)
    print(f"      steady screen uses {100 * (time.process_time() - cpu) / (time.monotonic() - wall):.0f}%"
          " of one core, first read included", flush=True)
finally:
    if hud:
        hud.quit()
    scene.kill()
print("failed: " + ", ".join(failures) if failures else "all checks passed", flush=True)
sys.exit(bool(failures))
