from __future__ import annotations

import io
import threading
from typing import Callable

from PIL import Image
from PySide6.QtCore import QBuffer, QIODevice, QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from light_translate.core.detector import SUPPORTED_LANGUAGES, language_name
from light_translate.core.ocr import OCRResult, OfflineOCREngine
from light_translate.core.translator import OfflineTranslator, TranslationResult


def _qpixmap_to_pil(pixmap: QPixmap) -> Image.Image:
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    pixmap.save(buf, "PNG")
    data = bytes(buf.data())
    return Image.open(io.BytesIO(data)).convert("RGB")


class ScreenshotOverlay(QWidget):
    """Full-screen translucent snipping overlay supporting multi-monitor / HiDPI."""

    captured = Signal(object, object)  # PIL.Image, QPixmap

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
        from PySide6.QtGui import QCursor

        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        if screen is None:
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
        # Draw the captured screen ONCE at exact widget bounds (zero sub-pixel jitter!)
        painter.drawPixmap(self.rect(), self._full_pixmap)

        veil = QColor(10, 16, 28, 125)
        sel = self._selection_rect()
        if not sel.isNull() and sel.width() > 3 and sel.height() > 3:
            w, h = self.width(), self.height()
            # Paint 4 dark veil strips around the selection instead of redrawing the screenshot
            if sel.top() > 0:
                painter.fillRect(0, 0, w, sel.top(), veil)
            if sel.bottom() + 1 < h:
                painter.fillRect(0, sel.bottom() + 1, w, h - sel.bottom() - 1, veil)
            if sel.left() > 0:
                painter.fillRect(0, sel.top(), sel.left(), sel.height(), veil)
            if sel.right() + 1 < w:
                painter.fillRect(sel.right() + 1, sel.top(), w - sel.right() - 1, sel.height(), veil)

            # Crisp Baidu-blue selection frame
            pen = QPen(QColor("#2468F2"), 2)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(sel)

            # Dimension pill badge
            badge_text = f"{sel.width()} × {sel.height()}  |  松开识别  ·  右键/ESC取消"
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
            # Top-center helper hint
            hint = "拖动鼠标框选需要离线 OCR 翻译的区域（右键或 ESC 取消）"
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
            return
        super().keyPressEvent(event)


class ScreenshotResultDialog(QDialog):
    """Displays screenshot preview, editable offline OCR text, and offline translation."""

    _ocr_done = Signal(int, object, object)  # seq, OCRResult | None, error_str | None
    _trans_done = Signal(int, object)  # seq, TranslationResult
    request_resnip = Signal()

    def __init__(
        self,
        ocr_engine: OfflineOCREngine,
        translator: OfflineTranslator,
        on_translated: Callable[[TranslationResult], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("截屏翻译 · 离线 OCR")
        self.resize(740, 480)
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowStaysOnTopHint)

        self._ocr = ocr_engine
        self._translator = translator
        self._on_translated = on_translated
        self._seq = 0

        self._ocr_done.connect(self._on_ocr_done)
        self._trans_done.connect(self._on_trans_done)
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        # Header controls
        top = QHBoxLayout()
        self._status = QLabel("准备就绪")
        self._status.setObjectName("AccentLabel")
        top.addWidget(self._status)
        top.addStretch()

        top.addWidget(QLabel("目标语言："))
        self._target_combo = QComboBox()
        for code, name in SUPPORTED_LANGUAGES.items():
            if code != "auto":
                self._target_combo.addItem(name, code)
        self._target_combo.currentIndexChanged.connect(self._retranslate_ocr_text)
        top.addWidget(self._target_combo)

        resnip_btn = QPushButton("重新截屏")
        resnip_btn.clicked.connect(self._on_resnip)
        top.addWidget(resnip_btn)
        root.addLayout(top)

        # Image preview strip
        self._preview_frame = QFrame()
        self._preview_frame.setObjectName("PaneCard")
        pv_layout = QVBoxLayout(self._preview_frame)
        pv_layout.setContentsMargins(8, 8, 8, 8)
        self._img_label = QLabel()
        self._img_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._img_label.setMaximumHeight(135)
        pv_layout.addWidget(self._img_label)
        root.addWidget(self._preview_frame)

        # Split pane: OCR text (editable) | Translation
        splitter = QSplitter(Qt.Orientation.Horizontal)

        left_card = QFrame()
        left_card.setObjectName("PaneCard")
        ll = QVBoxLayout(left_card)
        ll.setContentsMargins(12, 10, 12, 10)
        lh = QHBoxLayout()
        lh.addWidget(QLabel("识别原文（可编辑修正）"))
        lh.addStretch()
        retrans_btn = QPushButton("重新翻译")
        retrans_btn.setObjectName("GhostBtn")
        retrans_btn.clicked.connect(self._retranslate_ocr_text)
        lh.addWidget(retrans_btn)
        ll.addLayout(lh)

        self._ocr_edit = QPlainTextEdit()
        self._ocr_edit.setPlaceholderText("正在离线识别图片中的文字…")
        ll.addWidget(self._ocr_edit)
        splitter.addWidget(left_card)

        right_card = QFrame()
        right_card.setObjectName("ResultCard")
        rl = QVBoxLayout(right_card)
        rl.setContentsMargins(12, 10, 12, 10)
        rh = QHBoxLayout()
        self._dst_title = QLabel("离线译文")
        self._dst_title.setObjectName("AccentLabel")
        rh.addWidget(self._dst_title)
        rh.addStretch()
        rl.addLayout(rh)

        self._trans_view = QPlainTextEdit()
        self._trans_view.setReadOnly(True)
        rl.addWidget(self._trans_view)
        splitter.addWidget(right_card)

        splitter.setSizes([350, 350])
        root.addWidget(splitter, 1)

        # Footer
        footer = QHBoxLayout()
        copy_ocr_btn = QPushButton("复制原文")
        copy_ocr_btn.clicked.connect(self._copy_ocr)
        footer.addWidget(copy_ocr_btn)

        footer.addStretch()

        self._copy_dst_btn = QPushButton("复制译文")
        self._copy_dst_btn.setObjectName("PrimaryBtn")
        self._copy_dst_btn.clicked.connect(self._copy_dst)
        footer.addWidget(self._copy_dst_btn)
        root.addLayout(footer)

    def process_capture(self, pil_img: Image.Image, pixmap: QPixmap, target_lang: str = "zh") -> None:
        idx = self._target_combo.findData(target_lang)
        if idx >= 0:
            self._target_combo.blockSignals(True)
            self._target_combo.setCurrentIndex(idx)
            self._target_combo.blockSignals(False)

        scaled = pixmap.scaled(
            680,
            125,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self._img_label.setPixmap(scaled)
        self._ocr_edit.setPlainText("")
        self._trans_view.setPlainText("正在离线 OCR 识别并翻译…")
        self._status.setText("离线 OCR 识别中…")

        self.show()
        self.raise_()
        self.activateWindow()

        self._seq += 1
        seq = self._seq

        def _worker() -> None:
            try:
                ocr_res = self._ocr.recognize(pil_img)
                self._ocr_done.emit(seq, ocr_res, None)
            except Exception as exc:
                self._ocr_done.emit(seq, None, str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_ocr_done(self, seq: int, ocr_res: OCRResult | None, err: str | None) -> None:
        if seq != self._seq:
            return
        if err or ocr_res is None:
            self._status.setText("OCR 识别失败")
            self._trans_view.setPlainText(f"离线 OCR 出错：{err}")
            return
        if not ocr_res.text.strip():
            self._status.setText(f"未识别到文字（{ocr_res.elapsed_ms} ms）")
            self._ocr_edit.setPlainText("")
            self._trans_view.setPlainText("截图区域内未检测到可识别的文字，请尝试放大选区或重新截屏。")
            return

        self._ocr_edit.setPlainText(ocr_res.text)
        self._status.setText(f"OCR 完成（{ocr_res.elapsed_ms} ms），正在离线翻译…")
        self._run_translate(ocr_res.text)

    def _retranslate_ocr_text(self) -> None:
        text = self._ocr_edit.toPlainText().strip()
        if not text:
            return
        self._status.setText("正在离线翻译…")
        self._run_translate(text)

    def _run_translate(self, text: str) -> None:
        self._seq += 1
        seq = self._seq
        dst = str(self._target_combo.currentData() or "zh")

        def _worker() -> None:
            res = self._translator.translate(text, source_lang="auto", target_lang=dst)
            self._trans_done.emit(seq, res)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_trans_done(self, seq: int, res: TranslationResult) -> None:
        if seq != self._seq:
            return
        self._dst_title.setText(
            f"离线译文（{language_name(res.detected_source_lang)} → {language_name(res.target_lang)}）"
        )
        if res.error:
            self._trans_view.setPlainText(res.error)
            self._status.setText("缺少离线语言包")
        else:
            self._trans_view.setPlainText(res.translated_text)
            self._status.setText(f"截屏翻译完成 · 离线 {res.elapsed_ms} ms")
            if self._on_translated:
                self._on_translated(res)

    def _copy_ocr(self) -> None:
        txt = self._ocr_edit.toPlainText().strip()
        if txt:
            QApplication.clipboard().setText(txt)

    def _copy_dst(self) -> None:
        txt = self._trans_view.toPlainText().strip()
        if txt:
            QApplication.clipboard().setText(txt)
            self._copy_dst_btn.setText("已复制 ✓")
            QTimer.singleShot(1300, lambda: self._copy_dst_btn.setText("复制译文"))

    def _on_resnip(self) -> None:
        self.hide()
        QTimer.singleShot(180, self.request_resnip.emit)
