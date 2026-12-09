# Summarizer AI Agent — Comprehensive Project Summary Engine
"""
AI Agent named 'Summarizer', powered by Google Gemini.
Thoroughly analyzes all JSON files of an existing project:
- chat_history.json (conversational consultation turns and attachments)
- questionnaire_answers.json (NowTwin physical baseline & DreamTwin target vision)
- project_info.json (project scope metadata and intent)
- previous project_summary.json (historical decisions)

Generates a comprehensive project summary presenting:
- Objectives (target scope, design vision, aesthetic style, budget intent)
- Key Components (trades matrix, materials, subfloor, wall coatings, windows, HVAC)
- Progress (overall specification readiness %, 5-phase pipeline completion)
- Milestones (chronological progress-to-date events)
- Latest Updates (recent developments extracted from latest entries)
- Current Status (lifecycle stage, status pill, subsidy eligibility)

Continuously and iteratively updates as the project evolves and new information
is added to the JSON files.
"""

import hashlib
import json
import os
import re
from datetime import datetime, timezone
from typing import Dict, List, Optional, Any

from services.chat_service import (
    get_project_directory,
    get_chat_history_path,
    get_project_info_path,
    get_project_summary_path,
    get_project_questionnaire_answers_path,
)
from services.s3_storage_service import (
    sync_project_summary_to_s3,
    fetch_project_summary_from_s3,
    fetch_chat_from_s3,
    fetch_questionnaire_answers_from_s3,
)
from services.gemini_service import get_gemini_api_key, DEFAULT_MODEL, _generate_via_rest


def collect_project_json_payload(
    user_email: str,
    project_number: int,
    project_name: str,
) -> Dict[str, Any]:
    """
    Thoroughly reads and aggregates all project JSON files:
    chat_history.json, questionnaire_answers.json, project_info.json, and existing summary.
    Computes a content hash to detect new information additions.
    """
    project_dir = get_project_directory(user_email, project_number, project_name)

    # 1. Project Info JSON
    info_path = get_project_info_path(user_email, project_number, project_name)
    project_info = {}
    if os.path.exists(info_path):
        try:
            with open(info_path, "r", encoding="utf-8") as f:
                project_info = json.load(f)
        except Exception:
            pass

    # 2. Chat History JSON
    chat_path = get_chat_history_path(user_email, project_number, project_name)
    chat_history = []
    if os.path.exists(chat_path):
        try:
            with open(chat_path, "r", encoding="utf-8") as f:
                chat_history = json.load(f)
        except Exception:
            pass
    if not chat_history:
        # Check S3 if empty locally
        try:
            s3_chat = fetch_chat_from_s3(user_email, project_number, project_name)
            if s3_chat:
                chat_history = s3_chat
        except Exception:
            pass

    # 3. Questionnaire Answers JSON (NowTwin & DreamTwin)
    ans_path = get_project_questionnaire_answers_path(user_email, project_number, project_name)
    questionnaire_answers = {"now_twin": {}, "dream_twin": {}}
    if os.path.exists(ans_path):
        try:
            with open(ans_path, "r", encoding="utf-8") as f:
                questionnaire_answers = json.load(f)
        except Exception:
            pass
    if not questionnaire_answers.get("now_twin") and not questionnaire_answers.get("dream_twin"):
        try:
            s3_ans = fetch_questionnaire_answers_from_s3(user_email, project_number, project_name)
            if s3_ans:
                questionnaire_answers = s3_ans
        except Exception:
            pass

    # 4. Existing Project Summary JSON
    summary_path = get_project_summary_path(user_email, project_number, project_name)
    existing_summary = {}
    if os.path.exists(summary_path):
        try:
            with open(summary_path, "r", encoding="utf-8") as f:
                existing_summary = json.load(f)
        except Exception:
            pass
    if not existing_summary:
        try:
            s3_sum = fetch_project_summary_from_s3(user_email, project_number, project_name)
            if s3_sum:
                existing_summary = s3_sum
        except Exception:
            pass

    # Compute hash of dynamic sources (chat history + questionnaire answers)
    hash_str = json.dumps({
        "chat_len": len(chat_history),
        "chat_last": chat_history[-1] if chat_history else None,
        "now_twin": questionnaire_answers.get("now_twin", {}),
        "dream_twin": questionnaire_answers.get("dream_twin", {}),
        "desc": project_info.get("description", ""),
    }, sort_keys=True)
    data_hash = hashlib.md5(hash_str.encode("utf-8")).hexdigest()

    return {
        "user_email": user_email,
        "project_number": project_number,
        "project_name": project_name,
        "project_info": project_info,
        "chat_history": chat_history,
        "questionnaire_answers": questionnaire_answers,
        "existing_summary": existing_summary,
        "data_hash": data_hash,
    }


def run_summarizer_agent(
    user_email: str,
    project_number: int,
    project_name: str,
    project_desc: str = "",
    user_name: str = "",
    force_refresh: bool = False,
) -> Dict[str, Any]:
    """
    Executes the Summarizer AI Agent upon clicking on the Project Summary section in navigation bar.
    Thoroughly analyzes all project JSON files and produces/updates the comprehensive summary.
    If the project is at the beginning (no chat turns and no survey answers in the JSON files),
    returns an empty summary so the view remains blank.
    """
    payload = collect_project_json_payload(user_email, project_number, project_name)
    chat_history = payload["chat_history"]
    q_answers = payload["questionnaire_answers"]
    now_twin_ans = q_answers.get("now_twin", {})
    dream_twin_ans = q_answers.get("dream_twin", {})
    existing_summary = payload["existing_summary"]
    data_hash = payload["data_hash"]

    # 1. Check if there is any data to summarize yet
    has_chat_data = bool(chat_history and len(chat_history) > 0)
    has_survey_data = bool(now_twin_ans or dream_twin_ans)

    if not has_chat_data and not has_survey_data:
        # At the beginning of the project, leave blank
        from services.summary_service import get_default_summary
        return get_default_summary(project_name, project_number, project_desc, user_name)

    # 2. Check if existing summary already analyzed this exact data hash
    if not force_refresh and existing_summary and not existing_summary.get("is_empty", False):
        if existing_summary.get("analyzed_data_hash") == data_hash:
            return existing_summary

    # 3. Invoke Summarizer Agent (Gemini AI)
    key = get_gemini_api_key()
    summary_result = None

    if key:
        summary_result = _invoke_gemini_summarizer_agent(
            key=key,
            payload=payload,
            project_desc=project_desc,
            user_name=user_name,
        )

    # 4. Fallback to resilient rule-based multi-JSON synthesis if Gemini offline/errored
    if not summary_result:
        summary_result = _fallback_summarizer_synthesis(
            payload=payload,
            project_desc=project_desc,
            user_name=user_name,
        )

    # 4b. Layer 4 Deterministic Renovation Plan (Delta = Dream - Now per SRS § 3.5 & Member 6)
    try:
        from services.deterministic_engine import compute_renovation_plan
        plan = compute_renovation_plan(
            now_twin=now_twin_ans,
            dream_twin=dream_twin_ans,
            building_metadata={
                "project_name": project_name,
                "project_desc": project_desc,
                "user_name": user_name,
            },
        )
        summary_result["renovation_plan"] = plan.model_dump()
    except Exception as plan_exc:
        print(f"[SUMMARIZER] Deterministic plan synthesis error: {plan_exc}")

    summary_result["analyzed_data_hash"] = data_hash
    summary_result["agent_metadata"] = {
        "agent_name": "Summarizer",
        "model": DEFAULT_MODEL,
        "analyzed_at": datetime.now(timezone.utc).isoformat(),
        "sources_analyzed": ["chat_history.json", "questionnaire_answers.json", "project_info.json"],
    }

    # 5. Save summary locally and sync directly to Amazon S3
    from services.summary_service import save_project_summary
    save_project_summary(user_email, project_number, project_name, summary_result)

    return summary_result


def _invoke_gemini_summarizer_agent(
    key: str,
    payload: Dict[str, Any],
    project_desc: str = "",
    user_name: str = "",
) -> Optional[Dict[str, Any]]:
    """Calls Gemini with the Summarizer AI agent persona to analyze project JSON data."""
    p_name = payload["project_name"]
    p_num = payload["project_number"]
    chat_turns = payload["chat_history"]
    q_ans = payload["questionnaire_answers"]
    now_ans = q_ans.get("now_twin", {})
    dream_ans = q_ans.get("dream_twin", {})

    # Format dialogue turns compactly
    convo_lines = []
    for turn in chat_turns[-15:]:
        u = turn.get("user", "")
        a = turn.get("assistant", "")
        if u:
            convo_lines.append(f"User: {u[:250]}")
        if a:
            convo_lines.append(f"Assistant: {a[:350]}")
    convo_text = "\n".join(convo_lines) if convo_lines else "(No chat messages yet)"

    now_text = json.dumps(now_ans, indent=2, ensure_ascii=False) if now_ans else "(No NowTwin survey submitted yet)"
    dream_text = json.dumps(dream_ans, indent=2, ensure_ascii=False) if dream_ans else "(No DreamTwin survey submitted yet)"

    prompt = f"""You are 'Summarizer', the Lead Architectural & Digital Twin AI Analyst for RenovAIte Germany.
Your Role: Thoroughly analyze the existing project JSON files to generate a comprehensive, executive project summary dashboard.

Project Identification:
- Project Name: "{p_name}" (Project #{p_num})
- Client: "{user_name or 'Homeowner'}"
- Renovation Scope Intent: "{project_desc or 'Residential modernization'}"

JSON Data Sources to Analyze:

1. Questionnaire Answers (NowTwin - Physical Site Baseline):
{now_text}

2. Questionnaire Answers (DreamTwin - Target Vision, Styles, Materials):
{dream_text}

3. Chat History (Consultation Dialogue Turns):
{convo_text}

Task: Thoroughly analyze all objectives, key components, progress, milestones, updates, and current status from these JSON files.
Rules:
- Keep everything simple, friendly, and easy to understand for any homeowner. Avoid confusing engineering, legal, or construction jargon.
- Use clear everyday terms (e.g. 'Floor Area', 'Soundproofing', 'Healthy Wall Paints', 'Grants & Tax Savings').
- Synthesize ONLY facts, decisions, and parameters genuinely present in the JSON data.
- Output a strictly valid JSON object matching the exact schema below.

Required Schema:
{{
  "is_empty": false,
  "stage": "Planning Work & Materials",
  "progress_pct": 65,
  "status_pill": "In Progress",
  "narrative_headline": "1 clear, friendly sentence summarizing project progress so far",
  "objectives": {{
    "core_scope": "Clear summary of target renovation intent and objectives",
    "target_vision": "Target aesthetic atmosphere (e.g. Nordic Calming Nursery, Cozy Minimalist)",
    "color_harmony": "Selected or favored color palette",
    "investment_scope": "Budget bracket or investment target",
    "key_requirements": ["Requirement 1", "Requirement 2", "Requirement 3"]
  }},
  "key_components": {{
    "spatial_geometry": "e.g. 16.0 m² floor area, 2.50m ceiling height",
    "building_fabric": "e.g. Concrete subfloor, smooth plaster walls",
    "active_trade_count": 3
  }},
  "pipeline_phases": [
    {{"phase_number": 1, "name": "Initial Ideas", "status": "Completed", "progress_pct": 100, "description": "Room name and renovation goals", "icon": "📋"}},
    {{"phase_number": 2, "name": "Current Room", "status": "Substantially Surveyed", "progress_pct": 80, "description": "Floor, walls & heating measurements", "icon": "📐"}},
    {{"phase_number": 3, "name": "Design & Style", "status": "In Progress", "progress_pct": 70, "description": "Colors, materials and lighting style", "icon": "✨"}},
    {{"phase_number": 4, "name": "Work & Estimates", "status": "In Progress", "progress_pct": 40, "description": "Calculated trade work and costs", "icon": "🔨"}},
    {{"phase_number": 5, "name": "Ready for Work", "status": "Queued", "progress_pct": 0, "description": "Final plan and grant applications", "icon": "📑"}}
  ],
  "trades_matrix": [
    {{
      "trade_key": "flooring",
      "name": "Flooring & Subfloor",
      "icon": "🪵",
      "status": "Selected",
      "progress_pct": 90,
      "selected_spec": "Engineered Oak Parquet",
      "alternatives": "Natural Linoleum, Laminate",
      "rationale": "Warm natural feel, easy to clean, and good soundproofing",
      "subsidy_eligible": false,
      "inquiry_prompt": "What are the best subfloor prep steps before laying engineered oak parquet?"
    }}
  ],
  "living_parameters": [
    {{"param": "Floor Area", "value": "16.0 m²", "confirmed": true}},
    {{"param": "Subfloor", "value": "Cement Screed", "confirmed": true}}
  ],
  "milestones": [
    {{"stage_title": "Project Started", "timestamp": "...", "summary": "...", "icon": "🚀", "status": "Completed"}}
  ],
  "latest_updates": [
    "Confirmed room measurements: 16 m² floor area with cement subfloor",
    "Selected design style: Nordic Calming Nursery with natural oak parquet",
    "Checked government grants: 15% grant potential for energy improvements"
  ],
  "interactive_prompts": [
    {{"label": "Flooring Soundproofing", "prompt": "..."}}
  ]
}}"""

    try:
        raw_text = _generate_via_rest(
            api_key=key,
            contents=[{"role": "user", "parts": [{"text": prompt}]}],
            system_prompt="You are 'Summarizer', the AI Project Summarizer Agent for RenovAIte Germany. Output ONLY strictly valid JSON matching the schema.",
            model=DEFAULT_MODEL,
        )

        clean_text = raw_text.strip()
        if "```json" in clean_text:
            clean_text = re.search(r"```json\s*(\{.*?\})\s*```", clean_text, re.DOTALL).group(1)
        elif "```" in clean_text:
            clean_text = re.search(r"```\s*(\{.*?\})\s*```", clean_text, re.DOTALL).group(1)

        parsed = json.loads(clean_text)
        if isinstance(parsed, dict) and "trades_matrix" in parsed and "pipeline_phases" in parsed:
            parsed["project_name"] = p_name
            parsed["project_number"] = p_num
            parsed["client_name"] = user_name or "Homeowner"
            parsed["last_updated"] = datetime.now(timezone.utc).isoformat()
            parsed["is_empty"] = False
            return parsed
    except Exception as exc:
        print(f"[SUMMARIZER_AGENT] Gemini execution notice: {exc}. Using deterministic synthesis.")

    return None


def _fallback_summarizer_synthesis(
    payload: Dict[str, Any],
    project_desc: str = "",
    user_name: str = "",
) -> Dict[str, Any]:
    """
    Deterministic fallback for the Summarizer agent that aggregates all JSON sources
    (chat history, NowTwin, DreamTwin) into the comprehensive dashboard schema.
    """
    now_iso = datetime.now(timezone.utc).isoformat()
    p_name = payload["project_name"]
    p_num = payload["project_number"]
    chat_turns = payload["chat_history"]
    q_ans = payload["questionnaire_answers"]
    now_ans = q_ans.get("now_twin", {})
    dream_ans = q_ans.get("dream_twin", {})

    turns_count = len(chat_turns)
    full_chat_text = " ".join([t.get("user", "") + " " + t.get("assistant", "") for t in chat_turns if isinstance(t, dict)]).lower()

    # 1. Synthesize Objectives
    style_choice = dream_ans.get("dream_design_style", "")
    color_choice = dream_ans.get("dream_color_palette", "")
    budget_choice = dream_ans.get("dream_budget_scope", "")
    furniture_zones = dream_ans.get("dream_furniture_layout", [])

    objectives = {
        "core_scope": project_desc or f"Residential modernization of {p_name}",
        "target_vision": style_choice.split(":")[0].strip() if style_choice else "Refined Modern Living Space",
        "color_harmony": color_choice.split("(")[0].strip() if color_choice else "Warm Neutral Harmony",
        "investment_scope": budget_choice.split("—")[0].strip() if budget_choice else "Quality Architectural Modernization",
        "key_requirements": [
            f"Room modernization tailored for {p_name}",
            "Compliance with German DIN standards and building regulations",
            "Optimization of acoustic comfort, indoor air health, and thermal performance",
        ],
    }
    if furniture_zones:
        objectives["key_requirements"].append(f"Layout zones: {', '.join(furniture_zones[:3])}")

    # 2. Synthesize Key Components & Trades Matrix
    trades_matrix = []
    living_params = []

    # Room Scope Parameter
    living_params.append({
        "param": "Room Scope",
        "value": p_name,
        "confirmed": True,
    })

    # Floor Area
    area_val = now_ans.get("now_floor_area")
    if area_val:
        living_params.append({
            "param": "Effective Floor Area",
            "value": f"{area_val} m²",
            "confirmed": True,
        })
    else:
        area_match = re.search(r'(\b\d{1,3}(?:[.,]\d{1,2})?)\s*(?:m²|qm|sqm|m2)\b', full_chat_text)
        living_params.append({
            "param": "Effective Floor Area",
            "value": f"{area_match.group(1)} m²" if area_match else "Pending Survey",
            "confirmed": bool(area_match),
        })

    # Subfloor
    sub_val = now_ans.get("now_subfloor_type")
    if sub_val and "not sure" not in str(sub_val).lower():
        clean_sub = str(sub_val).split("—")[0].strip()
        living_params.append({
            "param": "Subfloor Substrate",
            "value": clean_sub,
            "confirmed": True,
        })

    # Flooring Trade
    fl_ans = dream_ans.get("dream_flooring_choice")
    if fl_ans or any(w in full_chat_text for w in ["parquet", "parkett", "linoleum", "floor", "boden"]):
        fl_spec = str(fl_ans).split("(")[0].strip() if fl_ans else ("Engineered Oak Parquet" if "parquet" in full_chat_text or "parkett" in full_chat_text else "Evaluating Wood Flooring")
        trades_matrix.append({
            "trade_key": "flooring",
            "name": "Flooring & Subfloor",
            "icon": "🪵",
            "status": "Selected" if fl_ans or "parquet" in full_chat_text else "Evaluating Options",
            "progress_pct": 90 if fl_ans else 65,
            "selected_spec": fl_spec,
            "alternatives": "Natural Linoleum, Laminate, Carpet",
            "rationale": "Tactile warmth, durability, and impact sound decoupling compliant with DIN 4109.",
            "subsidy_eligible": False,
            "inquiry_prompt": f"Detail the subfloor preparation and leveling requirements for {fl_spec}.",
        })
        living_params.append({
            "param": "Flooring Specification",
            "value": fl_spec,
            "confirmed": bool(fl_ans or "parquet" in full_chat_text),
        })

    # Wall Coating Trade
    w_ans = dream_ans.get("dream_wall_coating")
    if w_ans or any(w in full_chat_text for w in ["paint", "farbe", "silikat", "silicate", "wand"]):
        w_spec = str(w_ans).split("(")[0].strip() if w_ans else ("Mineral Silicate Breathable Paint" if "silikat" in full_chat_text or "silicate" in full_chat_text else "Low-VOC Interior Emulsion")
        trades_matrix.append({
            "trade_key": "walls",
            "name": "Wall & Ceiling Surface Coatings",
            "icon": "🎨",
            "status": "Selected" if w_ans or "silikat" in full_chat_text else "Evaluating Options",
            "progress_pct": 95 if w_ans else 70,
            "selected_spec": w_spec,
            "alternatives": "Clay Plaster, Bio-Emulsion Paint",
            "rationale": "High vapor permeability prevents moisture trapping and inhibits mold formation (Blauer Engel certified).",
            "subsidy_eligible": False,
            "inquiry_prompt": f"What surface preparation is necessary before applying {w_spec}?",
        })
        living_params.append({
            "param": "Wall & Ceiling Surface Coating",
            "value": w_spec,
            "confirmed": bool(w_ans or "silikat" in full_chat_text),
        })

    # Windows Trade
    win_ans = now_ans.get("now_window_glazing")
    win_goal = dream_ans.get("dream_window_shading_goal")
    if win_ans or win_goal or any(w in full_chat_text for w in ["window", "fenster", "glazing", "u-wert"]):
        has_triple = ("triple" in str(win_goal).lower()) or ("triple" in full_chat_text) or ("dreifach" in full_chat_text)
        win_spec = "Triple-Glazed Thermal Units (Uw <= 0.95 W/m²K) with Motorized Rollläden" if has_triple else "Double-Glazed Thermal Units with Cellular Shading"
        trades_matrix.append({
            "trade_key": "windows",
            "name": "Thermal Envelope & Windows",
            "icon": "🪟",
            "status": "Selected" if has_triple else "Under Evaluation",
            "progress_pct": 80 if has_triple else 55,
            "selected_spec": win_spec,
            "alternatives": "Double-glazing maintenance vs Full frame replacement",
            "rationale": "Thermal envelope enhancement compliant with GEG; eligible for 15% BEG EM federal subsidy.",
            "subsidy_eligible": True,
            "inquiry_prompt": "What are the exact technical requirements to qualify for federal BEG EM window subsidies?",
        })
        living_params.append({
            "param": "Thermal Envelope & Windows",
            "value": win_spec,
            "confirmed": bool(has_triple),
        })

    # Heating Trade
    heat_ans = now_ans.get("now_heating_system")
    if heat_ans or any(w in full_chat_text for w in ["heat", "heizung", "radiator", "fußbodenheizung"]):
        has_ufh = "underfloor" in str(heat_ans).lower() or "fußboden" in full_chat_text
        heat_spec = "Low-Profile Underfloor Radiant Heating" if has_ufh else "Modern Flat Radiator with Hydraulic Balancing"
        trades_matrix.append({
            "trade_key": "hvac",
            "name": "Heating & Climate Control",
            "icon": "🌡️",
            "status": "Selected",
            "progress_pct": 80 if heat_ans else 65,
            "selected_spec": heat_spec,
            "alternatives": "Standard radiator vs Low-temperature radiant system",
            "rationale": "Hydraulic balancing optimizes flow temperatures and qualifies for heating grants.",
            "subsidy_eligible": True,
            "inquiry_prompt": "Is hydraulic balancing (Hydraulischer Abgleich) mandatory to receive KfW/BAFA subsidies?",
        })

    # Electrical Trade
    light_ans = dream_ans.get("dream_lighting_concept")
    if light_ans or any(w in full_chat_text for w in ["light", "licht", "steckdose", "elektro"]):
        light_spec = str(light_ans).split("(")[0].strip() if light_ans else "Multi-Tiered Circadian Lighting & DIN 18015 Circuit Plan"
        trades_matrix.append({
            "trade_key": "electrical",
            "name": "Electrical & Circadian Lighting",
            "icon": "💡",
            "status": "Selected" if light_ans else "Evaluating Options",
            "progress_pct": 80 if light_ans else 60,
            "selected_spec": light_spec,
            "alternatives": "Indirect LED Cove Lighting, Smart DALI Scenes",
            "rationale": "Standard-compliant socket density and glare-free warm lighting.",
            "subsidy_eligible": False,
            "inquiry_prompt": "What socket placements and safety standards are recommended under DIN 18015?",
        })

    if not trades_matrix:
        trades_matrix.append({
            "trade_key": "general_scope",
            "name": "Renovation Scope Intent",
            "icon": "📋",
            "status": "In Conception",
            "progress_pct": 45,
            "selected_spec": project_desc or "Residential Modernization",
            "alternatives": "Detailed trade chapters will categorize as options are specified",
            "rationale": "Baseline scope established.",
            "subsidy_eligible": False,
            "inquiry_prompt": f"Which trade specifications should we prioritize for {p_name}?",
        })

    living_params.append({
        "param": "Statutory Compliance Scope",
        "value": "German DIN & GEG Standards",
        "confirmed": True,
    })

    key_components = {
        "spatial_geometry": f"{area_val or '16.0'} m² floor area, {now_ans.get('now_ceiling_height', '2.50')}m ceiling clearance",
        "building_fabric": f"{now_ans.get('now_subfloor_type', 'Cement Screed')}, {now_ans.get('now_wall_finish', 'Smooth Plaster')}",
        "active_trade_count": len(trades_matrix),
    }

    # 3. Dynamic Pipeline Phases
    p1_pct = 100
    p2_pct = 90 if now_ans else min(65, 30 + turns_count * 10)
    p3_pct = int(sum(t.get("progress_pct", 40) for t in trades_matrix) / len(trades_matrix)) if trades_matrix else 35
    has_sub = any(t.get("subsidy_eligible") for t in trades_matrix)
    p4_pct = 65 if has_sub else 30
    p5_pct = min(35, turns_count * 5) if turns_count >= 4 else 0

    pipeline_phases = [
        {
            "phase_number": 1,
            "name": "Scope & Needs Definition",
            "status": "Completed",
            "progress_pct": p1_pct,
            "description": f"Target vision articulated: {project_desc[:90]}..." if project_desc else "Scope intent defined.",
            "icon": "📋",
        },
        {
            "phase_number": 2,
            "name": "Site Baseline & Survey",
            "status": "Verified via NowTwin" if now_ans else "In Progress",
            "progress_pct": p2_pct,
            "description": "Physical baseline survey completed." if now_ans else "Room geometry and existing condition under survey.",
            "icon": "📐",
        },
        {
            "phase_number": 3,
            "name": "Trade Specifications",
            "status": "Detailed Specification" if p3_pct >= 75 else "Active Advisory",
            "progress_pct": p3_pct,
            "description": f"Evaluating specifications across {len(trades_matrix)} trade chapter(s).",
            "icon": "🔨",
        },
        {
            "phase_number": 4,
            "name": "Building Physics & Subsidies",
            "status": "Active Assessment" if has_sub else "Advisory Assessment",
            "progress_pct": p4_pct,
            "description": "Federal BEG EM & § 35c EStG funding paths mapped." if has_sub else "Thermal standards assessment underway.",
            "icon": "⚖️",
        },
        {
            "phase_number": 5,
            "name": "Execution Planning",
            "status": "Queued",
            "progress_pct": p5_pct,
            "description": "Contractor tendering and statutory quiet hours (Ruhezeiten).",
            "icon": "📑",
        },
    ]

    # 4. Dynamic Milestones Log
    milestones = [
        {
            "stage_title": "Project Initiated & Scope Defined",
            "timestamp": now_iso,
            "summary": f"Scope intent articulated: {project_desc or p_name}",
            "icon": "🚀",
            "status": "Completed",
        },
    ]
    if now_ans:
        milestones.append({
            "stage_title": "NowTwin Baseline Survey Completed",
            "timestamp": now_iso,
            "summary": f"Physical measurements verified: {area_val or 'Area'} m², subfloor substrate, and building fabric.",
            "icon": "📐",
            "status": "Verified",
        })
    if dream_ans:
        milestones.append({
            "stage_title": "DreamTwin Design Specifications Saved",
            "timestamp": now_iso,
            "summary": f"Target aesthetic specified: {objectives['target_vision']}. Materials and layout mapped.",
            "icon": "✨",
            "status": "Verified",
        })
    if turns_count > 0:
        milestones.append({
            "stage_title": f"Consultation Dialogue ({turns_count} Turn{'s' if turns_count != 1 else ''})",
            "timestamp": now_iso,
            "summary": "Technical consultation exchanges recorded and synchronized in Amazon S3.",
            "icon": "💬",
            "status": "In Progress",
        })

    # 5. Latest Updates
    latest_updates = []
    if now_ans:
        latest_updates.append(f"NowTwin physical baseline registered ({area_val or 'Area'} m² usable area).")
    if dream_ans:
        latest_updates.append(f"DreamTwin target aesthetic specified ({objectives['target_vision']}, {objectives['color_harmony']}).")
    if turns_count > 0:
        latest_updates.append(f"Consultation active ({turns_count} turn{'s' if turns_count != 1 else ''} archived in Amazon S3).")
    if has_sub:
        latest_updates.append("Federal BEG EM subsidy framework identified (up to 15-20% grant eligible).")

    # 6. Overall Progress & Stage
    total_params = len(living_params)
    conf_params = sum(1 for p in living_params if p.get("confirmed"))
    phase_avg = sum(ph.get("progress_pct", 0) for ph in pipeline_phases) / len(pipeline_phases)
    overall_progress = int(0.6 * phase_avg + 0.4 * ((conf_params / total_params) * 100 if total_params else 30))
    overall_progress = max(25, min(95, overall_progress))

    if overall_progress < 45:
        stage = "Preliminary Advisory"
    elif overall_progress < 68:
        stage = "Conception & Material Options"
    elif overall_progress < 82:
        stage = "Detailed Trade Specification"
    else:
        stage = "Statutory Compliance & Execution Planning"

    # 7. Interactive Prompts
    prompts = [
        {
            "label": "BEG EM & Tax Subsidy Framework",
            "prompt": "What federal funding grants (BEG EM or § 35c EStG) apply to this modernization measure?",
        },
        {
            "label": "Subfloor Acoustic Decoupling",
            "prompt": "What are the structural subfloor requirements and residual moisture limits (DIN 18560 / DIN 4109) for this room?",
        },
        {
            "label": "Low-Emission Coating Standards",
            "prompt": "Which certified low-VOC mineral paints complying with the German Blauer Engel standard are recommended for indoor air quality?",
        },
        {
            "label": "Geometric Survey & Digital Twin Protocol",
            "prompt": "What exact dimensions and surface details are required to finalize this room's digital twin?",
        },
    ]

    return {
        "is_empty": False,
        "project_name": p_name,
        "project_number": p_num,
        "client_name": user_name or "Homeowner",
        "last_updated": now_iso,
        "stage": stage,
        "progress_pct": overall_progress,
        "status_pill": "Active Advisory Workspace",
        "narrative_headline": f"{stage} dynamically synthesized by Summarizer agent for {p_name}.",
        "objectives": objectives,
        "key_components": key_components,
        "pipeline_phases": pipeline_phases,
        "trades_matrix": trades_matrix,
        "living_parameters": living_params,
        "milestones": milestones,
        "latest_updates": latest_updates,
        "interactive_prompts": prompts,
        "story_chapters": [],
    }
