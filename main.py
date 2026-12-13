# Central Streamlit orchestrator & entry point
"""
Central orchestrator and Streamlit entry point for RenovAIte Germany.
Manages application routing across:
1. User Authentication (Login & Registration)
2. Personal Project Dashboard (Multi-project portfolio)
3. Project-Wise Conversational AI (Powered by Google Gemini)
Execute with: streamlit run main.py
"""

import time
from pathlib import Path
import streamlit as st
from services.i18n import t
try:
    from state import init_session_state
except (ImportError, AttributeError):
    import state
    init_session_state = getattr(state, "init_session_state", lambda: None)
from views.auth_view import render_auth_view
from views.dashboard_view import render_dashboard_view
from views.chat_view import render_chat_view
from views.create_project_view import render_create_project_view


USER_CHECK_SECONDS = 300


def load_custom_theme():
    """Injects external CSS stylesheet for custom cards, typography, and architectural UI."""
    css_path = Path(__file__).parent / "assets" / "style.css"
    if css_path.exists():
        st.markdown(f"<style>{css_path.read_text(encoding='utf-8')}</style>", unsafe_allow_html=True)


def main():
    st.set_page_config(
        page_title="RenovAIte",
        page_icon=str(Path(__file__).parent / "assets" / "logo.svg"),
        layout="wide",
        initial_sidebar_state="auto",
    )

    load_custom_theme()
    init_session_state()
    from views.ui import language_switch
    language_switch()

    # Synchronize local SQLite user cache with authoritative AWS S3 storage
    if not st.session_state.get("s3_initial_user_sync_done"):
        try:
            from services.auth_service import sync_local_users_with_s3
            sync_local_users_with_s3()
            st.session_state["s3_initial_user_sync_done"] = True
        except Exception as e:
            print(f"[MAIN] S3 user sync warning: {e}")

    # -------------------------------------------------------------
    # Application View Routing & Session Gating against AWS S3
    # -------------------------------------------------------------
    current_user = st.session_state.get("authenticated_user")

    # If user is logged in, verify their account still exists in AWS S3
    # (checked at most every USER_CHECK_SECONDS per session: each check is a ~0.6 s S3 round trip)
    if current_user and isinstance(current_user, dict):
        user_email = current_user.get("email", "")
        last_check = st.session_state.get("s3_user_check_at", 0.0)
        if user_email and time.time() - last_check > USER_CHECK_SECONDS:
            st.session_state["s3_user_check_at"] = time.time()
            try:
                from services.s3_storage_service import user_exists_in_s3, get_aws_config
                cfg = get_aws_config()
                if cfg.get("is_configured") and not user_exists_in_s3(user_email):
                    from state import logout
                    logout()
                    st.warning(t("Your session has ended. Please sign in again."))
                    render_auth_view()
                    return
            except Exception:
                pass

    # 1. Unauthenticated -> Login / Registration
    if not current_user or st.session_state.app_view == "auth":
        pg = st.navigation(
            [st.Page(render_auth_view, title=t("Authentication"), url_path="login")],
            position="hidden",
        )
        pg.run()
        return

    # 2. Project-Wise Conversational AI Workspace
    if st.session_state.app_view == "chat":
        render_chat_view()
        return

    # 3. 6-Step Bedroom Intake Wizard (New Project Intake or Edit Form)
    if st.session_state.app_view == "create_project":
        render_create_project_view()
        return

    # 4. Default: User Project Dashboard
    pg = st.navigation(
        [st.Page(render_dashboard_view, title=t("Portfolio Dashboard"), url_path="dashboard")],
        position="hidden",
    )
    pg.run()


if __name__ == "__main__":
    main()
