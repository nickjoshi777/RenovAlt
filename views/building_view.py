# My building: building data, the questions, room components
"""
Everything the user tells us: the building, the room today, and what they want to
change. The three offers on Renovation plan are based on these values.
"""

from typing import Any, Dict, List, Optional, Tuple

import streamlit as st

from services.building_service import (
    FIELDS,
    format_value,
    get_building_details,
    missing_fields,
    save_building_details,
)
from services.i18n import t, num
from views import ui
from views.questionnaire_view import (
    ai_translations,
    building_fields,
    count_answered,
    load_forms,
    render_project_form,
    tr,
)


def _answer(value: Any, tx: Optional[Dict[str, str]] = None) -> str:
    """A saved answer for display: choices in the chosen language, the user's own words as typed."""
    values = value if isinstance(value, list) else [value]
    return ", ".join(str(tr(v, tx)) if isinstance(v, str) else str(v) for v in values)


def _component_rows(now: Dict[str, Any], room: str, questions: List[Dict[str, Any]],
                    tx: Optional[Dict[str, str]] = None) -> List[Tuple]:
    """One row per answered question. Unanswered or removed questions get no row."""
    shown = {q.get("id") for q in questions}
    confirmed = ui.badge(t("Confirmed"), "ok")
    rows: List[Tuple] = []

    def add(name: str, state: Any, source: Optional[str] = None, status: ui.Html = confirmed) -> None:
        rows.append((ui.two_line(name), room, state, source or t("You stated"), status))

    area = now.get("now_floor_area") if "now_floor_area" in shown else None
    height = now.get("now_ceiling_height") if "now_ceiling_height" in shown else None
    if area or height:
        size = " · ".join(([t("{area} m² floor", area=num(float(area), "g"))] if area else [])
                          + ([t("{height} m ceiling", height=num(float(height), "g"))] if height else []))
        note = ""
        if not area and "now_floor_area" in shown:
            note = t("Floor area missing")
        elif not height and "now_ceiling_height" in shown:
            note = t("Ceiling height missing")
        add(t("Room size"), ui.two_line(size, note, bold=False),
            status=ui.badge(t("1 value missing"), "warn") if note else confirmed)

    if "now_floor_covering" in shown and now.get("now_floor_covering"):
        add(t("Floor covering"), _answer(now["now_floor_covering"]))

    windows = now.get("now_window_glazing") if "now_window_glazing" in shown else None
    if windows == "Not sure":
        add(t("Windows"), ui.two_line(t("Type unknown"), t("We assume older double glazing"), bold=False),
            t("Estimate"), ui.badge(t("Estimate · confirm"), "warn"))
    elif windows:
        add(t("Windows"), _answer(windows))

    if "now_window_count" in shown and now.get("now_window_count"):
        add(t("Windows to replace"), str(int(now["now_window_count"])))

    if "now_heating_system" in shown and now.get("now_heating_system"):
        add(t("Heating"), _answer(now["now_heating_system"]))
    if "now_existing_defects" in shown and now.get("now_existing_defects"):
        add(t("Known problems"), _answer(now["now_existing_defects"]))

    photos = now.get("now_photos_upload_manifest") or []
    if "now_photos_upload" in shown and photos:
        add(t("Photos"), t("1 photo") if len(photos) == 1 else t("{n} photos", n=len(photos)), t("Uploaded"))

    # Project-specific and user-added questions
    for q in questions:
        value = now.get(q.get("id"))
        if (q.get("is_ai_generated") or q.get("is_custom")) and value not in (None, "", []):
            name = q.get("question", "")
            add(name if q.get("is_custom") else tr(name, tx), _answer(value, tx))
    return rows


def _wish_rows(dream: Dict[str, Any], questions: List[Dict[str, Any]],
               tx: Optional[Dict[str, str]] = None) -> List[Tuple[str, str]]:
    """What the user wants to change, one row per answered question."""
    items = [(t("What to renovate"), dream.get("dream_scope"))]
    items += [(q.get("question", "") if q.get("is_custom") else tr(q.get("question", ""), tx),
               dream.get(f"{q['id']}_manifest" if q.get("type") == "file_upload" else q["id"]))
              for q in questions]
    return [(label, _answer(v, tx)) for label, v in items if v not in (None, "", [])]


def _edit_building_form(user: Dict, project: Dict, building: Dict[str, Any]) -> None:
    project_id = project.get("id", "")
    with st.form(f"building_form_{project_id}", border=False):
        values = building_fields(building, f"building_edit_{project_id}")
        if st.form_submit_button(t("Save building data"), type="primary"):
            missing = missing_fields(values)
            if missing:
                st.error(t("Please fill in: {fields}.", fields=", ".join(tr(m) for m in missing)))
                return
            save_building_details(user.get("email", ""), project.get("project_number", 1),
                                  project.get("project_name", ""), values)
            st.session_state[f"building_saved_{project_id}"] = True
            st.rerun()


def _building_card(user: Dict, project: Dict, building: Dict[str, Any]) -> None:
    """The saved building data with an Edit button, or the fields themselves while some are missing."""
    with st.container(border=True):
        if missing_fields(building):
            ui.section(t("Building data"), t("Please complete this to see your offers."))
            _edit_building_form(user, project, building)
            return
        h1, h2 = st.columns([0.8, 0.2], vertical_alignment="center")
        h1.markdown(f'<p class="rv-section">{ui.esc(t("Building data"))}</p>', unsafe_allow_html=True)
        with h2:
            with st.popover(t("Edit"), use_container_width=True):
                _edit_building_form(user, project, building)
        ui.kv_grid([(tr(label), tr(format_value(key, building.get(key)))) for key, label in FIELDS])


def render_building_view(user: Dict, project: Dict) -> None:
    project_id = project.get("id", "")
    room = project.get("project_name") or t("This room")
    questions, answers = load_forms(user, project)
    now = answers.get("now_twin") or {}
    dream = answers.get("dream_twin") or {}
    building = get_building_details(project, answers)

    ui.page_header(t("My building"),
                   t("Answer these questions once and we'll create offers for your renovation."))

    if st.session_state.pop(f"building_saved_{project_id}", False):
        st.toast(t("Building data saved"))

    # Building data comes first. Before the first submit, missing values are part of the one form below.
    if dream or not missing_fields(building):
        _building_card(user, project, building)

    # All questions in one form
    if not dream:
        render_project_form(user, project)
    else:
        total = questions["now_twin"] + questions["dream_twin"]
        answered = count_answered(questions["now_twin"], now) + count_answered(questions["dream_twin"], dream)
        if not missing_fields(building) and st.button(
                t("See my offers"), type="primary", icon=":material/arrow_forward:",
                key=f"bld_to_plan_{project_id}"):
            ui.go_to("plan")
        with st.expander(t("Change my answers · {n} of {total} answered", n=answered, total=len(total)),
                         expanded=st.session_state.pop(f"bld_form_open_{project_id}", False)):
            render_project_form(user, project)

    # Components: only what the user has filled in so far
    # One translation call for AI-written questions and the answers chosen from their options
    ai_qs = [q for q in questions["now_twin"] + questions["dream_twin"] if q.get("is_ai_generated")]
    tx = ai_translations(ai_qs, [now.get(q.get("id")) for q in ai_qs] + [dream.get(q.get("id")) for q in ai_qs])
    rows = _component_rows(now, room, questions["now_twin"], tx)
    if rows:
        with st.container(border=True):
            ui.section(t("Room components"), t("What you've told us so far, and where each value came from."))
            ui.table([t("Component"), t("Location"), t("Current state"), t("Source"), t("Status")], rows)

    wishes = _wish_rows(dream, questions["dream_twin"], tx)
    if wishes:
        with st.container(border=True):
            ui.section(t("What you want to change"))
            ui.table([t("Question"), t("Your answer")], [(ui.two_line(q), a) for q, a in wishes])
