# Authentication service for registration, login, and user profile management
"""
Authentication service handling secure password hashing, user registration,
and session authentication against persistent SQLite storage.
"""

import hashlib
import os
import uuid
from datetime import datetime, timezone
from typing import Dict, Optional, Tuple
from services.database import get_connection
from services.validators import validate_email_format


def hash_password(password: str, salt: Optional[str] = None) -> Tuple[str, str]:
    """Generates a secure SHA-256 hash with a cryptographically secure random salt."""
    if not salt:
        salt = os.urandom(16).hex()
    salted = f"{salt}{password}".encode("utf-8")
    pwd_hash = hashlib.sha256(salted).hexdigest()
    return pwd_hash, salt


def verify_password(password: str, stored_hash: str, salt: str) -> bool:
    """Verifies a plain password against the stored salt and hash."""
    test_hash, _ = hash_password(password, salt=salt)
    return test_hash == stored_hash


def sync_local_users_with_s3():
    """
    Ensures local SQLite user database strictly matches AWS S3 cloud storage.
    If users were deleted from AWS S3, purges them from local SQLite.
    If users exist in S3 but are missing locally, synchronizes their profile to SQLite.
    """
    try:
        from services.s3_storage_service import (
            get_aws_config,
            list_s3_registered_users,
            fetch_user_profile_from_s3,
        )
        cfg = get_aws_config()
        if not cfg.get("is_configured"):
            return

        s3_user_emails = set(e.lower() for e in list_s3_registered_users())
        conn = get_connection()
        try:
            with conn:
                cur = conn.cursor()
                cur.execute("SELECT id, email FROM users;")
                local_users = cur.fetchall()

                # 1. Purge local SQLite records for accounts deleted from AWS S3
                for u in local_users:
                    u_email = (u["email"] or "").strip().lower()
                    if u_email not in s3_user_emails:
                        print(f"[AUTH SYNC] Purging local user '{u_email}' (deleted from AWS S3).")
                        cur.execute("DELETE FROM projects WHERE user_id = ?;", (u["id"],))
                        cur.execute("DELETE FROM users WHERE id = ?;", (u["id"],))

                # 2. Sync any missing S3 registered users into SQLite
                for s3_email in s3_user_emails:
                    cur.execute("SELECT id FROM users WHERE email = ?;", (s3_email,))
                    if not cur.fetchone():
                        profile = fetch_user_profile_from_s3(s3_email)
                        if profile:
                            u_id = profile.get("user_id") or str(uuid.uuid4())
                            full_name = profile.get("full_name") or s3_email.split("@")[0]
                            c_at = profile.get("created_at") or datetime.now(timezone.utc).isoformat()
                            pwd_hash = profile.get("password_hash") or ""
                            salt = profile.get("salt") or ""
                            cur.execute(
                                """
                                INSERT OR REPLACE INTO users (id, email, password_hash, salt, full_name, created_at)
                                VALUES (?, ?, ?, ?, ?, ?);
                                """,
                                (u_id, s3_email, pwd_hash, salt, full_name, c_at),
                            )
        finally:
            conn.close()
    except Exception as exc:
        print(f"[AUTH SYNC] Note during S3 user synchronization: {exc}")


def register_user(full_name: str, email: str, password: str) -> Tuple[bool, str, Optional[Dict]]:
    """
    Registers a new user account and immediately reflects it in AWS S3 (chat-history-manager).
    Returns (success, message, user_dict).
    """
    clean_name = full_name.strip()
    clean_email = email.strip().lower()

    if len(clean_name) < 2:
        return False, "Full Name must be at least 2 characters.", None

    if not clean_email or not validate_email_format(clean_email):
        return False, "Please provide a valid email address.", None

    if len(password) < 6:
        return False, "Password must be at least 6 characters long.", None

    from services.s3_storage_service import (
        get_aws_config,
        user_exists_in_s3,
        sync_user_profile_to_s3,
    )
    cfg = get_aws_config()

    # 1. Verify against AWS S3
    if cfg.get("is_configured"):
        if user_exists_in_s3(clean_email):
            return False, f"An account with email '{clean_email}' already exists in AWS S3. Please sign in.", None

    user_id = str(uuid.uuid4())
    pwd_hash, salt = hash_password(password)
    created_at = datetime.now(timezone.utc).isoformat()

    # 2. Immediately reflect new user registration in S3 bucket (chat-history-manager)
    if cfg.get("is_configured"):
        s3_ok = sync_user_profile_to_s3(
            user_email=clean_email,
            full_name=clean_name,
            user_id=user_id,
            created_at=created_at,
            password_hash=pwd_hash,
            salt=salt,
        )
        if not s3_ok:
            return False, "AWS S3 Error: Unable to persist new user to cloud storage. Please check AWS credentials and network.", None

    # 3. Store in local SQLite
    conn = get_connection()
    try:
        with conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT OR REPLACE INTO users (id, email, password_hash, salt, full_name, created_at)
                VALUES (?, ?, ?, ?, ?, ?);
                """,
                (user_id, clean_email, pwd_hash, salt, clean_name, created_at),
            )
    except Exception as exc:
        return False, f"Registration database error: {str(exc)}", None
    finally:
        conn.close()

    user_data = {
        "id": user_id,
        "email": clean_email,
        "full_name": clean_name,
        "created_at": created_at,
    }

    return True, "Registration successful! Account synchronized to AWS S3.", user_data


def login_user(email: str, password: str) -> Tuple[bool, str, Optional[Dict]]:
    """
    Authenticates a user by email and password strictly against AWS S3 storage.
    If the account was deleted in S3, rejects login and cleans local database.
    Returns (success, message, user_dict).
    """
    clean_email = email.strip().lower()
    if not clean_email:
        return False, "Email address is required.", None

    if not password:
        return False, "Password is required.", None

    from services.s3_storage_service import (
        get_aws_config,
        fetch_user_profile_from_s3,
        sync_user_profile_to_s3,
    )
    cfg = get_aws_config()

    # 1. AWS S3 Gated Authentication
    if cfg.get("is_configured"):
        s3_profile = fetch_user_profile_from_s3(clean_email)
        if not s3_profile:
            # User was deleted from AWS S3!
            # Purge any stale local SQLite records
            conn = get_connection()
            try:
                with conn:
                    cur = conn.cursor()
                    cur.execute("SELECT id FROM users WHERE email = ?;", (clean_email,))
                    row = cur.fetchone()
                    if row:
                        cur.execute("DELETE FROM projects WHERE user_id = ?;", (row["id"],))
                        cur.execute("DELETE FROM users WHERE id = ?;", (row["id"],))
            except Exception:
                pass
            finally:
                conn.close()

            return (
                False,
                "This account was not found in AWS S3 cloud storage (it was deleted or not registered). Please register a new account.",
                None,
            )

        # Check credentials
        s3_hash = s3_profile.get("password_hash")
        s3_salt = s3_profile.get("salt")

        conn = get_connection()
        local_row = None
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT id, email, password_hash, salt, full_name, created_at FROM users WHERE email = ?;",
                (clean_email,),
            )
            local_row = cur.fetchone()
        finally:
            conn.close()

        target_hash = s3_hash or (local_row["password_hash"] if local_row else "")
        target_salt = s3_salt or (local_row["salt"] if local_row else "")

        if not target_hash or not target_salt or not verify_password(password, target_hash, target_salt):
            return False, "Invalid email or password.", None

        user_id = s3_profile.get("user_id") or (local_row["id"] if local_row else str(uuid.uuid4()))
        full_name = s3_profile.get("full_name") or (local_row["full_name"] if local_row else clean_email)
        created_at = s3_profile.get("created_at") or (local_row["created_at"] if local_row else datetime.now(timezone.utc).isoformat())

        # If S3 profile was missing credentials (legacy), update S3 now
        if not s3_hash or not s3_salt:
            sync_user_profile_to_s3(
                clean_email, full_name, user_id, created_at, target_hash, target_salt
            )

        # Ensure local SQLite is synchronized
        conn = get_connection()
        try:
            with conn:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO users (id, email, password_hash, salt, full_name, created_at)
                    VALUES (?, ?, ?, ?, ?, ?);
                    """,
                    (user_id, clean_email, target_hash, target_salt, full_name, created_at),
                )
        except Exception:
            pass
        finally:
            conn.close()

        user_data = {
            "id": user_id,
            "email": clean_email,
            "full_name": full_name,
            "created_at": created_at,
        }
        return True, "Login successful!", user_data

    # 2. Local SQLite fallback if S3 is not configured
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id, email, password_hash, salt, full_name, created_at FROM users WHERE email = ?;",
            (clean_email,),
        )
        row = cursor.fetchone()
        if not row:
            return False, "Invalid email or password.", None

        if not verify_password(password, row["password_hash"], row["salt"]):
            return False, "Invalid email or password.", None

        user_data = {
            "id": row["id"],
            "email": row["email"],
            "full_name": row["full_name"],
            "created_at": row["created_at"],
        }
        return True, "Login successful!", user_data
    except Exception as exc:
        return False, f"Login error: {str(exc)}", None
    finally:
        conn.close()


def get_user_by_id(user_id: str) -> Optional[Dict]:
    """Retrieves public user profile details by user ID."""
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id, email, full_name, created_at FROM users WHERE id = ?;",
            (user_id,),
        )
        row = cursor.fetchone()
        if not row:
            return None
        return dict(row)
    finally:
        conn.close()
