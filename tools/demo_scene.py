"""A pretend Japanese game screen to point the translator at. Esc closes it."""
import math
import sys

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath
from PySide6.QtWidgets import QApplication, QWidget

MENU = ("はじめから", "つづきから", "設定")
STORY = ("昔々、小さな村に勇者が住んでいました。", "ある日、北の森から魔物がやってきた。")


class Scene(QWidget):
    def __init__(self) -> None:
        super().__init__(None, Qt.WindowType.FramelessWindowHint)
        self.setWindowTitle("Demo scene")

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.close()

    def paintEvent(self, event) -> None:
        w, h = self.width(), self.height()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        sky = QLinearGradient(0, 0, 0, h)
        for stop, color in ((0, "#24365e"), (0.45, "#c7705a"), (0.62, "#f2c078"), (1, "#2b2230")):
            sky.setColorAt(stop, QColor(color))
        painter.fillRect(self.rect(), sky)
        painter.setBrush(QColor("#ffe9bd"))
        painter.drawEllipse(QPoint(int(w * 0.7), int(h * 0.5)), 64, 64)
        for i, (color, base, swing) in enumerate((
                ("#6b4a63", 0.60, 60), ("#44334f", 0.70, 80), ("#241d33", 0.80, 60))):
            hill = QPainterPath(QPointF(0, h))
            for x in range(0, w + 20, 20):
                hill.lineTo(x, h * base + swing * math.sin(x / (140 - 30 * i) + i) * math.cos(x / 77 + i))
            hill.lineTo(w, h)
            painter.setBrush(QColor(color))
            painter.drawPath(hill)
        painter.setBrush(QColor("#f3efe4"))
        painter.drawRect(60, 130, 300, 180)
        font = QFont()
        font.setFamilies(["Yu Gothic UI", "Meiryo", "MS Gothic", "Noto Sans CJK JP"])
        font.setPixelSize(28)
        painter.setFont(font)
        painter.setPen(QColor("#22262e"))
        for i, text in enumerate(MENU):
            painter.drawText(QRectF(84, 144 + i * 52, 270, 48), Qt.AlignmentFlag.AlignVCenter, text)
        painter.setPen(QColor("white"))
        for i, text in enumerate(STORY):
            painter.drawText(QRectF(130, h - 170 + i * 44, w, 44), Qt.AlignmentFlag.AlignVCenter, text)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    scene = Scene()
    scene.setGeometry(app.primaryScreen().geometry())
    scene.show()
    sys.exit(app.exec())
