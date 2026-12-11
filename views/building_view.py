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
from views.questionnaire_view import count_answered, load_forms, render_project_form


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


def _wish_rows(dream: Dict[str, Any], questions: List[Dict[str, Any]]) -> List[Tuple[str, str]]:
    """What the user wants to change, one row per answered question."""
    items = [("What to renovate", dream.get("dream_scope"))]
    items += [(q.get("question", ""), dream.get(f"{q['id']}_manifest" if q.get("type") == "file_upload" else q["id"]))
              for q in questions]
    return [(label, ", ".join(map(str, v)) if isinstance(v, list) else str(v))
            for label, v in items if v not in (None, "", [])]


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

    ui.page_header("My building",
                   "Answer these questions once and we'll create three offers for your renovation.")

    if st.session_state.pop(f"building_saved_{project_id}", False):
        st.toast("Building data saved")

    # All questions in one form
    if not dream:
        with st.container(border=True):
            render_project_form(user, project)
    else:
        total = questions["now_twin"] + questions["dream_twin"]
        answered = count_answered(questions["now_twin"], now) + count_answered(questions["dream_twin"], dream)
        if st.button("See my three offers", type="primary", icon=":material/arrow_forward:",
                     key=f"bld_to_plan_{project_id}"):
            ui.go_to("plan")
        with st.expander(f"Change my answers · {answered + 1} of {len(total) + 1} answered",
                         expanded=st.session_state.pop(f"bld_form_open_{project_id}", False)):
            render_project_form(user, project)

    # Components: only what the user has filled in so far
    rows = _component_rows(now, room, questions["now_twin"])
    if rows:
        with st.container(border=True):
            ui.section("Room components", "What you've told us so far, and where each value came from.")
            ui.table(["Component", "Location", "Current state", "Source", "Status"], rows)

    wishes = _wish_rows(dream, questions["dream_twin"])
    if wishes:
        with st.container(border=True):
            ui.section("What you want to change")
            ui.table(["Question", "Your answer"], [(ui.two_line(q), a) for q, a in wishes])

    # Building data
    with st.container(border=True):
        h1, h2 = st.columns([0.8, 0.2], vertical_alignment="center")
        h1.markdown('<p class="rv-section">Building data (optional)</p>', unsafe_allow_html=True)
        with h2:
            with st.popover("Edit", use_container_width=True):
                _edit_building_form(user, project, building)
        ui.kv_grid([(label, format_value(key, building.get(key))) for key, label in FIELDS])
        location = ", ".join(str(v) for v in (building.get("postal_code"), building.get("city")) if v)
        if location:
            st.caption(location)
