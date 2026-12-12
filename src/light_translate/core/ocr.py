from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from PIL import Image


@dataclass
class OCRBlock:
    """A recognized text region with pixel bounding box (x1, y1, x2, y2)."""

    text: str
    bbox: tuple[int, int, int, int]
    score: float = 1.0


@dataclass
class OCRResult:
    text: str
    lines: list[str]
    elapsed_ms: int
    blocks: list[OCRBlock] = field(default_factory=list)


def _merge_paragraph_blocks(raw_blocks: list[OCRBlock]) -> list[OCRBlock]:
    """Group vertically adjacent, horizontally aligned OCR lines into clean paragraph blocks.

    This dramatically improves translation fluency for wrapped multi-line sentences while
    keeping separate buttons, labels, and columns as distinct overlay boxes.
    """
    if len(raw_blocks) <= 1:
        return raw_blocks

    # Sort top-to-bottom, then left-to-right
    ordered = sorted(raw_blocks, key=lambda b: (b.bbox[1], b.bbox[0]))
    merged: list[OCRBlock] = []

    for blk in ordered:
        x1, y1, x2, y2 = blk.bbox
        bh = max(1, y2 - y1)
        bw = max(1, x2 - x1)

        best_idx = -1
        for idx in range(len(merged) - 1, -1, -1):
            prev = merged[idx]
            px1, py1, px2, py2 = prev.bbox
            # Approximate previous line height using last line or average
            prev_lines = prev.text.count("\n") + 1
            prev_line_h = max(1.0, (py2 - py1) / prev_lines)
            ref_h = max(prev_line_h, float(bh))

            v_gap = y1 - py2
            if v_gap < -ref_h * 0.35 or v_gap > ref_h * 0.72:
                continue

            # Height consistency (avoid merging heading with body text)
            height_ratio = max(prev_line_h, float(bh)) / max(1.0, min(prev_line_h, float(bh)))
            if height_ratio > 1.55:
                continue

            # Horizontal overlap or similar left margin
            inter = min(x2, px2) - max(x1, px1)
            min_w = min(bw, max(1, px2 - px1))
            left_close = abs(x1 - px1) <= ref_h * 2.5
            overlap_ok = inter > min_w * 0.35
            if left_close and overlap_ok:
                best_idx = idx
                break

        if best_idx >= 0:
            prev = merged[best_idx]
            px1, py1, px2, py2 = prev.bbox
            # Join wrapped English lines with space, CJK lines directly
            last_ch = prev.text.rstrip()[-1] if prev.text.rstrip() else ""
            first_ch = blk.text.lstrip()[0] if blk.text.lstrip() else ""
            joiner = " " if (ord(last_ch) < 128 and ord(first_ch) < 128) else ""
            merged[best_idx] = OCRBlock(
                text=f"{prev.text.rstrip()}{joiner}{blk.text.lstrip()}",
                bbox=(min(px1, x1), min(py1, y1), max(px2, x2), max(py2, y2)),
                score=(prev.score + blk.score) / 2.0,
            )
        else:
            merged.append(blk)

    return merged


class OfflineOCREngine:
    """Lazy-loaded offline OCR powered by RapidOCR (ONNX Runtime) returning bounding boxes."""

    def __init__(self) -> None:
        self._engine: Any | None = None

    def _ensure_loaded(self) -> Any:
        if self._engine is None:
            from rapidocr_onnxruntime import RapidOCR

            # Limit ONNX threads so OCR never starves the Windows UI thread
            try:
                self._engine = RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)
            except TypeError:
                self._engine = RapidOCR()
        return self._engine

    def recognize(self, image: Image.Image) -> OCRResult:
        import numpy as np

        start = time.perf_counter()
        engine = self._ensure_loaded()
        rgb = image.convert("RGB")
        w, h = rgb.size
        arr = np.array(rgb)
        result, _ = engine(arr)

        lines: list[str] = []
        raw_blocks: list[OCRBlock] = []
        if result:
            for item in result:
                # RapidOCR returns [box_4pts, text, score]
                if len(item) >= 2 and item[1]:
                    txt = str(item[1]).strip()
                    if not txt:
                        continue
                    lines.append(txt)
                    pts = item[0]
                    xs = [int(round(p[0])) for p in pts]
                    ys = [int(round(p[1])) for p in pts]
                    x1 = max(0, min(xs))
                    y1 = max(0, min(ys))
                    x2 = min(w, max(xs))
                    y2 = min(h, max(ys))
                    score = float(item[2]) if len(item) >= 3 and item[2] is not None else 1.0
                    if x2 > x1 and y2 > y1:
                        raw_blocks.append(OCRBlock(text=txt, bbox=(x1, y1, x2, y2), score=score))

        blocks = _merge_paragraph_blocks(raw_blocks)
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        return OCRResult(
            text="\n".join(b.text for b in blocks) if blocks else "\n".join(lines),
            lines=lines,
            elapsed_ms=elapsed_ms,
            blocks=blocks,
        )
