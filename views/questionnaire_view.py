# Room questionnaire forms (room today / what to change)
"""
Reusable form for the two short questionnaires:
- "now_twin":   the room as it is today (shown on My building)
- "dream_twin": what the user wants to change (also on My building)

Each form has the standard questions plus at most a couple of room-specific AI
questions. Choice questions are tappable pills. Nothing is prefilled; only answers
the user gives are saved (locally and to S3).
"""

import os
from typing import Any, Dict, List, Tuple

import streamlit as st

from services.chat_service import save_attachment_locally
from services.questionnaire_service import (
    get_or_create_project_questionnaires,
    has_answer,
    is_question_shown,
    load_questionnaire_answers,
    make_custom_question,
    save_question_setup,
    save_questionnaire_answers,
    unhide_for_scope,
)
from services.s3_storage_service import save_attachment_to_s3
from views.ui import busy

# Choice questions with longer or more options fall back to dropdowns.
PILL_MAX_OPTIONS = 8
PILL_MAX_LABEL = 40


def _load_questionnaires(user: Dict, project: Dict) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Returns (questionnaires, all saved answers) for the project."""
    with busy("Preparing your questions..."):
        questionnaires = get_or_create_project_questionnaires(
            user_email=user.get("email", ""),
            project_number=project.get("project_number", 1),
            project_name=project.get("project_name", "Renovation Project"),
            project_description=project.get("description", ""),
            user_name=user.get("full_name", ""),
        )
    answers = load_questionnaire_answers(
        user.get("email", ""), project.get("project_number", 1),
        project.get("project_name", "Renovation Project"), sync_from_s3=True,
    )
    return unhide_for_scope(questionnaires, answers.get("dream_twin") or {}), answers


def load_forms(user: Dict, project: Dict) -> Tuple[Dict[str, List[Dict]], Dict[str, Any]]:
    """Returns ({twin: questions the user should see}, all saved answers) for the project."""
    questionnaires, answers = _load_questionnaires(user, project)
    questions = {}
    for t in ("now_twin", "dream_twin"):
        twin_data = questionnaires.get(t, {})
        saved = answers.get(t) or {}
        questions[t] = [q for q in twin_data.get("questions", []) if is_question_shown(q, twin_data, saved)]
    return questions, answers


def is_answered(q: Dict[str, Any], saved: Dict[str, Any]) -> bool:
    return has_answer(q, saved)


def render_question_editor(user: Dict, project: Dict, twin: str, saved: Dict[str, Any]) -> None:
    """Lets the user untick questions they don't need, bring hidden ones back, and add their own."""
    project_id = project.get("id", "")
    twin_data = _load_questionnaires(user, project)[0].get(twin, {})
    questions = twin_data.get("questions", [])

    with st.form(f"edit_questions_{project_id}_{twin}", border=False):
        st.markdown("**Which questions should we ask?**")
        st.caption("Untick a question to remove it. Questions that don't seem to fit your project "
                   "start unticked; tick them to bring them back.")
        shown_ids = []
        section = None
        for q in questions:
            if q.get("section") != section:
                section = q.get("section")
                st.caption(section or "About this room")
            ticked = is_question_shown(q, twin_data, saved)
            label = q.get("question", "Question") + ("  ·  added by you" if q.get("is_custom") else "")
            if st.checkbox(label, value=ticked, key=f"qe_{project_id}_{twin}_{q.get('id')}_{int(ticked)}"):
                shown_ids.append(q.get("id"))
        new_text = st.text_input("Add your own question", placeholder="e.g. Are any wall tiles cracked?",
                                 key=f"qe_new_{project_id}_{twin}")
        if st.form_submit_button("Save questions", type="primary"):
            custom = [q for q in questions if q.get("is_custom") and q.get("id") in shown_ids]
            if new_text.strip():
                custom.append(make_custom_question(twin, new_text))
            save_question_setup(
                user.get("email", ""), project.get("project_number", 1),
                project.get("project_name", "Renovation Project"), twin,
                shown_ids=shown_ids, custom_questions=custom,
                project_description=project.get("description", ""),
            )
            st.session_state[f"form_saved_{project_id}_{twin}"] = "Questions updated."
            st.rerun()


def count_answered(questions: List[Dict[str, Any]], saved: Dict[str, Any]) -> int:
    return sum(1 for q in questions if is_answered(q, saved))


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

    if q_type == "number" and q.get("integer"):
        return st.number_input(
            label, min_value=int(q.get("min_value", 0)), max_value=int(q.get("max_value", 1000)),
            value=int(prev) if prev not in (None, "") else None, step=1,
            placeholder="Not sure? Leave empty", help=help_text, key=key,
        )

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
    """Renders questions grouped by section; number fields sit side by side."""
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


def store_uploads(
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


def add_room_photos(user: Dict, project: Dict, files: List[Any], saved_now: Dict[str, Any]) -> int:
    """Stores room photos and appends them to the 'room today' photo list. Returns count saved."""
    user_email = user.get("email", "")
    project_number = project.get("project_number", 1)
    project_name = project.get("project_name", "Renovation Project")
    values: Dict[str, Any] = {"now_photos_upload": files}
    store_uploads([{"id": "now_photos_upload", "type": "file_upload"}], values,
                  user_email, project_number, project_name)
    new_names = values.get("now_photos_upload_manifest") or []
    if new_names:
        earlier = [n for n in saved_now.get("now_photos_upload_manifest") or [] if n not in new_names]
        save_questionnaire_answers(
            user_email=user_email, project_number=project_number, project_name=project_name,
            twin_type="now_twin", answers={"now_photos_upload_manifest": earlier + new_names},
            project_id=project.get("id", ""), project_desc=project.get("description", ""),
            user_name=user.get("full_name", ""),
        )
    return len(new_names)


def render_twin_form(
    user: Dict,
    project: Dict,
    twin: str,
    questions: List[Dict[str, Any]],
    saved: Dict[str, Any],
    submit_label: str,
    saved_message: str,
) -> None:
    """Renders one questionnaire as a form and saves it on submit."""
    project_id = project.get("id", "")
    flash_key = f"form_saved_{project_id}_{twin}"
    flash = st.session_state.pop(flash_key, None)
    if flash:
        st.toast(flash, icon=":material/check:")  # the section may be collapsed after saving

    with st.form(f"form_{project_id}_{twin}", border=False):
        values = _render_questions(questions, saved, key_prefix=f"q_{twin}")
        st.write("")
        submitted = st.form_submit_button(submit_label, type="primary")

    if submitted:
        user_email = user.get("email", "")
        project_number = project.get("project_number", 1)
        project_name = project.get("project_name", "Renovation Project")
        with busy("Saving and updating your plan..."):
            store_uploads(questions, values, user_email, project_number, project_name)
            # Keep earlier photos when new ones are added through the form.
            for key, new in list(values.items()):
                if key.endswith("_manifest"):
                    values[key] = [n for n in saved.get(key) or [] if n not in new] + new
            save_questionnaire_answers(
                user_email=user_email,
                project_number=project_number,
                project_name=project_name,
                twin_type=twin,
                answers=values,
                project_id=project_id,
                project_desc=project.get("description", ""),
                user_name=user.get("full_name", ""),
            )
        st.session_state[flash_key] = saved_message
        st.rerun()
