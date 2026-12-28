"""Everything drawn over the selected area: corner marks, plates and captions."""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from . import win32
from .capture import to_logical
from .compositor import Compositor, Placed
from .glass import Pane
from .languages import RIGHT_TO_LEFT
from .layout import Block, Rect, even_heights
from .widgets import SHADOW, GlassWindow, ink, ui_font

MARGIN = 40          # room around the area for plates that need to grow
PLATE_SHADOW = 8
MIN_TEXT = 12
MAX_TEXT = 44
WRAP = int(Qt.TextFlag.TextWordWrap)


@dataclass
class Fit:
    rect: QRectF
    px: float


def measure(text: str, px: float, width: float, weight=QFont.Weight.Medium) -> QRectF:
    return QFontMetricsF(ui_font(px, weight)).boundingRect(QRectF(0, 0, width, 10_000), WRAP, text)


def fit_plate(text: str, box: QRectF, line_height: float, lines: int, room: QRectF,
              scale: float = 1.0) -> Fit:
    """Finds a size for the translation that stays as close to the original as it can.

    Tries, in order: the original size, a wider plate, smaller text, and only
    then more lines than the original had.
    """
    pad_x, pad_y = max(6.0, line_height * 0.32), max(3.0, line_height * 0.14)
    full = min(MAX_TEXT, max(MIN_TEXT, line_height * 0.74 * scale))
    least = max(MIN_TEXT, full * 0.72)
    widest = max(box.width(), min(room.right() - box.left() - pad_x, box.width() * 1.8, 900))
    tallest = max(box.height(), lines * line_height * 1.25)

    px = full
    while True:
        for width in (box.width(), widest):
            size = measure(text, px, width)
            if size.height() <= tallest and size.width() <= width + 0.5:
                return Fit(_plate(box, size, pad_x, pad_y, room), px)
        if px <= least:
            break
        px = max(least, px - 1)
    return Fit(_plate(box, measure(text, px, widest), pad_x, pad_y, room), px)


def _plate(box: QRectF, size: QRectF, pad_x: float, pad_y: float, room: QRectF) -> QRectF:
    # Never smaller than the original, or its ends would stick out from under the glass.
    width = max(box.width(), size.width() + 1) + 2 * pad_x
    height = max(box.height(), size.height()) + 2 * pad_y
    x = min(max(box.left() - pad_x, room.left()), max(room.left(), room.right() - width))
    y = box.center().y() - height / 2 if size.height() <= box.height() else box.top() - pad_y
    y = min(max(y, room.top()), max(room.top(), room.bottom() - height))
    return QRectF(x, y, min(width, room.width()), min(height, room.height()))


def separate(fits: list[Fit], gap: float = 3) -> None:
    """Pushes a plate down when the one above it grew into its space."""
    order = sorted(fits, key=lambda f: f.rect.top())
    for i, fit in enumerate(order):
        for above in order[:i]:
            if fit.rect.intersects(above.rect):
                shift = above.rect.bottom() + gap - fit.rect.top()
                if 0 < shift <= fit.rect.height() * 0.6:
                    fit.rect.translate(0, shift)


@dataclass
class _Plate:
    block: Block
    fit: Fit
    radius: float
    image: object = None
    light: bool = False
    opacity: float = 0.0


class Overlay(QWidget):
    """Click-through window over the selected area."""

    def __init__(self, compositor: Compositor) -> None:
        super().__init__(None, (
            Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.NoDropShadowWindowHint
            | Qt.WindowType.WindowTransparentForInput | Qt.WindowType.WindowDoesNotAcceptFocus))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setWindowTitle("HUD Translator overlay")
        self._compositor = compositor
        self._plates: dict[tuple, _Plate] = {}
        self._area = QRectF()
        self._origin = (0, 0)
        self._dpr = 1.0
        self._live = False
        self._rtl = False
        compositor.painted.connect(self._on_painted)

    def cover(self, region: Rect, screen) -> None:
        origin = screen.geometry().topLeft()
        self._origin, self._dpr = (origin.x(), origin.y()), screen.devicePixelRatio()
        area = QRectF(*to_logical(region, self._origin, self._dpr))
        window = area.toAlignedRect().adjusted(-MARGIN, -MARGIN, MARGIN, MARGIN)
        window = window.intersected(screen.geometry())
        self.clear()
        self.setGeometry(window)
        self._area = area.translated(-QPointF(window.topLeft()))
        self.show()
        self.update()

    def set_live(self, live: bool) -> None:
        self._live = live
        self.update()

    def clear(self) -> None:
        self.set_blocks([], "en", 1.0)

    def set_blocks(self, blocks: list[Block], target: str, scale: float) -> None:
        self._rtl = target in RIGHT_TO_LEFT
        room = QRectF(self.rect()).adjusted(PLATE_SHADOW, PLATE_SHADOW, -PLATE_SHADOW, -PLATE_SHADOW)
        d = self._dpr
        fits = []
        for block, line_height in zip(blocks, even_heights(blocks)):
            box = QRectF(block.box.x / d, block.box.y / d, block.box.w / d, block.box.h / d)
            box.translate(self._area.topLeft())
            fits.append(fit_plate(block.translation, box, line_height / d, block.lines, room, scale))
        separate(fits)
        old, self._plates = self._plates, {}
        for block, fit in zip(blocks, fits):
            key = (block.box, block.translation)
            plate = _Plate(block, fit, radius=min(14.0, fit.rect.height() * 0.3))
            before = old.get(key)
            if before and before.fit.rect == fit.rect and before.fit.px == fit.px:
                plate = before
            else:
                self._fade_in(plate)
            self._plates[key] = plate
        self._sync()
        self.update()

    def _fade_in(self, plate: _Plate) -> None:
        # An animation of 0 ms never reports its end value, so don't start one.
        if not win32.animations_enabled():
            plate.opacity = 1.0
            return
        motion = QVariantAnimation(self)
        motion.setStartValue(0.0)
        motion.setEndValue(1.0)
        motion.setDuration(140)
        motion.valueChanged.connect(lambda value: self._fade(plate, value))
        motion.start(QVariantAnimation.DeletionPolicy.DeleteWhenStopped)

    def _fade(self, plate: _Plate, value: float) -> None:
        plate.opacity = value
        self.update(self._bounds(plate))

    @staticmethod
    def _bounds(plate: _Plate) -> QRect:
        s = PLATE_SHADOW + 2
        return plate.fit.rect.adjusted(-s, -s, s, s).toAlignedRect()

    def _sync(self) -> None:
        if not self._plates or not self.isVisible():
            self._compositor.remove(self)
            return
        d = self._dpr
        left = self._origin[0] + (self.x() - self._origin[0]) * d
        top = self._origin[1] + (self.y() - self._origin[1]) * d
        placed = []
        for key, plate in self._plates.items():
            r = plate.fit.rect
            placed.append(Placed(key, round(left + r.x() * d), round(top + r.y() * d), Pane(
                w=max(2, round(r.width() * d)), h=max(2, round(r.height() * d)),
                radius=plate.radius * d, bezel=min(plate.radius, 12) * d, depth=14 * d,
                # Wide enough that the original letters melt into plain color.
                blur=max(8 * d, plate.block.line_height * 0.6),
                contrast=7, shadow=round(PLATE_SHADOW * d))))
        self._compositor.place(self, placed, fps=12)

    def _on_painted(self, view, key, image, light) -> None:
        plate = self._plates.get(key) if view is self else None
        if plate:
            plate.image, plate.light = image, light
            self.update(self._bounds(plate))

    def showEvent(self, event) -> None:
        win32.hide_from_capture(self)
        super().showEvent(event)
        self._sync()

    def hideEvent(self, event) -> None:
        self._compositor.remove(self)
        super().hideEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        draw_corners(painter, self._area, 0.95 if self._live else 0.5)
        s = PLATE_SHADOW
        side = Qt.AlignmentFlag.AlignRight if self._rtl else Qt.AlignmentFlag.AlignLeft
        for plate in self._plates.values():
            if plate.image is None or not event.region().intersects(self._bounds(plate)):
                continue
            rect = plate.fit.rect
            painter.setOpacity(plate.opacity)
            painter.drawImage(rect.adjusted(-s, -s, s, s), plate.image)
            painter.setPen(ink(plate.light))
            painter.setFont(ui_font(plate.fit.px, QFont.Weight.Medium))
            pad = max(6.0, plate.block.line_height / self._dpr * 0.32)
            painter.drawText(rect.adjusted(pad, 0, -pad + 1, 0),
                             int(side | Qt.AlignmentFlag.AlignVCenter) | WRAP, plate.block.translation)
        painter.setOpacity(1)


def draw_corners(painter: QPainter, area: QRectF, strength: float) -> None:
    """Four rounded brackets, just outside the area so they never cover text."""
    box = area.adjusted(-5, -5, 5, 5)
    arm, r = min(22.0, box.width() / 3, box.height() / 3), 9.0
    r = min(r, arm)
    path = QPainterPath()
    for corner, dx, dy in ((box.topLeft(), 1, 1), (box.topRight(), -1, 1),
                           (box.bottomRight(), -1, -1), (box.bottomLeft(), 1, -1)):
        path.moveTo(corner + QPointF(0, dy * arm))
        path.lineTo(corner + QPointF(0, dy * r))
        path.quadTo(corner, corner + QPointF(dx * r, 0))
        path.lineTo(corner + QPointF(dx * arm, 0))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    for color, width in ((QColor(0, 0, 0, int(120 * strength)), 4.5),
                         (QColor(255, 255, 255, int(255 * strength)), 2)):
        painter.setPen(QPen(color, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawPath(path)


class Captions(GlassWindow):
    """Subtitle panel. Sits under the area until the user puts it somewhere else."""

    def __init__(self, compositor: Compositor, pos: list[int] | None, on_moved) -> None:
        super().__init__(compositor, radius=24, contrast=7, blur=9)
        self.setWindowTitle("HUD Translator captions")
        self._pos = pos
        self._on_moved = on_moved
        self._text = ""
        self._px = 20.0
        self._rtl = False
        self._area = QRectF()
        self._bounds = QRectF()

    def follow(self, region: Rect, screen) -> None:
        origin = screen.geometry().topLeft()
        self._area = QRectF(*to_logical(region, (origin.x(), origin.y()), screen.devicePixelRatio()))
        self._bounds = QRectF(screen.availableGeometry())

    def set_blocks(self, blocks: list[Block], target: str, scale: float) -> None:
        self._text = "\n".join(b.translation for b in blocks)
        self._rtl = target in RIGHT_TO_LEFT
        if not self._text:
            self.hide()
            return
        self._px = 20.0 * scale
        width = min(max(self._area.width(), 420.0), 860.0, self._bounds.width() - 40)
        size = measure(self._text, self._px, width - 44)
        height = min(size.height() + 30, self._bounds.height() * 0.5)
        width = min(width, size.width() + 45)
        self.resize(round(width) + 2 * SHADOW, round(height) + 2 * SHADOW)
        self._settle()
        self.show()
        self.update()

    def _settle(self) -> None:
        if self._pos and QGuiApplication.screenAt(QRect(*self._pos, 1, 1).center()):
            # The saved point is the panel's top center, so it grows evenly.
            self.move(self._pos[0] - self.width() // 2, self._pos[1])
        else:
            x = self._area.center().x() - self.width() / 2
            below = self._area.bottom() + 14 - SHADOW
            above = self._area.top() - 14 - self.height() + SHADOW
            fits_below = below + self.height() - SHADOW <= self._bounds.bottom()
            self.move(round(x), round(below if fits_below or above < self._bounds.top() else above))
        self.keep_on_screen()

    def dropped(self) -> None:
        self._pos = [self.x() + self.width() // 2, self.y()]
        self._on_moved(self._pos)

    def reset_position(self) -> None:
        self._pos = None

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setPen(ink(self.light))
        painter.setFont(ui_font(self._px, QFont.Weight.Medium))
        side = Qt.AlignmentFlag.AlignRight if self._rtl else Qt.AlignmentFlag.AlignLeft
        painter.drawText(self.body().adjusted(22, 0, -22, 0),
                         int(side | Qt.AlignmentFlag.AlignVCenter) | WRAP, self._text)
