from __future__ import annotations

import re
import time

import httpx

from light_translate.config import AppConfig
from light_translate.core.detector import detect_language, language_name, smart_target_language
from light_translate.core.translator import TranslationResult

_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>\s*", re.DOTALL | re.IGNORECASE)


def _clean_llm_output(text: str) -> str:
    cleaned = _THINK_BLOCK_RE.sub("", text).strip()
    # Strip accidental wrapping quotes/backticks if the model wrapped the whole reply
    if len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in ('"', "'", "“", "「"):
        cleaned = cleaned[1:-1].strip()
    return cleaned


def list_local_models(base_url: str, timeout: float = 3.0) -> list[str]:
    """Discover locally installed models from Ollama (/api/tags) or OpenAI-compatible (/v1/models) server."""
    base = base_url.strip().rstrip("/")
    if not base:
        return []

    models: list[str] = []
    with httpx.Client(timeout=timeout, trust_env=False) as client:
        # 1. Try Ollama native /api/tags
        ollama_root = base[:-3] if base.endswith("/v1") else base
        try:
            resp = client.get(f"{ollama_root}/api/tags")
            if resp.status_code == 200:
                data = resp.json()
                for item in data.get("models", []):
                    name = item.get("name") or item.get("model")
                    if name and name not in models:
                        models.append(str(name))
        except Exception:
            pass

        # 2. Fallback to OpenAI-compatible /v1/models (LM Studio, vLLM, llama.cpp, etc.)
        if not models:
            v1_url = f"{base}/models" if base.endswith("/v1") else f"{base}/v1/models"
            try:
                resp = client.get(v1_url)
                if resp.status_code == 200:
                    data = resp.json()
                    for item in data.get("data", []):
                        mid = item.get("id")
                        if mid and mid not in models:
                            models.append(str(mid))
            except Exception:
                pass

    # Prioritize Qwen models at the top of the list
    models.sort(key=lambda m: (0 if "qwen" in m.lower() else 1, m.lower()))
    return models


class LocalLLMTranslator:
    """Local LLM translator supporting Ollama and OpenAI-compatible endpoints (e.g., Qwen2.5 / Qwen3)."""

    def __init__(self, config: AppConfig) -> None:
        self._config = config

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
                engine="local_llm",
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
                engine="local_llm",
            )

        base_url = (self._config.llm_base_url or "http://127.0.0.1:11434").strip().rstrip("/")
        model = (self._config.llm_model or "qwen2.5:7b").strip()
        timeout = max(5, int(self._config.llm_timeout_sec or 45))

        src_name = language_name(detected)
        dst_name = language_name(resolved_target)

        sys_prompt = (
            f"You are a professional translator. Translate the user's text from {src_name} into natural, "
            f"accurate {dst_name}. Preserve line breaks, formatting, and technical terms. "
            f"Output ONLY the translated text with no explanations, notes, or extra punctuation."
        )
        user_content = raw
        if self._config.llm_disable_thinking and "qwen3" in model.lower():
            user_content = f"/no_think\n{raw}"

        messages = [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": user_content},
        ]

        try:
            # trust_env=False ensures local 127.0.0.1 requests bypass system HTTP proxies!
            with httpx.Client(timeout=timeout, trust_env=False) as client:
                if base_url.endswith("/v1"):
                    translated = self._call_openai_compat(client, f"{base_url}/chat/completions", model, messages)
                else:
                    # Try Ollama /api/chat first; if 404, try OpenAI-compatible /v1/chat/completions
                    try:
                        translated = self._call_ollama(client, f"{base_url}/api/chat", model, messages)
                    except httpx.HTTPStatusError as exc:
                        if exc.response.status_code == 404:
                            translated = self._call_openai_compat(
                                client, f"{base_url}/v1/chat/completions", model, messages
                            )
                        else:
                            raise

            return TranslationResult(
                source_text=raw,
                translated_text=_clean_llm_output(translated),
                detected_source_lang=detected,
                target_lang=resolved_target,
                elapsed_ms=int((time.perf_counter() - start) * 1000),
                offline=True,
                engine="local_llm",
            )
        except httpx.ConnectError:
            return TranslationResult(
                source_text=raw,
                translated_text="",
                detected_source_lang=detected,
                target_lang=resolved_target,
                elapsed_ms=int((time.perf_counter() - start) * 1000),
                offline=True,
                engine="local_llm",
                error=(
                    f"无法连接本地模型服务（{base_url}）。\n"
                    f"请确认 Ollama 或 LM Studio 已启动，或在右上角切回「离线极速」模式。"
                ),
            )
        except httpx.HTTPStatusError as exc:
            detail = exc.response.text.strip()[:200]
            return TranslationResult(
                source_text=raw,
                translated_text="",
                detected_source_lang=detected,
                target_lang=resolved_target,
                elapsed_ms=int((time.perf_counter() - start) * 1000),
                offline=True,
                engine="local_llm",
                error=f"本地模型「{model}」返回错误 (HTTP {exc.response.status_code})：\n{detail}\n请在「设置」中检查模型名称是否正确。",
            )
        except Exception as exc:
            return TranslationResult(
                source_text=raw,
                translated_text="",
                detected_source_lang=detected,
                target_lang=resolved_target,
                elapsed_ms=int((time.perf_counter() - start) * 1000),
                offline=True,
                engine="local_llm",
                error=f"本地大模型翻译失败：{exc}",
            )

    def _call_ollama(self, client: httpx.Client, url: str, model: str, messages: list[dict[str, str]]) -> str:
        payload: dict = {
            "model": model,
            "messages": messages,
            "stream": False,
            "options": {"temperature": 0.1},
        }
        if self._config.llm_disable_thinking:
            payload["think"] = False
        resp = client.post(url, json=payload)
        resp.raise_for_status()
        data = resp.json()
        return str(data.get("message", {}).get("content", ""))

    def _call_openai_compat(self, client: httpx.Client, url: str, model: str, messages: list[dict[str, str]]) -> str:
        payload = {
            "model": model,
            "messages": messages,
            "temperature": 0.1,
            "stream": False,
        }
        resp = client.post(url, json=payload)
        resp.raise_for_status()
        data = resp.json()
        choices = data.get("choices", [])
        if not choices:
            return ""
        return str(choices[0].get("message", {}).get("content", ""))
