"""Runs the whole app offscreen against a painted screen and a stand-in for Google."""
import os
import sys
import time

import cv2
import numpy as np
import pytest

if sys.platform != "win32":
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QAction, QColor, QFont, QImage, QPainter
from PySide6.QtWidgets import QApplication, QWidget

from hudtranslator import app as app_module
from hudtranslator.config import Config
from hudtranslator.languages import source_codes
from hudtranslator.layout import Rect
from hudtranslator.overlay import fit_plate
from hudtranslator.translate import TranslateError
from hudtranslator.widgets import Glide

W, H = 760, 420


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


def paint(*items) -> np.ndarray:
    image = QImage(W, H, QImage.Format.Format_BGR888)
    image.fill(QColor("#1f2a3a"))
    painter = QPainter(image)
    painter.setPen(QColor("white"))
    font = QFont("DejaVu Sans" if sys.platform != "win32" else "Segoe UI")
    font.setPixelSize(26)
    painter.setFont(font)
    for x, y, text in items:
        painter.drawText(QRectF(x, y, W - x, 40), Qt.AlignmentFlag.AlignVCenter, text)
    painter.end()
    rows = np.frombuffer(image.constBits(), np.uint8).reshape(H, image.bytesPerLine())
    return rows[:, :W * 3].reshape(H, W, 3).copy()


class FakeScreen:
    image = None

    def grab(self, rect):
        pad = 400
        big = cv2.copyMakeBorder(FakeScreen.image, pad, pad, pad, pad, cv2.BORDER_REPLICATE)
        return np.ascontiguousarray(big[pad + rect.y:pad + rect.bottom, pad + rect.x:pad + rect.right])

    def close(self):
        pass


class FakeGoogle:
    name = "web"

    def __init__(self):
        self.sent, self.error = [], None

    def translate(self, texts, source, target):
        if self.error:
            raise self.error
        self.sent.append((list(texts), source, target))
        return [f"<{target}> {t}" for t in texts]


@pytest.fixture
def hud(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(app_module, "data_dir", lambda: tmp_path)
    monkeypatch.setattr("hudtranslator.config.data_dir", lambda: tmp_path)
    FakeScreen.image = paint((60, 60, "Buenos días, amigo"), (60, 260, "¿Dónde está la llave?"))
    google = FakeGoogle()
    hud = app_module.HudTranslator(
        qapp, Config(), backend=google, grabber=FakeScreen, can_capture_behind=True)
    hud.google = google
    hud.start()
    yield hud
    hud.pipeline.stop()
    hud.compositor.stop()
    for window in (hud.bar, hud.notice, hud.overlay, hud.captions):
        window.close()


def until(qapp, condition, seconds=15.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        qapp.processEvents()
        if condition():
            return
        time.sleep(0.005)
    pytest.fail("timed out")


def start(hud, qapp):
    hud._area_selected(Rect(20, 20, W - 40, H - 40), qapp.primaryScreen())
    until(qapp, lambda: len(hud.blocks) == 2)


def test_reads_translates_and_follows_changes(hud, qapp):
    start(hud, qapp)
    assert [b.translation for b in hud.blocks] == ["<en> Buenos días, amigo", "<en> ¿Dónde está la llave?"]
    until(qapp, lambda: all(p.image is not None for p in hud.overlay._plates.values()))
    top = next(iter(hud.overlay._plates.values())).fit.rect
    assert abs(top.center().y() + hud.overlay.y() - 80) < 8  # sits on the original line

    FakeScreen.image = paint((60, 60, "Buenos días, amigo"), (60, 260, "La puerta está cerrada"))
    until(qapp, lambda: any("puerta" in b.text for b in hud.blocks))
    assert [t for texts, *_ in hud.google.sent for t in texts].count("Buenos días, amigo") == 1

    FakeScreen.image = paint()
    until(qapp, lambda: not hud.blocks)
    assert not hud.overlay._plates


@pytest.mark.parametrize("animated", [True, False])
def test_plates_show_with_windows_animations_on_or_off(hud, qapp, monkeypatch, animated):
    monkeypatch.setattr("hudtranslator.win32.animations_enabled", lambda: animated)
    start(hud, qapp)
    until(qapp, lambda: all(p.opacity == 1 for p in hud.overlay._plates.values()), seconds=2)


@pytest.mark.parametrize("animated", [True, False])
def test_controls_reach_their_target_either_way(qapp, monkeypatch, animated):
    monkeypatch.setattr("hudtranslator.win32.animations_enabled", lambda: animated)
    glide = Glide(QWidget(), 0, 40)
    for target in (1, 0, 1, 1, 0):
        glide.to(target)
        until(qapp, lambda: glide.now == target, seconds=2)


def test_modes_pause_and_language_change(hud, qapp):
    start(hud, qapp)
    hud.set_mode("captions")
    assert hud.captions.isVisible() and not hud.overlay._plates
    hud._languages_changed("es", "fr")
    until(qapp, lambda: hud.blocks and hud.blocks[0].translation.startswith("<fr>"))
    assert hud.google.sent[-1][1:] == ("es", "fr")
    hud.toggle_live()
    assert not hud.captions.isVisible() and not hud.blocks
    hud.toggle_live()
    until(qapp, lambda: hud.captions.isVisible())


def test_second_visit_to_the_picker(hud, qapp):
    hud.bar._pick(True)
    hud.bar._picker.close()
    qapp.processEvents()
    hud.bar._pick(False)
    assert hud.bar._picker.isVisible()


def test_limit_shows_a_notice_and_recovers(hud, qapp, monkeypatch):
    monkeypatch.setattr("hudtranslator.pipeline.FIRST_BACKOFF", 0.3)
    hud.google.error = TranslateError("Google is limiting free requests.", limited=True)
    hud._area_selected(Rect(20, 20, W - 40, H - 40), qapp.primaryScreen())
    until(qapp, lambda: "limiting" in hud.notice._text and hud.notice.isVisible())
    assert "API key" in hud.notice._text
    hud.google.error = None
    until(qapp, lambda: len(hud.blocks) == 2 and not hud.notice.isVisible())


def test_text_already_in_target_language_is_left_alone(hud, qapp):
    hud.google.translate = lambda texts, s, t: list(texts)
    hud._area_selected(Rect(20, 20, W - 40, H - 40), qapp.primaryScreen())
    until(qapp, lambda: hud.pipeline._reader.is_ready("multi"))
    for _ in range(60):
        qapp.processEvents()
        time.sleep(0.02)
    assert not hud.blocks and not hud.overlay._plates


def test_without_capture_exclusion_translations_stay_outside(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr("hudtranslator.config.data_dir", lambda: tmp_path)
    hud = app_module.HudTranslator(
        qapp, Config(mode="inplace"), backend=FakeGoogle(), grabber=FakeScreen, can_capture_behind=False)
    assert hud.mode == "captions"
    hud.set_mode("inplace")
    assert hud.mode == "captions"


def test_settings_reject_bad_shortcuts_then_save(hud, qapp):
    hud.open_settings()
    sheet = hud.settings
    sheet.shortcuts["live"].setKeySequence("Ctrl+Alt+R")
    sheet._save()
    assert "used twice" in sheet.error.text() and sheet.isVisible()
    sheet.shortcuts["live"].setKeySequence("P")
    sheet._save()
    assert "needs Ctrl" in sheet.error.text()
    sheet.shortcuts["live"].setKeySequence("Ctrl+Shift+F8")
    sheet.text_size.setValue(130)
    sheet.key.setText("  abc ")
    sheet._save()
    saved = Config.load()
    assert (saved.hotkeys["live"], saved.text_scale, saved.api_key) == ("Ctrl+Shift+F8", 1.3, "abc")
    assert not sheet.isVisible()


def test_clear_icon_follows_the_tone(hud, qapp):
    hud.open_settings()
    for light, bright in ((False, True), (True, False)):
        hud.settings._tint(light)
        for edit in hud.settings.shortcuts.values():
            (action,) = edit.findChildren(QAction, "_q_qlineeditclearaction")
            image = action.icon().pixmap(16, 16).toImage()
            solid = [image.pixelColor(x, y) for x in range(image.width()) for y in range(image.height())
                     if image.pixelColor(x, y).alpha() > 200]
            assert solid and all((c.lightness() > 128) is bright for c in solid)


def test_picker_filters_and_picks(hud, qapp):
    hud.bar._pick(True)
    picker = hud.bar._picker
    assert picker.list.count() == len(source_codes())
    picker.search.setText("jap")
    picker._choose(picker.list.currentItem())
    assert hud.bar.source == "ja" and hud.config.source == "ja"
    assert hud.bar.swap_button.isEnabled()


@pytest.mark.parametrize("text", [
    "Yes", "Settings", "A translation that runs a good deal longer than the short label it replaces",
    "word " * 120])
def test_plates_cover_the_original_and_stay_in_the_room(qapp, text):
    room, box = QRectF(0, 0, 800, 600), QRectF(500, 300, 120, 30)
    fit = fit_plate(text, box, 30, 1, room)
    assert room.contains(fit.rect)
    assert fit.rect.contains(box)
    assert fit.px >= 12
