from __future__ import annotations

import io
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def ensure_icon() -> Path:
    ico_path = ROOT / "assets" / "app.ico"
    if ico_path.exists():
        return ico_path

    from PIL import Image
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtWidgets import QApplication

    from light_translate.ui.theme import _render_icon_pixmap

    ico_path.parent.mkdir(parents=True, exist_ok=True)
    _app = QApplication.instance() or QApplication([])
    imgs = []
    for size in (256, 128, 64, 48, 32, 24, 16):
        pix = _render_icon_pixmap(size)
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        pix.save(buf, "PNG")
        imgs.append(Image.open(io.BytesIO(bytes(buf.data()))).convert("RGBA"))
    imgs[0].save(ico_path, format="ICO", append_images=imgs[1:])
    return ico_path


def create_windows_desktop_shortcut() -> None:
    if sys.platform != "win32":
        print("Desktop shortcut helper is only supported on Windows.")
        return

    ico_path = ensure_icon()
    pythonw = ROOT / ".venv" / "Scripts" / "pythonw.exe"
    target = str(pythonw if pythonw.exists() else Path(sys.executable))

    ps_script = (
        "$desktop = [Environment]::GetFolderPath('Desktop'); "
        "$ws = New-Object -ComObject WScript.Shell; "
        "$lnkPath = Join-Path $desktop '轻译 LightTranslate.lnk'; "
        "$sc = $ws.CreateShortcut($lnkPath); "
        f"$sc.TargetPath = '{target}'; "
        "$sc.Arguments = '-m light_translate.main'; "
        f"$sc.WorkingDirectory = '{ROOT}'; "
        f"$sc.IconLocation = '{ico_path}'; "
        "$sc.Description = '轻译 - 本地离线桌面翻译软件'; "
        "$sc.Save(); "
        "Write-Output $lnkPath"
    )
    res = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        check=True,
        capture_output=True,
        text=True,
    )
    print("Created desktop shortcut:", res.stdout.strip())


if __name__ == "__main__":
    create_windows_desktop_shortcut()
