# Renovation plan: three offers side by side
"""
Three offers (Budget, Balanced, Premium) for the work the user chose on My building. Each shows
a before/after picture of their own room, the materials, and the estimated prices.
All questions are asked on My building; this page only shows results.
"""

import html
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple

import streamlit as st

from services.building_service import FIELDS, format_value, get_building_details, missing_fields
from services.email_service import is_configured as email_ready, send_email
from services.documents_service import MEASURE_LABELS, choose_plan_offer, load_documents
from services.offer_images_service import (
    OfferImage,
    describe_offer,
    get_must_keep_elements,
    normalise_photo,
    request_offer_image,
    room_photos,
)
from services.brief_pdf import make_brief_pdf
from services.plan_service import Offer, OfferSet, build_offers
from services.questionnaire_service import answers_by_question
from views import ui
from views.compare_slider import compare_slider
from views.questionnaire_view import load_forms

POLL_SECONDS = 2


def _short(value: Any) -> str:
    if isinstance(value, list):
        return ", ".join(_short(v) for v in value)
    return str(value).split(" (")[0].split(" — ")[0]


BRIEFS = (
    # (button label, what it's for, file name part, with prices)
    ("For contractors (no prices)", "Send this to companies to get quotes.", "brief_for_contractors", False),
    ("For energy advisor (with prices and funding)",
     "For the energy-efficiency expert who applies for BEG funding, or your tax advisor.",
     "brief_for_energy_advisor", True),
)


def _brief_pdf(user: Dict, project: Dict, building: Dict, offer_set: OfferSet, offer: Offer, dream: Dict,
               with_prices: bool) -> bytes:
    """The chosen offer as a PDF: for contractors without prices, for an energy advisor with prices and funding."""
    name = project.get("project_name", "")
    contact = user.get("full_name") or ""
    email = user.get("email") or ""
    location = " ".join(str(v) for v in (building.get("postal_code"), building.get("city")) if v)
    if building.get("federal_state"):
        location = f"{location}, {building['federal_state']}" if location else building["federal_state"]
    if with_prices:
        title, intro = f"Energy advisor hand-off: {name}", ""
    else:
        title = f"Request for a quote: {name}"
        intro = (f"Please send your quote for the work below to {contact or 'the homeowner'}"
                 + (f" at {email}" if email else "") + ". Please list labour costs separately.")
    sections = [
        ("Contact", [("Name", contact), ("Email", email), ("Location", location)]),
        ("Building", [(label, format_value(key, building.get(key))) for key, label in FIELDS
                      if key not in ("postal_code", "city", "federal_state")]),
        ("Room", [("Floor area", f"{offer_set.floor_area:.1f} m²" if offer_set.floor_area else ""),
                  ("Wall area", f"about {offer_set.wall_area:.0f} m²" if offer_set.wall_area else ""),
                  ("Assumed", "; ".join(offer_set.assumptions))]),
        ("Wishes", [(k, _short(dream.get(q))) for k, q in (
            ("Style", "dream_design_style"), ("Colours", "dream_color_palette"),
            ("Lighting", "dream_lighting_concept"), ("Keep as is", "dream_must_keep"),
            ("Other wishes", "dream_additional_notes"), ("Timeline", "dream_timeline")) if dream.get(q)]),
    ]
    work = [{"name": m.name, "material": m.material, "quantity": m.quantity, "legal": m.legal,
             "price": ui.eur_range(m.cost_min, m.cost_max), "labour": ui.eur_range(m.labour_min, m.labour_max),
             "grant": f"Possible BEG grant {ui.eur_range(m.grant_min, m.grant_max)}" if m.grant_max else ""}
            for m in offer.measures]
    totals = []
    if with_prices:
        totals = [("Estimated total", ui.eur_range(offer.cost_min, offer.cost_max))]
        if offer.grant_max:
            totals.append(("Possible BEG grants", ui.eur_range(offer.grant_min, offer.grant_max)))
    return make_brief_pdf(
        title=title,
        subtitle=f"Based on offer {offer.number} · {offer.name} · prepared {date.today():%d.%m.%Y} with RenovAIte",
        intro=intro, sections=sections, work=work, show_prices=with_prices, totals=totals,
        notes=offer_set.tax_notes() if with_prices else (),
        footer=("All figures are non-binding estimates, not legal or tax advice." if with_prices else
                "Quantities are estimates from the homeowner's details. Please check them on site."),
    )


def _brief_file(project: Dict, kind: str) -> str:
    return f"{project.get('project_name', 'project').replace(' ', '_')}_{kind}.pdf"


def _ask_first(project_id: str, title: str, text: str) -> None:
    with st.container(border=True):
        ui.section(title, text)
        if st.button("Go to My building", type="primary", key=f"plan_to_building_{project_id}"):
            st.session_state[f"bld_form_open_{project_id}"] = True
            ui.go_to("building")


def _pick_photo(project: Dict, photos: List[Dict[str, Any]], chosen: Dict) -> Tuple[str, Optional[bytes]]:
    """(name, picture) of the room photo used in all three offers (the user chooses if there are several)."""
    choice = photos[0]
    if len(photos) > 1:
        left, _ = st.columns([0.4, 0.6])
        names = [p["name"] for p in photos]
        idx = left.selectbox("Room photo", range(len(photos)),
                             index=names.index(chosen["photo"]) if chosen.get("photo") in names else 0, format_func=lambda i: photos[i]["name"],
                             key=f"plan_photo_{project.get('id', '')}")
        choice = photos[idx]
    try:
        return choice["name"], normalise_photo(choice["bytes"])
    except Exception as err:
        print(f"[PLAN] Could not read photo {choice['name']}: {err}")
        st.warning(f"The photo {choice['name']} can't be opened. Please upload another one on My building.")
        return choice["name"], None


@st.dialog("Before and after", width="large")
def _show_large(title: str, photo: bytes, after: bytes) -> None:
    st.markdown(f"**{title}**")
    compare_slider(photo, after, height=600, crop=False)


def _picture(project_id: str, offer: Offer, photo: Optional[bytes], image: Optional[OfferImage]) -> None:
    """Before/after slider, or the state it is in. Never blocks: a running job is polled."""
    if photo is None or image is None:
        ui.banner("Upload another room photo on My building to see this offer in your room.", tone="info", icon="ℹ")
        return
    if image.ready:
        after = image.read()
        compare_slider(photo, after, height=290)
        if st.button("View larger", key=f"offer_large_{project_id}_{offer.key}", type="tertiary",
                     icon=":material/open_in_full:"):
            _show_large(f"Offer {offer.number} · {offer.name}", photo, after)
        return

    st.image(photo, width="stretch")
    running = bool(image.job) and not image.job.done()

    @st.fragment(run_every=POLL_SECONDS if running else None)
    def _progress() -> None:
        if image.ready or (running and image.job.done()):
            st.rerun()  # finished: redraw the page once, without polling
        if running:
            st.markdown(ui.thinking_html("Creating the after picture. This can take a minute."), unsafe_allow_html=True)
            return
        st.caption(f"The after picture couldn't be created. {image.wait()}")
        if st.button("Try again", key=f"offer_retry_{project_id}_{offer.key}"):
            st.session_state[f"offer_retry_now_{project_id}"] = offer.key
            st.rerun()

    _progress()


def _offer_images(user: Dict, project: Dict, questionnaires: Dict, answers: Dict, offers: List[Offer],
                  photo: Optional[bytes]) -> Dict[str, OfferImage]:
    if not photo:
        return {}
    dream = answers.get("dream_twin") or {}
    wishes = answers_by_question(questionnaires["dream_twin"], dream)
    keep = get_must_keep_elements(project, answers)
    retry = st.session_state.pop(f"offer_retry_now_{project.get('id', '')}", None)
    return {offer.key: request_offer_image(
        user.get("email", ""), project.get("project_number", 1), project.get("project_name", "Renovation project"),
        offer.key, photo, describe_offer(offer, dream, wishes), keep, retry=retry == offer.key,
    ) for offer in offers}


def _details(offer_set: OfferSet, offer: Offer) -> None:
    """Estimated price, then one line per piece of work with its material."""
    badge = ""
    if offer_set.budget_limit:
        if offer.cost_max <= offer_set.budget_limit:
            badge = ui.badge("Within your budget", "ok")
        elif offer.cost_min > offer_set.budget_limit:
            badge = ui.badge("Over your budget", "warn")
        else:
            badge = ui.badge("Could go over your budget", "neutral")
    st.markdown(
        f'<div class="rv-offer-price">{ui.eur_range(offer.cost_min, offer.cost_max)}</div>'
        f'<div class="rv-offer-note">Estimated total, incl. material and work</div>{badge}',
        unsafe_allow_html=True,
    )
    items = "".join(
        f'<div class="i"><div><div class="w">{ui.esc(m.name)}</div><div class="m">{ui.esc(m.material)}</div>'
        f'<div class="q">{ui.esc(m.quantity)}</div></div>'
        f'<div class="p">{ui.eur_range(m.cost_min, m.cost_max)}</div></div>'
        for m in offer.measures
    )
    st.markdown(f'<div class="rv-offer-items">{items}</div>', unsafe_allow_html=True)
    if offer.grant_max:
        st.caption(f"Possible BEG grant for the windows: {ui.eur_range(offer.grant_min, offer.grant_max)}. "
                   "Apply before you sign a contract.")


def _downloads(user: Dict, project: Dict, building: Dict, offer_set: OfferSet, offer: Offer, dream: Dict) -> None:
    with st.popover("Download as PDF", icon=":material/download:", use_container_width=True):
        for label, purpose, kind, with_prices in BRIEFS:
            st.download_button(label, _brief_pdf(user, project, building, offer_set, offer, dream, with_prices),
                               file_name=_brief_file(project, kind), mime="application/pdf",
                               use_container_width=True, key=f"offer_{kind}_{project.get('id', '')}_{offer.key}")
            st.caption(purpose)


def _email_offer(user: Dict, project: Dict, building: Dict, offer_set: OfferSet, offer: Offer, dream: Dict,
                 image: Optional[OfferImage]) -> bool:
    """Sends the chosen offer to the user, with the contractor brief and the after picture attached."""
    name = project.get("project_name", "your project")
    price = ui.eur_range(offer.cost_min, offer.cost_max)
    lines = [(m.name, m.material, m.quantity, ui.eur_range(m.cost_min, m.cost_max)) for m in offer.measures]
    grant = (f"Possible BEG grant for the windows: {ui.eur_range(offer.grant_min, offer.grant_max)}. "
             "Apply before you sign a contract.") if offer.grant_max else ""
    note = ("This is our estimate, not a contractor's quote. Send the attached brief to two or three "
            "contractors to get real quotes.")
    hello = f"Hello {user.get('full_name') or ''},".replace(" ,", ",")

    text = "\n".join([hello, "", f"you chose Offer {offer.number} · {offer.name} for {name}.", "",
                      f"Estimated total: {price} (incl. material and work)", ""]
                     + [f"- {w}: {m}, {q} — {p}" for w, m, q, p in lines]
                     + ([""] + [grant] if grant else []) + ["", note, "", "RenovAIte"])
    e = html.escape
    rows = "".join(f"<tr><td style='padding:8px 0;border-top:1px solid #E2DFD8'><div style='color:#5F6B72;font-size:13px'>{e(w)}</div>"
                   f"<b>{e(m)}</b><div style='color:#5F6B72;font-size:13px'>{e(q)}</div></td>"
                   f"<td style='padding:8px 0;border-top:1px solid #E2DFD8;text-align:right;white-space:nowrap'>{e(p)}</td></tr>"
                   for w, m, q, p in lines)
    body = (f"<div style='font-family:Arial,sans-serif;color:#1B2A30;max-width:560px'>"
            f"<p>{e(hello)}</p><p>you chose <b>Offer {offer.number} · {e(offer.name)}</b> for {e(name)}.</p>"
            f"<p style='font-size:22px;font-weight:bold;margin:16px 0 0'>{e(price)}</p>"
            f"<p style='color:#5F6B72;font-size:13px;margin:0 0 12px'>Estimated total, incl. material and work</p>"
            f"<table style='width:100%;border-collapse:collapse'>{rows}</table>"
            + (f"<p style='font-size:13px'>{e(grant)}</p>" if grant else "")
            + f"<p>{e(note)}</p><p>RenovAIte</p></div>")

    safe = name.replace(" ", "_")
    files = [(_brief_file(project, "brief_for_contractors"),
              _brief_pdf(user, project, building, offer_set, offer, dream, False), "application/pdf")]
    if image is not None and image.ready:
        files.append((f"{safe}_offer_{offer.number}_after.jpg", image.read(), "image/jpeg"))
    sent, _ = send_email(user.get("email", ""), f"Your chosen offer for {name}: Offer {offer.number} · {offer.name}",
                         text, body, files)
    return sent


def _offer_card(user: Dict, project: Dict, building: Dict, offer_set: OfferSet, offer: Offer, dream: Dict,
                photo_name: str, photo: Optional[bytes], image: Optional[OfferImage], is_chosen: bool) -> None:
    project_id = project.get("id", "")
    with st.container(border=True, height="stretch"):
        mark = f' {ui.badge("Your choice", "ok")}' if is_chosen else ""
        st.markdown(
            f'<div class="rv-offer-no">Offer {offer.number}{mark}</div><p class="rv-section">{ui.esc(offer.name)}</p>'
            f'<p class="rv-section-sub">{ui.esc(offer.tagline)}</p>',
            unsafe_allow_html=True,
        )
        _picture(project_id, offer, photo, image)
        _details(offer_set, offer)
        if is_chosen:
            if st.button("See in Documents and offers", use_container_width=True, key=f"offer_open_{project_id}"):
                ui.go_to("documents")
        elif st.button("Choose this offer", type="primary", use_container_width=True,
                       key=f"offer_choose_{project_id}_{offer.key}"):
            choice = {"key": offer.key, "photo": photo_name, "cost_min": offer.cost_min, "cost_max": offer.cost_max}
            message = f"Offer {offer.number} chosen. You'll find it in Documents and offers."
            if email_ready():
                with ui.busy("Sending the offer to your email..."):
                    sent = _email_offer(user, project, building, offer_set, offer, dream, image)
                if sent:
                    choice["emailed_at"] = datetime.now().strftime("%d.%m.%Y")
                    message = f"Offer {offer.number} chosen. We sent it to {user.get('email', '')}."
                else:
                    message += " We couldn't send it to your email."
            choose_plan_offer(user.get("email", ""), project.get("project_number", 1), project.get("project_name", ""),
                              choice)
            st.toast(message)
            st.rerun()


def render_chosen_offer(user: Dict, project: Dict, chosen: Optional[Dict[str, Any]]) -> None:
    """The offer chosen on Renovation plan, shown on Documents and offers with today's prices."""
    project_id = project.get("id", "")
    if not chosen:
        ui.banner("You haven't chosen an offer yet. Choose one on Renovation plan and it will appear here.",
                  tone="info", icon="ℹ")
        return
    questionnaires, answers = load_forms(user, project)
    dream = answers.get("dream_twin") or {}
    building = get_building_details(project, answers)
    photos = room_photos(user, project, answers)
    offer_set = build_offers(answers.get("now_twin") or {}, dream, building,
                             project.get("project_name", ""), project.get("description", ""))
    offer = next((o for o in offer_set.offers if o.key == chosen.get("key")), None)
    if not dream or missing_fields(building) or not photos or not offer:
        ui.banner("We can't show your chosen offer right now, because something is missing on My building. "
                  "Open Renovation plan to see what we need.")
        return
    source = next((p for p in photos if p["name"] == chosen.get("photo")), photos[0])
    try:
        photo = normalise_photo(source["bytes"])
    except Exception:
        photo = None

    with st.container(border=True):
        head, change = st.columns([0.75, 0.25], vertical_alignment="center")
        with head:
            ui.section(f"Your chosen offer: Offer {offer.number} · {offer.name}",
                       "Our estimate, not a contractor's quote. Send the brief to contractors to get real quotes.")
        if change.button("Change offer", use_container_width=True, key=f"chosen_change_{project_id}"):
            ui.go_to("plan")
        left, right = st.columns(2, gap="large")
        with left:
            _picture(project_id, offer, photo,
                     _offer_images(user, project, questionnaires, answers, [offer], photo).get(offer.key))
        with right:
            _details(offer_set, offer)
            before = (chosen.get("cost_min"), chosen.get("cost_max"))
            if None not in before and ui.eur_range(*before) != ui.eur_range(offer.cost_min, offer.cost_max):
                st.caption(f"The price changed since you chose this offer. It was {ui.eur_range(*before)}.")
            if chosen.get("emailed_at"):
                st.caption(f"We emailed this offer to {user.get('email', '')} on {chosen['emailed_at']}.")
            _downloads(user, project, building, offer_set, offer, dream)


def _chosen_quotes(user: Dict, project: Dict) -> List[str]:
    """Real contractor quotes the user picked on Documents and offers."""
    docs = load_documents(user.get("email", ""), project.get("project_number", 1), project.get("project_name", ""))
    by_id = {d["id"]: d for d in docs.get("documents", [])}
    lines = []
    for measure, doc_id in (docs.get("selected_offers") or {}).items():
        d = by_id.get(doc_id)
        if d and d.get("amount_eur"):
            lines.append(f"{MEASURE_LABELS.get(measure, measure)}: {ui.eur(float(d['amount_eur']))} "
                         f"from {d.get('supplier') or d.get('filename')}")
    return lines


def render_plan_view(user: Dict, project: Dict) -> None:
    project_id = project.get("id", "")
    project_name = project.get("project_name", "Renovation project")
    questionnaires, answers = load_forms(user, project)
    now = answers.get("now_twin") or {}
    dream = answers.get("dream_twin") or {}
    building = get_building_details(project, answers)

    ui.page_header("Renovation plan", "Offers for your renovation, with different materials and prices.")

    if not dream:
        _ask_first(project_id, "Tell us what you want to change",
                   "Answer the questions on My building and you'll see your offers here.")
        return
    missing = missing_fields(building)
    if missing:
        _ask_first(project_id, "Complete your building data",
                   f"We need this on My building before we show your offers: {', '.join(missing)}.")
        return
    photos = room_photos(user, project, answers)
    if not photos:
        _ask_first(project_id, "Add a photo of the room",
                   "We need at least one room photo to show your offers. Upload it on My building.")
        return
    offer_set = build_offers(now, dream, building, project_name, project.get("description", ""))
    if not offer_set.offers and offer_set.not_priced:
        _ask_first(project_id, f"We can't estimate this yet: {', '.join(offer_set.not_priced)}",
                   "We have prices for floors, walls, windows, lighting, heating and storage. For other work, ask a "
                   "contractor for a quote.")
        return
    if not offer_set.offers:
        _ask_first(project_id, "What do you want to renovate?",
                   "Choose at least one thing to renovate on My building, such as the floor or the windows.")
        return

    if offer_set.work_from_description:
        ui.banner(f"We read what to renovate from your project description: {', '.join(offer_set.work)}.",
                  tone="info", icon="ℹ")
    if offer_set.assumptions:
        ui.banner(f"Prices assume {'; '.join(offer_set.assumptions)}. "
                  "Add what you know on My building for closer prices.", tone="info", icon="ℹ")
    if offer_set.not_priced:
        ui.banner(f"Not included in the prices, because we have no figures for it: {'; '.join(offer_set.not_priced)}. "
                  "Ask a contractor for a quote.")
    quotes = _chosen_quotes(user, project)
    if quotes:
        ui.banner(f"You already chose real quotes: {'; '.join(quotes)}. Use those prices instead of the estimates below.",
                  tone="info", icon="ℹ")

    st.write("")

    chosen = load_documents(user.get("email", ""), project.get("project_number", 1), project_name).get("plan_offer") or {}
    photo_name, photo = _pick_photo(project, photos, chosen)
    images = _offer_images(user, project, questionnaires, answers, offer_set.offers, photo)

    for col, offer in zip(st.columns(3), offer_set.offers):
        with col:
            _offer_card(user, project, building, offer_set, offer, dream, photo_name, photo, images.get(offer.key),
                        is_chosen=offer.key == chosen.get("key"))

    st.caption("Prices are rough, non-binding estimates for Germany. Removing old floors, repairs to the subfloor or walls, "
               "and wall tiles are not included. After pictures are AI-generated; colours and proportions can differ "
               "from the real products.")
