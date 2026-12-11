# Renovation plan: three offers side by side
"""
Three offers (Budget, Balanced, Premium) for the work the user chose on My building. Each shows
a before/after picture of their own room, the materials, and the estimated prices.
All questions are asked on My building; this page only shows results.
"""

from datetime import date
from typing import Any, Dict, List, Optional

import streamlit as st

from services.building_service import FIELDS, format_value, get_building_details, missing_fields
from services.documents_service import MEASURE_LABELS, load_documents
from services.offer_images_service import (
    OfferImage,
    describe_offer,
    get_must_keep_elements,
    list_room_photos,
    normalise_photo,
    request_offer_image,
)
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


def _brief(project: Dict, building: Dict, offer_set: OfferSet, offer: Offer, dream: Dict, expert: bool) -> str:
    """Plain-text contractor brief, or a fuller hand-off for an energy/tax expert."""
    title = "Expert hand-off" if expert else "Contractor brief"
    lines = [f"{title}: {project.get('project_name', '')}", f"Based on offer {offer.number} ({offer.name})",
             f"Prepared {date.today():%d.%m.%Y} with RenovAIte", "", "Building"]
    for key, label in FIELDS:
        v = format_value(key, building.get(key))
        if v:
            lines.append(f"  {label}: {v}")
    lines += ["", "Room", f"  Floor area: {offer_set.floor_area:.1f} m²", f"  Wall area: about {offer_set.wall_area:.0f} m²"]
    if offer_set.assumptions:
        lines.append(f"  Assumed: {'; '.join(offer_set.assumptions)}")
    wishes = [(k, dream.get(q)) for k, q in (("Style", "dream_design_style"), ("Colours", "dream_color_palette"),
                                            ("Lighting", "dream_lighting_concept"), ("Keep as is", "dream_must_keep"),
                                            ("Other wishes", "dream_additional_notes"),
                                            ("Timeline", "dream_timeline")) if dream.get(q)]
    if wishes:
        lines += ["", "Wishes"] + [f"  {k}: {_short(v)}" for k, v in wishes]
    lines += ["", "Work"]
    for m in offer.measures:
        line = f"  - {m.name}: {m.material}, {m.quantity}"
        if m.legal:
            line += f"; {m.legal}"
        if expert:
            line += f"; {ui.eur_range(m.cost_min, m.cost_max)} (labour {ui.eur_range(m.labour_min, m.labour_max)})"
            if m.grant_max:
                line += f"; possible BEG grant {ui.eur_range(m.grant_min, m.grant_max)}"
        lines.append(line)
    if expert:
        lines += ["", f"Estimated total: {ui.eur_range(offer.cost_min, offer.cost_max)}",
                  f"Possible BEG grants: {ui.eur_range(offer.grant_min, offer.grant_max)}", "", "Tax notes"]
        lines += [f"  - {n}" for n in offer_set.tax_notes()]
    lines += ["", "All figures are non-binding estimates, not legal or tax advice."]
    return "\n".join(lines)


def _ask_first(project_id: str, title: str, text: str) -> None:
    with st.container(border=True):
        ui.section(title, text)
        if st.button("Go to My building", type="primary", key=f"plan_to_building_{project_id}"):
            st.session_state[f"bld_form_open_{project_id}"] = True
            ui.go_to("building")


def _pick_photo(user: Dict, project: Dict, answers: Dict) -> Optional[bytes]:
    """The room photo used in all three offers (the user chooses if there are several)."""
    photos = list_room_photos(
        user.get("email", ""), project.get("project_number", 1), project.get("project_name", ""), answers,
        user_id=project.get("user_id", ""), user_name=user.get("full_name", ""), project_id=project.get("id", ""),
    )
    if not photos:
        return None
    choice = photos[0]
    if len(photos) > 1:
        left, _ = st.columns([0.4, 0.6])
        idx = left.selectbox("Room photo", range(len(photos)), format_func=lambda i: photos[i]["name"],
                             key=f"plan_photo_{project.get('id', '')}")
        choice = photos[idx]
    try:
        return normalise_photo(choice["bytes"])
    except Exception as err:
        print(f"[PLAN] Could not read photo {choice['name']}: {err}")
        st.warning(f"The photo {choice['name']} can't be opened. Please upload another one on My building.")
        return None


@st.dialog("Before and after", width="large")
def _show_large(title: str, photo: bytes, after: bytes) -> None:
    st.markdown(f"**{title}**")
    compare_slider(photo, after, height=600, crop=False)


def _picture(project_id: str, offer: Offer, photo: Optional[bytes], image: Optional[OfferImage]) -> None:
    """Before/after slider, or the state it is in. Never blocks: a running job is polled."""
    if photo is None or image is None:
        ui.banner("Add a room photo on My building to see this offer in your room.", tone="info", icon="ℹ")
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


def _offer_card(project: Dict, building: Dict, offer_set: OfferSet, offer: Offer, dream: Dict,
                photo: Optional[bytes], image: Optional[OfferImage]) -> None:
    project_id = project.get("id", "")
    with st.container(border=True, height="stretch"):
        st.markdown(
            f'<div class="rv-offer-no">Offer {offer.number}</div><p class="rv-section">{ui.esc(offer.name)}</p>'
            f'<p class="rv-section-sub">{ui.esc(offer.tagline)}</p>',
            unsafe_allow_html=True,
        )
        _picture(project_id, offer, photo, image)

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

        with st.popover("Download for contractors", icon=":material/download:", use_container_width=True):
            safe = project.get("project_name", "project").replace(" ", "_")
            for label, kind, expert in (("Contractor brief", "contractor_brief", False),
                                        ("Expert hand-off", "expert_handoff", True)):
                st.download_button(label, _brief(project, building, offer_set, offer, dream, expert),
                                   file_name=f"{safe}_offer_{offer.number}_{kind}.txt", mime="text/plain",
                                   use_container_width=True, key=f"offer_{kind}_{project_id}_{offer.key}")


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

    ui.page_header("Renovation plan", "Three offers for your renovation, with different materials and prices.")

    if not dream:
        _ask_first(project_id, "Tell us what you want to change",
                   "Answer the questions on My building and you'll see three offers here.")
        return
    missing = missing_fields(building)
    if missing:
        _ask_first(project_id, "Complete your building data",
                   f"We need this on My building before we show your offers: {', '.join(missing)}.")
        return
    offer_set = build_offers(now, dream, building, project_name, project.get("description", ""))
    if not offer_set.offers and offer_set.not_priced:
        _ask_first(project_id, f"We can't estimate this yet: {', '.join(offer_set.not_priced)}",
                   "We have prices for floors, walls, windows, lighting, heating and storage. For other work, ask a "
                   "contractor for a quote and upload it on Documents and offers.")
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

    photo = _pick_photo(user, project, answers)
    images: Dict[str, OfferImage] = {}
    if photo:
        wishes = answers_by_question(questionnaires["dream_twin"], dream)
        keep = get_must_keep_elements(project, answers)
        retry = st.session_state.pop(f"offer_retry_now_{project_id}", None)
        for offer in offer_set.offers:
            images[offer.key] = request_offer_image(
                user.get("email", ""), project.get("project_number", 1), project_name, offer.key,
                photo, describe_offer(offer, dream, wishes), keep, retry=retry == offer.key,
            )

    for col, offer in zip(st.columns(3), offer_set.offers):
        with col:
            _offer_card(project, building, offer_set, offer, dream, photo, images.get(offer.key))

    st.caption("Prices are rough, non-binding estimates for Germany. Removing old floors, repairs to the subfloor or walls, "
               "and wall tiles are not included. After pictures are AI-generated; colours and proportions can differ "
               "from the real products.")
