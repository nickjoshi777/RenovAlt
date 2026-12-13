# The questions on My building
"""
One form for everything we ask. What the user renovates is set when the project is started
and decides which questions appear (services/question_relevance.py); it is not asked again here.
Every choice question also takes the user's own words. One button saves all answers and opens
the three offers.

The form is a fragment instead of st.form, so it can react to answers without reloading the page.
"""

import os
from typing import Any, Dict, List, Optional, Tuple

import streamlit as st

from services.building_service import (
    BUILDING_TYPES,
    FEDERAL_STATES,
    LISTED_OPTIONS,
    OWNERSHIP_ROLES,
    get_building_details,
    missing_fields,
    save_building_details,
)
from services.chat_service import save_attachment_locally
from services.i18n import _german, is_german, t, translate_texts
from services.offer_images_service import is_readable_photo, room_photos
from services.question_relevance import (
    REQUIRED_IDS,
    SCOPE_TOPICS,
    all_questions,
    related_questions,
    shown_questions,
    suggested_scope,
)
from services.questionnaire_service import (
    get_or_create_project_questionnaires,
    has_answer,
    load_questionnaire_answers,
    make_custom_question,
    save_question_setup,
    save_scope,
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
    with ui.busy(t("Preparing your questions...")):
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
    return {tw: shown_questions(tw, questionnaires.get(tw, {}), scope) for tw in TWINS}, answers


def count_answered(questions: List[Dict[str, Any]], saved: Dict[str, Any]) -> int:
    return sum(1 for q in questions if has_answer(q, saved))


# ---------------------------------------------------------------------------
# Question texts in the user's language
# ---------------------------------------------------------------------------

def tr(text: Any, extra: Optional[Dict[str, str]] = None) -> Any:
    """
    A text from question data (question, help, option, unit, saved choice) in the chosen language.
    Standard texts come from the locale files, AI-written ones from `extra` (see ai_translations).
    Anything unknown, like the user's own words, is shown as it is.
    """
    if not text or not isinstance(text, str) or not is_german():
        return text
    return (extra or {}).get(text) or _german().get(text) or text


def ai_translations(questions: List[Dict[str, Any]], answers: Optional[List[Any]] = None) -> Dict[str, str]:
    """
    German versions of the texts AI-generated questions brought along (one batched call, cached).
    `answers` adds saved answers to those questions. Empty in English or if translation fails.
    """
    if not is_german():
        return {}
    known = _german()
    texts: List[str] = []
    for q in questions:
        if not q.get("is_ai_generated") or q.get("is_custom"):
            continue
        texts += [q.get("question"), q.get("help"), q.get("placeholder"), q.get("unit")]
        texts += [str(o) for o in q.get("options") or []]
    for a in answers or []:
        texts += [str(v) for v in (a if isinstance(a, list) else [a]) if isinstance(v, str)]
    wanted = [x for x in texts if x and isinstance(x, str) and x not in known]
    if not wanted:
        return {}
    try:
        return translate_texts(wanted)
    except Exception as err:
        print(f"[QUESTIONNAIRE] Translation of AI questions failed: {err}")
        return {}


def _q_label(q: Dict[str, Any], tx: Optional[Dict[str, str]] = None) -> str:
    """The question text; questions the user typed stay as typed."""
    text = q.get("question") or "Question"
    return text if q.get("is_custom") else tr(text, tx)


# ---------------------------------------------------------------------------
# One question
# ---------------------------------------------------------------------------

def _choice(q: Dict[str, Any], prev: Any, key: str, multi: bool, tx: Optional[Dict[str, str]] = None) -> Any:
    """Options plus "Something else…", which opens a box for the user's own answer."""
    label, help_text = _q_label(q, tx), tr(q.get("help"), tx) or None
    generic = {"other", "others", "something else", "andere", "anderes", "sonstiges"}
    options = [str(o) for o in q.get("options") or [] if str(o).strip().lower().rstrip(".…") not in generic]
    saved = [str(v) for v in (prev if isinstance(prev, list) else [prev]) if v not in (None, "")]
    own = ", ".join(v for v in saved if v not in options)
    chosen = [v for v in saved if v in options] + ([OWN_ANSWER] if own else [])
    shown = options + [OWN_ANSWER]

    def show(option: str) -> str:
        return t("Something else…") if option == OWN_ANSWER else tr(option, tx)

    if len(shown) <= PILL_MAX_OPTIONS and all(len(o) <= PILL_MAX_LABEL for o in shown):
        picked = st.pills(label, shown, selection_mode="multi" if multi else "single", format_func=show,
                          default=chosen if multi else (chosen[0] if chosen else None), help=help_text, key=key)
    elif multi:
        picked = st.multiselect(label, shown, default=chosen, placeholder=t("Choose any"), format_func=show,
                                help=help_text, key=key)
    else:
        picked = st.selectbox(label, shown, index=shown.index(chosen[0]) if chosen else None, format_func=show,
                              placeholder=t("Choose one"), help=help_text, key=key)

    picks = list(picked or []) if multi else ([picked] if picked else [])
    if OWN_ANSWER in picks:
        text = st.text_input(t("Your own answer: {label}", label=label), value=own,
                             placeholder=t("Type your own answer"),
                             label_visibility="collapsed", key=f"{key}_own").strip()
        picks = [p for p in picks if p != OWN_ANSWER] + ([text] if text else [])
    return picks if multi else (picks[0] if picks else None)


def _render_question(q: Dict[str, Any], saved: Dict[str, Any], key_prefix: str,
                     tx: Optional[Dict[str, str]] = None) -> Any:
    """Renders one question and returns its current value."""
    q_id, q_type = q.get("id"), q.get("type", "text")
    label, help_text = _q_label(q, tx), tr(q.get("help"), tx) or None
    placeholder = tr(q.get("placeholder", ""), tx) or ""
    prev, key = saved.get(q_id), f"{key_prefix}_{q_id}"

    if q_type == "number":
        cast = int if q.get("integer") else float
        try:
            value = cast(prev) if prev not in (None, "") else None
        except (TypeError, ValueError):
            value = None
        unit = tr(q.get("unit") or "", tx)
        return st.number_input(
            f"{label} ({unit})" if unit else label,
            min_value=cast(q.get("min_value") or 0), max_value=cast(q.get("max_value") or 1000),
            value=value, step=cast(q.get("step") or 1), placeholder=t("Not sure? Leave empty"),
            help=help_text, key=key,
        )
    if q_type in ("select", "radio", "multiselect") and q.get("options"):
        return _choice(q, prev, key, multi=q_type == "multiselect", tx=tx)
    if q_type == "textarea":
        return st.text_area(label, value=str(prev or ""), placeholder=placeholder,
                            help=help_text, height=90, key=key)
    if q_type == "file_upload":
        files = st.file_uploader(label, accept_multiple_files=True, type=q.get("accept_types", ["png", "jpg", "jpeg"]),
                                 help=help_text, key=key)
        earlier = saved.get(f"{q_id}_manifest") or []
        if earlier:
            st.caption(t("Already uploaded: {files}", files=", ".join(earlier)))
        return files
    return st.text_input(label, value=str(prev or ""), placeholder=placeholder, help=help_text, key=key)


def _render_questions(questions: List[Dict[str, Any]], saved: Dict[str, Any], key_prefix: str,
                      tx: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """Number fields side by side, then questions about this change, then general ones, then uploads."""
    values: Dict[str, Any] = {}
    numbers = [q for q in questions if q.get("type") == "number"]
    if numbers:
        cols = st.columns(2)
        for i, q in enumerate(numbers):
            with cols[i % 2]:
                values[q["id"]] = _render_question(q, saved, key_prefix, tx)
    rest = [q for q in questions if q.get("type") != "number"]
    for q in sorted(rest, key=lambda q: (q.get("type") == "file_upload", not q.get("is_ai_generated"))):
        values[q["id"]] = _render_question(q, saved, key_prefix, tx)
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


def building_fields(building: Dict[str, Any], key_prefix: str) -> Dict[str, Any]:
    """The building data fields, all required. Returns the current values."""
    def pick(col, label: str, options: List[str], field: str, help_text: Optional[str] = None) -> Any:
        saved = building.get(field)
        return col.selectbox(label, options, index=options.index(saved) if saved in options else None,
                             format_func=tr, placeholder=t("Choose one"), help=help_text,
                             key=f"{key_prefix}_{field}")

    values: Dict[str, Any] = {}
    c1, c2 = st.columns(2)
    values["building_type"] = pick(c1, t("Building type"), BUILDING_TYPES, "building_type")
    values["year_built"] = c2.number_input(
        t("Year built"), min_value=1500, max_value=2030, step=1,
        value=int(building["year_built"]) if building.get("year_built") else None,
        placeholder=t("e.g. 1968. An estimate is fine"), key=f"{key_prefix}_year_built")
    values["living_area"] = c1.number_input(
        t("Heated living area (m²)"), min_value=10.0, max_value=2000.0, step=1.0,
        value=float(building["living_area"]) if building.get("living_area") else None,
        placeholder=t("e.g. 128. An estimate is fine"), key=f"{key_prefix}_living_area")
    values["federal_state"] = pick(c2, t("Federal state"), FEDERAL_STATES, "federal_state")
    c3, c4 = st.columns(2)
    values["postal_code"] = c3.text_input(
        t("Postal code"), value=str(building.get("postal_code") or ""), max_chars=5, placeholder=t("e.g. 10115"),
        help=t("Contractors need to know where the job is."), key=f"{key_prefix}_postal_code").strip()
    values["city"] = c4.text_input(t("City"), value=str(building.get("city") or ""), placeholder=t("e.g. Berlin"),
                                   key=f"{key_prefix}_city").strip()
    c5, c6 = st.columns(2)
    values["ownership_role"] = pick(c5, t("Your role"), OWNERSHIP_ROLES, "ownership_role")
    values["listed"] = pick(
        c6, t("Is the building heritage-protected (Denkmalschutz)?"), LISTED_OPTIONS, "listed",
        help_text=t("Protected by law because of its historic or architectural value. Most homes are not. If you don't know, choose Not sure."))
    return values


def _ask_scope_once(user: Dict, project: Dict, prefix: str) -> None:
    """
    For projects started before the start form asked this, if their description doesn't say what
    to renovate. The answer is fixed afterwards, like for every other project.
    """
    ui.section(t("What do you want to renovate?"),
               t("Your project description doesn't say. We ask this only once, so choose everything you want to change."))
    scope = _choice({"question": t("Choose all that apply"), "options": list(SCOPE_TOPICS)}, None, f"{prefix}_scope", multi=True)
    if st.button(t("Continue"), type="primary", disabled=not scope, key=f"{prefix}_scope_save"):
        save_scope(*_ctx(user, project), scope=scope, project_description=project.get("description", ""))
        st.rerun()


@st.fragment
def render_project_form(user: Dict, project: Dict) -> None:
    """All questions for this project with a single submit button."""
    questionnaires, answers = _load(user, project)
    project_id = project.get("id", "")
    prefix = f"q_{project_id}"
    saved = {tw: answers.get(tw) or {} for tw in TWINS}

    scope = _scope(questionnaires, answers, project)
    if not scope:
        with st.container(border=True):
            _ask_scope_once(user, project, prefix)
        return

    # Building data still missing is asked first, so one button submits everything.
    building = get_building_details(project, answers)
    building_values: Dict[str, Any] = {}
    if not saved["dream_twin"] and missing_fields(building):
        with st.container(border=True):
            ui.section(t("Building data"), t("All fields are required."))
            building_values = building_fields(building, f"{prefix}_building")

    # Only questions about what this project renovates
    questions = {tw: shown_questions(tw, questionnaires[tw], scope) for tw in TWINS}
    # One translation call for all AI-written texts in this form (nothing happens in English)
    tx = ai_translations(questions["now_twin"] + questions["dream_twin"])
    values: Dict[str, Dict[str, Any]] = {}
    with st.container(border=not saved["dream_twin"]):
        ui.section(t("1. How is it today?"))
        values["now_twin"] = _render_questions(questions["now_twin"], saved["now_twin"], prefix, tx)
        st.divider()
        ui.section(t("2. How should it be?"))
        values["dream_twin"] = _render_questions(questions["dream_twin"], saved["dream_twin"], prefix, tx)
        values["dream_twin"]["dream_scope"] = scope

        st.write("")
        submit, edit, _ = st.columns([0.34, 0.26, 0.4])
        submitted = submit.button(t("Update offers") if saved["dream_twin"] else t("See offers"),
                                  type="primary", use_container_width=True, key=f"{prefix}_submit")
        with edit.popover(t("Edit questions"), icon=":material/tune:", use_container_width=True):
            _question_editor(user, project, questionnaires, scope, tx)

        missing = missing_fields(building_values) if building_values else []
        if submitted and missing:
            st.error(t("Please fill in your building data at the top: {fields}.",
                       fields=", ".join(tr(m) for m in missing)))
            return
        if submitted:
            uploads = values["now_twin"].get("now_photos_upload") or []
            unreadable = [f.name for f in uploads if not is_readable_photo(f.getvalue())]
            if unreadable:
                st.error(t("We can't open {files}. Please remove it and upload another photo.",
                           files=", ".join(unreadable)))
                return
            if not uploads and not room_photos(user, project, answers):
                st.error(t("Please add at least one photo of the room under \"How is it today?\". We need it to create your offers."))
                return

    if submitted:
        email, number, name = _ctx(user, project)
        with ui.busy(t("Creating your offers...")):
            if building_values:
                save_building_details(email, number, name, building_values)
            for tw in TWINS:
                _store_uploads(questions[tw], values[tw], saved[tw], user, project)
                save_questionnaire_answers(
                    user_email=email, project_number=number, project_name=name, twin_type=tw, answers=values[tw],
                    project_id=project_id, project_desc=project.get("description", ""),
                    user_name=user.get("full_name", ""),
                )
        ui.go_to("plan")


def _question_editor(user: Dict, project: Dict, questionnaires: Dict[str, Any], scope: List[str],
                     tx: Optional[Dict[str, str]] = None) -> None:
    """Untick a question to remove it, tick it to bring it back, or add a new one."""
    key = f"qe_{project.get('id', '')}"
    with st.form(key, border=False):
        st.markdown(f"**{t('Which questions should we ask?')}**")
        st.caption(t("Untick a question to remove it."))
        removed: Dict[str, List[str]] = {}
        own: Dict[str, List[Dict]] = {}
        for tw in TWINS:
            twin = questionnaires[tw]
            related = [q for q in related_questions(tw, twin, scope) if q["id"] not in REQUIRED_IDS]
            before = set(twin.get("removed_ids") or [])
            # Questions about other work aren't listed here, so leave their state alone.
            removed[tw] = sorted(before - {q["id"] for q in related})
            own[tw] = [q for q in all_questions(tw, twin) if q.get("is_custom")]
            for q in related:
                ticked = q["id"] not in before
                if not st.checkbox(_q_label(q, tx), value=ticked, key=f"{key}_{q['id']}_{int(ticked)}"):
                    if q.get("is_custom"):
                        own[tw] = [o for o in own[tw] if o["id"] != q["id"]]
                    else:
                        removed[tw].append(q["id"])
        text = st.text_input(t("Add your own question"), placeholder=t("e.g. Can the old door frame stay?"),
                             key=f"{key}_new")
        if st.form_submit_button(t("Save questions"), type="primary"):
            if text.strip():
                own["dream_twin"].append(make_custom_question("dream_twin", text))
            save_question_setup(*_ctx(user, project), removed_ids=removed, custom_questions=own,
                                project_description=project.get("description", ""))
            st.rerun(scope="fragment")
