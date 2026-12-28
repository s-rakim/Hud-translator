"""Checks on Windows that the composer types into another program.

Uses the real shortcut, real key events and a second process as the target.
"""
import ctypes
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

root = Path(__file__).parents[1]
sys.path.insert(0, str(root))
work = Path(tempfile.mkdtemp())
os.environ["LOCALAPPDATA"] = str(work)

from PySide6.QtWidgets import QApplication

from hudtranslator.app import HudTranslator
from hudtranslator.config import Config

user32 = ctypes.WinDLL("user32")
CTRL, ALT, ENTER, ESC = 0x11, 0x12, 0x0D, 0x1B
KNOWN = {"where is the key?": "鍵はどこですか？", "good game": "お疲れ様", "wait for me": "待って"}
failures = []


class Dictionary:
    name = "web"

    def translate(self, texts, source, target):
        time.sleep(0.15)
        return [KNOWN.get(t, f"[{t}]") for t in texts]


def check(name, passed, detail=""):
    print(("ok    " if passed else "FAIL  ") + name, detail, flush=True)
    if not passed:
        failures.append(name)


def pump(seconds, until=None):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        if until and until():
            return True
        time.sleep(0.005)
    return False


def press(*keys, hold=0.0):
    for key in keys:
        user32.keybd_event(key, 0, 0, 0)
    pump(hold)
    for key in reversed(keys):
        user32.keybd_event(key, 0, 2, 0)


def compose(text):
    press(CTRL, ALT, ord("K"))
    opened = pump(3, until=hud.composer.isActiveWindow)
    pump(0.2)
    hud.composer.field.setText(text)
    return opened and hud.composer.isActiveWindow()


class Target:
    def __init__(self, title, *place):
        self.title, self.log = title, work / f"{title}.txt"
        self.process = subprocess.Popen([
            sys.executable, str(root / "tools/typing_target.py"), str(self.log), title, *map(str, place)])
        pump(8, until=self.focused)

    def focused(self):
        window = hud.composer.typist.foreground()
        return window is not None and window.title == self.title

    def text(self):
        """The latest state of the box."""
        lines = self.log.read_text("utf-8").splitlines() if self.log.exists() else []
        return lines[-1] if lines else ""


app = QApplication(sys.argv)
app.setQuitOnLastWindowClosed(False)
hud = HudTranslator(app, Config(source="ja"), backend=Dictionary())
hud.start()
pump(0.5)
chat = notes = None
try:
    chat = Target("Chat", 100, 400, 400, 40)
    check("the target program has focus", chat.focused())

    check("shortcut opens the composer with focus", compose("where is the key?"))
    check("composer names the window", "Chat" in hud.composer.where.text(), hud.composer.where.text())
    check("translation previews while typing", pump(3, until=lambda: hud.composer.preview.text() == KNOWN["where is the key?"]))
    press(ENTER)
    check("Enter types the translation into the program",
          pump(4, until=lambda: chat.text() == KNOWN["where is the key?"]), repr(chat.text()))
    pump(0.6)
    check("nothing was sent", not chat.text().endswith("<enter>"))
    check("focus is back and the composer is gone", chat.focused() and not hud.composer.isVisible())

    compose("good game")
    press(CTRL, ENTER, hold=0.6)  # held down, as a slow finger would
    check("Ctrl+Enter also sends",
          pump(4, until=lambda: chat.text() == KNOWN["where is the key?"] + KNOWN["good game"] + "<enter>"),
          repr(chat.text()))

    compose("wait for me")
    notes = Target("Notes", 100, 520, 400, 40)
    check("clicking another window makes it the target",
          pump(2, until=lambda: "Notes" in hud.composer.where.text()), hud.composer.where.text())
    hud.toggle_composer()
    pump(3, until=hud.composer.isActiveWindow)
    check("the draft is still there", hud.composer.field.text() == "wait for me")
    press(ENTER)
    pump(4, until=lambda: notes.text() == KNOWN["wait for me"])
    pump(0.6)  # long enough to catch an Enter that shouldn't be there
    check("text goes to the new target only, without sending",
          notes.text() == KNOWN["wait for me"] and KNOWN["wait for me"] not in chat.text(), repr(notes.text()))

    compose("wait for me")
    pump(1, until=lambda: hud.composer.preview.text() == KNOWN["wait for me"])
    gone = hud.composer._window
    notes.process.kill()
    notes.process.wait()
    pump(0.3)
    hud.composer._aim(gone)
    hud.composer._take_focus()
    press(ENTER)
    check("a vanished window falls back to the clipboard",
          pump(5, until=lambda: app.clipboard().text() == KNOWN["wait for me"]), hud.notice._text)
finally:
    for target in (chat, notes):
        if target:
            target.process.kill()
    hud.quit()
print("failed: " + ", ".join(failures) if failures else "all checks passed", flush=True)
sys.exit(bool(failures))
