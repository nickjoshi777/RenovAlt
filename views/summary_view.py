# Executive Project Summary & Specifications View
"""
Renders the interactive Executive Project Summary & Progress Dashboard powered by the
'Summarizer' AI Agent (Google Gemini).
Thoroughly analyzes all project JSON files (chat_history.json, questionnaire_answers.json,
project_info.json) to dynamically display:
- Project Objectives (target vision, design styles, color harmony, budget intent)
- Key Components (trades matrix, materials, subfloor, wall coatings, windows, HVAC)
- Progress (overall specification readiness %, 5-phase pipeline tracker)
- Milestones (chronological progress-to-date events)
- Latest Updates (recent developments extracted from latest JSON entries)
- Current Status (lifecycle stage, status pill, subsidy eligibility)

Continuously and iteratively updates as the project evolves and new information
is added to the JSON files.
"""

import os
from datetime import datetime
from typing import Dict, List, Optional
import streamlit as st

from services.summarizer_agent import (
    run_summarizer_agent,
    collect_project_json_payload,
)
from services.summary_service import (
    load_project_summary,
    save_project_summary,
    ensure_summary_dashboard_schema,
)


def render_interactive_summary_window(
    user_email: str,
    project: Dict,
    messages: List[Dict],
    user_name: str = "",
):
    """
    Renders the executive project summary window component powered by the Summarizer AI Agent.
    Triggered upon clicking on the Project Summary section in the navigation bar.
    Thoroughly analyzes the project JSON files and presents an interactive dashboard.
    """
    project_id = project.get("id", "")
    project_number = project.get("project_number", 1)
    project_name = project.get("project_name", "Renovation Project")
    project_desc = project.get("description", "")

    # Check for force re-analysis trigger
    force_key = f"force_refresh_summary_{project_id}"
    force_refresh = st.session_state.pop(force_key, False)

    # -------------------------------------------------------------
    # 1. Trigger Summarizer AI Agent to Analyze Project JSON Data
    # -------------------------------------------------------------
    summary_key = f"summary_data_{project_id}"

    # Run Summarizer AI Agent
    with st.spinner("Summarizer AI Agent analyzing project JSON files and updating dashboard..."):
        summary = run_summarizer_agent(
            user_email=user_email,
            project_number=project_number,
            project_name=project_name,
            project_desc=project_desc,
            user_name=user_name,
            force_refresh=force_refresh,
        )

    st.session_state[summary_key] = summary

    # -------------------------------------------------------------
    # 2. Blank State: When there is nothing to summarize yet
    # -------------------------------------------------------------
    if summary.get("is_empty", False):
        st.markdown(
            f"""
            <div style="
                border: 1.5px dashed #CBD5E1;
                border-radius: 12px;
                padding: 48px 24px;
                text-align: center;
                margin: 20px 0;
                background-color: #FFFFFF;
                box-shadow: 0 1px 3px rgba(15, 23, 42, 0.03);
            ">
                <div style="margin-bottom: 12px;">
                    <svg width="44" height="44" viewBox="0 0 24 24" fill="none" stroke="#64748B" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">
                        <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"></path>
                        <polyline points="14 2 14 8 20 8"></polyline>
                        <line x1="16" y1="13" x2="8" y2="13"></line>
                        <line x1="16" y1="17" x2="8" y2="17"></line>
                        <polyline points="10 9 9 9 8 9"></polyline>
                    </svg>
                </div>
                <h3 style="margin-bottom: 8px; color: #1E293B; font-size: 1.3rem; font-weight: 700;">
                    Project Summary
                </h3>
                <p style="color: #64748B; max-width: 560px; margin: 0 auto; font-size: 0.95rem; line-height: 1.55;">
                    There is nothing to summarize yet as consultation and survey data collection have not begun for this project.<br>
                    As the project progresses and new information is added to the project files, the <strong>Summarizer</strong> AI agent will continuously and iteratively update this dashboard.
                </p>
                {f'<div style="background: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 8px; padding: 10px 14px; max-width: 560px; margin: 16px auto 0 auto; text-align: left; font-size: 0.86rem; color: #334155;"><strong style="color: #1E3A5F;">Renovation Idea:</strong> {project_desc}</div>' if project_desc else ''}
            </div>
            """,
            unsafe_allow_html=True,
        )
        col_s1, col_b, col_s2 = st.columns([0.3, 0.4, 0.3])
        with col_b:
            if st.button("Start Consultation with Chat Assistant", key="blank_summary_start_chat", use_container_width=True, type="primary"):
                st.session_state.project_workspace_tab = "chat"
                st.rerun()
        return

    # -------------------------------------------------------------
    # 3. Interactive Dashboard Presentation
    # -------------------------------------------------------------
    stage_name = summary.get("stage", "Detailed Trade Specification")
    progress_val = min(100, max(15, int(summary.get("progress_pct", 35))))
    status_pill = summary.get("status_pill", "Active Advisory Workspace")
    headline = summary.get("narrative_headline", f"Comprehensive specifications for {project_name}.")
    objectives = summary.get("objectives", {})
    latest_updates = summary.get("latest_updates", [])
    trades_matrix = summary.get("trades_matrix", [])
    living_params = summary.get("living_parameters", [])
    pipeline_phases = summary.get("pipeline_phases", [])
    milestones = summary.get("milestones", [])
    prompts_list = summary.get("interactive_prompts", [])
    agent_meta = summary.get("agent_metadata", {})

    turns_count = len(messages)
    confirmed_params = sum(1 for p in living_params if p.get("confirmed"))
    total_params = len(living_params)

    # Agent analyzed timestamp
    analyzed_time_str = ""
    if agent_meta.get("analyzed_at"):
        try:
            dt = datetime.fromisoformat(agent_meta["analyzed_at"].replace("Z", "+00:00"))
            analyzed_time_str = dt.strftime("%H:%M UTC")
        except Exception:
            analyzed_time_str = "Just now"

    # Executive Hero Banner
    st.markdown(
        f"""
        <div style="
            background: linear-gradient(135deg, #1E3A5F 0%, #2A4365 100%);
            color: #ffffff;
            padding: 18px 22px;
            border-radius: 12px;
            margin-bottom: 14px;
            box-shadow: 0 4px 12px rgba(30, 58, 95, 0.15);
        ">
            <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px;">
                <div style="font-size: 1.25rem; font-weight: 700; color: #ffffff; letter-spacing: -0.01em;">
                    📊 Project Progress & Summary
                </div>
                <div style="display: flex; gap: 8px; align-items: center; flex-wrap: wrap;">
                    <span style="background: rgba(255,255,255,0.18); border: 1px solid rgba(255,255,255,0.3); padding: 3px 10px; border-radius: 6px; font-size: 0.76rem; font-weight: 600;">
                        Stage: {stage_name}
                    </span>
                    <span style="background: rgba(16, 185, 129, 0.25); border: 1px solid rgba(16, 185, 129, 0.4); color: #ECFDF5; padding: 3px 10px; border-radius: 6px; font-size: 0.76rem; font-weight: 700;">
                        ● In Progress
                    </span>
                    <span style="background: rgba(59, 130, 246, 0.25); border: 1px solid rgba(59, 130, 246, 0.4); color: #EFF6FF; padding: 3px 10px; border-radius: 6px; font-size: 0.76rem; font-weight: 600;">
                        🤖 AI Summary Updated
                    </span>
                </div>
            </div>
            <div style="font-size: 0.88rem; color: #E2E8F0; margin-top: 6px; line-height: 1.45;">
                {headline}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # Top Control Bar (Refresh trigger)
    top_c1, top_c2 = st.columns([0.75, 0.25], vertical_alignment="center")
    with top_c1:
        st.caption("Updated automatically from your room questionnaires and chat conversation.")
    with top_c2:
        if st.button("Refresh Summary 🔄", key="force_refresh_summary_btn", use_container_width=True, help="Update summary from latest room answers and chat"):
            st.session_state[force_key] = True
            st.rerun()

    # Latest Updates Callout (if available)
    if latest_updates:
        with st.container(border=True):
            st.markdown("<div style='font-weight: 700; color: #1E3A5F; font-size: 0.88rem; margin-bottom: 4px;'>🔔 Recent Developments:</div>", unsafe_allow_html=True)
            for upd in latest_updates[:3]:
                st.markdown(f"• <span style='font-size: 0.84rem; color: #334155;'>{upd}</span>", unsafe_allow_html=True)

    st.markdown("<div style='height: 8px;'></div>", unsafe_allow_html=True)

    # -------------------------------------------------------------
    # 4. Progress KPI Metrics Row
    # -------------------------------------------------------------
    kpi_col1, kpi_col2, kpi_col3, kpi_col4 = st.columns(4)

    with kpi_col1:
        st.markdown(
            f"""
            <div class="dash-kpi-card">
                <div>
                    <div class="dash-kpi-title">Plan Progress</div>
                    <div class="dash-kpi-value">{progress_val}%</div>
                </div>
                <div>
                    <div class="dash-kpi-subtitle">Stage: {stage_name}</div>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        st.progress(progress_val / 100.0)

    with kpi_col2:
        st.markdown(
            f"""
            <div class="dash-kpi-card">
                <div>
                    <div class="dash-kpi-title">Consultation</div>
                    <div class="dash-kpi-value">{turns_count} <span style="font-size: 1rem; font-weight: 600; color: #64748B;">Message{'s' if turns_count != 1 else ''}</span></div>
                </div>
                <div>
                    <div class="dash-kpi-subtitle">Saved in cloud</div>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        st.progress(min(1.0, max(0.1, turns_count / 8.0)))

    with kpi_col3:
        st.markdown(
            f"""
            <div class="dash-kpi-card">
                <div>
                    <div class="dash-kpi-title">Room Details Confirmed</div>
                    <div class="dash-kpi-value">{confirmed_params} <span style="font-size: 1rem; font-weight: 600; color: #64748B;">/ {total_params}</span></div>
                </div>
                <div>
                    <div class="dash-kpi-subtitle">{total_params - confirmed_params} detail(s) remaining</div>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        st.progress(confirmed_params / max(1, total_params))

    with kpi_col4:
        has_subsidies = any(t.get("subsidy_eligible") for t in trades_matrix)
        sub_text = "15% - 20%" if has_subsidies else "Under Evaluation"
        sub_sub = "Grants & tax deductions" if has_subsidies else "Checking eligible work"
        st.markdown(
            f"""
            <div class="dash-kpi-card">
                <div>
                    <div class="dash-kpi-title">Potential Grants & Savings</div>
                    <div class="dash-kpi-value">{sub_text}</div>
                </div>
                <div>
                    <div class="dash-kpi-subtitle">{sub_sub}</div>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        st.progress(0.75 if has_subsidies else 0.30)

    st.markdown("<div style='height: 14px;'></div>", unsafe_allow_html=True)

    # -------------------------------------------------------------
    # 5. 5-Step Renovation Roadmap
    # -------------------------------------------------------------
    st.markdown("<div style='font-weight: 700; color: #1E3A5F; font-size: 0.96rem; margin-bottom: 8px;'>🏗️ 5-Step Renovation Roadmap</div>", unsafe_allow_html=True)

    if pipeline_phases:
        phase_cols = st.columns(len(pipeline_phases))
        friendly_phase_names = [
            "1. Initial Ideas",
            "2. Current Room",
            "3. Design & Style",
            "4. Work & Estimates",
            "5. Ready for Work",
        ]
        friendly_phase_descs = [
            "Room name and renovation goals",
            "Floor, walls & heating measurements",
            "Colors, materials and lighting style",
            "Calculated trade work and costs",
            "Final plan and grant applications",
        ]

        for idx, ph in enumerate(pipeline_phases):
            with phase_cols[idx]:
                p_num = ph.get("phase_number", idx + 1)
                p_status = ph.get("status", "Pending")
                p_pct = min(100, max(0, int(ph.get("progress_pct", 0))))
                p_icon = ph.get("icon", "📋")
                
                f_name = friendly_phase_names[idx] if idx < len(friendly_phase_names) else f"Step {p_num}"
                f_desc = friendly_phase_descs[idx] if idx < len(friendly_phase_descs) else ph.get("description", "")

                status_color = "#10B981" if p_status in ["Completed", "Verified", "Substantially Surveyed"] else ("#0284C7" if p_pct > 0 else "#94A3B8")

                st.markdown(
                    f"""
                    <div class="dash-phase-card">
                        <div style="display: flex; justify-content: space-between; align-items: center;">
                            <span class="dash-phase-num">Step {p_num}</span>
                            <span style="font-size: 0.72rem; font-weight: 700; color: {status_color};">{p_status}</span>
                        </div>
                        <div class="dash-phase-name">{p_icon} {f_name}</div>
                        <div class="dash-phase-desc">{f_desc}</div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
                st.progress(p_pct / 100.0)

    st.markdown("<div style='height: 18px;'></div>", unsafe_allow_html=True)

    # -------------------------------------------------------------
    # 6. Interactive Dashboard Navigation View Selector
    # -------------------------------------------------------------
    nav_options = [
        "💰 Costs & Estimates",
        "🎯 Room Goals",
        "🔨 Work & Materials",
        "📐 Room Measurements",
        "⏱️ Progress Timeline",
        "💡 Helpful Questions",
    ]

    selected_view = nav_options[0]
    if hasattr(st, "segmented_control"):
        chosen = st.segmented_control(
            "Dashboard View",
            options=nav_options,
            default=nav_options[0],
            label_visibility="collapsed",
        )
        if chosen:
            selected_view = chosen
    elif hasattr(st, "pills"):
        chosen = st.pills(
            "Dashboard View",
            options=nav_options,
            default=nav_options[0],
            label_visibility="collapsed",
        )
        if chosen:
            selected_view = chosen

    st.markdown("<div style='height: 10px;'></div>", unsafe_allow_html=True)

    # Resolve or compute deterministic renovation plan
    renovation_plan = summary.get("renovation_plan", {})
    if not renovation_plan:
        try:
            from services.deterministic_engine import compute_renovation_plan
            from services.questionnaire_service import load_questionnaire_answers
            q_ans = load_questionnaire_answers(user_email, project_number, project_name, sync_from_s3=False)
            plan_obj = compute_renovation_plan(
                now_twin=q_ans.get("now_twin", {}),
                dream_twin=q_ans.get("dream_twin", {}),
                building_metadata={
                    "project_name": project_name,
                    "project_desc": project_desc,
                    "user_name": user_name,
                },
            )
            renovation_plan = plan_obj.model_dump()
        except Exception as plan_err:
            renovation_plan = {}

    # -------------------------------------------------------------
    # VIEW 1: Costs & Estimates (formerly Renovation Plan & BoQ)
    # -------------------------------------------------------------
    if "Costs & Estimates" in selected_view:
        boq = renovation_plan.get("bill_of_quantities", {})
        trades_list = renovation_plan.get("trades", [])
        total_c_min = renovation_plan.get("total_cost_min", 0.0)
        total_c_max = renovation_plan.get("total_cost_max", 0.0)
        total_l_min = renovation_plan.get("total_labor_min", 0.0)
        total_l_max = renovation_plan.get("total_labor_max", 0.0)
        total_b_min = renovation_plan.get("total_beg_grant_min", 0.0)
        total_b_max = renovation_plan.get("total_beg_grant_max", 0.0)
        total_35c_min = renovation_plan.get("total_tax_credit_35c_min", 0.0)
        total_35c_max = renovation_plan.get("total_tax_credit_35c_max", 0.0)
        total_cr_min = renovation_plan.get("total_craftsman_credit_min", 0.0)
        total_cr_max = renovation_plan.get("total_craftsman_credit_max", 0.0)
        seq = renovation_plan.get("execution_sequence", [])
        compliances = renovation_plan.get("compliance_summary", [])

        st.markdown(
            """
            <div style="background-color: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 8px; padding: 14px 18px; margin-bottom: 16px;">
                <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 6px;">
                    <div style="font-weight: 700; color: #1E3A5F; font-size: 1.0rem;">
                        📋 Estimated Renovation Costs & Savings
                    </div>
                    <span style="background: #E0F2FE; color: #0369A1; font-size: 0.74rem; font-weight: 700; padding: 2px 8px; border-radius: 4px; border: 1px solid #BAE6FD;">
                        Regional German Estimates
                    </span>
                </div>
                <div style="font-size: 0.84rem; color: #475569; margin-top: 4px; line-height: 1.45;">
                    Accurate calculations based on your room dimensions, selected materials, and available German government savings.
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        # 1. Room Measurements KPI Cards
        st.markdown("<div style='font-weight: 700; color: #1E293B; font-size: 0.90rem; margin-bottom: 6px;'>📐 Room Dimensions & Material Quantities:</div>", unsafe_allow_html=True)
        q_col1, q_col2, q_col3, q_col4 = st.columns(4)
        with q_col1:
            st.metric("Room Floor Area", f"{boq.get('floor_area_m2', 16.0):.1f} m²", help="Usable finished floor area")
        with q_col2:
            st.metric("Wall Surface Area", f"{boq.get('net_wall_area_m2', 36.5):.1f} m²", help="Net wall area to paint or tile, excluding doors and windows")
        with q_col3:
            st.metric("Flooring Needed", f"{boq.get('flooring_order_quantity_m2', 18.0):.1f} m²", help="Includes standard +10% extra for corner and edge cuts")
        with q_col4:
            st.metric("Baseboards / Skirting", f"{boq.get('skirting_length_m', 15.1):.1f} m", help="Total baseboard perimeter minus doors")

        st.markdown("<div style='height: 10px;'></div>", unsafe_allow_html=True)

        # 2. Total Cost & Savings Breakdown
        c_box1, c_box2 = st.columns(2)
        with c_box1:
            with st.container(border=True):
                st.markdown("<div style='font-weight: 700; color: #1E3A5F; font-size: 0.92rem;'>💰 Estimated Total Cost</div>", unsafe_allow_html=True)
                st.markdown(f"<div style='font-size: 1.35rem; font-weight: 800; color: #1E3A5F; margin: 4px 0;'>€{total_c_min:,.2f} – €{total_c_max:,.2f}</div>", unsafe_allow_html=True)
                st.markdown(
                    f"""
                    <div style="font-size: 0.84rem; color: #475569; line-height: 1.55;">
                        • <strong>Craftsmen / Labor:</strong> €{total_l_min:,.2f} – €{total_l_max:,.2f}<br>
                        • <strong>Materials & Supplies:</strong> €{(total_c_min - total_l_min):,.2f} – €{(total_c_max - total_l_max):,.2f}<br>
                        <span style="color: #64748B; font-size: 0.78rem;">Based on average regional trade rates in Germany.</span>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

        with c_box2:
            with st.container(border=True):
                st.markdown("<div style='font-weight: 700; color: #1E3A5F; font-size: 0.92rem;'>🏛️ Available Grants & Tax Savings</div>", unsafe_allow_html=True)
                st.markdown(
                    f"""
                    <div style="font-size: 0.84rem; color: #334155; margin-top: 6px; line-height: 1.55;">
                        • <strong>Government Grant (BAFA/KfW):</strong> <span style="font-weight: 700; color: #059669;">€{total_b_min:,.2f} – €{total_b_max:,.2f}</span> (15% grant for eligible energy improvements)<br>
                        • <strong>Energy Tax Deduction (§ 35c):</strong> <span style="font-weight: 700; color: #2563EB;">€{total_35c_min:,.2f} – €{total_35c_max:,.2f}</span> (deducted from your income tax over 3 years)<br>
                        • <strong>Craftsman Tax Deduction (§ 35a):</strong> <span style="font-weight: 700; color: #7C3AED;">€{total_cr_min:,.2f} – €{total_cr_max:,.2f}</span> (20% of labor cost, max €1,200/year)
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

        # Friendly Note on Savings
        st.info("💡 **Tip on savings:** In Germany, you can choose either a direct government grant (BAFA) or a tax deduction (§ 35c / § 35a) for the same work, but cannot combine both on the same invoice. We calculate both options so you can choose whichever saves you more money.")

        # 3. Itemized Work Categories
        st.markdown("<div style='font-weight: 700; color: #1E293B; font-size: 0.90rem; margin: 12px 0 6px 0;'>🔨 Cost Breakdown by Work Type:</div>", unsafe_allow_html=True)
        if trades_list:
            for tr in trades_list:
                t_name = tr.get("trade_name", "Trade")
                m_name = tr.get("measure_name", "")
                t_qty = tr.get("quantity", 0.0)
                t_unit = tr.get("unit", "")
                cr = tr.get("cost_range", {})
                reg = tr.get("regulatory_check", {})
                sub = tr.get("subsidy_result", {})

                with st.container(border=True):
                    tc1, tc2, tc3 = st.columns([0.45, 0.30, 0.25], vertical_alignment="center")
                    with tc1:
                        st.markdown(f"<div style='font-weight: 700; color: #1E3A5F; font-size: 0.88rem;'>{t_name}</div>", unsafe_allow_html=True)
                        st.markdown(f"<div style='font-size: 0.82rem; color: #64748B;'>{m_name}</div>", unsafe_allow_html=True)
                    with tc2:
                        st.markdown(f"<div style='font-size: 0.84rem; color: #334155;'><strong>Quantity:</strong> {t_qty:.1f} {t_unit}</div>", unsafe_allow_html=True)
                        st.markdown(f"<div style='font-size: 0.84rem; color: #059669; font-weight: 700;'>€{cr.get('min_total', 0):,.2f} – €{cr.get('max_total', 0):,.2f}</div>", unsafe_allow_html=True)
                    with tc3:
                        if reg and reg.get("is_compliant"):
                            st.markdown(f"<span style='background: #ECFDF5; color: #065F46; border: 1px solid #A7F3D0; font-size: 0.72rem; font-weight: 700; padding: 2px 6px; border-radius: 4px;'>✓ Standard Compliant</span>", unsafe_allow_html=True)
                        if sub and sub.get("is_eligible"):
                            st.markdown(f"<span style='background: #EFF6FF; color: #1E40AF; border: 1px solid #BFDBFE; font-size: 0.72rem; font-weight: 700; padding: 2px 6px; border-radius: 4px;'>★ 15% Grant Eligible</span>", unsafe_allow_html=True)

        # 4. Work Sequence & Project Summary Export
        st.markdown("<div style='height: 10px;'></div>", unsafe_allow_html=True)
        seq_c1, seq_c2 = st.columns([0.65, 0.35])
        with seq_c1:
            with st.container(border=True):
                st.markdown("<div style='font-weight: 700; color: #1E3A5F; font-size: 0.90rem; margin-bottom: 6px;'>⏱️ Recommended Order of Work</div>", unsafe_allow_html=True)
                for s in seq:
                    st.markdown(f"• <span style='font-size: 0.82rem; color: #334155;'>{s}</span>", unsafe_allow_html=True)

        with seq_c2:
            with st.container(border=True):
                st.markdown("<div style='font-weight: 700; color: #1E3A5F; font-size: 0.90rem; margin-bottom: 4px;'>📦 Export Project Summary for Experts</div>", unsafe_allow_html=True)
                st.markdown("<div style='font-size: 0.78rem; color: #64748B; margin-bottom: 10px;'>Download a clean copy of your room measurements and costs to share with your craftsman or architect.</div>", unsafe_allow_html=True)
                import json
                plan_json_str = json.dumps(renovation_plan, indent=2, ensure_ascii=False)
                st.download_button(
                    label="Download Summary (JSON) 📥",
                    data=plan_json_str,
                    file_name=f"{project_name.replace(' ', '_')}_renovation_plan.json",
                    mime="application/json",
                    use_container_width=True,
                )

    # -------------------------------------------------------------
    # VIEW 2: Room Goals (formerly Objectives & Scope Intent)
    # -------------------------------------------------------------
    elif "Room Goals" in selected_view:
        st.markdown("<div style='font-weight: 700; color: #1E293B; font-size: 0.95rem; margin-bottom: 8px;'>🎯 Room Goals & Desired Style:</div>", unsafe_allow_html=True)

        obj_c1, obj_c2 = st.columns(2)
        with obj_c1:
            with st.container(border=True):
                st.markdown("<div style='font-weight: 700; color: #1E3A5F; font-size: 0.9rem;'>📋 Your Renovation Idea</div>", unsafe_allow_html=True)
                st.markdown(f"<div style='font-size: 0.86rem; color: #334155; margin-top: 6px; line-height: 1.5;'>{objectives.get('core_scope', project_desc or 'Room renovation.')}</div>", unsafe_allow_html=True)

            with st.container(border=True):
                st.markdown("<div style='font-weight: 700; color: #1E3A5F; font-size: 0.9rem;'>✨ Desired Look & Style</div>", unsafe_allow_html=True)
                st.markdown(f"<div style='font-size: 0.86rem; color: #334155; margin-top: 6px; line-height: 1.5;'><strong>Style:</strong> {objectives.get('target_vision', 'Modern & Cozy')}</div>", unsafe_allow_html=True)
                if objectives.get("color_harmony"):
                    st.markdown(f"<div style='font-size: 0.84rem; color: #64748B; margin-top: 4px;'><strong>Colors:</strong> {objectives.get('color_harmony')}</div>", unsafe_allow_html=True)

        with obj_c2:
            with st.container(border=True):
                st.markdown("<div style='font-weight: 700; color: #1E3A5F; font-size: 0.9rem;'>💰 Budget Preference</div>", unsafe_allow_html=True)
                st.markdown(f"<div style='font-size: 0.86rem; color: #334155; margin-top: 6px; line-height: 1.5;'>{objectives.get('investment_scope', 'Quality standard renovation')}</div>", unsafe_allow_html=True)

            with st.container(border=True):
                st.markdown("<div style='font-weight: 700; color: #1E3A5F; font-size: 0.9rem;'>📌 Specific Wishes & Features</div>", unsafe_allow_html=True)
                reqs = objectives.get("key_requirements", [])
                if reqs:
                    for r in reqs:
                        st.markdown(f"• <span style='font-size: 0.84rem; color: #334155;'>{r}</span>", unsafe_allow_html=True)
                else:
                    st.caption("Specific preferences will appear as you chat and answer questions.")

    # -------------------------------------------------------------
    # VIEW 3: Work & Materials (formerly Key Trade Components)
    # -------------------------------------------------------------
    elif "Work & Materials" in selected_view:
        st.markdown(
            """
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px;">
                <span style="font-weight: 700; color: #1E293B; font-size: 0.95rem;">
                    Work Categories & Chosen Materials:
                </span>
            </div>
            """,
            unsafe_allow_html=True,
        )

        filter_opts = [
            f"All Work ({len(trades_matrix)})",
            "Chosen",
            "Exploring",
            "Grant Eligible",
        ]
        trade_filter = filter_opts[0]
        if hasattr(st, "pills"):
            f_chosen = st.pills("Filter Work", options=filter_opts, default=filter_opts[0], label_visibility="collapsed")
            if f_chosen:
                trade_filter = f_chosen

        filtered_trades = []
        for t in trades_matrix:
            if "Chosen" in trade_filter:
                if t.get("status") == "Selected":
                    filtered_trades.append(t)
            elif "Exploring" in trade_filter:
                if t.get("status") in ["Under Evaluation", "Evaluating Options", "Pending Input", "In Conception"]:
                    filtered_trades.append(t)
            elif "Grant Eligible" in trade_filter:
                if t.get("subsidy_eligible"):
                    filtered_trades.append(t)
            else:
                filtered_trades.append(t)

        if not filtered_trades:
            st.info("No items match the selected filter.")

        col_left, col_right = st.columns(2)
        for idx, t in enumerate(filtered_trades):
            target_col = col_left if idx % 2 == 0 else col_right
            with target_col:
                t_name = t.get("name", "Work Category")
                t_icon = t.get("icon", "🔨")
                t_status = t.get("status", "Exploring Options")
                t_pct = min(100, max(10, int(t.get("progress_pct", 40))))
                t_spec = t.get("selected_spec", "Exploring Options")
                t_alts = t.get("alternatives", "Under review")
                t_rationale = t.get("rationale", "")
                t_subsidy = t.get("subsidy_eligible", False)
                t_prompt = t.get("inquiry_prompt", f"Please evaluate trade options for {t_name}.")

                badge_cls = (
                    "spec-status-selected" if t_status == "Selected"
                    else ("spec-status-eval" if "Eval" in t_status or "Conception" in t_status else "spec-status-pending")
                )

                subsidy_badge = (
                    '<span style="background: #FEF3C7; color: #92400E; font-size: 0.72rem; font-weight: 700; padding: 2px 7px; border-radius: 4px; border: 1px solid #FDE68A; margin-left: 6px;">🏛️ Grant Eligible</span>'
                    if t_subsidy
                    else ""
                )

                st.markdown(
                    f"""
                    <div class="dash-trade-card">
                        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px;">
                            <div class="dash-trade-title">
                                <span>{t_icon}</span>
                                <span>{t_name}</span>
                            </div>
                            <div>
                                <span class="{badge_cls}">{t_status}</span>
                                {subsidy_badge}
                            </div>
                        </div>
                        <div style="margin: 6px 0 4px 0;">
                            <div style="font-size: 0.74rem; color: #64748B; font-weight: 600; text-transform: uppercase;">Chosen Option:</div>
                            <div style="font-size: 0.88rem; font-weight: 700; color: #1E3A5F;">{t_spec}</div>
                        </div>
                        <div style="font-size: 0.82rem; color: #334155; margin-top: 4px; line-height: 1.45;">
                            <strong>Why this choice:</strong> {t_rationale or 'Recommended for this room type.'}
                        </div>
                        <div style="font-size: 0.76rem; color: #64748B; margin-top: 4px;">
                            <strong>Alternatives Considered:</strong> {t_alts}
                        </div>
                        <div style="margin-top: 8px;">
                            <div style="font-size: 0.72rem; color: #64748B; font-weight: 600;">Status: {t_pct}% planned</div>
                        </div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
                st.progress(t_pct / 100.0)

                btn_c1, btn_c2 = st.columns([0.55, 0.45])
                with btn_c2:
                    action_label = "Discuss in Chat ➔"
                    if st.button(
                        action_label,
                        key=f"btn_analyze_trade_dash_{t.get('trade_key', idx)}_{idx}",
                        use_container_width=True,
                        help=f"Chat about options for {t_name}",
                    ):
                        st.session_state.pending_prompt = t_prompt
                        st.session_state.project_workspace_tab = "chat"
                        st.rerun()

                st.markdown("<div style='height: 8px;'></div>", unsafe_allow_html=True)

    # -------------------------------------------------------------
    # VIEW 4: Room Measurements (formerly Building Parameters & Baseline)
    # -------------------------------------------------------------
    elif "Room Measurements" in selected_view:
        st.markdown("<div style='font-weight: 700; color: #1E293B; font-size: 0.95rem; margin-bottom: 8px;'>Room Measurements & Details:</div>", unsafe_allow_html=True)

        if living_params:
            for p_idx, p in enumerate(living_params):
                p_name = p.get("param", "Measurement / Detail")
                p_val = p.get("value", "Not specified")
                p_conf = p.get("confirmed", False)
                status_badge = (
                    '<span class="param-badge-verified">✓ Confirmed</span>'
                    if p_conf
                    else '<span class="param-badge-pending">⏳ To be checked</span>'
                )

                col_label, col_val, col_action = st.columns([0.40, 0.40, 0.20], vertical_alignment="center")
                with col_label:
                    st.markdown(f"<span style='font-weight: 700; font-size: 0.88rem; color: #1E293B;'>{p_name}</span>", unsafe_allow_html=True)
                with col_val:
                    st.markdown(f"<span style='font-size: 0.86rem; color: #334155; font-weight: 500;'>{p_val}</span> {status_badge}", unsafe_allow_html=True)
                with col_action:
                    if st.button("Update in Chat", key=f"clarify_param_sum_{p_idx}", use_container_width=True, help=f"Update {p_name} in chat"):
                        st.session_state.pending_prompt = f"I want to check and update the measurements for {p_name}."
                        st.session_state.project_workspace_tab = "chat"
                        st.rerun()
                st.markdown("<div style='border-bottom: 1px solid #F1F5F9; margin: 4px 0;'></div>", unsafe_allow_html=True)

        st.caption("Measurements are automatically updated from your room questionnaires and chat conversation.")

    # -------------------------------------------------------------
    # VIEW 5: Progress Timeline (formerly Milestones)
    # -------------------------------------------------------------
    elif "Progress Timeline" in selected_view:
        st.markdown("<div style='font-weight: 700; color: #1E293B; font-size: 0.95rem; margin-bottom: 8px;'>Project Timeline & Milestones:</div>", unsafe_allow_html=True)

        if not milestones:
            st.info("Milestones will appear here as your project progresses.")

        for m_idx, m in enumerate(milestones):
            m_title = m.get("stage_title", "Milestone")
            m_icon = m.get("icon", "📍")
            m_time = m.get("timestamp", "")
            m_summary = m.get("summary", "")

            time_display = ""
            if m_time:
                try:
                    dt = datetime.fromisoformat(m_time.replace("Z", "+00:00"))
                    time_display = dt.strftime("%b %d, %Y • %H:%M")
                except Exception:
                    time_display = m_time[:16]

            st.markdown(
                f"""
                <div class="dash-timeline-item">
                    <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 4px;">
                        <span style="font-weight: 700; font-size: 0.92rem; color: #0F172A;">
                            {m_icon} {m_title}
                        </span>
                        <span style="font-size: 0.72rem; color: #64748B; background: #F8FAFC; border: 1px solid #E2E8F0; padding: 2px 8px; border-radius: 4px;">
                            {time_display or 'Active'}
                        </span>
                    </div>
                    <div style="font-size: 0.84rem; color: #334155; line-height: 1.45;">
                        {m_summary}
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )

    # -------------------------------------------------------------
    # VIEW 6: Helpful Questions (formerly Recommended Technical Inquiries)
    # -------------------------------------------------------------
    elif "Helpful Questions" in selected_view:
        st.markdown("<div style='font-weight: 700; color: #1E293B; font-size: 0.95rem; margin-bottom: 8px;'>Suggested Questions for Your AI Advisor:</div>", unsafe_allow_html=True)

        if not prompts_list:
            st.info("Helpful questions will appear here as you discuss your room.")
        else:
            inq_c1, inq_c2 = st.columns(2)
            for idx, item in enumerate(prompts_list):
                target_inq_col = inq_c1 if idx % 2 == 0 else inq_c2
                label = item.get("label", "Suggested Topic")
                query = item.get("prompt", "")

                with target_inq_col:
                    with st.container(border=True):
                        st.markdown(f"<div style='font-weight: 700; color: #1E3A5F; font-size: 0.9rem;'>{label}</div>", unsafe_allow_html=True)
                        st.markdown(f"<div style='color: #475569; font-size: 0.82rem; margin: 4px 0 10px 0; line-height: 1.45;'>\"{query}\"</div>", unsafe_allow_html=True)
                        if st.button("Ask in Chat ➔", key=f"sum_inquiry_btn_{idx}", type="secondary", use_container_width=True):
                            st.session_state.pending_prompt = query
                            st.session_state.project_workspace_tab = "chat"
                            st.rerun()

    # -------------------------------------------------------------
    # Bottom Toolbar
    # -------------------------------------------------------------
    st.markdown("<hr style='margin: 22px 0 14px 0; border: none; border-top: 1px solid #E2E8F0;'>", unsafe_allow_html=True)
    b_col1, b_col2, b_col3 = st.columns([0.48, 0.26, 0.26], vertical_alignment="center")

    with b_col1:
        st.caption("☁️ Cloud Saved • Powered by RenovAIte AI")
    with b_col2:
        if st.button("Open Chat Assistant", key="dash_open_chat_btn_sum", use_container_width=True):
            st.session_state.project_workspace_tab = "chat"
            st.rerun()
    with b_col3:
        if st.button("Refresh Summary 🔄", use_container_width=True, key="manual_summarizer_refresh_btn", help="Update summary from latest room answers and chat"):
            st.session_state[force_key] = True
            st.rerun()
