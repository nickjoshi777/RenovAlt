# Digital Twin Dynamic Questionnaires View (NowTwin & DreamTwin)
"""
Renders the interactive Data Collection window displaying two separate dynamic forms:
1. NowTwin:
   - Section 1: Standard Questions (Core architectural, geometric & physical baseline)
   - Section 2: AI-Generated Questions (AI-analyzed baseline, missing info & ambiguities)
2. DreamTwin:
   - Section 1: Standard Questions (Target modernization, style, materials, storage, lighting, budget)
   - Section 2: AI-Generated Questions (AI-guided vision, design suggestions, inspiration & trade recommendations)

Important: Does NOT use default or prefilled values as answers. Only user-provided answers are considered.
Persists answers in JSON format and syncs directly to Amazon S3.
"""

import os
from datetime import datetime
from typing import Dict, List, Any, Optional
import streamlit as st

from services.questionnaire_service import (
    get_or_create_project_questionnaires,
    load_questionnaire_answers,
    save_questionnaire_answers,
)
from services.chat_service import save_attachment_locally
from services.s3_storage_service import save_attachment_to_s3


def _render_question_widget(
    q: Dict[str, Any],
    saved_answers: Dict[str, Any],
    answers_dict: Dict[str, Any],
    key_prefix: str,
):
    """
    Renders an individual question input widget without ANY prefilled default values.
    Only restores a value if explicitly provided and previously saved by the user.
    """
    q_id = q.get("id")
    q_title = q.get("question", "Question")
    q_help = q.get("help", "")
    q_type = q.get("type", "text")
    q_ai = q.get("is_ai_generated", False)

    # Retrieve existing user-saved value (if any)
    prev_val = saved_answers.get(q_id)
    if prev_val in (None, "", []):
        prev_val = None

    # Badge formatting
    if q_ai:
        badge_html = (
            "<span style='background: #EFF6FF; color: #1D4ED8; font-size: 0.70rem; "
            "font-weight: 700; padding: 2px 7px; border-radius: 4px; margin-left: 6px; "
            "border: 1px solid #BFDBFE;'>✨ AI-Generated Question</span>"
        )
    else:
        badge_html = (
            "<span style='background: #F8FAFC; color: #475569; font-size: 0.70rem; "
            "font-weight: 600; padding: 2px 7px; border-radius: 4px; margin-left: 6px; "
            "border: 1px solid #CBD5E1;'>🏛️ Standard Question</span>"
        )

    st.markdown(
        f"<div style='font-size: 0.90rem; font-weight: 600; color: #1E293B; margin-top: 10px; line-height: 1.4;'>"
        f"{q_title} {badge_html}"
        f"</div>",
        unsafe_allow_html=True,
    )
    if q_help:
        st.markdown(
            f"<div style='font-size: 0.80rem; color: #64748B; margin-bottom: 5px; line-height: 1.35;'>"
            f"{q_help}"
            f"</div>",
            unsafe_allow_html=True,
        )

    w_key = f"{key_prefix}_{q_id}"

    # Render widget based on type without prefilled defaults
    if q_type == "number":
        min_v = float(q.get("min_value", 0.0))
        max_v = float(q.get("max_value", 1000.0))
        step_v = float(q.get("step", 1.0))
        unit_str = q.get("unit", "")
        num_val = float(prev_val) if prev_val is not None else None

        answers_dict[q_id] = st.number_input(
            f"{q_title} ({unit_str})" if unit_str else q_title,
            min_value=min_v,
            max_value=max_v,
            value=num_val,
            step=step_v,
            placeholder=f"Enter {unit_str}" if unit_str else "Enter value",
            key=w_key,
            label_visibility="collapsed",
        )

    elif q_type == "radio":
        opts = q.get("options", [])
        sel_idx = opts.index(prev_val) if (prev_val and prev_val in opts) else None

        answers_dict[q_id] = st.radio(
            q_title,
            options=opts,
            index=sel_idx,
            key=w_key,
            label_visibility="collapsed",
        )

    elif q_type == "select":
        opts = q.get("options", [])
        sel_idx = opts.index(prev_val) if (prev_val and prev_val in opts) else None

        answers_dict[q_id] = st.selectbox(
            q_title,
            options=opts,
            index=sel_idx,
            placeholder="Select an option...",
            key=w_key,
            label_visibility="collapsed",
        )

    elif q_type == "multiselect":
        opts = q.get("options", [])
        sel_defaults = [v for v in prev_val if v in opts] if isinstance(prev_val, list) else []

        answers_dict[q_id] = st.multiselect(
            q_title,
            options=opts,
            default=sel_defaults,
            placeholder="Select all that apply...",
            key=w_key,
            label_visibility="collapsed",
        )

    elif q_type == "text":
        answers_dict[q_id] = st.text_input(
            q_title,
            value=str(prev_val or ""),
            placeholder=q.get("placeholder", "Enter details..."),
            key=w_key,
            label_visibility="collapsed",
        )

    elif q_type == "textarea":
        answers_dict[q_id] = st.text_area(
            q_title,
            value=str(prev_val or ""),
            placeholder=q.get("placeholder", "Enter details..."),
            key=w_key,
            height=90,
            label_visibility="collapsed",
        )

    elif q_type == "file_upload":
        answers_dict[q_id] = st.file_uploader(
            q_title,
            accept_multiple_files=True,
            type=q.get("accept_types", ["png", "jpg", "jpeg", "pdf"]),
            key=w_key,
            label_visibility="collapsed",
        )
        prev_files = saved_answers.get(f"{q_id}_manifest", [])
        if prev_files:
            st.caption(f"📁 Previously attached files: {', '.join(prev_files)}")

    st.markdown("<div style='height: 6px;'></div>", unsafe_allow_html=True)


def _render_categorized_questions(
    questions: List[Dict[str, Any]],
    saved_answers: Dict[str, Any],
    answers_dict: Dict[str, Any],
    key_prefix: str,
):
    """Groups questions by their architectural section and renders each logically."""
    sections_map: Dict[str, List[Dict]] = {}
    for q in questions:
        sec = q.get("section", "General Baseline")
        if sec not in sections_map:
            sections_map[sec] = []
        sections_map[sec].append(q)

    for sec_name, q_list in sections_map.items():
        st.markdown(
            f"""
            <div style="
                font-weight: 700;
                color: #1E293B;
                font-size: 0.95rem;
                margin: 18px 0 8px 0;
                border-bottom: 1.5px solid #E2E8F0;
                padding-bottom: 4px;
                display: flex;
                align-items: center;
                gap: 8px;
            ">
                <span>📁 {sec_name}</span>
            </div>
            """,
            unsafe_allow_html=True,
        )
        for q in q_list:
            _render_question_widget(q, saved_answers, answers_dict, key_prefix)


def render_questionnaire_view(user: Dict, project: Dict):
    """Renders the dynamic NowTwin and DreamTwin questionnaires for the active project."""
    user_email = user.get("email", "")
    project_id = project.get("id", "")
    project_number = project.get("project_number", 1)
    project_name = project.get("project_name", "Renovation Project")
    project_desc = project.get("description", "")
    user_name = user.get("full_name", "")

    # Check for force regeneration trigger
    force_regen_key = f"force_regen_questionnaires_{project_id}"
    force_regenerate = st.session_state.pop(force_regen_key, False)

    # Load or generate questionnaires via AI agent
    with st.spinner("AI Agent analyzing renovation scope and preparing digital twin questionnaires..."):
        questionnaires_data = get_or_create_project_questionnaires(
            user_email=user_email,
            project_number=project_number,
            project_name=project_name,
            project_description=project_desc,
            user_name=user_name,
            force_regenerate=force_regenerate,
        )

    saved_answers = load_questionnaire_answers(
        user_email=user_email,
        project_number=project_number,
        project_name=project_name,
        sync_from_s3=True,
    )
    now_saved = saved_answers.get("now_twin", {})
    dream_saved = saved_answers.get("dream_twin", {})

    now_data = questionnaires_data.get("now_twin", {})
    dream_data = questionnaires_data.get("dream_twin", {})

    now_questions = now_data.get("questions", [])
    dream_questions = dream_data.get("questions", [])

    total_now_q = len(now_questions)
    total_dream_q = len(dream_questions)

    # Strict Count of explicitly answered questions (No default answers considered)
    now_answered_count = sum(
        1 for q in now_questions
        if q.get("id") in now_saved and now_saved.get(q.get("id")) not in (None, "", [])
    )
    dream_answered_count = sum(
        1 for q in dream_questions
        if q.get("id") in dream_saved and dream_saved.get(q.get("id")) not in (None, "", [])
    )

    now_pct = int((now_answered_count / total_now_q * 100)) if total_now_q else 0
    dream_pct = int((dream_answered_count / total_dream_q * 100)) if total_dream_q else 0

    # Top Executive Banner
    st.markdown(
        f"""
        <div style="
            background: linear-gradient(135deg, #1E3A5F 0%, #2A4365 100%);
            color: #ffffff;
            padding: 18px 22px;
            border-radius: 12px;
            margin-bottom: 16px;
            box-shadow: 0 4px 12px rgba(30, 58, 95, 0.15);
        ">
            <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px;">
                <div style="font-size: 1.25rem; font-weight: 700; color: #ffffff; letter-spacing: -0.01em;">
                    📋 Room Renovation Data Collection
                </div>
                <div style="display: flex; gap: 8px; align-items: center; flex-wrap: wrap;">
                    <span style="background: rgba(255,255,255,0.18); border: 1px solid rgba(255,255,255,0.3); padding: 3px 10px; border-radius: 6px; font-size: 0.78rem; font-weight: 600;">
                        PROJECT #{project_number}: {project_name}
                    </span>
                    <span style="background: rgba(16, 185, 129, 0.25); border: 1px solid rgba(16, 185, 129, 0.4); color: #ECFDF5; padding: 3px 10px; border-radius: 6px; font-size: 0.76rem; font-weight: 700;">
                        🤖 AI Guided
                    </span>
                </div>
            </div>
            <div style="font-size: 0.86rem; color: #CBD5E1; margin-top: 6px; line-height: 1.45;">
                Answer questions about your room today (<strong style="color: #ffffff;">Current Room / NowTwin</strong>) and how you want it to look after renovation (<strong style="color: #ffffff;">Dream Room / DreamTwin</strong>). Each form features two distinct sections: <strong>Standard Questions</strong> and <strong>AI-Generated Questions</strong>.
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # Controls & Summary Bar
    top_c1, top_c2 = st.columns([0.76, 0.24], vertical_alignment="center")
    with top_c1:
        if project_desc:
            st.markdown(
                f"<div style='font-size: 0.86rem; color: #334155;'>"
                f"<strong>Your Renovation Idea:</strong> {project_desc}"
                f"</div>",
                unsafe_allow_html=True,
            )
    with top_c2:
        if st.button("Refresh Questions 🔄", key="regen_ai_questionnaires_btn", use_container_width=True, help="Re-analyze room description with AI agent"):
            st.session_state[force_regen_key] = True
            st.rerun()

    # Progress Metric Cards
    m_col1, m_col2 = st.columns(2)
    with m_col1:
        st.markdown(
            f"""
            <div style="background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 8px; padding: 10px 14px; margin-bottom: 12px; box-shadow: 0 1px 3px rgba(15,23,42,0.04);">
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 4px;">
                    <span style="font-size: 0.84rem; font-weight: 700; color: #1E3A5F;">🏠 Current Room (NowTwin)</span>
                    <span style="font-size: 0.80rem; font-weight: 700; color: {'#059669' if now_pct >= 80 else '#2563EB'};">
                        {now_answered_count} of {total_now_q} answered ({now_pct}%)
                    </span>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        st.progress(now_pct / 100.0)

    with m_col2:
        st.markdown(
            f"""
            <div style="background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 8px; padding: 10px 14px; margin-bottom: 12px; box-shadow: 0 1px 3px rgba(15,23,42,0.04);">
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 4px;">
                    <span style="font-size: 0.84rem; font-weight: 700; color: #1E3A5F;">✨ Dream Room (DreamTwin)</span>
                    <span style="font-size: 0.80rem; font-weight: 700; color: {'#059669' if dream_pct >= 80 else '#7C3AED'};">
                        {dream_answered_count} of {total_dream_q} answered ({dream_pct}%)
                    </span>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        st.progress(dream_pct / 100.0)

    st.markdown("<div style='height: 8px;'></div>", unsafe_allow_html=True)

    # Two Separate Interactive Form Tabs
    now_tab_label = f"🏠 Current Room (NowTwin) • {now_pct}% Complete"
    dream_tab_label = f"✨ Dream Room (DreamTwin) • {dream_pct}% Complete"

    tab_now, tab_dream = st.tabs([now_tab_label, dream_tab_label])

    # =============================================================
    # TAB 1: Current Room (NowTwin)
    # =============================================================
    with tab_now:
        # Separate NowTwin into Standard Questions and AI-Generated Questions
        std_now_qs = [q for q in now_questions if not q.get("is_ai_generated", False)]
        ai_now_qs = [q for q in now_questions if q.get("is_ai_generated", False)]

        now_answers_input = {}
        uploaded_now_files = None

        with st.form("now_twin_form", clear_on_submit=False):
            # -------------------------------------------------------------
            # SECTION 1: Standard Questions
            # -------------------------------------------------------------
            st.markdown(
                """
                <div style="background-color: #F8FAFC; border: 1.5px solid #CBD5E1; border-radius: 10px; padding: 14px 18px; margin-bottom: 16px;">
                    <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 6px;">
                        <div style="font-weight: 800; color: #1E3A5F; font-size: 1.05rem;">
                            🏛️ Section 1: Standard Questions
                        </div>
                        <span style="background: #E2E8F0; color: #1E293B; font-size: 0.74rem; font-weight: 700; padding: 3px 10px; border-radius: 6px;">
                            Architectural & Physical Baseline
                        </span>
                    </div>
                    <div style="font-size: 0.84rem; color: #475569; margin-top: 5px; line-height: 1.45;">
                        Standardized German residential baseline covering room geometry, building fabric, subfloor substrate, thermal envelope, heating system, and site documentation.
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )
            _render_categorized_questions(std_now_qs, now_saved, now_answers_input, key_prefix="now_std")

            # -------------------------------------------------------------
            # SECTION 2: AI-Generated Questions
            # -------------------------------------------------------------
            st.markdown(
                f"""
                <div style="background: linear-gradient(135deg, #EFF6FF 0%, #F0FDF4 100%); border: 1.5px solid #93C5FD; border-radius: 10px; padding: 14px 18px; margin: 30px 0 16px 0;">
                    <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 6px;">
                        <div style="font-weight: 800; color: #1E40AF; font-size: 1.05rem;">
                            🤖 Section 2: AI-Generated Questions
                        </div>
                        <span style="background: #DBEAFE; color: #1E40AF; font-size: 0.74rem; font-weight: 700; padding: 3px 10px; border-radius: 6px; border: 1px solid #93C5FD;">
                            Tailored Room Baseline
                        </span>
                    </div>
                    <div style="font-size: 0.84rem; color: #1E3A5F; margin-top: 5px; line-height: 1.45;">
                        Generated by our AI agent after analyzing <strong>{project_name}</strong> and your project description. These questions address missing physical information, clarify ambiguities, and gather detailed baseline answers specific to this room.
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )
            if ai_now_qs:
                _render_categorized_questions(ai_now_qs, now_saved, now_answers_input, key_prefix="now_ai")
            else:
                st.info("The standard baseline questions fully cover this project's initial requirements.")

            st.markdown("<div style='height: 14px;'></div>", unsafe_allow_html=True)
            submit_now = st.form_submit_button("Save Current Room Details ✓", type="primary", use_container_width=True)

        if submit_now:
            # Handle photo uploads
            photos_q = now_answers_input.get("now_photos_upload")
            uploaded_names = []
            if photos_q:
                for f in photos_q:
                    try:
                        f_bytes = f.read()
                        if f_bytes:
                            local_f = save_attachment_locally(user_email, project_number, project_name, f_bytes, f.name)
                            save_attachment_to_s3(user_email, project_number, project_name, f_bytes, os.path.basename(local_f), f.type)
                            uploaded_names.append(f.name)
                    except Exception as up_err:
                        print(f"[QUESTIONNAIRE] File upload notice: {up_err}")

            if uploaded_names:
                now_answers_input["now_photos_upload_manifest"] = uploaded_names
            now_answers_input.pop("now_photos_upload", None)

            save_questionnaire_answers(
                user_email=user_email,
                project_number=project_number,
                project_name=project_name,
                twin_type="now_twin",
                answers=now_answers_input,
                project_id=project_id,
                project_desc=project_desc,
                user_name=user_name,
            )
            st.success("✓ Current room details saved! Project Summary and costs have been updated.")
            st.rerun()

    # =============================================================
    # TAB 2: Dream Room (DreamTwin)
    # =============================================================
    with tab_dream:
        # Separate DreamTwin into Standard Questions and AI-Generated Questions
        std_dream_qs = [q for q in dream_questions if not q.get("is_ai_generated", False)]
        ai_dream_qs = [q for q in dream_questions if q.get("is_ai_generated", False)]

        # Guided Direction Callout
        st.markdown(
            """
            <div style="
                background: linear-gradient(135deg, #F0FDF4 0%, #EFF6FF 100%);
                border: 1px solid #BFDBFE;
                border-radius: 12px;
                padding: 16px 20px;
                margin-bottom: 20px;
                box-shadow: 0 2px 6px rgba(37, 99, 235, 0.05);
            ">
                <div style="font-size: 0.96rem; font-weight: 700; color: #1E3A5F; display: flex; align-items: center; gap: 8px;">
                    <span>💡</span>
                    <span>Curated Design Directions & Guided Choices</span>
                </div>
                <div style="font-size: 0.84rem; color: #475569; margin-top: 4px; line-height: 1.5;">
                    If you do not have a firm design vision yet, explore the 4 curated aesthetics below. Each question includes architectural options and design suggestions to guide your decision-making. No answers are pre-selected for you—choose what fits your home.
                </div>
                
                <div class="inspiration-grid" style="display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 12px; margin-top: 12px;">
                    <div style="background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 8px; padding: 12px;">
                        <div style="font-weight: 700; color: #1E293B; font-size: 0.88rem;">🌿 Nordic Warm Minimal</div>
                        <div style="font-size: 0.74rem; color: #64748B; margin-top: 2px;">Natural light, warm oak, organic textures</div>
                        <div style="font-size: 0.72rem; color: #0284C7; font-weight: 600; margin-top: 6px;">Breathable Silicate · 2700K Dimmable</div>
                    </div>
                    
                    <div style="background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 8px; padding: 12px;">
                        <div style="font-weight: 700; color: #1E293B; font-size: 0.88rem;">⛩️ Japandi Acoustic Serenity</div>
                        <div style="font-size: 0.74rem; color: #64748B; margin-top: 2px;">Wood slats, acoustic felt, earthy stillness</div>
                        <div style="font-size: 0.72rem; color: #0284C7; font-weight: 600; margin-top: 6px;">DIN 4109 Soundproofing · Lime Plaster</div>
                    </div>

                    <div style="background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 8px; padding: 12px;">
                        <div style="font-weight: 700; color: #1E293B; font-size: 0.88rem;">📐 Contemporary Bauhaus</div>
                        <div style="font-size: 0.74rem; color: #64748B; margin-top: 2px;">Precise lines, anthracite, timber balance</div>
                        <div style="font-size: 0.72rem; color: #0284C7; font-weight: 600; margin-top: 6px;">Triple-Glazed UW 0.8 · Microcement</div>
                    </div>

                    <div style="background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 8px; padding: 12px;">
                        <div style="font-weight: 700; color: #1E293B; font-size: 0.88rem;">🧸 Cozy Warm & Tactile</div>
                        <div style="font-size: 0.74rem; color: #64748B; margin-top: 2px;">Hypoallergenic, soft impact, circadian light</div>
                        <div style="font-size: 0.72rem; color: #0284C7; font-weight: 600; margin-top: 6px;">Zero-VOC AgBB · Natural Cork / Parquet</div>
                    </div>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        dream_answers_input = {}
        uploaded_dream_files = None

        with st.form("dream_twin_form", clear_on_submit=False):
            # -------------------------------------------------------------
            # SECTION 1: Standard Questions
            # -------------------------------------------------------------
            st.markdown(
                """
                <div style="background-color: #F8FAFC; border: 1.5px solid #CBD5E1; border-radius: 10px; padding: 14px 18px; margin-bottom: 16px;">
                    <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 6px;">
                        <div style="font-weight: 800; color: #1E3A5F; font-size: 1.05rem;">
                            🏛️ Section 1: Standard Questions
                        </div>
                        <span style="background: #E2E8F0; color: #1E293B; font-size: 0.74rem; font-weight: 700; padding: 3px 10px; border-radius: 6px;">
                            Target Modernization Specifications
                        </span>
                    </div>
                    <div style="font-size: 0.84rem; color: #475569; margin-top: 5px; line-height: 1.45;">
                        Standardized modernization choices covering design style, wall color harmony, healthy flooring materials, eco-coatings, windows, heating upgrades, storage, circadian lighting, and investment scope.
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )
            _render_categorized_questions(std_dream_qs, dream_saved, dream_answers_input, key_prefix="dream_std")

            # -------------------------------------------------------------
            # SECTION 2: AI-Generated Questions
            # -------------------------------------------------------------
            st.markdown(
                f"""
                <div style="background: linear-gradient(135deg, #FAF5FF 0%, #F5F3FF 100%); border: 1.5px solid #C4B5FD; border-radius: 10px; padding: 14px 18px; margin: 30px 0 16px 0;">
                    <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 6px;">
                        <div style="font-weight: 800; color: #6B21A8; font-size: 1.05rem;">
                            🤖 Section 2: AI-Generated Questions
                        </div>
                        <span style="background: #EDE9FE; color: #6B21A8; font-size: 0.74rem; font-weight: 700; padding: 3px 10px; border-radius: 6px; border: 1px solid #C4B5FD;">
                            AI Agent Advisory
                        </span>
                    </div>
                    <div style="font-size: 0.84rem; color: #4C1D95; margin-top: 5px; line-height: 1.45;">
                        Generated by our AI agent after analyzing <strong>{project_name}</strong> and your specific renovation requirements. These questions clarify ambiguities, explore specific functional desires, and offer design suggestions and inspiration.
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )
            if ai_dream_qs:
                _render_categorized_questions(ai_dream_qs, dream_saved, dream_answers_input, key_prefix="dream_ai")
            else:
                st.info("The standard modernization questions fully cover this project's target specifications.")

            st.markdown("<div style='height: 14px;'></div>", unsafe_allow_html=True)
            submit_dream = st.form_submit_button("Save Dream Room Ideas ✨", type="primary", use_container_width=True)

        if submit_dream:
            # Handle moodboard uploads
            insp_q = dream_answers_input.get("dream_inspiration_upload")
            uploaded_insp_names = []
            if insp_q:
                for f in insp_q:
                    try:
                        f_bytes = f.read()
                        if f_bytes:
                            local_f = save_attachment_locally(user_email, project_number, project_name, f_bytes, f.name)
                            save_attachment_to_s3(user_email, project_number, project_name, f_bytes, os.path.basename(local_f), f.type)
                            uploaded_insp_names.append(f.name)
                    except Exception as up_err:
                        print(f"[QUESTIONNAIRE] Moodboard upload notice: {up_err}")

            if uploaded_insp_names:
                dream_answers_input["dream_inspiration_upload_manifest"] = uploaded_insp_names
            dream_answers_input.pop("dream_inspiration_upload", None)

            save_questionnaire_answers(
                user_email=user_email,
                project_number=project_number,
                project_name=project_name,
                twin_type="dream_twin",
                answers=dream_answers_input,
                project_id=project_id,
                project_desc=project_desc,
                user_name=user_name,
            )
            st.success("✓ Dream room ideas saved! Project Summary and cost estimates have been updated.")
            st.rerun()

    # Bottom Actions & Workflow Router
    st.markdown("<hr style='margin: 22px 0 14px 0; border: none; border-top: 1px solid #E2E8F0;'>", unsafe_allow_html=True)
    b_col1, b_col2, b_col3 = st.columns([0.45, 0.28, 0.27], vertical_alignment="center")

    with b_col1:
        st.caption("☁️ Cloud Saved • Questionnaires synced with your Project Summary")
    with b_col2:
        if st.button("Proceed to Chat Assistant ➔", key="q_proceed_to_chat", use_container_width=True):
            st.session_state.project_workspace_tab = "chat"
            st.rerun()
    with b_col3:
        if st.button("View Project Summary ➔", key="q_proceed_to_summary", use_container_width=True):
            st.session_state.project_workspace_tab = "summary"
            st.rerun()
