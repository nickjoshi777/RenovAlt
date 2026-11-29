# Project Chatbot View powered by Google Gemini
"""
Interactive project-wise chatbot view powered by Google Gemini.
Persists all conversational turns in JSON format within the project's dedicated directory.
Supports quick renovation suggestions and direct AI chat consulting.
"""

import hashlib
import os
import re
from typing import Dict, List, Optional
import streamlit as st
from services.chat_service import (
    load_chat_history,
    save_chat_history,
    save_voice_recording_locally,
    save_transcription_locally,
    save_attachment_locally,
    get_project_attachments_directory,
)
from services.gemini_service import (
    generate_chat_response,
    generate_chat_response_stream,
    transcribe_audio_prompt,
    clean_response_metadata,
)
from services.s3_storage_service import (
    save_voice_recording_to_s3,
    save_transcription_to_s3,
    save_attachment_to_s3,
    get_s3_attachments_prefix,
)
from services.summary_service import load_project_summary
from views.summary_view import render_interactive_summary_window


def format_legal_badges(text: str) -> str:
    """
    Renders [L1], [L2], [L3] classification headers into distinctive legal pills
    conforming to SRS Section 6.1 (RDG & StBerG compliance).
    """
    if not text:
        return text

    # Transform [L1 ...] into badge-l1 pill
    text = re.sub(
        r"\[\s*L1\s*[·•|-]\s*([^\]]+)\]",
        r'<div class="badge-l1">⚖️ [L1 · \1]</div>',
        text,
        flags=re.IGNORECASE,
    )
    # Transform [L2 ...] into badge-l2 pill
    text = re.sub(
        r"\[\s*L2\s*[·•|-]\s*([^\]]+)\]",
        r'<div class="badge-l2">📐 [L2 · \1]</div>',
        text,
        flags=re.IGNORECASE,
    )
    # Transform [L3 ...] into badge-l3 pill
    text = re.sub(
        r"\[\s*L3\s*[·•|-]\s*([^\]]+)\]",
        r'<div class="badge-l3">⚠️ [L3 · \1]</div>',
        text,
        flags=re.IGNORECASE,
    )
    return text


def render_chat_view():
    """Renders the project-specific conversational AI interface with side navigation."""
    user = st.session_state.get("authenticated_user")
    project = st.session_state.get("active_project")

    if not user:
        st.session_state.app_view = "auth"
        st.rerun()
        return

    if not project:
        st.session_state.app_view = "dashboard"
        st.rerun()
        return

    user_email = user.get("email", "")
    project_id = project.get("id", "")
    project_name = project.get("project_name", "Renovation Project")
    project_number = project.get("project_number", 1)
    project_desc = project.get("description", "")
    user_name = user.get("full_name", "")

    # Ensure messages are loaded
    if st.session_state.get("current_chat_messages") is None:
        turns = load_chat_history(user_email, project_number, project_name, project_id)
        st.session_state.current_chat_messages = turns

    messages = st.session_state.get("current_chat_messages", [])

    # Load project summary for phase & verification progress
    summary_key = f"summary_data_{project_id}"
    if summary_key not in st.session_state:
        st.session_state[summary_key] = load_project_summary(
            user_email=user_email,
            project_number=project_number,
            project_name=project_name,
            project_desc=project_desc,
            user_name=user_name,
            sync_from_s3=True,
        )

    current_summary = st.session_state.get(summary_key, {})
    stage_name = current_summary.get("stage", "Preliminary Advisory")
    progress_val = min(100, max(10, int(current_summary.get("progress_pct", 25))))

    # Ensure sidebar navigation is visible in project workspace
    st.markdown(
        """
        <style>
        [data-testid="stSidebar"] {
            display: block !important;
        }
        [data-testid="collapsedControl"] {
            display: flex !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    # -------------------------------------------------------------
    # 1. Streamlit Native Sidebar Navigation Bar (Chat, Summary, Data Collection)
    # -------------------------------------------------------------
    if "project_workspace_tab" not in st.session_state:
        st.session_state.project_workspace_tab = "chat"

    current_nav_tab = st.session_state.get("project_workspace_tab", "chat")

    def _page_chat():
        st.session_state.project_workspace_tab = "chat"
        _render_chat_assistant_body(
            user=user,
            project=project,
            messages=messages,
            is_split=False,
        )

    def _page_summary():
        st.session_state.project_workspace_tab = "summary"
        render_interactive_summary_window(
            user_email=user_email,
            project=project,
            messages=messages,
            user_name=user_name,
        )

    def _page_data():
        st.session_state.project_workspace_tab = "data_collection"
        _render_data_collection_body(
            user=user,
            project=project,
        )

    def _page_before_after():
        st.session_state.project_workspace_tab = "before_after"
        from views.before_after_view import render_before_after_view
        render_before_after_view(user=user, project=project)

    page_chat = st.Page(
        _page_chat,
        title="Chat Assistant",
        icon=":material/chat:",
        url_path="chat",
        default=(current_nav_tab == "chat"),
    )
    page_summary = st.Page(
        _page_summary,
        title="Project Summary",
        icon=":material/summarize:",
        url_path="summary",
        default=(current_nav_tab == "summary"),
    )
    page_data = st.Page(
        _page_data,
        title="Data Collection",
        icon=":material/database:",
        url_path="data-collection",
        default=(current_nav_tab == "data_collection"),
    )
    page_before_after = st.Page(
        _page_before_after,
        title="Before and After",
        icon=":material/compare:",
        url_path="before-after",
        default=(current_nav_tab == "before_after"),
    )

    # Check if an interactive summary card triggered a pending prompt
    pending_prompt = st.session_state.pop("pending_prompt", None)
    if pending_prompt:
        st.session_state.project_workspace_tab = "chat"
        _process_user_message(
            user_message=pending_prompt,
            user_email=user_email,
            project_number=project_number,
            project_name=project_name,
            project_id=project_id,
            project_desc=project_desc,
            user_name=user_name,
        )
        st.switch_page(page_chat)

    # Streamlit Navigation Bar Configuration with Project Number on top
    pg = st.navigation(
        {
            f"PROJECT #{project_number}": [page_chat, page_summary, page_data, page_before_after],
        },
        position="sidebar",
    )

    # -------------------------------------------------------------
    # 2. Sidebar Controls
    # -------------------------------------------------------------
    with st.sidebar:
        if st.button("← Back to Dashboard", key="sidebar_back_to_dash", use_container_width=True):
            st.session_state.app_view = "dashboard"
            st.session_state.active_project_id = None
            st.session_state.active_project = None
            st.session_state.current_chat_messages = None
            st.rerun()

        st.markdown(
            f"""
            <div style="
                font-size: 0.76rem;
                color: #64748B;
                text-align: center;
                margin-top: 8px;
            ">
                Logged in as <strong style="color: #1E293B;">{user_name or 'User'}</strong>
            </div>
            """,
            unsafe_allow_html=True,
        )

    # -------------------------------------------------------------
    # 3. Main Top Navigation Header
    # -------------------------------------------------------------
    st.markdown("<div style='height: 4px;'></div>", unsafe_allow_html=True)
    header_col_title, header_col_back = st.columns([0.76, 0.24], vertical_alignment="center")

    tab_badge_label = {
        "chat": "💬 Chat Assistant",
        "summary": "📋 Project Summary",
        "data_collection": "📁 Data Collection",
        "before_after": "🖼️ Before and After",
    }.get(current_nav_tab, "📁 Data Collection")

    with header_col_title:
        st.markdown(
            f"""
            <div style="display: flex; align-items: center; gap: 10px; flex-wrap: wrap;">
                <span style="background-color: #1E3A5F; color: #ffffff; padding: 4px 10px; border-radius: 6px; font-size: 0.8rem; font-weight: 700; letter-spacing: 0.4px;">
                    PROJECT #{project_number}
                </span>
                <h3 style="margin: 0; font-size: 1.45rem; display: inline; color: #1E293B; font-weight: 700;">
                    {project_name}
                </h3>
                <span style="background-color: #EFF6FF; color: #1E40AF; border: 1px solid #BFDBFE; padding: 3px 10px; border-radius: 6px; font-size: 0.76rem; font-weight: 600;">
                    {tab_badge_label}
                </span>
            </div>
            """,
            unsafe_allow_html=True,
        )
        if project_desc:
            st.caption(f"Renovation Idea: {project_desc}")

    with header_col_back:
        st.markdown("<div style='height: 4px;'></div>", unsafe_allow_html=True)
        if st.button("Portfolio Dashboard", use_container_width=True, key="chat_back_to_dash"):
            st.session_state.app_view = "dashboard"
            st.session_state.active_project_id = None
            st.session_state.active_project = None
            st.session_state.current_chat_messages = None
            st.rerun()

    st.markdown("<hr style='margin: 8px 0 16px 0; border: none; border-top: 1px solid #E2E8F0;'>", unsafe_allow_html=True)

    # -------------------------------------------------------------
    # 4. Execute Selected Workspace Page
    # -------------------------------------------------------------
    pg.run()


def _render_data_collection_body(
    user: Dict,
    project: Dict,
):
    """
    Renders the unified Data Collection hub:
    1. Dynamic Digital Twins (NowTwin & DreamTwin questionnaires with Standard + AI questions)
    2. Comprehensive 6-Step Bedroom Intake Form (Sections 01-06 & Staged Media)
    """
    collection_tabs = st.tabs([
        "✨ Dynamic Digital Twins (NowTwin & DreamTwin)",
        "📝 6-Step Intake Form & Staged Media",
    ])

    with collection_tabs[0]:
        from views.questionnaire_view import render_questionnaire_view
        render_questionnaire_view(user=user, project=project)

    with collection_tabs[1]:
        p_name = project.get("project_name", "Renovation Project")
        p_num = project.get("project_number", 1)
        p_desc = project.get("description", "")
        p_payload = project.get("payload") or {}
        if not p_payload and project.get("payload_json"):
            try:
                import json
                p_payload = json.loads(project["payload_json"])
            except Exception:
                p_payload = {}
        p_record = p_payload.get("project_record", {})
        p_meta = p_record.get("project_metadata", {})
        p_spatial = p_record.get("spatial_identification", {})
        p_now = p_record.get("now_twin_baseline", {})
        p_dream = p_record.get("dream_twin_envisioned", {})
        p_guard = p_record.get("project_guardrails", {})

        st.markdown(
            f"""
            <div style="
                border: 1px solid #E2E8F0;
                border-radius: 12px;
                padding: 20px 24px;
                background-color: #FFFFFF;
                box-shadow: 0 1px 4px rgba(15, 23, 42, 0.04);
                margin-bottom: 20px;
            ">
                <div style="display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 10px; margin-bottom: 8px;">
                    <div style="display: flex; align-items: center; gap: 10px;">
                        <span style="font-size: 1.4rem;">📐</span>
                        <h3 style="margin: 0; color: #1E3A5F; font-size: 1.25rem; font-weight: 700;">
                            6-Step Bedroom Intake Record
                        </h3>
                    </div>
                    <span style="background: #F1F5F9; color: #475569; padding: 4px 10px; border-radius: 6px; font-size: 0.8rem; font-weight: 600;">
                        PROJECT #{p_num}
                    </span>
                </div>
                <p style="color: #64748B; font-size: 0.88rem; margin: 0 0 16px 0; line-height: 1.5;">
                    The standardized 6-step intake wizard records physical building characteristics, postal jurisdiction (PLZ), baseline materials, target modernization goals, and non-negotiable guardrails conforming to German building norms.
                </p>
            </div>
            """,
            unsafe_allow_html=True,
        )

        col_w1, col_w2 = st.columns(2)
        with col_w1:
            if st.button("✏️ Open Intake Form (Edit Mode)", type="primary", use_container_width=True, key="open_wizard_edit_tab"):
                from state import load_project_into_wizard
                load_project_into_wizard(project, edit_mode=True)
                st.session_state.app_view = "create_project"
                st.rerun()

        with col_w2:
            if st.button("👁️ Inspect Intake Form (Read-Only)", use_container_width=True, key="open_wizard_readonly_tab"):
                from state import load_project_into_wizard
                load_project_into_wizard(project, edit_mode=False)
                st.session_state.app_view = "create_project"
                st.rerun()

        st.markdown("<div style='height: 14px;'></div>", unsafe_allow_html=True)

        # Overview of Intake Fields
        st.markdown("#### Form Overview & Staged Attributes")
        o_c1, o_c2 = st.columns(2)
        with o_c1:
            with st.container(border=True):
                st.markdown("<strong style='color: #1E3A5F;'>Section 01 & 02: Building & Location</strong>", unsafe_allow_html=True)
                st.markdown(f"• **Project Name:** {p_meta.get('project_name') or p_name}")
                st.markdown(f"• **City & Postal Code:** {p_meta.get('city') or project.get('city') or '—'}, {p_meta.get('postal_code') or project.get('postal_code') or '—'}")
                st.markdown(f"• **Federal State:** {p_meta.get('federal_state') or '—'}")
                st.markdown(f"• **Building Typology:** {p_meta.get('building_type') or '—'}")
                st.markdown(f"• **Ownership:** {p_meta.get('ownership_role') or '—'}")

            with st.container(border=True):
                st.markdown("<strong style='color: #1E3A5F;'>Section 04: Now Twin Baseline</strong>", unsafe_allow_html=True)
                st.markdown(f"• **Existing Flooring:** {p_now.get('existing_floor') or '—'}")
                st.markdown(f"• **Existing Walls:** {p_now.get('existing_walls') or '—'}")
                st.markdown(f"• **Existing Windows:** {p_now.get('existing_window') or '—'}")
                st.markdown(f"• **Existing Heating:** {p_now.get('existing_heating') or '—'}")
                st.markdown(f"• **Observed Defects:** {p_now.get('observed_defects') or 'None noted'}")

        with o_c2:
            with st.container(border=True):
                st.markdown("<strong style='color: #1E3A5F;'>Section 03: Bedroom Identification</strong>", unsafe_allow_html=True)
                st.markdown(f"• **Room Label:** {p_spatial.get('room_name') or project.get('room_name') or p_name}")
                st.markdown(f"• **Intended Usage:** {p_spatial.get('bedroom_usage') or '—'}")
                st.markdown(f"• **Primary Renovation Goal:** {p_desc or '—'}")

            with st.container(border=True):
                st.markdown("<strong style='color: #1E3A5F;'>Section 05 & 06: Dream Twin & Guardrails</strong>", unsafe_allow_html=True)
                st.markdown(f"• **Target Style Direction:** {p_dream.get('target_style') or '—'}")
                st.markdown(f"• **Target Flooring:** {p_dream.get('target_floor') or '—'}")
                st.markdown(f"• **Target Walls:** {p_dream.get('target_walls') or '—'}")
                st.markdown(f"• **Heating Upgrade:** {p_dream.get('heating_upgrade') or '—'}")
                must_keeps = p_guard.get("must_keep_elements", [])
                st.markdown(f"• **Must-Keep Elements:** {', '.join(must_keeps) if must_keeps else 'None specified'}")
                st.markdown(f"• **Target Timeline:** {p_guard.get('target_timeline') or 'Flexible'}")


def _render_chat_assistant_body(
    user: Dict,
    project: Dict,
    messages: List[Dict],
    is_split: bool = False,
):
    """Renders the Architectural & Renovation Consultant chat assistant interface."""
    user_email = user.get("email", "")
    project_id = project.get("id", "")
    project_name = project.get("project_name", "Renovation Project")
    project_number = project.get("project_number", 1)
    project_desc = project.get("description", "")
    user_name = user.get("full_name", "")

    st.markdown(
        f"""
        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px;">
            <span style="font-weight: 700; color: #1E3A5F; font-size: 1.05rem;">
                🏛️ Architectural & Renovation Consultant
            </span>
            <span style="font-size: 0.78rem; color: #64748B;">
                {len(messages)} turn{'s' if len(messages) != 1 else ''}
            </span>
        </div>
        """,
        unsafe_allow_html=True,
    )

    chat_container = st.container()
    with chat_container:
        if not messages:
            # Clean starter empty state for Light Theme
            st.markdown(
                f"""
                <div style="
                    border: 1.5px dashed #cbd5e1;
                    border-radius: 12px;
                    padding: 38px 24px;
                    text-align: center;
                    margin: 24px 0;
                    background-color: #ffffff;
                    box-shadow: 0 1px 3px rgba(15, 23, 42, 0.03);
                ">
                    <div style="margin-bottom: 12px;">
                        <svg width="40" height="40" viewBox="0 0 24 24" fill="none" stroke="#1E3A5F" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">
                            <path d="M3 9l9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"></path>
                            <polyline points="9 22 9 12 15 12 15 22"></polyline>
                        </svg>
                    </div>
                    <h3 style="margin-bottom: 8px; color: #1E293B; font-size: 1.35rem; font-weight: 700;">
                        {project_name} Advisory Workspace
                    </h3>
                    <p style="color: #64748B; max-width: 580px; margin: 0 auto; font-size: 0.98rem; line-height: 1.55;">
                        Dedicated Architectural, Engineering & Renovation Advisory Workspace for <strong style="color: #1E293B;">{project_name}</strong>.
                    </p>
                    {f'<div style="background: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 8px; padding: 10px 14px; max-width: 580px; margin: 14px auto 0 auto; text-align: left; font-size: 0.88rem; color: #334155;"><strong style="color: #1E3A5F;">Renovation Idea:</strong> {project_desc}</div>' if project_desc else ''}
                </div>
                """,
                unsafe_allow_html=True,
            )
            col_lead_1, col_lead_btn, col_lead_2 = st.columns([0.25, 0.50, 0.25])
            with col_lead_btn:
                if st.button("📋 Open NowTwin & DreamTwin Questionnaires", key="starter_open_questionnaires_btn", use_container_width=True, help="Complete the AI-generated NowTwin and DreamTwin questionnaires for this room"):
                    st.session_state.project_workspace_tab = "data_collection"
                    st.rerun()

        # Render message history strictly as conversational turns
        for turn in messages:
            if isinstance(turn, dict):
                user_text = turn.get("user", "")
                assistant_text = turn.get("assistant", "")

                if user_text:
                    with st.chat_message("user"):
                        st.markdown(user_text)
                        audio_name = turn.get("audio_file")
                        tx_name = turn.get("transcription_file")
                        if audio_name and tx_name:
                            st.caption(f"Voice recording: `{audio_name}` • Transcription: `{tx_name}` (AWS S3)")
                        elif audio_name:
                            st.caption(f"Voice recording: `{audio_name}` (AWS S3)")

                        # Display attachments
                        turn_attachments = turn.get("attachments") or []
                        if turn_attachments:
                            st.markdown("<div style='margin-top: 6px;'></div>", unsafe_allow_html=True)
                            for att in turn_attachments:
                                fname = att.get("filename") or att.get("original_name") or "attachment"
                                fsize = att.get("size_bytes", 0)
                                size_str = f"{fsize / 1024:.1f} KB" if fsize < 1024 * 1024 else f"{fsize / (1024 * 1024):.1f} MB"
                                lpath = att.get("local_path", "")
                                mime = att.get("mime_type", "")

                                if lpath and os.path.exists(lpath) and mime.startswith("image/"):
                                    st.image(lpath, width=280, caption=f"{fname} ({size_str}) • S3: attachments/{fname}")
                                else:
                                    st.markdown(
                                        f"""
                                        <div style="
                                            display: inline-flex;
                                            align-items: center;
                                            gap: 8px;
                                            padding: 4px 10px;
                                            background-color: #F8FAFC;
                                            border: 1px solid #E2E8F0;
                                            border-radius: 6px;
                                            font-size: 0.8rem;
                                            color: #334155;
                                            margin: 2px 4px 2px 0;
                                        ">
                                            <span>📎</span>
                                            <span style="font-weight: 600;">{fname}</span>
                                            <span style="color: #64748B; font-size: 0.74rem;">({size_str})</span>
                                            <span style="color: #0284C7; font-size: 0.72rem; background: #E0F2FE; padding: 1px 6px; border-radius: 4px;">S3: attachments/{fname}</span>
                                        </div>
                                        """,
                                        unsafe_allow_html=True,
                                    )
                if assistant_text:
                    with st.chat_message("assistant"):
                        clean_text = format_legal_badges(clean_response_metadata(assistant_text))
                        st.markdown(clean_text, unsafe_allow_html=True)

    # -------------------------------------------------------------
    # Controls: Voice, Attachments, Input Bar & Stop Generation
    # -------------------------------------------------------------
    is_generating = bool(st.session_state.get("is_generating", False))

    col_ratios = [0.06, 0.06, 0.74, 0.14] if is_split else [0.05, 0.05, 0.78, 0.12]
    prompt_cols = st.columns(col_ratios, vertical_alignment="center")

    # Left Side: Voice Recording Button
    with prompt_cols[0]:
        with st.popover("🎙", help="Record oral inquiry / voice consultation protocol"):
            st.markdown("#### Voice Consultation Protocol")
            st.caption(
                "Record an oral project inquiry or site inspection note. "
                "Audio recordings and transcription protocols are automatically synchronized to Amazon S3."
            )
            has_native_audio = hasattr(st, "audio_input")
            if has_native_audio:
                popover_audio = st.audio_input(
                    "Record Consultation Audio",
                    key="voice_audio_popover_input",
                    label_visibility="collapsed",
                )
            else:
                popover_audio = st.file_uploader(
                    "Upload Audio Protocol (.wav, .mp3)",
                    type=["wav", "mp3", "m4a", "webm", "ogg"],
                    key="voice_audio_popover_fallback",
                    label_visibility="collapsed",
                )

    # Left Side: Attachments Popover Button (Any file format)
    with prompt_cols[1]:
        with st.popover("📎", help="Upload project documentation (PDF, CAD, Drawings, Images, Specifications)"):
            st.markdown("#### Project Documentation & Attachments")
            st.caption(
                "Attach architectural drawings, CAD files, site photography, or specifications (PDF, DWG, PNG, JPG, DOCX). "
                "Stored in the project's dedicated cloud repository."
            )
            popover_files = st.file_uploader(
                "Upload Project Documentation",
                accept_multiple_files=True,
                type=None,
                key="chat_popover_attachment_uploader",
                label_visibility="collapsed",
                help="Accepts all file formats without restriction",
            )
            if popover_files:
                st.caption(f"📎 {len(popover_files)} document(s) attached.")

    # Center: Prompt Input Bar
    with prompt_cols[2]:
        prompt_submission = st.chat_input(
            "Enter technical inquiry or attach documentation...",
            accept_file="multiple",
            file_type=None,
            accept_audio=True,
            key=f"renovaite_chat_input_{'split' if is_split else 'main'}",
        )

    # Right Side: Pause/Stop Button beside the Send Button
    with prompt_cols[3]:
        stop_clicked = st.button(
            "Stop",
            key=f"pause_stop_generation_btn_{'split' if is_split else 'main'}",
            help="Immediately stop ongoing AI response generation",
            use_container_width=True,
            disabled=not is_generating,
        )

    if stop_clicked:
        st.session_state.stop_generation = True
        st.session_state.is_generating = False
        st.info("AI response generation halted.")
        st.rerun()

    # -------------------------------------------------------------
    # Collect All Attachments
    # -------------------------------------------------------------
    incoming_files = []
    if popover_files:
        incoming_files.extend(popover_files)

    if prompt_submission:
        try:
            if hasattr(prompt_submission, "files") and prompt_submission.files:
                incoming_files.extend(prompt_submission.files)
        except AttributeError:
            pass

    # Deduplicate attached files by (filename, size)
    deduped_files = []
    seen_file_keys = set()
    for f in incoming_files:
        f_name = getattr(f, "name", "")
        f_size = getattr(f, "size", 0)
        f_key = (f_name, f_size)
        if f_key not in seen_file_keys:
            seen_file_keys.add(f_key)
            deduped_files.append(f)

    # Process and upload attachments to dedicated S3 attachments/ folder
    processed_attachments = []
    if deduped_files:
        with st.spinner(f"Archiving {len(deduped_files)} document(s) in Amazon S3 repository..."):
            for f in deduped_files:
                try:
                    f_bytes = f.read() if hasattr(f, "read") else None
                    if not f_bytes:
                        continue
                    f_name = getattr(f, "name", "attachment")
                    f_mime = getattr(f, "type", "application/octet-stream") or "application/octet-stream"

                    # 1. Save locally in dedicated attachments/ folder
                    local_path = save_attachment_locally(
                        user_email=user_email,
                        project_number=project_number,
                        project_name=project_name,
                        file_bytes=f_bytes,
                        filename=f_name,
                    )
                    saved_filename = os.path.basename(local_path)

                    # 2. Upload to Amazon S3 in dedicated attachments/ folder
                    s3_res = save_attachment_to_s3(
                        user_email=user_email,
                        project_number=project_number,
                        project_name=project_name,
                        file_bytes=f_bytes,
                        filename=saved_filename,
                        mime_type=f_mime,
                    )

                    s3_key = s3_res.get("s3_key") or f"{user_email}/{project_number}_{project_name}/attachments/{saved_filename}"

                    processed_attachments.append({
                        "filename": saved_filename,
                        "original_name": f_name,
                        "size_bytes": len(f_bytes),
                        "mime_type": f_mime,
                        "local_path": local_path,
                        "s3_key": s3_key,
                    })
                except Exception as att_err:
                    print(f"[WARN] Failed to process attachment {f}: {att_err}")

    # -------------------------------------------------------------
    # Audio Handling: Voice Popover or Chat Input Audio
    # -------------------------------------------------------------
    incoming_audio = None
    if popover_audio is not None:
        incoming_audio = popover_audio
    elif prompt_submission and getattr(prompt_submission, "audio", None):
        incoming_audio = prompt_submission.audio

    if incoming_audio is not None:
        audio_bytes = incoming_audio.read() if hasattr(incoming_audio, "read") else None
        if audio_bytes:
            audio_hash = hashlib.md5(audio_bytes).hexdigest()
            last_hash = st.session_state.get("last_processed_audio_hash")
            if audio_hash != last_hash:
                st.session_state.last_processed_audio_hash = audio_hash
                audio_mime = getattr(incoming_audio, "type", "audio/wav") or "audio/wav"

                with st.spinner("Archiving audio recording in Amazon S3..."):
                    local_path = save_voice_recording_locally(
                        user_email=user_email,
                        project_number=project_number,
                        project_name=project_name,
                        audio_bytes=audio_bytes,
                        mime_type=audio_mime,
                    )
                    audio_filename = os.path.basename(local_path)

                    save_voice_recording_to_s3(
                        user_email=user_email,
                        project_number=project_number,
                        project_name=project_name,
                        audio_bytes=audio_bytes,
                        mime_type=audio_mime,
                        audio_filename=audio_filename,
                    )

                with st.spinner("Transcribing audio protocol with Gemini AI..."):
                    transcribed_text = transcribe_audio_prompt(
                        audio_bytes=audio_bytes,
                        mime_type=audio_mime,
                    )

                if transcribed_text:
                    with st.spinner("Archiving transcription protocol in Amazon S3..."):
                        local_tx_path = save_transcription_locally(
                            user_email=user_email,
                            project_number=project_number,
                            project_name=project_name,
                            transcription_text=transcribed_text,
                            audio_filename=audio_filename,
                        )
                        tx_filename = os.path.basename(local_tx_path)

                        save_transcription_to_s3(
                            user_email=user_email,
                            project_number=project_number,
                            project_name=project_name,
                            transcription_text=transcribed_text,
                            audio_filename=audio_filename,
                            transcription_filename=tx_filename,
                        )

                    st.success(f"Protocol Transcribed: \"{transcribed_text}\" (Archived in S3: `{audio_filename}` & `{tx_filename}`)")
                    _process_user_message(
                        user_message=transcribed_text,
                        user_email=user_email,
                        project_number=project_number,
                        project_name=project_name,
                        project_id=project_id,
                        project_desc=project_desc,
                        user_name=user_name,
                        audio_file=audio_filename,
                        transcription_file=tx_filename,
                        attachments=processed_attachments,
                    )
                    st.rerun()
                else:
                    st.warning("Could not detect clear speech in the recording. Please speak clearly into your microphone.")

    # -------------------------------------------------------------
    # Text Handling: Standard Text Prompt Input + Attachments
    # -------------------------------------------------------------
    text_prompt = ""
    if prompt_submission:
        if isinstance(prompt_submission, str):
            text_prompt = prompt_submission
        elif hasattr(prompt_submission, "text") and prompt_submission.text:
            text_prompt = prompt_submission.text

    if not text_prompt.strip() and processed_attachments:
        names_str = ", ".join(f"`{a['filename']}`" for a in processed_attachments[:3])
        if len(processed_attachments) > 3:
            names_str += f" and {len(processed_attachments) - 3} more"
        text_prompt = f"Please analyze the attached project documentation: {names_str}."

    if text_prompt.strip():
        _process_user_message(
            user_message=text_prompt,
            user_email=user_email,
            project_number=project_number,
            project_name=project_name,
            project_id=project_id,
            project_desc=project_desc,
            user_name=user_name,
            attachments=processed_attachments,
        )
        st.rerun()


def _process_user_message(
    user_message: str,
    user_email: str,
    project_number: int,
    project_name: str,
    project_id: str,
    project_desc: str,
    user_name: str,
    audio_file: str = "",
    transcription_file: str = "",
    attachments: Optional[List[Dict]] = None,
):
    """
    Handles retrieving latest chat history from S3 while the next question is asked,
    appending the user turn, streaming Gemini response with Pause/Stop capability,
    saving responses in JSON, and iteratively syncing to S3.
    """
    clean_msg = user_message.strip()
    if not clean_msg:
        return

    # 1. Retrieve latest chat history from S3 to formulate conversational context
    latest_history = load_chat_history(
        user_email=user_email,
        project_number=project_number,
        project_name=project_name,
        project_id=project_id,
        sync_from_s3=True,
    )
    messages = latest_history if latest_history is not None else []

    # 2. Append new user question turn
    current_turn = {
        "user": clean_msg,
        "assistant": "",
    }
    if audio_file:
        current_turn["audio_file"] = audio_file
    if transcription_file:
        current_turn["transcription_file"] = transcription_file
    if attachments:
        current_turn["attachments"] = attachments
    messages.append(current_turn)
    st.session_state.current_chat_messages = messages

    # Save to local JSON and sync to S3
    save_chat_history(
        user_email=user_email,
        project_number=project_number,
        project_name=project_name,
        project_id=project_id,
        conversations=messages,
        description=project_desc,
    )

    # 3. Retrieve latest project summary & dynamically enrich Digital Twin Context
    summary_key = f"summary_data_{project_id}"
    curr_summary = st.session_state.get(summary_key)
    if curr_summary is None:
        curr_summary = load_project_summary(
            user_email=user_email,
            project_number=project_number,
            project_name=project_name,
            project_desc=project_desc,
            user_name=user_name,
            sync_from_s3=True,
        )
        st.session_state[summary_key] = curr_summary

    param_map = {}
    if curr_summary and isinstance(curr_summary, dict):
        for p in curr_summary.get("living_parameters", []):
            if p.get("confirmed"):
                param_map[p.get("param")] = p.get("value")

    # Load questionnaire answers if available
    q_now = {}
    q_dream = {}
    try:
        from services.questionnaire_service import load_questionnaire_answers
        q_answers = load_questionnaire_answers(user_email, project_number, project_name, sync_from_s3=False)
        q_now = q_answers.get("now_twin", {})
        q_dream = q_answers.get("dream_twin", {})
    except Exception:
        pass

    # Layer 4 Deterministic Engine: Compute Renovation Plan (Delta = Dream - Now)
    plan_dict = {}
    try:
        from services.deterministic_engine import compute_renovation_plan
        plan_obj = compute_renovation_plan(
            now_twin=q_now,
            dream_twin=q_dream,
            building_metadata={
                "project_name": project_name,
                "project_desc": project_desc,
                "user_name": user_name,
                "ownership_role": user.get("ownership_role", "owner_occupier") if isinstance(user, dict) else "owner_occupier",
            },
        )
        plan_dict = plan_obj.model_dump()
    except Exception as plan_err:
        print(f"[CHAT] Plan computation notice: {plan_err}")

    project_context = {
        "project_id": project_id,
        "project_number": project_number,
        "project_name": project_name,
        "client_name": user_name or "Homeowner",
        "user_email": user_email,
        "scope_summary": project_desc or "Residential Renovation & Bedroom Modernization",
        "now_twin": {
            "building_context": "Residential Building in Germany",
            "room": param_map.get("Room Scope", param_map.get("Room Type", project_name)),
            "existing_condition": "Pre-renovation baseline state",
            "measured_parameters": {
                "effective_floor_area": q_now.get("now_floor_area", param_map.get("Effective Floor Area", "Unconfirmed")),
                "ceiling_height_m": q_now.get("now_ceiling_height", param_map.get("Ceiling Height", None)),
                "room_shape": q_now.get("now_room_shape", None),
                "subfloor_substrate": q_now.get("now_subfloor_type", param_map.get("Subfloor Substrate", "Under Evaluation")),
                "floor_covering": q_now.get("now_floor_covering", None),
                "wall_finish": q_now.get("now_wall_finish", None),
                "windows_glazing": q_now.get("now_window_glazing", None),
                "heating_system": q_now.get("now_heating_system", param_map.get("Underfloor Heating", "Checking")),
            },
            "survey_answers": q_now,
        },
        "dream_twin": {
            "target_vision": project_name,
            "planned_modernization": project_desc or "Comprehensive renovation",
            "verified_specifications": param_map,
            "target_design_style": q_dream.get("dream_design_style"),
            "color_palette": q_dream.get("dream_color_palette"),
            "flooring_choice": q_dream.get("dream_flooring_choice"),
            "wall_coating": q_dream.get("dream_wall_coating"),
            "furniture_zones": q_dream.get("dream_furniture_layout", []),
            "lighting_concept": q_dream.get("dream_lighting_concept"),
            "window_goal": q_dream.get("dream_window_shading_goal"),
            "budget_scope": q_dream.get("dream_budget_scope"),
            "design_answers": q_dream,
            "status": "In Planning / Advisory",
        },
        "renovation_plan_delta": plan_dict,
        "guardrails": {
            "must_keep_elements": [],
            "budget_limit_eur": None,
            "site_restrictions": ["German GEG/DIN standards compliance", "Standard quiet hours (Ruhezeiten)"],
        },
    }

    st.session_state.is_generating = True
    st.session_state.stop_generation = False

    def should_stop():
        return bool(st.session_state.get("stop_generation", False))

    with st.chat_message("assistant"):
        message_placeholder = st.empty()
        full_reply = ""
        try:
            for chunk in generate_chat_response_stream(
                messages=messages,
                project_name=project_name,
                project_description=project_desc,
                user_name=user_name,
                project_context=project_context,
                summary_data=curr_summary,
                stop_check=should_stop,
            ):
                if should_stop():
                    full_reply += "\n\n*(AI generation halted by user)*"
                    break
                full_reply += chunk
                cleaned_preview = format_legal_badges(clean_response_metadata(full_reply))
                message_placeholder.markdown(cleaned_preview + " ▌", unsafe_allow_html=True)
            cleaned_final = format_legal_badges(clean_response_metadata(full_reply))
            message_placeholder.markdown(cleaned_final, unsafe_allow_html=True)
        except Exception:
            full_reply = generate_chat_response(
                messages=messages,
                project_name=project_name,
                project_description=project_desc,
                user_name=user_name,
                project_context=project_context,
                summary_data=curr_summary,
            )
            cleaned_final = format_legal_badges(clean_response_metadata(full_reply))
            message_placeholder.markdown(cleaned_final, unsafe_allow_html=True)
        finally:
            st.session_state.is_generating = False

    # 4. Update turn with assistant response
    current_turn["assistant"] = clean_response_metadata(full_reply)
    st.session_state.current_chat_messages = messages

    # 5. Save chat responses in local JSON and iteratively update in S3
    save_chat_history(
        user_email=user_email,
        project_number=project_number,
        project_name=project_name,
        project_id=project_id,
        conversations=messages,
        description=project_desc,
    )

    # 6. Continuously maintain and update executive project summary & specifications
    try:
        from services.summary_service import synthesize_summary_with_ai, save_project_summary
        summary_key = f"summary_data_{project_id}"
        curr_summary = st.session_state.get(summary_key)
        updated_summary = synthesize_summary_with_ai(
            messages=messages,
            project_name=project_name,
            project_number=project_number,
            project_desc=project_desc,
            user_name=user_name,
            current_summary=curr_summary,
        )
        save_project_summary(user_email, project_number, project_name, updated_summary)
        st.session_state[summary_key] = updated_summary
    except Exception as sum_err:
        print(f"[SUMMARY] Real-time summary update notice: {sum_err}")
