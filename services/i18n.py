# Interface language (English / German)
"""
Every text the user sees goes through t(): t("See offers") returns the German text from
locales/de/*.json when German is chosen, otherwise the English text itself. Texts with values
use placeholders: t("Offer {n} chosen.", n=2).

Rules:
- The English text is the key. A missing German entry falls back to English (and is logged once).
- Only what is shown is translated. Saved answers, option values and ids stay English, because
  the offers and price rules compare them. For choices, pass format_func=t to the widget.
- Text written by the AI at runtime (generated questions) is translated with translate_texts(),
  which asks Gemini once and caches the result in data/translations/de.json.
"""

import glob
import json
import os
import re
import threading
from typing import Dict, Iterable, List, Optional

try:
    import streamlit as st
except ImportError:  # pragma: no cover
    st = None

LANGUAGES = {"en": "EN", "de": "DE"}
DEFAULT = "en"
_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_LOCALES = os.path.join(_BASE, "locales")
_CACHE = os.path.join(_BASE, "data", "translations", "de.json")

_DE: Optional[Dict[str, str]] = None
_MISSING: set = set()
_LOCK = threading.Lock()


def _german() -> Dict[str, str]:
    """All German texts, merged from locales/de/*.json (loaded once)."""
    global _DE
    if _DE is None:
        merged: Dict[str, str] = {}
        for path in sorted(glob.glob(os.path.join(_LOCALES, "de", "*.json"))):
            with open(path, encoding="utf-8") as f:
                merged.update({k: v for k, v in json.load(f).items() if v})
        _DE = merged
    return _DE


def current() -> str:
    """The chosen language. Before the user picks one, the browser's language decides."""
    if st is None:
        return DEFAULT
    try:
        chosen = st.session_state.get("lang")
        if chosen in LANGUAGES:
            return chosen
        locale = (getattr(st.context, "locale", None) or "").lower()
        lang = "de" if locale.startswith("de") else DEFAULT
        st.session_state["lang"] = lang
        return lang
    except Exception:
        return DEFAULT


def is_german() -> bool:
    return current() == "de"


def t(text: str, **values) -> str:
    """The text in the chosen language, with {placeholders} filled in."""
    if text and current() == "de":
        german = _german().get(text)
        if german:
            text = german
        elif text not in _MISSING:
            _MISSING.add(text)
            print(f"[I18N] No German text for: {text[:80]!r}")
    return text.format(**values) if values else text


def num(value, spec: str = "g") -> str:
    """A number in the user's format: 2,070.5 in English, 2.070,5 in German."""
    text = format(value, spec)
    if is_german():
        text = text.translate(str.maketrans({",": ".", ".": ","}))
    return text


def language_name() -> str:
    """For AI prompts: the language the user reads."""
    return "German" if is_german() else "English"


# ---------------------------------------------------------------------------
# Texts the AI wrote at runtime
# ---------------------------------------------------------------------------

_CACHED: Optional[Dict[str, str]] = None
_FAILED: set = set()


def _cache() -> Dict[str, str]:
    global _CACHED
    if _CACHED is None:
        try:
            with open(_CACHE, encoding="utf-8") as f:
                _CACHED = json.load(f)
        except Exception:
            _CACHED = {}
    return _CACHED


def translate_texts(texts: Iterable[str]) -> Dict[str, str]:
    """
    German versions of texts that aren't in the locale files (e.g. AI-generated questions).
    Returns {english: german}; texts that couldn't be translated are left out, so callers fall back.
    One Gemini call for everything new; results are cached on disk.
    """
    wanted = [x for x in dict.fromkeys(texts) if x and isinstance(x, str)]
    if not is_german() or not wanted:
        return {}
    known = {**_cache(), **_german()}
    todo = [x for x in wanted if x not in known and x not in _FAILED]
    if todo:
        found = _ask_gemini(todo)
        _FAILED.update(x for x in todo if x not in found)
        if found:
            with _LOCK:
                cache = _cache()
                cache.update(found)
                os.makedirs(os.path.dirname(_CACHE), exist_ok=True)
                tmp = _CACHE + ".part"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(cache, f, ensure_ascii=False, indent=1, sort_keys=True)
                os.replace(tmp, _CACHE)
            known.update(found)
    return {x: known[x] for x in wanted if x in known}


def _ask_gemini(texts: List[str]) -> Dict[str, str]:
    try:
        from services.gemini_service import DEFAULT_MODEL, _generate_via_rest, get_gemini_api_key
        key = get_gemini_api_key()
        if not key:
            return {}
        prompt = ("Translate each English text of a home-renovation app into German for homeowners in "
                  "Germany. Use the formal 'Sie'. Keep it short and natural, keep numbers, units and "
                  "currency as they are. Return ONLY a JSON object mapping each English text exactly to "
                  "its German translation.\n\n" + json.dumps(texts, ensure_ascii=False))
        raw = _generate_via_rest(key, [{"role": "user", "parts": [{"text": prompt}]}],
                                 "You are a professional English-to-German translator. Output valid JSON only.",
                                 model=DEFAULT_MODEL, max_output_tokens=4096, timeout=20)
        match = re.search(r"\{.*\}", raw or "", re.DOTALL)
        data = json.loads(match.group(0)) if match else {}
        return {k: v.strip() for k, v in data.items() if k in texts and isinstance(v, str) and v.strip()}
    except Exception as err:
        print(f"[I18N] Translation failed: {err}")
        return {}
