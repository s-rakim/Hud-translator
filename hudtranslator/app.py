from __future__ import annotations

import gc
import logging
import signal
import sys
from logging.handlers import RotatingFileHandler

import numpy as np
from PySide6.QtCore import QLockFile, QObject, Qt, QThread, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from . import win32
from .bar import Bar, Notice
from .capture import Grabber
from .composer import Composer
from .compositor import Compositor
from .config import Config, data_dir
from .layout import Rect
from .ocr import Reader
from .overlay import Captions, Overlay
from .pipeline import Pipeline
from .selector import Selector
from .settings import Settings
from .translate import Translator, make_backend
from .typist import Typist
from .widgets import ICONS, SHADOW

log = logging.getLogger(__name__)


class HudTranslator(QObject):
    def __init__(self, app: QApplication, config: Config, *, backend=None,
                 grabber=Grabber, can_capture_behind: bool | None = None, typist=None) -> None:
        super().__init__()
        self.app = app
        self.config = config
        # Reading the screen behind our own windows only works if they can be
        # left out of the capture. Without that, translations go to the caption
        # panel, outside the area being read.
        self.sees_behind = (win32.can_hide_from_capture() if can_capture_behind is None
                            else can_capture_behind)
        self._backend = backend
        self.region: Rect | None = None
        self.region_screen = None
        self.live = False
        self.blocks: list = []
        self.settings: Settings | None = None
        self._told_about_tray = False
        self._resume_after = False

        self.compositor = Compositor(self.sees_behind and config.live_glass, grabber)
        self.pipeline = Pipeline(Reader(data_dir() / "models"), grabber)
        self.bar = Bar(self.compositor, config.source, config.target, self.mode)
        self.notice = Notice(self.compositor)
        self.overlay = Overlay(self.compositor)
        self.captions = Captions(self.compositor, config.caption_pos, self._captions_moved)
        self.composer = Composer(self.compositor, typist or Typist(self))
        self.selector = Selector()
        self.hotkeys = win32.Hotkeys(app)
        self.tray = self._make_tray()

        self.bar.select_clicked.connect(self.select_area)
        self.bar.live_clicked.connect(self.toggle_live)
        self.bar.mode_changed.connect(self.set_mode)
        self.bar.languages_changed.connect(self._languages_changed)
        self.bar.settings_clicked.connect(self.open_settings)
        self.bar.hide_clicked.connect(self.toggle_bar)
        self.bar.moved.connect(self._bar_moved)
        self.bar.type_clicked.connect(self.toggle_composer)
        self.composer.language_changed.connect(self._writing_language_changed)
        self.composer.copied.connect(self._copied)
        self.selector.selected.connect(self._area_selected)
        self.selector.cancelled.connect(self._selection_cancelled)
        self.pipeline.result.connect(self._show)
        self.pipeline.status.connect(self._status)
        self.hotkeys.pressed.connect(self._hotkey)
        app.screenRemoved.connect(self._screen_removed)

        self._topmost = QTimer(self, interval=2000)
        self._topmost.timeout.connect(self._stay_on_top)

        # Python may collect garbage on whichever thread happens to allocate. If
        # that's a worker and the garbage includes a widget, Qt crashes. So
        # automatic collection is off and this timer does it on the GUI thread.
        self._collector = QTimer(self, interval=10_000)
        self._collector.timeout.connect(gc.collect)

    @property
    def mode(self) -> str:
        return self.config.mode if self.sees_behind else "captions"

    def start(self) -> None:
        self._new_translator()
        self.compositor.start(QThread.Priority.LowPriority)
        self.pipeline.start(QThread.Priority.LowPriority)
        self._place_bar()
        self.bar.show()
        if win32.IS_WINDOWS and self.sees_behind and not win32.hide_from_capture(self.bar):
            self.sees_behind = False
            self.compositor.set_live(False)
        self.bar.mode_switch.setVisible(self.sees_behind)
        self.tray.show()
        self._bind_hotkeys()
        self._topmost.start()
        gc.disable()
        self._collector.start()

    def quit(self) -> None:
        self.hotkeys.release()
        self.pipeline.stop()
        self.compositor.stop()
        self.tray.hide()
        gc.enable()
        self.app.quit()

    # Bar, tray and shortcuts

    def _place_bar(self) -> None:
        self.bar.adjustSize()
        spot = self.config.bar_pos
        if spot:
            self.bar.move(spot[0] - self.bar.width() // 2, spot[1])
        else:
            area = self.app.primaryScreen().availableGeometry()
            self.bar.move(area.center().x() - self.bar.width() // 2, area.top() + 24 - SHADOW)
        self.bar.keep_on_screen()

    def _make_tray(self) -> QSystemTrayIcon:
        tray = QSystemTrayIcon(QIcon(str(ICONS / "app.png")), self)
        tray.setToolTip("HUD Translator")
        menu = QMenu()
        menu.addAction("Select area", self.select_area)
        self._live_action = menu.addAction("Pause translation", self.toggle_live)
        self._live_action.setEnabled(False)
        self._bar_action = menu.addAction("Hide the bar", self.toggle_bar)
        menu.addAction("Type a translation", self.toggle_composer)
        menu.addAction("Reset positions", self.reset_positions)
        menu.addAction("Settings", self.open_settings)
        menu.addSeparator()
        menu.addAction("Quit", self.quit)
        menu.aboutToShow.connect(lambda: win32.hide_from_capture(menu))
        self._menu = menu
        tray.setContextMenu(menu)
        tray.activated.connect(self._tray_clicked)
        return tray

    def _tray_clicked(self, reason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.toggle_bar()

    def _bind_hotkeys(self) -> None:
        failed = self.hotkeys.bind(self.config.hotkeys)
        self.bar.set_hotkeys(self.config.hotkeys)
        if failed:
            self.notice.say(
                f"Another app already uses {', '.join(failed)}. Pick a different shortcut in Settings.",
                self.bar, warn=True, seconds=8)

    def _hotkey(self, action: str) -> None:
        {"select": self.select_area, "live": self.toggle_live, "hide": self.toggle_bar,
         "type": self.toggle_composer,
         "mode": lambda: self.set_mode("captions" if self.mode == "inplace" else "inplace"),
         }[action]()

    def toggle_bar(self) -> None:
        show = not self.bar.isVisible()
        self.bar.setVisible(show)
        self._bar_action.setText("Hide the bar" if show else "Show the bar")
        if not show:
            self.notice.hide()
            if not self._told_about_tray:
                self._told_about_tray = True
                key = self.config.hotkeys["hide"]
                self.tray.showMessage("HUD Translator is still running", (
                    f"Press {key} or click the tray icon to bring the bar back." if key
                    else "Click the tray icon to bring the bar back."))

    def reset_positions(self) -> None:
        self.config.bar_pos = self.config.caption_pos = None
        self.captions.reset_position()
        self.bar.show()
        self._bar_action.setText("Hide the bar")
        self._place_bar()
        self._draw()
        self.config.save()

    def _bar_moved(self) -> None:
        self.config.bar_pos = [self.bar.x() + self.bar.width() // 2, self.bar.y()]
        self.config.save()
        if self.notice.isVisible():
            self.notice.follow(self.bar)

    def _captions_moved(self, pos: list[int]) -> None:
        self.config.caption_pos = pos
        self.config.save()

    def _stay_on_top(self) -> None:
        if self.selector.active:
            return
        for window in (self.overlay, self.captions, self.notice, self.bar, self.composer):
            if window.isVisible():
                win32.raise_topmost(window)

    # Area and playback

    def select_area(self) -> None:
        self._resume_after = self.live
        self._set_live(False)
        self.overlay.hide()
        self.captions.hide()
        self.selector.open()

    def _selection_cancelled(self) -> None:
        if self.region:
            self.overlay.show()
            self._set_live(self._resume_after)

    def _area_selected(self, region: Rect, screen) -> None:
        self.region, self.region_screen = region, screen
        self.blocks = []
        self.overlay.cover(region, screen)
        self.captions.follow(region, screen)
        self.pipeline.update(region=region)
        self._set_live(True)

    def _screen_removed(self, screen) -> None:
        if screen is self.region_screen:
            self._set_live(False)
            self.region = self.region_screen = None
            self.overlay.hide()
            self.pipeline.update(region=None)
            self.bar.set_state(False, False)
        self.bar.keep_on_screen()

    def toggle_live(self) -> None:
        if self.region is None:
            self.select_area()
        else:
            self._set_live(not self.live)

    def _set_live(self, live: bool) -> None:
        self.live = live
        self.pipeline.update(live=live)
        self.overlay.set_live(live)
        self.bar.set_state(self.region is not None, live)
        self._live_action.setEnabled(self.region is not None)
        self._live_action.setText("Pause translation" if live else "Resume translation")
        if not live:
            self.blocks = []
            self._draw()
            if self.notice.topic == "reader":
                self.notice.hide()

    def set_mode(self, mode: str) -> None:
        if not self.sees_behind:
            return
        self.config.mode = mode
        self.config.save()
        self.bar.mode_switch.set_value(mode)
        self._draw()

    def _languages_changed(self, source: str, target: str) -> None:
        self.config.source, self.config.target = source, target
        self.config.save()
        self.pipeline.update(source=source, target=target)
        self._set_up_composer()

    def _new_translator(self) -> None:
        backend = self._backend or make_backend(self.config.effective_api_key)
        self.pipeline.update(
            translator=Translator(backend), source=self.config.source,
            target=self.config.target, interval=self.config.interval)
        # Its own connection and cache, because it runs on another thread.
        self._writer = Translator(self._backend or make_backend(self.config.effective_api_key))
        self._set_up_composer()

    # Writing

    def toggle_composer(self) -> None:
        if self.composer.isVisible() and self.composer.isActiveWindow():
            self.composer.cancel()
        elif not self.selector.active:
            self.composer.open(self.composer.typist.foreground(), self.bar)

    def _set_up_composer(self) -> None:
        self.composer.configure(self._writer, self.config.target, self.config.writing_language)

    def _writing_language_changed(self, language: str) -> None:
        self.config.write_to = language
        self.config.save()
        self._set_up_composer()

    def _copied(self, text: str, message: str) -> None:
        self.app.clipboard().setText(text)
        self.notice.say(message, self.bar, seconds=6, always=True)

    # Results

    def _show(self, region: Rect, blocks: list) -> None:
        if self.live and region == self.region:
            self.blocks = blocks
            self._draw()

    def _draw(self) -> None:
        inplace = self.mode == "inplace"
        args = (self.config.target, self.config.text_scale)
        self.overlay.set_blocks(self.blocks if inplace else [], *args)
        self.captions.set_blocks([] if inplace else self.blocks, *args)

    def _status(self, kind: str, message: str) -> None:
        if kind == "ok" or not self.live:
            if self.notice.topic == "reader":
                self.notice.hide()
            return
        self.notice.say(message, self.bar, warn=kind == "problem", topic="reader")

    # Settings

    def open_settings(self) -> None:
        if self.settings and self.settings.isVisible():
            self.settings.activateWindow()
            return
        if self.settings:
            self.settings.deleteLater()
        self.settings = Settings(self.compositor, self.config)
        self.settings.saved.connect(self._settings_saved)
        self.settings.adjustSize()
        area = self.bar.screen().availableGeometry()
        self.settings.move(area.center() - self.settings.rect().center())
        self.settings.keep_on_screen()
        # A bound shortcut would fire instead of being recorded in its field.
        self.hotkeys.release()
        self.settings.installEventFilter(self)
        self.settings.show()
        self.settings.activateWindow()
        self.settings.key.setFocus()

    def eventFilter(self, watched, event) -> bool:
        if watched is self.settings and event.type() == event.Type.Hide:
            QTimer.singleShot(0, self._bind_hotkeys)
        return False

    def _settings_saved(self) -> None:
        self.config.save()
        self.compositor.set_live(self.sees_behind and self.config.live_glass)
        self._new_translator()
        self._draw()


def self_test() -> int:
    """HUDTranslator.exe --self-test: 0 if a packaged build can load its models and read."""
    from PySide6.QtGui import QFont, QImage, QPainter

    app = QApplication(sys.argv)
    image = QImage(480, 80, QImage.Format.Format_BGR888)
    image.fill(Qt.GlobalColor.white)
    painter = QPainter(image)
    font = QFont(app.font())
    font.setPixelSize(32)
    painter.setFont(font)
    painter.drawText(image.rect(), Qt.AlignmentFlag.AlignCenter, "Guten Morgen")
    painter.end()
    pixels = np.frombuffer(image.constBits(), np.uint8).reshape(80, -1)[:, :480 * 3].reshape(80, 480, 3)
    reader = Reader(data_dir() / "models")
    reader.load("multi")
    return 0 if [line.text for line in reader.read(pixels.copy())] == ["Guten Morgen"] else 1


def main() -> int:
    if "--self-test" in sys.argv:
        return self_test()
    data_dir().mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.WARNING, format="%(asctime)s %(name)s %(levelname)s %(message)s",
        handlers=[RotatingFileHandler(
            data_dir() / "log.txt", maxBytes=500_000, backupCount=1, encoding="utf-8")])
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName("HUD Translator")
    app.setWindowIcon(QIcon(str(ICONS / "app.png")))
    app.setQuitOnLastWindowClosed(False)
    signal.signal(signal.SIGINT, signal.SIG_DFL)

    lock = QLockFile(str(data_dir() / "running.lock"))
    if not lock.tryLock(100):
        return 0
    hud = HudTranslator(app, Config.load())
    hud.start()
    return app.exec()
