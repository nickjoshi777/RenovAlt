# Data Collection view: a short two-step questionnaire
"""
Two short steps:
1. Your room today  (NowTwin answers)
2. Your dream room  (DreamTwin answers)

Each step shows the standard questions plus at most a couple of room-specific
AI questions. Single and multiple choice questions are shown as tappable pills.
Nothing is prefilled; only answers the user gives are saved (locally and to S3).
"""

import os
from typing import Any, Dict, List

import streamlit as st

from services.chat_service import save_attachment_locally
from services.questionnaire_service import (
    get_or_create_project_questionnaires,
    load_questionnaire_answers,
    save_questionnaire_answers,
)
from services.s3_storage_service import save_attachment_to_s3

STEPS = ["1 · Your room today", "2 · Your dream room"]
TWIN_FOR_STEP = {STEPS[0]: "now_twin", STEPS[1]: "dream_twin"}

# Choice questions with longer or more options fall back to dropdowns.
PILL_MAX_OPTIONS = 8
PILL_MAX_LABEL = 40


def _is_answered(q: Dict[str, Any], saved: Dict[str, Any]) -> bool:
    if q.get("type") == "file_upload":
        return bool(saved.get(f"{q.get('id')}_manifest"))
    return saved.get(q.get("id")) not in (None, "", [])


def _count_answered(questions: List[Dict[str, Any]], saved: Dict[str, Any]) -> int:
    return sum(1 for q in questions if _is_answered(q, saved))


def _fits_pills(options: List[str]) -> bool:
    return 0 < len(options) <= PILL_MAX_OPTIONS and all(len(str(o)) <= PILL_MAX_LABEL for o in options)


def _earlier_answer_note(prev: Any, options: List[str]) -> None:
    """Shows an answer saved under an older version of the question, if it no longer matches."""
    if prev in (None, "", []):
        return
    values = prev if isinstance(prev, list) else [prev]
    unmatched = [str(v) for v in values if v not in options]
    if unmatched:
        st.caption(f"Earlier answer: {', '.join(unmatched)}")


def _render_question(q: Dict[str, Any], saved: Dict[str, Any], key_prefix: str) -> Any:
    """Renders one question widget and returns its current value."""
    q_id = q.get("id")
    label = q.get("question", "Question")
    help_text = q.get("help") or None
    q_type = q.get("type", "text")
    options = [str(o) for o in q.get("options") or []]
    prev = saved.get(q_id)
    key = f"{key_prefix}_{q_id}"

    if q_type == "number":
        unit = q.get("unit", "")
        try:
            value = float(prev) if prev not in (None, "") else None
        except (TypeError, ValueError):
            value = None
        return st.number_input(
            f"{label} ({unit})" if unit else label,
            min_value=float(q.get("min_value", 0.0)),
            max_value=float(q.get("max_value", 1000.0)),
            value=value,
            step=float(q.get("step", 1.0)),
            placeholder="Not sure? Leave empty",
            help=help_text,
            key=key,
        )

    if q_type in ("select", "radio"):
        default = prev if prev in options else None
        if _fits_pills(options):
            result = st.pills(label, options, default=default, help=help_text, key=key)
        else:
            result = st.selectbox(
                label, options,
                index=options.index(default) if default else None,
                placeholder="Choose one", help=help_text, key=key,
            )
        _earlier_answer_note(prev, options)
        return result

    if q_type == "multiselect":
        default = [v for v in prev if v in options] if isinstance(prev, list) else []
        if _fits_pills(options):
            result = st.pills(label, options, selection_mode="multi", default=default, help=help_text, key=key)
        else:
            result = st.multiselect(label, options, default=default, placeholder="Choose any",
                                    help=help_text, key=key)
        _earlier_answer_note(prev, options)
        return result

    if q_type == "textarea":
        return st.text_area(label, value=str(prev or ""), placeholder=q.get("placeholder", ""),
                            help=help_text, height=90, key=key)

    if q_type == "file_upload":
        files = st.file_uploader(
            label, accept_multiple_files=True,
            type=q.get("accept_types", ["png", "jpg", "jpeg"]),
            help=help_text, key=key,
        )
        earlier = saved.get(f"{q_id}_manifest") or []
        if earlier:
            st.caption(f"Already uploaded: {', '.join(earlier)}")
        return files

    return st.text_input(label, value=str(prev or ""), placeholder=q.get("placeholder", ""),
                         help=help_text, key=key)


def _render_questions(questions: List[Dict[str, Any]], saved: Dict[str, Any], key_prefix: str) -> Dict[str, Any]:
    """Renders questions grouped by section; consecutive number fields sit side by side."""
    sections: Dict[str, List[Dict[str, Any]]] = {}
    for q in questions:
        sections.setdefault(q.get("section") or "About this room", []).append(q)

    values: Dict[str, Any] = {}
    for idx, (section, qs) in enumerate(sections.items()):
        if idx:
            st.divider()
        st.markdown(f"**{section}**")
        numbers = [q for q in qs if q.get("type") == "number"]
        others = [q for q in qs if q.get("type") != "number"]
        if numbers:
            cols = st.columns(min(len(numbers), 2))
            for i, q in enumerate(numbers):
                with cols[i % len(cols)]:
                    values[q["id"]] = _render_question(q, saved, key_prefix)
        for q in others:
            values[q["id"]] = _render_question(q, saved, key_prefix)
    return values


def _store_uploads(
    questions: List[Dict[str, Any]],
    values: Dict[str, Any],
    user_email: str,
    project_number: int,
    project_name: str,
) -> None:
    """Saves uploaded files (local + S3) and replaces file widgets with a filename manifest."""
    for q in questions:
        if q.get("type") != "file_upload":
            continue
        q_id = q["id"]
        files = values.pop(q_id, None) or []
        names = []
        for f in files:
            try:
                data = f.read()
                if not data:
                    continue
                local = save_attachment_locally(user_email, project_number, project_name, data, f.name)
                save_attachment_to_s3(user_email, project_number, project_name, data, os.path.basename(local), f.type)
                names.append(f.name)
            except Exception as err:
                print(f"[QUESTIONNAIRE] Upload failed for {f.name}: {err}")
        if names:
            values[f"{q_id}_manifest"] = names


def _go_to(page: str) -> None:
    st.session_state.project_workspace_tab = page
    st.rerun()


def render_questionnaire_view(user: Dict, project: Dict) -> None:
    """Renders the two-step room questionnaire for the active project."""
    user_email = user.get("email", "")
    user_name = user.get("full_name", "")
    project_id = project.get("id", "")
    project_number = project.get("project_number", 1)
    project_name = project.get("project_name", "Renovation Project")
    project_desc = project.get("description", "")

    with st.spinner("Preparing your questions..."):
        questionnaires = get_or_create_project_questionnaires(
            user_email=user_email,
            project_number=project_number,
            project_name=project_name,
            project_description=project_desc,
            user_name=user_name,
        )
    answers = load_questionnaire_answers(user_email, project_number, project_name, sync_from_s3=True)

    questions = {t: questionnaires.get(t, {}).get("questions", []) for t in ("now_twin", "dream_twin")}
    saved = {t: answers.get(t, {}) or {} for t in ("now_twin", "dream_twin")}

    total = sum(len(qs) for qs in questions.values())
    done = sum(_count_answered(questions[t], saved[t]) for t in questions)

    st.markdown("### Tell us about your room")
    st.caption("Takes about 2 minutes. Answer what you know and skip the rest. You can change answers any time.")
    st.progress(done / total if total else 0.0, text=f"{done} of {total} answered")

    flash = st.session_state.pop(f"dc_saved_{project_id}", None)

    step_key = f"dc_step_{project_id}"
    next_step = st.session_state.pop(f"{step_key}_next", None)
    if next_step in STEPS:
        st.session_state[step_key] = next_step
    if st.session_state.get(step_key) not in STEPS:
        st.session_state[step_key] = STEPS[0]
    step = st.segmented_control("Step", STEPS, key=step_key, label_visibility="collapsed") or STEPS[0]
    twin = TWIN_FOR_STEP[step]
    twin_qs = questions[twin]

    if flash:
        st.success(flash)

    with st.container(border=True):
        with st.form(f"dc_form_{twin}", border=False):
            values = _render_questions(twin_qs, saved[twin], key_prefix=f"dc_{twin}")
            st.write("")
            submit_label = "Save and continue →" if twin == "now_twin" else "Save my dream room"
            submitted = st.form_submit_button(submit_label, type="primary", use_container_width=True)

    if submitted:
        _store_uploads(twin_qs, values, user_email, project_number, project_name)
        save_questionnaire_answers(
            user_email=user_email,
            project_number=project_number,
            project_name=project_name,
            twin_type=twin,
            answers=values,
            project_id=project_id,
            project_desc=project_desc,
            user_name=user_name,
        )
        if twin == "now_twin":
            st.session_state[f"dc_saved_{project_id}"] = "Saved. Now tell us how you'd like the room to be."
            st.session_state[f"{step_key}_next"] = STEPS[1]
        else:
            st.session_state[f"dc_saved_{project_id}"] = "Saved. Your summary and cost estimate are updated."
        st.rerun()

    if twin == "dream_twin":
        c1, c2 = st.columns(2)
        with c1:
            if st.button("See project summary", use_container_width=True, key="dc_to_summary"):
                _go_to("summary")
        with c2:
            if st.button("Preview before and after", use_container_width=True, key="dc_to_before_after"):
                _go_to("before_after")


def render_intake_details(project: Dict) -> None:
    """Compact, collapsed view of the building details captured when the project was created."""
    payload = project.get("payload") or {}
    if not payload and project.get("payload_json"):
        try:
            import json
            payload = json.loads(project["payload_json"])
        except Exception:
            payload = {}
    record = payload.get("project_record", {}) or {}
    meta = record.get("project_metadata", {}) or {}
    spatial = record.get("spatial_identification", {}) or {}

    city = meta.get("city") or project.get("city")
    postal = meta.get("postal_code") or project.get("postal_code")
    rows: List[tuple] = [
        ("Address", ", ".join(str(v) for v in (postal, city) if v)),
        ("State", meta.get("federal_state")),
        ("Building", meta.get("building_type")),
        ("Ownership", meta.get("ownership_role")),
        ("Room use", spatial.get("bedroom_usage")),
    ]
    rows = [(k, v) for k, v in rows if v]

    with st.expander("Building details"):
        if rows:
            for k, v in rows:
                st.markdown(f"**{k}:** {v}")
        else:
            st.caption("No building details added yet.")
        if st.button("Edit building details", key="dc_edit_intake"):
            from state import load_project_into_wizard
            load_project_into_wizard(project, edit_mode=True)
            st.session_state.app_view = "create_project"
            st.rerun()
