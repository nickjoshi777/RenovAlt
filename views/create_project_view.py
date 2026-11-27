# 6-Step Bedroom Intake Wizard View Orchestrator
"""
Renders the complete 6-step intake wizard for bedroom modernization projects:
- Step 1: User & Account Information
- Step 2: Building & Project Information (Address, PLZ, Federal State, Typology)
- Step 3: Bedroom Identification & Usage
- Step 4: Existing Bedroom Baseline (Now Twin & Photo Uploads)
- Step 5: Envisioned Bedroom Concept (Dream Twin Vision & Materials)
- Step 6: Guardrails, Constraints & Review / Submission

Coordinates top progress tracker, step dispatching, and previous/next navigation.
"""

import streamlit as st
from views.navigation import render_top_navigation, render_bottom_navigation
from views.step_1_user import render_step_1
from views.step_2_building import render_step_2
from views.step_3_bedroom import render_step_3
from views.step_4_now_twin import render_step_4
from views.step_5_dream_twin import render_step_5
from views.step_6_guardrails import render_step_6


def render_create_project_view():
    """Renders the comprehensive 6-step bedroom intake wizard with stepper navigation."""
    user = st.session_state.get("authenticated_user")
    if not user:
        st.session_state.app_view = "auth"
        st.rerun()
        return

    # Hide sidebar / navigation bar during wizard for a clean, full-width intake experience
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

    # 1. Top Navigation & Progress Tracker
    render_top_navigation()

    # 2. Step View Dispatcher
    step_renderers = {
        1: render_step_1,
        2: render_step_2,
        3: render_step_3,
        4: render_step_4,
        5: render_step_5,
        6: render_step_6,
    }

    current_step = st.session_state.get("current_step", 1)
    renderer = step_renderers.get(current_step, render_step_1)
    renderer()

    # 3. Bottom Previous / Next Controls
    render_bottom_navigation()
