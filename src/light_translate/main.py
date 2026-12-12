from __future__ import annotations

import sys
import threading
import time

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QAction, QGuiApplication
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from light_translate.config import APP_NAME, AppConfig, HistoryStore
from light_translate.core.ocr import OfflineOCREngine
from light_translate.core.selection_monitor import (
    SelectionMonitor,
    get_clipboard_seq,
    send_safe_ctrl_c,
)
from light_translate.core.translator import HybridTranslator, TranslationResult
from light_translate.ui.main_window import MainWindow
from light_translate.ui.minimal_window import MinimalWindow
from light_translate.ui.package_dialog import PackageManagerDialog
from light_translate.ui.popup_widgets import FloatingTranslationCard, SelectionBubble
from light_translate.ui.screenshot_overlay import ScreenshotOverlay, ScreenshotResultDialog
from light_translate.ui.settings_dialog import SettingsDialog
from light_translate.ui.theme import (
    apply_windows_titlebar_theme,
    build_stylesheet,
    create_app_icon,
    resolve_is_dark,
)


class LightTranslateApp(QObject):
    _capture_ready = Signal(int, int, int, object)  # x, y, seq_after_copy, old_text_or_none

    def __init__(self, qt_app: QApplication) -> None:
        super().__init__()
        self.qt_app = qt_app
        self._capture_busy = False
        self._hidden_for_screenshot: tuple[bool, bool] = (False, False)
        self._capture_ready.connect(self._on_capture_ready)
        self.qt_app.setQuitOnLastWindowClosed(False)
        self.qt_app.setApplicationName(APP_NAME)

        self.icon = create_app_icon(64)
        self.qt_app.setWindowIcon(self.icon)

        self.config = AppConfig.load()
        self._is_dark = resolve_is_dark(self.config.theme)
        self.qt_app.setStyleSheet(build_stylesheet(self._is_dark))
        self.history = HistoryStore(max_items=self.config.max_history)
        self.translator = HybridTranslator(self.config)
        self.ocr_engine = OfflineOCREngine()
        self.monitor = SelectionMonitor()

        # Windows & widgets
        self.main_window = MainWindow(
            self.config,
            self.history,
            self.translator,
            on_translated=lambda r: self._record_history(r, "text"),
        )
        self.main_window.setWindowIcon(self.icon)

        self.minimal_window = MinimalWindow(
            self.translator,
            on_translated=lambda r: self._record_history(r, "text"),
        )
        self.minimal_window.setWindowIcon(self.icon)

        self.bubble = SelectionBubble()
        self.floating_card = FloatingTranslationCard(
            self.translator,
            on_translated=lambda r: self._record_history(r, "selection"),
        )

        self.screenshot_overlay = ScreenshotOverlay()
        self.screenshot_dialog = ScreenshotResultDialog(
            self.ocr_engine,
            self.translator,
            config=self.config,
            on_translated=lambda r: self._record_history(r, "ocr"),
        )
        self.screenshot_dialog.setWindowIcon(self.icon)

        self._wire_signals()
        self._setup_tray()
        self._apply_theme()
        self._start_monitor()

        try:
            QGuiApplication.styleHints().colorSchemeChanged.connect(self._on_system_theme_changed)
        except Exception:
            pass

    def _apply_theme(self) -> None:
        self._is_dark = resolve_is_dark(self.config.theme)
        self.qt_app.setStyleSheet(build_stylesheet(self._is_dark))
        apply_windows_titlebar_theme(self.main_window, self._is_dark)
        apply_windows_titlebar_theme(self.screenshot_dialog, self._is_dark)

    def _on_system_theme_changed(self, *_args) -> None:
        if self.config.theme == "system":
            self._apply_theme()

    def _wire_signals(self) -> None:
        # Main window actions
        self.main_window.request_screenshot.connect(self.start_screenshot)
        self.main_window.request_minimal_mode.connect(self.switch_to_minimal)
        self.main_window.request_packages.connect(self.open_packages)
        self.main_window.request_packages_for_pair.connect(self.open_packages_for_pair)
        self.main_window.request_settings.connect(self.open_settings)
        self.main_window.engine_changed.connect(self._on_engine_changed)

        # Minimal window actions
        self.minimal_window.switch_to_main.connect(self.switch_to_main)
        self.minimal_window.request_screenshot.connect(self.start_screenshot)

        # Selection bubble -> safe capture & floating card -> main window
        self.bubble.clicked.connect(self._capture_and_translate_at)
        self.bubble.hidden.connect(lambda: self.monitor.set_bubble_visible(False))
        self.floating_card.open_in_main.connect(self._open_in_main_with_text)
        self.floating_card.toggle_engine.connect(self._toggle_engine_mode)

        # Screenshot overlay -> in-place image translation dialog
        self.screenshot_overlay.captured.connect(self._on_screenshot_captured)
        self.screenshot_overlay.cancelled.connect(self._on_screenshot_cancelled)
        self.screenshot_dialog.request_resnip.connect(self.start_screenshot)
        self.screenshot_dialog.engine_changed.connect(self._on_screenshot_engine_changed)

        # Global monitor signals (use Qt QCursor.pos() for exact HiDPI coordinates)
        self.monitor.selection_hint.connect(self._on_selection_hint)
        self.monitor.dismiss_bubble.connect(self._on_dismiss_bubble)
        self.monitor.request_capture_translate.connect(self._on_request_capture_translate)
        self.monitor.hotkey_screenshot.connect(self.start_screenshot)
        self.monitor.hotkey_show_main.connect(self.toggle_main_window)
        self.monitor.hotkey_toggle_minimal.connect(self.toggle_minimal_window)

    def _setup_tray(self) -> None:
        self.tray = QSystemTrayIcon(self.icon, self.qt_app)
        self.tray.setToolTip(f"{APP_NAME}（离线翻译已就绪）")

        menu = QMenu()

        act_show = QAction("显示主窗口 (Alt+Q)", menu)
        act_show.triggered.connect(self.show_main_window)
        menu.addAction(act_show)

        act_min = QAction("极简悬浮模式 (Alt+M)", menu)
        act_min.triggered.connect(lambda: self.switch_to_minimal(""))
        menu.addAction(act_min)

        act_snip = QAction("截屏翻译 (Alt+S)", menu)
        act_snip.triggered.connect(self.start_screenshot)
        menu.addAction(act_snip)

        menu.addSeparator()

        self._act_sel_toggle = QAction("开启全局划词翻译", menu)
        self._act_sel_toggle.setCheckable(True)
        self._act_sel_toggle.setChecked(self.config.selection_enabled)
        self._act_sel_toggle.toggled.connect(self._toggle_selection_enabled)
        menu.addAction(self._act_sel_toggle)

        self._act_llm_toggle = QAction("使用本地 Qwen 大模型翻译", menu)
        self._act_llm_toggle.setCheckable(True)
        self._act_llm_toggle.setChecked(self.config.translation_engine == "local_llm")
        self._act_llm_toggle.toggled.connect(self._toggle_llm_from_tray)
        menu.addAction(self._act_llm_toggle)

        act_pkg = QAction("离线语言包管理…", menu)
        act_pkg.triggered.connect(self.open_packages)
        menu.addAction(act_pkg)

        act_set = QAction("偏好设置…", menu)
        act_set.triggered.connect(self.open_settings)
        menu.addAction(act_set)

        menu.addSeparator()

        act_quit = QAction("退出轻译", menu)
        act_quit.triggered.connect(self.quit_app)
        menu.addAction(act_quit)

        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def _start_monitor(self) -> None:
        self.monitor.start(
            enabled=self.config.selection_enabled,
            mode=self.config.selection_mode,
            hotkey_selection=self.config.hotkey_selection,
            hotkey_screenshot=self.config.hotkey_screenshot,
            hotkey_show_main=self.config.hotkey_show_main,
            hotkey_minimal=self.config.hotkey_minimal,
        )

    def _record_history(self, res: TranslationResult, mode: str) -> None:
        self.history.add(
            source=res.source_text,
            translated=res.translated_text,
            src_lang=res.detected_source_lang,
            dst_lang=res.target_lang,
            mode=mode,
        )
        self.main_window.refresh_history()

    def _on_selection_hint(self, _phys_x: int, _phys_y: int) -> None:
        from PySide6.QtGui import QCursor

        pos = QCursor.pos()
        self.bubble.show_at(pos.x(), pos.y())
        self.monitor.set_bubble_visible(True)

    def _on_dismiss_bubble(self) -> None:
        if not self.bubble.isVisible():
            self.monitor.set_bubble_visible(False)
            return
        from PySide6.QtGui import QCursor

        # Do NOT hide the bubble when the user is clicking ON the bubble itself!
        if self.bubble.frameGeometry().adjusted(-8, -8, 8, 8).contains(QCursor.pos()):
            return
        self.bubble.hide()
        self.monitor.set_bubble_visible(False)

    def _on_request_capture_translate(self, _phys_x: int, _phys_y: int) -> None:
        from PySide6.QtGui import QCursor

        pos = QCursor.pos()
        self._capture_and_translate_at(pos.x(), pos.y())

    def _capture_and_translate_at(self, x: int, y: int) -> None:
        if self._capture_busy:
            return
        self._capture_busy = True
        self.bubble.hide()

        # Safely snapshot plain-text clipboard via Qt (never touches non-text/image/file clipboards)
        cb = self.qt_app.clipboard()
        mime = cb.mimeData()
        old_text: str | None = None
        if mime is not None and mime.hasText() and not mime.hasUrls() and not mime.hasImage():
            old_text = cb.text()
        seq_before = get_clipboard_seq()

        def _worker() -> None:
            try:
                # Brief pause so mouse release on the bubble finishes before Ctrl+C is sent
                time.sleep(0.05)
                send_safe_ctrl_c()
                deadline = time.perf_counter() + 0.28
                seq_after = seq_before
                while time.perf_counter() < deadline:
                    time.sleep(0.025)
                    cur = get_clipboard_seq()
                    if cur != seq_before:
                        seq_after = cur
                        break
                self._capture_ready.emit(x, y, seq_after if seq_after != seq_before else -1, old_text)
            except Exception:
                self._capture_ready.emit(x, y, -1, None)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_capture_ready(self, x: int, y: int, seq_after: int, old_text: object) -> None:
        self._capture_busy = False
        if seq_after < 0:
            return
        cb = self.qt_app.clipboard()
        captured = cb.text().strip()

        # Only restore previous plain text if clipboard wasn't modified again by the user
        if isinstance(old_text, str) and get_clipboard_seq() == seq_after and old_text != captured:
            cb.setText(old_text)

        if captured and len(captured) <= 5000:
            self.floating_card.translate_and_show(captured, x, y, self.config.target_lang)

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.show_main_window()

    def show_main_window(self) -> None:
        self.minimal_window.hide()
        self.main_window.showNormal()
        self.main_window.raise_()
        self.main_window.activateWindow()

    def toggle_main_window(self) -> None:
        if self.main_window.isVisible() and self.main_window.isActiveWindow():
            self.main_window.hide()
        else:
            self.show_main_window()

    def switch_to_minimal(self, text: str = "") -> None:
        self.main_window.hide()
        self.minimal_window.show_with_text(text, self.config.target_lang)

    def toggle_minimal_window(self) -> None:
        if self.minimal_window.isVisible():
            self.minimal_window.hide()
        else:
            self.minimal_window.show_with_text("", self.config.target_lang)

    def switch_to_main(self, text: str = "") -> None:
        self.minimal_window.hide()
        self.show_main_window()
        if text.strip():
            self.main_window.set_text_and_translate(text.strip())

    def _open_in_main_with_text(self, text: str, target_lang: str) -> None:
        self.show_main_window()
        self.main_window.set_text_and_translate(text, target_lang)

    def start_screenshot(self) -> None:
        self.bubble.hide()
        self.floating_card.hide()
        self.screenshot_dialog.hide()

        # Hide our own app windows during screenshot capture so they never obstruct the screen
        if self.config.hide_on_screenshot:
            was_main = self.main_window.isVisible()
            was_minimal = self.minimal_window.isVisible()
            self._hidden_for_screenshot = (was_main, was_minimal)
            if was_main:
                self.main_window.hide()
            if was_minimal:
                self.minimal_window.hide()
            delay_ms = 220
        else:
            self._hidden_for_screenshot = (False, False)
            delay_ms = 120

        # Wait briefly so Windows DWM fade-out completes before grabbing the screen
        QTimer.singleShot(delay_ms, self.screenshot_overlay.begin_capture)

    def _on_screenshot_captured(self, img, pix) -> None:
        self._hidden_for_screenshot = (False, False)
        self.screenshot_dialog.process_capture(img, pix, self.config.target_lang)
        apply_windows_titlebar_theme(self.screenshot_dialog, self._is_dark)

    def _on_screenshot_engine_changed(self, engine: str) -> None:
        self.main_window.refresh_offline_badge()
        self._on_engine_changed(engine)

    def _on_screenshot_cancelled(self) -> None:
        was_main, was_minimal = self._hidden_for_screenshot
        self._hidden_for_screenshot = (False, False)
        if was_main:
            self.show_main_window()
        elif was_minimal:
            self.minimal_window.show()

    def open_packages(self) -> None:
        self.open_packages_for_pair("", "")

    def open_packages_for_pair(self, lang_a: str, lang_b: str) -> None:
        pair = (lang_a, lang_b) if lang_a and lang_b else None
        dlg = PackageManagerDialog(
            self.translator,
            parent=self.main_window if self.main_window.isVisible() else None,
            initial_pair=pair,
        )
        apply_windows_titlebar_theme(dlg, self._is_dark)
        dlg.packages_changed.connect(self.main_window.refresh_offline_badge)
        dlg.packages_changed.connect(self.main_window.translate_now)
        dlg.exec()

    def open_settings(self) -> None:
        dlg = SettingsDialog(self.config, parent=self.main_window if self.main_window.isVisible() else None)
        apply_windows_titlebar_theme(dlg, self._is_dark)
        if dlg.exec():
            self._apply_theme()
            self.main_window.refresh_offline_badge()
            self._act_llm_toggle.blockSignals(True)
            self._act_llm_toggle.setChecked(self.config.translation_engine == "local_llm")
            self._act_llm_toggle.blockSignals(False)
            self._act_sel_toggle.blockSignals(True)
            self._act_sel_toggle.setChecked(self.config.selection_enabled)
            self._act_sel_toggle.blockSignals(False)
            self.monitor.configure(
                enabled=self.config.selection_enabled,
                mode=self.config.selection_mode,
                hotkey_selection=self.config.hotkey_selection,
                hotkey_screenshot=self.config.hotkey_screenshot,
                hotkey_show_main=self.config.hotkey_show_main,
                hotkey_minimal=self.config.hotkey_minimal,
            )

    def _on_engine_changed(self, engine: str) -> None:
        self._act_llm_toggle.blockSignals(True)
        self._act_llm_toggle.setChecked(engine == "local_llm")
        self._act_llm_toggle.blockSignals(False)

    def _toggle_llm_from_tray(self, checked: bool) -> None:
        self.config.translation_engine = "local_llm" if checked else "offline"
        self.config.save()
        self.main_window.refresh_offline_badge()

    def _toggle_engine_mode(self) -> None:
        new_engine = "offline" if self.config.translation_engine == "local_llm" else "local_llm"
        self.config.translation_engine = new_engine
        self.config.save()
        self.main_window.refresh_offline_badge()
        self._on_engine_changed(new_engine)

    def _toggle_selection_enabled(self, checked: bool) -> None:
        self.config.selection_enabled = checked
        self.config.save()
        self.monitor.configure(
            enabled=self.config.selection_enabled,
            mode=self.config.selection_mode,
            hotkey_selection=self.config.hotkey_selection,
            hotkey_screenshot=self.config.hotkey_screenshot,
            hotkey_show_main=self.config.hotkey_show_main,
            hotkey_minimal=self.config.hotkey_minimal,
        )

    def quit_app(self) -> None:
        self.monitor.stop()
        self.tray.hide()
        self.main_window.allow_close()
        self.main_window.close()
        self.qt_app.quit()

    def run(self) -> int:
        self.show_main_window()
        return self.qt_app.exec()


def main() -> int:
    qt_app = QApplication(sys.argv)
    controller = LightTranslateApp(qt_app)
    return controller.run()


if __name__ == "__main__":
    raise SystemExit(main())
