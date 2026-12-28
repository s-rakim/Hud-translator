"""Liquid glass, rendered from the pixels behind the window.

Each pane is a slab with a rounded, convex rim. Rays are bent at the rim with
Snell's law, a little more for blue than for red, and the flat middle is only
blurred. The tint then adapts until the text on top has enough contrast.

Everything that depends only on a pane's shape is computed once and cached, so
a frame costs one blur, three remaps and a blend.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import cv2
import numpy as np

REFRACTIVE_INDEX = 1.5
DISPERSION = 0.10
SATURATION = 1.45
LIGHT = np.array([-0.55, -0.835], np.float32)  # from the upper left

# BGR
DARK_TINT = np.array([26, 20, 17], np.float32)
LIGHT_TINT = np.array([252, 250, 248], np.float32)
DARK_INK = (17, 20, 26)  # RGB, text on light glass
LIGHT_INK = (255, 255, 255)

_LUMA = np.array([0.0722, 0.7152, 0.2126], np.float32)


@dataclass(frozen=True)
class Pane:
    """Shape of one piece of glass, in physical pixels."""
    w: int
    h: int
    radius: float
    bezel: float
    depth: float         # furthest a ray is pushed sideways at the rim
    blur: float
    contrast: float      # text contrast the tint has to guarantee
    shadow: int = 0      # transparent margin around the pane that holds its shadow

    @property
    def bleed(self) -> int:
        """Extra backdrop needed around the pane so that blurring has neighbours."""
        return int(np.ceil(self.blur * 2)) + 2


@dataclass(frozen=True)
class _Shape:
    offset_x: np.ndarray
    offset_y: np.ndarray
    mask: np.ndarray
    rim: np.ndarray
    shade: np.ndarray
    shadow: np.ndarray


def _distance(w: int, h: int, radius: float, margin: int = 0):
    """Signed distance to a rounded rect (negative inside) and its outward normal."""
    xs = np.arange(-margin, w + margin, dtype=np.float32) + 0.5 - w / 2
    ys = np.arange(-margin, h + margin, dtype=np.float32) + 0.5 - h / 2
    px, py = np.meshgrid(xs, ys)
    qx = np.abs(px) - (w / 2 - radius)
    qy = np.abs(py) - (h / 2 - radius)
    ox, oy = np.maximum(qx, 0), np.maximum(qy, 0)
    outside = np.hypot(ox, oy)
    dist = outside + np.minimum(np.maximum(qx, qy), 0) - radius
    corner = outside > 1e-6
    safe = np.where(corner, outside, 1)
    nx = np.where(corner, ox / safe, (qx >= qy).astype(np.float32))
    ny = np.where(corner, oy / safe, (qx < qy).astype(np.float32))
    return dist, nx * np.sign(px), ny * np.sign(py)


def _bend(t: np.ndarray) -> np.ndarray:
    """Sideways shift of a ray entering the rim, 1 at the edge and 0 where it flattens."""
    t = np.clip(t, 0.02, 1)
    u = 1 - t
    height = (1 - u ** 4) ** 0.25
    slope = u ** 3 / np.maximum((1 - u ** 4) ** 0.75, 1e-4)
    incoming = np.arctan(slope)
    refracted = np.arcsin(np.sin(incoming) / REFRACTIVE_INDEX)
    shift = np.tan(incoming - refracted) * (0.35 + height)
    return shift / shift.max()


@lru_cache(maxsize=256)
def _shape(w: int, h: int, radius: float, bezel: float, depth: float, shadow: int) -> _Shape:
    radius = min(radius, w / 2, h / 2)
    bezel = max(1.0, min(bezel, w / 2, h / 2))
    dist, nx, ny = _distance(w, h, radius)
    inside = np.maximum(-dist, 0)
    t = np.clip(inside / bezel, 0, 1)
    push = np.where(t < 1, _bend(t), 0) * depth

    facing = np.abs(nx * LIGHT[0] + ny * LIGHT[1])
    line = np.clip(1.6 - inside, 0, 1)
    glow = (1 - t) ** 3
    rim = np.clip(line * (0.22 + 0.68 * facing ** 2) + glow * 0.16 * facing, 0, 1)
    # The side away from the light is slightly darker just inside the rim.
    shade = glow * 0.18 * np.clip(nx * -LIGHT[0] + ny * -LIGHT[1], 0, 1)

    if shadow:
        big, _, _ = _distance(w, h, radius, shadow)
        soft = cv2.GaussianBlur(np.clip(0.5 - big, 0, 1), (0, 0), shadow / 3)
        drop = max(1, shadow // 4)
        soft = np.vstack([np.zeros((drop, soft.shape[1]), np.float32), soft[:-drop]]) * 0.34
    else:
        soft = np.zeros((h, w), np.float32)
    return _Shape(
        offset_x=(-nx * push).astype(np.float32), offset_y=(-ny * push).astype(np.float32),
        mask=np.clip(0.5 - dist, 0, 1).astype(np.float32), rim=rim.astype(np.float32),
        shade=shade.astype(np.float32), shadow=soft.astype(np.float32))


def _to_linear(v):
    v = np.asarray(v, np.float32) / 255
    return np.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)


def _from_linear(v: float) -> float:
    return 255 * (12.92 * v if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055)


def luminance(bgr: np.ndarray) -> np.ndarray:
    return _to_linear(bgr) @ _LUMA


def contrast(a: float, b: float) -> float:
    high, low = max(a, b), min(a, b)
    return (high + 0.05) / (low + 0.05)


def pick_tone(backdrop: np.ndarray, was_light: bool | None) -> bool:
    """True for light glass. The gap between thresholds stops it flickering."""
    level = float(luminance(_thumb(backdrop)).mean())
    if was_light is None:
        return level > 0.40
    return level > 0.28 if was_light else level > 0.50


def _thumb(image: np.ndarray) -> np.ndarray:
    h, w = image.shape[:2]
    return cv2.resize(image, (min(w, 48), min(h, 24)), interpolation=cv2.INTER_AREA)


def tint_strength(image: np.ndarray, light: bool, target: float) -> float:
    """Least tint that keeps text at the target contrast over the worst pixels."""
    tint = LIGHT_TINT if light else DARK_TINT
    levels = luminance(image[::2, ::2].reshape(-1, 3))
    if light:
        worst = _from_linear(float(np.percentile(levels, 1)))
        ink = float(luminance(np.array(DARK_INK[::-1], np.float32)))
        limit = _from_linear(min(1.0, target * (ink + 0.05) - 0.05))
        need = (limit - worst) / max(1.0, float(tint @ _LUMA) - worst)
    else:
        worst = _from_linear(float(np.percentile(levels, 99)))
        limit = _from_linear(max(0.0, 1.05 / target - 0.05))
        need = (worst - limit) / max(1.0, worst - float(tint @ _LUMA))
    return float(np.clip(need, 0.16, 0.94))


@dataclass
class Tone:
    """What a pane remembers between frames so that changes ease in."""
    light: bool | None = None
    strength: float | None = None


def render(backdrop: np.ndarray, pane: Pane, tone: Tone) -> np.ndarray:
    """backdrop covers the pane plus pane.bleed on every side.

    Returns premultiplied BGRA covering the pane plus pane.shadow on every side.
    """
    shape = _shape(pane.w, pane.h, pane.radius, pane.bezel, pane.depth, pane.shadow)

    # A wide blur doesn't need full resolution, and shrinking first is far cheaper.
    scale = max(1, int(pane.blur / 2.5))
    small = backdrop
    if scale > 1:
        small = cv2.resize(backdrop, None, fx=1 / scale, fy=1 / scale, interpolation=cv2.INTER_AREA)
    if pane.blur > 0.3:
        small = cv2.GaussianBlur(small, (0, 0), pane.blur / scale)
    grey = (1 - SATURATION) * np.tile(_LUMA, (3, 1))
    small = cv2.transform(small, (grey + SATURATION * np.eye(3)).astype(np.float32))

    fx, fy = small.shape[1] / backdrop.shape[1], small.shape[0] / backdrop.shape[0]
    base_x = np.arange(pane.w, dtype=np.float32)[None, :] + pane.bleed + 0.5
    base_y = np.arange(pane.h, dtype=np.float32)[:, None] + pane.bleed + 0.5
    channels = []
    for index, spread in enumerate((1 + DISPERSION, 1.0, 1 - DISPERSION)):
        channels.append(cv2.remap(
            cv2.extractChannel(small, index),
            (base_x + shape.offset_x * spread) * fx - 0.5,
            (base_y + shape.offset_y * spread) * fy - 0.5,
            cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE))
    body = cv2.merge(channels)

    tone.light = pick_tone(body, tone.light)
    need = tint_strength(body, tone.light, pane.contrast)
    # Easing down is fine. Easing up would leave text unreadable for a few frames.
    if tone.strength is None or need >= tone.strength:
        tone.strength = need
    else:
        tone.strength += (need - tone.strength) * 0.25
    tint = LIGHT_TINT if tone.light else DARK_TINT
    body = body.astype(np.float32) * (1 - tone.strength) + tint * tone.strength
    body *= 1 - shape.shade[..., None]
    body += (255 - body) * shape.rim[..., None]
    return _compose(body, shape, pane)


def render_still(pane: Pane) -> np.ndarray:
    """Plain dark glass, for when the pixels behind the window can't be read."""
    shape = _shape(pane.w, pane.h, pane.radius, pane.bezel, pane.depth, pane.shadow)
    body = np.broadcast_to(DARK_TINT + 14, (pane.h, pane.w, 3)).astype(np.float32)
    body = body + (255 - body) * shape.rim[..., None]
    return _compose(body, shape, pane, opacity=0.93)


def _compose(body: np.ndarray, shape: _Shape, pane: Pane, opacity: float = 1.0) -> np.ndarray:
    s = pane.shadow
    out = np.zeros((pane.h + 2 * s, pane.w + 2 * s, 4), np.float32)
    out[..., 3] = shape.shadow * 255
    mask = shape.mask * np.maximum(opacity, shape.rim) if opacity < 1 else shape.mask
    inner = out[s:s + pane.h, s:s + pane.w]
    inner[..., 3] = inner[..., 3] * (1 - mask) + 255 * mask
    inner[..., :3] = body * mask[..., None]
    np.minimum(out, 255, out=out)
    # Premultiplied formats need every channel at or below alpha.
    out = out.astype(np.uint8)
    np.minimum(out[..., :3], out[..., 3:], out=out[..., :3])
    return np.ascontiguousarray(out)
