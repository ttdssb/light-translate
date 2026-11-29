from __future__ import annotations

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


class SettingsDialog(QDialog):
    def __init__(self, config: AppConfig, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("偏好设置")
        self.resize(440, 360)
        self._config = config
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(14)

        title = QLabel("外观、划译与快捷键设置")
        title.setObjectName("SectionTitle")
        root.addWidget(title)

        card = QFrame()
        card.setObjectName("PaneCard")
        form = QFormLayout(card)
        form.setContentsMargins(16, 14, 16, 14)
        form.setSpacing(12)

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

    def _save(self) -> None:
        self._config.theme = str(self._theme_combo.currentData() or "system")
        self._config.selection_enabled = self._sel_enable.isChecked()
        self._config.selection_mode = str(self._sel_mode.currentData() or "icon")
        self._config.hotkey_selection = self._hk_sel.text().strip() or "<alt>+d"
        self._config.hotkey_screenshot = self._hk_snip.text().strip() or "<alt>+s"
        self._config.hotkey_show_main = self._hk_main.text().strip() or "<alt>+q"
        self._config.hotkey_minimal = self._hk_min.text().strip() or "<alt>+m"
        self._config.save()
        self.accept()
