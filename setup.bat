@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ==================================================
echo   轻译 LightTranslate 一键安装脚本
echo ==================================================
echo.

where uv >nul 2>nul
if %errorlevel% neq 0 (
    echo [错误] 未检测到 uv，请先安装 uv：
    echo        powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
    pause
    exit /b 1
)

echo [1/3] 正在安装 Python 3.12 依赖环境...
uv sync --python 3.12
if %errorlevel% neq 0 (
    echo [错误] 依赖安装失败，请检查网络连接。
    pause
    exit /b 1
)

echo.
echo [2/3] 正在下载默认中英互译离线模型（仅首次需要联网）...
".venv\Scripts\python.exe" -m light_translate.download_models
if %errorlevel% neq 0 (
    echo [提示] 默认模型下载未完成，你也可以启动软件后在「离线包」中随时下载。
)

echo.
echo [3/3] 正在创建桌面快捷方式...
".venv\Scripts\python.exe" scripts\create_shortcut.py

echo.
echo ==================================================
echo   安装完成！可双击桌面「轻译 LightTranslate」或 run.bat 启动
echo ==================================================
pause
