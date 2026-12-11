# Chat Storage Service
"""
Service managing project-wise chatbot conversation history stored in JSON format.
Strictly structures conversations in JSON format using user / assistant turns:
[
  {
    "user": "User message here",
    "assistant": "Assistant response here"
  }
]

Organizes repository storage so that:
- Each user has a separate directory: data/users/<user_email>/
- Each project has an individual subdirectory: <current_project_number>_<project_name>/
- Chat history is stored in JSON format within its respective directory: chat_history.json
"""

import hashlib
import json
import os
import re
import shutil
import uuid
from datetime import datetime, timezone
from typing import Dict, List, Optional

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_USERS_DIR = os.path.join(BASE_DIR, "data", "users")


def sanitize_folder_name(name: str) -> str:
    """Sanitizes project name for safe, clean cross-platform directory paths."""
    clean = re.sub(r'[/\\?%*:|"<> ]', '_', name.strip())
    clean = re.sub(r'_+', '_', clean).strip('_')
    return clean or "project"


def sanitize_email_dir(email: str) -> str:
    """Sanitizes user email for the user's root directory name."""
    clean = email.strip().lower()
    return clean or "unknown_user"


def get_user_directory(user_email: str) -> str:
    """Returns the dedicated root directory path for a specific user: data/users/<Email id>/."""
    clean_email = sanitize_email_dir(user_email)
    user_dir = os.path.join(DATA_USERS_DIR, clean_email)
    os.makedirs(user_dir, exist_ok=True)
    return user_dir


def get_project_directory(user_email: str, project_number: int, project_name: str) -> str:
    """
    Returns the individual project subdirectory path:
    data/users/<Email id>/<current_project_number>_<project_name>/
    """
    user_dir = get_user_directory(user_email)
    num = max(1, int(project_number or 1))
    clean_name = sanitize_folder_name(project_name)
    folder_name = f"{num}_{clean_name}"
    project_dir = os.path.join(user_dir, folder_name)
    # macOS and Windows treat "1_Bedroom" and "1_BedRoom" as one folder. They are different
    # projects, so the one that came second gets its own folder.
    if os.path.isdir(project_dir) and folder_name not in os.listdir(user_dir):
        suffix = hashlib.sha256(folder_name.encode("utf-8")).hexdigest()[:6]
        project_dir = os.path.join(user_dir, f"{folder_name}_{suffix}")
    os.makedirs(project_dir, exist_ok=True)
    return project_dir


def get_chat_history_path(user_email: str, project_number: int, project_name: str) -> str:
    """Returns the absolute file path for a project's chat_history.json."""
    project_dir = get_project_directory(user_email, project_number, project_name)
    return os.path.join(project_dir, "chat_history.json")


def get_project_info_path(user_email: str, project_number: int, project_name: str) -> str:
    """Returns the absolute file path for a project's project_info.json."""
    project_dir = get_project_directory(user_email, project_number, project_name)
    return os.path.join(project_dir, "project_info.json")


def get_project_summary_path(user_email: str, project_number: int, project_name: str) -> str:
    """Returns the absolute file path for a project's project_summary.json."""
    project_dir = get_project_directory(user_email, project_number, project_name)
    return os.path.join(project_dir, "project_summary.json")


def get_project_questionnaires_path(user_email: str, project_number: int, project_name: str) -> str:
    """Returns the absolute file path for a project's questionnaires.json."""
    project_dir = get_project_directory(user_email, project_number, project_name)
    return os.path.join(project_dir, "questionnaires.json")


def get_project_questionnaire_answers_path(user_email: str, project_number: int, project_name: str) -> str:
    """Returns the absolute file path for a project's questionnaire_answers.json."""
    project_dir = get_project_directory(user_email, project_number, project_name)
    return os.path.join(project_dir, "questionnaire_answers.json")


def init_project_chat(
    user_email: str,
    project_number: int,
    project_name: str,
    project_id: str = "",
    description: str = "",
) -> str:
    """
    Initializes a project directory and its canonical chat_history.json file.
    Creates an empty conversation history list [].
    """
    history_path = get_chat_history_path(user_email, project_number, project_name)
    info_path = get_project_info_path(user_email, project_number, project_name)
    now_iso = datetime.now(timezone.utc).isoformat()

    if not os.path.exists(history_path):
        with open(history_path, "w", encoding="utf-8") as f:
            json.dump([], f, indent=2, ensure_ascii=False)

    if not os.path.exists(info_path):
        info_data = {
            "project_id": project_id,
            "project_number": project_number,
            "project_name": project_name,
            "description": description,
            "user_email": user_email,
            "created_at": now_iso,
            "updated_at": now_iso,
        }
        with open(info_path, "w", encoding="utf-8") as f:
            json.dump(info_data, f, indent=2, ensure_ascii=False)

    # Immediately reflect new project in S3 bucket (chat-history-manager)
    try:
        from services.s3_storage_service import sync_new_project_to_s3
        sync_new_project_to_s3(
            user_email=user_email,
            project_number=project_number,
            project_name=project_name,
            project_id=project_id,
            description=description,
            created_at=now_iso,
        )
    except Exception:
        pass

    return history_path


def load_chat_history(
    user_email: str,
    project_number: int,
    project_name: str,
    project_id: str = "",
    sync_from_s3: bool = True,
) -> List[Dict[str, str]]:
    """
    Loads conversation history from chat_history.json.
    Optionally retrieves the latest version from AWS S3 first to ensure cloud consistency.
    Performs smart bidirectional synchronization: never overwrites existing local history
    with an empty S3 state, and uploads local history to S3 if cloud is behind.
    Returns a list of conversation turns, formatted as:
    [
      {
        "user": "...",
        "assistant": "..."
      }
    ]
    """
    # 1. Local read
    history_path = get_chat_history_path(user_email, project_number, project_name)
    local_turns: List[Dict[str, str]] = []
    if os.path.exists(history_path):
        try:
            with open(history_path, "r", encoding="utf-8") as f:
                data = json.load(f)

            if isinstance(data, list):
                for item in data:
                    if isinstance(item, dict):
                        t = {
                            "user": item.get("user", ""),
                            "assistant": item.get("assistant", ""),
                        }
                        if item.get("audio_file"):
                            t["audio_file"] = item.get("audio_file")
                        if item.get("transcription_file"):
                            t["transcription_file"] = item.get("transcription_file")
                        if item.get("attachments"):
                            t["attachments"] = item.get("attachments")
                        local_turns.append(t)
            elif isinstance(data, dict):
                raw_msgs = data.get("messages", [])
                current_turn = {}
                for m in raw_msgs:
                    role = m.get("role", "")
                    content = m.get("content", "")
                    if role == "user":
                        if "user" in current_turn:
                            local_turns.append(current_turn)
                            current_turn = {}
                        current_turn["user"] = content
                        current_turn["assistant"] = ""
                        if m.get("audio_file"):
                            current_turn["audio_file"] = m.get("audio_file")
                        if m.get("transcription_file"):
                            current_turn["transcription_file"] = m.get("transcription_file")
                        if m.get("attachments"):
                            current_turn["attachments"] = m.get("attachments")
                    elif role == "assistant":
                        if "user" in current_turn:
                            current_turn["assistant"] = content
                            local_turns.append(current_turn)
                            current_turn = {}
                        else:
                            local_turns.append({"user": "", "assistant": content})
                if current_turn:
                    local_turns.append(current_turn)
        except Exception:
            local_turns = []

    # 2. Synchronize with AWS S3 if enabled
    if sync_from_s3:
        try:
            from services.s3_storage_service import fetch_chat_from_s3, sync_chat_to_s3
            s3_turns = fetch_chat_from_s3(user_email, project_number, project_name)
            if s3_turns is not None:
                if len(s3_turns) > len(local_turns):
                    # S3 has more recent history -> update local
                    with open(history_path, "w", encoding="utf-8") as f:
                        json.dump(s3_turns, f, indent=2, ensure_ascii=False)
                    return s3_turns
                elif len(local_turns) > len(s3_turns):
                    # Local has more history -> push to S3
                    sync_chat_to_s3(
                        user_email=user_email,
                        project_number=project_number,
                        project_name=project_name,
                        conversations=local_turns,
                    )
                    return local_turns
                elif s3_turns:
                    return s3_turns
        except Exception as exc:
            print(f"[WARN] Error syncing chat with AWS S3: {exc}")

    return local_turns


def save_chat_history(
    user_email: str,
    project_number: int,
    project_name: str,
    project_id: str = "",
    conversations: Optional[List[Dict]] = None,
    description: str = "",
    messages: Optional[List[Dict]] = None,
) -> str:
    """
    Persists conversation history into chat_history.json in the exact format:
    [
      {
        "user": "...",
        "assistant": "..."
      }
    ]
    Also keeps project_info.json metadata updated.
    """
    history_path = get_chat_history_path(user_email, project_number, project_name)
    info_path = get_project_info_path(user_email, project_number, project_name)
    now_iso = datetime.now(timezone.utc).isoformat()

    source_items = conversations if conversations is not None else (messages or [])

    # Normalize format strictly to [{"user": "...", "assistant": "..."}, ...]
    formatted_turns: List[Dict[str, str]] = []
    current_turn: Dict[str, str] = {}

    for item in source_items:
        if not isinstance(item, dict):
            continue
        # Direct turn format
        if "user" in item or "assistant" in item:
            t = {
                "user": str(item.get("user", "") or ""),
                "assistant": str(item.get("assistant", "") or ""),
            }
            if item.get("audio_file"):
                t["audio_file"] = str(item.get("audio_file"))
            if item.get("transcription_file"):
                t["transcription_file"] = str(item.get("transcription_file"))
            if item.get("attachments"):
                t["attachments"] = item.get("attachments")
            formatted_turns.append(t)
        # Legacy role/content format
        elif "role" in item:
            role = item.get("role", "")
            content = str(item.get("content", "") or "")
            if role == "user":
                if "user" in current_turn:
                    formatted_turns.append(current_turn)
                    current_turn = {}
                current_turn["user"] = content
                current_turn["assistant"] = ""
            elif role == "assistant":
                if "user" in current_turn:
                    current_turn["assistant"] = content
                    formatted_turns.append(current_turn)
                    current_turn = {}
                else:
                    formatted_turns.append({"user": "", "assistant": content})

    if current_turn:
        formatted_turns.append(current_turn)

    # 1. Save chat_history.json
    with open(history_path, "w", encoding="utf-8") as f:
        json.dump(formatted_turns, f, indent=2, ensure_ascii=False)

    # 2. Update project_info.json
    existing_info = {}
    if os.path.exists(info_path):
        try:
            with open(info_path, "r", encoding="utf-8") as f:
                existing_info = json.load(f)
        except Exception:
            existing_info = {}

    created_at = existing_info.get("created_at") or now_iso
    desc = description or existing_info.get("description", "")
    p_id = project_id or existing_info.get("project_id", "")

    info_payload = {
        "project_id": p_id,
        "project_number": project_number,
        "project_name": project_name,
        "description": desc,
        "user_email": user_email,
        "created_at": created_at,
        "updated_at": now_iso,
        "total_conversations": len(formatted_turns),
    }

    with open(info_path, "w", encoding="utf-8") as f:
        json.dump(info_payload, f, indent=2, ensure_ascii=False)

    # 3. Synchronize to AWS S3 (saves JSON locally, and then in S3)
    try:
        from services.s3_storage_service import sync_chat_to_s3
        sync_chat_to_s3(
            user_email=user_email,
            project_number=project_number,
            project_name=project_name,
            conversations=formatted_turns,
            project_info=info_payload,
        )
    except Exception as exc:
        print(f"[WARN] Error in save_chat_history AWS S3 sync: {exc}")

    return history_path


def append_chat_message(
    user_email: str,
    project_number: int,
    project_name: str,
    project_id: str = "",
    user_message: str = "",
    assistant_response: str = "",
    description: str = "",
) -> Dict[str, str]:
    """
    Appends a conversational turn strictly in {"user": "...", "assistant": "..."} format
    and updates chat_history.json and project_info.json.
    """
    turns = load_chat_history(user_email, project_number, project_name, project_id)
    turn = {
        "user": user_message.strip(),
        "assistant": assistant_response.strip(),
    }
    turns.append(turn)
    save_chat_history(
        user_email=user_email,
        project_number=project_number,
        project_name=project_name,
        project_id=project_id,
        conversations=turns,
        description=description,
    )
    return turn


def clear_chat_history(
    user_email: str,
    project_number: int,
    project_name: str,
    project_id: str,
) -> bool:
    """Clears all conversation turns in chat_history.json."""
    save_chat_history(user_email, project_number, project_name, project_id, conversations=[])
    return True


def get_project_message_count(user_email: str, project_number: int, project_name: str) -> int:
    """Returns the total number of dialogue exchanges in chat_history.json."""
    try:
        history_path = get_chat_history_path(user_email, project_number, project_name)
        if os.path.exists(history_path):
            with open(history_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, list):
                    return len(data)
                elif isinstance(data, dict):
                    return len(data.get("messages", []))
    except Exception:
        pass
    return 0


def delete_project_chat_directory(user_email: str, project_number: int, project_name: str) -> bool:
    """Deletes the project subdirectory and all enclosed chat JSON files locally and in S3."""
    # Delete from S3
    try:
        from services.s3_storage_service import delete_project_chat_from_s3
        delete_project_chat_from_s3(user_email, project_number, project_name)
    except Exception:
        pass

    try:
        project_dir = get_project_directory(user_email, project_number, project_name)
        if os.path.exists(project_dir):
            shutil.rmtree(project_dir, ignore_errors=True)
            return True
    except Exception:
        pass
    return False


def save_voice_recording_locally(
    user_email: str,
    project_number: int,
    project_name: str,
    audio_bytes: bytes,
    mime_type: str = "audio/wav",
    audio_filename: Optional[str] = None,
) -> str:
    """
    Saves the user's voice prompt recording file locally in the project's folder:
    data/users/<user_email>/<project_number>_<project_name>/audio_<n>.<ext>
    """
    project_dir = get_project_directory(user_email, project_number, project_name)

    clean_mime = (mime_type or "audio/wav").split(";")[0].strip().lower()
    ext = ".wav"
    if "mp3" in clean_mime or "mpeg" in clean_mime:
        ext = ".mp3"
    elif "webm" in clean_mime:
        ext = ".webm"
    elif "ogg" in clean_mime:
        ext = ".ogg"
    elif "m4a" in clean_mime or "mp4" in clean_mime:
        ext = ".m4a"
    elif "aac" in clean_mime:
        ext = ".aac"

    if not audio_filename:
        existing = [f for f in os.listdir(project_dir) if f.startswith("audio_")]
        next_num = len(existing) + 1
        audio_filename = f"audio_{next_num}{ext}"

    local_path = os.path.join(project_dir, audio_filename)
    with open(local_path, "wb") as f:
        f.write(audio_bytes)

    return local_path


def save_transcription_locally(
    user_email: str,
    project_number: int,
    project_name: str,
    transcription_text: str,
    audio_filename: str = "",
    transcription_filename: Optional[str] = None,
) -> str:
    """
    Saves speech-to-text transcription locally in the project directory as transcription_<n>.json.
    Returns the absolute path to the local transcription JSON file.
    """
    project_dir = get_project_directory(user_email, project_number, project_name)

    if not transcription_filename:
        match = re.search(r"audio_(\d+)", audio_filename)
        if match:
            num = match.group(1)
            transcription_filename = f"transcription_{num}.json"
        else:
            existing = [f for f in os.listdir(project_dir) if f.startswith("transcription_") and f.endswith(".json")]
            next_num = len(existing) + 1
            transcription_filename = f"transcription_{next_num}.json"

    local_path = os.path.join(project_dir, transcription_filename)
    now_iso = datetime.now(timezone.utc).isoformat()
    data = {
        "audio_file": audio_filename,
        "transcription": transcription_text,
        "transcribed_text": transcription_text,
        "user_email": user_email,
        "project_number": project_number,
        "project_name": project_name,
        "created_at": now_iso,
    }
    with open(local_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

    return local_path


def get_project_attachments_directory(user_email: str, project_number: int, project_name: str) -> str:
    """
    Returns and creates the dedicated attachments directory for the project:
    data/users/<Email id>/<current_project_number>_<project_name>/attachments/
    """
    project_dir = get_project_directory(user_email, project_number, project_name)
    attach_dir = os.path.join(project_dir, "attachments")
    os.makedirs(attach_dir, exist_ok=True)
    return attach_dir


def save_attachment_locally(
    user_email: str,
    project_number: int,
    project_name: str,
    file_bytes: bytes,
    filename: str,
) -> str:
    """
    Saves an uploaded attachment locally in the project's dedicated attachments/ folder:
    data/users/<Email id>/<current_project_number>_<project_name>/attachments/<filename>
    """
    attach_dir = get_project_attachments_directory(user_email, project_number, project_name)
    raw_name = os.path.basename(filename).strip()
    safe_name = re.sub(r'[/\\?%*:|"<> ]', '_', raw_name)
    if not safe_name:
        safe_name = f"attachment_{uuid.uuid4().hex[:8]}"

    file_path = os.path.join(attach_dir, safe_name)
    if os.path.exists(file_path):
        base, ext = os.path.splitext(safe_name)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        safe_name = f"{base}_{timestamp}{ext}"
        file_path = os.path.join(attach_dir, safe_name)

    with open(file_path, "wb") as f:
        f.write(file_bytes)

    return file_path
