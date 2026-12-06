from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image
from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetrics, QImage, QPainter, QPen, QPixmap

from light_translate.core.ocr import OCRBlock

_RESOLVED_FONT_FAMILY: str | None = None


def _get_font_family() -> str:
    global _RESOLVED_FONT_FAMILY
    if _RESOLVED_FONT_FAMILY is not None:
        return _RESOLVED_FONT_FAMILY

    families = set(QFontDatabase.families())
    for preferred in ("Microsoft YaHei UI", "Microsoft YaHei", "SimHei", "PingFang SC", "Noto Sans CJK SC"):
        if preferred in families:
            _RESOLVED_FONT_FAMILY = preferred
            return preferred

    # Fallback: load Windows YaHei / SimHei font file directly (also makes offscreen tests render CJK)
    for font_path in (
        Path("C:/Windows/Fonts/msyh.ttc"),
        Path("C:/Windows/Fonts/msyhbd.ttc"),
        Path("C:/Windows/Fonts/simhei.ttf"),
    ):
        if font_path.exists():
            fid = QFontDatabase.addApplicationFont(str(font_path))
            loaded = QFontDatabase.applicationFontFamilies(fid)
            if loaded:
                _RESOLVED_FONT_FAMILY = loaded[0]
                return _RESOLVED_FONT_FAMILY

    _RESOLVED_FONT_FAMILY = "Microsoft YaHei UI"
    return _RESOLVED_FONT_FAMILY


@dataclass
class TranslatedBlock:
    block: OCRBlock
    translated_text: str


def _sample_background_rgb(arr: np.ndarray, bbox: tuple[int, int, int, int]) -> tuple[int, int, int]:
    """Sample median RGB along a thin ring around the text box for clean in-place cover."""
    h, w, _ = arr.shape
    x1, y1, x2, y2 = bbox
    pad = 3
    ox1 = max(0, x1 - pad)
    oy1 = max(0, y1 - pad)
    ox2 = min(w, x2 + pad)
    oy2 = min(h, y2 + pad)

    samples = []
    if oy1 < y1:
        samples.append(arr[oy1:y1, ox1:ox2].reshape(-1, 3))
    if y2 < oy2:
        samples.append(arr[y2:oy2, ox1:ox2].reshape(-1, 3))
    if ox1 < x1:
        samples.append(arr[y1:y2, ox1:x1].reshape(-1, 3))
    if x2 < ox2:
        samples.append(arr[y1:y2, x2:ox2].reshape(-1, 3))

    if samples:
        ring = np.concatenate(samples, axis=0)
        if ring.size > 0:
            med = np.median(ring, axis=0)
            return int(med[0]), int(med[1]), int(med[2])

    # Fallback: median of box itself
    patch = arr[max(0, y1) : min(h, y2), max(0, x1) : min(w, x2)].reshape(-1, 3)
    if patch.size > 0:
        med = np.median(patch, axis=0)
        return int(med[0]), int(med[1]), int(med[2])
    return 255, 255, 255


def _fit_font_size(text: str, box_w: int, box_h: int, max_px: int, min_px: int = 11) -> tuple[QFont, QRect]:
    """Binary-search the largest readable pixel font size that fits cleanly inside (box_w, box_h)."""
    family = _get_font_family()
    flags = int(Qt.TextFlag.TextWordWrap | Qt.TextFlag.TextWrapAnywhere)
    lo = min_px
    hi = max(min_px, max_px)
    best_px = min_px
    best_rect = QRect(0, 0, box_w, box_h)

    while lo <= hi:
        mid = (lo + hi) // 2
        font = QFont(family)
        font.setPixelSize(mid)
        fm = QFontMetrics(font)
        br = fm.boundingRect(QRect(0, 0, max(16, box_w), 10000), flags, text)
        if br.height() <= box_h and br.width() <= box_w + 4:
            best_px = mid
            best_rect = br
            lo = mid + 1
        else:
            hi = mid - 1

    final_font = QFont(family)
    final_font.setPixelSize(best_px)
    fm = QFontMetrics(final_font)
    best_rect = fm.boundingRect(QRect(0, 0, max(16, box_w), 10000), flags, text)
    return final_font, best_rect


def render_translated_image(
    source_image: Image.Image,
    translated_blocks: list[TranslatedBlock],
) -> QPixmap:
    """Render translated text directly onto the screenshot at each OCR bounding box."""
    rgb = source_image.convert("RGB")
    w, h = rgb.size
    arr = np.array(rgb)

    # Build QPixmap cleanly from RGB bytes (copy ensures buffer safety)
    qimg = QImage(rgb.tobytes("raw", "RGB"), w, h, w * 3, QImage.Format.Format_RGB888).copy()
    pixmap = QPixmap.fromImage(qimg)

    if not translated_blocks:
        return pixmap

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)

    for item in translated_blocks:
        txt = item.translated_text.strip()
        if not txt:
            continue

        x1, y1, x2, y2 = item.block.bbox
        bw = max(24, x2 - x1)
        bh = max(16, y2 - y1)

        r, g, b = _sample_background_rgb(arr, item.block.bbox)
        lum = 0.299 * r + 0.587 * g + 0.114 * b
        is_light = lum >= 140.0

        text_color = QColor("#141923") if is_light else QColor("#F8FAFC")
        # 100% opaque sampled background fill completely erases original text underneath
        bg_color = QColor(r, g, b, 255)
        border_color = (
            QColor(max(0, r - 20), max(0, g - 20), max(0, b - 20), 110)
            if is_light
            else QColor(min(255, r + 28), min(255, g + 28), min(255, b + 28), 110)
        )

        # Estimate comfortable upper bound for font size from original box height
        pad_x = 4
        pad_y = 2
        inner_w = max(20, bw - pad_x * 2)
        inner_h = max(14, bh - pad_y * 2)
        est_max_px = max(12, min(42, int(bh * 0.78)))

        font, needed_rect = _fit_font_size(txt, inner_w, inner_h, max_px=est_max_px, min_px=11)

        # Cover slightly beyond OCR bbox (3px) so descenders/ascenders of original text never peek out
        draw_x1 = max(1, x1 - 3)
        draw_y1 = max(1, y1 - 3)
        draw_w = min(w - draw_x1 - 1, max(bw + 6, needed_rect.width() + pad_x * 2 + 6))
        draw_h = min(h - draw_y1 - 1, max(bh + 6, needed_rect.height() + pad_y * 2 + 6))

        # Re-fit if we expanded horizontally
        if draw_w > bw + 4:
            font, needed_rect = _fit_font_size(
                txt,
                max(20, draw_w - pad_x * 2),
                max(14, draw_h - pad_y * 2),
                max_px=est_max_px,
                min_px=11,
            )

        bg_rect = QRectF(draw_x1, draw_y1, draw_w, draw_h)
        radius = min(6.0, draw_h * 0.2)

        painter.setBrush(bg_color)
        painter.setPen(QPen(border_color, 1.0))
        painter.drawRoundedRect(bg_rect, radius, radius)

        painter.setFont(font)
        painter.setPen(text_color)
        text_rect = QRect(
            int(draw_x1 + pad_x),
            int(draw_y1 + pad_y),
            max(16, int(draw_w - pad_x * 2)),
            max(12, int(draw_h - pad_y * 2)),
        )
        single_line = needed_rect.height() <= QFontMetrics(font).height() * 1.4
        align = (
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            if single_line
            else Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop
        )
        flags = int(align | Qt.TextFlag.TextWordWrap | Qt.TextFlag.TextWrapAnywhere)
        painter.drawText(text_rect, flags, txt)

    painter.end()
    return pixmap
