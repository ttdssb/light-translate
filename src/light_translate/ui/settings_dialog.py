from __future__ import annotations

import threading

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from light_translate.config import AppConfig
from light_translate.core.llm_translator import list_local_models


class SettingsDialog(QDialog):
    _models_loaded = Signal(object)  # list[str]

    def __init__(self, config: AppConfig, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("偏好设置")
        self.resize(500, 560)
        self._config = config
        self._models_loaded.connect(self._on_models_loaded)
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        title = QLabel("外观、引擎与快捷键设置")
        title.setObjectName("SectionTitle")
        root.addWidget(title)

        # ── General & Hotkeys Card ──
        card = QFrame()
        card.setObjectName("PaneCard")
        form = QFormLayout(card)
        form.setContentsMargins(16, 14, 16, 14)
        form.setSpacing(10)

        self._theme_combo = QComboBox()
        self._theme_combo.addItem("跟随 Windows 深浅色模式（自动）", "system")
        self._theme_combo.addItem("浅色模式", "light")
        self._theme_combo.addItem("深色模式", "dark")
        t_idx = self._theme_combo.findData(self._config.theme)
        if t_idx >= 0:
            self._theme_combo.setCurrentIndex(t_idx)
        form.addRow("界面外观主题：", self._theme_combo)

        self._sel_enable = QCheckBox("开启全局划词翻译（在浏览器、PDF、文档中划选即译）")
        self._sel_enable.setChecked(self._config.selection_enabled)
        form.addRow(self._sel_enable)

        self._hide_on_snip = QCheckBox("截屏翻译时自动隐藏本应用窗口（避免遮挡待截图内容）")
        self._hide_on_snip.setChecked(self._config.hide_on_screenshot)
        form.addRow(self._hide_on_snip)

        self._sel_mode = QComboBox()
        self._sel_mode.addItem("划词后弹出「译」小图标，点击翻译（推荐）", "icon")
        self._sel_mode.addItem("划词松开后立即弹出译文卡片（极速）", "direct")
        self._sel_mode.addItem("仅通过快捷键触发划词翻译", "hotkey_only")
        idx = self._sel_mode.findData(self._config.selection_mode)
        if idx >= 0:
            self._sel_mode.setCurrentIndex(idx)
        form.addRow("划译触发方式：", self._sel_mode)

        self._hk_sel = QLineEdit(self._config.hotkey_selection)
        self._hk_sel.setPlaceholderText("例如 <alt>+d")
        form.addRow("划词翻译快捷键：", self._hk_sel)

        self._hk_snip = QLineEdit(self._config.hotkey_screenshot)
        self._hk_snip.setPlaceholderText("例如 <alt>+s")
        form.addRow("截屏翻译快捷键：", self._hk_snip)

        self._hk_main = QLineEdit(self._config.hotkey_show_main)
        self._hk_main.setPlaceholderText("例如 <alt>+q")
        form.addRow("呼出主窗口快捷键：", self._hk_main)

        self._hk_min = QLineEdit(self._config.hotkey_minimal)
        self._hk_min.setPlaceholderText("例如 <alt>+m")
        form.addRow("极简悬浮条快捷键：", self._hk_min)

        root.addWidget(card)

        # ── Local Qwen LLM Card ──
        llm_card = QFrame()
        llm_card.setObjectName("PaneCard")
        llm_form = QFormLayout(llm_card)
        llm_form.setContentsMargins(16, 14, 16, 14)
        llm_form.setSpacing(10)

        llm_header = QLabel("本地大模型引擎（Qwen / Ollama / LM Studio）")
        llm_header.setObjectName("CardTitle")
        llm_form.addRow(llm_header)

        self._engine_combo = QComboBox()
        self._engine_combo.addItem("离线极速模式（Argos 本地小模型）", "offline")
        self._engine_combo.addItem("本地大模型模式（Qwen）", "local_llm")
        e_idx = self._engine_combo.findData(self._config.translation_engine)
        if e_idx >= 0:
            self._engine_combo.setCurrentIndex(e_idx)
        llm_form.addRow("默认翻译模式：", self._engine_combo)

        self._llm_url = QLineEdit(self._config.llm_base_url)
        self._llm_url.setPlaceholderText("Ollama: http://127.0.0.1:11434  |  LM Studio: http://127.0.0.1:1234/v1")
        llm_form.addRow("本地服务地址：", self._llm_url)

        model_row = QHBoxLayout()
        model_row.setSpacing(8)
        self._llm_model = QComboBox()
        self._llm_model.setEditable(True)
        self._llm_model.setCurrentText(self._config.llm_model)
        model_row.addWidget(self._llm_model, 1)

        self._scan_btn = QPushButton("扫描本地模型")
        self._scan_btn.clicked.connect(self._scan_local_models)
        model_row.addWidget(self._scan_btn)
        llm_form.addRow("模型名称：", model_row)

        self._no_think = QCheckBox("关闭 Qwen3 思考过程（更快速直接输出译文）")
        self._no_think.setChecked(self._config.llm_disable_thinking)
        llm_form.addRow(self._no_think)

        self._scan_hint = QLabel("提示：支持 Ollama（默认 11434 端口）与任意 OpenAI 兼容本地接口（如 LM Studio 1234/v1）。")
        self._scan_hint.setWordWrap(True)
        self._scan_hint.setObjectName("MutedLabel")
        llm_form.addRow(self._scan_hint)

        root.addWidget(llm_card)

        hint = QLabel("快捷键格式示例：<alt>+d、<ctrl>+<alt>+t、<ctrl>+<shift>+s")
        hint.setObjectName("MutedLabel")
        root.addWidget(hint)

        root.addStretch()

        btns = QHBoxLayout()
        btns.addStretch()
        cancel_btn = QPushButton("取消")
        cancel_btn.clicked.connect(self.reject)
        btns.addWidget(cancel_btn)

        save_btn = QPushButton("保存并生效")
        save_btn.setObjectName("PrimaryBtn")
        save_btn.clicked.connect(self._save)
        btns.addWidget(save_btn)
        root.addLayout(btns)

    def _scan_local_models(self) -> None:
        url = self._llm_url.text().strip() or "http://127.0.0.1:11434"
        self._scan_btn.setEnabled(False)
        self._scan_btn.setText("扫描中…")
        self._scan_hint.setText(f"正在连接 {url} 获取本地模型列表…")

        def _worker() -> None:
            models = list_local_models(url)
            self._models_loaded.emit(models)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_models_loaded(self, models: object) -> None:
        self._scan_btn.setEnabled(True)
        self._scan_btn.setText("扫描本地模型")
        if not isinstance(models, list) or not models:
            self._scan_hint.setText("未检测到运行中的本地模型，请先启动 Ollama 或 LM Studio 后再扫描，或手动输入模型名。")
            return

        current = self._llm_model.currentText().strip()
        self._llm_model.clear()
        for m in models:
            self._llm_model.addItem(m)
        if current in models:
            self._llm_model.setCurrentText(current)
        else:
            # Automatically select the top Qwen model (already sorted first)
            self._llm_model.setCurrentIndex(0)
        self._scan_hint.setText(f"已检测到 {len(models)} 个本地模型，已为你优先列出 Qwen 模型。")

    def _save(self) -> None:
        self._config.theme = str(self._theme_combo.currentData() or "system")
        self._config.selection_enabled = self._sel_enable.isChecked()
        self._config.hide_on_screenshot = self._hide_on_snip.isChecked()
        self._config.selection_mode = str(self._sel_mode.currentData() or "icon")
        self._config.hotkey_selection = self._hk_sel.text().strip() or "<alt>+d"
        self._config.hotkey_screenshot = self._hk_snip.text().strip() or "<alt>+s"
        self._config.hotkey_show_main = self._hk_main.text().strip() or "<alt>+q"
        self._config.hotkey_minimal = self._hk_min.text().strip() or "<alt>+m"
        self._config.translation_engine = str(self._engine_combo.currentData() or "offline")
        self._config.llm_base_url = self._llm_url.text().strip() or "http://127.0.0.1:11434"
        self._config.llm_model = self._llm_model.currentText().strip() or "qwen2.5:7b"
        self._config.llm_disable_thinking = self._no_think.isChecked()
        self._config.save()
        self.accept()
