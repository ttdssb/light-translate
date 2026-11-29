from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from PIL import Image


@dataclass
class OCRResult:
    text: str
    lines: list[str]
    elapsed_ms: int


class OfflineOCREngine:
    """Lazy-loaded offline OCR powered by RapidOCR (ONNX Runtime)."""

    def __init__(self) -> None:
        self._engine: Any | None = None

    def _ensure_loaded(self) -> Any:
        if self._engine is None:
            from rapidocr_onnxruntime import RapidOCR

            self._engine = RapidOCR()
        return self._engine

    def recognize(self, image: Image.Image) -> OCRResult:
        import time
        import numpy as np

        start = time.perf_counter()
        engine = self._ensure_loaded()
        rgb = image.convert("RGB")
        arr = np.array(rgb)
        result, _ = engine(arr)
        lines: list[str] = []
        if result:
            for item in result:
                # RapidOCR returns [box, text, score]
                if len(item) >= 2 and item[1]:
                    lines.append(str(item[1]).strip())
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        return OCRResult(text="\n".join(lines), lines=lines, elapsed_ms=elapsed_ms)
