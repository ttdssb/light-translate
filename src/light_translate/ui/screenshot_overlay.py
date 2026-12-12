from __future__ import annotations

import io
import threading
import time
from typing import Any, Callable

from PIL import Image
from PySide6.QtCore import QBuffer, QIODevice, QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from light_translate.core.detector import SUPPORTED_LANGUAGES, detect_language, language_name, smart_target_language
from light_translate.core.image_renderer import TranslatedBlock, render_translated_image
from light_translate.core.ocr import OCRBlock, OCRResult, OfflineOCREngine
from light_translate.core.translator import TranslationResult


def _qpixmap_to_pil(pixmap: QPixmap) -> Image.Image:
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    pixmap.save(buf, "PNG")
    data = bytes(buf.data())
    return Image.open(io.BytesIO(data)).convert("RGB")


class ScreenshotOverlay(QWidget):
    """Full-screen translucent snipping overlay without sub-pixel jitter."""

    captured = Signal(object, object)  # PIL.Image, QPixmap
    cancelled = Signal()

    def __init__(self) -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool,
        )
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setMouseTracking(True)

        self._full_pixmap: QPixmap | None = None
        self._origin: QPoint | None = None
        self._current: QPoint | None = None
        self._selecting = False
        self._virtual_rect = QRect()

    def begin_capture(self) -> None:
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        if screen is None:
            self.cancelled.emit()
            return

        geom = screen.geometry()
        self._virtual_rect = geom
        self._full_pixmap = screen.grabWindow(0)
        self._origin = None
        self._current = None
        self._selecting = False

        self.setGeometry(geom)
        self.show()
        self.raise_()
        self.activateWindow()
        self.update()

    def _selection_rect(self) -> QRect:
        if self._origin is None or self._current is None:
            return QRect()
        return QRect(self._origin, self._current).normalized().intersected(self.rect())

    def paintEvent(self, event) -> None:
        if self._full_pixmap is None:
            return
        painter = QPainter(self)
        # Draw captured screen ONCE at exact widget bounds (zero sub-pixel jitter!)
        painter.drawPixmap(self.rect(), self._full_pixmap)

        veil = QColor(10, 16, 28, 125)
        sel = self._selection_rect()
        if not sel.isNull() and sel.width() > 3 and sel.height() > 3:
            w, h = self.width(), self.height()
            if sel.top() > 0:
                painter.fillRect(0, 0, w, sel.top(), veil)
            if sel.bottom() + 1 < h:
                painter.fillRect(0, sel.bottom() + 1, w, h - sel.bottom() - 1, veil)
            if sel.left() > 0:
                painter.fillRect(0, sel.top(), sel.left(), sel.height(), veil)
            if sel.right() + 1 < w:
                painter.fillRect(sel.right() + 1, sel.top(), w - sel.right() - 1, sel.height(), veil)

            pen = QPen(QColor("#2468F2"), 2)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(sel)

            badge_text = f"{sel.width()} × {sel.height()}  |  松开直接译图  ·  右键/ESC取消"
            fm = painter.fontMetrics()
            tw = fm.horizontalAdvance(badge_text) + 18
            th = fm.height() + 10
            bx = max(8, min(sel.x(), w - tw - 8))
            by = sel.y() - th - 6 if sel.y() - th - 6 >= 8 else sel.bottom() + 6
            painter.setBrush(QColor(22, 30, 46, 215))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(bx, by, tw, th, 6, 6)
            painter.setPen(QColor("#FFFFFF"))
            painter.drawText(QRect(bx, by, tw, th), Qt.AlignmentFlag.AlignCenter, badge_text)
        else:
            painter.fillRect(self.rect(), veil)
            hint = "拖动鼠标框选需要翻译的图片区域（松开后直接在图上显示译文 · 右键/ESC取消）"
            fm = painter.fontMetrics()
            tw = fm.horizontalAdvance(hint) + 28
            th = fm.height() + 14
            bx = (self.width() - tw) // 2
            by = 28
            painter.setBrush(QColor(22, 30, 46, 215))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(bx, by, tw, th, 8, 8)
            painter.setPen(QColor("#FFFFFF"))
            painter.drawText(QRect(bx, by, tw, th), Qt.AlignmentFlag.AlignCenter, hint)

        painter.end()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.RightButton:
            self.hide()
            self.cancelled.emit()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self._origin = event.position().toPoint()
            self._current = self._origin
            self._selecting = True
            self.update()

    def mouseMoveEvent(self, event) -> None:
        if self._selecting:
            self._current = event.position().toPoint()
            self.update()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._selecting:
            self._selecting = False
            self._current = event.position().toPoint()
            sel = self._selection_rect()
            self.hide()
            if self._full_pixmap is None or sel.width() < 8 or sel.height() < 8:
                self.cancelled.emit()
                return

            dpr_x = self._full_pixmap.width() / max(1, self.width())
            dpr_y = self._full_pixmap.height() / max(1, self.height())
            crop_rect = QRect(
                int(sel.x() * dpr_x),
                int(sel.y() * dpr_y),
                int(sel.width() * dpr_x),
                int(sel.height() * dpr_y),
            )
            cropped = self._full_pixmap.copy(crop_rect)
            pil_img = _qpixmap_to_pil(cropped)
            self.captured.emit(pil_img, cropped)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            self.cancelled.emit()
            return
        super().keyPressEvent(event)


class ScreenshotResultDialog(QDialog):
    """In-place screenshot translation viewer: renders translations directly onto the image."""

    # seq, ocr_result | None, translated_blocks, joined_translation, detected_src, target_lang, elapsed_ms, fallback_note | None, error | None
    _pipeline_done = Signal(int, object, object, str, str, str, int, object, object)
    request_resnip = Signal()
    engine_changed = Signal(str)

    def __init__(
        self,
        ocr_engine: OfflineOCREngine,
        translator: Any,
        config: Any | None = None,
        on_translated: Callable[[TranslationResult], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("截屏译图 · 轻译")
        self.resize(820, 560)
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowStaysOnTopHint)

        self._ocr = ocr_engine
        self._translator = translator
        self._config = config
        self._on_translated = on_translated
        self._seq = 0

        self._pil_img: Image.Image | None = None
        self._orig_pixmap: QPixmap | None = None
        self._translated_pixmap: QPixmap | None = None
        self._ocr_result: OCRResult | None = None
        self._translated_text_all: str = ""
        self._view_mode: str = "translated"  # "translated" | "original" | "text"
        self._last_render_key: tuple[int, int, int] | None = None

        # Debounce resize scaling to prevent QScrollArea scrollbar/resize feedback storms
        self._resize_timer = QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.setInterval(45)
        self._resize_timer.timeout.connect(self._display_current_pixmap)

        self._pipeline_done.connect(self._on_pipeline_done)
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        # ── Top Toolbar ──
        top = QHBoxLayout()
        top.setSpacing(8)

        self._status = QLabel("准备就绪")
        self._status.setObjectName("AccentLabel")
        top.addWidget(self._status)

        top.addStretch()

        self._btn_view_trans = QPushButton("译图")
        self._btn_view_trans.setObjectName("GhostBtn")
        self._btn_view_trans.setCheckable(True)
        self._btn_view_trans.setChecked(True)
        self._btn_view_trans.clicked.connect(lambda: self._set_view_mode("translated"))
        top.addWidget(self._btn_view_trans)

        self._btn_view_orig = QPushButton("原图")
        self._btn_view_orig.setObjectName("GhostBtn")
        self._btn_view_orig.setCheckable(True)
        self._btn_view_orig.clicked.connect(lambda: self._set_view_mode("original"))
        top.addWidget(self._btn_view_orig)

        self._btn_view_text = QPushButton("文字对照")
        self._btn_view_text.setObjectName("GhostBtn")
        self._btn_view_text.setCheckable(True)
        self._btn_view_text.clicked.connect(lambda: self._set_view_mode("text"))
        top.addWidget(self._btn_view_text)

        self._engine_combo = QComboBox()
        self._engine_combo.setMinimumWidth(96)
        self._engine_combo.addItem("离线极速", "offline")
        self._engine_combo.addItem("本地 Qwen", "local_llm")
        self._engine_combo.currentIndexChanged.connect(self._on_engine_changed)
        top.addWidget(self._engine_combo)

        self._target_combo = QComboBox()
        self._target_combo.setMinimumWidth(92)
        for code, name in SUPPORTED_LANGUAGES.items():
            if code != "auto":
                self._target_combo.addItem(name, code)
        self._target_combo.currentIndexChanged.connect(self._on_target_changed)
        top.addWidget(self._target_combo)

        resnip_btn = QPushButton("重新截屏")
        resnip_btn.clicked.connect(self._on_resnip)
        top.addWidget(resnip_btn)

        root.addLayout(top)

        # ── Stacked Content: [0] In-place Image Canvas | [1] Optional Text Comparison ──
        self._stack = QStackedWidget()

        # Page 0: Image overlay canvas (default!)
        img_card = QFrame()
        img_card.setObjectName("PaneCard")
        il = QVBoxLayout(img_card)
        il.setContentsMargins(8, 8, 8, 8)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)

        self._img_label = QLabel()
        self._img_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._scroll.setWidget(self._img_label)
        il.addWidget(self._scroll)
        self._stack.addWidget(img_card)

        # Page 1: Optional text comparison (secondary)
        splitter = QSplitter(Qt.Orientation.Horizontal)

        left_card = QFrame()
        left_card.setObjectName("PaneCard")
        ll = QVBoxLayout(left_card)
        ll.setContentsMargins(12, 10, 12, 10)
        ll.addWidget(QLabel("识别原文"))
        self._ocr_view = QPlainTextEdit()
        self._ocr_view.setReadOnly(True)
        ll.addWidget(self._ocr_view)
        splitter.addWidget(left_card)

        right_card = QFrame()
        right_card.setObjectName("ResultCard")
        rl = QVBoxLayout(right_card)
        rl.setContentsMargins(12, 10, 12, 10)
        self._dst_title = QLabel("译文")
        self._dst_title.setObjectName("AccentLabel")
        rl.addWidget(self._dst_title)
        self._trans_view = QPlainTextEdit()
        self._trans_view.setReadOnly(True)
        rl.addWidget(self._trans_view)
        splitter.addWidget(right_card)
        splitter.setSizes([380, 380])
        self._stack.addWidget(splitter)

        root.addWidget(self._stack, 1)

        # ── Bottom Action Bar ──
        footer = QHBoxLayout()
        footer.setSpacing(8)

        self._copy_text_btn = QPushButton("复制全部译文")
        self._copy_text_btn.clicked.connect(self._copy_text)
        footer.addWidget(self._copy_text_btn)

        self._save_img_btn = QPushButton("保存译图")
        self._save_img_btn.clicked.connect(self._save_image)
        footer.addWidget(self._save_img_btn)

        footer.addStretch()

        self._copy_img_btn = QPushButton("复制译图")
        self._copy_img_btn.setObjectName("PrimaryBtn")
        self._copy_img_btn.clicked.connect(self._copy_image)
        footer.addWidget(self._copy_img_btn)

        root.addLayout(footer)
        self._refresh_view_buttons()

    def _refresh_view_buttons(self) -> None:
        mapping = {
            "translated": self._btn_view_trans,
            "original": self._btn_view_orig,
            "text": self._btn_view_text,
        }
        for mode, btn in mapping.items():
            active = mode == self._view_mode
            btn.setChecked(active)
            btn.setProperty("active", active)
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _set_view_mode(self, mode: str) -> None:
        self._view_mode = mode
        self._refresh_view_buttons()
        if mode == "text":
            self._stack.setCurrentIndex(1)
        else:
            self._stack.setCurrentIndex(0)
            self._display_current_pixmap()

    def _display_current_pixmap(self, force: bool = False) -> None:
        pix = (
            self._translated_pixmap
            if (self._view_mode == "translated" and self._translated_pixmap is not None)
            else self._orig_pixmap
        )
        if pix is None:
            return
        avail_w = max(480, self._scroll.viewport().width() - 16)
        avail_h = max(300, self._scroll.viewport().height() - 16)
        render_key = (pix.cacheKey(), avail_w, avail_h)
        if not force and render_key == self._last_render_key:
            return
        self._last_render_key = render_key

        if pix.width() > avail_w or pix.height() > avail_h:
            scaled = pix.scaled(
                avail_w,
                avail_h,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self._img_label.setPixmap(scaled)
        else:
            self._img_label.setPixmap(pix)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._view_mode != "text":
            self._resize_timer.start()

    def _sync_engine_combo(self) -> None:
        if self._config is None:
            return
        idx = self._engine_combo.findData(self._config.translation_engine)
        if idx >= 0 and self._engine_combo.currentIndex() != idx:
            self._engine_combo.blockSignals(True)
            self._engine_combo.setCurrentIndex(idx)
            self._engine_combo.blockSignals(False)

    def _on_engine_changed(self) -> None:
        if self._config is None:
            return
        engine = str(self._engine_combo.currentData() or "offline")
        if engine != self._config.translation_engine:
            self._config.translation_engine = engine
            self._config.save()
            self.engine_changed.emit(engine)
        if self._pil_img is not None and self._ocr_result is not None:
            self._status.setText("正在切换引擎重新生成译图…")
            self._run_ocr_and_translate(reuse_ocr=True)

    def process_capture(self, pil_img: Image.Image, pixmap: QPixmap, target_lang: str = "zh") -> None:
        self._pil_img = pil_img
        self._orig_pixmap = pixmap
        self._translated_pixmap = None
        self._ocr_result = None
        self._translated_text_all = ""
        self._last_render_key = None

        self._sync_engine_combo()
        idx = self._target_combo.findData(target_lang)
        if idx >= 0:
            self._target_combo.blockSignals(True)
            self._target_combo.setCurrentIndex(idx)
            self._target_combo.blockSignals(False)

        self._view_mode = "translated"
        self._refresh_view_buttons()
        self._stack.setCurrentIndex(0)

        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        max_w = int(screen.availableGeometry().width() * 0.82) if screen else 1200
        max_h = int(screen.availableGeometry().height() * 0.82) if screen else 800
        target_w = max(660, min(max_w, pixmap.width() + 72))
        target_h = max(420, min(max_h, pixmap.height() + 148))
        self.resize(target_w, target_h)

        self._ocr_view.setPlainText("")
        self._trans_view.setPlainText("正在识别并生成译图…")
        self._status.setText("正在离线识别图片文字并生成译图…")

        self.show()
        self.raise_()
        self.activateWindow()
        self._display_current_pixmap(force=True)

        self._run_ocr_and_translate(reuse_ocr=False)

    def _on_target_changed(self) -> None:
        if self._pil_img is None or self._ocr_result is None:
            return
        self._status.setText("正在切换目标语言重新生成译图…")
        self._run_ocr_and_translate(reuse_ocr=True)

    def _run_ocr_and_translate(self, reuse_ocr: bool) -> None:
        self._seq += 1
        seq = self._seq
        pil_img = self._pil_img
        cached_ocr = self._ocr_result if reuse_ocr else None
        preferred_target = str(self._target_combo.currentData() or "zh")
        if pil_img is None:
            return

        def _worker() -> None:
            t0 = time.perf_counter()
            try:
                if seq != self._seq:
                    return
                ocr_res = cached_ocr if cached_ocr is not None else self._ocr.recognize(pil_img)
                if seq != self._seq:
                    return
                if not ocr_res.blocks:
                    self._pipeline_done.emit(
                        seq,
                        ocr_res,
                        [],
                        "",
                        "en",
                        preferred_target,
                        int((time.perf_counter() - t0) * 1000),
                        None,
                        "截图区域内未识别到文字，请尝试放大框选区域。",
                    )
                    return

                joined_src = "\n".join(b.text for b in ocr_res.blocks)
                detected_src = detect_language(joined_src)
                resolved_target = smart_target_language(detected_src, preferred_target)

                translated_blocks: list[TranslatedBlock] = []
                out_lines: list[str] = []
                first_err: str | None = None
                fallback_note: str | None = None

                for blk in ocr_res.blocks:
                    if seq != self._seq:
                        return
                    res = self._translator.translate(
                        blk.text,
                        source_lang=detected_src,
                        target_lang=resolved_target,
                    )
                    if res.error:
                        first_err = res.error
                        break
                    if res.fallback_note and not fallback_note:
                        fallback_note = res.fallback_note
                    t_txt = res.translated_text.strip() or blk.text
                    translated_blocks.append(TranslatedBlock(block=blk, translated_text=t_txt))
                    out_lines.append(t_txt)

                elapsed_ms = int((time.perf_counter() - t0) * 1000)
                self._pipeline_done.emit(
                    seq,
                    ocr_res,
                    translated_blocks,
                    "\n".join(out_lines),
                    detected_src,
                    resolved_target,
                    elapsed_ms,
                    fallback_note,
                    first_err,
                )
            except Exception as exc:
                self._pipeline_done.emit(
                    seq,
                    None,
                    [],
                    "",
                    "en",
                    preferred_target,
                    int((time.perf_counter() - t0) * 1000),
                    None,
                    f"截屏翻译失败：{exc}",
                )

        threading.Thread(target=_worker, daemon=True).start()

    def _on_pipeline_done(
        self,
        seq: int,
        ocr_res: OCRResult | None,
        translated_blocks: list[TranslatedBlock],
        joined_translation: str,
        detected_src: str,
        resolved_target: str,
        elapsed_ms: int,
        fallback_note: str | None,
        err: str | None,
    ) -> None:
        if seq != self._seq:
            return

        if ocr_res is not None:
            self._ocr_result = ocr_res
            self._ocr_view.setPlainText(ocr_res.text)

        if err:
            self._status.setText(err.splitlines()[0])
            self._trans_view.setPlainText(err)
            return

        self._translated_text_all = joined_translation
        self._trans_view.setPlainText(joined_translation)
        self._dst_title.setText(
            f"译文（{language_name(detected_src)} → {language_name(resolved_target)}）"
        )

        if self._pil_img is not None and translated_blocks:
            self._translated_pixmap = render_translated_image(self._pil_img, translated_blocks)
            if self._view_mode == "translated":
                self._display_current_pixmap(force=True)

        prefix = f"{fallback_note} · " if fallback_note else ""
        self._status.setText(
            f"{prefix}译图完成 · {len(translated_blocks)} 处 · {language_name(detected_src)} → {language_name(resolved_target)} · {elapsed_ms} ms"
        )

        if self._on_translated and ocr_res is not None and joined_translation:
            self._on_translated(
                TranslationResult(
                    source_text=ocr_res.text,
                    translated_text=joined_translation,
                    detected_source_lang=detected_src,
                    target_lang=resolved_target,
                    elapsed_ms=elapsed_ms,
                )
            )

    def _copy_image(self) -> None:
        pix = self._translated_pixmap or self._orig_pixmap
        if pix is not None:
            QApplication.clipboard().setPixmap(pix)
            self._copy_img_btn.setText("已复制译图 ✓")
            QTimer.singleShot(1400, lambda: self._copy_img_btn.setText("复制译图"))

    def _save_image(self) -> None:
        pix = self._translated_pixmap or self._orig_pixmap
        if pix is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, "保存翻译后的图片", "translated_screenshot.png", "PNG 图片 (*.png)")
        if path:
            pix.save(path, "PNG")
            self._save_img_btn.setText("已保存 ✓")
            QTimer.singleShot(1400, lambda: self._save_img_btn.setText("保存译图"))

    def _copy_text(self) -> None:
        if self._translated_text_all:
            QApplication.clipboard().setText(self._translated_text_all)
            self._copy_text_btn.setText("已复制译文 ✓")
            QTimer.singleShot(1400, lambda: self._copy_text_btn.setText("复制全部译文"))

    def _on_resnip(self) -> None:
        self.hide()
        QTimer.singleShot(180, self.request_resnip.emit)
