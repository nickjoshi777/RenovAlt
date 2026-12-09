# Renovation plan: totals, measures, order of work, tax options
"""
What the user wants to change, what it costs, whether it meets the legal minimum,
what funding is possible, and in which order to do it. Figures are non-binding
estimates from the deterministic engine, or the price of an offer the user chose.
"""

from datetime import date
from typing import Any, Dict, List

import streamlit as st

from services.building_service import FIELDS, format_value, get_building_details
from services.documents_service import MEASURE_LABELS, load_documents
from services.plan_service import Plan, build_plan
from views import ui
from views.questionnaire_view import count_answered, load_forms, render_question_editor, render_twin_form

FUNDING_FOOTER = "Funding: BEG EM 15 % grant, windows need Uw 0.95 or better · Legal limit: GModG Annex 7 · Average German prices"


def _short(value: Any) -> str:
    if isinstance(value, list):
        return ", ".join(_short(v) for v in value)
    return str(value).split(" (")[0].split(" — ")[0]


def _measure_rows(plan: Plan) -> List[tuple]:
    rows = []
    for m in plan.measures:
        cost = ui.eur_range(m.cost_min, m.cost_max) if m.priced else ui.two_line("Not estimated", "Ask the assistant", bold=False)
        if m.offer:
            cost = ui.two_line(ui.eur(m.cost_min), "from your offer", bold=False)
        rows.append((
            ui.two_line(m.name, m.detail),
            ui.two_line(m.quantity, m.quantity_note, bold=False),
            cost,
            ui.badge(m.legal, m.legal_tone),
            ui.Html(f"{ui.badge(m.funding, m.funding_tone)}<span class='s'>{ui.esc(m.funding_note)}</span>"),
        ))
    return rows


def _brief(project: Dict, building: Dict, plan: Plan, dream: Dict, expert: bool) -> str:
    """Plain-text contractor brief, or a fuller hand-off for an energy/tax expert."""
    title = "Expert hand-off" if expert else "Contractor brief"
    lines = [f"{title}: {project.get('project_name', '')}", f"Prepared {date.today():%d.%m.%Y} with RenovAIte", ""]
    lines.append("Building")
    for key, label in FIELDS:
        v = format_value(key, building.get(key))
        if v:
            lines.append(f"  {label}: {v}")
    lines += ["", "Room", f"  Floor area: {plan.floor_area:.1f} m²{' (estimate)' if plan.used_default_size else ''}",
              f"  Wall area: about {plan.wall_area:.0f} m²", ""]
    wishes = [(k, dream.get(q)) for k, q in (("Style", "dream_design_style"), ("Colours", "dream_color_palette"),
                                            ("Flooring", "dream_flooring_choice"), ("Lighting", "dream_lighting_concept"),
                                            ("Keep as is", "dream_must_keep"), ("Other wishes", "dream_additional_notes"),
                                            ("Timeline", "dream_timeline")) if dream.get(q)]
    if wishes:
        lines.append("Wishes")
        lines += [f"  {k}: {_short(v)}" for k, v in wishes]
        lines.append("")
    lines.append("Measures")
    for m in plan.measures:
        line = f"  - {m.name}: {m.quantity}"
        if m.quantity_note:
            line += f" ({m.quantity_note})"
        if expert:
            line += f"; {ui.eur_range(m.cost_min, m.cost_max) if m.priced else 'not estimated'}"
            line += f"; legal: {m.legal}; funding: {m.funding} ({m.funding_note})"
        lines.append(line)
    if expert:
        lines += ["", f"Estimated total: {ui.eur_range(plan.cost_min, plan.cost_max)}",
                  f"Possible BEG grants: {ui.eur_range(plan.grant_min, plan.grant_max)}", "", "Tax notes"]
        lines += [f"  - {n}" for n in plan.tax_notes()]
    lines += ["", "All figures are non-binding estimates, not legal or tax advice."]
    return "\n".join(lines)


def render_plan_view(user: Dict, project: Dict) -> None:
    project_id = project.get("id", "")
    project_name = project.get("project_name", "Renovation project")
    questions, answers = load_forms(user, project)
    now = answers.get("now_twin") or {}
    dream = answers.get("dream_twin") or {}
    building = get_building_details(project, answers)
    docs = load_documents(user.get("email", ""), project.get("project_number", 1), project_name)
    has_plan = bool(dream)

    plan = build_plan(now, dream, building, docs, project_name) if has_plan else Plan()
    n = len(plan.measures)

    actions = ui.page_header(
        "Renovation plan",
        f"{n} measure{'s' if n != 1 else ''} · all figures are non-binding estimates" if has_plan
        else "Tell us what you want to change and we'll work out costs, rules and funding.",
        actions=2 if has_plan else 0,
    )
    if has_plan:
        safe = project_name.replace(" ", "_")
        actions[0].download_button("Contractor brief", _brief(project, building, plan, dream, expert=False),
                                   file_name=f"{safe}_contractor_brief.txt", mime="text/plain",
                                   use_container_width=True, key=f"plan_brief_{project_id}")
        actions[1].download_button("Expert hand-off", _brief(project, building, plan, dream, expert=True),
                                   file_name=f"{safe}_expert_handoff.txt", mime="text/plain", type="primary",
                                   use_container_width=True, key=f"plan_handoff_{project_id}")

    if has_plan and plan.measures:
        priced_any = bool(plan.priced)
        ui.stat_cards([
            ("Estimated cost", ui.eur_range(plan.cost_min, plan.cost_max) if priced_any else "—", ""),
            ("Possible grants (BEG EM, 15 %)", ui.eur_range(plan.grant_min, plan.grant_max), ""),
            ("Left to finance", ui.eur_range(plan.cost_min - plan.grant_max, plan.cost_max - plan.grant_min)
             if priced_any else "—", ""),
        ], dark_last=True)
        st.write("")

        if plan.used_default_size and any(m.key in ("flooring", "walls") for m in plan.measures):
            ui.banner("Floor and wall costs assume a typical 16 m² room. Add the room size on My building for a closer estimate.",
                      tone="info", icon="ℹ")
            st.write("")

        with st.container(border=True):
            ui.section("Measures")
            ui.table(["Measure", "Quantity", "Cost range", "Legal check", "Funding"],
                     _measure_rows(plan), footer=FUNDING_FOOTER)

        left, right = st.columns(2)
        with left:
            with st.container(border=True, height="stretch"):
                ui.section("Suggested order")
                st.markdown("\n".join(f"{i}. {s}" for i, s in enumerate(plan.suggested_order(), 1)))
        with right:
            with st.container(border=True, height="stretch"):
                t1, t2 = st.columns([0.55, 0.45], vertical_alignment="center")
                t1.markdown('<p class="rv-section">Tax options</p>', unsafe_allow_html=True)
                t2.markdown(f"<div style='text-align:right'>{ui.badge('Professional decision · L3', 'accent')}</div>",
                            unsafe_allow_html=True)
                for line in plan.tax_notes():
                    st.markdown(line)
                st.caption("A tax advisor makes the final call. The expert hand-off contains everything they need.")

        quotes = {d.get("measure") for d in docs.get("documents", []) if d.get("doc_type") == "Quote"}
        no_offer = [m for m in plan.measures if m.key in MEASURE_LABELS and m.key not in quotes and m.priced]
        if no_offer:
            c1, c2 = st.columns([0.75, 0.25], vertical_alignment="center")
            c1.caption(f"Got a quote for {no_offer[0].name.lower()}? Upload it to compare it with the estimate and check funding.")
            if c2.button("Add an offer", use_container_width=True, key=f"plan_to_docs_{project_id}"):
                ui.go_to("documents")
    elif has_plan:
        ui.banner("Nothing to price yet. Choose what you want to renovate below.", tone="info", icon="ℹ")

    # Ask the assistant
    if has_plan:
        st.write("")
        st.markdown("**Ask the assistant**")
        prompts = [
            ("What funding can I get?", "Which grants, KfW loans or tax options fit my plan, and what do I need to do first?"),
            ("Do I need a permit?", "Do I need a building permit or any approval for the measures in my plan?"),
            ("How can I save money?", "How can I lower the cost of my renovation plan without losing quality?"),
        ]
        for i, (col, (label, prompt)) in enumerate(zip(st.columns(3), prompts)):
            if col.button(label, key=f"plan_prompt_{project_id}_{i}", use_container_width=True, help=prompt):
                ui.go_to("chat", prompt)

    # What to change (dream form)
    st.write("")
    answered = count_answered(questions["dream_twin"], dream)
    with st.expander(f"What do you want to change? · {answered} of {len(questions['dream_twin'])} answered",
                     expanded=not has_plan):
        _, edit_col = st.columns([0.75, 0.25])
        with edit_col:
            with st.popover("Edit questions", icon=":material/tune:", use_container_width=True):
                render_question_editor(user, project, "dream_twin", dream)
        render_twin_form(
            user, project, "dream_twin", questions["dream_twin"], dream,
            submit_label="Update my plan",
            saved_message="Saved. Your plan is updated.",
        )
