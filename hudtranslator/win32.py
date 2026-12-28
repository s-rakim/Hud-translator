"""The few Windows calls Qt doesn't cover. Everything here is a no-op elsewhere."""
from __future__ import annotations

import sys

from PySide6.QtCore import QAbstractNativeEventFilter, QObject, Signal

IS_WINDOWS = sys.platform == "win32"

if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
    _user32.SetWindowPos.argtypes = [
        wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.UINT]
    _user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
    _user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]

_WDA_EXCLUDEFROMCAPTURE = 0x11
_WM_HOTKEY = 0x0312
_MOD = {"ctrl": 0x2, "alt": 0x1, "shift": 0x4, "win": 0x8, "meta": 0x8}
_MOD_NOREPEAT = 0x4000
_HWND_TOPMOST = -1
_SWP_KEEP = 0x1 | 0x2 | 0x10 | 0x200  # no size, no move, no activate, no owner z-order

_NAMED_KEYS = {
    "space": 0x20, "tab": 0x09, "esc": 0x1B, "escape": 0x1B, "return": 0x0D, "enter": 0x0D,
    "backspace": 0x08, "ins": 0x2D, "insert": 0x2D, "del": 0x2E, "delete": 0x2E,
    "home": 0x24, "end": 0x23, "pgup": 0x21, "pgdown": 0x22,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "pause": 0x13,
}


def can_hide_from_capture() -> bool:
    """WDA_EXCLUDEFROMCAPTURE arrived in Windows 10 version 2004."""
    return IS_WINDOWS and sys.getwindowsversion().build >= 19041


def hide_from_capture(widget) -> bool:
    """Keeps a window visible to the user but out of every screen capture.

    Without this the OCR would read our own translations, and the glass would
    refract itself.
    """
    if not can_hide_from_capture():
        return False
    return bool(_user32.SetWindowDisplayAffinity(int(widget.winId()), _WDA_EXCLUDEFROMCAPTURE))


def raise_topmost(widget) -> None:
    """Games that go borderless put themselves on top, so we have to ask again."""
    if IS_WINDOWS:
        _user32.SetWindowPos(int(widget.winId()), _HWND_TOPMOST, 0, 0, 0, 0, _SWP_KEEP)


def animations_enabled() -> bool:
    if not IS_WINDOWS:
        return True
    value = wintypes.BOOL(True)
    _user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(value), 0)
    return bool(value.value)


def parse_hotkey(text: str) -> tuple[int, int] | None:
    """"Ctrl+Alt+R" to (modifiers, virtual key), or None if it can't be global."""
    parts = [p.strip().lower() for p in text.split("+")]
    if len(parts) < 2 or not all(parts):
        return None
    *mods, key = parts
    flags = 0
    for mod in mods:
        if mod not in _MOD:
            return None
        flags |= _MOD[mod]
    if len(key) == 1 and key.isascii() and key.isalnum():
        return flags, ord(key.upper())
    if key[0] == "f" and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        return flags, 0x6F + int(key[1:])
    if key in _NAMED_KEYS:
        return flags, _NAMED_KEYS[key]
    return None


class Hotkeys(QObject):
    """System-wide shortcuts through RegisterHotKey, which needs no keyboard hook."""

    pressed = Signal(str)

    def __init__(self, app) -> None:
        super().__init__()
        self._ids: dict[int, str] = {}
        self._filter = _HotkeyFilter(self)
        if IS_WINDOWS:
            app.installNativeEventFilter(self._filter)

    def bind(self, bindings: dict[str, str]) -> list[str]:
        """Replaces all shortcuts. Returns the ones that couldn't be registered."""
        self.release()
        failed = []
        for number, (action, text) in enumerate(bindings.items(), start=1):
            if not text:
                continue
            parsed = parse_hotkey(text)
            if parsed is None:
                failed.append(text)
            elif IS_WINDOWS:
                if _user32.RegisterHotKey(None, number, parsed[0] | _MOD_NOREPEAT, parsed[1]):
                    self._ids[number] = action
                else:
                    failed.append(text)
        return failed

    def release(self) -> None:
        for number in self._ids:
            _user32.UnregisterHotKey(None, number)
        self._ids.clear()

    def fire(self, number: int) -> None:
        if number in self._ids:
            self.pressed.emit(self._ids[number])


class _HotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self, owner: Hotkeys) -> None:
        super().__init__()
        self._owner = owner

    def nativeEventFilter(self, kind, message):
        if IS_WINDOWS and bytes(kind) == b"windows_generic_MSG":
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == _WM_HOTKEY:
                self._owner.fire(msg.wParam)
                return True, 0
        return False, 0
