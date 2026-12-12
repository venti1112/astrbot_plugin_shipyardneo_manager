"""Reply and error translations for chat commands and the web API.

Locales live in ``i18n/<locale>.json``. Missing keys fall back to ``zh-CN`` and
then to the caller-provided default, so a partially translated release still
renders something sensible.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

DEFAULT_LOCALE = "zh-CN"
SUPPORTED_LOCALES = ("zh-CN", "en-US")

_cache: dict[str, dict[str, Any]] = {}


def _load(locale: str) -> dict[str, Any]:
    if locale in _cache:
        return _cache[locale]
    path = Path(__file__).resolve().parent.parent / "i18n" / f"{locale}.json"
    data: dict[str, Any] = {}
    if path.is_file():
        try:
            parsed = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(parsed, dict):
                data = parsed
        except (OSError, ValueError):
            data = {}
    _cache[locale] = data
    return data


def normalize_locale(locale: str | None) -> str:
    """Map an arbitrary locale string onto a supported locale."""
    if not locale:
        return DEFAULT_LOCALE
    value = locale.replace("_", "-")
    if value in SUPPORTED_LOCALES:
        return value
    if value.lower().startswith("zh"):
        return "zh-CN"
    if value.lower().startswith("en"):
        return "en-US"
    return DEFAULT_LOCALE


def _lookup(locale: str, key: str) -> Any:
    node: Any = _load(locale)
    for part in key.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def t(locale: str | None, key: str, *, default: str | None = None, **params: Any) -> str:
    """Translate ``key`` for ``locale`` and format it with ``params``."""
    resolved = normalize_locale(locale)
    template = _lookup(resolved, key)
    if template is None:
        template = _lookup(DEFAULT_LOCALE, key)
    if template is None:
        return default or ""
    if not isinstance(template, str):
        return default or ""
    if not params:
        return template
    try:
        return template.format(**params)
    except (KeyError, IndexError, ValueError):
        return template


def has(locale: str | None, key: str) -> bool:
    """Whether a key exists in the given locale or the default locale."""
    resolved = normalize_locale(locale)
    return _lookup(resolved, key) is not None or _lookup(DEFAULT_LOCALE, key) is not None
