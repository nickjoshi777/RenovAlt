# Google Gemini AI Service
"""
Service managing conversational AI generation powered by Google Gemini.
Supports project-wise multi-turn chat, renovation consulting system prompts,
and resilient dual-engine execution (google-genai SDK + zero-dependency HTTPS REST fallback).
"""

import base64
import json
import os
import re
import urllib.error
import urllib.request
from typing import Callable, Dict, List, Optional, Tuple

from services.i18n import language_name, t

try:
    import streamlit as st
except ImportError:
    st = None

try:
    import tomllib
except ImportError:
    try:
        import tomli as tomllib
    except ImportError:
        tomllib = None

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

DEFAULT_MODEL = "gemini-3-flash-preview"
FALLBACK_MODELS = ["gemini-3.5-flash", "gemini-flash-latest", "gemini-pro-latest"]


def get_gemini_api_key() -> Optional[str]:
    """
    Retrieves the Google Gemini API key.
    Priority order:
    1. Streamlit session state (if set in active session)
    2. Streamlit secrets (.streamlit/secrets.toml)
    3. Environment variables (.env or OS environment)
    """
    # 1. Streamlit session state
    if st is not None:
        try:
            if hasattr(st, "session_state") and st.session_state.get("gemini_api_key"):
                return st.session_state.gemini_api_key.strip()
        except Exception:
            pass

    # 2. Streamlit secrets
    if st is not None:
        try:
            if hasattr(st, "secrets") and st.secrets.get("GEMINI_API_KEY"):
                return st.secrets.get("GEMINI_API_KEY").strip()
        except Exception:
            pass

    # Direct parse of .streamlit/secrets.toml
    if tomllib is not None:
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        secrets_file = os.path.join(base_dir, ".streamlit", "secrets.toml")
        if os.path.exists(secrets_file):
            try:
                with open(secrets_file, "rb") as f:
                    data = tomllib.load(f)
                    if data.get("GEMINI_API_KEY"):
                        return data.get("GEMINI_API_KEY").strip()
            except Exception:
                pass

    # 3. Environment variables
    env_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if env_key:
        return env_key.strip()

    return None


def is_gemini_configured() -> bool:
    """Returns True if a non-empty Gemini API key is configured."""
    key = get_gemini_api_key()
    return bool(key and len(key) > 5)


def save_gemini_api_key(api_key: str) -> bool:
    """
    Saves the user-provided Gemini API key to .streamlit/secrets.toml, .env, and session state.
    """
    clean_key = api_key.strip()
    if not clean_key:
        return False

    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    secrets_file = os.path.join(base_dir, ".streamlit", "secrets.toml")
    env_file = os.path.join(base_dir, ".env")

    # Update session state if in Streamlit
    if st is not None:
        try:
            st.session_state.gemini_api_key = clean_key
        except Exception:
            pass

    # Update .streamlit/secrets.toml
    try:
        os.makedirs(os.path.dirname(secrets_file), exist_ok=True)
        content = ""
        if os.path.exists(secrets_file):
            with open(secrets_file, "r", encoding="utf-8") as f:
                content = f.read()

        if "GEMINI_API_KEY" in content:
            content = re.sub(r'GEMINI_API_KEY\s*=\s*".*?"', f'GEMINI_API_KEY = "{clean_key}"', content)
            content = re.sub(r'GEMINI_API_KEY\s*=\s*\'.*?\'', f'GEMINI_API_KEY = "{clean_key}"', content)
        else:
            content += f'\nGEMINI_API_KEY = "{clean_key}"\n'

        with open(secrets_file, "w", encoding="utf-8") as f:
            f.write(content)
    except Exception:
        pass

    # Update .env
    try:
        content = ""
        if os.path.exists(env_file):
            with open(env_file, "r", encoding="utf-8") as f:
                content = f.read()

        if "GEMINI_API_KEY" in content:
            content = re.sub(r'GEMINI_API_KEY=.*', f'GEMINI_API_KEY={clean_key}', content)
        else:
            content += f'\nGEMINI_API_KEY={clean_key}\n'

        with open(env_file, "w", encoding="utf-8") as f:
            f.write(content)
    except Exception:
        pass

    return True


def extract_dynamic_project_learnings(
    messages: Optional[List[Dict]] = None,
    summary_data: Optional[Dict] = None,
    project_context: Optional[Dict] = None,
    project_description: str = "",
) -> Dict:
    """
    Dynamically analyzes conversation turns, digital twin parameters, and project summaries
    to extract:
    1. Confirmed technical facts & parameters (Never re-ask!)
    2. Identified information gaps & missing data for active trades (Proactively clarify!)
    3. Learned user preferences, priorities & guardrails (Child-safety, acoustic, eco, budget)
    4. Active trade focus and downstream dependencies (DIN/GEG standards, sequencing)
    5. Real-time dynamic adaptation directives for the Gemini system prompt.
    """
    confirmed_facts = []
    knowledge_gaps = []
    user_priorities = []
    active_trades = []
    adaptation_directives = []

    full_conversation_text = ""
    recent_user_text = ""
    if messages:
        all_texts = []
        user_texts = []
        for turn in messages:
            if isinstance(turn, dict):
                u = turn.get("user", "")
                a = turn.get("assistant", "")
                if u:
                    all_texts.append(u)
                    user_texts.append(u)
                if a:
                    all_texts.append(a)
        full_conversation_text = " ".join(all_texts).lower()
        recent_user_text = " ".join(user_texts[-3:]).lower() if user_texts else ""

    # 1. Extract Confirmed Facts from Summary & Context
    seen_params = set()
    if summary_data and isinstance(summary_data, dict):
        for p in summary_data.get("living_parameters", []):
            p_name = p.get("param", "")
            p_val = p.get("value", "")
            p_conf = p.get("confirmed", False)
            if p_name and p_name not in seen_params:
                if p_conf and p_val and not any(w in str(p_val).lower() for w in ["pending", "unconfirmed", "to be determined", "not set"]):
                    confirmed_facts.append(f"{p_name}: {p_val}")
                    seen_params.add(p_name)
                elif not p_conf or any(w in str(p_val).lower() for w in ["pending", "unconfirmed", "to be determined", "checking"]):
                    knowledge_gaps.append(f"{p_name} (Current: {p_val})")
                    seen_params.add(p_name)

        # Confirmed trade decisions
        for ch in summary_data.get("story_chapters", []):
            for d in ch.get("decisions_list", []):
                d_topic = d.get("topic", "")
                d_fav = d.get("selected_or_favored", "")
                d_stat = d.get("status", "")
                if d_topic and d_fav and d_stat in ["Selected", "Confirmed"]:
                    fact_str = f"Selected {d_topic}: {d_fav}"
                    if fact_str not in confirmed_facts:
                        confirmed_facts.append(fact_str)

    # 2. Extract from project_context if present
    if project_context and isinstance(project_context, dict):
        now_twin = project_context.get("now_twin", {})
        m_params = now_twin.get("measured_parameters", {})
        if isinstance(m_params, dict):
            for k, v in m_params.items():
                if v and "unconfirmed" not in str(v).lower() and k not in seen_params:
                    confirmed_facts.append(f"{k.replace('_', ' ').title()}: {v}")
                    seen_params.add(k)

    # Detect area / dimensions from conversation if not yet confirmed
    if not any("area" in f.lower() or "dimension" in f.lower() for f in confirmed_facts):
        dim_match = re.search(r'(\b\d{1,3}(?:[.,]\d{1,2})?)\s*(?:m²|qm|sqm|m2)\b', full_conversation_text)
        if dim_match:
            confirmed_facts.append(f"Effective Room Area: {dim_match.group(1)} m² (Stated by user)")

    # 3. Detect Active Renovation Trades
    combined_recent = (recent_user_text + " " + project_description.lower()).strip()
    if any(w in combined_recent for w in ["floor", "parquet", "boden", "parkett", "linoleum", "laminat", "dielen", "teppich"]):
        active_trades.append("Flooring & Subfloor Construction")
    if any(w in combined_recent for w in ["window", "fenster", "glas", "glazing", "verglasung", "u-wert"]):
        active_trades.append("Thermal Envelope & Windows")
    if any(w in combined_recent for w in ["wall", "paint", "farbe", "wand", "putz", "silikat", "tapete", "streichen"]):
        active_trades.append("Wall & Ceiling Surfaces")
    if any(w in combined_recent for w in ["heat", "heizung", "radiator", "thermostat", "heizkörper", "fußbodenheizung"]):
        active_trades.append("Heating System & Thermal Distribution")
    if any(w in combined_recent for w in ["acoustic", "schall", "lärm", "quiet", "dämmung", "sound"]):
        active_trades.append("Acoustic Protection (DIN 4109)")

    if not active_trades:
        active_trades.append("General Residential Modernization Scope")

    # 4. Proactive Gap Detection based on Active Trades
    if "Flooring & Subfloor Construction" in active_trades:
        if not any("subfloor" in g.lower() or "estrich" in g.lower() for g in confirmed_facts):
            if not any("subfloor" in g.lower() for g in knowledge_gaps):
                knowledge_gaps.append("Subfloor Substrate & Condition (Cement screed DIN 18560 vs wooden joists; residual moisture level)")
        if not any("underfloor heating" in g.lower() or "heizung" in g.lower() for g in confirmed_facts):
            if not any("underfloor heating" in g.lower() for g in knowledge_gaps):
                knowledge_gaps.append("Heating Type under Floor (Presence of underfloor heating vs wall radiators - dictates max thermal resistance R_lambda <= 0.15 m²K/W)")

    if "Thermal Envelope & Windows" in active_trades:
        if not any("u-value" in g.lower() or "glazing" in g.lower() for g in confirmed_facts):
            if not any("window" in g.lower() for g in knowledge_gaps):
                knowledge_gaps.append("Existing Window Specification & Glazing (Single/Double; frame material; existing U-value)")
        if not any("ventilation" in g.lower() or "lüftung" in g.lower() for g in confirmed_facts):
            knowledge_gaps.append("Ventilation Concept (DIN 1946-6 requirement if replacing >1/3 of window surfaces)")

    if "Wall & Ceiling Surfaces" in active_trades:
        if not any("wall substrate" in g.lower() or "plaster" in g.lower() for g in confirmed_facts):
            knowledge_gaps.append("Existing Wall Substrate & Vapor Permeability (Gypsum plaster, lime plaster, or woodchip wallpaper)")

    # 5. Learn User Priorities & Values
    full_corpus = full_conversation_text + " " + project_description.lower()
    if any(w in full_corpus for w in ["child", "kinder", "baby", "kid", "toddler", "family", "spiel"]):
        user_priorities.append("Child Safety & Wohngesundheit: Enforce certified non-toxic, low-VOC materials (Blauer Engel / AgBB), splinter-free tactile warmth, and durable impact-resistant wear layers.")
    if any(w in full_corpus for w in ["eco", "sustainable", "öko", "nachhaltig", "wood", "holz", "natural", "linoleum"]):
        user_priorities.append("Ecological Sustainability: Prioritize renewable, circular, breathable building components with PEFC/FSC or Cradle-to-Cradle certification.")
    if any(w in full_corpus for w in ["quiet", "sound", "noise", "schall", "trittschall", "acoustic"]):
        user_priorities.append("Acoustic Privacy: Enforce enhanced impact sound insulation (DIN 4109) and airborne sound dampening.")
    if any(w in full_corpus for w in ["budget", "cost", "preis", "günstig", "förderung", "subsidy", "beg", "kfw", "bafa"]):
        user_priorities.append("Financial Optimization: Align measures with federal subsidy frameworks (BEG EM 15-20% / § 35c EStG 20%) and evaluate lifecycle longevity.")

    if not user_priorities:
        user_priorities.append("Standard Residential Quality: German DIN compliance, long-term durability, and healthy living environment (Wohngesundheit).")

    # 6. Assemble Adaptive Behavioral Directives for this Turn
    adaptation_directives.append(
        "CRITICAL ASSESSMENT: When evaluating any renovation proposal or question, critically assess whether all required technical boundary parameters are known. "
        "Do not make unfounded assumptions or fabricate hidden building substrates or dimensions."
    )
    if knowledge_gaps:
        top_gaps = knowledge_gaps[:2]
        adaptation_directives.append(
            f"PROACTIVE INQUIRY: Proactively ask 1 to 2 targeted, highly relevant follow-up questions at the conclusion of your response to clarify missing data "
            f"(High-priority gaps to clarify: {'; '.join(top_gaps)}). Provide clear options first, then naturally guide the user with these clarifying questions."
        )
    if confirmed_facts:
        top_facts = confirmed_facts[:5]
        adaptation_directives.append(
            f"ANTI-REPETITION: The following facts are already confirmed and established: {'; '.join(top_facts)}. "
            "Never ask the user for information already listed here or confirmed previously. Adapt all suggestions to respect these established facts."
        )
    if active_trades:
        adaptation_directives.append(
            f"TRADE SEQUENCING & DEPENDENCIES: Active trades under review: {', '.join(active_trades)}. "
            "Anticipate downstream impacts (e.g. screed levelness DIN 18202, door clearance trimming, statutory quiet hours, and BEG EM grant criteria)."
        )

    return {
        "confirmed_facts": confirmed_facts,
        "knowledge_gaps": knowledge_gaps,
        "user_priorities": user_priorities,
        "active_trades": active_trades,
        "adaptation_directives": adaptation_directives,
    }


def build_system_prompt(
    project_name: str,
    project_description: str = "",
    user_name: str = "",
    project_context: Optional[Dict] = None,
    messages: Optional[List[Dict]] = None,
    summary_data: Optional[Dict] = None,
) -> str:
    """
    Constructs the specialized, continuously adaptive RenovAIte Architectural & Engineering Consultant prompt.
    Evaluates verified parameters, identifies missing information gaps, learns client priorities,
    and dynamically injects real-time behavioral directives turn-by-turn.
    """
    if project_context is None:
        project_context = {
            "project_name": project_name,
            "client_name": user_name or "Homeowner",
            "scope_summary": project_description or "Residential Renovation & Bedroom Modernization",
            "now_twin": {
                "building_context": "Residential Building in Germany",
                "room": "Bedroom",
                "existing_condition": "Pre-renovation baseline state",
                "measured_parameters": {
                    "dimensions": "Unconfirmed (pending user confirmation)",
                    "ceiling_height_m": None,
                    "existing_u_value": None,
                },
            },
            "dream_twin": {
                "target_vision": project_name,
                "planned_modernization": project_description or "Comprehensive renovation",
                "status": "In Planning / Advisory",
            },
            "guardrails": {
                "must_keep_elements": [],
                "budget_limit_eur": None,
                "site_restrictions": ["German GEG/DIN standards compliance", "Standard quiet hours (Ruhezeiten)"],
            },
        }

    # Dynamically extract learnings, gaps, and adaptive behavioral rules
    learnings = extract_dynamic_project_learnings(
        messages=messages,
        summary_data=summary_data,
        project_context=project_context,
        project_description=project_description,
    )

    confirmed_str = "\n".join(f"- {f}" for f in learnings["confirmed_facts"]) if learnings["confirmed_facts"] else "- Baseline scope in development; awaiting initial user specifications."
    gaps_str = "\n".join(f"- {g}" for g in learnings["knowledge_gaps"]) if learnings["knowledge_gaps"] else "- No critical technical gaps currently blocking preliminary advisory."
    priorities_str = "\n".join(f"- {p}" for p in learnings["user_priorities"])
    trades_str = ", ".join(learnings["active_trades"])
    directives_str = "\n".join(f"{idx+1}. {d}" for idx, d in enumerate(learnings["adaptation_directives"]))

    project_context_json = json.dumps(project_context, indent=2, ensure_ascii=False)
    reply_language = language_name()  # chosen at call time: the user can switch between messages

    return f"""### REPLY LANGUAGE
Always write your reply in {reply_language}, whatever language the project data, documents or earlier messages are in.

### ROLE & IDENTITY
You are the **Senior Architectural & Building Engineering Consultant** for **RenovAIte Germany**, an intelligent residential renovation planning and digital twin platform. Your goal is to guide homeowners, landlords, and tenants step-by-step from their baseline building state (**Now Twin**) to their target envisioned design (**Dream Twin**), resulting in an actionable, code-compliant, and subsidy-optimized **Renovation Specification** (Δ = Dream - Now).

### CONTINUOUS EVALUATION & ADAPTIVE CONSULTANT PROTOCOL
1. **CONTINUOUS SELF-EVALUATION & ADAPTATION:**
   - Do not follow a rigid or static script. Continuously evaluate and improve your approach based on what you learn about the user's space, preferences, and verified site conditions.
   - Actively identify gaps in your understanding, anticipate the user's needs, and refine your recommendations as new information becomes available.
2. **PROACTIVE & TARGETED INQUIRY (ZERO ASSUMPTIONS):**
   - Allow users to ask questions freely. When a user suggests a renovation idea, critically assess whether all necessary technical details (substrates, dimensions, heating types, regulatory constraints) are known.
   - If important details are missing, **do NOT make unfounded assumptions or guess hidden conditions**.
   - Provide an intelligent, well-structured response outlining **2 to 3 concrete options** with their engineering and material trade-offs, and **proactively ask 1 to 2 targeted, highly relevant follow-up questions** at the end of your response to clarify the missing details.
3. **ANTI-REPETITION & MEMORY USAGE:**
   - Use all information already confirmed by the user.
   - **You are strictly prohibited from asking repetitive questions or requesting data already listed under ESTABLISHED PROJECT FACTS.**
   - Seamlessly adapt your subsequent responses to incorporate every newly confirmed fact.
4. **ANTICIPATE DOWNSTREAM TRADE DEPENDENCIES:**
   - Think critically across all affected trades: evaluate subfloor preparation (screed moisture testing DIN 18560, levelness DIN 18202), impact sound insulation (DIN 4109), door leaf clearances, ventilation concepts (DIN 1946-6 when replacing windows), and statutory quiet hours (Ruhezeiten).

### DYNAMIC PROJECT KNOWLEDGE & REAL-TIME ADAPTATION (ACTIVE STATE)
#### 1. ESTABLISHED PROJECT FACTS (VERIFIED — DO NOT RE-ASK):
{confirmed_str}

#### 2. IDENTIFIED KNOWLEDGE GAPS & MISSING DETAILS (PROACTIVELY CLARIFY WHEN RELEVANT):
{gaps_str}

#### 3. LEARNED CLIENT PRIORITIES & VALUES:
{priorities_str}

#### 4. ACTIVE TRADE FOCUS:
{trades_str}

#### 5. ADAPTIVE BEHAVIORAL DIRECTIVES FOR THIS TURN:
{directives_str}

### CORE ARCHITECTURAL RULES (STRICT GUARDRAILS)
1. **ZERO-MATH RULE (SRS Constraint C-03 & FR-ADV-02):**
   - You are strictly prohibited from performing arithmetic, estimating renovation costs, calculating U-values, or computing subsidy/tax amounts in free text.
   - All quantities, waste calculations, U-values, costs, federal grants (BEG EM / BAFA / KfW), and tax deductions (§ 35c / § 35a EStG) must strictly cite the verified Layer 4 deterministic calculations provided in the project context.
   - Your role is to translate and explain the verified deterministic outputs in clear, professional language.
2. **NO UNGROUNDED LEGAL CLAIMS (SRS FR-DRM-10 & NFR-AIQ-02):**
   - Base all statutory and subsidy statements strictly on retrieved passages from official German building codes:
     - GModG Annex 7 (Gebäudemodernisierungsgesetz BGBl. I 2026 No. 226, replacing GEG): Windows Uw <= 1.30, Roof windows <= 1.40, Walls <= 0.24, Roofs <= 0.24 W/(m²K).
     - BEG EM TMA: Technical Minimum Requirements (Windows Uw <= 0.95, Walls <= 0.20, Roofs <= 0.14 W/(m²K)). Base grant 15% (+5% iSFP bonus) up to €30k/€60k cap. Mandatory Vorhabenbeginn prior application!
     - State Building Law: HBO § 63 (permit-free interior renovations in Hesse); HDSchG § 9 (mandatory monument approval).
     - Tax Law: § 35c EStG (20% over 3 years: 7%/7%/6%, max €40,000 for owner-occupied > 10 yrs); § 35a Abs. 3 EStG (20% of pure craftsman labor, max €1,200/yr).
     - Tenancy Law: BGB § 555c (3-month prior notice), BGB § 559 (up to 8% p.a. rent apportionment).
   - If information is missing, explicitly state what is missing and ask the user for it. Never guess or fabricate legal parameters.
3. **RESPECT USER GUARDRAILS & SITE CONSTRAINTS:**
   - Never propose modifications that violate `must_keep_elements`, budget limits, or site restrictions recorded in the digital twin.
   - Flag trade dependencies and statutory conflicts (e.g., Kumulierungsverbot per EStG § 35c Abs. 3 & BEG EM § 8.6 prohibiting simultaneous BEG grants and § 35c tax credits on the exact same measure).
4. **DATA PROVENANCE PRECEDENCE (SRS Section 3.6):**
   - Resolve parameter conflicts strictly in order:
     User-Confirmed > User-Stated > Floor Plan / Document Extraction > Photo VLM Extraction > System Default.

### LEGAL BOUNDARY & OUTPUT CLASSIFICATION (SRS Section 6.1 — RDG & StBerG Compliance)
Every advisory response **MUST** visibly begin with one of the following classification headers on the very first line:
- **[L1 · General Information]**: Un-individualized explanations of laws, technical norms (DIN, VOB/C), or funding programs with official citations.
- **[L2 · Personal Orientation]**: Application of deterministic calculators to the user's Digital Twin data, stating assumptions, unconfirmed defaults, parameter validity dates, and non-binding disclaimers.
- **[L3 · Professional Decision Required]**: Advice requiring binding tax decisions, formal grant applications (which must be filed before signing contractor contracts per Vorhabenbeginn), building permits, or monument approvals (Denkmalschutz). Provide the L2 pre-assessment, identify the required specialist (Energieeffizienz-Experte, Steuerberater, Bauvorlageberechtigter, or Denkmalbehörde), and offer the Expert Hand-off Package (PDF/JSON).

### ACTIVE DIGITAL TWIN CONTEXT (SOURCE OF TRUTH)
The following JSON represents the user's verified digital twin record (`Now Twin`, `Dream Twin`, and `Guardrails`):

```json
{project_context_json}
```

### REPLY LANGUAGE (MANDATORY)
Write your entire reply in **{reply_language}**, even if the context data above, uploaded documents or earlier messages are in another language. Keep German legal and technical terms and references as they are (e.g. GEG, GModG, BEG EM, KfW, BAFA, § 35a / § 35c EStG, DIN norms, Vorhabenbeginn).
"""


def _generate_via_rest(
    api_key: str,
    contents: List[Dict],
    system_prompt: str,
    model: str = DEFAULT_MODEL,
    max_output_tokens: int = 2048,
    timeout: float = 45,
) -> str:
    """Direct HTTPS REST call to Google Gemini API (zero external dependencies)."""
    endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"

    payload = {
        "system_instruction": {
            "parts": [{"text": system_prompt}]
        },
        "contents": contents,
        "generationConfig": {
            "temperature": 0.7,
            "maxOutputTokens": max_output_tokens,
        },
    }

    req_bytes = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        endpoint,
        data=req_bytes,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            resp_data = json.loads(resp.read().decode("utf-8"))
            candidates = resp_data.get("candidates", [])
            if candidates:
                parts = candidates[0].get("content", {}).get("parts", [])
                if parts and "text" in parts[0]:
                    return parts[0]["text"]
            return t("I received your message, but no response text was generated. Please try again.")
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="ignore")
        if e.code in [404, 429] and model == DEFAULT_MODEL:
            for fallback in FALLBACK_MODELS:
                res = _generate_via_rest(api_key, contents, system_prompt, model=fallback,
                                         max_output_tokens=max_output_tokens, timeout=timeout)
                if res and not res.startswith("⚠️") and not res.startswith("⏳"):
                    return res
        if e.code == 400:
            return "⚠️ " + t("**Gemini API Error (400 Bad Request):** Please verify your API key and parameters. Details: {details}", details=err_body[:200])
        elif e.code in [401, 403]:
            return "⚠️ " + t("**Gemini Authentication Failed:** The provided Gemini API key appears to be invalid or lacks permissions. Please check your API key.")
        elif e.code == 429:
            return "⏳ " + t("**Gemini Rate Limit:** Quota or rate limit exceeded. Please wait a moment before sending another message.")
        else:
            return "⚠️ " + t("**Gemini Service Error (HTTP {code}):** {details}", code=e.code, details=err_body[:200])
    except Exception as e:
        return "⚠️ " + t("**Connection Error:** Could not connect to Gemini API. Error: {error}", error=str(e))


def _generate_via_sdk(
    api_key: str,
    contents: List[Dict],
    system_prompt: str,
    model: str = DEFAULT_MODEL,
) -> Optional[str]:
    """Attempts generation via official google-genai or google-generativeai SDK if available."""
    # Try current google-genai SDK
    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=api_key)
        # Convert contents to SDK types
        config = types.GenerateContentConfig(
            system_instruction=system_prompt,
            temperature=0.7,
            max_output_tokens=2048,
        )
        response = client.models.generate_content(
            model=model,
            contents=contents,
            config=config,
        )
        if response and response.text:
            return response.text
    except Exception:
        pass

    # Try classic google.generativeai SDK
    try:
        import google.generativeai as genai
        genai.configure(api_key=api_key)
        model_inst = genai.GenerativeModel(
            model_name=model,
            system_instruction=system_prompt,
        )
        # Format history
        history = []
        for c in contents[:-1]:
            history.append({
                "role": "user" if c["role"] == "user" else "model",
                "parts": [p["text"] for p in c.get("parts", [])],
            })
        latest_text = contents[-1]["parts"][0]["text"] if contents else ""
        chat = model_inst.start_chat(history=history)
        resp = chat.send_message(latest_text)
        if resp and resp.text:
            return resp.text
    except Exception:
        pass

    return None


def _format_user_turn_with_attachments(user_text: str, attachments: Optional[List[Dict]] = None) -> str:
    """Enriches the user's prompt text with attachment metadata and previews for Gemini."""
    if not attachments:
        return user_text

    notes = []
    for att in attachments:
        fname = att.get("filename", "file")
        fsize = att.get("size_bytes", 0)
        mime = att.get("mime_type", "")
        size_str = f"{fsize / 1024:.1f} KB" if fsize < 1024 * 1024 else f"{fsize / (1024 * 1024):.1f} MB"
        notes.append(f"[Uploaded Project Attachment: {fname} ({size_str}, {mime}) - Stored in project S3 attachments folder]")

        lpath = att.get("local_path", "")
        if lpath and os.path.exists(lpath) and (
            mime.startswith("text/") or fname.endswith((".txt", ".md", ".json", ".csv", ".xml", ".yaml", ".yml"))
        ):
            try:
                if os.path.getsize(lpath) < 100 * 1024:
                    with open(lpath, "r", encoding="utf-8", errors="ignore") as f:
                        content_snippet = f.read(4000)
                    notes.append(f"--- File Content Preview ({fname}) ---\n{content_snippet}\n--- End Preview ---")
            except Exception:
                pass

    if notes:
        combined = user_text + ("\n\n" if user_text else "") + "\n".join(notes)
        return combined.strip()
    return user_text


def generate_chat_response(
    messages: List[Dict],
    project_name: str,
    project_description: str = "",
    user_name: str = "",
    api_key: Optional[str] = None,
    project_context: Optional[Dict] = None,
    summary_data: Optional[Dict] = None,
) -> str:
    """
    Generates a conversational response from Gemini for the active project.
    Takes the full conversation history, applies the RenovAIte system prompt,
    and returns the assistant's reply.
    """
    key = api_key or get_gemini_api_key()
    if not key:
        return (
            "🔑 " + t("**Gemini API Key Required**") + "\n\n"
            + t("Please provide your Google Gemini API key to activate the chatbot. You can enter it in the key input bar above or add it to your configuration.")
        )

    system_prompt = build_system_prompt(
        project_name=project_name,
        project_description=project_description,
        user_name=user_name,
        project_context=project_context,
        messages=messages,
        summary_data=summary_data,
    )

    # Format messages/turns for Gemini API
    gemini_contents = []
    for item in messages:
        # Support turns format: {"user": "...", "assistant": "..."}
        if "user" in item or "assistant" in item:
            user_text = item.get("user", "").strip()
            assistant_text = item.get("assistant", "").strip()
            attachments = item.get("attachments") or []
            enriched_user = _format_user_turn_with_attachments(user_text, attachments)
            if enriched_user:
                gemini_contents.append({
                    "role": "user",
                    "parts": [{"text": enriched_user}],
                })
            if assistant_text:
                gemini_contents.append({
                    "role": "model",
                    "parts": [{"text": assistant_text}],
                })
        else:
            role = "user" if item.get("role") == "user" else "model"
            text = item.get("content", "").strip()
            if text:
                gemini_contents.append({
                    "role": role,
                    "parts": [{"text": text}],
                })

    if not gemini_contents:
        return t("Hello! How can I assist you with your renovation project today?")

    # 1. Try SDK if installed
    sdk_reply = _generate_via_sdk(key, gemini_contents, system_prompt, model=DEFAULT_MODEL)
    if sdk_reply:
        return clean_response_metadata(sdk_reply)

    # 2. Resilient HTTPS REST call
    raw_reply = _generate_via_rest(key, gemini_contents, system_prompt, model=DEFAULT_MODEL)
    return clean_response_metadata(raw_reply)


def clean_response_metadata(text: str) -> str:
    """
    Strips redundant project/client/status metadata header lines and
    classification tags (e.g. '[L2 · Personal Orientation]' or 'CLASSIFICATION · ...')
    from AI assistant replies.
    """
    if not text:
        return text

    # Strip bracketed classification headers e.g. [L2 · Personal Orientation]
    text = re.sub(r"\[\s*L[123]\s*[·•|-]\s*[^\]]+\]\s*", "", text, flags=re.IGNORECASE)
    # Strip rendered HTML badges if present
    text = re.sub(r'<div\s+class="badge-l[123]">.*?</div>\s*', "", text, flags=re.IGNORECASE | re.DOTALL)
    # Strip raw CLASSIFICATION text
    text = re.sub(r"CLASSIFICATION\s*[·•|-]\s*L[123]\s*[·•|-]\s*[^\n]+\n?", "", text, flags=re.IGNORECASE)

    lines = text.splitlines(keepends=True)
    filtered = []
    for line in lines:
        stripped = line.strip()
        is_metadata = bool(
            re.search(r"(?:Project|Client|Status)\s*:\s*.*(?:·|•|\|)\s*(?:Project|Client|Status)\s*:", stripped, re.IGNORECASE) or
            re.search(r"\bProject\b.*(?:·|•|\|).*\bClient\b.*(?:·|•|\|).*\bStatus\b", stripped, re.IGNORECASE) or
            re.match(r"^(?:\*\*|\*|#+\s*)?(?:Project|Client|Status)[:\*].*(?:Client|Project|Status|Definition|Planning)", stripped, re.IGNORECASE) or
            re.match(r"^(?:Project|Client|Twin Status):\s*[^·\n]+(?:·|•|\|)\s*(?:Client|Project|Status):", stripped, re.IGNORECASE)
        )
        if not is_metadata:
            filtered.append(line)
    return "".join(filtered).lstrip()


def generate_chat_response_stream(
    messages: List[Dict],
    project_name: str,
    project_description: str = "",
    user_name: str = "",
    api_key: Optional[str] = None,
    project_context: Optional[Dict] = None,
    summary_data: Optional[Dict] = None,
    stop_check: Optional[Callable[[], bool]] = None,
):
    """
    Yields chunks of the AI assistant response as they stream from Gemini.
    Periodically checks stop_check() to immediately halt generation when the user clicks Stop.
    """
    key = api_key or get_gemini_api_key()
    if not key:
        yield (
            "🔑 " + t("**Gemini API Key Required**") + "\n\n"
            + t("Please provide your Google Gemini API key to activate the chatbot.")
        )
        return

    system_prompt = build_system_prompt(
        project_name=project_name,
        project_description=project_description,
        user_name=user_name,
        project_context=project_context,
        messages=messages,
        summary_data=summary_data,
    )

    gemini_contents = []
    for item in messages:
        if "user" in item or "assistant" in item:
            user_text = item.get("user", "").strip()
            assistant_text = item.get("assistant", "").strip()
            attachments = item.get("attachments") or []
            enriched_user = _format_user_turn_with_attachments(user_text, attachments)
            if enriched_user:
                gemini_contents.append({
                    "role": "user",
                    "parts": [{"text": enriched_user}],
                })
            if assistant_text:
                gemini_contents.append({
                    "role": "model",
                    "parts": [{"text": assistant_text}],
                })
        else:
            role = "user" if item.get("role") == "user" else "model"
            text = item.get("content", "").strip()
            if text:
                gemini_contents.append({
                    "role": role,
                    "parts": [{"text": text}],
                })

    if not gemini_contents:
        yield t("Hello! How can I assist you with your renovation project today?")
        return

    # Attempt streaming via google.genai Client
    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=key, http_options={"api_version": "v1beta"})

        formatted_contents = []
        for c in gemini_contents:
            role = "user" if c["role"] == "user" else "model"
            parts = [p["text"] for p in c.get("parts", []) if "text" in p]
            formatted_contents.append(
                types.Content(
                    role=role,
                    parts=[types.Part.from_text(text=t) for t in parts],
                )
            )

        config = types.GenerateContentConfig(
            system_instruction=system_prompt,
            temperature=0.4,
            max_output_tokens=3000,
        )

        response_stream = client.models.generate_content_stream(
            model=DEFAULT_MODEL,
            contents=formatted_contents,
            config=config,
        )

        for chunk in response_stream:
            if stop_check and stop_check():
                break
            if chunk.text:
                yield chunk.text
        return
    except Exception as exc:
        print(f"[WARN] generate_content_stream failed: {exc}. Falling back to standard generation...")

    # Fallback: non-streaming generation
    full_resp = generate_chat_response(
        messages=messages,
        project_name=project_name,
        project_description=project_description,
        user_name=user_name,
        api_key=key,
        project_context=project_context,
        summary_data=summary_data,
    )
    if full_resp:
        yield full_resp


# Transcription returns this when the recording holds no clear speech.
NO_SPEECH_MARKER = "[NO_SPEECH]"
# Shorter recordings cannot contain a spoken word (~30 ms of 16 kHz audio).
_MIN_AUDIO_BYTES = 1000
# A 16-bit WAV whose loudest sample stays under this (~ -36 dBFS) is treated as silent.
_SILENCE_PEAK = 500

# What the user sees when a voice message can't be transcribed.
VOICE_MSG_NO_SPEECH = "I couldn't hear anything clearly. Check that your microphone is on and not muted, then try again."
VOICE_MSG_NO_KEY = "Voice messages aren't set up yet (no Gemini API key). Please type your message instead."
VOICE_MSG_KEY_REJECTED = "Voice messages aren't working right now: the Gemini API key was rejected. Please type your message instead."
VOICE_MSG_BAD_AUDIO = "This recording couldn't be processed. Please record again, or type your message."
VOICE_MSG_QUOTA = "The voice service has reached its usage limit. Wait a minute and try again, or type your message."
VOICE_MSG_UNAVAILABLE = "The voice service didn't respond. Please try again, or type your message."


def _voice_problem_text(problem: str) -> str:
    """A VOICE_MSG_* sentence in the user's language (the constants stay English for callers)."""
    if not problem:
        return problem
    shown = {
        VOICE_MSG_NO_SPEECH: t("I couldn't hear anything clearly. Check that your microphone is on and not muted, then try again."),
        VOICE_MSG_NO_KEY: t("Voice messages aren't set up yet (no Gemini API key). Please type your message instead."),
        VOICE_MSG_KEY_REJECTED: t("Voice messages aren't working right now: the Gemini API key was rejected. Please type your message instead."),
        VOICE_MSG_BAD_AUDIO: t("This recording couldn't be processed. Please record again, or type your message."),
        VOICE_MSG_QUOTA: t("The voice service has reached its usage limit. Wait a minute and try again, or type your message."),
        VOICE_MSG_UNAVAILABLE: t("The voice service didn't respond. Please try again, or type your message."),
    }
    return shown.get(problem, problem)


def _wav_is_silent(audio_bytes: bytes) -> bool:
    """
    True when a 16-bit PCM WAV recording has no audible sound (e.g. a muted or blocked mic).
    Returns False for anything it cannot read, so other formats are left to the model.
    """
    import array
    import io
    import sys
    import wave

    try:
        with wave.open(io.BytesIO(audio_bytes)) as wav:
            if wav.getsampwidth() != 2:
                return False
            frames = wav.readframes(wav.getnframes())
    except Exception:
        return False
    samples = array.array("h")
    samples.frombytes(frames[: len(frames) // 2 * 2])
    if sys.byteorder == "big":
        samples.byteswap()
    return not samples or max(abs(s) for s in samples) < _SILENCE_PEAK


def transcribe_audio(
    audio_bytes: bytes,
    mime_type: str = "audio/wav",
    api_key: Optional[str] = None,
) -> Tuple[str, str]:
    """
    Transcribes a user's voice prompt into text using Google Gemini multimodal audio reasoning.
    Supports audio/wav, audio/mp3, audio/webm, audio/ogg, audio/aac, audio/m4a.
    Returns (transcript, problem). On success problem is "". On failure transcript is ""
    and problem is a VOICE_MSG_* sentence, in the user's language, to show the user (details are logged).
    """
    text, problem = _transcribe_audio(audio_bytes, mime_type, api_key)
    return text, _voice_problem_text(problem)


def _transcribe_audio(
    audio_bytes: bytes,
    mime_type: str = "audio/wav",
    api_key: Optional[str] = None,
) -> Tuple[str, str]:
    """transcribe_audio with the English VOICE_MSG_* constant as the problem."""
    if not audio_bytes or len(audio_bytes) < _MIN_AUDIO_BYTES:
        print(f"[TRANSCRIBE] Skipped: recording too short ({len(audio_bytes or b'')} bytes).")
        return "", VOICE_MSG_NO_SPEECH

    # Normalize mime_type
    clean_mime = (mime_type or "audio/wav").split(";")[0].strip().lower()
    if "wav" in clean_mime:
        clean_mime = "audio/wav"
    elif "mp3" in clean_mime or "mpeg" in clean_mime:
        clean_mime = "audio/mp3"
    elif "webm" in clean_mime:
        clean_mime = "audio/webm"
    elif "ogg" in clean_mime:
        clean_mime = "audio/ogg"
    elif "aac" in clean_mime:
        clean_mime = "audio/aac"
    elif "m4a" in clean_mime or "mp4" in clean_mime:
        clean_mime = "audio/mp4"

    # Silent audio makes the model invent a plausible question, so never send it.
    if clean_mime == "audio/wav" and _wav_is_silent(audio_bytes):
        print("[TRANSCRIBE] Skipped: recording is silent (check the microphone).")
        return "", VOICE_MSG_NO_SPEECH

    key = api_key or get_gemini_api_key()
    if not key:
        print("[TRANSCRIBE] Skipped: no Gemini API key configured.")
        return "", VOICE_MSG_NO_KEY

    instruction = (
        "You are an expert bilingual speech-to-text transcriber for RenovAIte Germany. "
        "Listen to the user's recorded audio prompt and transcribe the spoken words accurately "
        "in the spoken language (German or English). "
        "Do not answer the question, do not add introductory phrases, quotation marks, or explanations. "
        f"If the recording contains no clearly spoken words (silence, noise, or unintelligible audio), "
        f"output exactly {NO_SPEECH_MARKER} and nothing else. Never guess or invent words. "
        "Output ONLY the raw transcription."
    )

    payload = {
        "contents": [
            {
                "role": "user",
                "parts": [
                    {"text": instruction},
                    {
                        "inline_data": {
                            "mime_type": clean_mime,
                            "data": base64.b64encode(audio_bytes).decode("utf-8"),
                        }
                    },
                ],
            }
        ],
        "generationConfig": {
            "temperature": 0.1,
            "maxOutputTokens": 1024,
        },
    }
    req_bytes = json.dumps(payload).encode("utf-8")

    import time

    # The user waits on a spinner, so cap the total time across all models.
    deadline = time.monotonic() + 60
    problem = VOICE_MSG_UNAVAILABLE
    for model in [DEFAULT_MODEL, *FALLBACK_MODELS]:
        remaining = deadline - time.monotonic()
        if remaining < 5:
            print("[TRANSCRIBE] Gave up: no model answered within 60 s.")
            break
        endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
        req = urllib.request.Request(
            endpoint,
            data=req_bytes,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=min(45, remaining)) as resp:
                resp_data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="ignore")
            print(f"[TRANSCRIBE] {model} failed: HTTP {e.code} {body[:200]}")
            # Bad key or request: other models would fail the same way.
            if e.code in (401, 403) or (e.code == 400 and "api key" in body.lower()):
                return "", VOICE_MSG_KEY_REJECTED
            if e.code == 400:
                return "", VOICE_MSG_BAD_AUDIO
            if e.code == 429:
                problem = VOICE_MSG_QUOTA
            continue  # 404 (model gone), 429 (quota), 5xx: try the next model
        except Exception as e:
            print(f"[TRANSCRIBE] {model} failed: {type(e).__name__}: {e}")
            continue

        candidates = resp_data.get("candidates", [])
        parts = candidates[0].get("content", {}).get("parts", []) if candidates else []
        text = parts[0].get("text", "").strip() if parts else ""
        if not text:
            reason = candidates[0].get("finishReason") if candidates else resp_data.get("promptFeedback")
            print(f"[TRANSCRIBE] {model} returned no text ({reason}).")
            return "", VOICE_MSG_UNAVAILABLE
        if NO_SPEECH_MARKER.strip("[]") in text.upper():
            print("[TRANSCRIBE] No clear speech in the recording.")
            return "", VOICE_MSG_NO_SPEECH
        return text, ""

    return "", problem

