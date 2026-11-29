from __future__ import annotations

import re
from langdetect import DetectorFactory, LangDetectException, detect

# Make langdetect deterministic across runs
DetectorFactory.seed = 42

SUPPORTED_LANGUAGES: dict[str, str] = {
    "auto": "自动检测",
    "zh": "中文",
    "en": "英语",
    "ja": "日语",
    "ko": "韩语",
    "fr": "法语",
    "de": "德语",
    "es": "西班牙语",
    "ru": "俄语",
    "pt": "葡萄牙语",
    "it": "意大利语",
    "ar": "阿拉伯语",
    "th": "泰语",
    "vi": "越南语",
    "id": "印尼语",
    "ms": "马来语",
    "hi": "印地语",
    "tr": "土耳其语",
    "pl": "波兰语",
    "nl": "荷兰语",
    "uk": "乌克兰语",
    "cs": "捷克语",
    "sv": "瑞典语",
    "el": "希腊语",
    "he": "希伯来语",
    "fa": "波斯语",
    "hu": "匈牙利语",
    "fi": "芬兰语",
    "da": "丹麦语",
    "ro": "罗马尼亚语",
    "bg": "保加利亚语",
    "sk": "斯洛伐克语",
}

_RE_HIRAGANA_KATAKANA = re.compile(r"[\u3040-\u30ff\u31f0-\u31ff]")
_RE_HANGUL = re.compile(r"[\uac00-\ud7af\u1100-\u11ff]")
_RE_CJK = re.compile(r"[\u4e00-\u9fff]")
_RE_CYRILLIC = re.compile(r"[\u0400-\u04ff]")
_RE_ARABIC = re.compile(r"[\u0600-\u06ff]")
_RE_LATIN = re.compile(r"[A-Za-z]")


def detect_language(text: str) -> str:
    """Offline language detection combining fast Unicode script heuristics and langdetect."""
    sample = text.strip()
    if not sample:
        return "en"

    kana_count = len(_RE_HIRAGANA_KATAKANA.findall(sample))
    hangul_count = len(_RE_HANGUL.findall(sample))
    cjk_count = len(_RE_CJK.findall(sample))
    cyrillic_count = len(_RE_CYRILLIC.findall(sample))
    arabic_count = len(_RE_ARABIC.findall(sample))
    latin_count = len(_RE_LATIN.findall(sample))

    # Distinctive non-Latin scripts first (works reliably even for 1-2 characters)
    if kana_count >= 1 and (kana_count + cjk_count) >= latin_count * 0.3:
        return "ja"
    if hangul_count >= 1 and hangul_count >= cjk_count:
        return "ko"
    if cjk_count >= 1 and cjk_count >= latin_count * 0.25:
        return "zh"
    if cyrillic_count >= 2 and cyrillic_count >= latin_count:
        return "ru"
    if arabic_count >= 2 and arabic_count >= latin_count:
        return "ar"

    # Short pure-ASCII words are overwhelmingly English in typical usage
    if len(sample) <= 12 and latin_count > 0:
        return "en"

    try:
        lang = detect(sample)
        if lang.startswith("zh"):
            return "zh"
        if lang in SUPPORTED_LANGUAGES:
            return lang
        return "en"
    except LangDetectException:
        return "zh" if cjk_count > 0 else "en"


def language_name(code: str) -> str:
    return SUPPORTED_LANGUAGES.get(code, code.upper())


def smart_target_language(detected_src: str, preferred_target: str) -> str:
    """When source == target, automatically flip zh <-> en for effortless bidirectional translation."""
    if preferred_target != detected_src:
        return preferred_target
    return "en" if detected_src == "zh" else "zh"
