"""Glass windows and the controls that sit on them."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import (
    QByteArray, QEasingCurve, QEvent, QPointF, QRectF, QSize, Qt, QVariantAnimation, Signal)
from PySide6.QtGui import (
    QColor, QFont, QFontMetricsF, QGuiApplication, QPainter, QPen, QPixmap)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QAbstractButton, QApplication, QComboBox, QSizePolicy, QWidget

from . import win32
from .capture import to_physical
from .compositor import Compositor, Placed
from .glass import DARK_INK, LIGHT_INK, Pane

ICONS = Path(__file__).parent / "icons"
SHADOW = 18

WARNING_ON_DARK = QColor("#ffc24b")
WARNING_ON_LIGHT = QColor("#8a5200")


def ink(light: bool, alpha: float = 1.0) -> QColor:
    color = QColor(*(DARK_INK if light else LIGHT_INK))
    color.setAlphaF(alpha)
    return color


def ui_font(px: float, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    font = QFont()
    font.setFamilies(["Segoe UI Variable Text", "Segoe UI", "Inter", "Noto Sans"])
    font.setPixelSize(max(1, round(px)))
    font.setWeight(weight)
    return font


@lru_cache(maxsize=256)
def icon_pixmap(name: str, size: int, dpr: float, rgba: int) -> QPixmap:
    color = QColor.fromRgba(rgba)
    svg = (ICONS / f"{name}.svg").read_text("utf-8").replace("currentColor", color.name())
    pixmap = QPixmap(round(size * dpr), round(size * dpr))
    pixmap.setDevicePixelRatio(dpr)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setOpacity(color.alphaF())
    QSvgRenderer(QByteArray(svg.encode())).render(painter, QRectF(0, 0, size, size))
    painter.end()
    return pixmap


def hide_tooltip_from_capture() -> None:
    """Tooltips are windows of their own, and the OCR would happily read them."""
    for widget in QApplication.topLevelWidgets():
        if widget.inherits("QTipLabel"):
            win32.hide_from_capture(widget)


class Glide(QVariantAnimation):
    """A number that eases toward its target and repaints its owner on the way."""

    def __init__(self, owner: QWidget, value: float, ms: int) -> None:
        super().__init__(owner)
        self.now = float(value)
        self._owner, self._ms = owner, ms
        self.setEasingCurve(QEasingCurve.Type.OutQuint)
        self.valueChanged.connect(self._step)

    def to(self, target: float) -> None:
        self.stop()
        if not win32.animations_enabled():
            self._step(float(target))
            return
        self.setStartValue(self.now)
        self.setEndValue(float(target))
        self.setDuration(self._ms)
        self.start()

    def _step(self, value: float) -> None:
        self.now = value
        self._owner.update()


class GlassWindow(QWidget):
    """A frameless, always-on-top window whose background is live glass."""

    tone_changed = Signal(bool)

    def __init__(self, compositor: Compositor, radius: float, *, contrast: float = 4.5,
                 blur: float = 2.4, focusable: bool = False) -> None:
        flags = (Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                 | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.NoDropShadowWindowHint)
        if not focusable:
            flags |= Qt.WindowType.WindowDoesNotAcceptFocus
        super().__init__(None, flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        if not focusable:
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setContentsMargins(SHADOW, SHADOW, SHADOW, SHADOW)
        self.light = False
        self._compositor = compositor
        self._radius, self._contrast, self._blur = radius, contrast, blur
        self._image = None
        self._drag: QPointF | None = None
        compositor.painted.connect(self._on_painted)

    def body(self) -> QRectF:
        return QRectF(self.rect()).adjusted(SHADOW, SHADOW, -SHADOW, -SHADOW)

    def pane(self, dpr: float) -> Pane:
        body = self.body()
        return Pane(
            w=max(2, round(body.width() * dpr)), h=max(2, round(body.height() * dpr)),
            radius=self._radius * dpr, bezel=min(self._radius, 22) * dpr, depth=24 * dpr,
            blur=self._blur * dpr, contrast=self._contrast, shadow=round(SHADOW * dpr))

    def sync(self) -> None:
        if not self.isVisible():
            return
        screen = self.screen()
        dpr = screen.devicePixelRatio()
        origin = screen.geometry().topLeft()
        spot = to_physical(self.x() + SHADOW, self.y() + SHADOW, 1, 1, (origin.x(), origin.y()), dpr)
        self._compositor.place(self, [Placed(0, spot.x, spot.y, self.pane(dpr))])

    def _on_painted(self, view, key, image, light) -> None:
        if view is not self:
            return
        self._image = image
        if light != self.light:
            self.light = light
            self.tone_changed.emit(light)
        self.update()

    def showEvent(self, event) -> None:
        win32.hide_from_capture(self)
        super().showEvent(event)
        self.sync()

    def hideEvent(self, event) -> None:
        self._compositor.remove(self)
        super().hideEvent(event)

    def moveEvent(self, event) -> None:
        super().moveEvent(event)
        self.sync()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.sync()

    def paintEvent(self, event) -> None:
        if self._image is not None:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.drawImage(self.rect(), self._image)

    # Any part of the glass that isn't a control can be dragged.
    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag = event.globalPosition() - QPointF(self.pos())

    def mouseMoveEvent(self, event) -> None:
        if self._drag is not None:
            self.move((event.globalPosition() - self._drag).toPoint())

    def mouseReleaseEvent(self, event) -> None:
        if self._drag is not None:
            self._drag = None
            self.keep_on_screen()
            self.dropped()

    def dropped(self) -> None:
        """Called after the user has moved the window."""

    def keep_on_screen(self) -> None:
        center = self.geometry().center()
        screen = QGuiApplication.screenAt(center) or self.screen()
        area = screen.availableGeometry()
        x = min(max(self.x(), area.left() - SHADOW), area.right() + 1 + SHADOW - self.width())
        y = min(max(self.y(), area.top() - SHADOW), area.bottom() + 1 + SHADOW - self.height())
        self.move(x, y)


class GlassButton(QAbstractButton):
    """Icon, label or both. Rests invisibly on the glass and lights up under the pointer."""

    def __init__(self, window: GlassWindow, icon: str = "", text: str = "", *,
                 trailing: str = "", prominent: bool = False) -> None:
        super().__init__(window)
        self._window = window
        self._icon, self._trailing, self._prominent = icon, trailing, prominent
        self._glow = Glide(self, 0, 160)
        self.setText(text)
        self.setFont(ui_font(13, QFont.Weight.DemiBold if prominent else QFont.Weight.Medium))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        window.tone_changed.connect(self.update)

    def set_icon(self, icon: str) -> None:
        self._icon = icon
        self.update()

    def set_label(self, text: str) -> None:
        self.setText(text)
        self.updateGeometry()
        self.update()

    def event(self, event) -> bool:
        handled = super().event(event)
        if event.type() == QEvent.Type.ToolTip:
            hide_tooltip_from_capture()
        return handled

    def sizeHint(self) -> QSize:
        if not self.text():
            return QSize(36, 36)
        width = 24 + QFontMetricsF(self.font()).horizontalAdvance(self.text())
        width += 24 if self._icon else 0
        width += 18 if self._trailing else 0
        return QSize(round(width) + 1, 36)

    def enterEvent(self, event) -> None:
        if self.isEnabled():
            self._glow.to(1)

    def leaveEvent(self, event) -> None:
        self._glow.to(0)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        light = self._window.light
        bounds = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if self.isDown():
            painter.translate(self.rect().center())
            painter.scale(0.97, 0.97)
            painter.translate(-self.rect().center())
        color = ink(light, 1.0 if self.isEnabled() else 0.4)
        painter.setPen(Qt.PenStyle.NoPen)
        if self._prominent:
            painter.setBrush(ink(light, 0.90 + 0.10 * self._glow.now))
            painter.drawRoundedRect(bounds, bounds.height() / 2, bounds.height() / 2)
            color = ink(not light)
        elif self._glow.now or self.isDown():
            painter.setBrush(ink(light, 0.20 if self.isDown() else 0.13 * self._glow.now))
            painter.drawRoundedRect(bounds, bounds.height() / 2, bounds.height() / 2)
        if self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(ink(light), 2))
            painter.drawRoundedRect(bounds, bounds.height() / 2, bounds.height() / 2)

        x = 12.0 if self.text() else (self.width() - 18) / 2
        middle = self.height() / 2
        dpr = self.devicePixelRatioF()
        if self._icon:
            painter.drawPixmap(QPointF(x, middle - 9), icon_pixmap(self._icon, 18, dpr, color.rgba()))
            x += 24
        if self.text():
            painter.setPen(color)
            painter.setFont(self.font())
            painter.drawText(QRectF(x, 0, self.width() - x, self.height()),
                             Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())
        if self._trailing:
            painter.drawPixmap(QPointF(self.width() - 12 - 13, middle - 7),
                               icon_pixmap(self._trailing, 14, dpr, color.rgba()))


class BeadSwitch(QWidget):
    """Two icons sharing one bead of glass that slides to the chosen side."""

    changed = Signal(str)

    def __init__(self, window: GlassWindow, options: list[tuple[str, str, str]]) -> None:
        super().__init__(window)
        self._window = window
        self._options = options  # value, icon, tooltip
        self._index = 0
        self._spot = Glide(self, 0, 260)
        self.setFixedSize(38 * len(options) + 4, 36)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        window.tone_changed.connect(lambda _: self.update())

    def set_value(self, value: str) -> None:
        index = [o[0] for o in self._options].index(value)
        if index == self._index:
            return
        self._index = index
        self._spot.to(index)

    def event(self, event) -> bool:
        if event.type() == QEvent.Type.ToolTip:
            self.setToolTip(self._options[self._at(event.pos().x())][2])
            handled = super().event(event)
            hide_tooltip_from_capture()
            return handled
        return super().event(event)

    def _at(self, x: float) -> int:
        return min(len(self._options) - 1, max(0, int((x - 2) // 38)))

    def mousePressEvent(self, event) -> None:
        event.accept()

    def mouseReleaseEvent(self, event) -> None:
        value = self._options[self._at(event.position().x())][0]
        if self.rect().contains(event.position().toPoint()) and value != self._options[self._index][0]:
            self.set_value(value)
            self.changed.emit(value)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        light = self._window.light
        track = QRectF(self.rect()).adjusted(1, 3, -1, -3)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(ink(light, 0.10))
        painter.drawRoundedRect(track, track.height() / 2, track.height() / 2)
        # The bead stretches while it travels, like a drop being pulled along.
        spot = self._spot.now
        travel = abs(spot - round(spot)) * 2
        bead = QRectF(2 + spot * 38, track.top() + 2, 38, track.height() - 4)
        bead.adjust(-4 * travel, 1.5 * travel, 4 * travel, -1.5 * travel)
        bead = bead.intersected(track.adjusted(2, 0, -2, 0))
        painter.setBrush(ink(light, 0.22))
        painter.setPen(QPen(QColor(255, 255, 255, 120), 1))
        painter.drawRoundedRect(bead, bead.height() / 2, bead.height() / 2)
        dpr = self.devicePixelRatioF()
        for i, (_, icon, _) in enumerate(self._options):
            color = ink(light, 1.0 if i == self._index else 0.72)
            painter.drawPixmap(QPointF(2 + i * 38 + 10, self.height() / 2 - 9),
                               icon_pixmap(icon, 18, dpr, color.rgba()))


class Toggle(QAbstractButton):
    """On/off switch with the same bead as BeadSwitch."""

    def __init__(self, window: GlassWindow, checked: bool) -> None:
        super().__init__(window)
        self._window = window
        self._spot = Glide(self, checked, 220)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setFixedSize(52, 32)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggled.connect(self._spot.to)
        window.tone_changed.connect(lambda _: self.update())

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        light = self._window.light
        spot = self._spot.now
        track = QRectF(self.rect()).adjusted(3, 3, -3, -3)
        painter.setBrush(ink(light, 0.12 + 0.78 * spot))
        painter.setPen(QPen(ink(light, 0.5), 1))
        painter.drawRoundedRect(track, 13, 13)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(ink(light if spot < 0.5 else not light))
        painter.drawEllipse(QRectF(track.left() + 4 + spot * 20, track.top() + 4, 18, 18))
        if self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(ink(light), 2))
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 15, 15)


class Combo(QComboBox):
    """Native combo box with an arrow that follows the tone of the glass."""

    def __init__(self, window: GlassWindow) -> None:
        super().__init__(window)
        self._window = window
        self.view().window().installEventFilter(self)

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Type.Show and watched is self.view().window():
            win32.hide_from_capture(watched)
        return super().eventFilter(watched, event)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.drawPixmap(
            QPointF(self.width() - 26, self.height() / 2 - 7),
            icon_pixmap("chevron-down", 14, self.devicePixelRatioF(), ink(self._window.light).rgba()))


def sheet_style(light: bool) -> str:
    """Stylesheet for the native Qt controls used inside glass sheets."""
    def rgba(alpha: float, inverse: bool = False) -> str:
        c = ink(light != inverse)
        return f"rgba({c.red()},{c.green()},{c.blue()},{alpha})"

    solid = "#f7f8fa" if light else "#23272f"
    return f"""
        QLabel, QCheckBox {{ color: {rgba(1)}; }}
        QLabel[role="hint"] {{ color: {rgba(0.82)}; }}
        QLineEdit, QComboBox, QKeySequenceEdit QLineEdit {{
            color: {rgba(1)}; background: {rgba(0.09)}; border: 1px solid {rgba(0.42)};
            border-radius: 9px; padding: 0 10px; min-height: 32px;
            selection-background-color: {rgba(0.9)}; selection-color: {rgba(1, True)};
        }}
        QKeySequenceEdit {{ background: transparent; border: none; }}
        QLineEdit:focus, QComboBox:focus {{ border: 2px solid {rgba(1)}; padding: 0 9px; }}
        QComboBox::drop-down {{ border: none; width: 26px; }}
        QComboBox::down-arrow {{ image: none; }}
        QComboBox QAbstractItemView {{
            color: {rgba(1)}; background: {solid}; border: 1px solid {rgba(0.3)};
            selection-background-color: {rgba(0.16)}; selection-color: {rgba(1)}; outline: none; }}
        QListWidget {{ color: {rgba(1)}; background: transparent; border: none; outline: none; }}
        QListWidget::item {{ min-height: 32px; padding: 0 10px; border-radius: 9px; }}
        QListWidget::item:hover {{ background: {rgba(0.09)}; }}
        QListWidget::item:selected {{ background: {rgba(0.18)}; color: {rgba(1)}; }}
        QScrollBar:vertical {{ background: transparent; width: 8px; margin: 2px 0; }}
        QScrollBar::handle:vertical {{ background: {rgba(0.35)}; border-radius: 3px; min-height: 32px; margin: 0 1px; }}
        QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{
            background: none; height: 0; }}
        QSlider::groove:horizontal {{ height: 4px; border-radius: 2px; background: {rgba(0.28)}; }}
        QSlider::sub-page:horizontal {{ background: {rgba(0.9)}; border-radius: 2px; }}
        QSlider::handle:horizontal {{
            width: 20px; height: 20px; margin: -8px 0; border-radius: 10px; background: {rgba(1)}; }}
        QSlider::handle:horizontal:focus {{ border: 3px solid {rgba(0.5, True)}; width: 14px; height: 14px; }}
    """
