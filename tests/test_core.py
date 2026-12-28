import json

import numpy as np
import pytest

from hudtranslator import glass
from hudtranslator.capture import to_logical, to_physical
from hudtranslator.config import DEFAULT_HOTKEYS, Config
from hudtranslator.languages import NAMES, SOURCES
from hudtranslator.layout import (
    Block, Line, Rect, even_heights, group_lines, normalized, translatable)
from hudtranslator.pipeline import changed_cells, steady
from hudtranslator.win32 import parse_hotkey


def lines(*items):
    return [Line(text, Rect(*box)) for text, *box in items]


def test_wrapped_dialogue_becomes_one_paragraph():
    blocks = group_lines(lines(
        ("The old lighthouse keeper had not", 100, 100, 480, 30),
        ("spoken to anyone in years.", 100, 136, 360, 30)))
    assert [b.text for b in blocks] == ["The old lighthouse keeper had not spoken to anyone in years."]
    assert blocks[0].box == Rect(100, 100, 480, 66)
    assert blocks[0].lines == 2


def test_japanese_lines_join_without_a_space():
    blocks = group_lines(lines(
        ("昔々、小さな村に勇者が住んで", 100, 100, 420, 30), ("いました。", 100, 136, 150, 30)))
    assert blocks[0].text == "昔々、小さな村に勇者が住んでいました。"


def test_menu_entries_stay_separate():
    blocks = group_lines(lines(
        ("New Game", 100, 100, 130, 28), ("Continue", 100, 134, 120, 28), ("Options", 100, 168, 105, 28)))
    assert [b.text for b in blocks] == ["New Game", "Continue", "Options"]


def test_columns_and_headings_stay_separate():
    blocks = group_lines(lines(
        ("A left column with enough words", 0, 100, 400, 24),
        ("A right column with enough words", 600, 100, 400, 24),
        ("and it carries on here", 0, 128, 380, 24),
        ("and this one does as well", 600, 128, 380, 24),
        ("Huge heading across the page", 0, 40, 700, 56)))
    assert sorted(b.lines for b in blocks) == [1, 2, 2]


def test_hyphenated_word_is_repaired():
    blocks = group_lines(lines(
        ("Everything here was once an ob-", 0, 0, 400, 24), ("servatory for the stars.", 0, 28, 300, 24)))
    assert blocks[0].text == "Everything here was once an observatory for the stars."


@pytest.mark.parametrize("text,expected", [
    ("12:45", False), ("100/200", False), ("---", False), ("x", False),
    ("はい", True), ("水", True), ("HP 120", True), ("Да", True)])
def test_translatable(text, expected):
    assert translatable(text) is expected


def test_normalized_ignores_ocr_jitter_but_not_numbers():
    assert normalized("Hello , world !") == normalized("Hello, world!")
    assert normalized("Level 10") != normalized("Level 11")


def test_steady_keeps_position_on_jitter_and_follows_real_moves():
    old = [Block("Hello there", Rect(100, 100, 200, 30), 30)]
    assert steady([Block("Hello there.", Rect(102, 99, 203, 31), 31)], old)[0].box == Rect(100, 100, 200, 30)
    assert steady([Block("Hello there", Rect(100, 160, 200, 30), 30)], old)[0].box.y == 160


def test_sibling_labels_share_a_size_but_headings_do_not():
    blocks = [Block("x", Rect(0, 0, 1, 1), h) for h in (30, 60, 28, 33)]
    assert even_heights(blocks) == [30, 60, 30, 30]
    assert even_heights([]) == []


def test_change_detection_sees_one_letter_in_a_full_screen():
    before = np.full((1080, 1920, 3), 40, np.uint8)
    after = before.copy()
    assert changed_cells(before, after) == 0
    after[500:516, 900:903] = 255
    assert 0 < changed_cells(before, after) < 0.001
    assert changed_cells(before, np.full_like(before, 200)) == 1.0


@pytest.mark.parametrize("origin,dpr", [((0, 0), 1.0), ((1920, 0), 1.5), ((-2560, 300), 1.25)])
def test_coordinates_round_trip(origin, dpr):
    physical = to_physical(origin[0] + 120, origin[1] + 80, 400, 200, origin, dpr)
    assert (physical.x - origin[0], physical.y - origin[1]) == (120 * dpr, 80 * dpr)
    assert to_logical(physical, origin, dpr) == pytest.approx((origin[0] + 120, origin[1] + 80, 400, 200))


@pytest.mark.parametrize("text,expected", [
    ("Ctrl+Alt+R", (3, ord("R"))), ("Shift+F9", (4, 0x78)), ("Ctrl+Shift+Space", (6, 0x20)),
    ("R", None), ("Ctrl+", None), ("", None), ("Ctrl+K, Ctrl+C", None)])
def test_parse_hotkey(text, expected):
    assert parse_hotkey(text) == expected


def test_config_round_trip(tmp_path):
    path = tmp_path / "deep" / "config.json"
    config = Config(source="ja", target="fr", bar_pos=[10, -20], text_scale=1.2)
    config.save(path)
    assert Config.load(path) == config


@pytest.mark.parametrize("content", ["", "[]", "{broken", json.dumps({
    "source": "klingon", "target": "auto", "mode": 3, "interval": "fast", "bar_pos": ["a", 1],
    "hotkeys": {"select": 5}, "text_scale": 99, "unknown": True})])
def test_bad_config_falls_back(tmp_path, content):
    path = tmp_path / "config.json"
    path.write_text(content)
    config = Config.load(path)
    assert (config.source, config.target, config.mode, config.interval) == ("auto", "en", "inplace", 0.25)
    assert config.hotkeys == DEFAULT_HOTKEYS and config.bar_pos is None
    assert 0.7 <= config.text_scale <= 1.6


def test_environment_key_wins(monkeypatch):
    monkeypatch.setenv("GOOGLE_TRANSLATE_API_KEY", " from-env ")
    assert Config(api_key="saved").effective_api_key == "from-env"


def test_every_source_has_a_name():
    assert set(SOURCES) <= set(NAMES)


def backdrops():
    rng = np.random.default_rng(1)
    split = np.zeros((200, 500, 3), np.uint8)
    split[:, 250:] = 255
    yield "split", split
    yield "white", np.full((200, 500, 3), 255, np.uint8)
    yield "black", np.zeros((200, 500, 3), np.uint8)
    yield "noise", rng.integers(0, 256, (200, 500, 3), np.uint8)
    yield "mid", np.full((200, 500, 3), 128, np.uint8)
    yield "yellow", np.full((200, 500, 3), (0, 230, 255), np.uint8)


@pytest.mark.parametrize("name,image", list(backdrops()))
@pytest.mark.parametrize("target", [4.5, 7.0])
def test_text_stays_readable_on_any_backdrop(name, image, target):
    pane = glass.Pane(400, 100, 24, 16, 20, 3, target)
    b = pane.bleed
    tone = glass.Tone()
    out = glass.render(np.ascontiguousarray(image[:100 + 2 * b, :400 + 2 * b]), pane, tone)
    ink = glass.DARK_INK if tone.light else glass.LIGHT_INK
    ink_level = float(glass.luminance(np.array(ink[::-1])))
    levels = glass.luminance(out[20:-20, 20:-20, :3]).ravel()
    worst = np.percentile(levels, 1 if tone.light else 99)
    assert glass.contrast(ink_level, float(worst)) >= target * 0.95


def test_glass_is_valid_premultiplied_and_clear_outside():
    pane = glass.Pane(120, 60, 30, 20, 20, 2, 4.5, shadow=16)
    b = pane.bleed
    out = glass.render(np.full((60 + 2 * b, 120 + 2 * b, 3), 180, np.uint8), pane, glass.Tone())
    assert out.shape == (92, 152, 4)
    assert (out[..., :3] <= out[..., 3:]).all()
    assert out[0, 0, 3] < 8 and out[46, 76, 3] == 255


def test_rim_refracts_and_middle_does_not():
    pane = glass.Pane(300, 120, 40, 24, 30, 0, 1.0)
    ramp = np.tile(np.linspace(0, 200, 304, dtype=np.float32)[None, :, None], (124, 1, 3)).astype(np.uint8)
    shape = glass._shape(300, 120, 40, 24, 30, 0)
    assert abs(shape.offset_x[60, 150]) < 1e-3
    assert shape.offset_x[60, 2] > 8 and shape.offset_x[60, 297] < -8
    assert glass.render(ramp, pane, glass.Tone()).shape == (120, 300, 4)


def test_tone_has_hysteresis():
    grey = np.full((40, 40, 3), 165, np.uint8)  # luminance about 0.38
    assert glass.pick_tone(grey, True) is True
    assert glass.pick_tone(grey, False) is False
