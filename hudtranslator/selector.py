from __future__ import annotations

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QFontMetricsF, QGuiApplication, QPainter, QPainterPath
from PySide6.QtWidgets import QWidget

from . import win32
from .capture import to_physical
from .overlay import draw_corners
from .widgets import ui_font

MIN_WIDTH, MIN_HEIGHT = 40, 16
HINT = "Drag over the text to translate. Press Esc to cancel."


class Selector(QObject):
    """Dims every screen and lets the user drag out an area on one of them."""

    selected = Signal(object, object)  # Rect in physical pixels, QScreen
    cancelled = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._sheets: list[_Sheet] = []

    @property
    def active(self) -> bool:
        return bool(self._sheets)

    def open(self) -> None:
        if self.active:
            return
        self._sheets = [_Sheet(self, screen) for screen in QGuiApplication.screens()]
        for sheet in self._sheets:
            sheet.show()
        under = QGuiApplication.screenAt(QCursor.pos())
        front = next((s for s in self._sheets if s.target is under), self._sheets[0])
        front.activateWindow()
        front.setFocus()

    def close(self) -> None:
        sheets, self._sheets = self._sheets, []
        for sheet in sheets:
            sheet.close()

    def finish(self, sheet: _Sheet, area: QRectF) -> None:
        screen = sheet.target
        origin = screen.geometry().topLeft()
        region = to_physical(
            origin.x() + area.x(), origin.y() + area.y(), area.width(), area.height(),
            (origin.x(), origin.y()), screen.devicePixelRatio())
        self.close()
        self.selected.emit(region, screen)

    def cancel(self) -> None:
        self.close()
        self.cancelled.emit()


class _Sheet(QWidget):
    def __init__(self, owner: Selector, screen) -> None:
        super().__init__(None, (Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                                | Qt.WindowType.WindowStaysOnTopHint))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle("Select an area")
        self.setAccessibleName(HINT)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setGeometry(screen.geometry())
        self.target = screen
        self._owner = owner
        self._start: QPointF | None = None
        self._area = QRectF()

    def showEvent(self, event) -> None:
        win32.hide_from_capture(self)
        super().showEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._start = event.position()
            self._area = QRectF(self._start, self._start)
        elif event.button() == Qt.MouseButton.RightButton:
            self._owner.cancel()

    def mouseMoveEvent(self, event) -> None:
        if self._start is not None:
            self._area = QRectF(self._start, event.position()).normalized() & QRectF(self.rect())
            self.update()

    def mouseReleaseEvent(self, event) -> None:
        if self._start is None:
            return
        self._start = None
        if self._area.width() >= MIN_WIDTH and self._area.height() >= MIN_HEIGHT:
            self._owner.finish(self, self._area)
        else:
            self._area = QRectF()  # a stray click, let them try again
            self.update()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self._owner.cancel()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        # Windows lets clicks fall through fully clear pixels, so the hole keeps
        # an alpha of 1.
        painter.fillRect(self.rect(), QColor(0, 0, 0, 1))
        shade = QPainterPath()
        shade.addRect(QRectF(self.rect()))
        if not self._area.isEmpty():
            hole = QPainterPath()
            hole.addRoundedRect(self._area, 6, 6)
            shade = shade.subtracted(hole)
        painter.fillPath(shade, QColor(8, 10, 14, 120))
        if self._start is not None and not self._area.isEmpty():
            draw_corners(painter, self._area, 1.0)
            return
        font = ui_font(16, QFont.Weight.Medium)
        size = QFontMetricsF(font).boundingRect(HINT)
        pill = QRectF(0, 0, size.width() + 44, 44)
        pill.moveCenter(QPointF(self.width() / 2, self.height() * 0.16))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(17, 20, 26, 225))
        painter.drawRoundedRect(pill, 22, 22)
        painter.setPen(QColor("white"))
        painter.setFont(font)
        painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, HINT)
