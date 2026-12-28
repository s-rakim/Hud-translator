"""Draws the app icon with the app's own glass renderer: a lens over two scripts."""
import os
import sys
from pathlib import Path

import cv2
import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).parents[1]))

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QImage, QLinearGradient, QPainter

from hudtranslator.glass import Pane, Tone, render

SIZE = 512
app = QGuiApplication([])


def canvas() -> QImage:
    image = QImage(SIZE, SIZE, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    return image


def array(image: QImage) -> np.ndarray:
    return np.frombuffer(image.constBits(), np.uint8).reshape(SIZE, SIZE, 4).copy()


back = canvas()
painter = QPainter(back)
painter.setRenderHint(QPainter.RenderHint.Antialiasing)
sky = QLinearGradient(QPointF(0, 0), QPointF(SIZE * 0.35, SIZE))
for stop, color in ((0, "#1d4f7c"), (0.5, "#e2725b"), (1, "#f7c873")):
    sky.setColorAt(stop, QColor(color))
painter.setBrush(sky)
painter.setPen(Qt.PenStyle.NoPen)
painter.drawRoundedRect(QRectF(16, 16, 480, 480), 112, 112)
font = QFont("Noto Sans CJK JP")
font.setPixelSize(250)
font.setWeight(QFont.Weight.Bold)
painter.setFont(font)
painter.setPen(QColor("#fff6e6"))
painter.drawText(QRectF(44, 28, 260, 300), Qt.AlignmentFlag.AlignCenter, "文")
painter.end()

pixels = array(back)
pane = Pane(292, 236, radius=84, bezel=58, depth=70, blur=7, contrast=2.2, shadow=26)
x, y, b, s = 178, 226, pane.bleed, pane.shadow
padded = cv2.copyMakeBorder(pixels[..., :3], 64, 64, 64, 64, cv2.BORDER_REPLICATE)
patch = padded[64 + y - b:64 + y + pane.h + b, 64 + x - b:64 + x + pane.w + b]
lens = render(np.ascontiguousarray(patch), pane, Tone(light=False)).astype(np.float32)
top, left = y - s, x - s
spot = pixels[top:top + lens.shape[0], left:left + lens.shape[1]]
lens = lens[:spot.shape[0], :spot.shape[1]]
spot[:] = np.clip(spot * (1 - lens[..., 3:] / 255) + lens, 0, 255).astype(np.uint8)

final = QImage(pixels.tobytes(), SIZE, SIZE, SIZE * 4, QImage.Format.Format_ARGB32_Premultiplied).copy()
painter = QPainter(final)
painter.setRenderHint(QPainter.RenderHint.Antialiasing)
font = QFont("Inter")
font.setPixelSize(190)
font.setWeight(QFont.Weight.Bold)
painter.setFont(font)
painter.setPen(QColor("white"))
painter.drawText(QRectF(x, y, pane.w, pane.h), Qt.AlignmentFlag.AlignCenter, "A")
painter.end()

icons = Path(__file__).parents[1] / "hudtranslator" / "icons"
final.scaled(256, 256, mode=Qt.TransformationMode.SmoothTransformation).save(str(icons / "app.png"))

from PIL import Image

Image.open(icons / "app.png").save(
    icons / "app.ico", sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128, 256)])
