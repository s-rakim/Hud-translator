from __future__ import annotations

import os
from pathlib import Path

import numpy as np

from .layout import Line, Rect

MIN_SCORE = 0.6


class OcrUnavailable(Exception):
    """Carries a message written for the user."""


class Reader:
    """Loads one recognition model at a time and swaps it when the language changes."""

    def __init__(self, model_dir: Path):
        self.model_dir = model_dir
        self._pack: str | None = None
        self._engine = None

    def is_ready(self, pack: str) -> bool:
        return self._pack == pack

    def load(self, pack: str) -> None:
        if self._pack == pack:
            return
        # Imported late: onnxruntime takes a moment, and the bar should show first.
        from rapidocr import LangRec, ModelType, OCRVersion, RapidOCR

        params = {
            "Global.log_level": "critical",
            "Global.text_score": MIN_SCORE,
            # The default of 736 blows a subtitle strip up to ten times its
            # size. 160 reads the same text about thirteen times faster.
            "Det.limit_side_len": 160,
            # Leave half the cores to the game.
            "EngineConfig.onnxruntime.intra_op_num_threads": max(2, (os.cpu_count() or 4) // 2),
        }
        if pack != "multi":
            self.model_dir.mkdir(parents=True, exist_ok=True)
            params |= {
                "Global.model_root_dir": str(self.model_dir),
                "Rec.lang_type": LangRec(pack),
                "Rec.ocr_version": OCRVersion.PPOCRV5,
                "Rec.model_type": ModelType.MOBILE,
            }
        try:
            self._engine = RapidOCR(params=params)
        except Exception as exc:
            raise OcrUnavailable(
                "Couldn't load the text model for this language. "
                "Check your connection and try again.") from exc
        self._pack = pack

    def read(self, image: np.ndarray) -> list[Line]:
        """Takes a BGR image, returns text lines with boxes in image pixels."""
        result = self._engine(image, use_cls=False)
        if result is None or result.txts is None or result.boxes is None:
            return []
        lines = []
        for quad, text, score in zip(result.boxes, result.txts, result.scores):
            if score < MIN_SCORE or not text.strip():
                continue
            quad = np.asarray(quad)
            x, y = np.floor(quad.min(axis=0)).astype(int)
            right, bottom = np.ceil(quad.max(axis=0)).astype(int)
            lines.append(Line(text.strip(), Rect(int(x), int(y), int(right - x), int(bottom - y))))
        return lines
