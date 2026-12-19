"""Runtime translation helpers shared by the GUI, CLI, and reports."""

from __future__ import annotations

import gettext as _gettext
import locale
import os
from pathlib import Path

SUPPORTED_LANGUAGES = ("en", "zh_CN")
DEFAULT_LANGUAGE = "en"
_LOCALE_ROOT = Path(__file__).with_name("locales")
_translation: _gettext.NullTranslations = _gettext.NullTranslations()
_language = DEFAULT_LANGUAGE


def _normalize_language(language: str | None) -> str | None:
    if not language:
        return None
    normalized = language.replace("-", "_").split(".", 1)[0].split("@", 1)[0]
    if normalized.lower() in {"zh", "zh_cn", "zh_sg"}:
        return "zh_CN"
    if normalized.lower() in {"en", "en_us", "en_gb"}:
        return "en"
    return normalized if normalized in SUPPORTED_LANGUAGES else None


def _detect_language() -> str:
    configured = _normalize_language(os.environ.get("CHKRESTORER_LANG"))
    if configured:
        return configured
    system_language, _encoding = locale.getlocale()
    return _normalize_language(system_language) or DEFAULT_LANGUAGE


def set_language(language: str | None = None) -> str:
    """Set the active language and return its normalized code."""
    global _language, _translation
    selected = _normalize_language(language) if language else _detect_language()
    _language = selected or DEFAULT_LANGUAGE
    if _language == DEFAULT_LANGUAGE:
        _translation = _gettext.NullTranslations()
    else:
        _translation = _gettext.translation(
            "chkrestorer",
            localedir=str(_LOCALE_ROOT),
            languages=[_language],
            fallback=True,
        )
    return _language


def get_language() -> str:
    return _language


def gettext(message: str) -> str:
    return _translation.gettext(message)


def ngettext(singular: str, plural: str, count: int) -> str:
    return _translation.ngettext(singular, plural, count)


set_language(DEFAULT_LANGUAGE)

__all__ = [
    "DEFAULT_LANGUAGE",
    "SUPPORTED_LANGUAGES",
    "get_language",
    "gettext",
    "ngettext",
    "set_language",
]
