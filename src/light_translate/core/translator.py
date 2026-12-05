from __future__ import annotations

import os
import re
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable

from light_translate.config import MODELS_DIR
from light_translate.core.detector import detect_language, language_name, smart_target_language

# Keep offline Argos models, config & cache self-contained inside the project folder
_XDG_DATA = MODELS_DIR / "xdg_data"
_XDG_CACHE = MODELS_DIR / "xdg_cache"
_XDG_CONFIG = MODELS_DIR / "xdg_config"
_ARGOS_DIR = MODELS_DIR / "argos"
_XDG_DATA.mkdir(parents=True, exist_ok=True)
_XDG_CACHE.mkdir(parents=True, exist_ok=True)
_XDG_CONFIG.mkdir(parents=True, exist_ok=True)
_ARGOS_DIR.mkdir(parents=True, exist_ok=True)
os.environ.setdefault("XDG_DATA_HOME", str(_XDG_DATA))
os.environ.setdefault("XDG_CACHE_HOME", str(_XDG_CACHE))
os.environ.setdefault("XDG_CONFIG_HOME", str(_XDG_CONFIG))
os.environ.setdefault("ARGOS_PACKAGES_DIR", str(_ARGOS_DIR))


_SENTENCE_SPLIT_RE = re.compile(r"(?<=[。！？!?；;])\s*|(?<=\.)\s+(?=[A-Z0-9\u4e00-\u9fff])")


class OfflineSentencizer:
    """100% pure-Python offline sentence boundary splitter (zero network calls, instant startup)."""

    def split_sentences(self, text: str) -> list[str]:
        cleaned = text.strip()
        if not cleaned:
            return []
        parts = [p.strip() for p in _SENTENCE_SPLIT_RE.split(cleaned) if p.strip()]
        return parts or [cleaned]


@dataclass
class TranslationResult:
    source_text: str
    translated_text: str
    detected_source_lang: str
    target_lang: str
    elapsed_ms: int
    offline: bool = True
    engine: str = "offline"
    error: str | None = None


@dataclass
class PackageInfo:
    from_code: str
    to_code: str
    from_name: str
    to_name: str
    installed: bool
    package_version: str = ""


# Curated list of popular offline language pairs (direct or pivot via English)
POPULAR_PAIRS: list[tuple[str, str]] = [
    ("en", "zh"),
    ("zh", "en"),
    ("ja", "en"),
    ("en", "ja"),
    ("ko", "en"),
    ("en", "ko"),
    ("fr", "en"),
    ("en", "fr"),
    ("de", "en"),
    ("en", "de"),
    ("es", "en"),
    ("en", "es"),
    ("ru", "en"),
    ("en", "ru"),
    ("pt", "en"),
    ("en", "pt"),
    ("it", "en"),
    ("en", "it"),
    ("ar", "en"),
    ("en", "ar"),
]


class OfflineTranslator:
    """100% Offline neural machine translation powered by Argos packages + CTranslate2."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._sentencizer = OfflineSentencizer()
        # Cache loaded (pkg, ctranslate2.Translator) per (from_code, to_code)
        self._ct2_cache: dict[tuple[str, str], tuple[Any, Any]] = {}

    def _import_argos(self):
        import argostranslate.package as argos_pkg
        import argostranslate.translate as argos_translate

        return argos_pkg, argos_translate

    def get_installed_pairs(self) -> list[tuple[str, str]]:
        with self._lock:
            argos_pkg, _ = self._import_argos()
            return [
                (p.from_code, p.to_code)
                for p in argos_pkg.get_installed_packages()
                if getattr(p, "type", "translate") == "translate"
            ]

    def get_installed_language_codes(self) -> list[str]:
        pairs = self.get_installed_pairs()
        codes: set[str] = set()
        for f, t in pairs:
            codes.add(f)
            codes.add(t)
        return sorted(codes)

    def has_zh_en_ready(self) -> bool:
        pairs = set(self.get_installed_pairs())
        return ("en", "zh") in pairs and ("zh", "en") in pairs

    def _get_pair_engine(self, from_code: str, to_code: str) -> tuple[Any, Any] | None:
        key = (from_code, to_code)
        if key in self._ct2_cache:
            return self._ct2_cache[key]

        import ctranslate2
        from argostranslate import settings as argos_settings

        argos_pkg, _ = self._import_argos()
        pkg = next(
            (
                p
                for p in argos_pkg.get_installed_packages()
                if p.from_code == from_code and p.to_code == to_code
            ),
            None,
        )
        if pkg is None:
            return None

        model_path = str(pkg.package_path / "model")
        ct2_translator = ctranslate2.Translator(
            model_path,
            device=argos_settings.device,
            inter_threads=argos_settings.inter_threads,
            intra_threads=argos_settings.intra_threads,
            compute_type=argos_settings.compute_type,
        )
        self._ct2_cache[key] = (pkg, ct2_translator)
        return pkg, ct2_translator

    def _translate_direct(self, pkg: Any, ct2_translator: Any, text: str) -> str:
        _, argos_translate = self._import_argos()
        lines = text.splitlines()
        out_lines: list[str] = []
        for line in lines:
            stripped = line.strip()
            if not stripped:
                out_lines.append("")
                continue
            hyps = argos_translate.apply_packaged_translation(
                pkg,
                stripped,
                ct2_translator,
                self._sentencizer,
                num_hypotheses=1,
            )
            out_lines.append(hyps[0].value if hyps else stripped)
        return "\n".join(out_lines)

    def translate(self, text: str, source_lang: str = "auto", target_lang: str = "zh") -> TranslationResult:
        start = time.perf_counter()
        raw = text.strip()
        if not raw:
            return TranslationResult(
                source_text="",
                translated_text="",
                detected_source_lang=source_lang if source_lang != "auto" else "en",
                target_lang=target_lang,
                elapsed_ms=0,
            )

        detected = detect_language(raw) if source_lang == "auto" else source_lang
        resolved_target = smart_target_language(detected, target_lang) if source_lang == "auto" else target_lang

        if detected == resolved_target:
            return TranslationResult(
                source_text=raw,
                translated_text=raw,
                detected_source_lang=detected,
                target_lang=resolved_target,
                elapsed_ms=int((time.perf_counter() - start) * 1000),
            )

        try:
            with self._lock:
                direct = self._get_pair_engine(detected, resolved_target)
                if direct is not None:
                    pkg, ct2 = direct
                    out = self._translate_direct(pkg, ct2, raw)
                    return TranslationResult(
                        source_text=raw,
                        translated_text=out,
                        detected_source_lang=detected,
                        target_lang=resolved_target,
                        elapsed_ms=int((time.perf_counter() - start) * 1000),
                    )

                # Pivot automatically via English if both legs exist (e.g. ja -> en -> zh)
                if detected != "en" and resolved_target != "en":
                    leg1 = self._get_pair_engine(detected, "en")
                    leg2 = self._get_pair_engine("en", resolved_target)
                    if leg1 is not None and leg2 is not None:
                        mid = self._translate_direct(leg1[0], leg1[1], raw)
                        out = self._translate_direct(leg2[0], leg2[1], mid)
                        return TranslationResult(
                            source_text=raw,
                            translated_text=out,
                            detected_source_lang=detected,
                            target_lang=resolved_target,
                            elapsed_ms=int((time.perf_counter() - start) * 1000),
                        )

                return TranslationResult(
                    source_text=raw,
                    translated_text="",
                    detected_source_lang=detected,
                    target_lang=resolved_target,
                    elapsed_ms=int((time.perf_counter() - start) * 1000),
                    error=f"尚未安装「{language_name(detected)} → {language_name(resolved_target)}」离线语言包，请在右上角「离线包」中下载。",
                )
        except Exception as exc:
            return TranslationResult(
                source_text=raw,
                translated_text="",
                detected_source_lang=detected,
                target_lang=resolved_target,
                elapsed_ms=int((time.perf_counter() - start) * 1000),
                error=f"离线翻译失败：{exc}",
            )

    def list_package_catalog(self) -> list[PackageInfo]:
        """Return popular offline language pairs with their current local install state (works 100% offline)."""
        installed_map: dict[tuple[str, str], str] = {}
        with self._lock:
            argos_pkg, _ = self._import_argos()
            for p in argos_pkg.get_installed_packages():
                installed_map[(p.from_code, p.to_code)] = str(getattr(p, "package_version", ""))

        catalog: list[PackageInfo] = []
        seen: set[tuple[str, str]] = set()
        for f, t in POPULAR_PAIRS:
            seen.add((f, t))
            catalog.append(
                PackageInfo(
                    from_code=f,
                    to_code=t,
                    from_name=language_name(f),
                    to_name=language_name(t),
                    installed=(f, t) in installed_map,
                    package_version=installed_map.get((f, t), ""),
                )
            )
        for (f, t), ver in installed_map.items():
            if (f, t) not in seen:
                catalog.append(
                    PackageInfo(
                        from_code=f,
                        to_code=t,
                        from_name=language_name(f),
                        to_name=language_name(t),
                        installed=True,
                        package_version=ver,
                    )
                )
        return catalog

    def plan_required_packages(
        self,
        lang_a: str,
        lang_b: str,
        bidirectional: bool = True,
    ) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
        """Compute (already_installed, missing) offline packs needed for lang_a <-> lang_b.

        Uses direct pair when one side is English (or direct pack is already installed),
        otherwise uses English as pivot (A->en + en->B) which works for all Argos languages.
        """
        if lang_a == lang_b or lang_a == "auto" or lang_b == "auto":
            return [], []

        installed = set(self.get_installed_pairs())
        directions = [(lang_a, lang_b)]
        if bidirectional:
            directions.append((lang_b, lang_a))

        needed: list[tuple[str, str]] = []
        for src, dst in directions:
            if (src, dst) in installed or src == "en" or dst == "en":
                if (src, dst) not in needed:
                    needed.append((src, dst))
            else:
                for leg in ((src, "en"), ("en", dst)):
                    if leg not in needed:
                        needed.append(leg)

        have = [p for p in needed if p in installed]
        missing = [p for p in needed if p not in installed]
        return have, missing

    def fetch_remote_catalog(self) -> list[PackageInfo]:
        """Fetch full catalog of all available Argos offline packages (requires network)."""
        argos_pkg, _ = self._import_argos()
        argos_pkg.update_package_index()
        available = argos_pkg.get_available_packages()
        installed_map: dict[tuple[str, str], str] = {}
        with self._lock:
            for p in argos_pkg.get_installed_packages():
                installed_map[(p.from_code, p.to_code)] = str(getattr(p, "package_version", ""))

        catalog: list[PackageInfo] = []
        seen: set[tuple[str, str]] = set()
        for p in available:
            pair = (p.from_code, p.to_code)
            if pair in seen:
                continue
            seen.add(pair)
            catalog.append(
                PackageInfo(
                    from_code=p.from_code,
                    to_code=p.to_code,
                    from_name=language_name(p.from_code),
                    to_name=language_name(p.to_code),
                    installed=pair in installed_map,
                    package_version=installed_map.get(pair, str(getattr(p, "package_version", ""))),
                )
            )
        # Installed first, then alphabetical
        catalog.sort(key=lambda x: (not x.installed, x.from_code, x.to_code))
        return catalog

    def install_packages(
        self,
        pairs: list[tuple[str, str]],
        progress_cb: Callable[[str], None] | None = None,
    ) -> list[tuple[str, str]]:
        """Download and install multiple offline language packs in one batch."""
        if not pairs:
            return []
        argos_pkg, _ = self._import_argos()
        if progress_cb:
            progress_cb("正在更新离线语言包索引…")
        argos_pkg.update_package_index()
        available = argos_pkg.get_available_packages()
        avail_map = {(p.from_code, p.to_code): p for p in available}

        installed_now: list[tuple[str, str]] = []
        total = len(pairs)
        for idx, (from_code, to_code) in enumerate(pairs, start=1):
            match = avail_map.get((from_code, to_code))
            if match is None:
                raise RuntimeError(
                    f"离线仓库中暂未提供「{language_name(from_code)} → {language_name(to_code)}」模型包 ({from_code}->{to_code})"
                )
            if progress_cb:
                progress_cb(
                    f"[{idx}/{total}] 正在下载 {language_name(from_code)} → {language_name(to_code)} 离线模型…"
                )
            download_path = match.download()
            if progress_cb:
                progress_cb(
                    f"[{idx}/{total}] 正在安装 {language_name(from_code)} → {language_name(to_code)}…"
                )
            with self._lock:
                argos_pkg.install_from_path(download_path)
                self._ct2_cache.pop((from_code, to_code), None)
            installed_now.append((from_code, to_code))

        if progress_cb:
            progress_cb("全部安装完成")
        return installed_now

    def install_package(
        self,
        from_code: str,
        to_code: str,
        progress_cb: Callable[[str], None] | None = None,
    ) -> None:
        """Download and install an Argos offline translation package (requires network only during download)."""
        self.install_packages([(from_code, to_code)], progress_cb=progress_cb)

    def uninstall_package(self, from_code: str, to_code: str) -> None:
        with self._lock:
            argos_pkg, _ = self._import_argos()
            for p in argos_pkg.get_installed_packages():
                if p.from_code == from_code and p.to_code == to_code:
                    argos_pkg.uninstall_package(p)
                    self._ct2_cache.pop((from_code, to_code), None)
                    return


class HybridTranslator:
    """Unified translation router switching seamlessly between offline Argos NMT and local Qwen LLM."""

    def __init__(self, config: Any) -> None:
        from light_translate.core.llm_translator import LocalLLMTranslator

        self._config = config
        self.offline_engine = OfflineTranslator()
        self.llm_engine = LocalLLMTranslator(config)

    @property
    def current_engine(self) -> str:
        return str(getattr(self._config, "translation_engine", "offline") or "offline")

    def engine_display_name(self) -> str:
        if self.current_engine == "local_llm":
            model = str(getattr(self._config, "llm_model", "Qwen") or "Qwen")
            short_model = model if len(model) <= 18 else model[:16] + "…"
            return f"本地模型 · {short_model}"
        return "离线极速"

    def translate(self, text: str, source_lang: str = "auto", target_lang: str = "zh") -> TranslationResult:
        if self.current_engine == "local_llm":
            return self.llm_engine.translate(text, source_lang=source_lang, target_lang=target_lang)
        return self.offline_engine.translate(text, source_lang=source_lang, target_lang=target_lang)

    # Delegate Argos package management methods transparently
    def get_installed_pairs(self) -> list[tuple[str, str]]:
        return self.offline_engine.get_installed_pairs()

    def get_installed_language_codes(self) -> list[str]:
        return self.offline_engine.get_installed_language_codes()

    def has_zh_en_ready(self) -> bool:
        return self.offline_engine.has_zh_en_ready()

    def plan_required_packages(
        self,
        lang_a: str,
        lang_b: str,
        bidirectional: bool = True,
    ) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
        return self.offline_engine.plan_required_packages(lang_a, lang_b, bidirectional=bidirectional)

    def list_package_catalog(self) -> list[PackageInfo]:
        return self.offline_engine.list_package_catalog()

    def fetch_remote_catalog(self) -> list[PackageInfo]:
        return self.offline_engine.fetch_remote_catalog()

    def install_packages(
        self,
        pairs: list[tuple[str, str]],
        progress_cb: Callable[[str], None] | None = None,
    ) -> list[tuple[str, str]]:
        return self.offline_engine.install_packages(pairs, progress_cb=progress_cb)

    def install_package(
        self,
        from_code: str,
        to_code: str,
        progress_cb: Callable[[str], None] | None = None,
    ) -> None:
        self.offline_engine.install_package(from_code, to_code, progress_cb=progress_cb)

    def uninstall_package(self, from_code: str, to_code: str) -> None:
        self.offline_engine.uninstall_package(from_code, to_code)
