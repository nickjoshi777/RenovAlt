# User Project Dashboard View
"""
User Project Dashboard displaying personal renovation projects,
support for multiple projects per user, direct project creation,
and opening individual project chatbot sessions.
"""

import streamlit as st
from services.project_service import get_user_projects, create_project, delete_project
from services.chat_service import get_project_directory
from services.questionnaire_service import load_questionnaire_answers

try:
    from state import logout, open_project_chat
except (ImportError, AttributeError):
    import state

    def logout():
        if hasattr(state, "logout"):
            return state.logout()
        st.session_state.authenticated_user = None
        st.session_state.app_view = "auth"
        st.session_state.auth_mode = "login"
        st.session_state.active_project_id = None
        st.session_state.active_project = None
        st.session_state.current_chat_messages = []

    def open_project_chat(project, user_email):
        if hasattr(state, "open_project_chat"):
            return state.open_project_chat(project, user_email)
        from services.chat_service import load_chat_history
        st.session_state.active_project_id = project["id"]
        st.session_state.active_project = project
        turns = load_chat_history(
            user_email=user_email,
            project_number=project.get("project_number", 1),
            project_name=project.get("project_name", ""),
            project_id=project["id"],
        )
        st.session_state.current_chat_messages = turns
        st.session_state.app_view = "chat"


def get_room_icon(project_name: str) -> str:
    """Returns an architectural room avatar icon based on project name."""
    name_l = (project_name or "").lower()
    if any(k in name_l for k in ["baby", "nursery", "kind", "child", "infant"]):
        return "🍼"
    elif any(k in name_l for k in ["grand", "senior", "elder", "oma", "opa", "barrier"]):
        return "🧓"
    elif any(k in name_l for k in ["bath", "bad", "wc", "shower", "powder", "dusche"]):
        return "🚿"
    elif any(k in name_l for k in ["kitchen", "küche", "dining", "esszimmer"]):
        return "🍳"
    elif any(k in name_l for k in ["living", "wohn", "salon", "lounge"]):
        return "🛋️"
    elif any(k in name_l for k in ["office", "study", "arbeitszimmer", "bureau", "desk"]):
        return "💼"
    elif any(k in name_l for k in ["bed", "guest", "master", "schlafzimmer", "dorm"]):
        return "🛏️"
    return "🏠"


def render_dashboard_view():
    """Renders the personal project management dashboard for the authenticated user."""
    user = st.session_state.get("authenticated_user")
    if not user:
        st.session_state.app_view = "auth"
        st.rerun()
        return

    user_email = user.get("email", "")

    # Hide sidebar / navigation bar on the dashboard page
    st.markdown(
        """
        <style>
        [data-testid="stSidebar"],
        [data-testid="collapsedControl"] {
            display: none !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    # Top User Header Bar
    top_col_brand, top_col_user = st.columns([0.75, 0.25], vertical_alignment="center")
    with top_col_brand:
        st.markdown(
            """
            <div style="padding-top: 4px;">
                <span style="font-size: 1.15rem; font-weight: 700; color: #1E3A5F; letter-spacing: -0.01em;">
                    RenovAIte Germany
                </span>
                <span style="color: #94A3B8; margin: 0 6px;">•</span>
                <span style="color: #64748B; font-size: 0.9rem;">
                    Residential Renovation Platform
                </span>
            </div>
            """,
            unsafe_allow_html=True,
        )

    with top_col_user:
        u_info, u_btn = st.columns([0.60, 0.40], vertical_alignment="center")
        with u_info:
            st.markdown(
                f"<div style='text-align: right;'>"
                f"<span style='font-weight: 700; color: #1E293B; font-size: 0.92rem;'>{user.get('full_name', 'User')}</span>"
                f"</div>",
                unsafe_allow_html=True,
            )
        with u_btn:
            if st.button("Log Out", key="logout_btn", use_container_width=True):
                logout()
                st.rerun()

    # Branded Top Hero Banner
    st.markdown(
        """
        <div class="renovaite-hero">
            <div>
                <h2>My Renovation Projects</h2>
                <p>Plan your home renovation step by step — from your current room to your dream room, with smart AI advice and cost estimates.</p>
            </div>
            <div class="renovaite-badge">Current Room ➔ Dream Room</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # Fetch this user's persistent projects strictly by user_id
    user_projects = get_user_projects(user["id"], user_email=user_email)

    # Ensure user profile and existing projects are reflected in S3 bucket
    if not st.session_state.get(f"s3_synced_user_{user_email}"):
        try:
            from services.s3_storage_service import sync_user_profile_to_s3, sync_new_project_to_s3
            sync_user_profile_to_s3(
                user_email=user_email,
                full_name=user.get("full_name", ""),
                user_id=user["id"],
                created_at=user.get("created_at"),
            )
            for p in user_projects:
                sync_new_project_to_s3(
                    user_email=user_email,
                    project_number=p.get("project_number", 1),
                    project_name=p.get("project_name", ""),
                    project_id=p.get("id", ""),
                    description=p.get("description", ""),
                    user_id=user["id"],
                    created_at=p.get("created_at"),
                )
            st.session_state[f"s3_synced_user_{user_email}"] = True
        except Exception:
            pass

    # -------------------------------------------------------------
    # Project Creation & Action Bar
    # -------------------------------------------------------------
    act_col_title, act_col_btn = st.columns([0.7, 0.3])
    with act_col_title:
        st.markdown(f"### My Projects ({len(user_projects)})")
    with act_col_btn:
        show_creator = st.session_state.get("show_new_project_form", False)
        btn_label = "Close" if show_creator else "+ New Project"
        if st.button(btn_label, type="primary" if not show_creator else "secondary", use_container_width=True, key="toggle_create_proj_btn"):
            st.session_state.show_new_project_form = not show_creator
            st.rerun()

    # Expandable New Project Creation Form
    if st.session_state.get("show_new_project_form", False):
        with st.container(border=True):
            st.markdown(
                """
                <div style="display: flex; align-items: center; gap: 8px; margin-bottom: 4px;">
                    <span style="font-size: 1.25rem;">✨</span>
                    <h4 style="margin: 0; color: #1E3A5F; font-weight: 700;">Start a New Room Renovation</h4>
                </div>
                <div style="font-size: 0.85rem; color: #64748B; margin-bottom: 12px;">
                    Enter your room name and describe what you would like to renovate.
                </div>
                """,
                unsafe_allow_html=True,
            )

            with st.form("new_project_form", clear_on_submit=False):
                new_p_name = st.text_input(
                    "Room Name *",
                    placeholder="e.g. Baby's room, Master bedroom, Guest bathroom",
                    help="Name or type of room you want to renovate",
                    key="new_proj_name_input",
                ).strip()
                new_p_desc = st.text_area(
                    "What would you like to renovate? *",
                    placeholder="e.g. I want to soundproof the room, replace the old carpet with wooden flooring, install warm lighting, and paint the walls with healthy paints...",
                    help="Describe your ideas and what you want to change.",
                    key="new_proj_desc_input",
                    height=100,
                ).strip()

                c_create, _ = st.columns([0.45, 0.55])
                with c_create:
                    create_submitted = st.form_submit_button("⚡ Quick Start with AI ➔", type="primary", use_container_width=True)

            st.markdown(
                """
                <div style="display: flex; align-items: center; gap: 10px; margin: 10px 0 6px 0;">
                    <div style="flex: 1; height: 1px; background: #E2E8F0;"></div>
                    <span style="font-size: 0.78rem; color: #94A3B8; text-transform: uppercase; font-weight: 600;">or</span>
                    <div style="flex: 1; height: 1px; background: #E2E8F0;"></div>
                </div>
                """,
                unsafe_allow_html=True,
            )

            if st.button("📋 Open Detailed 6-Step Intake Wizard (Full Form & Photos)", use_container_width=True, key="launch_full_wizard_btn"):
                from state import reset_wizard_state
                reset_wizard_state(user)
                st.session_state.show_new_project_form = False
                st.session_state.app_view = "create_project"
                st.rerun()

            if create_submitted:
                if not new_p_name:
                    st.error("Please enter a Room Name (e.g. Baby's room, Grandfather's room).")
                elif not new_p_desc:
                    st.error("Please describe what you would like to renovate in this room.")
                else:
                    new_proj = create_project(
                        user_id=user["id"],
                        project_name=new_p_name,
                        description=new_p_desc,
                        user_email=user_email,
                    )
                    st.session_state.show_new_project_form = False

                    # Pre-generate NowTwin and DreamTwin questionnaires via AI agent
                    try:
                        from services.questionnaire_service import get_or_create_project_questionnaires
                        get_or_create_project_questionnaires(
                            user_email=user_email,
                            project_number=new_proj.get("project_number", 1),
                            project_name=new_p_name,
                            project_description=new_p_desc,
                            user_name=user.get("full_name", ""),
                        )
                    except Exception as q_gen_err:
                        print(f"[PROJECT_CREATION] Questionnaire pre-generation notice: {q_gen_err}")

                    # Navigate directly to the new project's chat
                    open_project_chat(new_proj, user_email)
                    st.rerun()

        st.markdown("<div style='height: 10px;'></div>", unsafe_allow_html=True)

    # -------------------------------------------------------------
    # Case A: Empty State (New user or no existing projects)
    # -------------------------------------------------------------
    if not user_projects and not st.session_state.get("show_new_project_form", False):
        st.markdown(
            """
            <div style="
                border: 1.5px dashed #CBD5E1;
                border-radius: 16px;
                padding: 48px 24px;
                text-align: center;
                margin: 24px 0;
                background-color: #FFFFFF;
                box-shadow: 0 2px 8px rgba(15, 23, 42, 0.03);
            ">
                <div style="
                    width: 58px;
                    height: 58px;
                    margin: 0 auto 14px auto;
                    background: linear-gradient(135deg, #EFF6FF 0%, #DBEAFE 100%);
                    border: 1.5px solid #BFDBFE;
                    border-radius: 14px;
                    display: flex;
                    align-items: center;
                    justify-content: center;
                    font-size: 1.8rem;
                ">
                    🏠
                </div>
                <h3 style="margin-bottom: 8px; color: #1E3A5F; font-size: 1.35rem; font-weight: 800; letter-spacing: -0.01em;">
                    Start Your First Renovation Project
                </h3>
                <p style="color: #64748B; max-width: 540px; margin: 0 auto 20px auto; font-size: 0.95rem; line-height: 1.55;">
                    Tell us which room you want to renovate and what you have in mind. We will help you plan the design, estimate costs, and find government grants.
                </p>
                <div style="display: flex; justify-content: center; gap: 12px; flex-wrap: wrap; margin-bottom: 20px;">
                    <span style="background: #F8FAFC; border: 1px solid #E2E8F0; padding: 6px 12px; border-radius: 8px; font-size: 0.82rem; color: #334155; font-weight: 500;">
                        1️⃣ Name your room
                    </span>
                    <span style="background: #F8FAFC; border: 1px solid #E2E8F0; padding: 6px 12px; border-radius: 8px; font-size: 0.82rem; color: #334155; font-weight: 500;">
                        2️⃣ Answer quick room questions
                    </span>
                    <span style="background: #F8FAFC; border: 1px solid #E2E8F0; padding: 6px 12px; border-radius: 8px; font-size: 0.82rem; color: #334155; font-weight: 500;">
                        3️⃣ Get cost estimates & AI advice
                    </span>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        _, btn_col1, btn_col2, _ = st.columns([0.4, 1.3, 1.3, 0.4])
        with btn_col1:
            if st.button("⚡ Quick AI Start ➔", type="primary", use_container_width=True, key="empty_state_create_btn"):
                st.session_state.show_new_project_form = True
                st.rerun()
        with btn_col2:
            if st.button("📋 6-Step Intake Wizard ➔", use_container_width=True, key="empty_state_wizard_btn"):
                from state import reset_wizard_state
                reset_wizard_state(user)
                st.session_state.app_view = "create_project"
                st.rerun()
        return

    # -------------------------------------------------------------
    # Case B: Projects Exist (Organized List / Cards)
    # -------------------------------------------------------------
    for idx, proj in enumerate(user_projects):
        p_num = proj.get("project_number") or (len(user_projects) - idx)
        p_name = proj.get("project_name") or "Untitled Project"
        p_desc = proj.get("description") or "No description provided."
        created_date = (proj.get("created_at") or "")[:10]
        msg_count = proj.get("message_count", 0)

        # Room Avatar Icon
        room_icon = get_room_icon(p_name)

        # Load questionnaire answers to compute live completion percentages
        try:
            q_answers = load_questionnaire_answers(
                user_email=user_email,
                project_number=p_num,
                project_name=p_name,
                sync_from_s3=False,
            )
            now_ans = q_answers.get("now_twin", {})
            dream_ans = q_answers.get("dream_twin", {})
            now_c = sum(1 for v in now_ans.values() if v not in (None, "", []))
            dream_c = sum(1 for v in dream_ans.values() if v not in (None, "", []))
            now_pct = min(100, int(now_c / 10 * 100)) if now_c > 0 else 0
            dream_pct = min(100, int(dream_c / 8 * 100)) if dream_c > 0 else 0
        except Exception:
            now_pct = 0
            dream_pct = 0

        # Canonical project directory path
        proj_dir = get_project_directory(user_email, p_num, p_name)

        with st.container(border=True):
            col_icon, col_main, col_actions = st.columns([0.08, 0.68, 0.24], vertical_alignment="center")

            with col_icon:
                st.markdown(
                    f"""
                    <div class="proj-icon-avatar">
                        {room_icon}
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

            with col_main:
                st.markdown(
                    f"""
                    <div style="display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 4px;">
                        <span class="proj-badge-pill badge-pill-navy">
                            PROJECT #{p_num}
                        </span>
                        <h4 style="margin: 0; color: #1E293B; font-size: 1.25rem; font-weight: 800; letter-spacing: -0.01em;">
                            {p_name}
                        </h4>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

                if p_desc and p_desc != "No description provided.":
                    st.markdown(
                        f"""
                        <div style="
                            background-color: #F8FAFC;
                            border: 1px solid #E2E8F0;
                            border-radius: 8px;
                            padding: 8px 12px;
                            color: #334155;
                            font-size: 0.85rem;
                            line-height: 1.45;
                            margin: 4px 0 8px 0;
                        ">
                            <strong style="color: #1E3A5F;">Your Goal:</strong> {p_desc}
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )

                # Simple Progress and Details
                st.markdown(
                    f"""
                    <div style="display: flex; align-items: center; gap: 14px; flex-wrap: wrap; font-size: 0.80rem; color: #64748B;">
                        <span>🏠 <strong>Current Room (Now):</strong> <span style="color: {'#15803D' if now_pct >= 80 else '#2563EB'}; font-weight: 700;">{now_pct}% filled</span></span>
                        <span>✨ <strong>Dream Room:</strong> <span style="color: {'#15803D' if dream_pct >= 80 else '#7C3AED'}; font-weight: 700;">{dream_pct}% planned</span></span>
                        <span>💬 <strong>Chat:</strong> {msg_count} message{'s' if msg_count != 1 else ''}</span>
                        <span>📅 <strong>Started:</strong> {created_date}</span>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

            with col_actions:
                st.markdown("<div style='height: 4px;'></div>", unsafe_allow_html=True)
                if st.button("Open Project →", key=f"open_chat_{proj['id']}", type="primary", use_container_width=True):
                    open_project_chat(proj, user_email)
                    st.rerun()

                if st.button("📝 Intake Form / Edit", key=f"edit_form_{proj['id']}", use_container_width=True, help="View or edit this project's 6-step intake form"):
                    from state import load_project_into_wizard
                    load_project_into_wizard(proj, edit_mode=False)
                    st.session_state.app_view = "create_project"
                    st.rerun()

                if st.button("Delete Project", key=f"del_proj_{proj['id']}", use_container_width=True):
                    if delete_project(proj["id"], user["id"], user_email):
                        st.success(f"Project '{p_name}' deleted.")
                        st.rerun()
