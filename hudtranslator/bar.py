"""The control capsule, its message line, and the language picker."""
from __future__ import annotations

from PySide6.QtCore import QPoint, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QFontMetricsF, QGuiApplication, QPainter
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout

from .languages import AUTO, NAMES, SOURCES, source_codes, target_codes
from .widgets import (
    SHADOW, WARNING_ON_DARK, WARNING_ON_LIGHT, BeadSwitch, GlassButton, GlassWindow, icon_pixmap,
    ink, sheet_style, ui_font)


class Bar(GlassWindow):
    select_clicked = Signal()
    live_clicked = Signal()
    type_clicked = Signal()
    settings_clicked = Signal()
    hide_clicked = Signal()
    mode_changed = Signal(str)
    languages_changed = Signal(str, str)
    moved = Signal()

    def __init__(self, compositor, source: str, target: str, mode: str) -> None:
        super().__init__(compositor, radius=26)
        self.source, self.target = source, target
        self.setWindowTitle("HUD Translator")
        self._picker: LanguagePicker | None = None

        self.source_button = GlassButton(self, trailing="chevron-down")
        self.swap_button = GlassButton(self, "arrow-left-right")
        self.target_button = GlassButton(self, trailing="chevron-down")
        self.start_button = GlassButton(self, "scan-text", "Select area", prominent=True)
        self.select_button = GlassButton(self, "scan-text")
        self.live_button = GlassButton(self, "pause")
        self.mode_switch = BeadSwitch(self, [
            ("inplace", "languages", "Show translations over the original text"),
            ("captions", "captions", "Show translations as captions")])
        self.type_button = GlassButton(self, "keyboard")
        self.settings_button = GlassButton(self, "settings-2")
        self.hide_button = GlassButton(self, "x")

        row = QHBoxLayout(self)
        row.setContentsMargins(8, 8, 8, 8)
        row.setSpacing(2)
        for widget in (self.source_button, self.swap_button, self.target_button):
            row.addWidget(widget)
        row.addSpacing(10)
        for widget in (self.start_button, self.select_button, self.live_button):
            row.addWidget(widget)
        row.addSpacing(4)
        row.addWidget(self.mode_switch)
        row.addSpacing(10)
        row.addWidget(self.type_button)
        row.addWidget(self.settings_button)
        row.addWidget(self.hide_button)
        row.setSizeConstraint(QHBoxLayout.SizeConstraint.SetFixedSize)

        self.source_button.clicked.connect(lambda: self._pick(True))
        self.target_button.clicked.connect(lambda: self._pick(False))
        self.swap_button.clicked.connect(self._swap)
        self.start_button.clicked.connect(self.select_clicked)
        self.select_button.clicked.connect(self.select_clicked)
        self.live_button.clicked.connect(self.live_clicked)
        self.type_button.clicked.connect(self.type_clicked)
        self.settings_button.clicked.connect(self.settings_clicked)
        self.hide_button.clicked.connect(self.hide_clicked)
        self.mode_switch.changed.connect(self.mode_changed)
        self.mode_switch.set_value(mode)
        self._show_languages()
        self.set_state(has_area=False, live=False)

    def set_state(self, has_area: bool, live: bool) -> None:
        self.start_button.setVisible(not has_area)
        self.select_button.setVisible(has_area)
        self.live_button.setVisible(has_area)
        self.live_button.set_icon("pause" if live else "play")
        self._live = live
        self._tips()

    def set_hotkeys(self, hotkeys: dict[str, str]) -> None:
        self._hotkeys = hotkeys
        self._tips()

    def _tips(self) -> None:
        keys = getattr(self, "_hotkeys", {})

        def tip(text: str, action: str) -> str:
            return f"{text} ({keys[action]})" if keys.get(action) else text

        for button, text in (
            (self.source_button, "Language on screen"),
            (self.target_button, "Translate into"),
            (self.swap_button, "Swap languages"),
            (self.start_button, tip("Select the area to translate", "select")),
            (self.select_button, tip("Select another area", "select")),
            (self.live_button, tip("Pause translation" if self._live else "Resume translation", "live")),
            (self.type_button, tip("Type a translation into another window", "type")),
            (self.settings_button, "Settings"),
            (self.hide_button, tip("Hide the bar", "hide")),
        ):
            button.setToolTip(text)
            button.setAccessibleName(text)

    def _show_languages(self) -> None:
        self.source_button.set_label(NAMES[self.source])
        self.target_button.set_label(NAMES[self.target])
        self.swap_button.setEnabled(self.source != AUTO and self.target in SOURCES)

    def _swap(self) -> None:
        self._set_languages(self.target, self.source)

    def _set_languages(self, source: str, target: str) -> None:
        self.source, self.target = source, target
        self._show_languages()
        self.languages_changed.emit(source, target)

    def _pick(self, is_source: bool) -> None:
        if self._picker:
            self._picker.close()
            self._picker.deleteLater()
        button = self.source_button if is_source else self.target_button
        codes = source_codes() if is_source else target_codes()
        self._picker = LanguagePicker(
            self._compositor, codes, self.source if is_source else self.target)
        self._picker.picked.connect(
            lambda code: self._set_languages(code, self.target) if is_source
            else self._set_languages(self.source, code))
        self._picker.open_near(button.mapToGlobal(QPoint(0, 0)), button.height())

    def dropped(self) -> None:
        self.moved.emit()

    def resizeEvent(self, event) -> None:
        # Buttons come and go. Grow from the center so the bar doesn't lurch sideways.
        if self.isVisible() and event.oldSize().isValid():
            self.move(self.x() + (event.oldSize().width() - event.size().width()) // 2, self.y())
        super().resizeEvent(event)


class LanguagePicker(GlassWindow):
    picked = Signal(str)
    closed = Signal()

    def __init__(self, compositor, codes: list[str], current: str) -> None:
        super().__init__(compositor, radius=22, contrast=7, blur=14, focusable=True)
        self.setWindowTitle("Choose a language")
        self.resize(272 + 2 * SHADOW, 380 + 2 * SHADOW)
        self.setFont(ui_font(14))
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search languages")
        self.search.setAccessibleName("Search languages")
        self.list = QListWidget()
        self.list.setAccessibleName("Languages")
        self.list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        for code in codes:
            item = QListWidgetItem(NAMES[code])
            item.setData(Qt.ItemDataRole.UserRole, code)
            self.list.addItem(item)
            if code == current:
                self.list.setCurrentItem(item)
        column = QVBoxLayout(self)
        column.setContentsMargins(12, 12, 12, 12)
        column.setSpacing(8)
        column.addWidget(self.search)
        column.addWidget(self.list)
        self.search.textChanged.connect(self._filter)
        self.search.installEventFilter(self)
        self.list.itemClicked.connect(self._choose)
        self.tone_changed.connect(lambda light: self.setStyleSheet(sheet_style(light)))
        self.setStyleSheet(sheet_style(False))

    def open_near(self, anchor: QPoint, height: int) -> None:
        self.move(anchor.x() - SHADOW, anchor.y() + height + 14 - SHADOW)
        area = (QGuiApplication.screenAt(anchor) or self.screen()).availableGeometry()
        if self.geometry().bottom() - SHADOW > area.bottom():
            self.move(self.x(), anchor.y() - 14 - self.height() + SHADOW)
        self.keep_on_screen()
        self.show()
        self.activateWindow()
        self.search.setFocus()
        self.list.scrollToItem(self.list.currentItem(), QListWidget.ScrollHint.PositionAtCenter)

    def _filter(self, text: str) -> None:
        needle = text.strip().casefold()
        first = None
        for i in range(self.list.count()):
            item = self.list.item(i)
            item.setHidden(needle not in item.text().casefold())
            if first is None and not item.isHidden():
                first = item
        self.list.setCurrentItem(first)

    def _choose(self, item: QListWidgetItem | None) -> None:
        if item is not None and not item.isHidden():
            self.picked.emit(item.data(Qt.ItemDataRole.UserRole))
            self.close()

    def eventFilter(self, watched, event) -> bool:
        # Arrow keys drive the list while the cursor stays in the search field.
        if event.type() == event.Type.KeyPress and event.key() in (
                Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_PageUp, Qt.Key.Key_PageDown):
            self.list.keyPressEvent(event)
            return True
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.close()
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._choose(self.list.currentItem())

    def closeEvent(self, event) -> None:
        super().closeEvent(event)
        self.closed.emit()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == event.Type.ActivationChange and self.isVisible() and not self.isActiveWindow():
            self.close()


class Notice(GlassWindow):
    """One line of status under the bar. Only there when there's something to say."""

    MAX_WIDTH = 460

    def __init__(self, compositor) -> None:
        super().__init__(compositor, radius=18, contrast=7, blur=6)
        self.setWindowTitle("HUD Translator status")
        self._text = ""
        self._warn = False
        self.topic = ""
        self._timer = QTimer(self, singleShot=True)
        self._timer.timeout.connect(self.hide)

    def say(self, text: str, near: GlassWindow, warn: bool = False, seconds: float = 0,
            topic: str = "", always: bool = False) -> None:
        self._timer.stop()
        self._text, self._warn, self.topic = text, warn, topic
        if not text or not (always or near.isVisible()):
            self.hide()
            return
        left = 40 if warn else 16
        metrics = QFontMetricsF(ui_font(13, QFont.Weight.Medium))
        box = metrics.boundingRect(
            QRectF(0, 0, self.MAX_WIDTH, 400), Qt.TextFlag.TextWordWrap, text)
        self.setAccessibleName(text)
        self.resize(int(box.width()) + 1 + left + 16 + 2 * SHADOW, int(box.height()) + 21 + 2 * SHADOW)
        self.follow(near)
        self.show()
        self.update()
        if seconds:
            self._timer.start(int(seconds * 1000))

    def follow(self, near: GlassWindow) -> None:
        x = near.geometry().center().x() - self.width() // 2
        y = near.geometry().bottom() - 2 * SHADOW + 10
        area = near.screen().availableGeometry()
        if y + self.height() - SHADOW > area.bottom():
            y = near.y() - self.height() + 2 * SHADOW - 10
        self.move(x, y)
        self.keep_on_screen()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        body = self.body()
        left = 16
        if self._warn:
            color = WARNING_ON_LIGHT if self.light else WARNING_ON_DARK
            painter.drawPixmap(
                int(body.left() + 14), int(body.center().y() - 9),
                icon_pixmap("triangle-alert", 18, self.devicePixelRatioF(), color.rgba()))
            left = 40
        painter.setPen(ink(self.light))
        painter.setFont(ui_font(13, QFont.Weight.Medium))
        painter.drawText(
            body.adjusted(left, 0, -14, 0),
            Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextWordWrap, self._text)
