from .detector import SUPPORTED_LANGUAGES, detect_language, language_name, smart_target_language
from .ocr import OCRResult, OfflineOCREngine
from .translator import OfflineTranslator, PackageInfo, TranslationResult

__all__ = [
    "SUPPORTED_LANGUAGES",
    "detect_language",
    "language_name",
    "smart_target_language",
    "OCRResult",
    "OfflineOCREngine",
    "OfflineTranslator",
    "PackageInfo",
    "TranslationResult",
]
