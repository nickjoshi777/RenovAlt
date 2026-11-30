# Project management service associating renovation digital twins & chats with user accounts
"""
Service managing creation, retrieval, and deletion of bedroom renovation projects
associated strictly with the authenticated user.
Maintains sequential project numbering and project-wise chat history directories.
"""

import time
import os
import json
import uuid
from datetime import datetime, timezone
from typing import Dict, List, Optional
from services.database import get_connection
from services.chat_service import (
    init_project_chat,
    get_project_directory,
    get_project_message_count,
    delete_project_chat_directory,
)


PROJECT_SYNC_SECONDS = 120
_LAST_PROJECT_SYNC: Dict[str, float] = {}


def get_user_next_project_number(user_id: str, user_email: str = "") -> int:
    """
    Returns the next sequential project number for the given user (1, 2, 3...).
    Ensures submissions are ordered cleanly per user account.
    """
    if user_email:
        try:
            sync_user_projects_from_s3(user_id, user_email)
        except Exception:
            pass

    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT COALESCE(MAX(project_number), 0) + 1 AS next_num FROM projects WHERE user_id = ?;",
            (user_id,),
        )
        row = cur.fetchone()
        return int(row["next_num"]) if row and row["next_num"] else 1
    finally:
        conn.close()


def create_project(
    user_id: str,
    project_name: str = "",
    description: str = "",
    user_email: str = "",
    payload: Optional[Dict] = None,
    project_number: Optional[int] = None,
    storage_status: str = "active",
    storage_path: str = "",
    submitted_at: str = "",
    image_metadata: Optional[List[Dict]] = None,
    s3_bucket: str = "",
    s3_key_prefix: str = "",
    s3_json_key: str = "",
    s3_sync_status: str = "pending",
    s3_synced_at: str = "",
    **kwargs,
) -> Dict:
    """
    Creates a new renovation project record linked to user_id.
    Accepts direct name/description parameters OR structured 23-field wizard payload.
    Initializes its dedicated chat directory and chat_history.json.
    Immediately persists project to AWS S3.
    Returns the created project record.
    """
    # Extract details from payload if provided
    if payload and isinstance(payload, dict):
        p_rec = payload.get("project_record", {})
        p_meta = p_rec.get("project_metadata", {})
        p_spatial = p_rec.get("spatial_identification", {})
        p_user = payload.get("user_profile", {})
        if not project_name:
            project_name = p_meta.get("project_name") or p_spatial.get("room_name") or ""
        if not description:
            description = p_rec.get("project_guardrails", {}).get("general_notes") or ""
        if not user_email:
            user_email = p_user.get("email") or ""

    # Resolve email if not provided
    if not user_email:
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute("SELECT email FROM users WHERE id = ?;", (user_id,))
            u_row = cur.fetchone()
            if u_row:
                user_email = u_row["email"]
        finally:
            conn.close()

    project_id = str(uuid.uuid4())
    now_iso = datetime.now(timezone.utc).isoformat()
    if project_number is None or project_number <= 0:
        project_number = get_user_next_project_number(user_id, user_email=user_email)

    p_name = project_name.strip() or f"Project {project_number}"
    p_desc = description.strip()

    # Initialize individual project chat directory: data/users/<email>/<project_number>_<project_name>/
    project_dir = storage_path or get_project_directory(user_email, project_number, p_name)
    chat_file = init_project_chat(
        user_email=user_email,
        project_number=project_number,
        project_name=p_name,
        project_id=project_id,
        description=p_desc,
    )

    # Immediately reflect new project in S3 bucket (chat-history-manager)
    try:
        from services.s3_storage_service import sync_new_project_to_s3
        sync_new_project_to_s3(
            user_email=user_email,
            project_number=project_number,
            project_name=p_name,
            project_id=project_id,
            description=p_desc,
            user_id=user_id,
            created_at=now_iso,
        )
    except Exception as s3_err:
        print(f"[WARN] S3 project creation sync failed: {s3_err}")

    payload_json = json.dumps(payload or {}, ensure_ascii=False)

    conn = get_connection()
    try:
        with conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO projects (
                    id, user_id, project_number, project_name, description,
                    chat_history_path, payload_json, storage_status, storage_path,
                    created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?);
                """,
                (
                    project_id,
                    user_id,
                    project_number,
                    p_name,
                    p_desc,
                    chat_file,
                    payload_json,
                    project_dir,
                    now_iso,
                    now_iso,
                ),
            )
        return {
            "id": project_id,
            "user_id": user_id,
            "project_number": project_number,
            "project_name": p_name,
            "description": p_desc,
            "chat_history_path": chat_file,
            "storage_path": project_dir,
            "message_count": 0,
            "created_at": now_iso,
            "updated_at": now_iso,
        }
    finally:
        conn.close()


def update_project(
    project_id: str,
    user_id: str,
    payload: Dict,
    image_metadata: Optional[List[Dict]] = None,
    s3_bucket: Optional[str] = None,
    s3_key_prefix: Optional[str] = None,
    s3_json_key: Optional[str] = None,
    s3_sync_status: Optional[str] = None,
    s3_synced_at: Optional[str] = None,
    **kwargs,
) -> Optional[Dict]:
    """
    Updates an existing renovation project record for user_id.
    Reflects updated project metadata, room name, location, structured payload, and S3 status.
    """
    now_iso = datetime.now(timezone.utc).isoformat()
    project_metadata = payload.get("project_record", {}).get("project_metadata", {})
    spatial = payload.get("project_record", {}).get("spatial_identification", {})

    project_name = project_metadata.get("project_name") or "Untitled Bedroom Modernization"
    payload_json = json.dumps(payload, ensure_ascii=False)

    conn = get_connection()
    try:
        with conn:
            conn.execute(
                """
                UPDATE projects
                SET project_name = ?, payload_json = ?, updated_at = ?
                WHERE id = ? AND user_id = ?;
                """,
                (project_name, payload_json, now_iso, project_id, user_id),
            )
        return get_project_by_id(project_id, user_id)
    finally:
        conn.close()


def sync_user_projects_from_s3(user_id: str, user_email: str = "") -> List[Dict]:
    """
    Synchronizes all projects belonging to the user from AWS S3 cloud storage
    into local SQLite and project directories.
    Guarantees that all created projects in S3 remain visible in Streamlit across logins/sessions.
    """
    if not user_email and user_id:
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute("SELECT email FROM users WHERE id = ?;", (user_id,))
            u_row = cur.fetchone()
            if u_row:
                user_email = u_row["email"]
        finally:
            conn.close()

    if not user_email:
        return []

    from services.s3_storage_service import (
        get_aws_config,
        list_user_projects_from_s3,
        get_s3_object,
        get_s3_chat_key,
    )
    from services.chat_service import (
        get_project_directory,
        get_chat_history_path,
        get_project_info_path,
    )

    cfg = get_aws_config()
    if not cfg.get("is_configured"):
        return []

    try:
        s3_projects = list_user_projects_from_s3(user_email)
        bucket = cfg.get("bucket_name")

        conn = get_connection()
        try:
            with conn:
                s3_project_ids = set()
                for p in s3_projects:
                    p_id = p.get("project_id") or str(uuid.uuid4())
                    s3_project_ids.add(p_id)
                    p_num = int(p.get("project_number") or 1)
                    p_name = p.get("project_name") or f"Project {p_num}"
                    p_desc = p.get("description") or ""
                    c_at = p.get("created_at") or datetime.now(timezone.utc).isoformat()
                    u_at = p.get("updated_at") or c_at

                    # Ensure local project folder & attachments folder exist
                    proj_dir = get_project_directory(user_email, p_num, p_name)
                    chat_path = get_chat_history_path(user_email, p_num, p_name)
                    info_path = get_project_info_path(user_email, p_num, p_name)
                    attach_dir = os.path.join(proj_dir, "attachments")
                    os.makedirs(attach_dir, exist_ok=True)

                    # Save project_info.json locally
                    if not os.path.exists(info_path):
                        with open(info_path, "w", encoding="utf-8") as f:
                            json.dump(p, f, indent=2, ensure_ascii=False)

                    # Pull chat_history.json from S3 if missing locally or empty
                    if not os.path.exists(chat_path) or os.path.getsize(chat_path) <= 2:
                        chat_key = get_s3_chat_key(user_email, p_num, p_name)
                        chat_raw = get_s3_object(bucket, chat_key)
                        if chat_raw:
                            with open(chat_path, "wb") as f:
                                f.write(chat_raw)
                        elif not os.path.exists(chat_path):
                            with open(chat_path, "w", encoding="utf-8") as f:
                                json.dump([], f, indent=2, ensure_ascii=False)

                    # Pull project_summary.json from S3 if missing locally
                    summary_path = os.path.join(proj_dir, "project_summary.json")
                    if not os.path.exists(summary_path):
                        clean_em = user_email.strip().lower()
                        clean_nm = re.sub(r'[/\\?%*:|"<> ]', '_', p_name.strip()).strip('_')
                        summary_key = f"{clean_em}/{p_num}_{clean_nm}/project_summary.json"
                        sum_raw = get_s3_object(bucket, summary_key)
                        if sum_raw:
                            with open(summary_path, "wb") as f:
                                f.write(sum_raw)

                    payload_str = json.dumps(p, ensure_ascii=False)
                    # Insert or update in SQLite
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO projects (
                            id, user_id, project_number, project_name, description,
                            payload_json, chat_history_path, storage_path, storage_status, created_at, updated_at
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?);
                        """,
                        (p_id, user_id, p_num, p_name, p_desc, payload_str, chat_path, proj_dir, c_at, u_at),
                    )

                # Purge local SQLite projects that were explicitly deleted from S3
                if s3_projects is not None:
                    cursor = conn.cursor()
                    cursor.execute("SELECT id FROM projects WHERE user_id = ?;", (user_id,))
                    local_p_rows = cursor.fetchall()
                    for lp in local_p_rows:
                        if lp["id"] not in s3_project_ids:
                            print(f"[PROJECT SYNC] Purging local project {lp['id']} (deleted from S3).")
                            cursor.execute("DELETE FROM projects WHERE id = ?;", (lp["id"],))

        finally:
            conn.close()

        return s3_projects
    except Exception as exc:
        print(f"[PROJECT SYNC] Error syncing projects from S3: {exc}")
        return []


def get_user_projects(user_id: str, user_email: str = "") -> List[Dict]:
    """
    Returns all projects belonging to the specified user, ordered by project_number DESC.
    First synchronizes from AWS S3 so all cloud-persisted projects appear in the interface.
    Includes active message count from project chat history.
    """
    # 1. Synchronize from AWS S3 so cloud projects are visible, at most every
    #    PROJECT_SYNC_SECONDS per user (each sync is several S3 round trips).
    #    Projects created or deleted here go to SQLite directly, so they show at once.
    sync_key = user_id or user_email
    if time.time() - _LAST_PROJECT_SYNC.get(sync_key, 0.0) > PROJECT_SYNC_SECONDS:
        _LAST_PROJECT_SYNC[sync_key] = time.time()
        try:
            sync_user_projects_from_s3(user_id, user_email)
        except Exception as exc:
            print(f"[WARN] S3 project sync during get_user_projects: {exc}")

    # 2. Query SQLite
    conn = get_connection()
    try:
        # Resolve email if not passed
        if not user_email:
            cur = conn.cursor()
            cur.execute("SELECT email FROM users WHERE id = ?;", (user_id,))
            u_row = cur.fetchone()
            if u_row:
                user_email = u_row["email"]

        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT id, user_id, project_number, project_name, description,
                   chat_history_path, room_name, city, postal_code,
                   payload_json, storage_status, storage_path,
                   s3_bucket, s3_key_prefix, s3_json_key, s3_sync_status,
                   created_at, updated_at
            FROM projects
            WHERE user_id = ?
            ORDER BY COALESCE(project_number, 0) DESC, created_at DESC;
            """,
            (user_id,),
        )
        rows = cursor.fetchall()
        projects = []
        for r in rows:
            p_num = r["project_number"] or 1
            p_name = r["project_name"]
            msg_count = get_project_message_count(user_email, p_num, p_name)

            p_load = {}
            if r["payload_json"]:
                try:
                    p_load = json.loads(r["payload_json"])
                except Exception:
                    p_load = {}

            projects.append(
                {
                    "id": r["id"],
                    "user_id": r["user_id"],
                    "project_number": p_num,
                    "project_name": p_name,
                    "description": r["description"] or "",
                    "chat_history_path": r["chat_history_path"] or "",
                    "room_name": r["room_name"] or "",
                    "city": r["city"] or "",
                    "postal_code": r["postal_code"] or "",
                    "payload": p_load,
                    "payload_json": r["payload_json"] or "{}",
                    "storage_status": r["storage_status"] or "active",
                    "storage_path": r["storage_path"] or "",
                    "s3_bucket": r["s3_bucket"] or "",
                    "s3_key_prefix": r["s3_key_prefix"] or "",
                    "s3_json_key": r["s3_json_key"] or "",
                    "s3_sync_status": r["s3_sync_status"] or "pending",
                    "message_count": msg_count,
                    "created_at": r["created_at"],
                    "updated_at": r["updated_at"],
                }
            )
        return projects
    finally:
        conn.close()


def get_project_by_id(project_id: str, user_id: str, user_email: str = "") -> Optional[Dict]:
    """
    Fetches a specific project by ID, strictly gated by user_id.
    Synchronizes from S3 if missing locally.
    Returns None if the project does not exist or does not belong to the user.
    """
    conn = get_connection()
    try:
        if not user_email:
            cur = conn.cursor()
            cur.execute("SELECT email FROM users WHERE id = ?;", (user_id,))
            u_row = cur.fetchone()
            if u_row:
                user_email = u_row["email"]

        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT id, user_id, project_number, project_name, description,
                   chat_history_path, room_name, city, postal_code,
                   payload_json, storage_status, storage_path,
                   s3_bucket, s3_key_prefix, s3_json_key, s3_sync_status,
                   created_at, updated_at
            FROM projects
            WHERE id = ? AND user_id = ?;
            """,
            (project_id, user_id),
        )
        r = cursor.fetchone()
    finally:
        conn.close()

    if not r and user_email:
        # Try syncing from S3
        sync_user_projects_from_s3(user_id, user_email)
        conn = get_connection()
        try:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT id, user_id, project_number, project_name, description,
                       chat_history_path, room_name, city, postal_code,
                       payload_json, storage_status, storage_path,
                       s3_bucket, s3_key_prefix, s3_json_key, s3_sync_status,
                       created_at, updated_at
                FROM projects
                WHERE id = ? AND user_id = ?;
                """,
                (project_id, user_id),
            )
            r = cursor.fetchone()
        finally:
            conn.close()

    if not r:
        return None

    p_num = r["project_number"] or 1
    p_name = r["project_name"]
    msg_count = get_project_message_count(user_email, p_num, p_name)

    p_load = {}
    if r["payload_json"]:
        try:
            p_load = json.loads(r["payload_json"])
        except Exception:
            p_load = {}

    return {
        "id": r["id"],
        "user_id": r["user_id"],
        "project_number": p_num,
        "project_name": p_name,
        "description": r["description"] or "",
        "chat_history_path": r["chat_history_path"] or "",
        "room_name": r["room_name"] or "",
        "city": r["city"] or "",
        "postal_code": r["postal_code"] or "",
        "payload": p_load,
        "payload_json": r["payload_json"] or "{}",
        "storage_status": r["storage_status"] or "active",
        "storage_path": r["storage_path"] or "",
        "s3_bucket": r["s3_bucket"] or "",
        "s3_key_prefix": r["s3_key_prefix"] or "",
        "s3_json_key": r["s3_json_key"] or "",
        "s3_sync_status": r["s3_sync_status"] or "pending",
        "message_count": msg_count,
        "created_at": r["created_at"],
        "updated_at": r["updated_at"],
    }


def delete_project(project_id: str, user_id: str, user_email: str = "") -> bool:
    """
    Deletes a project belonging to user_id, along with its individual chat directory.
    Returns True if a record was deleted, False otherwise.
    """
    proj = get_project_by_id(project_id, user_id, user_email)
    if not proj:
        return False

    # Delete project directory: data/users/<email>/<project_number>_<project_name>/
    if user_email or proj.get("user_id"):
        delete_project_chat_directory(
            user_email=user_email,
            project_number=proj.get("project_number", 1),
            project_name=proj.get("project_name", ""),
        )

    conn = get_connection()
    try:
        with conn:
            cursor = conn.cursor()
            cursor.execute(
                "DELETE FROM projects WHERE id = ? AND user_id = ?;",
                (project_id, user_id),
            )
            return cursor.rowcount > 0
    finally:
        conn.close()
