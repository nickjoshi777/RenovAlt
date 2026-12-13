# AI agents: the PydanticAI workflow (planner, scope, regulations, cost, schedule) for this project
"""
Runs the agent pipeline from ai_backend/ on the data the user entered on My building.
The LLM steps run on the remote Ollama server (ai_backend/.env); cost and schedule are deterministic code.
Results stay in the session; press the button again after changing answers.
"""

from typing import Any, Dict

import streamlit as st

from services.agent_bridge import backend_status, risk_check, run_agents, to_room_request
from services.building_service import get_building_details, missing_fields
from views import ui
from views.questionnaire_view import load_forms

_SOURCE = {"LLM": "🤖 chosen by the planner LLM", "business rule (code)": "📏 added by a business rule (code)",
           "LLM + code safety net": "🤖 planner LLM + ⚙️ code safety net",
           "automatic (bridge)": "🌉 runs automatically as the bridge to the other agents",
           "always (safety check)": "🛡️ always runs (safety check on the digital twin)"}
_SEVERITY = {"high": "🔴", "medium": "🟠", "low": "🟢"}

# Traffic-light colours of the published Nohl matrix (DGUV legend: green / yellow / red): (background, text)
_LEVEL_STYLE = {"low": ("#E0F4EF", "#1D7A6F"), "medium": ("#F9F1DE", "#9A6917"), "high": ("#FAE6ED", "#C6104F")}
_LEVEL_WORD = {"high": "act without delay", "medium": "action advisable", "low": "low"}


def _risk_summary_html(flags) -> str:
    """Three chips: how many risks per level."""
    chips = []
    for level, label in (("high", "act without delay"), ("medium", "action advisable"), ("low", "low / tips")):
        bg, fg = _LEVEL_STYLE[level]
        n = sum(f.severity == level for f in flags)
        chips.append(f'<div style="flex:1;background:{bg};border-radius:12px;padding:10px 14px">'
                     f'<div style="font-size:28px;font-weight:700;color:{fg};line-height:1.1">{n}</div>'
                     f'<div style="font-size:13px;color:{fg};font-weight:600">{label}</div></div>')
    return f'<div style="display:flex;gap:10px;margin:4px 0 14px">{"".join(chips)}</div>'


def _risk_matrix_html(numbered) -> str:
    """The published Nohl matrix (likelihood x harm) as a heat map, with each scored risk as a numbered dot."""
    from pipeline.risk_matrix import NOHL     # ai_backend is on sys.path via services.agent_bridge
    cols = ["very low", "low", "medium", "high"]
    rows = ["fatal", "serious", "moderate", "minor"]          # worst harm on top
    head = "".join(f'<th style="font-weight:500;font-size:12px;color:#697184;padding:4px">{c}</th>' for c in cols)
    body = ""
    for harm in rows:
        cells = ""
        for i, like in enumerate(cols):
            level = NOHL[harm][i]
            bg, fg = _LEVEL_STYLE[level]
            dots = "".join(
                f'<span title="{ui.esc(f.title)}" style="display:inline-block;width:24px;height:24px;line-height:24px;'
                f'border-radius:50%;background:{fg};color:white;font-size:12px;font-weight:700;margin:1px">{n}</span>'
                for n, f in numbered if f.likelihood == like and f.harm == harm)
            cells += (f'<td style="background:{bg};border:3px solid white;border-radius:8px;height:46px;'
                      f'text-align:center;vertical-align:middle">{dots}</td>')
        body += (f'<tr><th style="font-weight:600;font-size:12px;color:#1F2539;text-align:right;padding-right:8px;'
                 f'white-space:nowrap">{harm}</th>{cells}</tr>')
    return ('<div style="font-size:12px;font-weight:700;color:#3A68A6;letter-spacing:.3px">RISK MATRIX · '
            'NOHL (DGUV/IFA 09/2020)</div>'
            '<table style="width:100%;border-collapse:separate;table-layout:fixed;margin-top:4px">'
            f'<tr><th style="width:74px;font-size:11px;color:#697184;text-align:right;padding-right:8px">harm ↓ / '
            f'likelihood →</th>{head}</tr>{body}</table>')


def _render_risk(report, live: bool) -> None:
    """'Before you start': hidden risks found in the digital twin, each with its checked source.
    Top: summary chips + the Nohl matrix with every scored risk placed in its cell. Below: one short card per
    risk with the same number; why / how scored / sources fold away."""
    if not report.flags:
        st.success("No hidden risks found for this room with the data entered so far.")
    else:
        order = {"high": 0, "medium": 1, "low": 2}
        flags = sorted(report.flags, key=lambda f: order[f.severity])        # most urgent first
        numbered = list(enumerate(flags, 1))
        st.markdown(_risk_summary_html(flags), unsafe_allow_html=True)
        left, right = st.columns([3, 2], gap="large")
        with left:
            st.markdown(_risk_matrix_html(numbered), unsafe_allow_html=True)
        with right:
            scored = [(n, f) for n, f in numbered if f.likelihood]
            other = [(n, f) for n, f in numbered if not f.likelihood]
            if scored:
                st.markdown("**In the matrix**")
                for n, f in scored:
                    st.markdown(f"{_SEVERITY[f.severity]} **{n}** · {f.title}")
            if other:
                st.markdown("**Duties, mould size and tips** (not hazards on the matrix)")
                for n, f in other:
                    st.markdown(f"{_SEVERITY[f.severity]} **{n}** · {f.title}")
        st.write("")
        for n, f in numbered:
            bg, fg = _LEVEL_STYLE[f.severity]
            with st.container(border=True):
                st.markdown(
                    f'<span style="display:inline-block;width:26px;height:26px;line-height:26px;border-radius:50%;'
                    f'background:{fg};color:white;text-align:center;font-weight:700;margin-right:8px">{n}</span>'
                    f'<b>{ui.esc(f.title)}</b> &nbsp;<span style="background:{bg};color:{fg};border-radius:10px;'
                    f'padding:2px 10px;font-size:12px;font-weight:700">{f.severity.upper()} · '
                    f'{_LEVEL_WORD[f.severity]}</span> &nbsp;<span style="color:#697184;font-size:13px">'
                    f'{ui.esc(f.category)}</span>', unsafe_allow_html=True)
                st.write(f.plain or f.action)
                with st.expander("Why, how the level was set, and sources"):
                    if f.plain:
                        st.markdown(f"**Exact wording (code):** {f.action}")
                    how = (f"likelihood **{f.likelihood}** × harm **{f.harm}** → **{f.severity}** ({f.method})"
                           if f.likelihood else f"**{f.severity}** ({f.method})")
                    st.markdown(f"**Why:** {f.why}  \n**Level:** {how}. {f.reason}")
                    st.caption("📄 " + " · ".join(f"{r.source}, {r.section}, p. {r.page}" for r in f.refs))
    if report.missing:
        st.info("Add this on My building for a more precise check: " + ", ".join(report.missing))
    who = ("rules in code; wording by " + report.explained_by) if report.explained_by != "code" else "rules in code"
    st.caption(f"{report.caveat} Source of this list: {who}."
               + ("" if live else " Jobs found by keyword matching; run the agents for the full check."))


_CONF = {"high": "🟢 high", "medium": "🟠 medium", "low": "🔴 low"}


def _render_packages(pk) -> None:
    """Basic / Standard / Premium: same work, different quality, each line traceable to its sources."""
    st.markdown("#### 📦 Packages: Basic · Standard · Premium")
    adv = pk.advice
    if adv:
        with st.container(border=True):
            st.markdown(f"**Suggested: {adv.recommended.capitalize()}**: {adv.reason}")
            for n in adv.notes:
                st.write(f"• **{n.package.capitalize()}**: {n.text}")
            st.caption(f"Chosen and worded by {pk.advised_by}. Every price comes from the calculation code, "
                       "not from the LLM.")
    cols = st.columns(3)
    for col, p in zip(cols, pk.packages):
        star = " ⭐" if adv and adv.recommended == p.name else ""
        col.metric(p.name.capitalize() + star + " · expected (incl. VAT)", ui.eur(p.expected_total))
        col.caption(f"Likely {ui.eur_range(p.likely_min, p.likely_max)} (± {ui.eur(p.sigma_total)})  \n"
                    f"Possible {ui.eur_range(p.total_min, p.total_max)}  \n"
                    f"{p.title.split(': ', 1)[1]} · confidence {_CONF[p.confidence]}")
    st.caption("Expected = PERT three-point estimate per activity, (O + 4M + P) / 6. Likely range = expected ± 1 σ, "
               "σ combined by root-sum-square (about 68 % likely). Possible range = every activity at its cheapest "
               "or most expensive at once.")
    for p, tab in zip(pk.packages, st.tabs([p.name.capitalize() for p in pk.packages])):
        with tab:
            st.dataframe([{"Activity": l.activity, "Specification": l.spec, "Qty": l.quantity, "Unit": l.unit,
                           "€/unit incl. VAT": f"{l.unit_price_min:,.0f}–{l.unit_price_max:,.0f}",
                           "Material € (net)": f"{l.material_min:,.0f}–{l.material_max:,.0f}" if l.material_max else "n/a",
                           "Labour € (net)": f"{l.labour_min:,.0f}–{l.labour_max:,.0f}" if l.labour_max else "n/a",
                           "Expected € (net)": f"{l.expected_net:,.0f} ± {l.sigma_net:,.0f}",
                           "Possible € (net)": f"{l.subtotal_min:,.0f}–{l.subtotal_max:,.0f}",
                           "Confidence": _CONF[l.confidence]} for l in p.lines],
                         width="stretch", hide_index=True)
            rows = [(e.label, f"{e.min:,.0f}–{e.max:,.0f}", e.basis) for e in p.extras]
            rows += [("Net total", f"{p.net_min:,.0f}–{p.net_max:,.0f}", ""),
                     (f"VAT {p.vat_rate:.0%}", f"{p.vat_min:,.0f}–{p.vat_max:,.0f}", ""),
                     ("Possible total incl. VAT", f"{p.total_min:,.0f}–{p.total_max:,.0f}", "a range, not a guaranteed price"),
                     ("Expected total incl. VAT", f"{p.expected_total:,.0f} ± {p.sigma_total:,.0f}",
                      f"likely {p.likely_min:,.0f}–{p.likely_max:,.0f} (PERT, about 68 %)")]
            st.dataframe([{"Additional cost / total": a, "€": b, "Basis": c} for a, b, c in rows],
                         width="stretch", hide_index=True)
            with st.expander("How each price was calculated"):
                for l in p.lines:
                    st.markdown(f"**{l.activity}**: {l.spec}")
                    for e in l.estimates:
                        st.write(f"• {e.method.replace('_', ' ')}: €{e.min:,.0f}–{e.max:,.0f} per {l.unit} "
                                 f"(weight {e.weight}) · {e.source} · {e.note}")
                    st.caption(f"PERT per {l.unit}: O {l.unit_price_min:,.0f}, M {l.unit_price_likely:,.0f}, "
                               f"P {l.unit_price_max:,.0f} → E {l.unit_price_expected:,.0f} incl. VAT  \n"
                               f"Labour: {l.labour_basis}  \nMaterial: {l.material_basis}  \nSources: "
                               + " · ".join(f"[{s.name}]({s.url}) ({s.published})" for s in l.sources))
                    for f in l.flags:
                        st.caption("⚠️ " + f)
    with st.expander("Method, unverified items and limits"):
        for m in pk.method:
            st.write("• " + m)
        st.markdown("**Not verified / assumptions**")
        for u in pk.unverified:
            st.write("• " + u)
    st.warning(pk.caveat)


def _days(lo: int, hi: int) -> str:
    return str(lo) if lo == hi else f"{lo}–{hi}"


def _status_line() -> None:
    s = st.session_state.get("agents_backend_status")
    if s is None:
        s = st.session_state["agents_backend_status"] = backend_status()
    parts = [("✅" if s["model_ok"] else "⚠️" if s["ollama_ok"] else "❌") + f" Model `{s['model']}`"
             + ("" if s["ollama_ok"] else " (server not reachable)"),
             ("✅" if s["chunks"] else "❌") + f" Search index: {s['chunks']} chunks"]
    c1, c2 = st.columns([5, 1])
    c1.caption(" · ".join(parts))
    if c2.button("Re-check", key="agents_recheck", type="tertiary"):
        st.session_state.pop("agents_backend_status", None)
        st.rerun()


def _render_results(res: Dict[str, Any], steps, events, answer: str) -> None:
    st.success(answer or "(no answer)")
    plan, skipped = res.get("plan"), res.get("skipped", {})
    if plan:
        chips = ["🟢 " + s["agent"] for s in steps] + [f"⚪ {a} (skipped)" for a in skipped]
        st.markdown(f"**Agents for this request:** {' · '.join(chips) or 'none'}  \n*{plan.reason}*")
    if (scope := res.get("scope")):
        st.markdown(f"**Jobs understood by the Scope agent:** {', '.join(scope.items) or 'none'} "
                    f"({scope.source}) — {scope.summary}")

    t_risk, t_reg, t_cost, t_sched, t_trace = st.tabs(["⚠️ Before you start", "⚖️ Regulations", "💶 Cost estimate",
                                                        "📅 Schedule", "🧭 Agent trace"])
    with t_risk:
        if res.get("risk"):
            _render_risk(res["risk"], live=True)
        else:
            st.info("Risk agent not called: this request needs no renovation work.")
    with t_reg:
        rep = res.get("regulations")
        if not rep:
            st.info("Regulation agent not called: " + skipped.get("regulations", "not needed for this request"))
        else:
            for f in rep.findings:
                st.markdown(f"**{f.topic}** — {f.statement}")
                st.caption(f"📄 {f.source} · {f.section}" + (f" · p. {f.page}" if f.page else ""))
            st.warning(rep.caveat)
            with st.expander("Evidence retrieved from Qdrant"):
                for p in res.get("passages", []):
                    st.markdown(f"**{p['title']}** · {p['section']} · score {p['score']}")
                    st.text(p["text"][:500])
    with t_cost:
        est = res.get("cost")
        if not est:
            st.info("Cost agent not called: " + skipped.get("cost", "not needed for this request"))
        elif not est.lines:
            st.warning("Nothing could be priced: the requested work is not in the price list.")
        else:
            m1, m2, m3 = st.columns(3)
            m1.metric("Estimated range (incl. VAT)" + (" · economy" if est.tier == "economy" else ""),
                      ui.eur_range(est.total_min, est.total_max))
            if est.grant_max:
                m2.metric(f"Possible {int(est.grant.rate * 100)} % grant", ui.eur_range(est.grant_min, est.grant_max))
                m3.metric("Cost after grant", ui.eur_range(est.total_min - est.grant_min, est.total_max - est.grant_max))
                st.caption(f"Grant source: {est.grant.source}, {est.grant.section}. {est.grant.note}")
            if (bud := res.get("budget")):
                {"within": st.success, "economy": st.info, "over": st.warning}[bud["status"]](
                    f"Budget {ui.eur(bud['budget'])}: {bud['note']}")
            st.dataframe([{"Item": l.item, "Qty": l.quantity, "Unit": l.unit,
                           "€ per unit (incl. VAT)": f"{l.unit_price_min:,.0f}–{l.unit_price_max:,.0f}"
                                                     if l.unit_price_max else "",
                           "Hours": f"{l.hours_min}–{l.hours_max}" if l.hours_max else "",
                           "Line total € (net)": f"{l.min_total:,.0f}–{l.max_total:,.0f}",
                           "Source": l.source or l.note, "Link": l.url or None}
                          for l in est.lines], width="stretch", hide_index=True,
                         column_config={"Link": st.column_config.LinkColumn("Link", display_text="open")})
            st.caption("Prices per unit are published ranges from commercial cost guides (estimates, not a quote). "
                       "Hours are our assumption and are only used for the schedule.")
            with st.expander("Assumptions"):
                for a in est.assumptions:
                    st.write("• " + a)
            if (pk := res.get("packages")) and pk.packages and pk.packages[0].lines:
                _render_packages(pk)
    with t_sched:
        sch = res.get("schedule")
        if not sch:
            st.info("Schedule agent not called: " + skipped.get("schedule", "not needed for this request"))
        else:
            s1, s2, s3 = st.columns(3)
            s1.metric("Working days", _days(sch.work_days_min, sch.work_days_max))
            s2.metric("Earliest start", f"{sch.start:%d.%m.%Y}")
            s3.metric("Finished", f"{sch.finish_min:%d.%m.%Y}" if sch.finish_min == sch.finish_max
                      else f"{sch.finish_min:%d.%m.%Y} – {sch.finish_max:%d.%m.%Y}")
            if sch.notice:
                st.info(f"Tenant: the landlord must announce the work {sch.notice.months} months before it starts "
                        f"({sch.notice.section}).")
            st.markdown("**Milestones**")
            for m in sch.milestones:
                st.write("• " + m)
            st.dataframe([{"Order": p.order, "Phase": p.name, "Working days": _days(p.work_days_min, p.work_days_max),
                           "Drying (days)": p.wait_days, "Material delivery (days)": p.lead_days, "Basis": p.note}
                          for p in sch.phases], width="stretch", hide_index=True)
    with t_trace:
        for i, s in enumerate(steps, 1):
            st.markdown(f"**{i}. {s['agent']}** — {_SOURCE.get(s['source'], '⚙️ chosen by the keyword backup')}")
        st.markdown("**Full timeline**")
        for ev in events:
            st.markdown(f"`{ev['t']:>6.1f}s` **{ev['who']}** — {ev['title']}")
            if ev["detail"]:
                st.code(ev["detail"], language=None)


def render_agents_view(user: Dict, project: Dict) -> None:
    project_id = project.get("id", "")
    ui.page_header("AI agents", "Regulations, cost and schedule from the PydanticAI agents, based on My building.")
    _status_line()

    _, answers = load_forms(user, project)
    building = get_building_details(project, answers)
    if not answers.get("dream_twin"):
        ui.banner("Answer the questions on My building first, so the agents know what you want to change.")
        return
    if missing_fields(building):
        ui.banner(f"Complete your building data on My building first: {', '.join(missing_fields(building))}.")
        return

    try:
        request, assumptions = to_room_request(project, building, answers)
    except Exception as exc:          # the project data could not be turned into a valid request
        st.error(f"Could not prepare the request for the agents: {exc}")
        return

    with st.expander("What the agents receive", expanded=False):
        st.json(request.model_dump(), expanded=False)
        for a in assumptions:
            st.caption("Assumed: " + a)

    key = f"agents_out_{project_id}"
    if key not in st.session_state:
        with st.expander("⚠️ Before you start: hidden risks in this room (from your digital twin)", expanded=True):
            _render_risk(risk_check(request), live=False)

    if st.button("Run AI agents", type="primary", key=f"agents_run_{project_id}"):
        with st.status("Agents running (the language model is on the remote server, this takes about a minute)...",
                       expanded=True) as status:
            def show(ev: Dict) -> None:
                st.markdown(f"`{ev['t']:>6.1f}s` **{ev['who']}** — {ev['title']}")
            try:
                answer, deps, steps = run_agents(request, listener=show)
            except Exception as exc:
                status.update(label="Agents failed", state="error")
                st.error(f"{type(exc).__name__}: {exc}")
                return
            status.update(label="Done", state="complete", expanded=False)
        st.session_state[key] = (answer, deps.results, steps, deps.events)

    if key in st.session_state:
        answer, res, steps, events = st.session_state[key]
        _render_results(res, steps, events, answer)
