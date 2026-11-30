# Project Summary view
"""
A simple, single-page summary of the renovation:
- one-line overview (from the Summarizer agent)
- what's still missing, with a link to Data Collection
- the plan (style, colours, flooring, budget, ...) from the user's answers
- estimated cost, cost per work type and possible savings (deterministic engine)
- a few suggested questions for the chat assistant
- a plain-text summary to download and share with a craftsman
"""

import re
from typing import Any, Dict, List, Tuple

import streamlit as st

from services.deterministic_engine import compute_renovation_plan
from services.questionnaire_service import load_questionnaire_answers
from services.summarizer_agent import run_summarizer_agent

# (twin, answer id, label) shown under "Your plan", in this order.
PLAN_FIELDS: List[Tuple[str, str, str]] = [
    ("dream_twin", "dream_scope", "Renovating"),
    ("dream_twin", "dream_design_style", "Style"),
    ("dream_twin", "dream_color_palette", "Colours"),
    ("dream_twin", "dream_flooring_choice", "Flooring"),
    ("dream_twin", "dream_lighting_concept", "Lighting"),
    ("dream_twin", "dream_budget_scope", "Budget"),
    ("dream_twin", "dream_timeline", "Timeline"),
    ("dream_twin", "dream_must_keep", "Keep as is"),
    ("dream_twin", "dream_additional_notes", "Other wishes"),
]

# Answers that matter most for an accurate estimate.
KEY_FIELDS: List[Tuple[str, str, str]] = [
    ("now_twin", "now_floor_area", "room size"),
    ("dream_twin", "dream_scope", "what to renovate"),
    ("dream_twin", "dream_design_style", "style"),
    ("dream_twin", "dream_budget_scope", "budget"),
]

# Plain names for the cost engine's trade packages.
TRADE_LABELS = {"flooring": "New floor", "walls": "Walls & paint", "windows": "New windows"}

_EMOJI = re.compile(r"^[^\w€]+", re.UNICODE)


def _short(value: Any) -> str:
    """Readable text for an answer, trimming the long explanations older options carried."""
    if isinstance(value, list):
        return ", ".join(_short(v) for v in value if v not in (None, ""))
    text = _EMOJI.sub("", str(value)).strip()
    for sep in (" (", " — ", ": "):
        if sep in text:
            text = text.split(sep)[0]
    return text.strip()


def _headline(project_name: str, dream: Dict[str, Any]) -> str:
    """One plain sentence describing the plan, built from the answers."""
    style = _short(dream.get("dream_design_style") or "")
    style = "" if style.lower().startswith("not sure") else style
    scope = _short(dream.get("dream_scope") or "").lower()
    budget = _short(dream.get("dream_budget_scope") or "")
    text = f"{'A ' + style + ' makeover' if style else 'A renovation'} of {project_name}"
    if scope:
        text += f": {scope}"
    text += "."
    if budget and not budget.lower().startswith("not sure"):
        text += f" Budget {budget}."
    return text


def _suggested_prompts(project_name: str, dream: Dict[str, Any]) -> List[Tuple[str, str]]:
    """Three plain questions the user can send to the chat assistant."""
    style = str(dream.get("dream_design_style") or "")
    first = (
        ("Suggest a style", f"Which style would suit {project_name}? Give me 2 or 3 ideas.")
        if not style or style.lower().startswith("not sure")
        else ("Pick materials", f"Which floor and wall materials fit a {_short(style)} look in {project_name}?")
    )
    return [
        first,
        ("Lower the cost", "How can I lower the cost of this renovation without losing quality?"),
        ("What comes first?", "In what order should the work be done, and how long will it take?"),
    ]


def _eur(value: float) -> str:
    return f"€{value:,.0f}"


def _eur_range(lo: float, hi: float) -> str:
    return f"{_eur(lo)} – {_eur(hi)}"


def _go(page: str, prompt: str = "") -> None:
    if prompt:
        st.session_state.pending_prompt = prompt
    st.session_state.project_workspace_tab = page
    st.rerun()


def _build_share_text(project_name: str, plan_rows: List[Tuple[str, str]], room_line: str, plan: Dict) -> str:
    lines = [f"Renovation summary: {project_name}", ""]
    if room_line:
        lines += ["Room", f"  {room_line}", ""]
    if plan_rows:
        lines.append("Plan")
        lines += [f"  {k}: {v}" for k, v in plan_rows]
        lines.append("")
    trades = plan.get("trades") or []
    if trades:
        lines.append("Estimated cost")
        for t in trades:
            cr = t.get("cost_range") or {}
            lines.append(f"  {TRADE_LABELS.get(t.get('trade_key'), t.get('trade_name'))}: {t.get('quantity', 0):.1f} {t.get('unit', '')}, "
                         f"{_eur_range(cr.get('min_total', 0), cr.get('max_total', 0))}")
        lines.append(f"  Total: {_eur_range(plan.get('total_cost_min', 0), plan.get('total_cost_max', 0))}")
        lines.append("")
    lines.append("Estimates are based on average German trade prices and are not a quote.")
    return "\n".join(lines)


def render_interactive_summary_window(
    user_email: str,
    project: Dict,
    messages: List[Dict],
    user_name: str = "",
):
    """Renders the Project Summary page for the active project."""
    project_id = project.get("id", "")
    project_number = project.get("project_number", 1)
    project_name = project.get("project_name", "Renovation Project")
    project_desc = project.get("description", "")

    force_key = f"force_refresh_summary_{project_id}"
    force_refresh = st.session_state.pop(force_key, False)

    with st.spinner("Updating your summary..."):
        summary = run_summarizer_agent(
            user_email=user_email,
            project_number=project_number,
            project_name=project_name,
            project_desc=project_desc,
            user_name=user_name,
            force_refresh=force_refresh,
        )
    st.session_state[f"summary_data_{project_id}"] = summary

    head_l, head_r = st.columns([0.8, 0.2], vertical_alignment="bottom")
    with head_l:
        st.markdown("### Project summary")
    with head_r:
        if not summary.get("is_empty") and st.button("Refresh", icon=":material/refresh:",
                                                      use_container_width=True, key="summary_refresh"):
            st.session_state[force_key] = True
            st.rerun()

    # ---------------------------------------------------------------
    # Nothing collected yet
    # ---------------------------------------------------------------
    if summary.get("is_empty", False):
        with st.container(border=True):
            st.markdown("**Nothing to summarise yet**")
            st.write("Answer a few quick questions about your room, or chat with the assistant. "
                     "Your plan and cost estimate will appear here.")
            c1, c2 = st.columns(2)
            with c1:
                if st.button("Tell us about your room", type="primary", use_container_width=True,
                             key="summary_empty_to_data"):
                    _go("data_collection")
            with c2:
                if st.button("Open chat assistant", use_container_width=True, key="summary_empty_to_chat"):
                    _go("chat")
        return

    answers = load_questionnaire_answers(user_email, project_number, project_name, sync_from_s3=False)
    now_ans = answers.get("now_twin", {}) or {}
    dream_ans = answers.get("dream_twin", {}) or {}
    by_twin = {"now_twin": now_ans, "dream_twin": dream_ans}

    st.caption(_headline(project_name, dream_ans) if dream_ans else (project_desc or ""))

    # ---------------------------------------------------------------
    # What's still missing
    # ---------------------------------------------------------------
    missing = [label for twin, qid, label in KEY_FIELDS if by_twin[twin].get(qid) in (None, "", [])]
    if missing:
        with st.container(border=True):
            m1, m2 = st.columns([0.7, 0.3], vertical_alignment="center")
            with m1:
                st.markdown(f"**Add a few details for a better estimate:** {', '.join(missing)}.")
            with m2:
                if st.button("Add details", use_container_width=True, key="summary_add_details"):
                    _go("data_collection")

    # ---------------------------------------------------------------
    # Cost estimate (deterministic, always from the current answers)
    # ---------------------------------------------------------------
    try:
        plan = compute_renovation_plan(
            now_twin=now_ans,
            dream_twin=dream_ans,
            building_metadata={"project_name": project_name, "project_desc": project_desc, "user_name": user_name},
        ).model_dump()
    except Exception as err:
        print(f"[SUMMARY] Cost estimate failed: {err}")
        plan = {}

    trades = plan.get("trades") or []
    boq = plan.get("bill_of_quantities") or {}

    room_bits = []
    if now_ans.get("now_floor_area"):
        room_bits.append(f"{float(now_ans['now_floor_area']):g} m² floor")
    if now_ans.get("now_ceiling_height"):
        room_bits.append(f"{float(now_ans['now_ceiling_height']):g} m ceiling")
    if boq.get("net_wall_area_m2"):
        room_bits.append(f"about {boq['net_wall_area_m2']:.0f} m² of wall")
    room_line = " · ".join(room_bits)

    plan_rows = [(label, _short(by_twin[twin][qid]))
                 for twin, qid, label in PLAN_FIELDS if by_twin[twin].get(qid) not in (None, "", [])]

    left, right = st.columns([0.55, 0.45], gap="medium")

    with left:
        with st.container(border=True):
            st.markdown("**Your plan**")
            if room_line:
                st.caption(room_line)
            if plan_rows:
                st.markdown("\n".join(f"- **{k}:** {v}" for k, v in plan_rows))
            else:
                st.write("Tell us how you'd like the room to look to see your plan here.")
            if st.button("Edit answers", key="summary_edit_answers"):
                _go("data_collection")

    with right:
        with st.container(border=True):
            st.markdown("**Estimated cost**")
            if trades:
                st.markdown(f"## {_eur_range(plan.get('total_cost_min', 0), plan.get('total_cost_max', 0))}")
                if not now_ans.get("now_floor_area"):
                    st.caption("Based on a typical 16 m² room. Add your room size for a closer estimate.")
                else:
                    st.caption("Labour and materials, at average German prices. Not a quote.")

                for t in trades:
                    cr = t.get("cost_range") or {}
                    c1, c2 = st.columns([0.58, 0.42])
                    c1.markdown(TRADE_LABELS.get(t.get("trade_key"), t.get("trade_name", "Work")))
                    c2.markdown(f"<div style='text-align:right'>{_eur_range(cr.get('min_total', 0), cr.get('max_total', 0))}</div>",
                                unsafe_allow_html=True)

                savings = {
                    "Government grant (BAFA)": plan.get("total_beg_grant_max", 0),
                    "Energy tax deduction (§ 35c)": plan.get("total_tax_credit_35c_max", 0),
                    "Craftsman tax deduction (§ 35a)": plan.get("total_craftsman_credit_max", 0),
                }
                best = max(savings.values()) if savings else 0
                if best > 0:
                    st.success(f"You could save up to **{_eur(best)}** with grants or tax deductions.")
                    with st.expander("How savings work"):
                        for name, amount in savings.items():
                            if amount > 0:
                                st.markdown(f"- {name}: up to {_eur(amount)}")
                        st.caption("You usually choose either the grant or a tax deduction for the same work, "
                                   "not both. A craftsman or energy advisor can confirm what applies to you.")
            else:
                st.write("Choose **Floor**, **Walls & paint** or **Windows** under "
                         "*What do you want to renovate?* to get a cost estimate.")
            selected_scope = [str(s) for s in dream_ans.get("dream_scope") or []]
            unpriced = [s for s in selected_scope if s in ("Lighting", "Heating", "Storage")]
            if unpriced:
                st.caption(f"{', '.join(unpriced)} not included in the estimate yet. Ask the chat assistant about it.")

    # ---------------------------------------------------------------
    # Suggested next questions
    # ---------------------------------------------------------------
    st.write("")
    st.markdown("**Ask the assistant**")
    prompts = _suggested_prompts(project_name, dream_ans)
    for i, (col, (label, prompt)) in enumerate(zip(st.columns(len(prompts)), prompts)):
        with col:
            if st.button(label, key=f"summary_prompt_{i}", help=prompt, use_container_width=True):
                _go("chat", prompt)

    # ---------------------------------------------------------------
    # Share
    # ---------------------------------------------------------------
    st.write("")
    st.download_button(
        "Download summary",
        icon=":material/download:",
        data=_build_share_text(project_name, plan_rows, room_line, plan),
        file_name=f"{project_name.replace(' ', '_')}_summary.txt",
        mime="text/plain",
        help="A plain-text summary to share with a craftsman or architect.",
        key="summary_download",
    )
