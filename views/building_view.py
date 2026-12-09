# My building: building data, values needing attention, room components
"""
The current state of the home and this room. Every later check (costs, legal
limits, funding) is based on these values.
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

# Standard questions behind each row of the Room components table.
_STANDARD_ROW_IDS = ["now_floor_area", "now_floor_covering", "now_window_glazing",
                     "now_heating_system", "now_existing_defects", "now_photos_upload"]


def _missing_values(now: Dict[str, Any], building: Dict[str, Any], shown: set) -> List[str]:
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
        missing.append("there is no room photo yet (needed for Before and after)")
    return missing


def _status(value: Any, partial: bool = False) -> ui.Html:
    if value in (None, "", []):
        return ui.badge("Missing", "warn")
    if partial:
        return ui.badge("1 value missing", "warn")
    return ui.badge("Confirmed", "ok")


def _component_rows(now: Dict[str, Any], room: str, questions: List[Dict[str, Any]]) -> List[Tuple]:
    """One row per shown standard question, then one per project-specific or user-added question."""
    shown = {q.get("id") for q in questions}
    rows = [row for qid, row in zip(_STANDARD_ROW_IDS, _standard_rows(now, room)) if qid in shown]
    for q in questions:
        if not (q.get("is_ai_generated") or q.get("is_custom")):
            continue
        value = now.get(q.get("id"))
        text = ", ".join(map(str, value)) if isinstance(value, list) else (str(value) if value not in (None, "") else "—")
        rows.append((ui.two_line(q.get("question", "")), room, text,
                     "You stated" if text != "—" else "—", _status(value)))
    return rows


def _standard_rows(now: Dict[str, Any], room: str) -> List[Tuple]:
    area, height = now.get("now_floor_area"), now.get("now_ceiling_height")
    size_bits = []
    if area:
        size_bits.append(f"{float(area):g} m² floor")
    if height:
        size_bits.append(f"{float(height):g} m ceiling")
    size_note = "" if height or not area else "Ceiling height missing"

    windows = now.get("now_window_glazing")
    if windows == "Not sure":
        win_state, win_source, win_status = ui.two_line("Type unknown", "We assume older double glazing", bold=False), "Estimate", ui.badge("Estimate · confirm", "warn")
    else:
        win_state, win_source, win_status = windows or "—", "You stated" if windows else "—", _status(windows)

    problems = now.get("now_existing_defects") or []
    photos = now.get("now_photos_upload_manifest") or []

    def stated(v):
        return "You stated" if v not in (None, "", []) else "—"

    return [
        (ui.two_line("Room size"), room, ui.two_line(" · ".join(size_bits) or "—", size_note, bold=False),
         stated(area), _status(area, partial=bool(area and not height))),
        (ui.two_line("Floor covering"), room, now.get("now_floor_covering") or "—",
         stated(now.get("now_floor_covering")), _status(now.get("now_floor_covering"))),
        (ui.two_line("Windows"), room, win_state, win_source, win_status),
        (ui.two_line("Heating"), room, now.get("now_heating_system") or "—",
         stated(now.get("now_heating_system")), _status(now.get("now_heating_system"))),
        (ui.two_line("Known problems"), room, ", ".join(problems) if problems else "None reported",
         stated(problems), ui.badge("Confirmed", "ok") if problems else ui.badge("Not checked", "neutral")),
        (ui.two_line("Photos"), room, f"{len(photos)} photo{'s' if len(photos) != 1 else ''}" if photos else "—",
         "Uploaded" if photos else "—", _status(photos)),
    ]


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
    building = get_building_details(project, answers)

    actions = ui.page_header(
        "My building",
        "The current state of your home and this room. Every later check is based on this.",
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
    missing = _missing_values(now, building, {q.get("id") for q in questions["now_twin"]})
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

    # Components
    with st.container(border=True):
        ui.section("Room components", "Each value shows where it came from. Confirm what you know.")
        ui.table(["Component", "Location", "Current state", "Source", "Status"], _component_rows(now, room, questions["now_twin"]))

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
            saved_message="Saved. Your plan and costs are updated.",
        )
