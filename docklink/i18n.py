"""Offline UI translations. Catalog keys are source text, never user data or game IDs."""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path

LANGUAGES = {"zh_CN": "简体中文", "en": "English", "ja": "日本語", "zh_TW": "繁體中文"}
PREFERENCE = "language.txt"
_active = "zh_CN"


def system_language(locales: list[str]) -> str:
    """Match Windows UI preferences, including BCP 47 script and region variants."""
    for tag in locales:
        language, *parts = tag.lower().replace("_", "-").split("-")
        if language in ("en", "ja"):
            return language
        if language in ("zh", "yue"):
            if "hans" in parts:
                return "zh_CN"
            if language == "yue" or set(parts).intersection({"hant", "tw", "hk", "mo", "cht"}):
                return "zh_TW"
            return "zh_CN"
    return "en"


def preference(root: Path, locales: list[str]) -> str:
    try:
        saved = (root / PREFERENCE).read_text("utf-8").strip()
    except (OSError, UnicodeError):
        saved = ""
    return saved if saved in LANGUAGES else system_language(locales)


def language() -> str:
    return _active


@cache
def catalog(code: str) -> dict[str, str]:
    if code not in LANGUAGES:
        raise ValueError("Unsupported language")
    if code == "zh_CN":
        return {}
    path = Path(__file__).with_name("locales") / f"{code}.json"
    return json.loads(path.read_text("utf-8"))


def set_language(code: str) -> None:
    global _active
    catalog(code)
    _active = code


class Message(str):
    """Keep the original arguments so visible status text can switch languages in place."""

    def __new__(cls, source: str, *values):
        code = language()
        pattern = catalog(code).get(source, source)
        text = pattern.format(*(translated(v) for v in values)) if values else pattern
        obj = super().__new__(cls, text)
        obj.source = source
        obj.values = tuple(error_text(v) if isinstance(v, BaseException) else v for v in values)
        obj.code = code
        return obj


def error_text(error) -> str:
    """Preserve localizable errors but never retain exception tracebacks in widgets."""
    if isinstance(error, BaseException) and len(error.args) == 1:
        if isinstance(error.args[0], Message):
            return translated(error.args[0])
    return translated(error) if isinstance(error, str) else str(error)


def tr(source: str, *values) -> Message:
    return Message(source, *values)


def translated(value):
    """Do not translate raw strings, including device names and user-created titles."""
    if isinstance(value, Message) and value.code != language():
        return tr(value.source, *value.values)
    return value
