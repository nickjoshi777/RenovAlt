# The questions on My building
"""
One form for everything we ask. It starts with "What do you want to renovate?"; the answer
decides which other questions appear (services/question_relevance.py). Every choice question
also takes the user's own words. One button saves all answers and opens the three offers.

The form is a fragment instead of st.form, so it can react to answers without reloading the page.
"""

import os
from typing import Any, Dict, List, Tuple

import streamlit as st

from services.building_service import OWNERSHIP_ROLES, get_building_details, save_building_details
from services.chat_service import save_attachment_locally
from services.question_relevance import (
    SCOPE_TOPICS,
    all_questions,
    related_questions,
    shown_questions,
    split_scope,
    suggested_scope,
)
from services.questionnaire_service import (
    get_or_create_project_questionnaires,
    has_answer,
    load_questionnaire_answers,
    make_custom_question,
    save_question_setup,
    save_questionnaire_answers,
)
from services.s3_storage_service import save_attachment_to_s3
from views import ui

TWINS = ("now_twin", "dream_twin")
OWN_ANSWER = "Something else…"
# Choice questions with longer or more options fall back to dropdowns.
PILL_MAX_OPTIONS = 9
PILL_MAX_LABEL = 40


def _ctx(user: Dict, project: Dict) -> Tuple[str, int, str]:
    return user.get("email", ""), project.get("project_number", 1), project.get("project_name", "Renovation Project")


def _load(user: Dict, project: Dict) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Returns (questionnaires, all saved answers) for the project."""
    with ui.busy("Preparing your questions..."):
        questionnaires = get_or_create_project_questionnaires(
            *_ctx(user, project), project_description=project.get("description", ""),
            user_name=user.get("full_name", ""),
        )
    return questionnaires, load_questionnaire_answers(*_ctx(user, project), sync_from_s3=True)


def _scope(questionnaires: Dict, answers: Dict, project: Dict) -> List[str]:
    """What to renovate: the saved answer, else what the project description suggests."""
    return (answers.get("dream_twin") or {}).get("dream_scope") or suggested_scope(
        questionnaires, project.get("project_name", ""), project.get("description", ""))


def load_forms(user: Dict, project: Dict) -> Tuple[Dict[str, List[Dict]], Dict[str, Any]]:
    """Returns ({form: questions that fit the project}, all saved answers)."""
    questionnaires, answers = _load(user, project)
    scope = _scope(questionnaires, answers, project)
    return {t: shown_questions(t, questionnaires.get(t, {}), scope) for t in TWINS}, answers


def count_answered(questions: List[Dict[str, Any]], saved: Dict[str, Any]) -> int:
    return sum(1 for q in questions if has_answer(q, saved))


# ---------------------------------------------------------------------------
# One question
# ---------------------------------------------------------------------------

def _choice(q: Dict[str, Any], prev: Any, key: str, multi: bool, show_label: bool = True) -> Any:
    """Options plus "Something else…", which opens a box for the user's own answer."""
    label, help_text = q.get("question", "Question"), q.get("help") or None
    generic = {"other", "others", "something else", "andere", "anderes", "sonstiges"}
    options = [str(o) for o in q.get("options") or [] if str(o).strip().lower().rstrip(".…") not in generic]
    saved = [str(v) for v in (prev if isinstance(prev, list) else [prev]) if v not in (None, "")]
    own = ", ".join(v for v in saved if v not in options)
    chosen = [v for v in saved if v in options] + ([OWN_ANSWER] if own else [])
    shown = options + [OWN_ANSWER]
    visibility = "visible" if show_label else "collapsed"

    if len(shown) <= PILL_MAX_OPTIONS and all(len(o) <= PILL_MAX_LABEL for o in shown):
        picked = st.pills(label, shown, selection_mode="multi" if multi else "single",
                          default=chosen if multi else (chosen[0] if chosen else None),
                          help=help_text, label_visibility=visibility, key=key)
    elif multi:
        picked = st.multiselect(label, shown, default=chosen, placeholder="Choose any", help=help_text,
                                label_visibility=visibility, key=key)
    else:
        picked = st.selectbox(label, shown, index=shown.index(chosen[0]) if chosen else None,
                              placeholder="Choose one", help=help_text, key=key)

    picks = list(picked or []) if multi else ([picked] if picked else [])
    if OWN_ANSWER in picks:
        text = st.text_input(f"Your own answer: {label}", value=own, placeholder="Type your own answer",
                             label_visibility="collapsed", key=f"{key}_own").strip()
        picks = [p for p in picks if p != OWN_ANSWER] + ([text] if text else [])
    return picks if multi else (picks[0] if picks else None)


def _render_question(q: Dict[str, Any], saved: Dict[str, Any], key_prefix: str) -> Any:
    """Renders one question and returns its current value."""
    q_id, q_type = q.get("id"), q.get("type", "text")
    label, help_text = q.get("question", "Question"), q.get("help") or None
    prev, key = saved.get(q_id), f"{key_prefix}_{q_id}"

    if q_type == "number":
        cast = int if q.get("integer") else float
        try:
            value = cast(prev) if prev not in (None, "") else None
        except (TypeError, ValueError):
            value = None
        unit = q.get("unit") or ""
        return st.number_input(
            f"{label} ({unit})" if unit else label,
            min_value=cast(q.get("min_value") or 0), max_value=cast(q.get("max_value") or 1000),
            value=value, step=cast(q.get("step") or 1), placeholder="Not sure? Leave empty",
            help=help_text, key=key,
        )
    if q_type in ("select", "radio", "multiselect") and q.get("options"):
        return _choice(q, prev, key, multi=q_type == "multiselect")
    if q_type == "textarea":
        return st.text_area(label, value=str(prev or ""), placeholder=q.get("placeholder", ""),
                            help=help_text, height=90, key=key)
    if q_type == "file_upload":
        files = st.file_uploader(label, accept_multiple_files=True, type=q.get("accept_types", ["png", "jpg", "jpeg"]),
                                 help=help_text, key=key)
        earlier = saved.get(f"{q_id}_manifest") or []
        if earlier:
            st.caption(f"Already uploaded: {', '.join(earlier)}")
        return files
    return st.text_input(label, value=str(prev or ""), placeholder=q.get("placeholder", ""), help=help_text, key=key)


def _render_questions(questions: List[Dict[str, Any]], saved: Dict[str, Any], key_prefix: str) -> Dict[str, Any]:
    """Number fields side by side, then questions about this change, then general ones, then uploads."""
    values: Dict[str, Any] = {}
    numbers = [q for q in questions if q.get("type") == "number"]
    if numbers:
        cols = st.columns(2)
        for i, q in enumerate(numbers):
            with cols[i % 2]:
                values[q["id"]] = _render_question(q, saved, key_prefix)
    rest = [q for q in questions if q.get("type") != "number"]
    for q in sorted(rest, key=lambda q: (q.get("type") == "file_upload", not q.get("is_ai_generated"))):
        values[q["id"]] = _render_question(q, saved, key_prefix)
    return values


# ---------------------------------------------------------------------------
# The whole form
# ---------------------------------------------------------------------------

def _store_uploads(questions: List[Dict], values: Dict[str, Any], saved: Dict[str, Any], user: Dict, project: Dict) -> None:
    """Saves uploaded files (local + S3) and replaces them in `values` with a list of file names."""
    email, number, name = _ctx(user, project)
    for q in questions:
        if q.get("type") != "file_upload":
            continue
        names = []
        for f in values.pop(q["id"], None) or []:
            try:
                data = f.getvalue()
                if not data:
                    continue
                local = save_attachment_locally(email, number, name, data, f.name)
                save_attachment_to_s3(email, number, name, data, os.path.basename(local), f.type)
                names.append(f.name)
            except Exception as err:
                print(f"[QUESTIONNAIRE] Upload failed for {f.name}: {err}")
        if names:
            key = f"{q['id']}_manifest"
            values[key] = [n for n in saved.get(key) or [] if n not in names] + names


def _building_questions(building: Dict[str, Any], key_prefix: str) -> Dict[str, Any]:
    """Year built and role decide which funding and tax options apply to new windows."""
    c1, c2 = st.columns(2)
    year = c1.number_input("Year the house was built", min_value=1500, max_value=2030, step=1,
                           value=int(building["year_built"]) if building.get("year_built") else None,
                           placeholder="Not sure? Leave empty", key=f"{key_prefix}_year")
    role = c2.selectbox("Your role", OWNERSHIP_ROLES, placeholder="Choose one", key=f"{key_prefix}_role",
                        index=OWNERSHIP_ROLES.index(building["ownership_role"])
                        if building.get("ownership_role") in OWNERSHIP_ROLES else None)
    return {k: v for k, v in (("year_built", year), ("ownership_role", role)) if v}


@st.fragment
def render_project_form(user: Dict, project: Dict) -> None:
    """All questions for this project with a single submit button."""
    questionnaires, answers = _load(user, project)
    project_id = project.get("id", "")
    prefix = f"q_{project_id}"
    saved = {t: answers.get(t) or {} for t in TWINS}

    # 1. What to renovate: only what the description mentions, or everything if it names nothing we know.
    suggested = suggested_scope(questionnaires, project.get("project_name", ""), project.get("description", ""))
    scope_q = next(q for q in questionnaires["dream_twin"]["questions"] if q.get("id") == "dream_scope")
    earlier = [s for s in saved["dream_twin"].get("dream_scope") or [] if s in SCOPE_TOPICS and s not in suggested]
    scope_q = {**scope_q, "options": suggested + earlier if suggested else list(SCOPE_TOPICS)}
    ui.section("1. What do you want to renovate?",
               "Taken from your project description. Change it if something is wrong or missing." if suggested
               else "Choose what you want to change, then we ask only about that.")
    scope = _choice({**scope_q, "help": ""}, saved["dream_twin"].get("dream_scope") or suggested,
                    f"{prefix}_scope", multi=True, show_label=False)
    if not scope:
        st.caption("Pick at least one thing. The other questions appear here.")
        return

    # 2. and 3. Only questions about the things picked above
    questions = {t: shown_questions(t, questionnaires[t], scope) for t in TWINS}
    values: Dict[str, Dict[str, Any]] = {}
    building_values: Dict[str, Any] = {}
    st.divider()
    ui.section("2. How is it today?")
    values["now_twin"] = _render_questions(questions["now_twin"], saved["now_twin"], prefix)
    if "Windows" in split_scope(scope)[0]:
        building_values = _building_questions(get_building_details(project, answers), prefix)
    st.divider()
    ui.section("3. How should it be?")
    values["dream_twin"] = _render_questions(questions["dream_twin"], saved["dream_twin"], prefix)
    values["dream_twin"]["dream_scope"] = scope

    st.write("")
    submit, edit, _ = st.columns([0.34, 0.26, 0.4])
    submitted = submit.button("Update my three offers" if saved["dream_twin"] else "Create my three offers",
                              type="primary", use_container_width=True, key=f"{prefix}_submit")
    with edit.popover("Edit questions", icon=":material/tune:", use_container_width=True):
        _question_editor(user, project, questionnaires, scope)

    if submitted:
        email, number, name = _ctx(user, project)
        with ui.busy("Creating your three offers..."):
            for t in TWINS:
                _store_uploads(questions[t], values[t], saved[t], user, project)
                save_questionnaire_answers(
                    user_email=email, project_number=number, project_name=name, twin_type=t, answers=values[t],
                    project_id=project_id, project_desc=project.get("description", ""),
                    user_name=user.get("full_name", ""),
                )
            if building_values:
                save_building_details(email, number, name, building_values)
        ui.go_to("plan")


def _question_editor(user: Dict, project: Dict, questionnaires: Dict[str, Any], scope: List[str]) -> None:
    """Untick a question to remove it, tick it to bring it back, or add a new one."""
    key = f"qe_{project.get('id', '')}"
    with st.form(key, border=False):
        st.markdown("**Which questions should we ask?**")
        st.caption("Untick a question to remove it.")
        removed: Dict[str, List[str]] = {}
        own: Dict[str, List[Dict]] = {}
        for t in TWINS:
            twin = questionnaires[t]
            related = related_questions(t, twin, scope)
            before = set(twin.get("removed_ids") or [])
            # Questions about other work aren't listed here, so leave their state alone.
            removed[t] = sorted(before - {q["id"] for q in related})
            own[t] = [q for q in all_questions(t, twin) if q.get("is_custom")]
            for q in related:
                ticked = q["id"] not in before
                if not st.checkbox(q.get("question", "Question"), value=ticked, key=f"{key}_{q['id']}_{int(ticked)}"):
                    if q.get("is_custom"):
                        own[t] = [o for o in own[t] if o["id"] != q["id"]]
                    else:
                        removed[t].append(q["id"])
        text = st.text_input("Add your own question", placeholder="e.g. Can the old door frame stay?", key=f"{key}_new")
        if st.form_submit_button("Save questions", type="primary"):
            if text.strip():
                own["dream_twin"].append(make_custom_question("dream_twin", text))
            save_question_setup(*_ctx(user, project), removed_ids=removed, custom_questions=own,
                                project_description=project.get("description", ""))
            st.rerun(scope="fragment")
