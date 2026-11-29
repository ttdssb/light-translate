from __future__ import annotations

import ctypes
import math
import os
import threading
import time
from ctypes import wintypes

from PySide6.QtCore import QObject, Signal
from pynput import keyboard, mouse

_VK_CONTROL = 0x11
_VK_MENU = 0x12
_VK_C = 0x43
_KEYEVENTF_KEYUP = 0x0002

_user32 = ctypes.windll.user32


def _get_foreground_pid() -> int:
    hwnd = _user32.GetForegroundWindow()
    if not hwnd:
        return -1
    pid = wintypes.DWORD(0)
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def _get_cursor_pos() -> tuple[int, int]:
    pt = wintypes.POINT()
    _user32.GetCursorPos(ctypes.byref(pt))
    return int(pt.x), int(pt.y)


def get_clipboard_seq() -> int:
    return int(_user32.GetClipboardSequenceNumber())


def send_safe_ctrl_c() -> None:
    """Send a clean Ctrl+C without leaving any modifier key stuck."""
    # Wait briefly if user is still holding Alt (e.g. from Alt+D hotkey)
    deadline = time.perf_counter() + 0.35
    while time.perf_counter() < deadline:
        alt_down = bool(_user32.GetAsyncKeyState(_VK_MENU) & 0x8000)
        ctrl_down = bool(_user32.GetAsyncKeyState(_VK_CONTROL) & 0x8000)
        if not alt_down and not ctrl_down:
            break
        time.sleep(0.02)

    ctrl_was_down = bool(_user32.GetAsyncKeyState(_VK_CONTROL) & 0x8000)
    try:
        if not ctrl_was_down:
            _user32.keybd_event(_VK_CONTROL, 0, 0, 0)
        _user32.keybd_event(_VK_C, 0, 0, 0)
        time.sleep(0.02)
        _user32.keybd_event(_VK_C, 0, _KEYEVENTF_KEYUP, 0)
    finally:
        if not ctrl_was_down:
            _user32.keybd_event(_VK_CONTROL, 0, _KEYEVENTF_KEYUP, 0)


class SelectionMonitor(QObject):
    """Global mouse selection detector + global hotkeys for Windows.

    In 'icon' mode (default), mouse selection NEVER touches the clipboard or sends Ctrl+C —
    it only notifies the UI to show the floating bubble. Clipboard copy is ONLY performed
    when the user explicitly clicks the bubble or triggers the Alt+D hotkey.
    """

    # Emitted in 'icon' mode on drag/double-click (zero clipboard interference!)
    selection_hint = Signal(int, int)  # x, y
    # Emitted when user clicks elsewhere (to dismiss floating bubble)
    dismiss_bubble = Signal()
    # Emitted when immediate capture+translate is requested (Alt+D or 'direct' mode)
    request_capture_translate = Signal(int, int)  # x, y

    hotkey_screenshot = Signal()
    hotkey_show_main = Signal()
    hotkey_toggle_minimal = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._own_pid = os.getpid()
        self._enabled = True
        self._mode = "icon"  # "icon" | "direct" | "hotkey_only"
        self._mouse_listener: mouse.Listener | None = None
        self._hotkey_listener: keyboard.GlobalHotKeys | None = None

        # Mouse gesture tracking
        self._press_pos: tuple[int, int] | None = None
        self._press_time: float = 0.0
        self._last_click_pos: tuple[int, int] | None = None
        self._last_click_time: float = 0.0

    def configure(
        self,
        *,
        enabled: bool,
        mode: str,
        hotkey_selection: str,
        hotkey_screenshot: str,
        hotkey_show_main: str,
        hotkey_minimal: str,
    ) -> None:
        self._enabled = enabled
        self._mode = mode
        self._restart_hotkeys(
            hotkey_selection=hotkey_selection,
            hotkey_screenshot=hotkey_screenshot,
            hotkey_show_main=hotkey_show_main,
            hotkey_minimal=hotkey_minimal,
        )

    def start(
        self,
        *,
        enabled: bool,
        mode: str,
        hotkey_selection: str,
        hotkey_screenshot: str,
        hotkey_show_main: str,
        hotkey_minimal: str,
    ) -> None:
        self._enabled = enabled
        self._mode = mode
        if self._mouse_listener is None:
            self._mouse_listener = mouse.Listener(on_click=self._on_click)
            self._mouse_listener.daemon = True
            self._mouse_listener.start()
        self._restart_hotkeys(
            hotkey_selection=hotkey_selection,
            hotkey_screenshot=hotkey_screenshot,
            hotkey_show_main=hotkey_show_main,
            hotkey_minimal=hotkey_minimal,
        )

    def stop(self) -> None:
        if self._mouse_listener is not None:
            try:
                self._mouse_listener.stop()
            except Exception:
                pass
            self._mouse_listener = None
        if self._hotkey_listener is not None:
            try:
                self._hotkey_listener.stop()
            except Exception:
                pass
            self._hotkey_listener = None

    def _restart_hotkeys(
        self,
        *,
        hotkey_selection: str,
        hotkey_screenshot: str,
        hotkey_show_main: str,
        hotkey_minimal: str,
    ) -> None:
        if self._hotkey_listener is not None:
            try:
                self._hotkey_listener.stop()
            except Exception:
                pass
            self._hotkey_listener = None

        mapping = {}
        if hotkey_selection:
            mapping[hotkey_selection] = self._on_hotkey_selection
        if hotkey_screenshot:
            mapping[hotkey_screenshot] = self._on_hotkey_screenshot
        if hotkey_show_main:
            mapping[hotkey_show_main] = self._on_hotkey_show_main
        if hotkey_minimal:
            mapping[hotkey_minimal] = self._on_hotkey_minimal

        if not mapping:
            return
        try:
            self._hotkey_listener = keyboard.GlobalHotKeys(mapping)
            self._hotkey_listener.daemon = True
            self._hotkey_listener.start()
        except Exception:
            self._hotkey_listener = None

    def _on_hotkey_selection(self) -> None:
        x, y = _get_cursor_pos()
        self.request_capture_translate.emit(x, y)

    def _on_hotkey_screenshot(self) -> None:
        self.hotkey_screenshot.emit()

    def _on_hotkey_show_main(self) -> None:
        self.hotkey_show_main.emit()

    def _on_hotkey_minimal(self) -> None:
        self.hotkey_toggle_minimal.emit()

    def _on_click(self, x: int, y: int, button: mouse.Button, pressed: bool) -> None:
        if not self._enabled or self._mode == "hotkey_only":
            return
        if button != mouse.Button.left:
            if pressed:
                self.dismiss_bubble.emit()
            return

        now = time.perf_counter()
        if pressed:
            self._press_pos = (x, y)
            self._press_time = now
            # Dismiss previous bubble if clicking outside our own app
            if _get_foreground_pid() != self._own_pid:
                self.dismiss_bubble.emit()
            return

        if self._press_pos is None:
            return

        px, py = self._press_pos
        self._press_pos = None

        # Ignore selections inside our own app windows
        if _get_foreground_pid() == self._own_pid:
            return

        dist = math.hypot(x - px, y - py)
        is_drag = dist >= 16.0 and (now - self._press_time) >= 0.08

        is_double_click = False
        if not is_drag and self._last_click_pos is not None:
            dt = now - self._last_click_time
            dc_dist = math.hypot(x - self._last_click_pos[0], y - self._last_click_pos[1])
            if dt <= 0.36 and dc_dist <= 6.0:
                is_double_click = True
                self._last_click_pos = None
            else:
                self._last_click_pos = (x, y)
                self._last_click_time = now
        elif not is_drag:
            self._last_click_pos = (x, y)
            self._last_click_time = now
        else:
            self._last_click_pos = None

        if is_drag or is_double_click:
            if self._mode == "direct":
                self.request_capture_translate.emit(x, y)
            else:
                # Icon mode: NEVER touch clipboard until user clicks the bubble!
                self.selection_hint.emit(x, y)
