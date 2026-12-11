# My building: building data, values needing attention, room components
"""
Everything the user tells us: the building, the room today, and what they want to
change. The three offers on Renovation plan are based on these values.
"""

from typing import Any, Dict, List, Tuple

import streamlit as st

from services.building_service import (
    BUILDING_TYPES,
    FEDERAL_STATES,
    FIELDS,
    OWNERSHIP_ROLES,
    format_value,
    get_building_details,
    save_building_details,
)
from views import ui
from views.questionnaire_view import (
    add_room_photos,
    count_answered,
    load_forms,
    render_question_editor,
    render_twin_form,
)

def _missing_values(now: Dict[str, Any], dream: Dict[str, Any], building: Dict[str, Any], shown: set) -> List[str]:
    """Missing values the user should fill in, skipping questions they removed."""
    missing = []
    if "now_floor_area" in shown and not now.get("now_floor_area"):
        missing.append("the room size is missing (needed for every cost)")
    if "now_ceiling_height" in shown and not now.get("now_ceiling_height"):
        missing.append("the ceiling height is missing (needed for the wall area)")
    if "now_window_glazing" in shown and now.get("now_window_glazing") in (None, "", "Not sure"):
        missing.append("the window type is unknown (needed for the legal and funding check)")
    if not building.get("year_built"):
        missing.append("the year built is missing (needed for tax options)")
    if "now_photos_upload" in shown and not now.get("now_photos_upload_manifest"):
        missing.append("there is no room photo yet (needed for the before and after pictures)")
    if not dream:
        missing.append("we don't know yet what you want to change (needed for your three offers)")
    return missing


def _component_rows(now: Dict[str, Any], room: str, questions: List[Dict[str, Any]]) -> List[Tuple]:
    """One row per answered question. Unanswered or removed questions get no row."""
    shown = {q.get("id") for q in questions}
    confirmed = ui.badge("Confirmed", "ok")
    rows: List[Tuple] = []

    def add(name: str, state: Any, source: str = "You stated", status: ui.Html = confirmed) -> None:
        rows.append((ui.two_line(name), room, state, source, status))

    area = now.get("now_floor_area") if "now_floor_area" in shown else None
    height = now.get("now_ceiling_height") if "now_ceiling_height" in shown else None
    if area or height:
        size = " · ".join(([f"{float(area):g} m² floor"] if area else [])
                          + ([f"{float(height):g} m ceiling"] if height else []))
        note = ""
        if not area and "now_floor_area" in shown:
            note = "Floor area missing"
        elif not height and "now_ceiling_height" in shown:
            note = "Ceiling height missing"
        add("Room size", ui.two_line(size, note, bold=False),
            status=ui.badge("1 value missing", "warn") if note else confirmed)

    if "now_floor_covering" in shown and now.get("now_floor_covering"):
        add("Floor covering", now["now_floor_covering"])

    windows = now.get("now_window_glazing") if "now_window_glazing" in shown else None
    if windows == "Not sure":
        add("Windows", ui.two_line("Type unknown", "We assume older double glazing", bold=False),
            "Estimate", ui.badge("Estimate · confirm", "warn"))
    elif windows:
        add("Windows", windows)

    if "now_window_count" in shown and now.get("now_window_count"):
        add("Windows to replace", str(int(now["now_window_count"])))

    if "now_heating_system" in shown and now.get("now_heating_system"):
        add("Heating", now["now_heating_system"])
    if "now_existing_defects" in shown and now.get("now_existing_defects"):
        add("Known problems", ", ".join(now["now_existing_defects"]))

    photos = now.get("now_photos_upload_manifest") or []
    if "now_photos_upload" in shown and photos:
        add("Photos", f"{len(photos)} photo{'s' if len(photos) != 1 else ''}", "Uploaded")

    # Project-specific and user-added questions
    for q in questions:
        value = now.get(q.get("id"))
        if (q.get("is_ai_generated") or q.get("is_custom")) and value not in (None, "", []):
            add(q.get("question", ""), ", ".join(map(str, value)) if isinstance(value, list) else str(value))
    return rows


def _edit_building_form(user: Dict, project: Dict, building: Dict[str, Any]) -> None:
    with st.form(f"building_form_{project.get('id', '')}", border=False):
        c1, c2 = st.columns(2)
        b_type = c1.selectbox("Building type", BUILDING_TYPES,
                              index=BUILDING_TYPES.index(building["building_type"]) if building.get("building_type") in BUILDING_TYPES else None,
                              placeholder="Choose one")
        year = c2.number_input("Year built", min_value=1500, max_value=2030, step=1,
                               value=int(building["year_built"]) if building.get("year_built") else None,
                               placeholder="e.g. 1968")
        area = c1.number_input("Heated living area (m²)", min_value=10.0, max_value=2000.0, step=1.0,
                               value=float(building["living_area"]) if building.get("living_area") else None,
                               placeholder="e.g. 128")
        state = c2.selectbox("Federal state", FEDERAL_STATES,
                             index=FEDERAL_STATES.index(building["federal_state"]) if building.get("federal_state") in FEDERAL_STATES else None,
                             placeholder="Choose one")
        role = c1.selectbox("Your role", OWNERSHIP_ROLES,
                            index=OWNERSHIP_ROLES.index(building["ownership_role"]) if building.get("ownership_role") in OWNERSHIP_ROLES else None,
                            placeholder="Choose one")
        listed = c2.selectbox("Listed building", ["No", "Yes", "Not sure"],
                              index=["No", "Yes", "Not sure"].index(building["listed"]) if building.get("listed") in ("No", "Yes", "Not sure") else None,
                              placeholder="Choose one")
        if st.form_submit_button("Save building data", type="primary"):
            save_building_details(
                user.get("email", ""), project.get("project_number", 1), project.get("project_name", ""),
                {"building_type": b_type, "year_built": year, "living_area": area,
                 "federal_state": state, "ownership_role": role, "listed": listed},
            )
            st.session_state[f"building_saved_{project.get('id', '')}"] = True
            st.rerun()


def render_building_view(user: Dict, project: Dict) -> None:
    project_id = project.get("id", "")
    room = project.get("project_name", "This room")
    questions, answers = load_forms(user, project)
    now = answers.get("now_twin") or {}
    dream = answers.get("dream_twin") or {}
    building = get_building_details(project, answers)

    actions = ui.page_header(
        "My building",
        "Tell us about your home and what you want to change. Your three offers are based on this.",
        actions=2,
    )
    with actions[0]:
        with st.popover("Upload photo", icon=":material/upload:", use_container_width=True):
            files = st.file_uploader("Room photos", type=["png", "jpg", "jpeg"],
                                     accept_multiple_files=True, key=f"bld_photo_up_{project_id}")
            if files and st.button("Save photos", type="primary", key=f"bld_photo_save_{project_id}"):
                n = add_room_photos(user, project, files, now)
                st.toast(f"{n} photo{'s' if n != 1 else ''} added")
                st.rerun()
    with actions[1]:
        if st.button("Update room", type="primary", use_container_width=True, key=f"bld_update_{project_id}"):
            st.session_state[f"bld_form_open_{project_id}"] = True

    if st.session_state.pop(f"building_saved_{project_id}", False):
        st.toast("Building data saved")

    # Building data
    with st.container(border=True):
        h1, h2 = st.columns([0.8, 0.2], vertical_alignment="center")
        h1.markdown('<p class="rv-section">Building data</p>', unsafe_allow_html=True)
        with h2:
            with st.popover("Edit", use_container_width=True):
                _edit_building_form(user, project, building)
        ui.kv_grid([(label, format_value(key, building.get(key))) for key, label in FIELDS])
        location = ", ".join(str(v) for v in (building.get("postal_code"), building.get("city")) if v)
        if location:
            st.caption(location)

    # Values needing attention
    missing = _missing_values(now, dream, building, {q.get("id") for q in questions["now_twin"]})
    if missing:
        b1, b2 = st.columns([0.82, 0.18], vertical_alignment="center")
        with b1:
            count = len(missing)
            ui.banner(ui.Html(
                f"<b>{count} value{'s' if count != 1 else ''} need{'s' if count == 1 else ''} your attention.</b> "
                + ui.esc("; ".join(missing).capitalize() + ".")
            ))
        with b2:
            if st.button("Review values", use_container_width=True, key=f"bld_review_{project_id}"):
                st.session_state[f"bld_form_open_{project_id}"] = True

    # Room today questions
    answered = count_answered(questions["now_twin"], now)
    open_form = st.session_state.pop(f"bld_form_open_{project_id}", False) or answered < 3
    with st.expander(f"Update room details · {answered} of {len(questions['now_twin'])} answered", expanded=open_form):
        _, edit_col = st.columns([0.75, 0.25])
        with edit_col:
            with st.popover("Edit questions", icon=":material/tune:", use_container_width=True):
                render_question_editor(user, project, "now_twin", now)
        render_twin_form(
            user, project, "now_twin", questions["now_twin"], now,
            submit_label="Save room details",
            saved_message="Saved. Your three offers are updated.",
        )

    # What to change
    wishes_done = count_answered(questions["dream_twin"], dream)
    open_wishes = st.session_state.pop(f"bld_dream_open_{project_id}", False) or not dream
    with st.expander(f"What do you want to change? · {wishes_done} of {len(questions['dream_twin'])} answered",
                     expanded=open_wishes):
        _, edit_col = st.columns([0.75, 0.25])
        with edit_col:
            with st.popover("Edit questions", icon=":material/tune:", use_container_width=True):
                render_question_editor(user, project, "dream_twin", dream)
        render_twin_form(
            user, project, "dream_twin", questions["dream_twin"], dream,
            submit_label="Save what to change",
            saved_message="Saved. Your three offers are ready on Renovation plan.",
        )
    if dream:
        if st.button("See my three offers", type="primary", icon=":material/arrow_forward:",
                     key=f"bld_to_plan_{project_id}"):
            ui.go_to("plan")

    # Components: only what the user has filled in so far
    rows = _component_rows(now, room, questions["now_twin"])
    if rows:
        with st.container(border=True):
            ui.section("Room components", "What you've told us so far, and where each value came from.")
            ui.table(["Component", "Location", "Current state", "Source", "Status"], rows)
