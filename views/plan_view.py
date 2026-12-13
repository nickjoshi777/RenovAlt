# Renovation plan: three offers side by side
"""
Three offers (Budget, Balanced, Premium) for the work the user chose on My building. Each shows
a before/after picture of their own room, the materials, and the estimated prices.
All questions are asked on My building; this page only shows results.

Language: every text goes through t() when the page is drawn. The PDF briefs and the offer email
are made with t() too, so they are in the language chosen at the moment they are made.
The text for the image model (describe_offer) stays English.
"""

import html
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple

import streamlit as st

from services.building_service import FIELDS, format_value, get_building_details, missing_fields
from services.email_service import is_configured as email_ready, send_email
from services.documents_service import choose_plan_offer, load_documents, measure_label
from services.i18n import is_german, t, num
from services.offer_images_service import (
    QUOTA_MESSAGE,
    OfferImage,
    describe_offer,
    get_must_keep_elements,
    normalise_photo,
    request_offer_image,
    room_photos,
)
from services.brief_pdf import make_brief_pdf
from services.plan_service import Offer, OfferSet, build_offers, shown
from services.questionnaire_service import answers_by_question
from views import ui
from views.compare_slider import compare_slider
from views.questionnaire_view import load_forms

POLL_SECONDS = 2


def _short(value: Any) -> str:
    """An answer, shortened, in the chosen language (answers are stored in English; typed text stays as is)."""
    if isinstance(value, list):
        return ", ".join(_short(v) for v in value)
    return shown(str(value)).split(" (")[0].split(" — ")[0]


def _building_value(key: str, value: Any) -> str:
    text = format_value(key, value)
    # Choices are stored in English (see building_service); numbers stay as they are.
    return shown(text) if key in ("building_type", "ownership_role", "listed") else text


def _briefs() -> List[Tuple[str, str, str, bool]]:
    # (button label, what it's for, file name part, with prices)
    return [
        (t("For contractors (no prices)"), t("Send this to companies to get quotes."), "brief_for_contractors", False),
        (t("For energy advisor (with prices and funding)"),
         t("For the energy-efficiency expert who applies for BEG funding, or your tax advisor."),
         "brief_for_energy_advisor", True),
    ]


def _offer_title(offer: Offer) -> str:
    return t("Offer {number} · {name}", number=offer.number, name=offer.shown_name)


def _grant_text(offer: Offer) -> str:
    if not offer.grant_max:
        return ""
    return t("Possible BEG grant for the windows: {amount}. Apply before you sign a contract.",
             amount=ui.eur_range(offer.grant_min, offer.grant_max))


def _slider(photo: bytes, after: bytes, height: int, crop: bool = True) -> None:
    compare_slider(photo, after, height=height, crop=crop,
                   before_label=t("Before"), after_label=t("After · AI preview"),
                   before_alt=t("Your room before the renovation"),
                   after_alt=t("AI-generated preview after the renovation"),
                   slider_label=t("Compare before and after"))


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
        title, intro = t("Energy advisor hand-off: {project}", project=name), ""
    else:
        title = t("Request for a quote: {project}", project=name)
        who = contact or t("the homeowner")
        intro = (t("Please send your quote for the work below to {name} at {email}.", name=who, email=email) if email
                 else t("Please send your quote for the work below to {name}.", name=who))
        intro += " " + t("Please list labour costs separately.")
    sections = [
        (t("Contact"), [(t("Name"), contact), (t("Email"), email), (t("Location"), location)]),
        (t("Building"), [(shown(label), _building_value(key, building.get(key))) for key, label in FIELDS
                         if key not in ("postal_code", "city", "federal_state")]),
        (t("Room"), [(t("Floor area"), f"{num(offer_set.floor_area, '.1f')} m²" if offer_set.floor_area else ""),
                     (t("Wall area"), t("about {area} m²", area=num(offer_set.wall_area, ".0f")) if offer_set.wall_area else ""),
                     (t("Assumed"), "; ".join(offer_set.assumptions))]),
        (t("Wishes"), [(k, _short(dream.get(q))) for k, q in (
            (t("Style"), "dream_design_style"), (t("Colours"), "dream_color_palette"),
            (t("Lighting"), "dream_lighting_concept"), (t("Keep as is"), "dream_must_keep"),
            (t("Other wishes"), "dream_additional_notes"), (t("Timeline"), "dream_timeline")) if dream.get(q)]),
    ]
    work = [{"name": m.shown_name, "material": m.shown_material, "quantity": m.quantity, "legal": m.legal,
             "price": ui.eur_range(m.cost_min, m.cost_max), "labour": ui.eur_range(m.labour_min, m.labour_max),
             "grant": (t("Possible BEG grant {amount}", amount=ui.eur_range(m.grant_min, m.grant_max))
                       if m.grant_max else "")}
            for m in offer.measures]
    totals = []
    if with_prices:
        totals = [(t("Estimated total"), ui.eur_range(offer.cost_min, offer.cost_max))]
        if offer.grant_max:
            totals.append((t("Possible BEG grants"), ui.eur_range(offer.grant_min, offer.grant_max)))
    return make_brief_pdf(
        title=title,
        subtitle=t("Based on offer {number} · {name} · prepared {date} with RenovAIte",
                   number=offer.number, name=offer.shown_name, date=f"{date.today():%d.%m.%Y}"),
        intro=intro, sections=sections, work=work, show_prices=with_prices, totals=totals,
        notes=offer_set.tax_notes() if with_prices else (),
        footer=(t("All figures are non-binding estimates, not legal or tax advice.") if with_prices else
                t("Quantities are estimates from the homeowner's details. Please check them on site.")),
    )


def _brief_file(project: Dict, kind: str) -> str:
    return f"{project.get('project_name', 'project').replace(' ', '_')}_{kind}.pdf"


def _ask_first(project_id: str, title: str, text: str) -> None:
    with st.container(border=True):
        ui.section(title, text)
        if st.button(t("Go to My building"), type="primary", key=f"plan_to_building_{project_id}"):
            st.session_state[f"bld_form_open_{project_id}"] = True
            ui.go_to("building")


def _pick_photo(project: Dict, photos: List[Dict[str, Any]], chosen: Dict) -> Tuple[str, Optional[bytes]]:
    """(name, picture) of the room photo used in all three offers (the user chooses if there are several)."""
    choice = photos[0]
    if len(photos) > 1:
        left, _ = st.columns([0.4, 0.6])
        names = [p["name"] for p in photos]
        idx = left.selectbox(t("Room photo"), range(len(photos)),
                             index=names.index(chosen["photo"]) if chosen.get("photo") in names else 0, format_func=lambda i: photos[i]["name"],
                             key=f"plan_photo_{project.get('id', '')}")
        choice = photos[idx]
    try:
        return choice["name"], normalise_photo(choice["bytes"])
    except Exception as err:
        print(f"[PLAN] Could not read photo {choice['name']}: {err}")
        st.warning(t("The photo {name} can't be opened. Please upload another one on My building.", name=choice["name"]))
        return choice["name"], None


def _show_large(title: str, photo: bytes, after: bytes) -> None:
    # The dialog is made here rather than at import, so its title is in the chosen language.
    @st.dialog(t("Before and after"), width="large")
    def _large() -> None:
        st.markdown(f"**{title}**")
        _slider(photo, after, height=600, crop=False)

    _large()


def _picture_problem(reason: str) -> str:
    """Why the after picture failed, in the user's language. Technical details only in English."""
    known = {
        "No Gemini API key is configured, so the pictures can't be created.":
            t("No Gemini API key is configured, so the pictures can't be created."),
        "Something went wrong while creating the picture.": t("Something went wrong while creating the picture."),
        QUOTA_MESSAGE: t("The picture service has no quota left. Please try again later."),
    }
    if reason in known:
        return known[reason]
    return t("Please try again later.") if is_german() else reason


def _picture(project_id: str, offer: Offer, photo: Optional[bytes], image: Optional[OfferImage]) -> None:
    """Before/after slider, or the state it is in. Never blocks: a running job is polled."""
    if photo is None or image is None:
        ui.banner(t("Upload another room photo on My building to see this offer in your room."), tone="info", icon="ℹ")
        return
    if image.ready:
        after = image.read()
        _slider(photo, after, height=290)
        if st.button(t("View larger"), key=f"offer_large_{project_id}_{offer.key}", type="tertiary",
                     icon=":material/open_in_full:"):
            _show_large(_offer_title(offer), photo, after)
        return

    st.image(photo, width="stretch")
    running = bool(image.job) and not image.job.done()

    @st.fragment(run_every=POLL_SECONDS if running else None)
    def _progress() -> None:
        if image.ready or (running and image.job.done()):
            st.rerun()  # finished: redraw the page once, without polling
        if running:
            st.markdown(ui.thinking_html(t("Creating the after picture. This can take a minute.")), unsafe_allow_html=True)
            return
        st.caption(t("The after picture couldn't be created. {reason}", reason=_picture_problem(image.wait())))
        if st.button(t("Try again"), key=f"offer_retry_{project_id}_{offer.key}"):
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
            badge = ui.badge(t("Within your budget"), "ok")
        elif offer.cost_min > offer_set.budget_limit:
            badge = ui.badge(t("Over your budget"), "warn")
        else:
            badge = ui.badge(t("Could go over your budget"), "neutral")
    note = t("Estimated total, incl. material and work")
    st.markdown(
        f'<div class="rv-offer-price">{ui.eur_range(offer.cost_min, offer.cost_max)}</div>'
        f'<div class="rv-offer-note">{ui.esc(note)}</div>{badge}',
        unsafe_allow_html=True,
    )
    items = "".join(
        f'<div class="i"><div class="top"><span class="w">{ui.esc(m.shown_name)}</span>'
        f'<span class="p">{ui.eur_range(m.cost_min, m.cost_max)}</span></div>'
        f'<div class="m">{ui.esc(m.shown_material)}</div><div class="q">{ui.esc(m.quantity)}</div></div>'
        for m in offer.measures
    )
    lang = "de" if is_german() else "en"  # lets the browser hyphenate long German words
    st.markdown(f'<div class="rv-offer-items" lang="{lang}">{items}</div>', unsafe_allow_html=True)
    if offer.grant_max:
        st.caption(_grant_text(offer))


def _downloads(user: Dict, project: Dict, building: Dict, offer_set: OfferSet, offer: Offer, dream: Dict) -> None:
    with st.popover(t("Download as PDF"), icon=":material/download:", use_container_width=True):
        for label, purpose, kind, with_prices in _briefs():
            st.download_button(label, _brief_pdf(user, project, building, offer_set, offer, dream, with_prices),
                               file_name=_brief_file(project, kind), mime="application/pdf",
                               use_container_width=True, key=f"offer_{kind}_{project.get('id', '')}_{offer.key}")
            st.caption(purpose)


def _email_offer(user: Dict, project: Dict, building: Dict, offer_set: OfferSet, offer: Offer, dream: Dict,
                 image: Optional[OfferImage]) -> bool:
    """Sends the chosen offer to the user, with the contractor brief and the after picture attached.
    Written in the language chosen at the moment of sending."""
    name = project.get("project_name") or t("your project")
    price = ui.eur_range(offer.cost_min, offer.cost_max)
    lines = [(m.shown_name, m.shown_material, m.quantity, ui.eur_range(m.cost_min, m.cost_max)) for m in offer.measures]
    grant = _grant_text(offer)
    note = t("This is our estimate, not a contractor's quote. Send the attached brief to two or three "
             "contractors to get real quotes.")
    full_name = user.get("full_name") or ""
    hello = t("Hello {name},", name=full_name) if full_name else t("Hello,")
    title = _offer_title(offer)
    total_note = t("Estimated total, incl. material and work")
    # One text for plain and HTML mail; {offer} is filled in bold in the HTML version.
    chose = t("you chose {offer} for {project}.", offer="{offer}", project="{project}")

    text = "\n".join([hello, "", chose.format(offer=title, project=name), "",
                      t("Estimated total: {price} (incl. material and work)", price=price), ""]
                     + [f"- {w}: {m}, {q} — {p}" for w, m, q, p in lines]
                     + ([""] + [grant] if grant else []) + ["", note, "", "RenovAIte"])
    e = html.escape
    rows = "".join(f"<tr><td style='padding:8px 0;border-top:1px solid #E2DFD8'><div style='color:#5F6B72;font-size:13px'>{e(w)}</div>"
                   f"<b>{e(m)}</b><div style='color:#5F6B72;font-size:13px'>{e(q)}</div></td>"
                   f"<td style='padding:8px 0;border-top:1px solid #E2DFD8;text-align:right;white-space:nowrap'>{e(p)}</td></tr>"
                   for w, m, q, p in lines)
    chose_html = e(chose).format(offer=f"<b>{e(title)}</b>", project=e(name))
    body = (f"<div style='font-family:Arial,sans-serif;color:#1B2A30;max-width:560px'>"
            f"<p>{e(hello)}</p><p>{chose_html}</p>"
            f"<p style='font-size:22px;font-weight:bold;margin:16px 0 0'>{e(price)}</p>"
            f"<p style='color:#5F6B72;font-size:13px;margin:0 0 12px'>{e(total_note)}</p>"
            f"<table style='width:100%;border-collapse:collapse'>{rows}</table>"
            + (f"<p style='font-size:13px'>{e(grant)}</p>" if grant else "")
            + f"<p>{e(note)}</p><p>RenovAIte</p></div>")

    safe = name.replace(" ", "_")
    files = [(_brief_file(project, "brief_for_contractors"),
              _brief_pdf(user, project, building, offer_set, offer, dream, False), "application/pdf")]
    if image is not None and image.ready:
        files.append((f"{safe}_offer_{offer.number}_after.jpg", image.read(), "image/jpeg"))
    subject = t("Your chosen offer for {project}: {offer}", project=name, offer=title)
    sent, _ = send_email(user.get("email", ""), subject, text, body, files)
    return sent


def _offer_card(user: Dict, project: Dict, building: Dict, offer_set: OfferSet, offer: Offer, dream: Dict,
                photo_name: str, photo: Optional[bytes], image: Optional[OfferImage], is_chosen: bool) -> None:
    project_id = project.get("id", "")
    with st.container(border=True, height="stretch"):
        mark = f' {ui.badge(t("Your choice"), "ok")}' if is_chosen else ""
        number = t("Offer {number}", number=offer.number)
        st.markdown(
            f'<div class="rv-offer-no">{ui.esc(number)}{mark}</div><p class="rv-section">{ui.esc(offer.shown_name)}</p>'
            f'<p class="rv-section-sub">{ui.esc(offer.shown_tagline)}</p>',
            unsafe_allow_html=True,
        )
        _picture(project_id, offer, photo, image)
        _details(offer_set, offer)
        if is_chosen:
            if st.button(t("See in Documents and offers"), use_container_width=True, key=f"offer_open_{project_id}"):
                ui.go_to("documents")
        elif st.button(t("Choose this offer"), type="primary", use_container_width=True,
                       key=f"offer_choose_{project_id}_{offer.key}"):
            choice = {"key": offer.key, "photo": photo_name, "cost_min": offer.cost_min, "cost_max": offer.cost_max}
            message = t("Offer {number} chosen. You'll find it in Documents and offers.", number=offer.number)
            if email_ready():
                with ui.busy(t("Sending the offer to your email...")):
                    sent = _email_offer(user, project, building, offer_set, offer, dream, image)
                if sent:
                    choice["emailed_at"] = datetime.now().strftime("%d.%m.%Y")
                    message = t("Offer {number} chosen. We sent it to {email}.", number=offer.number,
                                email=user.get("email", ""))
                else:
                    message += " " + t("We couldn't send it to your email.")
            choose_plan_offer(user.get("email", ""), project.get("project_number", 1), project.get("project_name", ""),
                              choice)
            st.toast(message)
            st.rerun()


def render_chosen_offer(user: Dict, project: Dict, chosen: Optional[Dict[str, Any]]) -> None:
    """The offer chosen on Renovation plan, shown on Documents and offers with today's prices."""
    project_id = project.get("id", "")
    if not chosen:
        ui.banner(t("You haven't chosen an offer yet. Choose one on Renovation plan and it will appear here."),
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
        ui.banner(t("We can't show your chosen offer right now, because something is missing on My building. "
                    "Open Renovation plan to see what we need."))
        return
    source = next((p for p in photos if p["name"] == chosen.get("photo")), photos[0])
    try:
        photo = normalise_photo(source["bytes"])
    except Exception:
        photo = None

    with st.container(border=True):
        head, change = st.columns([0.75, 0.25], vertical_alignment="center")
        with head:
            ui.section(t("Your chosen offer: {offer}", offer=_offer_title(offer)),
                       t("Our estimate, not a contractor's quote. Send the brief to contractors to get real quotes."))
        if change.button(t("Change offer"), use_container_width=True, key=f"chosen_change_{project_id}"):
            ui.go_to("plan")
        left, right = st.columns(2, gap="large")
        with left:
            _picture(project_id, offer, photo,
                     _offer_images(user, project, questionnaires, answers, [offer], photo).get(offer.key))
        with right:
            _details(offer_set, offer)
            before = (chosen.get("cost_min"), chosen.get("cost_max"))
            if None not in before and ui.eur_range(*before) != ui.eur_range(offer.cost_min, offer.cost_max):
                st.caption(t("The price changed since you chose this offer. It was {price}.", price=ui.eur_range(*before)))
            if chosen.get("emailed_at"):
                st.caption(t("We emailed this offer to {email} on {date}.", email=user.get("email", ""),
                             date=chosen["emailed_at"]))
            _downloads(user, project, building, offer_set, offer, dream)


def _chosen_quotes(user: Dict, project: Dict) -> List[str]:
    """Real contractor quotes the user picked on Documents and offers."""
    docs = load_documents(user.get("email", ""), project.get("project_number", 1), project.get("project_name", ""))
    by_id = {d["id"]: d for d in docs.get("documents", [])}
    lines = []
    for measure, doc_id in (docs.get("selected_offers") or {}).items():
        d = by_id.get(doc_id)
        if d and d.get("amount_eur"):
            lines.append(t("{measure}: {amount} from {company}", measure=measure_label(measure),
                           amount=ui.eur(float(d["amount_eur"])), company=d.get("supplier") or d.get("filename")))
    return lines


def render_plan_view(user: Dict, project: Dict) -> None:
    project_id = project.get("id", "")
    project_name = project.get("project_name", "Renovation project")
    questionnaires, answers = load_forms(user, project)
    now = answers.get("now_twin") or {}
    dream = answers.get("dream_twin") or {}
    building = get_building_details(project, answers)

    ui.page_header(t("Renovation plan"), t("Offers for your renovation, with different materials and prices."))

    if not dream:
        _ask_first(project_id, t("Tell us what you want to change"),
                   t("Answer the questions on My building and you'll see your offers here."))
        return
    missing = missing_fields(building)
    if missing:
        _ask_first(project_id, t("Complete your building data"),
                   t("We need this on My building before we show your offers: {fields}.",
                     fields=", ".join(shown(m) for m in missing)))
        return
    photos = room_photos(user, project, answers)
    if not photos:
        _ask_first(project_id, t("Add a photo of the room"),
                   t("We need at least one room photo to show your offers. Upload it on My building."))
        return
    offer_set = build_offers(now, dream, building, project_name, project.get("description", ""))
    if not offer_set.offers and offer_set.not_priced:
        _ask_first(project_id, t("We can't estimate this yet: {items}", items=", ".join(offer_set.not_priced)),
                   t("We have prices for floors, walls, windows, lighting, heating and storage. "
                     "For other work, ask a contractor for a quote."))
        return
    if not offer_set.offers:
        _ask_first(project_id, t("What do you want to renovate?"),
                   t("Choose at least one thing to renovate on My building, such as the floor or the windows."))
        return

    if offer_set.work_from_description:
        ui.banner(t("We read what to renovate from your project description: {work}.",
                    work=", ".join(shown(w) for w in offer_set.work)), tone="info", icon="ℹ")
    if offer_set.assumptions:
        ui.banner(t("Prices assume {assumptions}. Add what you know on My building for closer prices.",
                    assumptions="; ".join(offer_set.assumptions)), tone="info", icon="ℹ")
    if offer_set.not_priced:
        ui.banner(t("Not included in the prices, because we have no figures for it: {items}. "
                    "Ask a contractor for a quote.", items="; ".join(offer_set.not_priced)))
    quotes = _chosen_quotes(user, project)
    if quotes:
        ui.banner(t("You already chose real quotes: {quotes}. Use those prices instead of the estimates below.",
                    quotes="; ".join(quotes)), tone="info", icon="ℹ")

    st.write("")

    chosen = load_documents(user.get("email", ""), project.get("project_number", 1), project_name).get("plan_offer") or {}
    photo_name, photo = _pick_photo(project, photos, chosen)
    images = _offer_images(user, project, questionnaires, answers, offer_set.offers, photo)

    for col, offer in zip(st.columns(3), offer_set.offers):
        with col:
            _offer_card(user, project, building, offer_set, offer, dream, photo_name, photo, images.get(offer.key),
                        is_chosen=offer.key == chosen.get("key"))

    st.caption(t("Prices are rough, non-binding estimates for Germany. Removing old floors, repairs to the subfloor "
                 "or walls, and wall tiles are not included. After pictures are AI-generated; colours and proportions "
                 "can differ from the real products."))
