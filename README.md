# 轻译 · LightTranslate

[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![PySide6](https://img.shields.io/badge/UI-PySide6%20(Qt6)-41CD52?logo=qt&logoColor=white)](https://doc.qt.io/qtforpython-6/)
[![Offline NMT](https://img.shields.io/badge/Translation-100%25%20Offline-2468F2)](https://github.com/argosopentech/argos-translate)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

一款主打 **「轻 + 快」** 体验的 Windows **本地离线桌面翻译软件**，灵感来自百度翻译桌面端 1.0。  
无需账号、无需 API Key，下载语言包后即可 **100% 断网运行**，涵盖文本互译、全局划词翻译、截屏离线 OCR 翻译与极简悬浮模式。

---

## 核心特性

- **双引擎一键切换：离线极速（Argos） / 本地 Qwen 大模型**
  - **离线极速模式**：基于 Argos Translate + CTranslate2 离线神经网络翻译引擎，热启动单次翻译仅约 **30 ms**；内置可视化 **「离线语言包管理」**，支持 30+ 语种自由配对按需下载。
  - **本地大模型模式（Qwen）**：支持直接连接本机 **Ollama**（默认 `11434`）或 **LM Studio / llama.cpp**（OpenAI 兼容 `/v1`）上的本地 Qwen2.5 / Qwen3 模型，内置一键扫描本地模型列表与自动屏蔽 Qwen3 `<think>` 思考标签，实现更高质量的本地离线长句润色翻译。
  - 主窗口顶栏、划词译文卡片与系统托盘均支持一键切换引擎。
- **全局划词翻译（划译）**
  - 在浏览器、PDF、文档、IDE 等任意软件中划选或双击文字，光标旁自动浮现蓝色 **「译」** 小图标；划选阶段零剪贴板操作，完全不干扰正常 `Ctrl+C` / `Ctrl+V`。
  - 点击小图标或按全局快捷键 `Alt + D` 弹出悬浮译文卡片，支持钉住窗口、切换目标语言、一键复制、转入主窗口。
- **截屏译图（直接在图片上显示译文 · 离线 OCR）**
  - 按 `Alt + S` 或点击「截屏翻译」时自动隐藏本应用窗口（不遮挡屏幕内容），拉起无抖动高分屏框选蒙版；
  - 使用本地 **RapidOCR（ONNX）** 离线识别文字与坐标并自动合并段落，采样原文周边背景色并**直接将译文覆盖渲染在图片原位置**；支持一键切换「译图 / 原图 / 文字对照」、复制译图与保存 PNG。
- **极简模式 & 系统托盘常驻**
  - 按 `Alt + M` 切换为轻巧无边框悬浮查词条，不遮挡办公学习窗口。
  - 关闭主窗口自动最小化到系统托盘，内置本地翻译历史记录。
- **Windows 深色 / 浅色模式全适配**
  - 自动检测并实时跟随 Windows 深浅色主题（含原生标题栏 DWM 深浅色同步、托盘菜单、弹窗、极简条与主窗口），也可在设置中手动切换。

---

## 快速开始（Windows）

### 方式一：一键脚本安装（推荐）

确保已安装 [uv](https://docs.astral.sh/uv/getting-started/installation/)，克隆仓库后直接双击运行 `setup.bat`：

```powershell
git clone https://github.com/ttdssb/light-translate.git
cd light-translate
.\setup.bat
```

脚本会自动完成：
1. 安装 Python 3.12 虚拟环境及依赖；
2. 下载默认中英互译离线模型（`en → zh` / `zh → en`）；
3. 在桌面创建带图标的 **「轻译 LightTranslate」** 快捷方式。

### 方式二：手动命令行安装

```powershell
uv sync --python 3.12
uv run python -m light_translate.download_models
uv run python -m light_translate.main
```

后续启动可直接双击根目录 `run.bat`（无黑框后台启动）或桌面快捷方式。

---

## 默认全局快捷键

| 功能 | 默认快捷键 | 说明 |
| --- | --- | --- |
| 划词翻译（直接弹窗） | `Alt + D` | 复制当前选中文本并弹出悬浮译文卡 |
| 截屏翻译（离线 OCR） | `Alt + S` | 框选屏幕区域进行本地 OCR 识别并翻译 |
| 呼出 / 隐藏主窗口 | `Alt + Q` | 快速唤起或收起常规主窗口 |
| 切换极简悬浮条 | `Alt + M` | 呼出/隐藏极简模式悬浮输入框 |

> 所有快捷键、划译触发方式（小图标 / 直接弹窗 / 仅快捷键）以及深浅色主题均可在软件右上角 **「设置」** 中自定义。

---

## 项目结构

```text
light-translate/
├── assets/
│   └── app.ico                        # 多分辨率高对比度应用图标
├── scripts/
│   └── create_shortcut.py             # Windows 桌面快捷方式生成脚本
├── src/light_translate/
│   ├── main.py                        # 应用入口、托盘、主题同步与事件编排
│   ├── config.py                      # 持久化配置与翻译历史存储
│   ├── download_models.py             # 默认中英离线模型下载脚本
│   ├── core/
│   │   ├── detector.py                # 离线语言自动检测（Unicode 规则 + langdetect）
│   │   ├── translator.py              # 100% 离线翻译引擎（CTranslate2 + 离线分句 + 多语中转）
│   │   ├── ocr.py                     # 本地离线 OCR 引擎（RapidOCR ONNX）
│   │   └── selection_monitor.py       # Windows 全局划词监听与全局快捷键
│   └── ui/
│       ├── theme.py                   # 深色/浅色双主题 QSS 与 Windows DWM 标题栏同步
│       ├── main_window.py             # 常规双栏翻译主窗口与历史抽屉
│       ├── minimal_window.py          # 极简悬浮查词条
│       ├── popup_widgets.py           # 划词小图标与悬浮译文卡片
│       ├── screenshot_overlay.py      # 无抖动截屏框选蒙版与 OCR 对照窗口
│       ├── package_dialog.py          # 任意双语配对与离线语言包管理器
│       └── settings_dialog.py         # 外观主题、划译与快捷键设置弹窗
├── pyproject.toml
├── setup.bat
├── run.bat
└── LICENSE
```

---

## License

[MIT License](LICENSE)
