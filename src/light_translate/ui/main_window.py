from __future__ import annotations

import threading
from typing import Callable

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from light_translate.config import APP_NAME, AppConfig, HistoryStore
from light_translate.core.detector import SUPPORTED_LANGUAGES, language_name
from light_translate.core.translator import OfflineTranslator, TranslationResult


class MainWindow(QMainWindow):
    """Baidu Translate Desktop 1.0 inspired '轻+快' main translation window."""

    _result_ready = Signal(int, object)
    request_screenshot = Signal()
    request_minimal_mode = Signal(str)
    request_packages = Signal()
    request_packages_for_pair = Signal(str, str)
    request_settings = Signal()
    engine_changed = Signal(str)

    def __init__(
        self,
        config: AppConfig,
        history: HistoryStore,
        translator: OfflineTranslator,
        on_translated: Callable[[TranslationResult], None] | None = None,
    ) -> None:
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self._config = config
        self._history = history
        self._translator = translator
        self._on_translated = on_translated
        self._seq = 0
        self._allow_close = False

        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(300)
        self._debounce.timeout.connect(self.translate_now)

        self._result_ready.connect(self._apply_result)
        self._build_ui()
        self._restore_geometry()
        self.refresh_offline_badge()
        self.refresh_history()

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── Top Navigation Bar ──
        top_bar = QFrame()
        top_bar.setObjectName("TopBar")
        top_bar.setFixedHeight(54)
        tl = QHBoxLayout(top_bar)
        tl.setContentsMargins(16, 0, 16, 0)
        tl.setSpacing(8)

        logo = QLabel("译")
        logo.setObjectName("LogoBadge")
        logo.setFixedSize(30, 30)
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        tl.addWidget(logo)

        title = QLabel("轻译")
        title.setObjectName("BrandTitle")
        tl.addWidget(title)

        self._offline_badge = QLabel("离线引擎就绪")
        self._offline_badge.setObjectName("OfflineBadge")
        self._offline_badge.setFixedHeight(26)
        tl.addWidget(self._offline_badge)

        self._engine_combo = QComboBox()
        self._engine_combo.setToolTip("一键切换翻译引擎：本地离线极速小模型 / 本地 Qwen 大模型")
        self._engine_combo.setFixedHeight(30)
        self._engine_combo.setMinimumWidth(116)
        self._engine_combo.addItem("离线极速", "offline")
        self._engine_combo.addItem("本地 Qwen", "local_llm")
        eng_idx = self._engine_combo.findData(self._config.translation_engine)
        if eng_idx >= 0:
            self._engine_combo.setCurrentIndex(eng_idx)
        self._engine_combo.currentIndexChanged.connect(self._on_engine_combo_changed)
        tl.addWidget(self._engine_combo)

        tl.addStretch()

        snip_btn = QPushButton("截屏翻译")
        snip_btn.setToolTip("框选屏幕文字进行离线 OCR 翻译 (Alt+S)")
        snip_btn.clicked.connect(self.request_screenshot.emit)
        tl.addWidget(snip_btn)

        min_btn = QPushButton("极简模式")
        min_btn.setToolTip("切换为轻巧悬浮查词条 (Alt+M)")
        min_btn.clicked.connect(lambda: self.request_minimal_mode.emit(self._src_edit.toPlainText().strip()))
        tl.addWidget(min_btn)

        self._hist_btn = QPushButton("历史")
        self._hist_btn.setObjectName("GhostBtn")
        self._hist_btn.setCheckable(True)
        self._hist_btn.toggled.connect(self._toggle_history_panel)
        tl.addWidget(self._hist_btn)

        pkg_btn = QPushButton("离线包")
        pkg_btn.setObjectName("GhostBtn")
        pkg_btn.clicked.connect(self.request_packages.emit)
        tl.addWidget(pkg_btn)

        self._pin_btn = QPushButton("置顶")
        self._pin_btn.setObjectName("GhostBtn")
        self._pin_btn.setCheckable(True)
        self._pin_btn.setChecked(self._config.always_on_top)
        self._pin_btn.toggled.connect(self._toggle_pin)
        tl.addWidget(self._pin_btn)

        set_btn = QPushButton("设置")
        set_btn.setObjectName("GhostBtn")
        set_btn.clicked.connect(self.request_settings.emit)
        tl.addWidget(set_btn)

        root.addWidget(top_bar)

        # ── Main Content Area ──
        body = QWidget()
        body.setObjectName("CentralBody")
        bl = QVBoxLayout(body)
        bl.setContentsMargins(16, 14, 16, 14)
        bl.setSpacing(12)

        # Language selector bar
        lang_bar = QFrame()
        lang_bar.setObjectName("LangBar")
        lang_bar.setFixedHeight(52)
        ll = QHBoxLayout(lang_bar)
        ll.setContentsMargins(14, 0, 14, 0)
        ll.setSpacing(10)

        self._src_combo = QComboBox()
        for code, name in SUPPORTED_LANGUAGES.items():
            self._src_combo.addItem(name, code)
        src_idx = self._src_combo.findData(self._config.source_lang)
        if src_idx >= 0:
            self._src_combo.setCurrentIndex(src_idx)
        self._src_combo.currentIndexChanged.connect(self._on_lang_changed)
        ll.addWidget(self._src_combo)

        swap_btn = QPushButton("⇄")
        swap_btn.setObjectName("SwapBtn")
        swap_btn.setToolTip("互换源语言与目标语言")
        swap_btn.clicked.connect(self._swap_languages)
        ll.addWidget(swap_btn)

        self._dst_combo = QComboBox()
        for code, name in SUPPORTED_LANGUAGES.items():
            if code != "auto":
                self._dst_combo.addItem(name, code)
        dst_idx = self._dst_combo.findData(self._config.target_lang)
        if dst_idx >= 0:
            self._dst_combo.setCurrentIndex(dst_idx)
        self._dst_combo.currentIndexChanged.connect(self._on_lang_changed)
        ll.addWidget(self._dst_combo)

        self._detected_chip = QLabel("")
        self._detected_chip.setObjectName("AccentLabel")
        ll.addWidget(self._detected_chip)

        ll.addStretch()

        trans_btn = QPushButton("翻译")
        trans_btn.setObjectName("PrimaryBtn")
        trans_btn.clicked.connect(self.translate_now)
        ll.addWidget(trans_btn)

        bl.addWidget(lang_bar)

        # Dual-pane workspace + optional History Drawer
        workspace_row = QHBoxLayout()
        workspace_row.setSpacing(12)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        # Source pane
        src_card = QFrame()
        src_card.setObjectName("PaneCard")
        sl = QVBoxLayout(src_card)
        sl.setContentsMargins(14, 12, 14, 10)
        sl.setSpacing(8)

        self._src_edit = QPlainTextEdit()
        self._src_edit.setPlaceholderText("输入或粘贴要翻译的文字，自动检测语言并离线互译…")
        self._src_edit.textChanged.connect(self._on_source_changed)
        sl.addWidget(self._src_edit, 1)

        src_foot = QHBoxLayout()
        self._char_count = QLabel("0 字")
        self._char_count.setObjectName("MutedLabel")
        src_foot.addWidget(self._char_count)
        src_foot.addStretch()

        paste_btn = QPushButton("粘贴")
        paste_btn.setObjectName("GhostBtn")
        paste_btn.clicked.connect(self._paste_source)
        src_foot.addWidget(paste_btn)

        clear_btn = QPushButton("清空")
        clear_btn.setObjectName("GhostBtn")
        clear_btn.clicked.connect(self._clear_all)
        src_foot.addWidget(clear_btn)
        sl.addLayout(src_foot)
        splitter.addWidget(src_card)

        # Target pane
        dst_card = QFrame()
        dst_card.setObjectName("ResultCard")
        dl = QVBoxLayout(dst_card)
        dl.setContentsMargins(14, 12, 14, 10)
        dl.setSpacing(8)

        self._dst_edit = QPlainTextEdit()
        self._dst_edit.setReadOnly(True)
        self._dst_edit.setPlaceholderText("离线译文将在此实时显示")
        dl.addWidget(self._dst_edit, 1)

        dst_foot = QHBoxLayout()
        self._status_lbl = QLabel("就绪 · 100% 本地离线")
        self._status_lbl.setObjectName("SubtleLabel")
        dst_foot.addWidget(self._status_lbl)

        self._missing_pair: tuple[str, str] | None = None
        self._dl_missing_btn = QPushButton("去下载该离线包")
        self._dl_missing_btn.setObjectName("GhostBtn")
        self._dl_missing_btn.clicked.connect(self._open_missing_pack)
        self._dl_missing_btn.hide()
        dst_foot.addWidget(self._dl_missing_btn)

        dst_foot.addStretch()

        self._copy_btn = QPushButton("复制译文")
        self._copy_btn.setObjectName("PrimaryBtn")
        self._copy_btn.clicked.connect(self._copy_result)
        dst_foot.addWidget(self._copy_btn)
        dl.addLayout(dst_foot)
        splitter.addWidget(dst_card)

        splitter.setSizes([410, 410])
        workspace_row.addWidget(splitter, 1)

        # Collapsible History panel
        self._hist_panel = QFrame()
        self._hist_panel.setObjectName("PaneCard")
        self._hist_panel.setFixedWidth(250)
        hl = QVBoxLayout(self._hist_panel)
        hl.setContentsMargins(10, 10, 10, 10)
        hl.setSpacing(8)

        hh = QHBoxLayout()
        ht = QLabel("翻译历史")
        ht.setObjectName("CardTitle")
        hh.addWidget(ht)
        hh.addStretch()
        clr_hist = QPushButton("清空")
        clr_hist.setObjectName("GhostBtn")
        clr_hist.clicked.connect(self._clear_history)
        hh.addWidget(clr_hist)
        hl.addLayout(hh)

        self._hist_list = QListWidget()
        self._hist_list.itemClicked.connect(self._on_history_clicked)
        hl.addWidget(self._hist_list, 1)

        self._hist_panel.hide()
        workspace_row.addWidget(self._hist_panel)

        bl.addLayout(workspace_row, 1)

        # Bottom shortcut tips bar
        tips = QLabel("快捷提示：划词翻译 Alt+D  ·  截屏翻译 Alt+S  ·  极简模式 Alt+M  ·  呼出主窗 Alt+Q")
        tips.setObjectName("MutedLabel")
        bl.addWidget(tips)

        root.addWidget(body, 1)

    def _restore_geometry(self) -> None:
        g = self._config.window_geometry
        if len(g) == 4:
            self.setGeometry(g[0], g[1], max(680, g[2]), max(420, g[3]))
        else:
            self.resize(860, 520)
        if self._config.always_on_top:
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)

    def refresh_offline_badge(self) -> None:
        # Sync engine dropdown with config
        eng_idx = self._engine_combo.findData(self._config.translation_engine)
        if eng_idx >= 0 and self._engine_combo.currentIndex() != eng_idx:
            self._engine_combo.blockSignals(True)
            self._engine_combo.setCurrentIndex(eng_idx)
            self._engine_combo.blockSignals(False)

        if self._config.translation_engine == "local_llm":
            model = self._config.llm_model or "Qwen"
            short = model if len(model) <= 16 else model[:14] + "…"
            self._offline_badge.setText(f"本地大模型 · {short}")
            self._offline_badge.setObjectName("OfflineBadge")
        else:
            pairs = self._translator.get_installed_pairs()
            if pairs:
                self._offline_badge.setText(f"离线就绪 · {len(pairs)} 个语言包")
                self._offline_badge.setObjectName("OfflineBadge")
            else:
                self._offline_badge.setText("未安装离线包")
                self._offline_badge.setObjectName("OfflineBadgeWarn")
        self._offline_badge.style().unpolish(self._offline_badge)
        self._offline_badge.style().polish(self._offline_badge)

    def _on_engine_combo_changed(self) -> None:
        engine = str(self._engine_combo.currentData() or "offline")
        if engine == self._config.translation_engine:
            return
        self._config.translation_engine = engine
        self._config.save()
        self.refresh_offline_badge()
        self.engine_changed.emit(engine)
        if self._src_edit.toPlainText().strip():
            self.translate_now()

    def refresh_history(self) -> None:
        self._hist_list.clear()
        for entry in self._history.items:
            src_short = entry.get("source", "").replace("\n", " ")[:28]
            dst_short = entry.get("translated", "").replace("\n", " ")[:28]
            tag = {"ocr": "[截屏]", "selection": "[划译]"}.get(entry.get("mode", "text"), "")
            label = f"{tag} {src_short}\n→ {dst_short}".strip()
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, entry)
            self._hist_list.addItem(item)

    def set_text_and_translate(self, text: str, target_lang: str | None = None) -> None:
        if target_lang:
            idx = self._dst_combo.findData(target_lang)
            if idx >= 0:
                self._dst_combo.setCurrentIndex(idx)
        self._src_edit.setPlainText(text)
        self.translate_now()

    def _on_source_changed(self) -> None:
        text = self._src_edit.toPlainText()
        self._char_count.setText(f"{len(text)} 字")
        if not text.strip():
            self._dst_edit.clear()
            self._detected_chip.setText("")
            self._status_lbl.setText("就绪 · 100% 本地离线")
            return
        self._debounce.setInterval(700 if self._config.translation_engine == "local_llm" else 320)
        self._debounce.start()

    def _on_lang_changed(self) -> None:
        self._config.source_lang = str(self._src_combo.currentData() or "auto")
        self._config.target_lang = str(self._dst_combo.currentData() or "zh")
        self._config.save()
        if self._src_edit.toPlainText().strip():
            self.translate_now()

    def _swap_languages(self) -> None:
        src = str(self._src_combo.currentData() or "auto")
        dst = str(self._dst_combo.currentData() or "zh")
        if src == "auto":
            src = "en" if dst == "zh" else "zh"

        new_src_idx = self._src_combo.findData(dst)
        new_dst_idx = self._dst_combo.findData(src)
        self._src_combo.blockSignals(True)
        self._dst_combo.blockSignals(True)
        if new_src_idx >= 0:
            self._src_combo.setCurrentIndex(new_src_idx)
        if new_dst_idx >= 0:
            self._dst_combo.setCurrentIndex(new_dst_idx)
        self._src_combo.blockSignals(False)
        self._dst_combo.blockSignals(False)

        # Also swap text if we have a translation
        translated = self._dst_edit.toPlainText().strip()
        if translated:
            self._src_edit.setPlainText(translated)
        self._on_lang_changed()

    def translate_now(self) -> None:
        text = self._src_edit.toPlainText().strip()
        if not text:
            return
        src = str(self._src_combo.currentData() or "auto")
        dst = str(self._dst_combo.currentData() or "zh")

        self._seq += 1
        seq = self._seq
        if self._config.translation_engine == "local_llm":
            self._status_lbl.setText(f"本地大模型 ({self._config.llm_model}) 翻译中…")
        else:
            self._status_lbl.setText("正在离线翻译…")

        def _worker() -> None:
            if seq != self._seq:
                return
            res = self._translator.translate(text, source_lang=src, target_lang=dst)
            if seq == self._seq:
                self._result_ready.emit(seq, res)

        threading.Thread(target=_worker, daemon=True).start()

    def _apply_result(self, seq: int, res: TranslationResult) -> None:
        if seq != self._seq:
            return
        if str(self._src_combo.currentData()) == "auto":
            self._detected_chip.setText(
                f"检测到：{language_name(res.detected_source_lang)} → {language_name(res.target_lang)}"
            )
        else:
            self._detected_chip.setText("")

        if res.error:
            self._dst_edit.setPlainText(res.error)
            if res.engine == "local_llm":
                self._status_lbl.setText("本地大模型连接失败")
                self._missing_pair = None
                self._dl_missing_btn.hide()
            else:
                self._status_lbl.setText("需要安装对应离线语言包")
                self._missing_pair = (res.detected_source_lang, res.target_lang)
                self._dl_missing_btn.show()
        else:
            self._dst_edit.setPlainText(res.translated_text)
            if res.fallback_note:
                self._status_lbl.setText(f"{res.fallback_note} · {res.elapsed_ms} ms")
            else:
                tag = f"本地 Qwen ({self._config.llm_model})" if res.engine == "local_llm" else "离线极速"
                self._status_lbl.setText(f"{tag} · {res.elapsed_ms} ms")
            self._missing_pair = None
            self._dl_missing_btn.hide()
            if self._on_translated:
                self._on_translated(res)

    def _open_missing_pack(self) -> None:
        if self._missing_pair:
            self.request_packages_for_pair.emit(self._missing_pair[0], self._missing_pair[1])
        else:
            self.request_packages.emit()

    def _paste_source(self) -> None:
        txt = QApplication.clipboard().text()
        if txt:
            self._src_edit.setPlainText(txt)
            self.translate_now()

    def _clear_all(self) -> None:
        self._src_edit.clear()
        self._dst_edit.clear()
        self._detected_chip.setText("")

    def _copy_result(self) -> None:
        txt = self._dst_edit.toPlainText().strip()
        if txt:
            QApplication.clipboard().setText(txt)
            self._copy_btn.setText("已复制 ✓")
            QTimer.singleShot(1300, lambda: self._copy_btn.setText("复制译文"))

    def _toggle_history_panel(self, checked: bool) -> None:
        self._hist_panel.setVisible(checked)
        self._hist_btn.setProperty("active", checked)
        self._hist_btn.style().unpolish(self._hist_btn)
        self._hist_btn.style().polish(self._hist_btn)

    def _on_history_clicked(self, item: QListWidgetItem) -> None:
        entry = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(entry, dict):
            return
        self._src_edit.blockSignals(True)
        self._src_edit.setPlainText(entry.get("source", ""))
        self._src_edit.blockSignals(False)
        self._dst_edit.setPlainText(entry.get("translated", ""))
        self._char_count.setText(f"{len(entry.get('source', ''))} 字")
        self._status_lbl.setText(
            f"历史记录 · {language_name(entry.get('src_lang', 'en'))} → {language_name(entry.get('dst_lang', 'zh'))}"
        )

    def _clear_history(self) -> None:
        self._history.clear()
        self.refresh_history()

    def _toggle_pin(self, checked: bool) -> None:
        self._config.always_on_top = checked
        self._config.save()
        self._pin_btn.setProperty("active", checked)
        self._pin_btn.style().unpolish(self._pin_btn)
        self._pin_btn.style().polish(self._pin_btn)
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, checked)
        self.show()

    def allow_close(self) -> None:
        self._allow_close = True

    def closeEvent(self, event) -> None:
        g = self.geometry()
        self._config.window_geometry = [g.x(), g.y(), g.width(), g.height()]
        self._config.save()
        if not self._allow_close:
            event.ignore()
            self.hide()
            return
        super().closeEvent(event)
