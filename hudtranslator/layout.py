"""Turns OCR lines into paragraphs, so Google gets sentences instead of fragments."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import NamedTuple


class Rect(NamedTuple):
    x: int
    y: int
    w: int
    h: int

    @property
    def right(self) -> int:
        return self.x + self.w

    @property
    def bottom(self) -> int:
        return self.y + self.h


@dataclass
class Line:
    text: str
    box: Rect


@dataclass
class Block:
    text: str
    box: Rect
    line_height: float
    lines: int = 1
    translation: str = ""


@dataclass
class _Open:
    lines: list[Line] = field(default_factory=list)

    @property
    def last(self) -> Line:
        return self.lines[-1]


_CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff\uff00-\uffef\u3000-\u303f\u0e00-\u0e7f]")
_LETTER = re.compile(r"[^\W\d_]")

# A line narrower than this many line heights is a label or a menu entry, not
# the first half of a sentence.
_MIN_PARAGRAPH_WIDTH = 8


def translatable(text: str) -> bool:
    """Clocks, scores and stray symbols have nothing to translate."""
    letters = _LETTER.findall(text)
    if not letters:
        return False
    return len(letters) > 1 or bool(_CJK.search(text))


def normalized(text: str) -> str:
    """Comparison key that ignores the spacing and punctuation jitter of OCR."""
    return re.sub(r"[\W_]+", "", text).casefold()


def _continues(prev: Line, first: Line, line: Line) -> bool:
    a, b = prev.box, line.box
    height = max(a.h, b.h)
    if height > 1.4 * min(a.h, b.h):
        return False
    gap = b.y - a.bottom
    if not -0.5 * height <= gap <= 0.7 * height:
        return False
    overlap = min(a.right, b.right) - max(a.x, b.x)
    if overlap < 0.5 * min(a.w, b.w):
        return False
    left_aligned = abs(first.box.x - b.x) <= 1.2 * height
    centered = abs((a.x + a.right) - (b.x + b.right)) <= 2.4 * height
    right_aligned = abs(a.right - b.right) <= 1.2 * height
    if not (left_aligned or centered or right_aligned):
        return False
    if a.w < _MIN_PARAGRAPH_WIDTH * height:
        return False
    # Text wraps because the line ran out of room, so a line that stops well
    # short of the next one's edge ended on purpose.
    return centered or a.w >= b.w - 4 * height


def even_heights(blocks: list[Block]) -> list[float]:
    """Line heights with OCR wobble removed, so sibling labels get one text size."""
    order = sorted(range(len(blocks)), key=lambda i: blocks[i].line_height)
    groups: list[list[int]] = []
    for i in order:
        if groups and blocks[i].line_height <= 1.25 * blocks[groups[-1][0]].line_height:
            groups[-1].append(i)
        else:
            groups.append([i])
    out = [0.0] * len(blocks)
    for group in groups:
        middle = blocks[group[len(group) // 2]].line_height
        for i in group:
            out[i] = middle
    return out


def _join(parts: list[str]) -> str:
    out = parts[0]
    for part in parts[1:]:
        if out.endswith("-") and len(out) > 1 and out[-2].isalpha() and part[:1].islower():
            out = out[:-1] + part
        elif out and part and _CJK.match(out[-1]) and _CJK.match(part[0]):
            out += part
        else:
            out += " " + part
    return out


def group_lines(lines: list[Line]) -> list[Block]:
    paragraphs: list[_Open] = []
    for line in sorted(lines, key=lambda l: (l.box.y, l.box.x)):
        candidates = [p for p in paragraphs if _continues(p.last, p.lines[0], line)]
        if candidates:
            nearest = max(candidates, key=lambda p: p.last.box.bottom)
            nearest.lines.append(line)
        else:
            paragraphs.append(_Open([line]))
    blocks = []
    for p in paragraphs:
        x = min(l.box.x for l in p.lines)
        y = min(l.box.y for l in p.lines)
        right = max(l.box.right for l in p.lines)
        bottom = max(l.box.bottom for l in p.lines)
        blocks.append(Block(
            text=_join([l.text.strip() for l in p.lines]),
            box=Rect(x, y, right - x, bottom - y),
            line_height=sum(l.box.h for l in p.lines) / len(p.lines),
            lines=len(p.lines),
        ))
    return blocks
