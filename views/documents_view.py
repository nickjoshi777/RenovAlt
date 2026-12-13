# Documents and offers: chosen offer, offer comparison, document list
"""
The offer chosen on Renovation plan is shown first (our estimate). Below it come documents
the project already has: their figures can be confirmed, and quotes for the same measure are
compared after funding. There is no upload on this page at the moment.
"""

import os
import string
from typing import Any, Dict, List

import streamlit as st

from services.building_service import get_building_details
from services.documents_service import (
    DOC_TYPES,
    MEASURE_LABELS,
    delete_document,
    doc_type_label,
    document_path,
    load_documents,
    measure_label,
    quotes_by_measure,
    select_offer,
    update_document,
)
from services.i18n import t, num
from services.plan_service import BEG_WINDOW_UW, offer_after_funding
from services.questionnaire_service import load_questionnaire_answers
from views import ui
from views.plan_view import render_chosen_offer

MEASURE_KEYS = list(MEASURE_LABELS)


def _ctx(user: Dict, project: Dict):
    return user.get("email", ""), project.get("project_number", 1), project.get("project_name", "Renovation project")


def _num(value: Any):
    return float(value) if value not in (None, "") else None


def _doc_form(user: Dict, project: Dict, doc: Dict[str, Any], key: str) -> None:
    """Form to check/correct what was read from a document, then confirm or remove it."""
    email, num, name = _ctx(user, project)
    k = f"{key}_{doc['id']}"
    with st.form(f"doc_form_{k}", border=False):
        c1, c2, c3 = st.columns(3)
        doc_type = c1.selectbox(t("Type"), DOC_TYPES, index=DOC_TYPES.index(doc.get("doc_type", "Other")),
                                format_func=doc_type_label, key=f"doc_type_{k}")
        measure = c2.selectbox(t("Linked measure"), MEASURE_KEYS, format_func=measure_label, key=f"doc_measure_{k}",
                               index=MEASURE_KEYS.index(doc.get("measure", "other")) if doc.get("measure") in MEASURE_KEYS else len(MEASURE_KEYS) - 1)
        supplier = c3.text_input(t("Company"), value=doc.get("supplier") or "", key=f"doc_supplier_{k}")
        c4, c5, c6 = st.columns(3)
        amount = c4.number_input(t("Total amount (€)"), min_value=0.0, step=10.0, value=_num(doc.get("amount_eur")),
                                 placeholder=t("e.g. 11400"), key=f"doc_amount_{k}")
        labour = c5.number_input(t("Labour share (€)"), min_value=0.0, step=10.0, value=_num(doc.get("labour_eur")),
                                 placeholder=t("Optional"), help=t("Needed for the § 35a tax deduction on invoices."),
                                 key=f"doc_labour_{k}")
        uw = c6.number_input(t("Window U-value Uw"), min_value=0.3, max_value=6.0, step=0.05, value=_num(doc.get("uw_value")),
                             placeholder=t("Windows only"), help=t("Shown on window quotes, in W/m²K."), key=f"doc_uw_{k}")
        b1, b2, _ = st.columns([0.25, 0.2, 0.55])
        confirm = b1.form_submit_button(t("Confirm values"), type="primary", use_container_width=True,
                                        key=f"doc_confirm_{k}")
        remove = b2.form_submit_button(t("Remove"), use_container_width=True, key=f"doc_remove_{k}")
    if confirm:
        update_document(email, num, name, doc["id"], {
            "doc_type": doc_type, "measure": measure, "supplier": supplier.strip(),
            "amount_eur": amount, "labour_eur": labour, "uw_value": uw, "confirmed": True,
        })
        st.rerun()
    if remove:
        delete_document(email, num, name, doc["id"])
        st.rerun()


def _offer_comparison(user: Dict, project: Dict, measure: str, offers: List[Dict], selected_id: str) -> None:
    email, num, name = _ctx(user, project)
    results = []
    for i, d in enumerate(offers[:3]):
        price = float(d["amount_eur"])
        uw = float(d["uw_value"]) if d.get("uw_value") else None
        results.append((string.ascii_uppercase[i], d, offer_after_funding(measure, price, uw)))
    best = min(results, key=lambda r: r[2]["after"])

    with st.container(border=True):
        ui.section(t("Offer comparison · {measure}", measure=measure_label(measure)),
                   t("Compare like for like: check that the offers cover the same scope."))
        cols = st.columns(len(results))
        for col, (letter, d, r) in zip(cols, results):
            tags = []
            if d["id"] == selected_id:
                tags.append(ui.badge(t("In your plan"), "neutral"))
            if len(results) > 1 and d["id"] == best[1]["id"]:
                tags.append(ui.badge(t("Lower cost after funding"), "ok"))
            with col:
                with st.container(border=True):
                    h1, h2 = st.columns([0.4, 0.6], vertical_alignment="center")
                    h1.markdown(f"**{t('Offer {letter}', letter=letter)}**")
                    h2.markdown(f"<div style='text-align:right'>{' '.join(tags)}</div>", unsafe_allow_html=True)
                    st.caption(d.get("supplier") or d.get("filename"))
                    items = [(t("Price"), ui.eur(float(d["amount_eur"])))]
                    if measure == "windows":
                        items.append((t("U-value (Uw)"), num(float(d['uw_value']), ".2f") if d.get("uw_value") else t("not stated")))
                        if r["limit"] is not None:
                            items.append((t("Legal limit {limit}", limit=num(r['limit'], ".1f")),
                                          t("Met") if r["legal_ok"] else t("Not met")))
                        items.append((t("BEG grant (15 %)"), f"− {ui.eur(r['grant'])}" if r["grant"] else t("None")))
                    ui.rows(items, total=(t("Cost after funding"),
                                          ui.eur(r["after"], cents=True) if r["grant"] else ui.eur(r["after"])))
                    if not d.get("confirmed"):
                        st.caption(t("Values read automatically · please confirm below"))

        if len(results) > 1:
            letter, d, r = best
            others = [x for x in results if x[1]["id"] != d["id"]]
            diff = min(x[2]["after"] for x in others) - r["after"]
            if diff > 0:
                text = t("Offer {letter} is {amount} cheaper after funding", letter=letter, amount=ui.eur(diff, cents=True))
            else:
                text = t("Offer {letter} costs the same after funding", letter=letter)
            if r["grant"]:
                text += t(", if the grant is approved. Apply before signing; an energy-efficiency expert must be involved.")
            else:
                text += "."
            if measure == "windows" and not any(x[2]["grant"] for x in results):
                text += " " + t("None of the offers qualifies for BEG funding (needs Uw {uw} or better).",
                                uw=num(BEG_WINDOW_UW, ".2f"))
            t1, t2 = st.columns([0.72, 0.28], vertical_alignment="center")
            t1.markdown(text)
            if d["id"] != selected_id:
                with t2.container(key=f"rv-accent-use-{measure}"):
                    if st.button(t("Use Offer {letter} in plan", letter=letter), use_container_width=True,
                                 key=f"use_offer_{d['id']}"):
                        select_offer(email, num, name, measure, d["id"])
                        st.toast(t("Offer {letter} is now in your plan", letter=letter))
                        st.rerun()
        elif results[0][1]["id"] != selected_id:
            if st.button(t("Use this offer in plan"), key=f"use_offer_{results[0][1]['id']}"):
                select_offer(email, num, name, measure, results[0][1]["id"])
                st.rerun()


def render_documents_view(user: Dict, project: Dict) -> None:
    email, num, name = _ctx(user, project)
    data = load_documents(email, num, name)
    docs = data["documents"]

    ui.page_header(t("Documents and offers"), t("The offer you chose, and your project documents."))

    render_chosen_offer(user, project, data.get("plan_offer"))

    if not docs:
        return

    # Offers grouped by measure
    for measure, offers in quotes_by_measure(data).items():
        _offer_comparison(user, project, measure, offers, data["selected_offers"].get(measure, ""))

    # Values to confirm
    pending = [d for d in docs if not d.get("confirmed")]
    for d in pending:
        with st.container(border=True):
            ui.section(t("Check {file}", file=d["filename"]),
                       t("We read these values from the document. Correct anything that's wrong."))
            _doc_form(user, project, d, "pending")

    # All documents
    invoiced = sum(float(d.get("amount_eur") or 0) for d in docs if d.get("doc_type") == "Invoice")
    with st.container(border=True):
        h1, h2 = st.columns([0.6, 0.4], vertical_alignment="center")
        h1.markdown(f'<p class="rv-section">{ui.esc(t("All documents"))}</p>', unsafe_allow_html=True)
        h2.markdown(f"<div style='text-align:right;color:#5F6B72'>"
                    f"{ui.esc(t('Invoiced so far: {amount}', amount=ui.eur(invoiced)))}</div>",
                    unsafe_allow_html=True)
        rows = []
        for d in docs:
            amount = ui.eur(float(d["amount_eur"])) if d.get("amount_eur") else "–"
            sub = ""
            if d.get("doc_type") == "Invoice" and d.get("labour_eur"):
                labour = float(d["labour_eur"])
                sub = t("Labour {labour} · § 35a estimate {estimate}",
                        labour=ui.eur(labour), estimate=ui.eur(min(1200.0, labour * 0.2)))
            elif d.get("uw_value"):
                sub = f"Uw {num(float(d['uw_value']), '.2f')}"
            status = ui.badge(t("Confirmed"), "ok") if d.get("confirmed") else ui.badge(t("Read · confirm values"), "warn")
            rows.append((ui.two_line(d["filename"], d.get("supplier", "")), doc_type_label(d.get("doc_type", "Other")),
                         measure_label(d.get("measure") or "other"), ui.two_line(amount, sub, bold=False), status))
        ui.table([t("Document"), t("Type"), t("Linked measure"), t("Amount"), t("Status")], rows)

    # Edit / download a confirmed document
    confirmed = [d for d in docs if d.get("confirmed")]
    if confirmed:
        with st.expander(t("Edit or download a document")):
            pick = st.selectbox(t("Document"), confirmed, format_func=lambda d: d["filename"],
                                key=f"docs_pick_{project.get('id', '')}")
            path = document_path(email, num, name, pick)
            if os.path.exists(path):
                with open(path, "rb") as f:
                    st.download_button(t("Download file"), f.read(), file_name=pick["filename"],
                                       mime=pick.get("mime_type"), key=f"docs_dl_{pick['id']}")
            _doc_form(user, project, pick, "edit")

    # Tax hint for invoices
    building = get_building_details(project, load_questionnaire_answers(email, num, name, sync_from_s3=False))
    if any(d.get("doc_type") == "Invoice" for d in docs) and building.get("ownership_role") in (None, "", "Owner-occupier"):
        st.caption(t("Keep invoices that show labour costs separately and pay by bank transfer, "
                     "so you can claim 20 % of the labour under § 35a (up to €1,200 per year)."))
