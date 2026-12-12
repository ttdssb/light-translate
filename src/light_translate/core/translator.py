from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
from dataclasses import dataclass
from pathlib import Path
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


def _split_sentences(text: str) -> list[str]:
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
    fallback_note: str | None = None


@dataclass
class PackageInfo:
    from_code: str
    to_code: str
    from_name: str
    to_name: str
    installed: bool
    package_version: str = ""


@dataclass
class _LocalModelRecord:
    from_code: str
    to_code: str
    package_version: str
    package_path: Path
    target_prefix: str = ""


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
    """100% Offline NMT loading CTranslate2 + SentencePiece directly (zero torch/stanza import overhead!)."""

    def __init__(self) -> None:
        # Separate lock for inference vs fast metadata reads so UI thread NEVER stalls!
        self._infer_lock = threading.RLock()
        self._meta_lock = threading.RLock()
        # Cache loaded (_LocalModelRecord, SentencePieceProcessor, ctranslate2.Translator)
        self._engine_cache: dict[tuple[str, str], tuple[_LocalModelRecord, Any, Any]] = {}
        self._installed_cache: dict[tuple[str, str], _LocalModelRecord] | None = None

    def _scan_installed_records(self, force: bool = False) -> dict[tuple[str, str], _LocalModelRecord]:
        """Instant (<1ms) lock-free-from-inference scan of local metadata.json files."""
        with self._meta_lock:
            if self._installed_cache is not None and not force:
                return dict(self._installed_cache)

            records: dict[tuple[str, str], _LocalModelRecord] = {}
            if _ARGOS_DIR.is_dir():
                for child in _ARGOS_DIR.iterdir():
                    if not child.is_dir():
                        continue
                    meta_file = child / "metadata.json"
                    model_dir = child / "model"
                    spm_file = child / "sentencepiece.model"
                    if not (meta_file.is_file() and model_dir.is_dir() and spm_file.is_file()):
                        continue
                    try:
                        meta = json.loads(meta_file.read_text(encoding="utf-8"))
                        if meta.get("type", "translate") != "translate":
                            continue
                        fc = str(meta.get("from_code", "")).strip()
                        tc = str(meta.get("to_code", "")).strip()
                        if not fc or not tc:
                            continue
                        records[(fc, tc)] = _LocalModelRecord(
                            from_code=fc,
                            to_code=tc,
                            package_version=str(meta.get("package_version", "")),
                            package_path=child,
                            target_prefix=str(meta.get("target_prefix", "") or ""),
                        )
                    except Exception:
                        continue

            self._installed_cache = records
            return dict(records)

    def _import_argos_pkg(self):
        # Lazily imported ONLY when downloading new packages from the internet (never on startup/inference!)
        import argostranslate.package as argos_pkg

        return argos_pkg

    def get_installed_pairs(self) -> list[tuple[str, str]]:
        return list(self._scan_installed_records().keys())

    def get_installed_language_codes(self) -> list[str]:
        codes: set[str] = set()
        for f, t in self.get_installed_pairs():
            codes.add(f)
            codes.add(t)
        return sorted(codes)

    def has_zh_en_ready(self) -> bool:
        pairs = set(self.get_installed_pairs())
        return ("en", "zh") in pairs and ("zh", "en") in pairs

    def can_translate_offline(self, src: str, dst: str) -> bool:
        if src == dst:
            return True
        pairs = set(self.get_installed_pairs())
        if (src, dst) in pairs:
            return True
        if src != "en" and dst != "en":
            return (src, "en") in pairs and ("en", dst) in pairs
        return False

    def _get_pair_engine(self, from_code: str, to_code: str) -> tuple[_LocalModelRecord, Any, Any] | None:
        key = (from_code, to_code)
        if key in self._engine_cache:
            return self._engine_cache[key]

        rec = self._scan_installed_records().get(key)
        if rec is None:
            return None

        import ctranslate2
        import sentencepiece as spm

        sp = spm.SentencePieceProcessor()
        sp.load(str(rec.package_path / "sentencepiece.model"))

        # Cap CPU threads so background translation NEVER starves the Windows Qt GUI thread!
        intra_threads = max(2, min(4, (os.cpu_count() or 4) // 2))
        ct2_translator = ctranslate2.Translator(
            str(rec.package_path / "model"),
            device="cpu",
            inter_threads=1,
            intra_threads=intra_threads,
            compute_type="auto",
        )
        self._engine_cache[key] = (rec, sp, ct2_translator)
        return rec, sp, ct2_translator

    def _translate_direct(self, rec: _LocalModelRecord, sp: Any, ct2_translator: Any, text: str) -> str:
        lines = text.splitlines()
        out_lines: list[str] = []
        for line in lines:
            stripped = line.strip()
            if not stripped:
                out_lines.append("")
                continue

            sentences = _split_sentences(stripped)
            tokenized = [sp.encode(sent, out_type=str) for sent in sentences]
            target_prefix = [[rec.target_prefix]] * len(tokenized) if rec.target_prefix else None

            results = ct2_translator.translate_batch(
                tokenized,
                target_prefix=target_prefix,
                replace_unknowns=True,
                max_batch_size=32,
                batch_type="tokens",
                beam_size=4,
                num_hypotheses=1,
                length_penalty=0.2,
            )

            merged_tokens: list[str] = []
            for r in results:
                if r.hypotheses:
                    merged_tokens.extend(r.hypotheses[0])

            decoded = sp.decode(merged_tokens).replace("\u2581", " ")
            if rec.target_prefix and decoded.startswith(rec.target_prefix):
                decoded = decoded[len(rec.target_prefix) :]
            out_lines.append(decoded.strip())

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
            with self._infer_lock:
                direct = self._get_pair_engine(detected, resolved_target)
                if direct is not None:
                    rec, sp, ct2 = direct
                    out = self._translate_direct(rec, sp, ct2, raw)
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
                        mid = self._translate_direct(leg1[0], leg1[1], leg1[2], raw)
                        out = self._translate_direct(leg2[0], leg2[1], leg2[2], mid)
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
        """Return popular offline language pairs with local install state (instant, 100% offline)."""
        records = self._scan_installed_records()
        catalog: list[PackageInfo] = []
        seen: set[tuple[str, str]] = set()
        for f, t in POPULAR_PAIRS:
            seen.add((f, t))
            rec = records.get((f, t))
            catalog.append(
                PackageInfo(
                    from_code=f,
                    to_code=t,
                    from_name=language_name(f),
                    to_name=language_name(t),
                    installed=rec is not None,
                    package_version=rec.package_version if rec else "",
                )
            )
        for (f, t), rec in records.items():
            if (f, t) not in seen:
                catalog.append(
                    PackageInfo(
                        from_code=f,
                        to_code=t,
                        from_name=language_name(f),
                        to_name=language_name(t),
                        installed=True,
                        package_version=rec.package_version,
                    )
                )
        return catalog

    def plan_required_packages(
        self,
        lang_a: str,
        lang_b: str,
        bidirectional: bool = True,
    ) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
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
        argos_pkg = self._import_argos_pkg()
        argos_pkg.update_package_index()
        available = argos_pkg.get_available_packages()
        records = self._scan_installed_records(force=True)

        catalog: list[PackageInfo] = []
        seen: set[tuple[str, str]] = set()
        for p in available:
            pair = (p.from_code, p.to_code)
            if pair in seen:
                continue
            seen.add(pair)
            rec = records.get(pair)
            catalog.append(
                PackageInfo(
                    from_code=p.from_code,
                    to_code=p.to_code,
                    from_name=language_name(p.from_code),
                    to_name=language_name(p.to_code),
                    installed=rec is not None,
                    package_version=rec.package_version if rec else str(getattr(p, "package_version", "")),
                )
            )
        catalog.sort(key=lambda x: (not x.installed, x.from_code, x.to_code))
        return catalog

    def install_packages(
        self,
        pairs: list[tuple[str, str]],
        progress_cb: Callable[[str], None] | None = None,
    ) -> list[tuple[str, str]]:
        if not pairs:
            return []
        argos_pkg = self._import_argos_pkg()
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
            with self._infer_lock:
                argos_pkg.install_from_path(download_path)
                self._engine_cache.pop((from_code, to_code), None)
            self._scan_installed_records(force=True)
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
        self.install_packages([(from_code, to_code)], progress_cb=progress_cb)

    def uninstall_package(self, from_code: str, to_code: str) -> None:
        rec = self._scan_installed_records().get((from_code, to_code))
        if rec is None:
            return
        with self._infer_lock:
            self._engine_cache.pop((from_code, to_code), None)
            shutil.rmtree(rec.package_path, ignore_errors=True)
        self._scan_installed_records(force=True)


class HybridTranslator:
    """Unified translation router switching seamlessly between offline CTranslate2 and local Qwen LLM.

    Automatically falls back to offline CTranslate2 if the local Qwen server is not running!
    """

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

    def translate(
        self,
        text: str,
        source_lang: str = "auto",
        target_lang: str = "zh",
        auto_fallback: bool = True,
    ) -> TranslationResult:
        if self.current_engine == "local_llm":
            res = self.llm_engine.translate(text, source_lang=source_lang, target_lang=target_lang)
            if (
                auto_fallback
                and res.error
                and "无法连接本地模型服务" in res.error
                and self.offline_engine.can_translate_offline(res.detected_source_lang, res.target_lang)
            ):
                fallback = self.offline_engine.translate(
                    text,
                    source_lang=res.detected_source_lang,
                    target_lang=res.target_lang,
                )
                if not fallback.error:
                    fallback.fallback_note = "本地 Qwen 未启动，已自动切用离线极速"
                    return fallback
            return res
        return self.offline_engine.translate(text, source_lang=source_lang, target_lang=target_lang)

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
