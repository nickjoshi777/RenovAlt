# Authentication View (Login & Registration)
"""
Professional Login and Registration interfaces for RenovAIte Germany.
Manages user onboarding, credential verification, and routing to personal dashboard.
Designed for Streamlit Light Theme with clean enterprise aesthetics.
"""

import streamlit as st
from services.auth_service import login_user, register_user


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
            border-color: #1E3A5F !important;
            box-shadow: 0 0 0 3px rgba(30, 58, 95, 0.18) !important;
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
            background: linear-gradient(180deg, #1E3A5F 0%, #2B547E 100%) !important;
            border: 1px solid #1E3A5F !important;
            box-shadow: 0 2px 6px rgba(30, 58, 95, 0.25) !important;
            transition: all 0.15s ease-in-out;
        }

        div[data-testid="stForm"] button[kind="primary"]:hover {
            background: #172E4C !important;
            border-color: #172E4C !important;
            box-shadow: 0 3px 8px rgba(30, 58, 95, 0.35) !important;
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
        # Professional Architectural Header
        st.markdown(
            """
            <div style="text-align: center; margin-bottom: 28px;">
                <div style="
                    display: inline-flex;
                    align-items: center;
                    justify-content: center;
                    width: 54px;
                    height: 54px;
                    border-radius: 14px;
                    background: linear-gradient(135deg, #1E3A5F 0%, #2B547E 100%);
                    box-shadow: 0 4px 12px rgba(30, 58, 95, 0.22);
                    margin-bottom: 14px;
                ">
                    <span style="font-size: 1.7rem; color: #FFFFFF;">📐</span>
                </div>
                <div style="display: flex; justify-content: center; gap: 8px; flex-wrap: wrap; margin-bottom: 10px;">
                    <span style="
                        background-color: #E0F2FE;
                        color: #0369A1;
                        border: 1px solid #BAE6FD;
                        border-radius: 20px;
                        font-size: 0.76rem;
                        font-weight: 700;
                        padding: 3px 12px;
                        letter-spacing: 0.5px;
                        text-transform: uppercase;
                    ">
                        🇩🇪 Frankfurt · Hesse
                    </span>
                    <span style="
                        background-color: #F1F5F9;
                        color: #475569;
                        border: 1px solid #CBD5E1;
                        border-radius: 20px;
                        font-size: 0.76rem;
                        font-weight: 700;
                        padding: 3px 12px;
                        letter-spacing: 0.4px;
                    ">
                        🏛️ DIN 276 · GEG / GModG · VOB/C
                    </span>
                </div>
                <h1 style="
                    font-size: 2.6rem;
                    font-weight: 800;
                    letter-spacing: -0.03em;
                    margin: 0 0 6px 0;
                    color: #1E3A5F;
                ">
                    RenovAIte Germany
                </h1>
                <p style="
                    color: #64748B;
                    font-size: 1.02rem;
                    margin: 0 auto;
                    max-width: 520px;
                    line-height: 1.5;
                ">
                    Residential Architectural Digital Twin & AI Advisory Platform
                </p>
                <div style="font-size: 0.78rem; color: #0284C7; font-weight: 600; margin-top: 6px;">
                    ☁ Authoritative Amazon S3 Cloud Synchronization
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        tab_login, tab_register = st.tabs(["Sign In", "Create Account"])

        # -------------------------------------------------------------
        # Tab 1: Sign In (Login)
        # -------------------------------------------------------------
        with tab_login:
            st.markdown(
                """
                <div style="margin-top: 4px; margin-bottom: 4px;">
                    <h3 style="font-size: 1.35rem; font-weight: 700; color: #0f172a; margin: 0 0 4px 0;">
                        Sign In to Your Account
                    </h3>
                    <p style="color: #64748b; font-size: 0.95rem; margin: 0;">
                        Enter your credentials to access your renovation portfolio and advisory chats.
                    </p>
                </div>
                """,
                unsafe_allow_html=True,
            )

            with st.form("login_form", clear_on_submit=False):
                login_email = st.text_input(
                    "Email Address",
                    key="login_email_input",
                    placeholder="name@example.com",
                ).strip()
                login_password = st.text_input(
                    "Password",
                    type="password",
                    key="login_pwd_input",
                    placeholder="Enter your password",
                )

                st.markdown("<div style='height: 8px;'></div>", unsafe_allow_html=True)
                login_submitted = st.form_submit_button(
                    "Sign In",
                    type="primary",
                    use_container_width=True,
                )

            if login_submitted:
                if not login_email or not login_password:
                    st.error("Please enter both email address and password.")
                else:
                    success, message, user_data = login_user(login_email, login_password)
                    if success and user_data:
                        st.session_state.authenticated_user = user_data
                        st.session_state.app_view = "dashboard"
                        st.success("Authentication successful. Redirecting to your dashboard...")
                        st.rerun()
                    else:
                        st.error(message)

        # -------------------------------------------------------------
        # Tab 2: Create Account (Registration)
        # -------------------------------------------------------------
        with tab_register:
            st.markdown(
                """
                <div style="margin-top: 4px; margin-bottom: 4px;">
                    <h3 style="font-size: 1.35rem; font-weight: 700; color: #0f172a; margin: 0 0 4px 0;">
                        Create Your Account
                    </h3>
                    <p style="color: #64748b; font-size: 0.95rem; margin: 0;">
                        Register to plan, evaluate, and manage your residential modernization projects.
                    </p>
                </div>
                """,
                unsafe_allow_html=True,
            )

            with st.form("register_form", clear_on_submit=False):
                reg_name = st.text_input(
                    "Full Name",
                    key="reg_name_input",
                    placeholder="e.g. Thomas Müller",
                ).strip()
                reg_email = st.text_input(
                    "Email Address",
                    key="reg_email_input",
                    placeholder="name@example.com",
                ).strip()
                reg_password = st.text_input(
                    "Password (minimum 6 characters)",
                    type="password",
                    key="reg_pwd_input",
                    placeholder="Create a secure password",
                )
                reg_confirm_password = st.text_input(
                    "Confirm Password",
                    type="password",
                    key="reg_confirm_pwd_input",
                    placeholder="Re-enter your password",
                )

                st.markdown("<div style='height: 8px;'></div>", unsafe_allow_html=True)
                reg_submitted = st.form_submit_button(
                    "Create Account",
                    type="primary",
                    use_container_width=True,
                )

            if reg_submitted:
                if not reg_name or not reg_email or not reg_password:
                    st.error("Please fill in all mandatory fields.")
                elif reg_password != reg_confirm_password:
                    st.error("Passwords do not match. Please verify your password entry.")
                else:
                    success, message, user_data = register_user(reg_name, reg_email, reg_password)
                    if success and user_data:
                        st.session_state.authenticated_user = user_data
                        st.session_state.app_view = "dashboard"
                        st.success("Account created successfully. Redirecting to your dashboard...")
                        st.rerun()
                    else:
                        st.error(message)

        st.markdown(
            """
            <div style="text-align: center; margin-top: 36px; color: #94A3B8; font-size: 0.76rem; line-height: 1.6;">
                RenovAIte Germany • Frankfurt University of Applied Sciences<br>
                Module: Project HIS WS26/27 • Supervisor: Prof. Dr. Matteo Marouf<br>
                Baseline: RenovAIte_SRS_v1.0 • DIN 276 / DIN 277 / VOB/C / GModG Annex 7
            </div>
            """,
            unsafe_allow_html=True,
        )
