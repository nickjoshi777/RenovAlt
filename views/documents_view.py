# Documents and offers: upload, AI read-out, offer comparison, document list
"""
Users upload quotes, invoices and certificates. The assistant reads the key figures
(amount, labour share, window Uw value), the user confirms them, and quotes for the
same measure are compared after funding. A chosen quote is shown on the renovation
plan, above the three estimated offers.
"""

import os
import string
from typing import Any, Dict, List

import streamlit as st

from services.building_service import get_building_details
from services.documents_service import (
    DOC_TYPES,
    MEASURE_LABELS,
    add_document,
    delete_document,
    document_path,
    load_documents,
    quotes_by_measure,
    read_document_with_ai,
    select_offer,
    update_document,
)
from services.plan_service import BEG_WINDOW_UW, offer_after_funding
from services.questionnaire_service import load_questionnaire_answers
from views import ui

MEASURE_KEYS = list(MEASURE_LABELS)


def _ctx(user: Dict, project: Dict):
    return user.get("email", ""), project.get("project_number", 1), project.get("project_name", "Renovation project")


def _num(value: Any):
    return float(value) if value not in (None, "") else None


def _doc_form(user: Dict, project: Dict, doc: Dict[str, Any], key: str) -> None:
    """Form to check/correct what was read from a document, then confirm or remove it."""
    email, num, name = _ctx(user, project)
    with st.form(f"doc_form_{key}_{doc['id']}", border=False):
        c1, c2, c3 = st.columns(3)
        doc_type = c1.selectbox("Type", DOC_TYPES, index=DOC_TYPES.index(doc.get("doc_type", "Other")))
        measure = c2.selectbox("Linked measure", MEASURE_KEYS, format_func=MEASURE_LABELS.get,
                               index=MEASURE_KEYS.index(doc.get("measure", "other")) if doc.get("measure") in MEASURE_KEYS else len(MEASURE_KEYS) - 1)
        supplier = c3.text_input("Company", value=doc.get("supplier") or "")
        c4, c5, c6 = st.columns(3)
        amount = c4.number_input("Total amount (€)", min_value=0.0, step=10.0, value=_num(doc.get("amount_eur")),
                                 placeholder="e.g. 11400")
        labour = c5.number_input("Labour share (€)", min_value=0.0, step=10.0, value=_num(doc.get("labour_eur")),
                                 placeholder="Optional", help="Needed for the § 35a tax deduction on invoices.")
        uw = c6.number_input("Window U-value Uw", min_value=0.3, max_value=6.0, step=0.05, value=_num(doc.get("uw_value")),
                             placeholder="Windows only", help="Shown on window quotes, in W/m²K.")
        b1, b2, _ = st.columns([0.25, 0.2, 0.55])
        confirm = b1.form_submit_button("Confirm values", type="primary", use_container_width=True)
        remove = b2.form_submit_button("Remove", use_container_width=True)
    if confirm:
        update_document(email, num, name, doc["id"], {
            "doc_type": doc_type, "measure": measure, "supplier": supplier.strip(),
            "amount_eur": amount, "labour_eur": labour, "uw_value": uw, "confirmed": True,
        })
        st.rerun()
    if remove:
        delete_document(email, num, name, doc["id"])
        st.rerun()


def _upload(user: Dict, project: Dict, where: str) -> None:
    email, num, name = _ctx(user, project)
    files = st.file_uploader("Quotes, invoices or certificates (PDF or photo)", type=["pdf", "png", "jpg", "jpeg"],
                             accept_multiple_files=True, key=f"docs_up_{where}_{project.get('id', '')}")
    if files and st.button("Upload and read", type="primary", use_container_width=True,
                           key=f"docs_up_btn_{where}_{project.get('id', '')}"):
        for f in files:
            data = f.read()
            with ui.busy(f"Reading {f.name}..."):
                fields = read_document_with_ai(data, f.type or "")
            add_document(email, num, name, data, f.name, f.type or "application/octet-stream", fields)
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
        ui.section(f"Offer comparison · {MEASURE_LABELS.get(measure, measure)}",
                   "Compare like for like: check that the offers cover the same scope.")
        cols = st.columns(len(results))
        for col, (letter, d, r) in zip(cols, results):
            tags = []
            if d["id"] == selected_id:
                tags.append(ui.badge("In your plan", "neutral"))
            if len(results) > 1 and d["id"] == best[1]["id"]:
                tags.append(ui.badge("Lower cost after funding", "ok"))
            with col:
                with st.container(border=True):
                    h1, h2 = st.columns([0.4, 0.6], vertical_alignment="center")
                    h1.markdown(f"**Offer {letter}**")
                    h2.markdown(f"<div style='text-align:right'>{' '.join(tags)}</div>", unsafe_allow_html=True)
                    st.caption(d.get("supplier") or d.get("filename"))
                    items = [("Price", ui.eur(float(d["amount_eur"])))]
                    if measure == "windows":
                        items.append(("U-value (Uw)", f"{float(d['uw_value']):.2f}" if d.get("uw_value") else "not stated"))
                        if r["limit"] is not None:
                            items.append((f"Legal limit {r['limit']:.1f}", "Met" if r["legal_ok"] else "Not met"))
                        items.append(("BEG grant (15 %)", f"− {ui.eur(r['grant'])}" if r["grant"] else "None"))
                    ui.rows(items, total=("Cost after funding", f"€{r['after']:,.2f}" if r["grant"] else ui.eur(r["after"])))
                    if not d.get("confirmed"):
                        st.caption("Values read automatically · please confirm below")

        if len(results) > 1:
            letter, d, r = best
            others = [x for x in results if x[1]["id"] != d["id"]]
            diff = min(x[2]["after"] for x in others) - r["after"]
            text = f"Offer {letter} is €{diff:,.2f} cheaper after funding" if diff > 0 else f"Offer {letter} costs the same after funding"
            if r["grant"]:
                text += ", if the grant is approved. Apply before signing; an energy-efficiency expert must be involved."
            else:
                text += "."
            if measure == "windows" and not any(x[2]["grant"] for x in results):
                text += f" None of the offers qualifies for BEG funding (needs Uw {BEG_WINDOW_UW:.2f} or better)."
            t1, t2 = st.columns([0.72, 0.28], vertical_alignment="center")
            t1.markdown(text)
            if d["id"] != selected_id:
                with t2.container(key=f"rv-accent-use-{measure}"):
                    if st.button(f"Use Offer {letter} in plan", use_container_width=True, key=f"use_offer_{d['id']}"):
                        select_offer(email, num, name, measure, d["id"])
                        st.toast(f"Offer {letter} is now in your plan")
                        st.rerun()
        elif results[0][1]["id"] != selected_id:
            if st.button("Use this offer in plan", key=f"use_offer_{results[0][1]['id']}"):
                select_offer(email, num, name, measure, results[0][1]["id"])
                st.rerun()


def render_documents_view(user: Dict, project: Dict) -> None:
    email, num, name = _ctx(user, project)
    data = load_documents(email, num, name)
    docs = data["documents"]

    actions = ui.page_header(
        "Documents and offers",
        "Upload quotes and invoices. The assistant reads them and links them to your plan.",
        actions=1,
    )
    with actions[0]:
        with st.popover("Upload document", icon=":material/upload:", use_container_width=True):
            _upload(user, project, "header")

    if not docs:
        with st.container(border=True):
            ui.section("No documents yet")
            st.write("Upload a contractor's quote, an invoice or your energy certificate. "
                     "We read the price, labour share and window values, check the legal limit and funding, "
                     "and compare offers for the same work.")
            _upload(user, project, "empty")
        return

    # Offers grouped by measure
    for measure, offers in quotes_by_measure(data).items():
        _offer_comparison(user, project, measure, offers, data["selected_offers"].get(measure, ""))

    # Values to confirm
    pending = [d for d in docs if not d.get("confirmed")]
    for d in pending:
        with st.container(border=True):
            ui.section(f"Check {d['filename']}", "We read these values from the document. Correct anything that's wrong.")
            _doc_form(user, project, d, "pending")

    # All documents
    invoiced = sum(float(d.get("amount_eur") or 0) for d in docs if d.get("doc_type") == "Invoice")
    with st.container(border=True):
        h1, h2 = st.columns([0.6, 0.4], vertical_alignment="center")
        h1.markdown('<p class="rv-section">All documents</p>', unsafe_allow_html=True)
        h2.markdown(f"<div style='text-align:right;color:#5F6B72'>Invoiced so far: {ui.eur(invoiced)}</div>",
                    unsafe_allow_html=True)
        rows = []
        for d in docs:
            amount = ui.eur(float(d["amount_eur"])) if d.get("amount_eur") else "–"
            sub = ""
            if d.get("doc_type") == "Invoice" and d.get("labour_eur"):
                labour = float(d["labour_eur"])
                sub = f"Labour {ui.eur(labour)} · § 35a estimate {ui.eur(min(1200.0, labour * 0.2))}"
            elif d.get("uw_value"):
                sub = f"Uw {float(d['uw_value']):.2f}"
            status = ui.badge("Confirmed", "ok") if d.get("confirmed") else ui.badge("Read · confirm values", "warn")
            rows.append((ui.two_line(d["filename"], d.get("supplier", "")), d.get("doc_type", "Other"),
                         MEASURE_LABELS.get(d.get("measure"), "Other"), ui.two_line(amount, sub, bold=False), status))
        ui.table(["Document", "Type", "Linked measure", "Amount", "Status"], rows)

    # Edit / download a confirmed document
    confirmed = [d for d in docs if d.get("confirmed")]
    if confirmed:
        with st.expander("Edit or download a document"):
            pick = st.selectbox("Document", confirmed, format_func=lambda d: d["filename"],
                                key=f"docs_pick_{project.get('id', '')}")
            path = document_path(email, num, name, pick)
            if os.path.exists(path):
                with open(path, "rb") as f:
                    st.download_button("Download file", f.read(), file_name=pick["filename"],
                                       mime=pick.get("mime_type"), key=f"docs_dl_{pick['id']}")
            _doc_form(user, project, pick, "edit")

    # Tax hint for invoices
    building = get_building_details(project, load_questionnaire_answers(email, num, name, sync_from_s3=False))
    if any(d.get("doc_type") == "Invoice" for d in docs) and building.get("ownership_role") in (None, "", "Owner-occupier"):
        st.caption("Keep invoices that show labour costs separately and pay by bank transfer, "
                   "so you can claim 20 % of the labour under § 35a (up to €1,200 per year).")
