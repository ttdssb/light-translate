from __future__ import annotations

import threading
from typing import Callable

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from light_translate.core.detector import language_name
from light_translate.core.translator import OfflineTranslator, TranslationResult


class MinimalWindow(QWidget):
    """Baidu Translate Desktop 1.0 inspired '极简模式' floating search & translate bar."""

    _result_ready = Signal(int, object)
    switch_to_main = Signal(str)
    request_screenshot = Signal()

    def __init__(
        self,
        translator: OfflineTranslator,
        on_translated: Callable[[TranslationResult], None] | None = None,
    ) -> None:
        super().__init__(
            None,
            Qt.WindowType.Window
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._translator = translator
        self._on_translated = on_translated
        self._drag_offset: QPoint | None = None
        self._seq = 0
        self._target_lang = "zh"

        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(260)
        self._debounce.timeout.connect(self._do_translate)

        self._result_ready.connect(self._apply_result)
        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)

        card = QFrame()
        card.setObjectName("MinimalCard")
        shadow = QGraphicsDropShadowEffect(card)
        shadow.setBlurRadius(28)
        shadow.setOffset(0, 8)
        shadow.setColor(QColor(15, 23, 42, 65))
        card.setGraphicsEffect(shadow)
        outer.addWidget(card)

        root = QVBoxLayout(card)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(8)

        # Compact single-row input bar
        bar = QHBoxLayout()
        bar.setSpacing(8)

        badge = QLabel("译")
        badge.setObjectName("LogoBadge")
        badge.setFixedSize(28, 28)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        bar.addWidget(badge)

        self._input = QLineEdit()
        self._input.setObjectName("MinimalInput")
        self._input.setPlaceholderText("极简模式 · 输入文字即时离线互译（Enter 翻译 / Esc 隐藏）")
        self._input.textChanged.connect(self._on_text_changed)
        self._input.returnPressed.connect(self._do_translate)
        bar.addWidget(self._input, 1)

        snip_btn = QPushButton("截屏")
        snip_btn.setObjectName("GhostBtn")
        snip_btn.setToolTip("截屏翻译")
        snip_btn.clicked.connect(self.request_screenshot.emit)
        bar.addWidget(snip_btn)

        expand_btn = QPushButton("常规")
        expand_btn.setObjectName("GhostBtn")
        expand_btn.setToolTip("切换回常规主窗口")
        expand_btn.clicked.connect(lambda: self.switch_to_main.emit(self._input.text()))
        bar.addWidget(expand_btn)

        close_btn = QPushButton("✕")
        close_btn.setObjectName("GhostBtn")
        close_btn.setFixedSize(28, 28)
        close_btn.clicked.connect(self.hide)
        bar.addWidget(close_btn)

        root.addLayout(bar)

        # Collapsible result drawer
        self._result_box = QFrame()
        self._result_box.setObjectName("MinimalResultBox")
        res_layout = QVBoxLayout(self._result_box)
        res_layout.setContentsMargins(10, 8, 10, 8)
        res_layout.setSpacing(6)

        self._output = QPlainTextEdit()
        self._output.setReadOnly(True)
        self._output.setMaximumHeight(140)
        res_layout.addWidget(self._output)

        res_footer = QHBoxLayout()
        self._meta = QLabel("")
        self._meta.setObjectName("MutedLabel")
        res_footer.addWidget(self._meta)
        res_footer.addStretch()

        self._copy_btn = QPushButton("复制")
        self._copy_btn.setObjectName("PrimaryBtn")
        self._copy_btn.setFixedHeight(26)
        self._copy_btn.clicked.connect(self._copy)
        res_footer.addWidget(self._copy_btn)
        res_layout.addLayout(res_footer)

        self._result_box.hide()
        root.addWidget(self._result_box)

        self.setFixedWidth(560)

    def show_with_text(self, text: str = "", target_lang: str = "zh") -> None:
        self._target_lang = target_lang
        if text:
            self._input.setText(text)
            self._do_translate()
        self.show()
        self.raise_()
        self.activateWindow()
        self._input.setFocus()
        self._input.selectAll()

    def _on_text_changed(self, text: str) -> None:
        if not text.strip():
            self._result_box.hide()
            self.adjustSize()
            return
        self._debounce.start()

    def _do_translate(self) -> None:
        text = self._input.text().strip()
        if not text:
            self._result_box.hide()
            self.adjustSize()
            return
        self._seq += 1
        seq = self._seq
        dst = self._target_lang

        def _worker() -> None:
            res = self._translator.translate(text, source_lang="auto", target_lang=dst)
            self._result_ready.emit(seq, res)

        threading.Thread(target=_worker, daemon=True).start()

    def _apply_result(self, seq: int, res: TranslationResult) -> None:
        if seq != self._seq:
            return
        self._result_box.show()
        if res.error:
            self._output.setPlainText(res.error)
            self._meta.setText("需要安装离线语言包")
        else:
            self._output.setPlainText(res.translated_text)
            self._meta.setText(
                f"{language_name(res.detected_source_lang)} → {language_name(res.target_lang)} · 离线 {res.elapsed_ms} ms"
            )
            if self._on_translated:
                self._on_translated(res)
        self.adjustSize()

    def _copy(self) -> None:
        txt = self._output.toPlainText().strip()
        if txt:
            QApplication.clipboard().setText(txt)
            self._copy_btn.setText("已复制 ✓")
            QTimer.singleShot(1200, lambda: self._copy_btn.setText("复制"))

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._drag_offset = None
        super().mouseReleaseEvent(event)
