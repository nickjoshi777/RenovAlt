# Authentication View (Login & Registration)
"""
Professional Login and Registration interfaces for RenovAIte Germany.
Manages user onboarding, credential verification, and routing to personal dashboard.
Designed for Streamlit Light Theme with clean enterprise aesthetics.
"""

from html import escape

import streamlit as st
from services.auth_service import login_user, register_user
from services.i18n import t


def _load_projects_then_open(user):
    """
    Loads the user's projects while the login page is still showing, behind a loading screen.
    Otherwise the login form stays visible next to the half-drawn projects page until loading ends.
    """
    from views import ui
    from views.dashboard_view import prepare_dashboard
    with ui.busy(t("Signing you in..."), cover=True):
        try:
            prepare_dashboard(user)
        except Exception as err:
            print(f"[AUTH] Preparing projects failed: {err}")
    st.session_state.cover_next_page = True  # the projects page keeps the cover until it's drawn
    st.rerun()


def render_auth_view():
    """Renders the professional enterprise Login and Registration view."""
    # Custom CSS for spacious, enterprise-grade authentication interface
    st.markdown(
        """
        <style>
        /* Hide sidebar on authentication screen */
        [data-testid="stSidebar"] {
            display: none !important;
        }

        /* Auth Container Sizing and Card Elevation */
        div[data-testid="stForm"] {
            background-color: #ffffff !important;
            border: 1px solid #e2e8f0 !important;
            border-radius: 14px !important;
            padding: 32px 36px !important;
            box-shadow: 0 4px 16px rgba(15, 23, 42, 0.04) !important;
            margin-top: 12px !important;
        }

        /* Input Fields: High-contrast, sharp, and clearly defined boxes */
        div[data-baseweb="input"] {
            background-color: #ffffff !important;
            border: 1.5px solid #94a3b8 !important;
            border-radius: 8px !important;
            min-height: 48px !important;
            box-shadow: 0 1px 2px rgba(15, 23, 42, 0.05) !important;
            transition: border-color 0.15s ease, box-shadow 0.15s ease !important;
        }

        div[data-baseweb="input"]:hover {
            border-color: #64748b !important;
        }

        div[data-baseweb="input"]:focus-within {
            border-color: #0F4C5C !important;
            box-shadow: 0 0 0 3px rgba(15, 76, 92, 0.18) !important;
            background-color: #ffffff !important;
        }

        div[data-baseweb="base-input"] {
            background-color: transparent !important;
            border: none !important;
        }

        div[data-baseweb="input"] input {
            background-color: transparent !important;
            border: none !important;
            outline: none !important;
            box-shadow: none !important;
            color: #1E293B !important;
            font-size: 1.05rem !important;
            font-weight: 500 !important;
            padding: 10px 14px !important;
            line-height: 1.5 !important;
        }

        div[data-baseweb="input"] input::placeholder {
            color: #64748b !important;
            font-size: 0.96rem !important;
            opacity: 1 !important;
        }

        /* High-Contrast, Professional Field Labels */
        div[data-testid="stWidgetLabel"] label,
        div[data-testid="stWidgetLabel"] p,
        div[data-testid="stForm"] label {
            font-size: 0.98rem !important;
            font-weight: 700 !important;
            color: #1E293B !important;
            margin-bottom: 6px !important;
        }

        /* Submit Buttons: Prominent, authoritative primary styling */
        div[data-testid="stForm"] button[kind="primary"] {
            min-height: 48px !important;
            border-radius: 9px !important;
            font-size: 1.02rem !important;
            font-weight: 600 !important;
            letter-spacing: 0.2px !important;
            background: linear-gradient(180deg, #0F4C5C 0%, #2B547E 100%) !important;
            border: 1px solid #0F4C5C !important;
            box-shadow: 0 2px 6px rgba(15, 76, 92, 0.25) !important;
            transition: all 0.15s ease-in-out;
        }

        div[data-testid="stForm"] button[kind="primary"]:hover {
            background: #172E4C !important;
            border-color: #172E4C !important;
            box-shadow: 0 3px 8px rgba(15, 76, 92, 0.35) !important;
        }

        /* Tab Navigation Typography */
        div[data-testid="stTabs"] button[role="tab"] {
            font-size: 1.02rem !important;
            font-weight: 600 !important;
            color: #64748b !important;
            padding: 12px 24px !important;
        }

        div[data-testid="stTabs"] button[role="tab"][aria-selected="true"] {
            color: #2563eb !important;
            border-bottom-color: #2563eb !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    # Centered layout with generous width (approx. 720px - 760px)
    _, center_col, _ = st.columns([0.15, 0.70, 0.15])

    with center_col:
        st.markdown(
            f"""
            <div style="text-align:center;margin:28px 0 24px">
                <svg width="46" height="46" viewBox="0 0 24 24" fill="none" stroke="#B4532A" stroke-width="1.9"
                     stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                    <path d="M3 10.5 12 3l9 7.5"/><path d="M5 9v11h14V9"/><path d="M10 20v-6h4v6"/>
                </svg>
                <h1 class="rv-title" style="font-size:2.4rem;margin-top:8px">RenovAIte</h1>
                <p class="rv-sub" style="max-width:480px;margin:8px auto 0">
                    {escape(t("Your AI companion for renovating and financing an older home in Germany: costs, legal checks, funding and offers, step by step."))}
                </p>
            </div>
            """,
            unsafe_allow_html=True,
        )

        tab_login, tab_register = st.tabs([t("Sign In"), t("Create Account")])

        # -------------------------------------------------------------
        # Tab 1: Sign In (Login)
        # -------------------------------------------------------------
        with tab_login:
            st.markdown(
                f"""
                <div style="margin-top: 4px; margin-bottom: 4px;">
                    <h3 style="font-size: 1.35rem; font-weight: 700; color: #0f172a; margin: 0 0 4px 0;">
                        {escape(t("Sign In to Your Account"))}
                    </h3>
                    <p style="color: #64748b; font-size: 0.95rem; margin: 0;">
                        {escape(t("Enter your credentials to access your renovation portfolio and advisory chats."))}
                    </p>
                </div>
                """,
                unsafe_allow_html=True,
            )

            with st.form("login_form", clear_on_submit=False):
                login_email = st.text_input(
                    t("Email Address"),
                    key="login_email_input",
                    placeholder="name@example.com",
                ).strip()
                login_password = st.text_input(
                    t("Password"),
                    type="password",
                    key="login_pwd_input",
                    placeholder=t("Enter your password"),
                )

                st.markdown("<div style='height: 8px;'></div>", unsafe_allow_html=True)
                login_submitted = st.form_submit_button(
                    t("Sign In"),
                    type="primary",
                    use_container_width=True,
                )

            if login_submitted:
                if not login_email or not login_password:
                    st.error(t("Please enter both email address and password."))
                else:
                    success, message, user_data = login_user(login_email, login_password)
                    if success and user_data:
                        st.session_state.authenticated_user = user_data
                        st.session_state.app_view = "dashboard"
                        _load_projects_then_open(user_data)
                    else:
                        st.error(t(message))

        # -------------------------------------------------------------
        # Tab 2: Create Account (Registration)
        # -------------------------------------------------------------
        with tab_register:
            st.markdown(
                f"""
                <div style="margin-top: 4px; margin-bottom: 4px;">
                    <h3 style="font-size: 1.35rem; font-weight: 700; color: #0f172a; margin: 0 0 4px 0;">
                        {escape(t("Create Your Account"))}
                    </h3>
                    <p style="color: #64748b; font-size: 0.95rem; margin: 0;">
                        {escape(t("Register to plan, evaluate, and manage your residential modernization projects."))}
                    </p>
                </div>
                """,
                unsafe_allow_html=True,
            )

            with st.form("register_form", clear_on_submit=False):
                reg_name = st.text_input(
                    t("Full Name"),
                    key="reg_name_input",
                    placeholder=t("e.g. Thomas Müller"),
                ).strip()
                reg_email = st.text_input(
                    t("Email Address"),
                    key="reg_email_input",
                    placeholder="name@example.com",
                ).strip()
                reg_password = st.text_input(
                    t("Password (minimum 6 characters)"),
                    type="password",
                    key="reg_pwd_input",
                    placeholder=t("Create a secure password"),
                )
                reg_confirm_password = st.text_input(
                    t("Confirm Password"),
                    type="password",
                    key="reg_confirm_pwd_input",
                    placeholder=t("Re-enter your password"),
                )

                st.markdown("<div style='height: 8px;'></div>", unsafe_allow_html=True)
                reg_submitted = st.form_submit_button(
                    t("Create Account"),
                    type="primary",
                    use_container_width=True,
                )

            if reg_submitted:
                if not reg_name or not reg_email or not reg_password:
                    st.error(t("Please fill in all mandatory fields."))
                elif reg_password != reg_confirm_password:
                    st.error(t("Passwords do not match. Please verify your password entry."))
                else:
                    success, message, user_data = register_user(reg_name, reg_email, reg_password)
                    if success and user_data:
                        st.session_state.authenticated_user = user_data
                        st.session_state.app_view = "dashboard"
                        _load_projects_then_open(user_data)
                    else:
                        st.error(t(message))
