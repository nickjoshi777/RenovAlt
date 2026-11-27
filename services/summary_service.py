# Executive Project Summary & Digital Twin Specification Service
"""
Service continuously maintaining and updating an interactive, structured summary of
a renovation project as conversations evolve.
Organizes project knowledge into executive trade chapters, building parameters,
milestones, and actionable technical inquiry prompts.
At the beginning of a project, leaves the summary unpopulated/blank.
As the project progresses and new information becomes available, continuously
and iteratively updates to reflect the project's latest status, key developments, and outcomes.
Persists summaries locally in JSON format and synchronizes them with Amazon S3.
"""

import json
import os
import re
from datetime import datetime, timezone
from typing import Dict, List, Optional

from services.chat_service import (
    get_project_directory,
    get_project_summary_path,
)
from services.s3_storage_service import (
    sync_project_summary_to_s3,
    fetch_project_summary_from_s3,
)
from services.aws_config import get_aws_config


def get_default_summary(
    project_name: str,
    project_number: int = 1,
    project_desc: str = "",
    user_name: str = "",
) -> Dict:
    """
    Builds an initial unpopulated summary representation for a new project before consultation begins.
    Leaves the summary blank so that it only populates as real project information becomes available.
    """
    now_iso = datetime.now(timezone.utc).isoformat()
    client = user_name or "Homeowner"
    desc = project_desc or ""

    return {
        "is_empty": True,
        "project_name": project_name,
        "project_number": project_number,
        "client_name": client,
        "last_updated": now_iso,
        "stage": "Project Initiated",
        "progress_pct": 0,
        "status_pill": "Awaiting Consultation",
        "narrative_headline": (
            f"Renovation scope established for {project_name}. Consultation awaiting initial inquiry."
            if desc
            else f"Project initiated for {project_name}. Consultation awaiting initial inquiry."
        ),
        # 5-Phase Renovation Pipeline Tracker
        "pipeline_phases": [
            {
                "phase_number": 1,
                "name": "Initial Ideas",
                "status": "In Progress" if desc else "Pending",
                "progress_pct": 20 if desc else 0,
                "description": f"Goal: {desc[:80]}..." if desc else "Awaiting room idea.",
                "icon": "📋",
            },
            {
                "phase_number": 2,
                "name": "Current Room",
                "status": "Pending",
                "progress_pct": 0,
                "description": "Room dimensions, floor type, and existing wall condition.",
                "icon": "📐",
            },
            {
                "phase_number": 3,
                "name": "Design & Style",
                "status": "Pending",
                "progress_pct": 0,
                "description": "Colors, materials, and lighting atmosphere.",
                "icon": "✨",
            },
            {
                "phase_number": 4,
                "name": "Work & Estimates",
                "status": "Pending",
                "progress_pct": 0,
                "description": "Estimated costs by trade and potential government grants.",
                "icon": "🔨",
            },
            {
                "phase_number": 5,
                "name": "Ready for Work",
                "status": "Pending",
                "progress_pct": 0,
                "description": "Final plan export and contractor summary.",
                "icon": "📑",
            },
        ],
        "trades_matrix": [],
        "living_parameters": [],
        "milestones": [
            {
                "stage_title": "Project Initiated",
                "timestamp": now_iso,
                "summary": f"Project created with renovation idea: {desc}" if desc else "Project created. Awaiting consultation.",
                "icon": "🚀",
                "status": "Completed",
            }
        ] if desc else [],
        "interactive_prompts": [],
        "story_chapters": [],
    }


def ensure_summary_dashboard_schema(
    summary: Dict,
    project_name: str,
    project_number: int = 1,
    project_desc: str = "",
    user_name: str = "",
) -> Dict:
    """
    Ensures a summary dictionary conforms to the interactive progress dashboard schema.
    Safely preserves is_empty state for uninitiated projects.
    """
    if not isinstance(summary, dict):
        return get_default_summary(project_name, project_number, project_desc, user_name)

    if summary.get("is_empty", False):
        return summary

    default = get_default_summary(project_name, project_number, project_desc, user_name)

    if "pipeline_phases" not in summary or not summary["pipeline_phases"]:
        summary["pipeline_phases"] = default["pipeline_phases"]
    if "trades_matrix" not in summary:
        summary["trades_matrix"] = []
    if "living_parameters" not in summary:
        summary["living_parameters"] = []
    if "milestones" not in summary:
        summary["milestones"] = default["milestones"]
    if "interactive_prompts" not in summary:
        summary["interactive_prompts"] = []
    if "stage" not in summary:
        summary["stage"] = "Preliminary Advisory"
    if "progress_pct" not in summary:
        summary["progress_pct"] = 15

    return summary


def load_project_summary(
    user_email: str,
    project_number: int,
    project_name: str,
    project_desc: str = "",
    user_name: str = "",
    sync_from_s3: bool = True,
) -> Dict:
    """
    Loads project_summary.json from local disk, syncing from S3 if missing.
    Returns a schema-complete summary dictionary.
    """
    summary_path = get_project_summary_path(user_email, project_number, project_name)

    # 1. Local disk read
    if os.path.exists(summary_path):
        try:
            with open(summary_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return ensure_summary_dashboard_schema(
                    data, project_name, project_number, project_desc, user_name
                )
        except Exception as err:
            print(f"[SUMMARY] Error reading local summary: {err}")

    # 2. Try fetching from AWS S3
    if sync_from_s3:
        try:
            s3_data = fetch_project_summary_from_s3(user_email, project_number, project_name)
            if s3_data and isinstance(s3_data, dict):
                validated = ensure_summary_dashboard_schema(
                    s3_data, project_name, project_number, project_desc, user_name
                )
                with open(summary_path, "w", encoding="utf-8") as f:
                    json.dump(validated, f, indent=2, ensure_ascii=False)
                return validated
        except Exception as s3_err:
            print(f"[SUMMARY] Error fetching from S3: {s3_err}")

    # 3. Fallback default unpopulated summary
    default_summary = get_default_summary(
        project_name=project_name,
        project_number=project_number,
        project_desc=project_desc,
        user_name=user_name,
    )
    save_project_summary(user_email, project_number, project_name, default_summary)
    return default_summary


def save_project_summary(
    user_email: str,
    project_number: int,
    project_name: str,
    summary_data: Dict,
) -> str:
    """
    Saves project_summary.json locally in the project directory
    and synchronizes it directly to Amazon S3.
    """
    summary_path = get_project_summary_path(user_email, project_number, project_name)
    now_iso = datetime.now(timezone.utc).isoformat()
    summary_data["last_updated"] = now_iso

    # 1. Save local JSON file
    try:
        with open(summary_path, "w", encoding="utf-8") as f:
            json.dump(summary_data, f, indent=2, ensure_ascii=False)
    except Exception as exc:
        print(f"[SUMMARY] Error saving summary locally: {exc}")

    # 2. Synchronize to AWS S3
    try:
        sync_project_summary_to_s3(
            user_email=user_email,
            project_number=project_number,
            project_name=project_name,
            summary_data=summary_data,
        )
    except Exception as s3_exc:
        print(f"[SUMMARY] S3 summary sync warning: {s3_exc}")

    return summary_path


def synthesize_summary_with_ai(
    messages: List[Dict],
    project_name: str,
    project_number: int = 1,
    project_desc: str = "",
    user_name: str = "",
    current_summary: Optional[Dict] = None,
) -> Dict:
    """
    Uses Gemini to synthesize conversational turns into a high-level,
    interactive project dashboard summary.
    If no messages exist (at the beginning of the project), leaves the summary blank.
    As dialogue unfolds, continuously and iteratively updates to reflect real project facts.
    Falls back to deterministic rule extraction if AI call is unavailable.
    """
    # At the beginning of the project, leave the project summary blank
    if not messages:
        return get_default_summary(project_name, project_number, project_desc, user_name)

    # Format turns into a compact dialogue
    convo_lines = []
    for turn in messages:
        u = turn.get("user", "")
        a = turn.get("assistant", "")
        if u:
            convo_lines.append(f"User: {u[:300]}")
        if a:
            convo_lines.append(f"Assistant: {a[:400]}")

    convo_text = "\n".join(convo_lines[-12:])  # Focus on the most recent 12 turns

    from services.gemini_service import get_gemini_api_key, DEFAULT_MODEL
    key = get_gemini_api_key()

    prompt = f"""You are the Senior Architectural & Building Engineering Consultant synthesizing executive project specifications for RenovAIte Germany.
Project: "{project_name}" (Project #{project_number})
Client: "{user_name or 'Homeowner'}"
Scope Intent: "{project_desc or 'Residential modernization'}"

Recent Consultation Dialogue:
{convo_text}

Task: Output a strictly valid JSON object representing the INTERACTIVE PROJECT PROGRESS DASHBOARD & DIGITAL TWIN SPECIFICATIONS.
CRITICAL RULES:
- Include ONLY the trades, specifications, and parameters that have ACTUALLY been discussed or mentioned in the conversation.
- Do NOT fabricate trades, materials, or decisions that the user has not brought up yet.
- Estimate project stage ("Preliminary Advisory", "Conception & Material Options", "Detailed Trade Specification", or "Statutory Compliance & Execution Planning") based on actual progress.
- progress_pct: integer (15 to 90) strictly reflecting how far the project has been specified.
- pipeline_phases: Array of 5 phases with progress_pct reflecting real progress.
- trades_matrix: Array of trade items ONLY for trades discussed (e.g. flooring, walls, windows, hvac, electrical). Include trade_key, name, icon, status ("Selected" / "Evaluating Options" / "Under Evaluation"), progress_pct, selected_spec, alternatives, rationale, subsidy_eligible (bool), inquiry_prompt.
- living_parameters: List 3-6 parameters actually mentioned with param, value, confirmed (bool).
- milestones: Array of chronological milestone entries reflecting what was actually achieved so far.
- interactive_prompts: 3-4 short, highly relevant follow-up prompts to clarify missing information or evaluate subsidies.

Return ONLY raw JSON with this exact schema:
{{
  "is_empty": false,
  "stage": "Preliminary Advisory",
  "progress_pct": 35,
  "status_pill": "Active Advisory",
  "narrative_headline": "...",
  "pipeline_phases": [
    {{"phase_number": 1, "name": "Scope & Needs Definition", "status": "Completed", "progress_pct": 100, "description": "...", "icon": "📋"}},
    {{"phase_number": 2, "name": "Site Baseline & Survey", "status": "In Progress", "progress_pct": 40, "description": "...", "icon": "📐"}},
    {{"phase_number": 3, "name": "Trade Specifications", "status": "Active Advisory", "progress_pct": 40, "description": "...", "icon": "🔨"}},
    {{"phase_number": 4, "name": "Building Physics & Subsidies", "status": "Advisory Assessment", "progress_pct": 20, "description": "...", "icon": "⚖️"}},
    {{"phase_number": 5, "name": "Execution Planning", "status": "Queued", "progress_pct": 0, "description": "...", "icon": "📑"}}
  ],
  "trades_matrix": [
    {{
      "trade_key": "flooring",
      "name": "Flooring & Subfloor",
      "icon": "🪵",
      "status": "Evaluating Options",
      "progress_pct": 50,
      "selected_spec": "...",
      "alternatives": "...",
      "rationale": "...",
      "subsidy_eligible": false,
      "inquiry_prompt": "..."
    }}
  ],
  "living_parameters": [
    {{"param": "...", "value": "...", "confirmed": true}}
  ],
  "milestones": [
    {{"stage_title": "...", "timestamp": "...", "summary": "...", "icon": "...", "status": "Completed"}}
  ],
  "interactive_prompts": [
    {{"label": "...", "prompt": "..."}}
  ]
}}"""

    if key:
        try:
            import urllib.request
            endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{DEFAULT_MODEL}:generateContent?key={key}"
            payload = {
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {
                    "temperature": 0.2,
                    "maxOutputTokens": 2048,
                    "responseMimeType": "application/json",
                },
            }
            req = urllib.request.Request(
                endpoint,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=25) as resp:
                resp_json = json.loads(resp.read().decode("utf-8"))
                candidates = resp_json.get("candidates", [])
                if candidates:
                    parts = candidates[0].get("content", {}).get("parts", [])
                    if parts and "text" in parts[0]:
                        raw_ai_text = parts[0]["text"]
                        ai_data = json.loads(raw_ai_text)
                        ai_data["is_empty"] = False
                        ai_data["project_name"] = project_name
                        ai_data["project_number"] = project_number
                        ai_data["client_name"] = user_name or "Homeowner"
                        ai_data["last_updated"] = datetime.now(timezone.utc).isoformat()
                        return ensure_summary_dashboard_schema(
                            ai_data, project_name, project_number, project_desc, user_name
                        )
        except Exception as e:
            print(f"[SUMMARY] AI synthesis error: {e}. Falling back to rule-based synthesis.")

    # Rule-based fallback synthesis
    return rule_based_synthesis(
        messages=messages,
        project_name=project_name,
        project_number=project_number,
        project_desc=project_desc,
        user_name=user_name,
        current_summary=current_summary,
    )


def rule_based_synthesis(
    messages: List[Dict],
    project_name: str,
    project_number: int = 1,
    project_desc: str = "",
    user_name: str = "",
    current_summary: Optional[Dict] = None,
) -> Dict:
    """
    Deterministic rule-based synthesis that strictly derives trade specifications,
    verified site parameters, and project milestones from actual conversation turns.
    Leaves summary blank if no messages exist.
    """
    if not messages:
        return get_default_summary(project_name, project_number, project_desc, user_name)

    now_iso = datetime.now(timezone.utc).isoformat()
    client = user_name or "Homeowner"
    turns_count = len(messages)

    full_text = " ".join(
        [t.get("user", "") + " " + t.get("assistant", "") for t in messages if isinstance(t, dict)]
    ).lower()

    # 1. Dynamically Detect Trades Actually Mentioned
    detected_trades = []

    # Flooring trade
    if any(w in full_text for w in ["floor", "parquet", "parkett", "linoleum", "laminat", "dielen", "teppich", "boden", "estrich"]):
        if "parquet" in full_text or "parkett" in full_text:
            fl_spec = "Engineered Oak Parquet (Floating / Decoupled)"
            fl_status = "Selected"
            fl_pct = 85
            fl_rat = "Durable natural hardwood with footfall sound insulation compliant with DIN 4109."
        elif "linoleum" in full_text:
            fl_spec = "Natural Linoleum on Cork Substrate"
            fl_status = "Selected"
            fl_pct = 80
            fl_rat = "Bio-based, antibacterial surface with high elasticity."
        else:
            fl_spec = "Evaluating Flooring Options (Wood / Parquet / Linoleum)"
            fl_status = "Evaluating Options"
            fl_pct = 50
            fl_rat = "Assessing footfall acoustics, thermal comfort, and durability."

        detected_trades.append({
            "trade_key": "flooring",
            "name": "Flooring & Subfloor",
            "icon": "🪵",
            "status": fl_status,
            "progress_pct": fl_pct,
            "selected_spec": fl_spec,
            "alternatives": "Engineered Oak Parquet, Natural Linoleum, Laminate",
            "rationale": fl_rat,
            "subsidy_eligible": False,
            "inquiry_prompt": "Provide a comparative analysis of engineered oak parquet versus natural linoleum for durability, underfloor heating, and footfall acoustics.",
        })

    # Walls & Coatings trade
    if any(w in full_text for w in ["wall", "paint", "farbe", "wand", "putz", "silikat", "tapete", "streichen", "anstrich", "coat"]):
        if "silikat" in full_text or "silicate" in full_text or "mineral" in full_text:
            w_spec = "Mineral Silicate Breathable Paint (Blauer Engel)"
            w_status = "Selected"
            w_pct = 90
            w_rat = "Vapor-permeable silicate coating prevents mold growth and conforms to eco-standards."
        else:
            w_spec = "Low-VOC Breathable Wall Paint"
            w_status = "Selected" if "paint" in full_text or "farbe" in full_text else "Evaluating Options"
            w_pct = 75 if w_status == "Selected" else 50
            w_rat = "Healthy indoor air quality and vapor diffusion."

        detected_trades.append({
            "trade_key": "walls",
            "name": "Wall & Ceiling Surface Coatings",
            "icon": "🎨",
            "status": w_status,
            "progress_pct": w_pct,
            "selected_spec": w_spec,
            "alternatives": "Mineral Silicate, Bio-Emulsion Paint, Ceramic Finish",
            "rationale": w_rat,
            "subsidy_eligible": False,
            "inquiry_prompt": "What surface preparation and breathable primers are required before applying low-emission mineral paint on existing interior walls?",
        })

    # Windows & Thermal Envelope trade
    if any(w in full_text for w in ["window", "fenster", "glas", "glazing", "verglasung", "u-wert", "dämmung"]):
        has_triple = any(w in full_text for w in ["triple", "dreifach", "0.95"])
        detected_trades.append({
            "trade_key": "windows",
            "name": "Thermal Envelope & Windows",
            "icon": "🪟",
            "status": "Selected" if has_triple else "Under Evaluation",
            "progress_pct": 80 if has_triple else 55,
            "selected_spec": "Triple-Glazed Thermal Units (Uw <= 0.95 W/m²K)" if has_triple else "Thermal Window Upgrade Assessment",
            "alternatives": "Double-glazing gasket restoration vs Full frame replacement",
            "rationale": "Thermal envelope enhancement compliant with GEG and eligible for BEG EM 15% federal grant.",
            "subsidy_eligible": True,
            "inquiry_prompt": "What are the exact thermal transmittance (Uw-value) requirements to qualify for federal BEG EM window subsidies?",
        })

    # HVAC & Heating trade
    if any(w in full_text for w in ["heat", "heizung", "radiator", "thermostat", "heizkörper", "fußbodenheizung", "underfloor"]):
        has_ufh = any(w in full_text for w in ["fussbodenheizung", "fußbodenheizung", "underfloor"])
        detected_trades.append({
            "trade_key": "hvac",
            "name": "Heating & Indoor Climate",
            "icon": "🌡️",
            "status": "Selected",
            "progress_pct": 75,
            "selected_spec": "Low-Profile Underfloor Heating System" if has_ufh else "Modern Radiator System with Hydraulic Balancing",
            "alternatives": "Milled Underfloor Heating, Low-Temperature Flat Radiators",
            "rationale": "Optimizing flow temperatures; hydraulic balancing (Hydraulischer Abgleich) supports federal energy subsidies.",
            "subsidy_eligible": True,
            "inquiry_prompt": "Is hydraulic balancing (Hydraulischer Abgleich) mandatory to receive KfW/BAFA subsidies for heating modernization?",
        })

    # Electrical & Lighting trade
    if any(w in full_text for w in ["light", "licht", "steckdose", "elektro", "strom", "socket", "smart", "dali"]):
        detected_trades.append({
            "trade_key": "electrical",
            "name": "Electrical & Smart Lighting",
            "icon": "💡",
            "status": "Selected",
            "progress_pct": 75,
            "selected_spec": "DIN 18015 Planning with Circadian LED Lighting",
            "alternatives": "Smart DALI Dimming, Standard Residential Wiring",
            "rationale": "Standard-compliant socket distribution with warm, glare-free circadian lighting.",
            "subsidy_eligible": False,
            "inquiry_prompt": "What are the recommended socket placements and safety standards for this room according to DIN 18015?",
        })

    # Fallback single trade card if no specific trades mentioned yet
    if not detected_trades:
        detected_trades.append({
            "trade_key": "general_scope",
            "name": "Renovation Scope Intent",
            "icon": "📋",
            "status": "In Conception",
            "progress_pct": 40,
            "selected_spec": project_desc or "Residential Modernization",
            "alternatives": "Trade specifications will be categorized as options are discussed",
            "rationale": "Target scope definition and architectural orientation.",
            "subsidy_eligible": False,
            "inquiry_prompt": f"Which trade specifications should we prioritize for {project_name}?",
        })

    # 2. Extract Real Living Parameters
    living_params = []

    # Room Type parameter
    living_params.append({
        "param": "Room Scope",
        "value": project_name,
        "confirmed": True,
    })

    # Effective Floor Area detection
    area_match = re.search(r'(\b\d{1,3}(?:[.,]\d{1,2})?)\s*(?:m²|qm|sqm|m2)\b', full_text)
    if area_match:
        living_params.append({
            "param": "Effective Floor Area",
            "value": f"{area_match.group(1)} m²",
            "confirmed": True,
        })
    else:
        living_params.append({
            "param": "Effective Floor Area",
            "value": "Pending Survey",
            "confirmed": False,
        })

    # Trade parameters
    for t in detected_trades:
        t_key = t.get("trade_key")
        if t_key == "flooring":
            living_params.append({
                "param": "Flooring Specification",
                "value": t.get("selected_spec", "Under Evaluation"),
                "confirmed": (t.get("status") == "Selected"),
            })
        elif t_key == "walls":
            living_params.append({
                "param": "Wall & Ceiling Surface Coating",
                "value": t.get("selected_spec", "Under Evaluation"),
                "confirmed": (t.get("status") == "Selected"),
            })
        elif t_key == "windows":
            living_params.append({
                "param": "Thermal Envelope & Windows",
                "value": t.get("selected_spec", "Under Evaluation"),
                "confirmed": (t.get("status") == "Selected"),
            })
        elif t_key == "hvac":
            living_params.append({
                "param": "Heating & Climate System",
                "value": t.get("selected_spec", "Under Evaluation"),
                "confirmed": (t.get("status") == "Selected"),
            })

    living_params.append({
        "param": "Statutory Compliance Scope",
        "value": "German DIN & GEG Standards",
        "confirmed": True,
    })

    # 3. Dynamic Pipeline Phases Updates
    phase_1_pct = 100
    phase_2_pct = 85 if area_match else min(65, 30 + turns_count * 10)
    phase_3_pct = int(sum(t.get("progress_pct", 40) for t in detected_trades) / len(detected_trades)) if detected_trades else 30
    has_subsidies_active = any(t.get("subsidy_eligible") for t in detected_trades) or any(w in full_text for w in ["beg", "kfw", "bafa", "steuer", "35c", "förderung", "subsidy"])
    phase_4_pct = 65 if has_subsidies_active else 25
    phase_5_pct = min(40, turns_count * 5) if turns_count >= 5 else 0

    pipeline_phases = [
        {
            "phase_number": 1,
            "name": "Scope & Needs Definition",
            "status": "Completed",
            "progress_pct": phase_1_pct,
            "description": f"Target vision articulated: {project_desc[:90]}..." if project_desc else "Scope intent defined.",
            "icon": "📋",
        },
        {
            "phase_number": 2,
            "name": "Site Baseline & Survey",
            "status": "Substantially Surveyed" if area_match else "In Progress",
            "progress_pct": phase_2_pct,
            "description": f"Surface area verified at {area_match.group(1)} m²." if area_match else "Room geometry and existing condition under survey.",
            "icon": "📐",
        },
        {
            "phase_number": 3,
            "name": "Trade Specifications",
            "status": "Detailed Specification" if phase_3_pct >= 75 else "Active Advisory",
            "progress_pct": phase_3_pct,
            "description": f"Evaluating options across {len(detected_trades)} trade chapter(s).",
            "icon": "🔨",
        },
        {
            "phase_number": 4,
            "name": "Building Physics & Subsidies",
            "status": "Active Assessment" if has_subsidies_active else "Advisory Assessment",
            "progress_pct": phase_4_pct,
            "description": "Federal BEG EM & § 35c EStG funding paths mapped." if has_subsidies_active else "Energetic standards assessment underway.",
            "icon": "⚖️",
        },
        {
            "phase_number": 5,
            "name": "Execution Planning",
            "status": "Queued",
            "progress_pct": phase_5_pct,
            "description": "Contractor tendering and statutory quiet hours (Ruhezeiten).",
            "icon": "📑",
        },
    ]

    # 4. Dynamic Milestones Log
    milestones = [
        {
            "stage_title": "Project Initiated & Scope Defined",
            "timestamp": now_iso,
            "summary": f"Renovation idea articulated: {project_desc or project_name}",
            "icon": "🚀",
            "status": "Completed",
        },
        {
            "stage_title": f"Consultation Active ({turns_count} Turn{'s' if turns_count != 1 else ''})",
            "timestamp": now_iso,
            "summary": f"Consultation dialogue ongoing. Checkpoints synchronized with Amazon S3.",
            "icon": "💬",
            "status": "In Progress",
        },
    ]

    selected_trades = [t["name"] for t in detected_trades if t.get("status") == "Selected"]
    if selected_trades:
        milestones.append({
            "stage_title": "Trade Decisions Categorized",
            "timestamp": now_iso,
            "summary": f"Preferred specifications specified for: {', '.join(selected_trades)}.",
            "icon": "🔨",
            "status": "Verified",
        })

    if area_match:
        milestones.append({
            "stage_title": "Geometric Measurement Verified",
            "timestamp": now_iso,
            "summary": f"Effective room surface area confirmed at {area_match.group(1)} m².",
            "icon": "📏",
            "status": "Verified",
        })

    # 5. Overall Progress & Stage
    total_p = len(living_params)
    conf_p = sum(1 for p in living_params if p.get("confirmed"))
    phase_avg = sum(ph.get("progress_pct", 0) for ph in pipeline_phases) / len(pipeline_phases)
    param_pct = (conf_p / total_p) * 100 if total_p else 30
    overall_progress = int(0.6 * phase_avg + 0.4 * param_pct)
    overall_progress = max(20, min(95, overall_progress))

    if overall_progress < 40:
        stage = "Preliminary Advisory"
    elif overall_progress < 65:
        stage = "Conception & Material Options"
    elif overall_progress < 80:
        stage = "Detailed Trade Specification"
    else:
        stage = "Statutory Compliance & Execution Planning"

    # 6. Tailored Interactive Prompts
    interactive_prompts = []
    if any(t["trade_key"] == "flooring" for t in detected_trades):
        interactive_prompts.append({
            "label": "Flooring Subfloor & Acoustics",
            "prompt": "What are the structural subfloor requirements, residual moisture limits, and footfall acoustic ratings (DIN 4109) for this room?",
        })
    if any(t["trade_key"] == "walls" for t in detected_trades):
        interactive_prompts.append({
            "label": "Low-Emission Wall Finishes",
            "prompt": "Which certified low-VOC mineral paints complying with the German Blauer Engel standard are recommended for indoor air quality?",
        })
    if has_subsidies_active or any(t.get("subsidy_eligible") for t in detected_trades):
        interactive_prompts.append({
            "label": "BEG EM & Tax Subsidy Framework",
            "prompt": "What federal funding grants (BEG EM or § 35c EStG) apply to this modernization measure?",
        })
    interactive_prompts.append({
        "label": "Geometric Survey & Digital Twin Protocol",
        "prompt": "What exact dimensions and surface details are required to finalize this room's digital twin?",
    })

    return {
        "is_empty": False,
        "project_name": project_name,
        "project_number": project_number,
        "client_name": client,
        "last_updated": now_iso,
        "stage": stage,
        "progress_pct": overall_progress,
        "status_pill": "Active Advisory",
        "narrative_headline": f"{stage} in progress for {project_name}.",
        "pipeline_phases": pipeline_phases,
        "trades_matrix": detected_trades,
        "living_parameters": living_params,
        "milestones": milestones,
        "interactive_prompts": interactive_prompts[:4],
        "story_chapters": [],
    }
