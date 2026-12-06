from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

APP_NAME = "轻译 · LightTranslate"
APP_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = APP_DIR / "data"
MODELS_DIR = APP_DIR / "models"
CONFIG_PATH = DATA_DIR / "settings.json"
HISTORY_PATH = DATA_DIR / "history.json"


@dataclass
class AppConfig:
    source_lang: str = "auto"
    target_lang: str = "zh"
    selection_enabled: bool = True
    # "icon": show floating bubble icon on mouse drag; "direct": show translation card directly; "hotkey_only": hotkey only
    selection_mode: str = "icon"
    hotkey_selection: str = "<alt>+d"
    hotkey_screenshot: str = "<alt>+s"
    hotkey_show_main: str = "<alt>+q"
    hotkey_minimal: str = "<alt>+m"
    always_on_top: bool = False
    hide_on_screenshot: bool = True
    auto_copy_ocr: bool = False
    theme: str = "system"  # "system" | "light" | "dark"
    # Translation engine: "offline" (Argos CTranslate2) | "local_llm" (Local Qwen via Ollama/OpenAI API)
    translation_engine: str = "offline"
    llm_base_url: str = "http://127.0.0.1:11434"
    llm_model: str = "qwen2.5:7b"
    llm_disable_thinking: bool = True
    llm_timeout_sec: int = 45
    max_history: int = 100
    window_geometry: list[int] = field(default_factory=lambda: [240, 160, 860, 520])

    @classmethod
    def load(cls) -> "AppConfig":
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        if not CONFIG_PATH.exists():
            cfg = cls()
            cfg.save()
            return cfg
        try:
            raw: dict[str, Any] = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            valid_fields = {f.name for f in cls.__dataclass_fields__.values()}
            filtered = {k: v for k, v in raw.items() if k in valid_fields}
            return cls(**filtered)
        except Exception:
            return cls()

    def save(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        CONFIG_PATH.write_text(
            json.dumps(asdict(self), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )


class HistoryStore:
    def __init__(self, max_items: int = 100) -> None:
        self.max_items = max_items
        self.items: list[dict[str, Any]] = []
        self.load()

    def load(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        if not HISTORY_PATH.exists():
            self.items = []
            return
        try:
            data = json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
            if isinstance(data, list):
                self.items = data[: self.max_items]
        except Exception:
            self.items = []

    def add(self, source: str, translated: str, src_lang: str, dst_lang: str, mode: str = "text") -> None:
        source_clean = source.strip()
        translated_clean = translated.strip()
        if not source_clean or not translated_clean:
            return
        # Deduplicate most recent identical entry
        if self.items and self.items[0].get("source") == source_clean and self.items[0].get("dst_lang") == dst_lang:
            return
        from datetime import datetime

        self.items.insert(
            0,
            {
                "source": source_clean,
                "translated": translated_clean,
                "src_lang": src_lang,
                "dst_lang": dst_lang,
                "mode": mode,
                "time": datetime.now().strftime("%m-%d %H:%M"),
            },
        )
        self.items = self.items[: self.max_items]
        self.save()

    def clear(self) -> None:
        self.items = []
        self.save()

    def save(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        HISTORY_PATH.write_text(
            json.dumps(self.items, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
