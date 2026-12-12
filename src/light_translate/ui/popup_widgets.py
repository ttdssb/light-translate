from __future__ import annotations

import threading
from typing import Callable

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QGuiApplication
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from light_translate.core.detector import SUPPORTED_LANGUAGES, language_name
from light_translate.core.translator import OfflineTranslator, TranslationResult


def _clamp_to_screen(pos: QPoint, width: int, height: int) -> QPoint:
    screen = QGuiApplication.screenAt(pos) or QGuiApplication.primaryScreen()
    if screen is None:
        return pos
    avail = screen.availableGeometry()
    x = max(avail.left() + 8, min(pos.x(), avail.right() - width - 8))
    y = max(avail.top() + 8, min(pos.y(), avail.bottom() - height - 8))
    return QPoint(x, y)


class SelectionBubble(QWidget):
    """Floating mini-icon shown near the cursor after selecting text in any app.

    Does not steal focus, so clicking it lets us safely copy the active selection
    only when the user explicitly wants to translate.
    """

    clicked = Signal(int, int)  # x, y
    hidden = Signal()

    def __init__(self) -> None:
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)

        self._anchor = QPoint(0, 0)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)

        self._btn = QPushButton("译")
        self._btn.setFixedSize(34, 34)
        self._btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn.setToolTip("点击划词翻译")
        self._btn.setStyleSheet(
            """
            QPushButton {
                background-color: #2468F2;
                color: #FFFFFF;
                border: 2px solid #FFFFFF;
                border-radius: 17px;
                font-size: 14px;
                font-weight: 700;
                padding: 0px;
            }
            QPushButton:hover {
                background-color: #1B57D6;
            }
            """
        )
        shadow = QGraphicsDropShadowEffect(self._btn)
        shadow.setBlurRadius(14)
        shadow.setOffset(0, 3)
        shadow.setColor(QColor(36, 104, 242, 95))
        self._btn.setGraphicsEffect(shadow)
        self._btn.clicked.connect(self._on_clicked)
        layout.addWidget(self._btn)

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.setInterval(4500)
        self._hide_timer.timeout.connect(self.hide)

    def show_at(self, x: int, y: int) -> None:
        self._anchor = QPoint(x, y)
        target = _clamp_to_screen(QPoint(x + 12, y - 42), 46, 46)
        self.move(target)
        self.show()
        self.raise_()
        self._hide_timer.start()

    def _on_clicked(self) -> None:
        self._hide_timer.stop()
        self.hide()
        self.clicked.emit(self._anchor.x(), self._anchor.y())

    def hideEvent(self, event) -> None:
        self.hidden.emit()
        super().hideEvent(event)


class FloatingTranslationCard(QWidget):
    """Floating translation result card for selection & hotkey translation."""

    _result_ready = Signal(int, object)
    open_in_main = Signal(str, str)  # source_text, target_lang
    toggle_engine = Signal()

    def __init__(
        self,
        translator: OfflineTranslator,
        on_translated: Callable[[TranslationResult], None] | None = None,
    ) -> None:
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._translator = translator
        self._on_translated = on_translated
        self._pinned = False
        self._drag_offset: QPoint | None = None
        self._request_seq = 0
        self._source_text = ""

        self._result_ready.connect(self._apply_result)
        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 10, 10, 10)

        self._card = QFrame()
        self._card.setObjectName("FloatingCard")
        shadow = QGraphicsDropShadowEffect(self._card)
        shadow.setBlurRadius(24)
        shadow.setOffset(0, 6)
        shadow.setColor(QColor(15, 23, 42, 65))
        self._card.setGraphicsEffect(shadow)
        outer.addWidget(self._card)

        root = QVBoxLayout(self._card)
        root.setContentsMargins(14, 10, 14, 12)
        root.setSpacing(8)

        # Top header bar (draggable)
        header = QHBoxLayout()
        header.setSpacing(6)

        self._lang_info = QLabel("自动检测 → 中文")
        self._lang_info.setObjectName("AccentLabel")
        header.addWidget(self._lang_info)

        header.addStretch()

        self._target_combo = QComboBox()
        self._target_combo.setFixedHeight(26)
        self._target_combo.setMinimumWidth(82)
        for code, name in SUPPORTED_LANGUAGES.items():
            if code != "auto":
                self._target_combo.addItem(name, code)
        self._target_combo.currentIndexChanged.connect(self._on_target_changed)
        header.addWidget(self._target_combo)

        self._pin_btn = QPushButton("钉住")
        self._pin_btn.setObjectName("GhostBtn")
        self._pin_btn.setFixedHeight(26)
        self._pin_btn.setCheckable(True)
        self._pin_btn.toggled.connect(self._on_pin_toggled)
        header.addWidget(self._pin_btn)

        close_btn = QPushButton("✕")
        close_btn.setObjectName("GhostBtn")
        close_btn.setFixedSize(26, 26)
        close_btn.clicked.connect(self.hide)
        header.addWidget(close_btn)
        root.addLayout(header)

        # Source text preview
        self._src_view = QPlainTextEdit()
        self._src_view.setObjectName("SourcePreview")
        self._src_view.setReadOnly(True)
        self._src_view.setMaximumHeight(68)
        root.addWidget(self._src_view)

        # Translated text
        self._dst_view = QPlainTextEdit()
        self._dst_view.setReadOnly(True)
        self._dst_view.setMinimumHeight(80)
        self._dst_view.setMaximumHeight(200)
        root.addWidget(self._dst_view)

        # Bottom action bar
        footer = QHBoxLayout()
        footer.setSpacing(6)

        self._status_lbl = QLabel("离线翻译")
        self._status_lbl.setObjectName("MutedLabel")
        footer.addWidget(self._status_lbl)

        footer.addStretch()

        self._switch_engine_btn = QPushButton("切 Qwen")
        self._switch_engine_btn.setObjectName("GhostBtn")
        self._switch_engine_btn.setFixedHeight(28)
        self._switch_engine_btn.setToolTip("在「离线极速」与「本地 Qwen」之间一键切换并重译")
        self._switch_engine_btn.clicked.connect(self._on_toggle_engine)
        footer.addWidget(self._switch_engine_btn)

        self._open_main_btn = QPushButton("主窗口")
        self._open_main_btn.setObjectName("GhostBtn")
        self._open_main_btn.setFixedHeight(28)
        self._open_main_btn.clicked.connect(self._emit_open_main)
        footer.addWidget(self._open_main_btn)

        self._copy_btn = QPushButton("复制译文")
        self._copy_btn.setObjectName("PrimaryBtn")
        self._copy_btn.setFixedHeight(28)
        self._copy_btn.clicked.connect(self._copy_result)
        footer.addWidget(self._copy_btn)
        root.addLayout(footer)

        self.setFixedWidth(400)

    def translate_and_show(self, text: str, x: int, y: int, target_lang: str = "zh") -> None:
        self._source_text = text.strip()
        self._src_view.setPlainText(self._source_text)
        self._dst_view.setPlainText("正在离线翻译…")
        self._status_lbl.setText("离线引擎计算中…")
        self._copy_btn.setText("复制译文")

        idx = self._target_combo.findData(target_lang)
        if idx >= 0:
            self._target_combo.blockSignals(True)
            self._target_combo.setCurrentIndex(idx)
            self._target_combo.blockSignals(False)

        self.adjustSize()
        pos = _clamp_to_screen(QPoint(x + 12, y + 16), self.width(), self.sizeHint().height())
        self.move(pos)
        self.show()
        self.raise_()
        self.activateWindow()
        self._run_translation(source_lang="auto", target_lang=target_lang)

    def _run_translation(self, source_lang: str, target_lang: str) -> None:
        self._request_seq += 1
        seq = self._request_seq
        text = self._source_text

        def _worker() -> None:
            res = self._translator.translate(text, source_lang=source_lang, target_lang=target_lang)
            self._result_ready.emit(seq, res)

        threading.Thread(target=_worker, daemon=True).start()

    def _apply_result(self, seq: int, res: TranslationResult) -> None:
        if seq != self._request_seq:
            return
        self._lang_info.setText(f"{language_name(res.detected_source_lang)} → {language_name(res.target_lang)}")
        idx = self._target_combo.findData(res.target_lang)
        if idx >= 0:
            self._target_combo.blockSignals(True)
            self._target_combo.setCurrentIndex(idx)
            self._target_combo.blockSignals(False)

        if res.error:
            self._dst_view.setPlainText(res.error)
            self._status_lbl.setText("本地模型未连接" if res.engine == "local_llm" else "缺少离线包")
        else:
            self._dst_view.setPlainText(res.translated_text)
            tag = "本地 Qwen" if res.engine == "local_llm" else "离线极速"
            self._status_lbl.setText(f"{tag} · {res.elapsed_ms} ms")
            if self._on_translated:
                self._on_translated(res)
        self._switch_engine_btn.setText("切极速" if res.engine == "local_llm" else "切 Qwen")

    def _on_toggle_engine(self) -> None:
        self.toggle_engine.emit()
        if self._source_text:
            dst = str(self._target_combo.currentData() or "zh")
            self._dst_view.setPlainText("正在切换引擎重新翻译…")
            self._run_translation(source_lang="auto", target_lang=dst)

    def _on_target_changed(self) -> None:
        if not self._source_text:
            return
        dst = self._target_combo.currentData()
        if dst:
            self._dst_view.setPlainText("正在离线翻译…")
            self._run_translation(source_lang="auto", target_lang=str(dst))

    def _on_pin_toggled(self, checked: bool) -> None:
        self._pinned = checked
        self._pin_btn.setProperty("active", checked)
        self._pin_btn.setText("已钉住" if checked else "钉住")
        self._pin_btn.style().unpolish(self._pin_btn)
        self._pin_btn.style().polish(self._pin_btn)

    def _copy_result(self) -> None:
        text = self._dst_view.toPlainText().strip()
        if text:
            QApplication.clipboard().setText(text)
            self._copy_btn.setText("已复制 ✓")
            QTimer.singleShot(1400, lambda: self._copy_btn.setText("复制译文"))

    def _emit_open_main(self) -> None:
        dst = str(self._target_combo.currentData() or "zh")
        self.open_in_main.emit(self._source_text, dst)
        self.hide()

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

    def changeEvent(self, event) -> None:
        # Auto-dismiss when clicking outside unless pinned
        if event.type() == event.Type.ActivationChange and not self.isActiveWindow() and not self._pinned:
            # Avoid closing when combo popup opens
            if not self._target_combo.view().isVisible():
                self.hide()
        super().changeEvent(event)
