from .detector import SUPPORTED_LANGUAGES, detect_language, language_name, smart_target_language
from .llm_translator import LocalLLMTranslator, list_local_models
from .ocr import OCRResult, OfflineOCREngine
from .translator import HybridTranslator, OfflineTranslator, PackageInfo, TranslationResult

__all__ = [
    "SUPPORTED_LANGUAGES",
    "detect_language",
    "language_name",
    "smart_target_language",
    "LocalLLMTranslator",
    "list_local_models",
    "OCRResult",
    "OfflineOCREngine",
    "HybridTranslator",
    "OfflineTranslator",
    "PackageInfo",
    "TranslationResult",
]
