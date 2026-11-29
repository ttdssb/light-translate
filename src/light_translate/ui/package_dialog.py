from __future__ import annotations

import threading

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from light_translate.core.detector import SUPPORTED_LANGUAGES, language_name
from light_translate.core.translator import OfflineTranslator, PackageInfo


class PackageManagerDialog(QDialog):
    """Manage Argos offline translation language packs (any two languages, on-demand download)."""

    _progress_signal = Signal(str)
    _done_signal = Signal(bool, str)
    _remote_loaded = Signal(object, object)  # list[PackageInfo] | None, err | None
    packages_changed = Signal()

    def __init__(
        self,
        translator: OfflineTranslator,
        parent: QWidget | None = None,
        initial_pair: tuple[str, str] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("离线语言包管理")
        self.resize(580, 620)
        self._translator = translator
        self._busy = False
        self._catalog: list[PackageInfo] = []
        self._initial_pair = initial_pair

        self._progress_signal.connect(self._on_progress)
        self._done_signal.connect(self._on_done)
        self._remote_loaded.connect(self._on_remote_loaded)
        self._build_ui()
        self._reload_local_catalog()
        self._update_pair_plan()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        title = QLabel("离线翻译模型包")
        title.setObjectName("SectionTitle")
        root.addWidget(title)

        tip = QLabel(
            "支持任意两种语言互译，所有模型包均由你自主选择是否下载；下载后 100% 本地离线运行。"
        )
        tip.setWordWrap(True)
        tip.setObjectName("SubtleLabel")
        root.addWidget(tip)

        # ── Any-two-languages pair planner card ──
        pair_card = QFrame()
        pair_card.setObjectName("PaneCard")
        pl = QVBoxLayout(pair_card)
        pl.setContentsMargins(14, 12, 14, 12)
        pl.setSpacing(8)

        pair_title = QLabel("任意两种语言互译配对（按需下载）")
        pair_title.setObjectName("CardTitle")
        pl.addWidget(pair_title)

        pair_row = QHBoxLayout()
        pair_row.setSpacing(8)

        self._lang_a = QComboBox()
        self._lang_b = QComboBox()
        for code, name in SUPPORTED_LANGUAGES.items():
            if code != "auto":
                self._lang_a.addItem(f"{name} ({code})", code)
                self._lang_b.addItem(f"{name} ({code})", code)

        init_a, init_b = self._initial_pair or ("ja", "zh")
        if init_a == "auto":
            init_a = "ja"
        if init_b == "auto" or init_b == init_a:
            init_b = "zh" if init_a != "zh" else "en"
        idx_a = self._lang_a.findData(init_a)
        idx_b = self._lang_b.findData(init_b)
        if idx_a >= 0:
            self._lang_a.setCurrentIndex(idx_a)
        if idx_b >= 0:
            self._lang_b.setCurrentIndex(idx_b)

        self._lang_a.currentIndexChanged.connect(self._update_pair_plan)
        self._lang_b.currentIndexChanged.connect(self._update_pair_plan)

        pair_row.addWidget(self._lang_a, 1)
        arrow_lbl = QLabel("⇄")
        arrow_lbl.setObjectName("AccentLabel")
        pair_row.addWidget(arrow_lbl)
        pair_row.addWidget(self._lang_b, 1)

        self._bidir_chk = QCheckBox("双向互译")
        self._bidir_chk.setChecked(True)
        self._bidir_chk.toggled.connect(self._update_pair_plan)
        pair_row.addWidget(self._bidir_chk)
        pl.addLayout(pair_row)

        plan_foot = QHBoxLayout()
        self._plan_lbl = QLabel("")
        self._plan_lbl.setWordWrap(True)
        self._plan_lbl.setObjectName("SubtleLabel")
        plan_foot.addWidget(self._plan_lbl, 1)

        self._pair_dl_btn = QPushButton("下载所需离线包")
        self._pair_dl_btn.setObjectName("PrimaryBtn")
        self._pair_dl_btn.clicked.connect(self._install_planned_pair)
        plan_foot.addWidget(self._pair_dl_btn)
        pl.addLayout(plan_foot)

        root.addWidget(pair_card)

        # ── Progress bar (hidden when idle) ──
        self._status_bar = QFrame()
        self._status_bar.setObjectName("PaneCard")
        sb_layout = QVBoxLayout(self._status_bar)
        sb_layout.setContentsMargins(12, 8, 12, 8)
        self._status_lbl = QLabel("就绪")
        self._status_lbl.setObjectName("AccentLabel")
        self._progress = QProgressBar()
        self._progress.setRange(0, 0)
        self._progress.setFixedHeight(6)
        self._progress.setTextVisible(False)
        sb_layout.addWidget(self._status_lbl)
        sb_layout.addWidget(self._progress)
        self._status_bar.hide()
        root.addWidget(self._status_bar)

        # ── Search & full online catalog bar ──
        search_row = QHBoxLayout()
        search_row.setSpacing(8)
        self._search_input = QLineEdit()
        self._search_input.setPlaceholderText("筛选语言包（输入中文名或代码，如 日语、法语、ja、fr…）")
        self._search_input.textChanged.connect(self._render_list)
        search_row.addWidget(self._search_input, 1)

        self._refresh_remote_btn = QPushButton("加载全部可用语言包")
        self._refresh_remote_btn.clicked.connect(self._load_remote_catalog)
        search_row.addWidget(self._refresh_remote_btn)
        root.addLayout(search_row)

        # ── Scrollable package list (uses ScrollHost objectName so button styles never get overridden!) ──
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        self._list_host = QWidget()
        self._list_host.setObjectName("ScrollHost")
        self._list_layout = QVBoxLayout(self._list_host)
        self._list_layout.setContentsMargins(0, 2, 6, 2)
        self._list_layout.setSpacing(8)
        scroll.setWidget(self._list_host)
        root.addWidget(scroll, 1)

        footer = QHBoxLayout()
        footer.addStretch()
        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(self.accept)
        footer.addWidget(close_btn)
        root.addLayout(footer)

    def _reload_local_catalog(self) -> None:
        self._catalog = self._translator.list_package_catalog()
        self._render_list()

    def _load_remote_catalog(self) -> None:
        if self._busy:
            return
        self._busy = True
        self._status_bar.show()
        self._status_lbl.setText("正在获取完整离线语言包目录…")
        self._refresh_remote_btn.setEnabled(False)

        def _worker() -> None:
            try:
                cat = self._translator.fetch_remote_catalog()
                self._remote_loaded.emit(cat, None)
            except Exception as exc:
                self._remote_loaded.emit(None, str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_remote_loaded(self, catalog: object, err: object) -> None:
        self._busy = False
        self._status_bar.hide()
        self._refresh_remote_btn.setEnabled(True)
        if err or not isinstance(catalog, list):
            QMessageBox.warning(self, "获取目录失败", f"请检查网络连接后重试：\n{err}")
            return
        self._catalog = catalog
        self._refresh_remote_btn.setText(f"已加载全部 ({len(catalog)})")
        self._render_list()

    def _update_pair_plan(self) -> None:
        a = str(self._lang_a.currentData() or "ja")
        b = str(self._lang_b.currentData() or "zh")
        bidir = self._bidir_chk.isChecked()
        arrow = "⇄" if bidir else "→"

        if a == b:
            self._plan_lbl.setText("请选择两种不同的语言。")
            self._pair_dl_btn.setEnabled(False)
            return

        have, missing = self._translator.plan_required_packages(a, b, bidirectional=bidir)
        if not missing:
            self._plan_lbl.setText(f"已支持「{language_name(a)} {arrow} {language_name(b)}」本地离线翻译，无需额外下载。")
            self._plan_lbl.setObjectName("StatusOkLabel")
            self._plan_lbl.style().unpolish(self._plan_lbl)
            self._plan_lbl.style().polish(self._plan_lbl)
            self._pair_dl_btn.setText("已就绪 ✓")
            self._pair_dl_btn.setEnabled(False)
        else:
            missing_str = "、".join(f"{language_name(f)}→{language_name(t)}" for f, t in missing)
            self._plan_lbl.setText(f"需按需下载 {len(missing)} 个离线包：{missing_str}")
            self._plan_lbl.setObjectName("SubtleLabel")
            self._plan_lbl.style().unpolish(self._plan_lbl)
            self._plan_lbl.style().polish(self._plan_lbl)
            self._pair_dl_btn.setText(f"下载 ({len(missing)}个)")
            self._pair_dl_btn.setEnabled(not self._busy)

    def _install_planned_pair(self) -> None:
        if self._busy:
            return
        a = str(self._lang_a.currentData() or "ja")
        b = str(self._lang_b.currentData() or "zh")
        bidir = self._bidir_chk.isChecked()
        _, missing = self._translator.plan_required_packages(a, b, bidirectional=bidir)
        if not missing:
            return
        self._install_pairs(missing)

    def _render_list(self) -> None:
        while self._list_layout.count():
            item = self._list_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        kw = self._search_input.text().strip().lower()
        for pkg in self._catalog:
            if kw:
                hay = f"{pkg.from_name} {pkg.to_name} {pkg.from_code} {pkg.to_code}".lower()
                if kw not in hay:
                    continue

            row = QFrame()
            row.setObjectName("PaneCard")
            rl = QHBoxLayout(row)
            rl.setContentsMargins(12, 10, 12, 10)

            info_col = QVBoxLayout()
            info_col.setSpacing(2)
            name_lbl = QLabel(f"{pkg.from_name}  →  {pkg.to_name}  ({pkg.from_code} → {pkg.to_code})")
            name_lbl.setObjectName("CardTitle")
            info_col.addWidget(name_lbl)

            sub_text = f"已安装 · 版本 {pkg.package_version}" if pkg.installed else "未安装 · 点击按需下载"
            sub_lbl = QLabel(sub_text)
            sub_lbl.setObjectName("StatusOkLabel" if pkg.installed else "MutedLabel")
            info_col.addWidget(sub_lbl)
            rl.addLayout(info_col, 1)

            if pkg.installed:
                btn = QPushButton("卸载")
                btn.setEnabled(not self._busy)
                btn.clicked.connect(lambda _=False, f=pkg.from_code, t=pkg.to_code: self._uninstall(f, t))
            else:
                btn = QPushButton("下载安装")
                btn.setObjectName("PrimaryBtn")
                btn.setEnabled(not self._busy)
                btn.clicked.connect(lambda _=False, f=pkg.from_code, t=pkg.to_code: self._install_pairs([(f, t)]))
            rl.addWidget(btn)
            self._list_layout.addWidget(row)

        self._list_layout.addStretch()

    def _install_pairs(self, pairs: list[tuple[str, str]]) -> None:
        if self._busy or not pairs:
            return
        self._busy = True
        self._status_bar.show()
        self._status_lbl.setText(f"准备下载 {len(pairs)} 个离线模型包…")
        self._pair_dl_btn.setEnabled(False)
        self._refresh_remote_btn.setEnabled(False)
        self._render_list()

        def _worker() -> None:
            try:
                self._translator.install_packages(
                    pairs,
                    progress_cb=lambda msg: self._progress_signal.emit(msg),
                )
                self._done_signal.emit(True, "离线包安装成功！")
            except Exception as exc:
                self._done_signal.emit(False, f"安装失败：{exc}")

        threading.Thread(target=_worker, daemon=True).start()

    def _uninstall(self, from_code: str, to_code: str) -> None:
        if self._busy:
            return
        try:
            self._translator.uninstall_package(from_code, to_code)
            # Refresh installed flags in current catalog
            installed_set = set(self._translator.get_installed_pairs())
            for p in self._catalog:
                p.installed = (p.from_code, p.to_code) in installed_set
            self._render_list()
            self._update_pair_plan()
            self.packages_changed.emit()
        except Exception as exc:
            QMessageBox.warning(self, "卸载失败", str(exc))

    def _on_progress(self, msg: str) -> None:
        self._status_lbl.setText(msg)

    def _on_done(self, ok: bool, msg: str) -> None:
        self._busy = False
        self._status_bar.hide()
        self._refresh_remote_btn.setEnabled(True)
        installed_set = set(self._translator.get_installed_pairs())
        for p in self._catalog:
            p.installed = (p.from_code, p.to_code) in installed_set
        self._render_list()
        self._update_pair_plan()
        if ok:
            self.packages_changed.emit()
        else:
            QMessageBox.warning(self, "离线包下载失败", msg)
