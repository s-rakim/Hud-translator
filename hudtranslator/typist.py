"""Types text into another program's window, the way a keyboard would."""
from __future__ import annotations

import ctypes
import os
import time
from dataclasses import dataclass

from PySide6.QtCore import QObject, QTimer, Signal

from .win32 import IS_WINDOWS

KEYUP, UNICODE = 0x2, 0x4
VK_RETURN, SCAN_RETURN = 0x0D, 0x1C
# Shift, Ctrl, Alt, both Win keys and Enter. If one is still down when typing
# starts, letters turn into shortcuts.
HELD_KEYS = (0x10, 0x11, 0x12, 0x5B, 0x5C, VK_RETURN)
SHELL_WINDOWS = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}

TICK_MS = 12
UNITS_PER_TICK = 12
FOCUS_TIMEOUT = 2.0


class _KeyboardInput(ctypes.Structure):
    _fields_ = [("vk", ctypes.c_uint16), ("scan", ctypes.c_uint16), ("flags", ctypes.c_uint32),
                ("time", ctypes.c_uint32), ("extra", ctypes.c_size_t)]


class _MouseInput(ctypes.Structure):  # only here because it sets the union's size
    _fields_ = [("dx", ctypes.c_int32), ("dy", ctypes.c_int32), ("data", ctypes.c_uint32),
                ("flags", ctypes.c_uint32), ("time", ctypes.c_uint32), ("extra", ctypes.c_size_t)]


class _Payload(ctypes.Union):
    _fields_ = [("keyboard", _KeyboardInput), ("mouse", _MouseInput)]


class Input(ctypes.Structure):
    _fields_ = [("type", ctypes.c_uint32), ("payload", _Payload)]


def _key(vk: int, scan: int, flags: int) -> Input:
    return Input(1, _Payload(keyboard=_KeyboardInput(vk, scan, flags, 0, 0)))


def keystrokes(text: str) -> list[list[Input]]:
    """Press and release events per character. Emoji need two units, kept together."""
    out = []
    for char in text:
        raw = char.encode("utf-16-le", "surrogatepass")
        units = [int.from_bytes(raw[i:i + 2], "little") for i in range(0, len(raw), 2)]
        out.append([_key(0, unit, flags) for unit in units for flags in (UNICODE, UNICODE | KEYUP)])
    return out


@dataclass(frozen=True)
class Window:
    handle: int
    title: str


class Typist(QObject):
    """One job at a time. Emits finished(True) once every character has gone out."""

    finished = Signal(bool)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._timer = QTimer(self, interval=TICK_MS)
        self._timer.timeout.connect(self._tick)
        self._window: Window | None = None
        self._queue: list[list[Input]] = []
        self._enter = False
        self._started = 0.0
        self._typing = False
        if IS_WINDOWS:
            from ctypes import wintypes as w

            user32 = self._user32 = ctypes.WinDLL("user32")
            user32.GetForegroundWindow.restype = w.HWND
            user32.SetForegroundWindow.argtypes = [w.HWND]
            user32.IsWindow.argtypes = [w.HWND]
            user32.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
            user32.GetClassNameW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
            user32.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
            user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
            user32.GetAsyncKeyState.restype = ctypes.c_short
            user32.SendInput.argtypes = [ctypes.c_uint, ctypes.POINTER(Input), ctypes.c_int]

    def foreground(self) -> Window | None:
        """The window the user is working in, unless it's ours or the desktop."""
        if not IS_WINDOWS:
            return None
        handle = self._user32.GetForegroundWindow()
        if not handle:
            return None
        owner = ctypes.c_ulong()
        self._user32.GetWindowThreadProcessId(handle, ctypes.byref(owner))
        name = ctypes.create_unicode_buffer(256)
        self._user32.GetClassNameW(handle, name, 256)
        if owner.value == os.getpid() or name.value in SHELL_WINDOWS:
            return None
        title = ctypes.create_unicode_buffer(256)
        self._user32.GetWindowTextW(handle, title, 256)
        return Window(handle, title.value.strip())

    def ctrl_is_down(self) -> bool:
        """Asks the keyboard itself.

        The state Qt sees can be out of date when the last Ctrl was released
        over another window, and that would send a message nobody meant to send.
        """
        return not IS_WINDOWS or bool(self._user32.GetAsyncKeyState(0x11) & 0x8000)

    def activate(self, window: Window) -> bool:
        return bool(IS_WINDOWS and self._user32.IsWindow(window.handle)
                    and self._user32.SetForegroundWindow(window.handle))

    def type_into(self, window: Window, text: str, press_enter: bool) -> None:
        self._window = window
        self._queue = keystrokes(text)
        self._enter = press_enter
        self._typing = False
        self._started = time.monotonic()
        self.activate(window)
        self._timer.start()

    def _tick(self) -> None:
        focused = self._user32.GetForegroundWindow() == self._window.handle
        if not self._typing:
            held = any(self._user32.GetAsyncKeyState(key) & 0x8000 for key in HELD_KEYS)
            if focused and not held:
                self._typing = True
            elif time.monotonic() - self._started > FOCUS_TIMEOUT:
                self._finish(False)
            elif not focused:
                self.activate(self._window)
            return
        # Never spill the rest of a message into a window the user just switched to.
        if not focused:
            self._finish(False)
        elif self._queue:
            batch: list[Input] = []
            while self._queue and len(batch) < 2 * UNITS_PER_TICK:
                batch += self._queue.pop(0)
            if not self._send(batch):
                self._finish(False)
        elif self._enter:
            self._enter = False
            self._finish(self._send([_key(VK_RETURN, SCAN_RETURN, 0), _key(VK_RETURN, SCAN_RETURN, KEYUP)]))
        else:
            self._finish(True)

    def _send(self, events: list[Input]) -> bool:
        block = (Input * len(events))(*events)
        return self._user32.SendInput(len(events), block, ctypes.sizeof(Input)) == len(events)

    def _finish(self, ok: bool) -> None:
        self._timer.stop()
        self._queue = []
        self.finished.emit(ok)
