# Projects overview
"""
The signed-in user's renovation projects: start a new one, open, edit the intake
form, or delete.
"""

import streamlit as st

from services.i18n import t
from services.project_service import create_project, delete_project, get_user_projects
from services.question_relevance import SCOPE_TOPICS, suggested_scope
from services.questionnaire_service import save_scope
from views import ui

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
        st.session_state.current_chat_messages = load_chat_history(
            user_email=user_email,
            project_number=project.get("project_number", 1),
            project_name=project.get("project_name", ""),
            project_id=project["id"],
        )
        st.session_state.app_view = "chat"


def get_room_icon(project_name: str) -> str:
    """A simple room icon from the project name."""
    name_l = (project_name or "").lower()
    for words, icon in (
        (["baby", "nursery", "kind", "child", "kid", "infant"], "🧸"),
        (["grand", "senior", "elder", "oma", "opa", "barrier"], "🪑"),
        (["bath", "bad", "wc", "shower", "dusche"], "🛁"),
        (["kitchen", "küche", "dining"], "🍳"),
        (["living", "wohn", "lounge"], "🛋️"),
        (["office", "study", "arbeitszimmer", "desk"], "💼"),
        (["window", "fenster", "insulat", "dämm", "roof", "dach", "facade", "fassade", "heating", "heizung"], "🏠"),
        (["bed", "guest", "master", "schlafzimmer"], "🛏️"),
    ):
        if any(w in name_l for w in words):
            return icon
    return "🏠"


def _hide_sidebar():
    st.markdown(
        "<style>[data-testid='stSidebar'],[data-testid='stSidebarCollapsedControl'],"
        "[data-testid='collapsedControl']{display:none !important;}</style>",
        unsafe_allow_html=True,
    )


OTHER_WORK = "Other work"


def _new_project_form(user):
    """
    Starts a project. This is the only place that asks what to renovate: My building builds its
    questions on it. If the text doesn't say what kind of work it is, the form asks for it.
    """
    user_email = user.get("email", "")
    ask_work = st.session_state.get("new_project_ask_work", False)
    with st.container(border=True):
        ui.section(t("Start a new project"), t("Name the room or the work, and tell us what you have in mind."))
        with st.form("new_project_form", border=False):
            name = st.text_input(t("What do you want to renovate?"), key="new_project_name",
                                 placeholder=t("e.g. Bathroom, Kids room, Windows of the whole house")).strip()
            desc = st.text_area(t("What would you like to change?"), height=100, key="new_project_desc",
                                placeholder=t("e.g. New floor tiles, brighter lighting, and I'd like to replace the old windows.")).strip()
            picked = []
            if ask_work:
                picked = st.pills(t("What kind of work is it? Choose all that apply."), [*SCOPE_TOPICS, OTHER_WORK],
                                  selection_mode="multi", format_func=t, key="new_project_work") or []
            c1, c2, _ = st.columns([0.25, 0.25, 0.5])
            submitted = c1.form_submit_button(t("Create project"), type="primary", use_container_width=True)
            cancelled = c2.form_submit_button(t("Cancel"), use_container_width=True)

    if cancelled:
        st.session_state.show_new_project_form = False
        st.session_state.new_project_ask_work = False
        st.rerun()
    if submitted:
        if not name:
            st.error(t("Please say what you want to renovate."))
            return
        if not desc:
            st.error(t("Please describe what you would like to change."))
            return
        if not picked and not suggested_scope({}, name, desc):
            if ask_work:
                st.error(t("Please choose what kind of work it is."))
                return
            st.session_state.new_project_ask_work = True
            st.rerun()
        new_proj = create_project(user_id=user["id"], project_name=name, description=desc, user_email=user_email)
        st.session_state.show_new_project_form = False
        st.session_state.new_project_ask_work = False
        try:
            from services.questionnaire_service import get_or_create_project_questionnaires
            with ui.busy(t("Setting up your project...")):
                get_or_create_project_questionnaires(
                    user_email=user_email,
                    project_number=new_proj.get("project_number", 1),
                    project_name=name,
                    project_description=desc,
                    user_name=user.get("full_name", ""),
                )
                if picked:
                    # "Other work" is named after what the user wrote in the first field.
                    save_scope(user_email, new_proj.get("project_number", 1), name,
                               [name if p == OTHER_WORK else p for p in picked], desc)
        except Exception as err:
            print(f"[PROJECT_CREATION] Questionnaire pre-generation notice: {err}")
        try:
            from services.suggestion_service import generate_starter_suggestions
            with ui.busy(t("Preparing suggestions for your project...")):
                generate_starter_suggestions(user_email, new_proj.get("project_number", 1), name, desc)
        except Exception as err:
            print(f"[PROJECT_CREATION] Suggestion generation notice: {err}")
        open_project_chat(new_proj, user_email)
        st.rerun()


def _project_card(user, proj, fallback_number):
    user_email = user.get("email", "")
    p_num = proj.get("project_number") or fallback_number
    p_name = proj.get("project_name") or t("Untitled project")
    p_desc = proj.get("description") or ""
    msgs = proj.get("message_count", 0)
    started = (proj.get("created_at") or "")[:10]

    with st.container(border=True):
        c_icon, c_main, c_open, c_more = st.columns([0.07, 0.65, 0.16, 0.12], vertical_alignment="center")
        c_icon.markdown(f"<div class='rv-room-icon'>{get_room_icon(p_name)}</div>", unsafe_allow_html=True)
        meta = []
        if msgs:
            meta.append(t("{n} messages", n=msgs) if msgs != 1 else t("1 message"))
        if started:
            meta.append(t("started {date}", date=started))
        c_main.markdown(
            f"<div class='rv-proj-name'>{ui.esc(p_name)}</div>"
            + (f"<div class='rv-proj-desc'>{ui.esc(p_desc)}</div>" if p_desc else "")
            + f"<div class='rv-proj-meta'>{ui.esc(' · '.join(meta))}</div>",
            unsafe_allow_html=True,
        )
        if c_open.button(t("Open"), key=f"open_chat_{proj['id']}", type="primary", use_container_width=True):
            open_project_chat(proj, user_email)
            st.rerun()
        with c_more.popover(t("More"), use_container_width=True):
            if st.button(t("Edit intake form"), key=f"edit_form_{proj['id']}", use_container_width=True):
                from state import load_project_into_wizard
                load_project_into_wizard(proj, edit_mode=True)
                st.session_state.app_view = "create_project"
                st.rerun()
            st.caption(t("Deleting removes the chat, answers and documents."))
            if st.button(t("Delete project"), key=f"del_proj_{proj['id']}", use_container_width=True):
                if delete_project(proj["id"], user["id"], user_email):
                    st.toast(t("Deleted {name}", name=p_name))
                    st.rerun()


def prepare_dashboard(user):
    """
    Loads the user's projects (synced from S3 at most every few minutes) and, once per session,
    mirrors the profile and projects that aren't in S3 yet. Returns the projects.
    """
    user_email = user.get("email", "")
    projects = get_user_projects(user["id"], user_email=user_email)
    if not st.session_state.get(f"s3_synced_user_{user_email}"):
        try:
            from services.s3_storage_service import sync_new_project_to_s3, sync_user_profile_to_s3
            sync_user_profile_to_s3(user_email=user_email, full_name=user.get("full_name", ""),
                                    user_id=user["id"], created_at=user.get("created_at"))
            for p in (p for p in projects if p.get("s3_sync_status") != "synced"):
                sync_new_project_to_s3(user_email=user_email, project_number=p.get("project_number", 1),
                                       project_name=p.get("project_name", ""), project_id=p.get("id", ""),
                                       description=p.get("description", ""), user_id=user["id"],
                                       created_at=p.get("created_at"))
            st.session_state[f"s3_synced_user_{user_email}"] = True
        except Exception:
            pass
    return projects


def render_dashboard_view():
    """Renders the signed-in user's project list."""
    # Right after signing in, the login form would show until this page is drawn; keep it covered.
    if st.session_state.pop("cover_next_page", False):
        with ui.busy(t("Signing you in..."), cover=True):
            _render_dashboard()
    else:
        _render_dashboard()


def _render_dashboard():
    user = st.session_state.get("authenticated_user")
    if not user:
        st.session_state.app_view = "auth"
        st.rerun()
        return
    user_email = user.get("email", "")
    _hide_sidebar()

    # Brand bar
    b1, b2 = st.columns([0.75, 0.25], vertical_alignment="center")
    b1.markdown(
        "<div style='display:flex;align-items:center;gap:10px'>"
        "<svg width='26' height='26' viewBox='0 0 24 24' fill='none' stroke='#B4532A' stroke-width='2' "
        "stroke-linecap='round' stroke-linejoin='round'><path d='M3 10.5 12 3l9 7.5'/><path d='M5 9v11h14V9'/>"
        "<path d='M10 20v-6h4v6'/></svg>"
        "<span class='rv-brand-name'>RenovAIte</span></div>",
        unsafe_allow_html=True,
    )
    with b2:
        u1, u2 = st.columns([0.55, 0.45], vertical_alignment="center")
        u1.markdown(f"<div style='text-align:right;color:#5F6B72;font-size:0.9rem'>{ui.esc(user.get('full_name', ''))}</div>",
                    unsafe_allow_html=True)
        if u2.button(t("Log out"), key="logout_btn", use_container_width=True):
            logout()
            st.rerun()
    st.write("")

    projects = prepare_dashboard(user)

    showing_form = st.session_state.get("show_new_project_form", False)
    actions = ui.page_header(
        t("Your projects"),
        t("Plan your renovation step by step: costs, legal checks, funding and offers in one place."),
        actions=1 if projects and not showing_form else 0,
    )
    if actions and actions[0].button(t("New project"), icon=":material/add:", type="primary",
                                     use_container_width=True, key="toggle_create_proj_btn"):
        st.session_state.show_new_project_form = True
        st.rerun()

    if showing_form:
        _new_project_form(user)
        st.write("")
        if projects:
            ui.section(t("Your previous projects"))

    if not projects:
        if not showing_form:
            with st.container(border=True):
                ui.section(t("Start your first project"))
                st.markdown("\n".join([
                    "1. " + t("**Describe your room** — size, windows, heating, a photo"),
                    "2. " + t("**Choose what to change** — floor, walls, windows, light and more"),
                    "3. " + t("**See your offers** — different materials and prices, with before and after pictures"),
                    "4. " + t("**Choose one** — we email it to you, with a brief to send to contractors"),
                ]))
                c1, _ = st.columns([0.25, 0.75])
                if c1.button(t("Start a project"), type="primary", use_container_width=True, key="empty_state_create_btn"):
                    st.session_state.show_new_project_form = True
                    st.rerun()
        return

    for idx, proj in enumerate(projects):
        _project_card(user, proj, len(projects) - idx)
