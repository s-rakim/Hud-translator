from __future__ import annotations

import os

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QAction, QFont, QIcon, QKeySequence
from PySide6.QtWidgets import (
    QGridLayout, QHBoxLayout, QKeySequenceEdit, QLabel, QLineEdit, QSlider, QVBoxLayout)

from .config import Config
from .translate import CloudBackend, TranslateError
from .widgets import (
    SHADOW, Combo, GlassButton, GlassWindow, Toggle, icon_pixmap, ink, sheet_style, ui_font)
from .win32 import parse_hotkey

FREE_HINT = "Leave this empty to use Google’s free endpoint. It needs no account, but Google limits how often you can ask."
ENV_HINT = "The GOOGLE_TRANSLATE_API_KEY environment variable is set and takes priority over this field."
INTERVALS = (("Fast, 4 times a second", 0.25), ("Balanced, twice a second", 0.5), ("Easy on the CPU, once a second", 1.0))
SHORTCUTS = (("select", "Select area"), ("live", "Pause or resume"), ("mode", "Switch display"), ("type", "Type a translation"), ("hide", "Hide or show the bar"))


class _KeyCheck(QRunnable):
    class Signals(QObject):
        done = Signal(str)

    def __init__(self, key: str) -> None:
        super().__init__()
        self.key, self.signals = key, self.Signals()

    def run(self) -> None:
        try:
            CloudBackend(self.key).translate(["hello"], "en", "es")
            message = "This key works."
        except TranslateError as exc:
            message = str(exc)
        self.signals.done.emit(message)


class Settings(GlassWindow):
    saved = Signal()

    def __init__(self, compositor, config: Config) -> None:
        super().__init__(compositor, radius=28, contrast=7, blur=16, focusable=True)
        self.setWindowTitle("HUD Translator settings")
        self.setFont(ui_font(14))
        self._config = config
        self._check: _KeyCheck | None = None
        self.setFixedWidth(480 + 2 * SHADOW)

        title = QLabel("Settings")
        title.setFont(ui_font(20, QFont.Weight.DemiBold))

        self.key = QLineEdit(config.api_key)
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setPlaceholderText("AIza…")
        self.key.textChanged.connect(self._key_edited)
        self.check_button = GlassButton(self, text="Check key")
        self.check_button.clicked.connect(self._check_key)
        self.key_hint = self._hint(ENV_HINT if os.environ.get("GOOGLE_TRANSLATE_API_KEY") else FREE_HINT)
        key_row = QHBoxLayout()
        key_row.addWidget(self.key, 1)
        key_row.addWidget(self.check_button)

        self.text_size = QSlider(Qt.Orientation.Horizontal)
        self.text_size.setRange(70, 160)
        self.text_size.setPageStep(10)
        self.text_size.setFixedHeight(28)
        self.text_size.setValue(round(config.text_scale * 100))
        self.text_size_value = QLabel()
        self.text_size_value.setFixedWidth(48)
        self.text_size_value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.text_size.valueChanged.connect(lambda v: self.text_size_value.setText(f"{v}%"))
        self.text_size_value.setText(f"{self.text_size.value()}%")
        size_row = QHBoxLayout()
        size_row.addWidget(self.text_size, 1)
        size_row.addWidget(self.text_size_value)

        self.interval = Combo(self)
        for text, seconds in INTERVALS:
            self.interval.addItem(text, seconds)
        nearest = min(range(len(INTERVALS)), key=lambda i: abs(INTERVALS[i][1] - config.interval))
        self.interval.setCurrentIndex(nearest)
        self.live_glass = Toggle(self, config.live_glass)

        self.shortcuts: dict[str, QKeySequenceEdit] = {}
        self.error = self._hint("")
        self.error.hide()

        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(10)
        grid.setColumnStretch(1, 1)
        row = 0
        for name, field in (("Text size", size_row), ("Check for new text", self.interval)):
            self._add(grid, row, name, field)
            row += 1
        self._add(grid, row, "Live refraction", self.live_glass)
        grid.setRowMinimumHeight(row + 1, 8)
        row += 2
        for action, name in SHORTCUTS:
            edit = QKeySequenceEdit(QKeySequence(config.hotkeys[action]))
            edit.setMaximumSequenceLength(1)
            edit.setFixedHeight(36)
            edit.setClearButtonEnabled(True)
            self.shortcuts[action] = edit
            self._add(grid, row, name, edit)
            row += 1

        cancel = GlassButton(self, text="Cancel")
        cancel.clicked.connect(self.close)
        save = GlassButton(self, text="Save settings", prominent=True)
        save.clicked.connect(self._save)
        buttons = QHBoxLayout()
        buttons.setSpacing(6)
        buttons.addStretch(1)
        buttons.addWidget(cancel)
        buttons.addWidget(save)

        key_label = QLabel("Google Cloud API key")
        key_label.setBuddy(self.key)
        column = QVBoxLayout(self)
        column.setContentsMargins(26, 22, 26, 20)
        column.setSpacing(8)
        column.addWidget(title)
        column.addSpacing(8)
        column.addWidget(key_label)
        column.addLayout(key_row)
        column.addWidget(self.key_hint)
        column.addSpacing(12)
        column.addLayout(grid)
        column.addSpacing(8)
        column.addWidget(self.error)
        column.addLayout(buttons)

        self.tone_changed.connect(self._tint)
        self._tint(False)
        self._key_edited()

    def _tint(self, light: bool) -> None:
        self.setStyleSheet(sheet_style(light))
        # Qt's own clear icon is dark grey, which disappears on dark glass.
        icon = QIcon(icon_pixmap("x", 16, self.devicePixelRatioF(), ink(light).rgba()))
        for edit in self.shortcuts.values():
            for action in edit.findChildren(QAction, "_q_qlineeditclearaction"):
                action.setIcon(icon)

    @staticmethod
    def _hint(text: str) -> QLabel:
        label = QLabel(text)
        label.setProperty("role", "hint")
        label.setFont(ui_font(13))
        label.setWordWrap(True)
        return label

    @staticmethod
    def _add(grid: QGridLayout, row: int, name: str, field) -> None:
        label = QLabel(name)
        grid.addWidget(label, row, 0)
        if isinstance(field, QHBoxLayout):
            grid.addLayout(field, row, 1)
            field = field.itemAt(0).widget()
        elif isinstance(field, Toggle):
            grid.addWidget(field, row, 1, Qt.AlignmentFlag.AlignLeft)
        else:
            grid.addWidget(field, row, 1)
        label.setBuddy(field)
        field.setAccessibleName(name)

    def _key_edited(self) -> None:
        self.check_button.setEnabled(bool(self.key.text().strip()))

    def _check_key(self) -> None:
        self.check_button.setEnabled(False)
        self.key_hint.setText("Asking Google…")
        self._check = _KeyCheck(self.key.text().strip())
        self._check.signals.done.connect(self._checked)
        QThreadPool.globalInstance().start(self._check)

    def _checked(self, message: str) -> None:
        self.key_hint.setText(message)
        self._key_edited()

    def _save(self) -> None:
        hotkeys = {}
        for action, name in SHORTCUTS:
            text = self.shortcuts[action].keySequence().toString(QKeySequence.SequenceFormat.PortableText)
            if text and parse_hotkey(text) is None:
                return self._complain(f"“{name}” needs Ctrl, Alt, Shift or Win plus one other key.")
            if text and text in hotkeys.values():
                return self._complain(f"{text} is used twice. Give “{name}” a different shortcut.")
            hotkeys[action] = text
        self._config.api_key = self.key.text().strip()
        self._config.text_scale = self.text_size.value() / 100
        self._config.interval = self.interval.currentData()
        self._config.live_glass = self.live_glass.isChecked()
        self._config.hotkeys = hotkeys
        self.saved.emit()
        self.close()

    def _complain(self, text: str) -> None:
        self.error.setText(text)
        self.error.show()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(event)
