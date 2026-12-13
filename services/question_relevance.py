# Which questions belong to a project
"""
What the user wants to renovate (the scope) decides which questions are asked: new windows
bring the window questions, a new floor the floor questions, and so on. The scope is set when
the project is started and is not asked again on My building.
"""

import re
from typing import Any, Dict, List, Set

# "What do you want to renovate?" option -> topic. These are also the kinds of work we can price.
SCOPE_TOPICS: Dict[str, str] = {
    "Floor": "floor",
    "Walls & paint": "walls",
    "Windows": "windows",
    "Lighting": "lighting",
    "Heating": "heating",
    "Storage": "storage",
}

# English and German. Exclusions avoid "warm white walls" (not heating), "light oak" (not lighting),
# "underfloor heating" (not a floor) and similar.
_COLOURS = r"white|oak|wood|gr[ae]y|blue|green|beige|pink|yellow|brown|colou?r|tone|shade"
_TOPIC_PATTERNS: Dict[str, str] = {
    "floor": r"(?<!under)floor(?![ -]?heating)|\btil(e|es|ed|ing)\b|parquet|laminat|vinyl|carpet|linoleum"
             r"|boden(?!heizung|tief)|fliese|parkett|teppich|dielen",
    "walls": r"\bwalls?\b|paint|ceiling(?! ?(light|lamp|spot))|plaster|\bwand(?!schr)|wände|streich|\bdecke\b|tapete|putz",
    "windows": r"window|glazing|draft|draught|fenster|verglas|zugluft",
    "lighting": rf"\blight(s|ing|er)?\b(?! ?({_COLOURS}))|spotlight|lamp|licht|leuchte",
    "heating": rf"heat|radiator|\bwarm(er|th)?\b(?! ?({_COLOURS}|light))|\bcold\b|heiz|\bkalt|wärme",
    "storage": r"storage|wardrobe|cupboard|closet|shel(f|ves)|schrank|regal|stauraum",
}

# Standard questions that only make sense for some kinds of work. Not listed = always asked.
_NEEDS: Dict[str, Set[str]] = {
    "now_floor_area": {"floor", "walls", "lighting", "heating"},
    "now_ceiling_height": {"walls"},
    "now_floor_covering": {"floor"},
    "now_window_glazing": {"windows"},
    "now_window_count": {"windows"},
    "now_heating_system": {"heating"},
    "now_mould_size": {"windows", "walls", "floor"},     # same topics as the "Damp or mould" problem
    "dream_design_style": {"floor", "walls", "lighting", "storage"},
    "dream_color_palette": {"floor", "walls", "storage"},
    "dream_flooring_choice": {"floor"},
    "dream_lighting_concept": {"lighting"},
}

# Offers need a room photo, so this question can't be removed.
REQUIRED_IDS = {"now_photos_upload"}

# Options of "Any problems with the room?" by topic.
_PROBLEM_TOPICS: Dict[str, Set[str]] = {
    "Drafty or cold": {"windows", "heating"},
    "Too hot in summer": {"windows"},
    "Noisy": {"windows", "floor"},
    "Damp or mould": {"windows", "walls", "floor"},
    "Cracks in walls": {"walls"},
    "Uneven or creaky floor": {"floor"},
    "Too few sockets": {"lighting"},
}


def _fallback(topic: str, qid: str, question: str, qtype: str, options: List[str]) -> Dict[str, Any]:
    return {"id": qid, "section": "About your change", "question": question, "type": qtype, "options": options,
            "topics": [topic], "required": False, "is_ai_generated": True, "default": None}


# Asked for a topic when the AI wrote no question about it.
_FALLBACK_QUESTIONS: Dict[str, List[Dict[str, Any]]] = {
    "now_twin": [
        _fallback("floor", "now_subfloor_type", "What is under the current floor?", "select",
                  ["Concrete screed", "Wooden boards", "Old tiles", "Not sure"]),
        _fallback("walls", "now_wall_finish", "What are the walls like now?", "select",
                  ["Painted plaster", "Wallpaper", "Tiles", "Wood panels", "Not sure"]),
        _fallback("windows", "now_window_age", "How old are the windows?", "select",
                  ["Under 10 years", "10 – 25 years", "Over 25 years", "Not sure"]),
        _fallback("lighting", "now_lighting_today", "What lighting is there now?", "select",
                  ["One ceiling light", "Several lamps", "Spotlights", "Very little light"]),
        _fallback("heating", "now_room_warmth", "Does the room warm up well?", "select",
                  ["Yes", "Slowly", "Never really warm"]),
        _fallback("storage", "now_storage_today", "What storage is there now?", "select",
                  ["Freestanding wardrobe", "Built-in wardrobe", "Only shelves", "Nothing"]),
    ],
    "dream_twin": [
        _fallback("floor", "dream_floor_extras", "Anything extra with the new floor?", "multiselect",
                  ["Quieter footsteps", "Underfloor heating", "New skirting boards", "Nothing extra"]),
        _fallback("walls", "dream_wall_finish", "How should the walls be finished?", "select",
                  ["Fresh paint", "New plaster and paint", "Wallpaper", "Wood panels"]),
        _fallback("windows", "dream_window_type", "What should the new windows be like?", "multiselect",
                  ["Triple-glazed", "Better sound insulation", "Built-in blinds", "Not sure — advise me"]),
        _fallback("lighting", "dream_light_places", "Where do you need better light?", "multiselect",
                  ["Ceiling", "By the bed or mirror", "Desk or work area", "Inside wardrobe"]),
        _fallback("heating", "dream_heating_goal", "What should change about the warmth?", "multiselect",
                  ["New radiator", "Underfloor heating", "Better insulation", "Not sure — advise me"]),
        _fallback("storage", "dream_storage_for", "What do you need the storage for?", "multiselect",
                  ["Clothes", "Shoes", "Bed linen", "Books", "Toys"]),
    ],
}

# Questions older projects got because of the room type, not because of what the user wants to change.
_RETIRED_IDS = {
    "now_room_noise", "now_door_thresholds", "now_room_echo", "now_summer_heat",
    "dream_nursery_zones", "dream_child_safety", "dream_barrier_free_features", "dream_kfw_subsidy",
    "dream_workstation_specs", "dream_acoustic_slats", "dream_attic_knee_storage",
    "dream_skylight_automation", "dream_custom_wardrobe_type", "dream_bed_headboard_wall",
}


def detect_topics(*texts: str) -> Set[str]:
    text = " ".join(t for t in texts if t).lower()
    return {topic for topic, pattern in _TOPIC_PATTERNS.items() if re.search(pattern, text)}


def split_scope(scope: List[str]) -> tuple:
    """
    Splits the answer to "What do you want to renovate?" into (work we can price, the user's other words).
    "repaint the ceiling" typed by the user counts as "Walls & paint".
    """
    work, other = set(), []
    for item in scope or []:
        found = {item} if item in SCOPE_TOPICS else {
            name for name, topic in SCOPE_TOPICS.items() if topic in detect_topics(item)}
        work |= found
        if not found:
            other.append(item)
    return [name for name in SCOPE_TOPICS if name in work], other


def suggested_scope(questionnaires: Dict[str, Any], project_name: str, description: str = "") -> List[str]:
    """
    What to renovate: picked on the start form or read from the description by the AI, else keywords.
    Empty if the project doesn't say.
    """
    ai = questionnaires.get("scope_options")
    if isinstance(ai, list) and ai:
        return [str(o) for o in ai]
    topics = detect_topics(project_name, description)
    return [name for name, topic in SCOPE_TOPICS.items() if topic in topics]


def question_topics(q: Dict[str, Any]) -> Set[str]:
    """Topics of an AI question. Empty means it fits the project as a whole."""
    if isinstance(q.get("topics"), list):
        return {t for t in q["topics"] if t in _TOPIC_PATTERNS}
    text = str(q.get("question", "")).lower()  # questions saved before topics were stored
    topics = detect_topics(text)
    if "floor" in text or "boden" in text:
        topics.add("floor")
    return topics


def all_questions(twin_key: str, twin_data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Stored questions plus the fallback ones, without retired questions."""
    stored = [q for q in twin_data.get("questions", []) if q.get("id") not in _RETIRED_IDS]
    ids = {q.get("id") for q in stored}
    extra = [q for q in _FALLBACK_QUESTIONS[twin_key] if q["id"] not in ids]
    own = [q for q in stored if q.get("is_custom")]
    return [q for q in stored if not q.get("is_custom")] + extra + own


def related_questions(twin_key: str, twin_data: Dict[str, Any], scope: List[str]) -> List[Dict[str, Any]]:
    """
    Questions that fit what the user wants to renovate, including ones they removed.
    Without a scope there is nothing to relate to yet, so the list is empty.
    "What do you want to renovate?" itself is not included.
    """
    if not scope:
        return []
    topics = {SCOPE_TOPICS[w] for w in split_scope(scope)[0]}
    fallback_ids = {q["id"] for q in _FALLBACK_QUESTIONS[twin_key]}
    questions = all_questions(twin_key, twin_data)
    covered: Set[str] = set()
    for q in questions:
        if q.get("is_ai_generated") and q["id"] not in fallback_ids:
            covered |= question_topics(q)

    out = []
    for q in questions:
        qid = q.get("id")
        if qid == "dream_scope":
            continue
        if qid == "now_existing_defects":
            q = {**q, "options": [o for o in q["options"] if _PROBLEM_TOPICS.get(o, topics) & topics]}
            if not q["options"]:
                continue
        elif q.get("is_custom"):
            pass
        elif q.get("is_ai_generated"):
            needs = question_topics(q)
            if needs and not needs & topics:
                continue
            if qid in fallback_ids and needs <= covered:
                continue  # the AI already asks about this
        elif qid in _NEEDS and not _NEEDS[qid] & topics:
            continue
        out.append(q)
    return out


def shown_questions(twin_key: str, twin_data: Dict[str, Any], scope: List[str]) -> List[Dict[str, Any]]:
    """Related questions the user has not removed."""
    removed = set(twin_data.get("removed_ids") or []) - REQUIRED_IDS
    return [q for q in related_questions(twin_key, twin_data, scope) if q.get("id") not in removed]
