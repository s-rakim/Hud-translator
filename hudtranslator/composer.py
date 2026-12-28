"""Write in your language, and have the translation typed into another window."""
from __future__ import annotations

from PySide6.QtCore import QObject, QPoint, QRunnable, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QFont, QFontMetricsF
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QVBoxLayout

from .bar import LanguagePicker
from .languages import NAMES, RIGHT_TO_LEFT, target_codes
from .translate import TranslateError, Translator
from .typist import Typist, Window
from .widgets import SHADOW, GlassButton, GlassWindow, sheet_style, ui_font

PREVIEW_DELAY = 400
IDLE_HINT = "Enter types the translation. Ctrl+Enter also sends it."


class _Lookup(QRunnable):
    class Signals(QObject):
        done = Signal(tuple, str, str)  # request, translation, error

    def __init__(self, translator: Translator, request: tuple[str, str, str]) -> None:
        super().__init__()
        self.translator, self.request, self.signals = translator, request, self.Signals()

    def run(self) -> None:
        text, source, target = self.request
        try:
            result, error = self.translator.translate([text], source, target)[0], ""
        except TranslateError as exc:
            result, error = "", str(exc)
        except Exception:
            result, error = "", "Something went wrong while translating. Try again."
        self.signals.done.emit(self.request, " ".join(result.split()), error)


class Composer(GlassWindow):
    language_changed = Signal(str)
    copied = Signal(str, str)  # translation, why it wasn't typed

    def __init__(self, compositor, typist: Typist) -> None:
        super().__init__(compositor, radius=26, contrast=7, blur=12, focusable=True)
        self.setWindowTitle("HUD Translator message")
        self.setFont(ui_font(14))
        self.setFixedWidth(540 + 2 * SHADOW)
        self.typist = typist
        self._translator: Translator | None = None
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)  # one request at a time, in order
        self._source, self._language = "en", ""
        self._window: Window | None = None
        self._picker: LanguagePicker | None = None
        self._ready: tuple[tuple, str] | None = None
        self._asked: tuple | None = None
        self._submitted: bool | None = None  # None, or whether to press Enter afterwards
        self._sending = ""

        self.route = QLabel()
        self.language_button = GlassButton(self, trailing="chevron-down")
        self.language_button.setToolTip("Language to type in")
        self.close_button = GlassButton(self, "x")
        self.close_button.setToolTip("Close (Esc)")
        self.close_button.setAccessibleName("Close")
        self.field = QLineEdit()
        self.field.setFont(ui_font(16))
        self.field.setPlaceholderText("Type a message")
        self.field.setAccessibleName("Message")
        self.field.setMaxLength(1000)
        self.preview = QLabel()
        self.preview.setWordWrap(True)
        self.preview.setTextFormat(Qt.TextFormat.PlainText)
        self.where = QLabel()
        self.where.setTextFormat(Qt.TextFormat.PlainText)
        self.where.setProperty("role", "hint")
        self.where.setFont(ui_font(13))
        self.type_button = GlassButton(self, text="Type it", prominent=True)

        top = QHBoxLayout()
        top.setSpacing(0)
        top.addWidget(self.route)
        top.addWidget(self.language_button)
        top.addStretch(1)
        top.addWidget(self.close_button)
        bottom = QHBoxLayout()
        bottom.addWidget(self.where, 1)
        bottom.addWidget(self.type_button)
        column = QVBoxLayout(self)
        column.setContentsMargins(20, 12, 16, 14)
        column.setSpacing(8)
        column.addLayout(top)
        column.addWidget(self.field)
        column.addSpacing(2)
        column.addWidget(self.preview)
        column.addLayout(bottom)

        self._delay = QTimer(self, singleShot=True, interval=PREVIEW_DELAY)
        self._delay.timeout.connect(self._ask)
        self._follow = QTimer(self, singleShot=True, interval=80)
        self._follow.timeout.connect(self._retarget)
        self.field.textChanged.connect(self._edited)
        self.field.installEventFilter(self)
        self.language_button.clicked.connect(self._pick)
        self.close_button.clicked.connect(self.cancel)
        self.type_button.clicked.connect(lambda: self.submit(False))
        typist.finished.connect(self._typed)
        self.tone_changed.connect(lambda light: self.setStyleSheet(sheet_style(light)))
        self.setStyleSheet(sheet_style(False))
        self._say(IDLE_HINT, quiet=True)

    # Setup from the app

    def configure(self, translator: Translator, source: str, language: str) -> None:
        self._translator, self._source, self._language = translator, source, language
        self.route.setText(f"{NAMES[source]} to")
        self.language_button.set_label(NAMES[language] if language else "Choose a language")
        self._ready = None
        self._edited()

    def open(self, window: Window | None, anchor: GlassWindow) -> None:
        self._aim(window)
        if not self.isVisible():
            self._fit()
            top = anchor.geometry().bottom() - 2 * SHADOW + 11 if anchor.isVisible() else anchor.y()
            self.move(anchor.geometry().center().x() - self.width() // 2, top)
            self.keep_on_screen()
            self.show()
        self._take_focus()
        # Focus that bounces back would send the user's typing to the other program.
        QTimer.singleShot(60, self._take_focus)

    def _take_focus(self) -> None:
        if self.isVisible() and not (self.isActiveWindow() and self.field.hasFocus()):
            self.activateWindow()
            self.field.setFocus()

    def cancel(self) -> None:
        self._submitted = None
        self._unlock()
        if self._window:
            self.typist.activate(self._window)
        self.hide()

    # Where the text goes

    def _aim(self, window: Window | None) -> None:
        self._window = window
        if window:
            text = f"Goes to {window.title or 'the last window you used'}"
        else:
            text = "No window to type into, so it will be copied"
        room = self.width() - 2 * SHADOW - 36 - self.type_button.sizeHint().width() - 16
        self.where.setText(QFontMetricsF(self.where.font()).elidedText(
            text, Qt.TextElideMode.ElideRight, room))
        self.type_button.set_label("Type it" if window else "Copy it")

    def _retarget(self) -> None:
        """Clicking another window while the composer is open picks that window."""
        if self.isVisible() and not self.isActiveWindow():
            window = self.typist.foreground()
            if window:
                self._aim(window)

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == event.Type.ActivationChange and not self.isActiveWindow():
            self._follow.start()

    # Translating

    def _request(self) -> tuple[str, str, str]:
        return " ".join(self.field.text().split()), self._source, self._language

    def _edited(self) -> None:
        self._delay.stop()
        text, _, language = self._request()
        self.type_button.setEnabled(bool(text))
        if not text:
            self._say(IDLE_HINT, quiet=True)
        elif language:
            self._delay.start()
        else:
            self._say("Choose the language to type in.", quiet=True)

    def _ask(self) -> None:
        request = self._request()
        if not request[0] or not request[2] or self._translator is None:
            return
        if self._ready and self._ready[0] == request:
            self._deliver()
        elif self._asked != request:
            self._asked = request
            job = _Lookup(self._translator, request)
            job.signals.done.connect(self._answered)
            self._pool.start(job)

    def _answered(self, request: tuple, translation: str, error: str) -> None:
        if request == self._asked:
            self._asked = None
        if request != self._request():
            return  # the text has moved on since
        if error:
            self._submitted = None
            self._unlock()
            self._say(error)
            return
        self._ready = (request, translation)
        self._say(translation)
        self._deliver()

    def submit(self, press_enter: bool) -> None:
        text, _, language = self._request()
        if not text or self._submitted is not None:
            return
        if not language:
            self._pick()
            return
        self._submitted = press_enter
        self._delay.stop()
        self.field.setReadOnly(True)
        self.type_button.setEnabled(False)
        self._ask()

    def _deliver(self) -> None:
        if self._submitted is None:
            return
        press_enter, self._submitted = self._submitted, None
        self._sending = self._ready[1]
        if self._window is None:
            self._leave()
            self.copied.emit(self._sending, "Translation copied. Paste it where you need it.")
            return
        # Hand focus over before hiding. Only the active program is allowed to.
        self.typist.type_into(self._window, self._sending, press_enter)
        self._leave()

    def _typed(self, ok: bool) -> None:
        if not ok:
            self.copied.emit(self._sending, (
                "Couldn’t finish typing into that window. The translation is on the clipboard."))

    def _leave(self) -> None:
        self.hide()
        self._unlock()
        self.field.clear()

    def _unlock(self) -> None:
        self.field.setReadOnly(False)
        self.type_button.setEnabled(bool(self.field.text().strip()))

    # Appearance and input

    def _say(self, text: str, quiet: bool = False) -> None:
        self.preview.setFont(ui_font(13) if quiet else ui_font(17, QFont.Weight.DemiBold))
        rtl = not quiet and self._language in RIGHT_TO_LEFT
        self.preview.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignAbsolute
                                  | (Qt.AlignmentFlag.AlignRight if rtl else Qt.AlignmentFlag.AlignLeft))
        self.preview.setText(text)
        self._fit()

    def _fit(self) -> None:
        inner = self.width() - 2 * SHADOW - 36
        self.preview.setMinimumHeight(0)  # the old height would count as a minimum
        self.preview.setFixedHeight(max(26, self.preview.heightForWidth(inner)))
        self.layout().activate()
        self.setFixedHeight(self.layout().sizeHint().height() + 2 * SHADOW)

    def _pick(self) -> None:
        if self._picker:
            self._picker.close()
            self._picker.deleteLater()
        self._picker = LanguagePicker(self._compositor, target_codes(), self._language)
        self._picker.picked.connect(self.language_changed)
        self._picker.closed.connect(self._take_focus)
        self._picker.open_near(
            self.language_button.mapToGlobal(QPoint(0, 0)), self.language_button.height())

    def eventFilter(self, watched, event) -> bool:
        if event.type() == event.Type.KeyPress and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if not event.isAutoRepeat():
                ctrl = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
                self.submit(ctrl and self.typist.ctrl_is_down())
            return True
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.cancel()
