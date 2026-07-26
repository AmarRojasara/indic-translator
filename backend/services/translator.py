"""
Translation service using Sarvam AI SDK.
Handles translation with caching, parallel execution, and retry logic.
"""
from __future__ import annotations
import time
import hashlib
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Optional
from sarvamai import SarvamAI
from ..config import SARVAM_API_KEY

client = SarvamAI(api_subscription_key=SARVAM_API_KEY) if SARVAM_API_KEY else None

_translation_cache: dict[str, dict] = {}
MAX_WORKERS = 10
RETRY_COUNT = 3


def detect_language(text: str) -> str:
    for char in text:
        cp = ord(char)
        if 0x0900 <= cp <= 0x097F: return "hi-IN"
        if 0x0980 <= cp <= 0x09FF: return "bn-IN"
        if 0x0A00 <= cp <= 0x0A7F: return "pa-IN"
        if 0x0A80 <= cp <= 0x0AFF: return "gu-IN"
        if 0x0B00 <= cp <= 0x0B7F: return "od-IN"
        if 0x0B80 <= cp <= 0x0BFF: return "ta-IN"
        if 0x0C00 <= cp <= 0x0C7F: return "te-IN"
        if 0x0C80 <= cp <= 0x0CFF: return "kn-IN"
        if 0x0D00 <= cp <= 0x0D7F: return "ml-IN"
        if 0x0D80 <= cp <= 0x0DFF: return "ta-IN"
        if 0x0600 <= cp <= 0x06FF: return "ur-IN"
    return "hi-IN"


def _cache_key(text: str, source_lang: str, target_lang: str) -> str:
    return hashlib.md5(f"{text}:{source_lang}:{target_lang}".encode()).hexdigest()


def translate_text(text: str, source_lang: str = "auto", target_lang: str = "en-IN") -> str:
    if not text or not client:
        return text

    if source_lang == "auto":
        source_lang = detect_language(text)

    key = _cache_key(text, source_lang, target_lang)
    if key in _translation_cache:
        return _translation_cache[key]["translated"]

    for attempt in range(RETRY_COUNT):
        try:
            response = client.text.translate(
                input=text,
                source_language_code=source_lang,
                target_language_code=target_lang,
                mode="formal",
                model="sarvam-translate:v1",
                numerals_format="international",
            )
            if isinstance(response, dict):
                translated = response.get("translated_text") or response.get("translated_content", text)
            else:
                translated = getattr(response, "translated_text", None) or getattr(response, "translated_content", text)
            _translation_cache[key] = {"original": text, "translated": translated, "timestamp": time.time()}
            return translated
        except Exception as e:
            if attempt < RETRY_COUNT - 1:
                time.sleep(0.5 * (2 ** attempt))
            continue

    return text


def translate_batch(
    texts: dict[str, str],
    source_lang: str = "auto",
    target_lang: str = "en-IN",
) -> dict[str, str]:
    """Translate multiple texts in parallel with deduplication."""
    unique_texts = {}
    for key, text in texts.items():
        ck = _cache_key(text, source_lang, target_lang)
        if ck in _translation_cache:
            continue
        if text not in unique_texts.values():
            unique_texts[key] = text

    results = {}

    cached_keys = {}
    for key, text in texts.items():
        ck = _cache_key(text, source_lang, target_lang)
        if ck in _translation_cache:
            results[key] = _translation_cache[ck]["translated"]
            cached_keys[key] = True

    to_translate = {k: v for k, v in unique_texts.items() if k not in cached_keys}

    if to_translate:
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            futures = {
                executor.submit(translate_text, text, source_lang, target_lang): key
                for key, text in to_translate.items()
            }
            for future in as_completed(futures):
                key = futures[future]
                try:
                    results[key] = future.result()
                except Exception:
                    results[key] = texts[key]

    for key, text in texts.items():
        if key not in results:
            results[key] = text

    return results
