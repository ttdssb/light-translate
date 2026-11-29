@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" -m light_translate.main
) else (
    echo [提示] 尚未初始化环境，请先双击运行 setup.bat 完成安装。
    pause
)
