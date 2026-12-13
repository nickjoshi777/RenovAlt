# Starter Suggestion Service
"""
Generates the first chat suggestions from what the user wrote when creating the project
("What do you want to renovate?" + "What would you like to change?").

Suggestions are generated once with Gemini in the user's language and cached in the project
folder: starter_suggestions.json for English (the original file name, so older caches still load)
and starter_suggestions.de.json for German. The cache records a fingerprint of the name and
description, so editing either one produces fresh suggestions.
"""

import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from typing import List, Optional

from services.chat_service import get_project_directory
from services.gemini_service import DEFAULT_MODEL, FALLBACK_MODELS, get_gemini_api_key
from services.i18n import DEFAULT as DEFAULT_LANGUAGE, current as current_language

CACHE_FILE = "starter_suggestions.json"  # English; other languages add a suffix, e.g. .de.json
LANGUAGE_NAMES = {"en": "English", "de": "German"}
NUM_SUGGESTIONS = 3
MAX_CHARS = 70  # suggestions render as chips, so keep them short
TOTAL_TIMEOUT_S = 20  # project creation shows a spinner while this runs

_PROMPT = """You help homeowners in Germany plan a renovation with an AI assistant.
A homeowner just created a project:
- What they want to renovate: {name}
- What they would like to change: {desc}

Write exactly {n} short questions this homeowner would most likely want to ask the assistant first.
Rules:
- Each question must be specific to the rooms, materials and changes they described, not generic.
- Cover different angles, e.g. one practical/technical question, one about rules, permits or funding,
  and one about planning, order of work or doing it themselves.
- Write the questions in {language}, whatever language their description is in.
- Each question at most {max_chars} characters, phrased as the homeowner speaking ("Can I...", "Which...").
- Do not include prices, numbers you made up, or answers.
Return only a JSON array of {n} strings."""


def _fingerprint(project_name: str, project_desc: str) -> str:
    raw = f"{project_name.strip()}\n{project_desc.strip()}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def _cache_file(lang: str) -> str:
    if lang == DEFAULT_LANGUAGE:
        return CACHE_FILE
    stem, ext = os.path.splitext(CACHE_FILE)
    return f"{stem}.{lang}{ext}"


def _cache_path(user_email: str, project_number: int, project_name: str, lang: Optional[str] = None) -> str:
    """Cache file for the given language (default: the language the user has chosen now)."""
    lang = lang or current_language()
    return os.path.join(get_project_directory(user_email, project_number, project_name), _cache_file(lang))


def load_starter_suggestions(
    user_email: str, project_number: int, project_name: str, project_desc: str,
    lang: Optional[str] = None,
) -> Optional[List[str]]:
    """Cached suggestions for this name + description in the language, or None if there are none yet."""
    path = _cache_path(user_email, project_number, project_name, lang)
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if data.get("fingerprint") != _fingerprint(project_name, project_desc):
        return None
    items = data.get("suggestions")
    return items if isinstance(items, list) and items else None


def _clean(raw: str) -> List[str]:
    """Parses the model's JSON array and keeps short, distinct questions."""
    text = raw.strip()
    if text.startswith("```"):
        text = text.strip("`").split("\n", 1)[-1]
    start, end = text.find("["), text.rfind("]")
    if start < 0 or end <= start:
        return []
    try:
        items = json.loads(text[start:end + 1])
    except ValueError:
        return []
    out: List[str] = []
    for item in items:
        if not isinstance(item, str):
            continue
        q = " ".join(item.split()).strip().strip('"')
        if q and len(q) <= MAX_CHARS + 20 and q.lower() not in {o.lower() for o in out}:
            out.append(q)
    return out[:NUM_SUGGESTIONS]


def _ask_gemini(prompt: str, api_key: str) -> Optional[str]:
    payload = json.dumps({
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        # Thinking models spend part of maxOutputTokens before answering, so leave room.
        "generationConfig": {"temperature": 0.5, "maxOutputTokens": 2048,
                             "responseMimeType": "application/json"},
    }).encode("utf-8")
    deadline = time.monotonic() + TOTAL_TIMEOUT_S
    for model in [DEFAULT_MODEL, *FALLBACK_MODELS]:
        remaining = deadline - time.monotonic()
        if remaining < 3:
            break
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
        req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=min(15, remaining)) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            print(f"[SUGGESTIONS] {model} failed: HTTP {e.code}")
            if e.code in (400, 401, 403):
                return None  # bad key or request: other models would fail the same way
            continue
        except Exception as e:
            print(f"[SUGGESTIONS] {model} failed: {type(e).__name__}: {e}")
            continue
        candidate = (data.get("candidates") or [{}])[0]
        parts = candidate.get("content", {}).get("parts", [])
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        if candidate.get("finishReason") not in (None, "STOP"):
            print(f"[SUGGESTIONS] {model} stopped early: {candidate.get('finishReason')}")
        if text:
            return text
    return None


def generate_starter_suggestions(
    user_email: str, project_number: int, project_name: str, project_desc: str,
    lang: Optional[str] = None,
) -> Optional[List[str]]:
    """
    Asks Gemini for suggestions tailored to the project in the language (default: the one chosen
    now), caches and returns them.
    Returns None (and caches nothing) if there is no description or Gemini fails.
    """
    lang = lang or current_language()
    if not (project_name.strip() or project_desc.strip()):
        return None
    key = get_gemini_api_key()
    if not key:
        return None
    prompt = _PROMPT.format(name=project_name.strip() or "-", desc=project_desc.strip() or "-",
                            n=NUM_SUGGESTIONS, max_chars=MAX_CHARS,
                            language=LANGUAGE_NAMES.get(lang, "English"))
    raw = _ask_gemini(prompt, key)
    suggestions = _clean(raw) if raw else []
    if len(suggestions) < 2:
        print("[SUGGESTIONS] No usable suggestions returned.")
        return None

    path = _cache_path(user_email, project_number, project_name, lang)
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"fingerprint": _fingerprint(project_name, project_desc),
                       "suggestions": suggestions}, f, indent=2, ensure_ascii=False)
    except OSError as e:
        print(f"[SUGGESTIONS] Could not cache suggestions: {e}")
    return suggestions
