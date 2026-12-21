"""Internationalization (i18n) support for Foxy Chess Analyzer (100% Qt-free)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Optional, Set

from .paths import app_root

DEFAULT_LANGUAGE = "en"

# Ordered mapping of supported languages: code -> metadata
LANGUAGES: Dict[str, Dict[str, object]] = {
    "en": {"code": "en", "name": "English", "rtl": False},
    "pt": {"code": "pt", "name": "Português", "rtl": False},
    "es": {"code": "es", "name": "Español", "rtl": False},
    "ru": {"code": "ru", "name": "Русский", "rtl": False},
    "zh": {"code": "zh", "name": "简体中文", "rtl": False},
    "ar": {"code": "ar", "name": "العربية", "rtl": True},
}

LANGUAGE_ORDER: tuple[str, ...] = tuple(LANGUAGES.keys())

_current_language: str = DEFAULT_LANGUAGE
_catalog_cache: Dict[str, Dict[str, str]] = {}


def i18n_dir() -> Path:
    """Return the directory containing JSON translation catalogs."""
    return app_root() / "assets" / "i18n"


def _normalize_code(code: Optional[str]) -> str:
    if not code:
        return DEFAULT_LANGUAGE
    norm = str(code).strip().lower().replace("_", "-")
    if norm in LANGUAGES:
        return norm
    prefix = norm.split("-", 1)[0]
    if prefix in LANGUAGES:
        return prefix
    return DEFAULT_LANGUAGE


def list_languages() -> List[Dict[str, object]]:
    """Return supported languages in display order."""
    return [dict(LANGUAGES[code]) for code in LANGUAGE_ORDER]


def set_language(code: str) -> str:
    """Set the active application language and return the normalized code."""
    global _current_language
    _current_language = _normalize_code(code)
    return _current_language


def get_language() -> str:
    """Return the currently active language code."""
    return _current_language


def is_rtl(code: Optional[str] = None) -> bool:
    """Return True if the given (or active) language uses right-to-left layout."""
    target = _normalize_code(code) if code is not None else _current_language
    return bool(LANGUAGES.get(target, {}).get("rtl", False))


def clear_cache() -> None:
    """Clear the loaded translation catalog cache."""
    _catalog_cache.clear()


def _load_catalog(code: str) -> Dict[str, str]:
    norm = _normalize_code(code)
    cached = _catalog_cache.get(norm)
    if cached is not None:
        return cached
    path = i18n_dir() / f"{norm}.json"
    data: Dict[str, str] = {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            data = {str(k): str(v) for k, v in raw.items()}
    except (OSError, ValueError, TypeError):
        data = {}
    _catalog_cache[norm] = data
    return data


def t_for(lang: str, key: str, **kwargs) -> str:
    """Translate `key` for an explicit language code, falling back to English then `key`."""
    cat = _load_catalog(lang)
    text = cat.get(key)
    if text is None and _normalize_code(lang) != DEFAULT_LANGUAGE:
        text = _load_catalog(DEFAULT_LANGUAGE).get(key)
    if text is None:
        text = key
    if kwargs:
        try:
            return text.format(**kwargs)
        except (KeyError, ValueError, IndexError):
            return text
    return text


def t(key: str, **kwargs) -> str:
    """Translate `key` using the currently active language (fallback: English -> `key`)."""
    return t_for(_current_language, key, **kwargs)


def load_all_keys() -> Dict[str, Set[str]]:
    """Load every supported language JSON directly from disk and return its key set."""
    result: Dict[str, Set[str]] = {}
    base = i18n_dir()
    for code in LANGUAGE_ORDER:
        path = base / f"{code}.json"
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError(f"Expected JSON object in {path}")
        result[code] = set(str(k) for k in raw.keys())
    return result
