# Digital Twin Dynamic Questionnaire Service (NowTwin & DreamTwin)
"""
Service managing dynamic questionnaire generation powered by Google Gemini.
Analyzes Project Name and Renovation Description to generate two separate forms:
1. NowTwin:
   - Section 1: Standard Questions (Architectural, geometric & physical baseline).
   - Section 2: AI-Generated Questions (Room-specific baseline, missing details & ambiguity resolution).
2. DreamTwin:
   - Section 1: Standard Questions (Target modernization, style, materials, storage, lighting, budget).
   - Section 2: AI-Generated Questions (AI-guided vision, design suggestions, inspiration & trade recommendations).

Important: Does NOT use default or prefilled values as answers. Only user-provided answers are persisted.
Persists questionnaires and answers locally in JSON format and syncs them with Amazon S3.
"""

import json
import os
import re
import uuid
from datetime import datetime, timezone
from typing import Dict, List, Optional, Any

from services.chat_service import (
    get_project_directory,
    get_project_questionnaires_path,
    get_project_questionnaire_answers_path,
    save_attachment_locally,
)
from services.s3_storage_service import (
    sync_questionnaires_to_s3,
    fetch_questionnaires_from_s3,
    sync_questionnaire_answers_to_s3,
    fetch_questionnaire_answers_from_s3,
    save_attachment_to_s3,
)
from services.gemini_service import get_gemini_api_key, DEFAULT_MODEL, _generate_via_rest
from services.question_relevance import SCOPE_TOPICS


_S3_ANSWERS_CHECKED: set = set()

# Cap on room-specific AI questions shown per form, to keep the forms short.
MAX_AI_QUESTIONS = {"now_twin": 3, "dream_twin": 3}

def _q(qid: str, section: str, question: str, qtype: str, **extra: Any) -> Dict[str, Any]:
    """Builds a standard question definition (never prefilled)."""
    q = {
        "id": qid,
        "section": section,
        "question": question,
        "type": qtype,
        "required": False,
        "is_ai_generated": False,
        "default": None,
    }
    q.update(extra)
    return q


def get_static_nowtwin_questions() -> List[Dict[str, Any]]:
    """
    Short "room today" questionnaire. Only asks what a homeowner can answer
    without a site inspection; the IDs feed the cost engine and summary.
    """
    return [
        _q("now_floor_area", "Size", "Floor area", "number",
           help="A rough estimate is fine, e.g. 4 m × 3.5 m ≈ 14 m².",
           min_value=2.0, max_value=150.0, step=0.5, unit="m²"),
        _q("now_ceiling_height", "Size", "Ceiling height", "number",
           help="Most rooms are about 2.5 m.",
           min_value=1.8, max_value=4.5, step=0.05, unit="m"),
        _q("now_floor_covering", "Current state", "What is on the floor now?", "select",
           options=["Carpet", "Laminate", "Wood / parquet", "Vinyl", "Tiles", "Bare floor"]),
        _q("now_window_glazing", "Current state", "What are the windows like?", "select",
           options=["Single-glazed", "Old double-glazed", "Modern double-glazed",
                    "Triple-glazed", "Not sure"]),
        _q("now_window_count", "Size", "How many windows do you want to replace?", "number",
           help="Count only the windows you want to replace.",
           min_value=1, max_value=40, step=1, integer=True),
        _q("now_heating_system", "Current state", "How is the room heated?", "select",
           options=["Radiator", "Underfloor heating", "Electric heater", "No heating"]),
        _q("now_existing_defects", "Current state", "Any problems with the room?", "multiselect",
           help="Pick all that apply, or leave empty.",
           options=["Drafty or cold", "Too hot in summer", "Noisy", "Damp or mould",
                    "Cracks in walls", "Uneven or creaky floor", "Too few sockets"]),
        # Sizes = UBA Schimmelleitfaden 2024, Tabelle 8 (categories 1-3); used by the Risk agent.
        _q("now_mould_size", "Current state", "If there is mould: how large is it in total?", "select",
           help="Add up all patches in this room. Skip this if there is no mould.",
           options=["Smaller than a matchbox (under 20 cm²)", "Up to half a square metre",
                    "More than half a square metre", "Not sure"]),
        _q("now_photos_upload", "Photos", "Photos of the room (at least one is required)", "file_upload",
           help="Used for the before and after pictures in your offers. PNG or JPG.",
           accept_types=["png", "jpg", "jpeg"]),
    ]


def get_static_dreamtwin_questions() -> List[Dict[str, Any]]:
    """
    Short "dream room" questionnaire: what to change, the look, budget and timing.
    The IDs feed the three offers, their pictures and the summary.
    """
    return [
        _q("dream_scope", "What to change", "What do you want to renovate?", "multiselect",
           help="Your offers cover only what you pick here, and we only ask about these things.",
           options=list(SCOPE_TOPICS)),
        _q("dream_design_style", "Look & feel", "Style", "select",
           options=["Scandinavian", "Japandi", "Modern minimal", "Classic",
                    "Cozy & warm", "Not sure — suggest one"]),
        _q("dream_color_palette", "Look & feel", "Colours", "select",
           options=["Warm white & beige", "Sage green & wood", "Soft blue & white",
                    "Earthy tones", "Not sure — suggest one"]),
        _q("dream_flooring_choice", "Look & feel", "Flooring", "select",
           options=["Oak parquet", "Laminate", "Vinyl", "Linoleum", "Carpet", "Tiles",
                    "Not sure — suggest one"]),
        _q("dream_lighting_concept", "Look & feel", "Lighting", "select",
           options=["Warm & dimmable", "Bright & practical", "Smart lighting",
                    "Not sure — suggest one"]),
        _q("dream_budget_scope", "Budget & timing", "Budget", "select",
           options=["Under €5,000", "€5,000 – €10,000", "€10,000 – €20,000",
                    "Over €20,000", "Not sure yet"]),
        _q("dream_timeline", "Budget & timing", "When should it be done?", "select",
           options=["Within 2 months", "In 3 – 6 months", "No rush"]),
        _q("dream_must_keep", "Anything else", "Anything to keep as it is?", "text",
           placeholder="e.g. the wooden door, the wardrobe"),
        _q("dream_additional_notes", "Anything else", "Other wishes", "textarea",
           placeholder="e.g. a desk corner, more sockets by the bed, blackout blinds"),
    ]


def get_fallback_questionnaires(
    project_name: str,
    project_description: str = "",
    user_name: str = "",
) -> Dict[str, Any]:
    """
    Offline fallback: the standard questions. Questions about the things the user wants
    to change are added per topic by services/question_relevance.py.
    """
    return {
        "project_name": project_name,
        "project_description": project_description,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "now_twin": {"title": "Your room today", "questions": get_static_nowtwin_questions()},
        "dream_twin": {"title": "Your dream room", "questions": get_static_dreamtwin_questions()},
    }


def generate_questionnaires(
    project_name: str,
    project_description: str = "",
    user_name: str = "",
) -> Dict[str, Any]:
    """
    Uses Google Gemini AI agent to dynamically generate AI questions for NowTwin and DreamTwin
    tailored strictly to the Project Name and Renovation Description.
    Merges with the standardized questions for both twins.
    Falls back gracefully to intelligent architectural templates if AI is offline or rate-limited.
    """
    key = get_gemini_api_key()
    fallback = get_fallback_questionnaires(project_name, project_description, user_name)

    if not key:
        return fallback

    prompt = f"""You are the Lead Digital Twin Architect at RenovAIte Germany.
Project Name: "{project_name}"
Renovation Idea & Scope: "{project_description or 'Residential room modernization'}"
Client: "{user_name or 'Homeowner'}"

Task: We already ask the homeowner a short, simple form (room size, current floor,
windows, heating, problems, photos; and for the dream room: what to renovate, style,
colours, flooring, lighting, budget, timeline, things to keep, other wishes).
Add only the few extra questions that are truly specific to THIS project and not covered above.

1. NowTwin AI-Generated Questions (2 or 3 questions) about the CURRENT condition of the exact
   things the homeowner wants to change (e.g. for new floor tiles: what is under the current floor;
   for new windows: how old the windows are). Every question must relate to their description.
2. DreamTwin AI-Generated Questions (2 or 3 questions) about the RESULT they want for the exact
   things they want to change (e.g. for new windows: what the new windows should do; for brighter
   lighting: where they need more light). Every question must relate to their description.
3. "topics" of every question: which of these it is about: "floor", "walls", "windows", "lighting",
   "heating", "storage". Use [] only if it concerns the whole project.
4. scope_options: what the homeowner wants to renovate, read ONLY from their description. Use these exact
   names where they fit: {", ".join(f'"{name}"' for name in SCOPE_TOPICS)}. Add at most 2 other short names
   (e.g. "Bathtub", "Door") for wishes that none of them covers. Leave out everything they did not mention.

Rules:
- Plain everyday language a homeowner understands. No DIN norms, no German technical terms, no jargon.
- Question text under 10 words. Options under 5 words each, 3 to 5 options.
- Prefer "select" or "multiselect". No "Other" option: the form adds one. Do not repeat anything the standard form already asks.
- Set "is_ai_generated": true and "default": null.

IMPORTANT: Do NOT supply default or prefilled values as user answers. "default" must always be null.

Return ONLY raw JSON with this exact schema:
{{
  "scope_options": ["Floor"],
  "now_ai_questions": [
    {{
      "id": "now_ai_1",
      "section": "Room-Specific Baseline & Safety",
      "question": "Question text",
      "help": "Help explanation",
      "topics": ["floor"],
      "type": "radio|select|multiselect|number|text",
      "options": ["Option 1", "Option 2"],
      "default": null,
      "unit": "optional unit",
      "min_value": 0,
      "max_value": 100,
      "step": 1,
      "required": false,
      "is_ai_generated": true
    }}
  ],
  "dream_ai_questions": [
    {{
      "id": "dream_ai_1",
      "section": "Room-Specific Target Vision",
      "question": "Question text",
      "help": "Help explanation",
      "topics": ["floor"],
      "type": "radio|select|multiselect|text|textarea",
      "options": ["Option 1", "Option 2", "Option 3"],
      "default": null,
      "required": false,
      "is_ai_generated": true
    }}
  ]
}}"""

    try:
        raw_text = _generate_via_rest(
            api_key=key,
            contents=[{"role": "user", "parts": [{"text": prompt}]}],
            system_prompt="You are a Lead German Architectural Digital Twin Engine. Output only strictly valid JSON matching the requested schema.",
            model=DEFAULT_MODEL,
            # Thinking models spend part of the limit before answering; the JSON needs room.
            max_output_tokens=8192,
            # Runs while the user waits on "Create project"; the keyword fallback is used after this.
            timeout=20,
        )

        clean_text = raw_text.strip()
        if "```json" in clean_text:
            clean_text = re.search(r"```json\s*(\{.*?\})\s*```", clean_text, re.DOTALL).group(1)
        elif "```" in clean_text:
            clean_text = re.search(r"```\s*(\{.*?\})\s*```", clean_text, re.DOTALL).group(1)

        parsed = json.loads(clean_text)
        now_ai_list = parsed.get("now_ai_questions", [])
        dream_ai_list = parsed.get("dream_ai_questions", [])

        # Validate that we received at least some AI questions
        if isinstance(now_ai_list, list) and isinstance(dream_ai_list, list) and len(dream_ai_list) >= 1:
            # Ensure every question has is_ai_generated: True and default: None
            for q in now_ai_list:
                q["is_ai_generated"] = True
                q["default"] = None
            for q in dream_ai_list:
                q["is_ai_generated"] = True
                q["default"] = None

            scope_options = parsed.get("scope_options")
            scope_options = [str(o).strip()[:40] for o in scope_options if str(o).strip()][:8] \
                if isinstance(scope_options, list) else []

            return {
                "project_name": project_name,
                "project_description": project_description,
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "scope_options": scope_options,
                "now_twin": {
                    "title": "Your room today",
                    "questions": get_static_nowtwin_questions() + now_ai_list,
                },
                "dream_twin": {
                    "title": "Your dream room",
                    "questions": get_static_dreamtwin_questions() + dream_ai_list,
                },
            }
    except Exception as exc:
        print(f"[QUESTIONNAIRE] AI generation error: {exc}. Falling back to architectural template.")

    return fallback


def get_or_create_project_questionnaires(
    user_email: str,
    project_number: int,
    project_name: str,
    project_description: str = "",
    user_name: str = "",
    force_regenerate: bool = False,
) -> Dict[str, Any]:
    """
    Retrieves project questionnaires from local disk or S3,
    or generates them via AI agent on first access.
    Guarantees both Standard Questions and AI-Generated Questions are present.
    """
    q_path = get_project_questionnaires_path(user_email, project_number, project_name)

    def _ensure_standard_questions_present(data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Rebuilds each twin as: current standard questions + at most
        MAX_AI_QUESTIONS AI questions + the user's own questions. Older cached files
        carried a much longer standard list; those retired questions are dropped here.
        """
        if not isinstance(data, dict):
            return data
        for twin_key, std_fn in (
            ("now_twin", get_static_nowtwin_questions),
            ("dream_twin", get_static_dreamtwin_questions),
        ):
            twin = data.setdefault(twin_key, {})
            cached = [q for q in twin.get("questions", []) if isinstance(q, dict)]
            ai_qs = [q for q in cached if q.get("is_ai_generated")]
            custom_qs = [q for q in cached if q.get("is_custom")]
            twin["questions"] = std_fn() + ai_qs[:MAX_AI_QUESTIONS[twin_key]] + custom_qs
            # Older files also listed questions as removed that had only been hidden automatically.
            hidden = twin.pop("auto_hidden_ids", None) or []
            twin["removed_ids"] = [qid for qid in twin.get("removed_ids") or [] if qid not in hidden]
            twin.pop("kept_ids", None)
        return data

    # 1. Local Cache check (unless force_regenerate)
    if not force_regenerate and os.path.exists(q_path):
        try:
            with open(q_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and "now_twin" in data and "dream_twin" in data:
                return _ensure_standard_questions_present(data)
        except Exception as e:
            print(f"[QUESTIONNAIRE] Error reading local questionnaire: {e}")

    # 2. AWS S3 check
    if not force_regenerate:
        try:
            s3_data = fetch_questionnaires_from_s3(user_email, project_number, project_name)
            if s3_data and isinstance(s3_data, dict) and "now_twin" in s3_data and "dream_twin" in s3_data:
                enriched = _ensure_standard_questions_present(s3_data)
                with open(q_path, "w", encoding="utf-8") as f:
                    json.dump(enriched, f, indent=2, ensure_ascii=False)
                return enriched
        except Exception as s3_err:
            print(f"[QUESTIONNAIRE] S3 fetch notice: {s3_err}")

    # 3. Generate dynamically via Gemini AI Agent
    generated = generate_questionnaires(
        project_name=project_name,
        project_description=project_description,
        user_name=user_name,
    )

    generated = _ensure_standard_questions_present(generated)

    # Save locally
    try:
        with open(q_path, "w", encoding="utf-8") as f:
            json.dump(generated, f, indent=2, ensure_ascii=False)
    except Exception as save_err:
        print(f"[QUESTIONNAIRE] Error saving generated questionnaires: {save_err}")

    # Sync to AWS S3
    try:
        sync_questionnaires_to_s3(user_email, project_number, project_name, generated)
    except Exception as s3_sync_err:
        print(f"[QUESTIONNAIRE] S3 sync notice: {s3_sync_err}")

    return generated


def has_answer(q: Dict[str, Any], answers: Dict[str, Any]) -> bool:
    if q.get("type") == "file_upload":
        return bool(answers.get(f"{q.get('id')}_manifest"))
    return answers.get(q.get("id")) not in (None, "", [])


def answers_by_question(questions: List[Dict[str, Any]], answers: Dict[str, Any]) -> Dict[str, Any]:
    """
    Answers to project-specific and user-added questions, keyed by the question text
    (their ids alone mean nothing to the AI).
    """
    return {q.get("question"): answers[q["id"]] for q in questions
            if (q.get("is_ai_generated") or q.get("is_custom")) and has_answer(q, answers)}


def make_custom_question(twin_type: str, text: str) -> Dict[str, Any]:
    """A question the user added themselves, answered with free text."""
    prefix = "now" if twin_type == "now_twin" else "dream"
    return {
        "id": f"{prefix}_custom_{uuid.uuid4().hex[:8]}",
        "section": "Your own details",
        "question": " ".join(text.split())[:120],
        "type": "text",
        "placeholder": "Your answer",
        "required": False,
        "is_custom": True,
        "is_ai_generated": False,
        "default": None,
    }


def _write_questionnaires(user_email: str, project_number: int, project_name: str, data: Dict[str, Any]) -> None:
    q_path = get_project_questionnaires_path(user_email, project_number, project_name)
    with open(q_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    try:
        sync_questionnaires_to_s3(user_email, project_number, project_name, data)
    except Exception as s3_err:
        print(f"[QUESTIONNAIRE] S3 sync notice: {s3_err}")


def save_scope(
    user_email: str,
    project_number: int,
    project_name: str,
    scope: List[str],
    project_description: str = "",
) -> None:
    """Fixes what the project renovates when its description doesn't say (locally and in S3)."""
    data = get_or_create_project_questionnaires(user_email, project_number, project_name, project_description)
    data["scope_options"] = scope
    _write_questionnaires(user_email, project_number, project_name, data)


def save_question_setup(
    user_email: str,
    project_number: int,
    project_name: str,
    removed_ids: Dict[str, List[str]],
    custom_questions: Dict[str, List[Dict[str, Any]]],
    project_description: str = "",
) -> None:
    """Stores, per form, the questions the user removed and their own questions (locally and in S3)."""
    data = get_or_create_project_questionnaires(user_email, project_number, project_name, project_description)
    for twin_key in ("now_twin", "dream_twin"):
        twin = data[twin_key]
        twin["removed_ids"] = removed_ids[twin_key]
        twin["questions"] = [q for q in twin["questions"] if not q.get("is_custom")] + custom_questions[twin_key]

    _write_questionnaires(user_email, project_number, project_name, data)


def load_questionnaire_answers(
    user_email: str,
    project_number: int,
    project_name: str,
    sync_from_s3: bool = True,
) -> Dict[str, Any]:
    """
    Loads saved NowTwin and DreamTwin questionnaire answers from local disk or AWS S3.
    Only returns answers explicitly provided by the user.
    """
    ans_path = get_project_questionnaire_answers_path(user_email, project_number, project_name)

    # 1. Local disk read
    if os.path.exists(ans_path):
        try:
            with open(ans_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except Exception as err:
            print(f"[QUESTIONNAIRE] Error reading local answers: {err}")

    # 2. AWS S3 read (a missing file is looked up in S3 only once per server run)
    if sync_from_s3 and ans_path not in _S3_ANSWERS_CHECKED:
        _S3_ANSWERS_CHECKED.add(ans_path)
        try:
            s3_answers = fetch_questionnaire_answers_from_s3(user_email, project_number, project_name)
            if s3_answers and isinstance(s3_answers, dict):
                with open(ans_path, "w", encoding="utf-8") as f:
                    json.dump(s3_answers, f, indent=2, ensure_ascii=False)
                return s3_answers
        except Exception as s3_err:
            print(f"[QUESTIONNAIRE] S3 answers notice: {s3_err}")

    return {
        "now_twin": {},
        "dream_twin": {},
        "last_updated": None,
    }


def save_questionnaire_answers(
    user_email: str,
    project_number: int,
    project_name: str,
    twin_type: str,  # 'now_twin' or 'dream_twin'
    answers: Dict[str, Any],
    project_id: str = "",
    project_desc: str = "",
    user_name: str = "",
) -> str:
    """
    Persists questionnaire answers locally and syncs them to Amazon S3.
    Only non-empty values are kept; an empty value removes an earlier answer.
    Iteratively updates the Executive Project Summary so answered questions
    directly verify parameters and reflect trade decisions.
    """
    ans_path = get_project_questionnaire_answers_path(user_email, project_number, project_name)
    now_iso = datetime.now(timezone.utc).isoformat()

    current_data = load_questionnaire_answers(user_email, project_number, project_name, sync_from_s3=False)
    if twin_type not in current_data:
        current_data[twin_type] = {}

    # Filter out empty or None answers so only explicitly provided info is saved
    clean_answers = {}
    for k, v in answers.items():
        if v is not None and v != "" and v != []:
            clean_answers[k] = v
        else:
            current_data[twin_type].pop(k, None)

    current_data[twin_type].update(clean_answers)
    current_data["last_updated"] = now_iso
    current_data["project_name"] = project_name
    current_data["project_number"] = project_number

    # 1. Save local JSON file
    try:
        with open(ans_path, "w", encoding="utf-8") as f:
            json.dump(current_data, f, indent=2, ensure_ascii=False)
    except Exception as exc:
        print(f"[QUESTIONNAIRE] Error saving answers locally: {exc}")

    # 2. Sync to AWS S3
    try:
        sync_questionnaire_answers_to_s3(user_email, project_number, project_name, current_data)
    except Exception as s3_exc:
        print(f"[QUESTIONNAIRE] S3 answers sync warning: {s3_exc}")

    # 3. Iteratively Feed Answers into Project Summary & Digital Twin
    try:
        from services.summary_service import load_project_summary, save_project_summary
        summary = load_project_summary(
            user_email=user_email,
            project_number=project_number,
            project_name=project_name,
            project_desc=project_desc,
            user_name=user_name,
            sync_from_s3=False,
        )

        living_params = summary.get("living_parameters", [])
        param_dict = {p["param"]: p for p in living_params if isinstance(p, dict) and "param" in p}

        # Update from NowTwin answers
        now_ans = current_data.get("now_twin", {})
        if "now_floor_area" in now_ans and now_ans["now_floor_area"]:
            area_val = f"{now_ans['now_floor_area']} m²"
            if "Effective Floor Area" in param_dict:
                param_dict["Effective Floor Area"]["value"] = area_val
                param_dict["Effective Floor Area"]["confirmed"] = True
            else:
                living_params.append({"param": "Effective Floor Area", "value": area_val, "confirmed": True})

        if "now_subfloor_type" in now_ans and now_ans["now_subfloor_type"]:
            sub_val = str(now_ans["now_subfloor_type"]).split("—")[0].strip()
            if "Subfloor Substrate" in param_dict:
                param_dict["Subfloor Substrate"]["value"] = sub_val
                param_dict["Subfloor Substrate"]["confirmed"] = True
            else:
                living_params.append({"param": "Subfloor Substrate", "value": sub_val, "confirmed": True})

        if "now_ceiling_height" in now_ans and now_ans["now_ceiling_height"]:
            h_val = f"{now_ans['now_ceiling_height']} m"
            if "Clear Ceiling Height" in param_dict:
                param_dict["Clear Ceiling Height"]["value"] = h_val
                param_dict["Clear Ceiling Height"]["confirmed"] = True
            else:
                living_params.append({"param": "Clear Ceiling Height", "value": h_val, "confirmed": True})

        # Update from DreamTwin answers
        dream_ans = current_data.get("dream_twin", {})
        trades_matrix = summary.get("trades_matrix", [])
        trades_dict = {t["trade_key"]: t for t in trades_matrix if isinstance(t, dict) and "trade_key" in t}

        if "dream_flooring_choice" in dream_ans and dream_ans["dream_flooring_choice"]:
            fl_val = str(dream_ans["dream_flooring_choice"]).split("(")[0].strip()
            if "Flooring Material Specification" in param_dict:
                param_dict["Flooring Material Specification"]["value"] = fl_val
                param_dict["Flooring Material Specification"]["confirmed"] = True
            if "flooring" in trades_dict:
                trades_dict["flooring"]["status"] = "Selected"
                trades_dict["flooring"]["progress_pct"] = 90
                trades_dict["flooring"]["selected_spec"] = fl_val
            else:
                trades_matrix.append({
                    "trade_key": "flooring",
                    "name": "Flooring & Subfloor",
                    "icon": "🪵",
                    "status": "Selected",
                    "progress_pct": 90,
                    "selected_spec": fl_val,
                    "alternatives": "Evaluated in DreamTwin questionnaire",
                    "rationale": "Selected via user design questionnaire.",
                    "subsidy_eligible": False,
                    "inquiry_prompt": f"Detail the subfloor preparation for {fl_val}.",
                })

        if "dream_wall_coating" in dream_ans and dream_ans["dream_wall_coating"]:
            w_val = str(dream_ans["dream_wall_coating"]).split("(")[0].strip()
            if "Wall & Ceiling Surface Coating" in param_dict:
                param_dict["Wall & Ceiling Surface Coating"]["value"] = w_val
                param_dict["Wall & Ceiling Surface Coating"]["confirmed"] = True
            if "walls" in trades_dict:
                trades_dict["walls"]["status"] = "Selected"
                trades_dict["walls"]["progress_pct"] = 95
                trades_dict["walls"]["selected_spec"] = w_val
            else:
                trades_matrix.append({
                    "trade_key": "walls",
                    "name": "Wall & Ceiling Surface Coatings",
                    "icon": "🎨",
                    "status": "Selected",
                    "progress_pct": 95,
                    "selected_spec": w_val,
                    "alternatives": "Evaluated in DreamTwin questionnaire",
                    "rationale": "Selected via user design questionnaire.",
                    "subsidy_eligible": False,
                    "inquiry_prompt": f"Detail surface preparation for {w_val}.",
                })

        # Update objectives
        objectives = summary.get("objectives", {})
        if "dream_design_style" in dream_ans and dream_ans["dream_design_style"]:
            style_str = str(dream_ans["dream_design_style"]).split(":")[0].replace("🌿", "").replace("🧸", "").replace("🏡", "").replace("🪵", "").strip()
            objectives["target_vision"] = style_str

        if "dream_color_palette" in dream_ans and dream_ans["dream_color_palette"]:
            pal_str = str(dream_ans["dream_color_palette"]).split("(")[0].strip()
            objectives["color_harmony"] = pal_str

        if "dream_budget_scope" in dream_ans and dream_ans["dream_budget_scope"]:
            b_str = str(dream_ans["dream_budget_scope"]).split("—")[0].strip()
            objectives["investment_scope"] = b_str

        summary["objectives"] = objectives
        summary["is_empty"] = False
        summary["living_parameters"] = living_params
        summary["trades_matrix"] = list(trades_dict.values()) if trades_dict else trades_matrix

        # Update milestones
        milestones = summary.get("milestones", [])
        milestone_title = f"{'NowTwin Baseline' if twin_type == 'now_twin' else 'DreamTwin Target Specifications'} Survey Saved"
        if not any(m.get("stage_title") == milestone_title for m in milestones):
            milestones.append({
                "stage_title": milestone_title,
                "timestamp": now_iso,
                "summary": f"Completed structured {twin_type.replace('_', ' ').title()} survey data collection.",
                "icon": "📋" if twin_type == "now_twin" else "✨",
                "status": "Verified",
            })
        summary["milestones"] = milestones
        summary["progress_pct"] = min(90, max(summary.get("progress_pct", 30), 55))

        save_project_summary(user_email, project_number, project_name, summary)
    except Exception as sum_upd_err:
        print(f"[QUESTIONNAIRE] Summary auto-update note: {sum_upd_err}")

    return ans_path
