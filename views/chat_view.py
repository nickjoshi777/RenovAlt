# Project Chatbot View powered by Google Gemini
"""
Interactive project-wise chatbot view powered by Google Gemini.
Persists all conversational turns in JSON format within the project's dedicated directory.
Supports quick renovation suggestions and direct AI chat consulting.
"""

import hashlib
import html
import os
from concurrent.futures import ThreadPoolExecutor
import re
from typing import Dict, List, Optional
import streamlit as st
from services.chat_service import (
    load_chat_history,
    save_chat_history,
    save_voice_recording_locally,
    save_transcription_locally,
    save_attachment_locally,
    get_project_attachments_directory,
)
from services.gemini_service import (
    generate_chat_response,
    generate_chat_response_stream,
    transcribe_audio,
    clean_response_metadata,
)
from services.s3_storage_service import (
    save_voice_recording_to_s3,
    save_transcription_to_s3,
    save_attachment_to_s3,
    get_s3_attachments_prefix,
)
from services.summary_service import load_project_summary
from views.journey import JOURNEY, journey_step
from views.ui import busy, thinking_html


def format_legal_badges(text: str) -> str:
    """
    Renders [L1], [L2], [L3] classification headers into distinctive legal pills
    conforming to SRS Section 6.1 (RDG & StBerG compliance).
    """
    if not text:
        return text

    # Transform [L1 ...] into badge-l1 pill
    text = re.sub(
        r"\[\s*L1\s*[·•|-]\s*([^\]]+)\]",
        r'<div class="badge-l1">⚖️ [L1 · \1]</div>',
        text,
        flags=re.IGNORECASE,
    )
    # Transform [L2 ...] into badge-l2 pill
    text = re.sub(
        r"\[\s*L2\s*[·•|-]\s*([^\]]+)\]",
        r'<div class="badge-l2">📐 [L2 · \1]</div>',
        text,
        flags=re.IGNORECASE,
    )
    # Transform [L3 ...] into badge-l3 pill
    text = re.sub(
        r"\[\s*L3\s*[·•|-]\s*([^\]]+)\]",
        r'<div class="badge-l3">⚠️ [L3 · \1]</div>',
        text,
        flags=re.IGNORECASE,
    )
    return text


def render_chat_view():
    """Renders the project-specific conversational AI interface with side navigation."""
    user = st.session_state.get("authenticated_user")
    project = st.session_state.get("active_project")

    if not user:
        st.session_state.app_view = "auth"
        st.rerun()
        return

    if not project:
        st.session_state.app_view = "dashboard"
        st.rerun()
        return

    user_email = user.get("email", "")
    project_id = project.get("id", "")
    project_name = project.get("project_name", "Renovation Project")
    project_number = project.get("project_number", 1)
    project_desc = project.get("description", "")
    user_name = user.get("full_name", "")

    # Ensure messages are loaded
    if st.session_state.get("current_chat_messages") is None:
        turns = load_chat_history(user_email, project_number, project_name, project_id)
        st.session_state.current_chat_messages = turns

    messages = st.session_state.get("current_chat_messages", [])

    # Load project summary for phase & verification progress
    summary_key = f"summary_data_{project_id}"
    if summary_key not in st.session_state:
        st.session_state[summary_key] = load_project_summary(
            user_email=user_email,
            project_number=project_number,
            project_name=project_name,
            project_desc=project_desc,
            user_name=user_name,
            sync_from_s3=True,
        )

    _render_workspace(user, project, messages)


ASSISTANT_AVATAR = ":material/home:"

SUGGESTIONS = {
    1: ["What should I check before renovating?", "Which measures save the most energy?", "How do I measure my room?"],
    2: ["What will it cost roughly?", "Which style suits a small room?", "What can I do myself?"],
    3: ["What funding can I get?", "Do I need a permit?", "How long will the work take?"],
    4: ["What should a good quote include?", "How do I compare two offers?", "When do I apply for funding?"],
    5: ["What do I need for the tax deduction?", "What happens on the first day of work?", "How do I pay craftsmen safely?"],
}

# Workspace pages: (tab key, title, material icon, url path)
WORKSPACE_PAGES = [
    ("chat", "Assistant", ":material/chat_bubble:", "assistant"),
    ("building", "My building", ":material/home:", "building"),
    ("plan", "Renovation plan", ":material/format_list_bulleted:", "plan"),
    ("agents", "AI agents", ":material/smart_toy:", "agents"),
    ("documents", "Documents and offers", ":material/description:", "documents"),
]
# Older tab names still stored in some sessions.
LEGACY_TABS = {"summary": "plan", "before_after": "plan", "data_collection": "building"}

def _suggestions_for(user_email: str, project: Dict, messages: List[Dict], step: int) -> List[str]:
    """
    Before the first message: questions tailored to what the user wrote when creating the project.
    After that (or if they can't be generated): the general questions for the current journey step.
    """
    defaults = SUGGESTIONS.get(step, SUGGESTIONS[3])
    if messages:
        return defaults
    from services.suggestion_service import generate_starter_suggestions, load_starter_suggestions

    args = (user_email, project.get("project_number", 1), project.get("project_name", ""),
            project.get("description", ""))
    cached = load_starter_suggestions(*args)
    if cached:
        return cached
    # Projects created before tailored suggestions existed: generate once per session.
    attempted_key = f"starter_suggestions_tried_{project.get('id', '')}"
    if st.session_state.get(attempted_key):
        return defaults
    st.session_state[attempted_key] = True
    with busy("Preparing suggestions for your project..."):
        return generate_starter_suggestions(*args) or defaults


def renderers_keys():
    return [key for key, *_ in WORKSPACE_PAGES]


def _close_project():
    st.session_state.app_view = "dashboard"
    st.session_state.active_project_id = None
    st.session_state.active_project = None
    st.session_state.current_chat_messages = None


def _render_workspace(user: Dict, project: Dict, messages: List[Dict]):
    """Sidebar navigation (four workspace pages), project card, then the selected page."""
    from services.building_service import get_building_details
    from services.documents_service import load_documents
    from services.questionnaire_service import load_questionnaire_answers

    user_email = user.get("email", "")
    project_id = project.get("id", "")
    project_name = project.get("project_name", "Renovation Project")
    project_number = project.get("project_number", 1)
    project_desc = project.get("description", "")
    user_name = user.get("full_name", "")

    current = st.session_state.get("project_workspace_tab", "chat")
    current = LEGACY_TABS.get(current, current)
    if current not in renderers_keys():
        current = "chat"
    st.session_state.project_workspace_tab = current

    def _page_chat():
        st.session_state.project_workspace_tab = "chat"
        _render_chat_assistant_body(user=user, project=project, messages=messages)

    def _page_building():
        st.session_state.project_workspace_tab = "building"
        from views.building_view import render_building_view
        render_building_view(user=user, project=project)

    def _page_plan():
        st.session_state.project_workspace_tab = "plan"
        from views.plan_view import render_plan_view
        render_plan_view(user=user, project=project)

    def _page_agents():
        st.session_state.project_workspace_tab = "agents"
        from views.agents_view import render_agents_view
        render_agents_view(user=user, project=project)

    def _page_documents():
        st.session_state.project_workspace_tab = "documents"
        from views.documents_view import render_documents_view
        render_documents_view(user=user, project=project)

    renderers = {"chat": _page_chat, "building": _page_building,
                 "plan": _page_plan, "agents": _page_agents, "documents": _page_documents}
    pages = {
        key: st.Page(renderers[key], title=title, icon=icon, url_path=path, default=(current == key))
        for key, title, icon, path in WORKSPACE_PAGES
    }
    # A suggestion button elsewhere queued a chat prompt: answer it on the Assistant page.
    pending_prompt = st.session_state.pop("pending_prompt", None)
    if pending_prompt:
        st.session_state.project_workspace_tab = "chat"
        _process_user_message(
            user_message=pending_prompt,
            user_email=user_email,
            project_number=project_number,
            project_name=project_name,
            project_id=project_id,
            project_desc=project_desc,
            user_name=user_name,
            project=project,
        )
        st.switch_page(pages["chat"])

    logo_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets")
    st.logo(os.path.join(logo_dir, "logo_wordmark.svg"), size="large",
            icon_image=os.path.join(logo_dir, "logo.svg"))
    pg = st.navigation(list(pages.values()), position="sidebar")
    # A button elsewhere asked for another page (ui.go_to): the URL alone decides the page otherwise.
    goto_page = st.session_state.pop("goto_page", None)
    if goto_page in pages and pages[goto_page] != pg:
        st.switch_page(pages[goto_page])

    answers = load_questionnaire_answers(user_email, project_number, project_name, sync_from_s3=False)
    building = get_building_details(project, answers)
    st.session_state["workspace_step"] = journey_step(answers, load_documents(user_email, project_number, project_name))

    with st.sidebar:
        _render_other_projects(user, project)
        st.markdown("<div style='flex:1'></div>", unsafe_allow_html=True)
        meta_bits = [b for b in (building.get("building_type"), building.get("city"),
                                 building.get("federal_state")) if b]
        if building.get("year_built"):
            meta_bits.insert(1, f"Built {int(building['year_built'])}")
        step = st.session_state["workspace_step"]
        st.markdown(
            f"""<div class="rv-project-card">
                <div class="k">Project · step {step} of {len(JOURNEY)}</div>
                <div class="n">{html.escape(project_name)}</div>
                <div class="m">{html.escape(" · ".join(meta_bits) or JOURNEY[step - 1])}</div>
            </div>""",
            unsafe_allow_html=True,
        )
        c1, c2 = st.columns(2)
        if c1.button("All projects", key="sidebar_all_projects", use_container_width=True):
            _close_project()
            st.rerun()
        if c2.button("Log out", key="sidebar_logout", use_container_width=True):
            from state import logout
            logout()
            st.rerun()
        st.caption(f"Signed in as {user_name or user_email}")

    pg.run()


def _render_other_projects(user: Dict, project: Dict):
    """Short list of the user's other projects for quick switching."""
    try:
        from services.project_service import get_user_projects
        others = [p for p in get_user_projects(user["id"], user_email=user.get("email", ""))
                  if p.get("id") != project.get("id")][:4]
    except Exception:
        others = []
    if not others:
        return
    st.markdown('<div class="rv-side-label">Other projects</div>', unsafe_allow_html=True)
    for p in others:
        if st.button(p.get("project_name") or "Untitled", key=f"switch_proj_{p['id']}",
                     use_container_width=True, type="tertiary"):
            from state import open_project_chat
            st.session_state.project_workspace_tab = "chat"
            open_project_chat(p, user.get("email", ""))
            st.rerun()


def _render_chat_assistant_body(
    user: Dict,
    project: Dict,
    messages: List[Dict],
    is_split: bool = False,
):
    """Renders the Architectural & Renovation Consultant chat assistant interface."""
    user_email = user.get("email", "")
    project_id = project.get("id", "")
    project_name = project.get("project_name", "Renovation Project")
    project_number = project.get("project_number", 1)
    project_desc = project.get("description", "")
    user_name = user.get("full_name", "")

    from views import ui

    step = st.session_state.get("workspace_step", 1)
    ui.page_header(project_name, f"Step {step} of {len(JOURNEY)} · {JOURNEY[step - 1]}")
    # Marker: the reply streams in on this page, so the full-screen loading overlay stays off.
    st.markdown('<span class="rv-chat-page"></span>', unsafe_allow_html=True)

    chat_container = st.container()
    with chat_container:
        with st.chat_message("assistant", avatar=ASSISTANT_AVATAR):
            st.markdown(
                "Hello! I'm your renovation assistant. Tell me what you'd like to change, "
                "send me a photo of the room, or just talk to me."
            )
            if project_desc and not messages:
                st.markdown(f"You told me: *{project_desc}*")

        # Render message history strictly as conversational turns
        for turn in messages:
            if isinstance(turn, dict):
                user_text = turn.get("user", "")
                assistant_text = turn.get("assistant", "")

                if user_text:
                    with st.chat_message("user"):
                        st.markdown(user_text)
                        audio_name = turn.get("audio_file")
                        tx_name = turn.get("transcription_file")
                        if audio_name:
                            st.caption("🎙 Voice message, transcribed")

                        # Display attachments
                        turn_attachments = turn.get("attachments") or []
                        if turn_attachments:
                            st.markdown("<div style='margin-top: 6px;'></div>", unsafe_allow_html=True)
                            for att in turn_attachments:
                                fname = att.get("filename") or att.get("original_name") or "attachment"
                                fsize = att.get("size_bytes", 0)
                                size_str = f"{fsize / 1024:.1f} KB" if fsize < 1024 * 1024 else f"{fsize / (1024 * 1024):.1f} MB"
                                lpath = att.get("local_path", "")
                                mime = att.get("mime_type", "")

                                if lpath and os.path.exists(lpath) and mime.startswith("image/"):
                                    st.image(lpath, width=280, caption=fname)
                                else:
                                    st.markdown(
                                        f"""
                                        <div style="
                                            display: inline-flex;
                                            align-items: center;
                                            gap: 8px;
                                            padding: 4px 10px;
                                            background-color: #F8FAFC;
                                            border: 1px solid #E2E8F0;
                                            border-radius: 6px;
                                            font-size: 0.8rem;
                                            color: #334155;
                                            margin: 2px 4px 2px 0;
                                        ">
                                            <span>📎</span>
                                            <span style="font-weight: 600;">{fname}</span>
                                            <span style="color: #64748B; font-size: 0.74rem;">({size_str})</span>
                                        </div>
                                        """,
                                        unsafe_allow_html=True,
                                    )
                if assistant_text:
                    with st.chat_message("assistant", avatar=ASSISTANT_AVATAR):
                        clean_text = format_legal_badges(clean_response_metadata(assistant_text))
                        st.markdown(clean_text, unsafe_allow_html=True)

    # -------------------------------------------------------------
    # Suggestions + input bar (pinned to the bottom; accepts files and voice)
    # -------------------------------------------------------------
    popover_audio = None
    popover_files = None
    suggestion = st.pills(
        "Suggestions",
        _suggestions_for(user_email, project, messages, step),
        key=f"chat_suggest_{project_id}_{len(messages)}",
        label_visibility="collapsed",
    )
    st.markdown(
        '<div class="rv-disclaimer">RenovAIte is an AI assistant. Answers are orientation, '
        "not legal or tax advice.</div>",
        unsafe_allow_html=True,
    )
    if suggestion:
        _process_user_message(
            user_message=suggestion,
            user_email=user_email,
            project_number=project_number,
            project_name=project_name,
            project_id=project_id,
            project_desc=project_desc,
            user_name=user_name,
            project=project,
        )
        st.rerun()

    prompt_submission = st.chat_input(
        "Message RenovAIte...",
        accept_file="multiple",
        file_type=None,
        accept_audio=True,
        key="renovaite_chat_input_main",
    )

    # -------------------------------------------------------------
    # Collect All Attachments
    # -------------------------------------------------------------
    incoming_files = []
    if popover_files:
        incoming_files.extend(popover_files)

    if prompt_submission:
        try:
            if hasattr(prompt_submission, "files") and prompt_submission.files:
                incoming_files.extend(prompt_submission.files)
        except AttributeError:
            pass

    # Deduplicate attached files by (filename, size)
    deduped_files = []
    seen_file_keys = set()
    for f in incoming_files:
        f_name = getattr(f, "name", "")
        f_size = getattr(f, "size", 0)
        f_key = (f_name, f_size)
        if f_key not in seen_file_keys:
            seen_file_keys.add(f_key)
            deduped_files.append(f)

    # Process and upload attachments to dedicated S3 attachments/ folder
    processed_attachments = []
    if deduped_files:
        with busy("Uploading your files..."):
            for f in deduped_files:
                try:
                    f_bytes = f.read() if hasattr(f, "read") else None
                    if not f_bytes:
                        continue
                    f_name = getattr(f, "name", "attachment")
                    f_mime = getattr(f, "type", "application/octet-stream") or "application/octet-stream"

                    # 1. Save locally in dedicated attachments/ folder
                    local_path = save_attachment_locally(
                        user_email=user_email,
                        project_number=project_number,
                        project_name=project_name,
                        file_bytes=f_bytes,
                        filename=f_name,
                    )
                    saved_filename = os.path.basename(local_path)

                    # 2. Upload to Amazon S3 in dedicated attachments/ folder
                    s3_res = save_attachment_to_s3(
                        user_email=user_email,
                        project_number=project_number,
                        project_name=project_name,
                        file_bytes=f_bytes,
                        filename=saved_filename,
                        mime_type=f_mime,
                    )

                    s3_key = s3_res.get("s3_key") or f"{user_email}/{project_number}_{project_name}/attachments/{saved_filename}"

                    processed_attachments.append({
                        "filename": saved_filename,
                        "original_name": f_name,
                        "size_bytes": len(f_bytes),
                        "mime_type": f_mime,
                        "local_path": local_path,
                        "s3_key": s3_key,
                    })
                except Exception as att_err:
                    print(f"[WARN] Failed to process attachment {f}: {att_err}")

    # -------------------------------------------------------------
    # Audio Handling: Voice Popover or Chat Input Audio
    # -------------------------------------------------------------
    incoming_audio = None
    if popover_audio is not None:
        incoming_audio = popover_audio
    elif prompt_submission and getattr(prompt_submission, "audio", None):
        incoming_audio = prompt_submission.audio

    if incoming_audio is not None:
        audio_bytes = incoming_audio.read() if hasattr(incoming_audio, "read") else None
        if audio_bytes:
            audio_hash = hashlib.md5(audio_bytes).hexdigest()
            last_hash = st.session_state.get("last_processed_audio_hash")
            if audio_hash != last_hash:
                st.session_state.last_processed_audio_hash = audio_hash
                audio_mime = getattr(incoming_audio, "type", "audio/wav") or "audio/wav"

                with busy("Saving your voice message..."):
                    local_path = save_voice_recording_locally(
                        user_email=user_email,
                        project_number=project_number,
                        project_name=project_name,
                        audio_bytes=audio_bytes,
                        mime_type=audio_mime,
                    )
                    audio_filename = os.path.basename(local_path)

                    save_voice_recording_to_s3(
                        user_email=user_email,
                        project_number=project_number,
                        project_name=project_name,
                        audio_bytes=audio_bytes,
                        mime_type=audio_mime,
                        audio_filename=audio_filename,
                    )

                with busy("Transcribing your voice message..."):
                    transcribed_text, voice_problem = transcribe_audio(
                        audio_bytes=audio_bytes,
                        mime_type=audio_mime,
                    )

                if transcribed_text:
                    with busy("Saving the transcript..."):
                        local_tx_path = save_transcription_locally(
                            user_email=user_email,
                            project_number=project_number,
                            project_name=project_name,
                            transcription_text=transcribed_text,
                            audio_filename=audio_filename,
                        )
                        tx_filename = os.path.basename(local_tx_path)

                        save_transcription_to_s3(
                            user_email=user_email,
                            project_number=project_number,
                            project_name=project_name,
                            transcription_text=transcribed_text,
                            audio_filename=audio_filename,
                            transcription_filename=tx_filename,
                        )

                    _process_user_message(
                        user_message=transcribed_text,
                        user_email=user_email,
                        project_number=project_number,
                        project_name=project_name,
                        project_id=project_id,
                        project_desc=project_desc,
                        user_name=user_name,
                        project=project,
                        audio_file=audio_filename,
                        transcription_file=tx_filename,
                        attachments=processed_attachments,
                    )
                    st.rerun()
                else:
                    st.warning(voice_problem)

    # -------------------------------------------------------------
    # Text Handling: Standard Text Prompt Input + Attachments
    # -------------------------------------------------------------
    text_prompt = ""
    if prompt_submission:
        if isinstance(prompt_submission, str):
            text_prompt = prompt_submission
        elif hasattr(prompt_submission, "text") and prompt_submission.text:
            text_prompt = prompt_submission.text

    if not text_prompt.strip() and processed_attachments:
        names_str = ", ".join(f"`{a['filename']}`" for a in processed_attachments[:3])
        if len(processed_attachments) > 3:
            names_str += f" and {len(processed_attachments) - 3} more"
        text_prompt = f"Please analyze the attached project documentation: {names_str}."

    if text_prompt.strip():
        _process_user_message(
            user_message=text_prompt,
            user_email=user_email,
            project_number=project_number,
            project_name=project_name,
            project_id=project_id,
            project_desc=project_desc,
            user_name=user_name,
            project=project,
            attachments=processed_attachments,
        )
        st.rerun()


# Background project-summary updates (one worker: updates for a project stay in order).
_SUMMARY_WORKER = ThreadPoolExecutor(max_workers=1, thread_name_prefix="summary")
_SUMMARY_RESULTS: Dict[str, Dict] = {}


def _queue_summary_update(project_id: str, messages: List[Dict], user_email: str, project_number: int,
                          project_name: str, project_desc: str, user_name: str, current_summary):
    def _job():
        try:
            from services.summary_service import save_project_summary, synthesize_summary_with_ai
            base = _SUMMARY_RESULTS.get(project_id) or current_summary
            updated = synthesize_summary_with_ai(
                messages=messages, project_name=project_name, project_number=project_number,
                project_desc=project_desc, user_name=user_name, current_summary=base,
            )
            save_project_summary(user_email, project_number, project_name, updated)
            _SUMMARY_RESULTS[project_id] = updated
        except Exception as err:
            print(f"[SUMMARY] Background summary update failed: {err}")
    _SUMMARY_WORKER.submit(_job)


def _process_user_message(
    user_message: str,
    user_email: str,
    project_number: int,
    project_name: str,
    project_id: str,
    project_desc: str,
    user_name: str,
    audio_file: str = "",
    transcription_file: str = "",
    attachments: Optional[List[Dict]] = None,
    project: Optional[Dict] = None,
):
    """
    Handles retrieving latest chat history from S3 while the next question is asked,
    appending the user turn, streaming Gemini response with Pause/Stop capability,
    saving responses in JSON, and iteratively syncing to S3.
    """
    clean_msg = user_message.strip()
    if not clean_msg:
        return

    # 1. Retrieve latest chat history from S3 to formulate conversational context
    latest_history = load_chat_history(
        user_email=user_email,
        project_number=project_number,
        project_name=project_name,
        project_id=project_id,
        sync_from_s3=False,  # synced when the project was opened
    )
    messages = latest_history if latest_history is not None else []

    # 2. Append new user question turn
    current_turn = {
        "user": clean_msg,
        "assistant": "",
    }
    if audio_file:
        current_turn["audio_file"] = audio_file
    if transcription_file:
        current_turn["transcription_file"] = transcription_file
    if attachments:
        current_turn["attachments"] = attachments
    messages.append(current_turn)
    st.session_state.current_chat_messages = messages

    # Save to local JSON and sync to S3
    save_chat_history(
        user_email=user_email,
        project_number=project_number,
        project_name=project_name,
        project_id=project_id,
        conversations=messages,
        description=project_desc,
    )

    # 3. Retrieve latest project summary & dynamically enrich Digital Twin Context
    summary_key = f"summary_data_{project_id}"
    finished = _SUMMARY_RESULTS.pop(project_id, None)
    if finished:
        st.session_state[summary_key] = finished
    curr_summary = st.session_state.get(summary_key)
    if curr_summary is None:
        curr_summary = load_project_summary(
            user_email=user_email,
            project_number=project_number,
            project_name=project_name,
            project_desc=project_desc,
            user_name=user_name,
            sync_from_s3=True,
        )
        st.session_state[summary_key] = curr_summary

    param_map = {}
    if curr_summary and isinstance(curr_summary, dict):
        for p in curr_summary.get("living_parameters", []):
            if p.get("confirmed"):
                param_map[p.get("param")] = p.get("value")

    # Load questionnaire answers if available
    q_answers = {}
    try:
        from services.questionnaire_service import load_questionnaire_answers
        q_answers = load_questionnaire_answers(user_email, project_number, project_name, sync_from_s3=False) or {}
    except Exception:
        pass
    q_now = q_answers.get("now_twin", {})
    q_dream = q_answers.get("dream_twin", {})

    # Answers to project-specific and user-added questions, keyed by the question text
    # (their ids alone mean nothing to the model).
    room_details, wishes = {}, {}
    try:
        from services.question_relevance import all_questions
        from services.questionnaire_service import answers_by_question, get_or_create_project_questionnaires
        qs = get_or_create_project_questionnaires(user_email, project_number, project_name, project_desc)
        room_details = answers_by_question(all_questions("now_twin", qs.get("now_twin", {})), q_now)
        wishes = answers_by_question(all_questions("dream_twin", qs.get("dream_twin", {})), q_dream)
    except Exception as q_err:
        print(f"[CHAT] Room details notice: {q_err}")

    # Layer 4 Deterministic Engine: Compute Renovation Plan (Delta = Dream - Now).
    # Building facts (ownership role, building age) come from the same source the Plan page uses.
    # Prices come only from the three offers, so the chat never contradicts the Renovation plan page.
    plan_dict, offers = {}, {}
    try:
        from services.building_service import engine_metadata, get_building_details, missing_fields
        from services.deterministic_engine import compute_renovation_plan
        building = get_building_details(project or {}, q_answers)
        plan_obj = compute_renovation_plan(
            now_twin=q_now,
            dream_twin=q_dream,
            building_metadata={
                "project_name": project_name,
                "project_desc": project_desc,
                "user_name": user_name,
                **engine_metadata(building),
            },
        )
        plan_dict = plan_obj.model_dump(include={"bill_of_quantities", "execution_sequence"})
        from services.offer_images_service import room_photos
        chat_user = {"email": user_email, "full_name": user_name}
        # Same conditions as the Renovation plan page
        if q_dream and not missing_fields(building) and room_photos(chat_user, project or {}, q_answers):
            from services.plan_service import build_offers, offers_for_chat
            offers = offers_for_chat(build_offers(q_now, q_dream, building, project_name, project_desc))
    except Exception as plan_err:
        print(f"[CHAT] Plan computation notice: {plan_err}")

    project_context = {
        "project_id": project_id,
        "project_number": project_number,
        "project_name": project_name,
        "client_name": user_name or "Homeowner",
        "user_email": user_email,
        "scope_summary": project_desc or "Residential Renovation & Bedroom Modernization",
        "now_twin": {
            "building_context": "Residential Building in Germany",
            "room": param_map.get("Room Scope", param_map.get("Room Type", project_name)),
            "existing_condition": "Pre-renovation baseline state",
            "measured_parameters": {
                "effective_floor_area": q_now.get("now_floor_area", param_map.get("Effective Floor Area", "Unconfirmed")),
                "ceiling_height_m": q_now.get("now_ceiling_height", param_map.get("Ceiling Height", None)),
                "room_shape": q_now.get("now_room_shape", None),
                "subfloor_substrate": q_now.get("now_subfloor_type", param_map.get("Subfloor Substrate", "Under Evaluation")),
                "floor_covering": q_now.get("now_floor_covering", None),
                "wall_finish": q_now.get("now_wall_finish", None),
                "windows_glazing": q_now.get("now_window_glazing", None),
                "heating_system": q_now.get("now_heating_system", param_map.get("Underfloor Heating", "Checking")),
            },
            "survey_answers": q_now,
            "room_details_by_question": room_details,
        },
        "dream_twin": {
            "target_vision": project_name,
            "planned_modernization": project_desc or "Comprehensive renovation",
            "verified_specifications": param_map,
            "target_design_style": q_dream.get("dream_design_style"),
            "color_palette": q_dream.get("dream_color_palette"),
            "flooring_choice": q_dream.get("dream_flooring_choice"),
            "wall_coating": q_dream.get("dream_wall_coating"),
            "furniture_zones": q_dream.get("dream_furniture_layout", []),
            "lighting_concept": q_dream.get("dream_lighting_concept"),
            "window_goal": q_dream.get("dream_window_shading_goal"),
            "budget_scope": q_dream.get("dream_budget_scope"),
            "design_answers": q_dream,
            "wishes_by_question": wishes,
            "status": "In Planning / Advisory",
        },
        "renovation_plan_delta": plan_dict,
        "renovation_offers": offers or "Not available yet: the user still has to answer the questions, complete the building data and add a room photo on My building.",
        "guardrails": {
            "must_keep_elements": [],
            "budget_limit_eur": None,
            "site_restrictions": ["German GEG/DIN standards compliance", "Standard quiet hours (Ruhezeiten)"],
        },
    }

    st.session_state.is_generating = True
    st.session_state.stop_generation = False

    def should_stop():
        return bool(st.session_state.get("stop_generation", False))

    with st.chat_message("assistant", avatar=ASSISTANT_AVATAR):
        message_placeholder = st.empty()
        message_placeholder.markdown(thinking_html(), unsafe_allow_html=True)
        full_reply = ""
        try:
            for chunk in generate_chat_response_stream(
                messages=messages,
                project_name=project_name,
                project_description=project_desc,
                user_name=user_name,
                project_context=project_context,
                summary_data=curr_summary,
                stop_check=should_stop,
            ):
                if should_stop():
                    full_reply += "\n\n*(AI generation halted by user)*"
                    break
                full_reply += chunk
                cleaned_preview = format_legal_badges(clean_response_metadata(full_reply))
                message_placeholder.markdown(cleaned_preview + " ▌", unsafe_allow_html=True)
            cleaned_final = format_legal_badges(clean_response_metadata(full_reply))
            message_placeholder.markdown(cleaned_final, unsafe_allow_html=True)
        except Exception:
            full_reply = generate_chat_response(
                messages=messages,
                project_name=project_name,
                project_description=project_desc,
                user_name=user_name,
                project_context=project_context,
                summary_data=curr_summary,
            )
            cleaned_final = format_legal_badges(clean_response_metadata(full_reply))
            message_placeholder.markdown(cleaned_final, unsafe_allow_html=True)
        finally:
            st.session_state.is_generating = False

    # 4. Update turn with assistant response
    current_turn["assistant"] = clean_response_metadata(full_reply)
    st.session_state.current_chat_messages = messages

    # 5. Save chat responses in local JSON and iteratively update in S3
    save_chat_history(
        user_email=user_email,
        project_number=project_number,
        project_name=project_name,
        project_id=project_id,
        conversations=messages,
        description=project_desc,
    )

    # 6. Update the project summary in the background (a second Gemini call).
    #    The user doesn't wait for it; the next message picks up the result.
    _queue_summary_update(
        project_id=project_id,
        messages=[dict(t) for t in messages],
        user_email=user_email,
        project_number=project_number,
        project_name=project_name,
        project_desc=project_desc,
        user_name=user_name,
        current_summary=st.session_state.get(f"summary_data_{project_id}"),
    )
