import ctypes

import pytest
from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtGui import QKeyEvent
from test_app import FakeGoogle, FakeScreen, hud, qapp, until  # noqa: F401

from hudtranslator import app as app_module
from hudtranslator.config import Config
from hudtranslator.translate import TranslateError
from hudtranslator.typist import KEYUP, UNICODE, Input, Window, keystrokes

GAME = Window(7, "Game chat")


class FakeTypist(QObject):
    finished = Signal(bool)

    def __init__(self):
        super().__init__()
        self.front, self.typed, self.activated, self.ctrl = GAME, [], [], True

    def foreground(self):
        return self.front

    def ctrl_is_down(self):
        return self.ctrl

    def activate(self, window):
        self.activated.append(window)
        return True

    def type_into(self, window, text, press_enter):
        self.typed.append((window, text, press_enter))


@pytest.fixture
def writer(qapp, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(app_module, "data_dir", lambda: tmp_path)
    monkeypatch.setattr("hudtranslator.config.data_dir", lambda: tmp_path)
    typist = FakeTypist()
    app = app_module.HudTranslator(
        qapp, Config(source="ja"), backend=FakeGoogle(), can_capture_behind=False, typist=typist)
    app._new_translator()
    app.typist = typist
    yield app
    for window in (app.composer, app.notice, app.bar):
        window.close()


def enter(composer, ctrl=False):
    mods = Qt.KeyboardModifier.ControlModifier if ctrl else Qt.KeyboardModifier.NoModifier
    composer.eventFilter(composer.field, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, mods))


def test_events_match_the_layout_windows_expects():
    if ctypes.sizeof(ctypes.c_void_p) == 8:
        assert ctypes.sizeof(Input) == 40


def test_keystrokes_press_and_release_each_unit():
    (a, emoji) = keystrokes("あ👍")
    assert [(e.payload.keyboard.scan, e.payload.keyboard.flags) for e in a] == [
        (0x3042, UNICODE), (0x3042, UNICODE | KEYUP)]
    assert [e.payload.keyboard.scan for e in emoji] == [0xD83D, 0xD83D, 0xDC4D, 0xDC4D]
    assert all(e.payload.keyboard.vk == 0 and e.type == 1 for e in a + emoji)


def test_enter_types_the_translation_and_closes(writer, qapp):  # noqa: F811
    writer.toggle_composer()
    composer = writer.composer
    assert "Game chat" in composer.where.text()
    composer.field.setText("  where is   the key? ")
    enter(composer)
    until(qapp, lambda: writer.typist.typed)
    assert writer.typist.typed == [(GAME, "<ja> where is the key?", False)]
    assert not composer.isVisible() and composer.field.text() == ""


def test_ctrl_enter_sends_only_when_ctrl_is_really_down(writer, qapp):  # noqa: F811
    for held in (True, False):
        writer.typist.ctrl = held
        writer.toggle_composer()
        writer.composer.field.setText("hi")
        enter(writer.composer, ctrl=True)
        until(qapp, lambda: not writer.composer.isVisible())
    assert [sent for *_, sent in writer.typist.typed] == [True, False]


def test_preview_does_not_type_and_enter_reuses_it(writer, qapp):  # noqa: F811
    writer.toggle_composer()
    writer.composer.field.setText("hello there")
    until(qapp, lambda: writer.composer.preview.text() == "<ja> hello there")
    assert not writer.typist.typed
    enter(writer.composer)
    assert writer.typist.typed and len(writer._backend.sent) == 1


def test_error_keeps_the_draft(writer, qapp):  # noqa: F811
    writer._backend.error = TranslateError("Can't reach Google Translate.")
    writer.toggle_composer()
    writer.composer.field.setText("hello")
    enter(writer.composer)
    until(qapp, lambda: "reach Google" in writer.composer.preview.text())
    assert writer.composer.isVisible() and writer.composer.field.text() == "hello"
    assert not writer.composer.field.isReadOnly() and not writer.typist.typed
    writer._backend.error = None
    enter(writer.composer)
    until(qapp, lambda: writer.typist.typed)


def test_no_window_or_a_failed_attempt_uses_the_clipboard(writer, qapp):  # noqa: F811
    writer.typist.front = None
    writer.toggle_composer()
    writer.composer.field.setText("hi")
    enter(writer.composer)
    until(qapp, lambda: qapp.clipboard().text() == "<ja> hi")
    assert not writer.typist.typed and writer.notice.isVisible()

    writer.typist.front = GAME
    writer.toggle_composer()
    writer.composer.field.setText("bye")
    enter(writer.composer)
    until(qapp, lambda: writer.typist.typed)
    writer.typist.finished.emit(False)
    assert qapp.clipboard().text() == "<ja> bye"


def test_asks_for_a_language_when_it_cannot_know(writer, qapp):  # noqa: F811
    writer._languages_changed("auto", "en")
    writer.toggle_composer()
    composer = writer.composer
    composer.field.setText("hi")
    enter(composer)
    assert composer._picker.isVisible() and not writer.typist.typed
    composer._picker.picked.emit("ko")
    assert Config.load().write_to == "ko"
    composer._picker.close()
    enter(composer)
    until(qapp, lambda: writer.typist.typed)
    assert writer.typist.typed[0][1] == "<ko> hi"


def test_escape_returns_to_the_window_and_types_nothing(writer, qapp):  # noqa: F811
    writer.toggle_composer()
    writer.composer.field.setText("never mind")
    writer.composer.cancel()
    assert writer.typist.activated == [GAME] and not writer.composer.isVisible()
    assert writer.composer.field.text() == "never mind"
    for _ in range(100):
        qapp.processEvents()
    assert not writer.typist.typed


def test_long_translations_get_the_room_they_need(writer, qapp):  # noqa: F811
    writer.toggle_composer()
    composer = writer.composer
    small = composer.height()
    composer.field.setText("a fairly long message " * 20)
    until(qapp, lambda: composer.preview.text().startswith("<ja>"))
    qapp.processEvents()
    assert composer.preview.height() >= composer.preview.heightForWidth(composer.preview.width())
    assert composer.preview.geometry().bottom() < composer.type_button.geometry().top()
    assert composer.type_button.height() == 36
    assert composer.type_button.geometry().bottom() < composer.body().bottom()
    assert composer.height() > small
    composer.field.clear()
    assert composer.height() == small
