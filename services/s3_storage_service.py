# AWS S3 Storage Service
"""
Service managing cloud storage upload, synchronization, and deletion in AWS S3.
Strictly follows functional requirements:
- Root directory per user: <email>/
- Submission directory: <current_project_number>_<name_of_the_user>/ (no parentheses)
- JSON file: json_<current_file_number>.json (e.g. json_1.json)
- Images: img_<current_file_number>.<ext> stored in the same directory as JSON
- Iterative synchronization: updates JSON in place, syncs uploaded images, deletes removed images.
Maintains hybrid execution: supports boto3 when installed, with built-in AWS SigV4 REST client fallback.
"""

import datetime
import hashlib
import hmac
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET
from datetime import timezone
from typing import Any, Dict, List, Optional, Set, Tuple

from services.aws_config import get_aws_config


def sanitize_folder_name(name: str) -> str:
    """Sanitizes user name or folder component for safe S3 keys and directories."""
    cleaned = re.sub(r'[/\\?%*:|"<> ]', '_', name.strip())
    # Collapse multiple consecutive underscores
    cleaned = re.sub(r'_+', '_', cleaned).strip('_')
    return cleaned or "user"


def sanitize_email_dir(email: str) -> str:
    """Sanitizes and normalizes email string for root directory naming."""
    return email.strip().lower()


def get_image_extension(filename: str = "", mime_type: str = "") -> str:
    """Determines canonical lowercase image file extension (.jpg, .png, etc.)."""
    if filename and "." in filename:
        ext = os.path.splitext(filename)[1].lower()
        if ext in [".jpg", ".jpeg", ".png", ".webp", ".heic", ".bmp", ".gif"]:
            return ext
    mime = (mime_type or "").lower()
    if "png" in mime:
        return ".png"
    if "webp" in mime:
        return ".webp"
    if "heic" in mime:
        return ".heic"
    return ".jpg"


def build_s3_prefix(email: str, project_number: int, user_name: str) -> str:
    """
    Constructs the canonical S3 key prefix:
    Format: <Email id>/<current_project_number>_<name_of_the_user>/
    """
    clean_email = sanitize_email_dir(email)
    clean_name = sanitize_folder_name(user_name)
    num = max(1, int(project_number or 1))
    return f"{clean_email}/{num}_{clean_name}/"


# ============================================================================
# AWS SigV4 Native REST Implementation (Zero-dependency fallback)
# ============================================================================

def _sign(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def _get_signature_key(key: str, date_stamp: str, region_name: str, service_name: str) -> bytes:
    k_date = _sign(("AWS4" + key).encode("utf-8"), date_stamp)
    k_region = _sign(k_date, region_name)
    k_service = _sign(k_region, service_name)
    return _sign(k_service, "aws4_request")


def _execute_sigv4_request(
    method: str,
    bucket: str,
    region: str,
    access_key: str,
    secret_key: str,
    key_path: str = "",
    query_params: Optional[Dict[str, str]] = None,
    body: bytes = b"",
    content_type: str = "application/octet-stream",
) -> Tuple[int, bytes, Dict[str, str]]:
    """Executes a signed AWS Signature Version 4 HTTP request to S3."""
    host = f"{bucket}.s3.{region}.amazonaws.com"
    endpoint_path = "/" + urllib.parse.quote(key_path.lstrip("/"), safe="/-_.!~*'()")

    sorted_query = ""
    if query_params:
        items = sorted(query_params.items())
        sorted_query = urllib.parse.urlencode(items)

    now = datetime.datetime.now(timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")

    payload_hash = hashlib.sha256(body).hexdigest()

    canonical_headers = (
        f"host:{host}\n"
        f"x-amz-content-sha256:{payload_hash}\n"
        f"x-amz-date:{amz_date}\n"
    )
    signed_headers = "host;x-amz-content-sha256;x-amz-date"

    canonical_request = (
        f"{method}\n"
        f"{endpoint_path}\n"
        f"{sorted_query}\n"
        f"{canonical_headers}\n"
        f"{signed_headers}\n"
        f"{payload_hash}"
    )

    algorithm = "AWS4-HMAC-SHA256"
    credential_scope = f"{date_stamp}/{region}/s3/aws4_request"
    string_to_sign = (
        f"{algorithm}\n"
        f"{amz_date}\n"
        f"{credential_scope}\n"
        f"{hashlib.sha256(canonical_request.encode('utf-8')).hexdigest()}"
    )

    signing_key = _get_signature_key(secret_key, date_stamp, region, "s3")
    signature = hmac.new(signing_key, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()

    authorization_header = (
        f"{algorithm} Credential={access_key}/{credential_scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )

    url = f"https://{host}{endpoint_path}"
    if sorted_query:
        url += f"?{sorted_query}"

    req = urllib.request.Request(url, data=body if method in ["PUT", "POST"] else None, method=method)
    req.add_header("x-amz-date", amz_date)
    req.add_header("x-amz-content-sha256", payload_hash)
    req.add_header("Authorization", authorization_header)
    if method in ["PUT", "POST"] and content_type:
        req.add_header("Content-Type", content_type)

    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            resp_body = resp.read()
            headers = dict(resp.headers)
            return resp.status, resp_body, headers
    except urllib.error.HTTPError as e:
        err_bytes = e.read()
        err_headers = dict(e.headers)
        # Automatic self-healing: if S3 returns 301 PermanentRedirect with actual bucket region
        correct_region = err_headers.get("x-amz-bucket-region")
        if e.code == 301 and correct_region and correct_region != region:
            return _execute_sigv4_request(
                method=method,
                bucket=bucket,
                region=correct_region,
                access_key=access_key,
                secret_key=secret_key,
                key_path=key_path,
                query_params=query_params,
                body=body,
                content_type=content_type,
            )
        return e.code, err_bytes, err_headers


# ============================================================================
# S3 High-Level Operations (boto3 with SigV4 fallback)
# ============================================================================

# ----------------------------------------------------------------------------
# Speed: one shared boto3 client, and S3 writes in the background.
# Creating a boto3 session per request cost ~0.1-0.3 s, and every write made the
# page wait ~0.5-0.7 s for the round trip to the bucket. Writes now go through a
# single background worker (so writes to the same key stay in order) and the
# page continues immediately. Local JSON files remain the source of truth.
# ----------------------------------------------------------------------------
import atexit
import threading
from concurrent.futures import ThreadPoolExecutor

_CLIENT_LOCK = threading.Lock()
_CLIENTS: Dict[Tuple[str, str, str], Any] = {}
_WRITER = ThreadPoolExecutor(max_workers=1, thread_name_prefix="s3-writer")
atexit.register(lambda: _WRITER.shutdown(wait=True))


def _credentials() -> Tuple[str, str, str]:
    cfg = get_aws_config()
    return (cfg.get("access_key_id") or "", cfg.get("secret_access_key") or "",
            cfg.get("region") or "eu-north-1")


def _boto_client(creds: Optional[Tuple[str, str, str]] = None):
    """Shared boto3 S3 client per credential set, or None if boto3 isn't installed."""
    access_key, secret_key, region = creds or _credentials()
    if not access_key or not secret_key:
        return None
    key = (access_key, secret_key, region)
    with _CLIENT_LOCK:
        client = _CLIENTS.get(key)
        if client is None:
            try:
                import boto3
                from botocore.config import Config
            except ImportError:
                return None
            client = boto3.Session(
                aws_access_key_id=access_key, aws_secret_access_key=secret_key, region_name=region,
            ).client("s3", config=Config(retries={"max_attempts": 2, "mode": "standard"},
                                          connect_timeout=5, read_timeout=20, max_pool_connections=20))
            _CLIENTS[key] = client
        return client


def _is_client_error(exc: Exception) -> bool:
    return exc.__class__.__name__ in ("ClientError", "NoSuchKey") or hasattr(exc, "response")


def list_s3_objects_under_prefix(bucket: str, prefix: str) -> List[str]:
    """Lists all S3 object keys under a given prefix."""
    client = _boto_client()
    if client is not None:
        try:
            keys = []
            for page in client.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
                keys.extend(obj["Key"] for obj in page.get("Contents", []))
            return keys
        except Exception as exc:
            if _is_client_error(exc):
                print(f"[WARN] S3 list failed for {prefix}: {exc}")
                return []

    # SigV4 fallback (boto3 missing or network error)
    access_key, secret_key, region = _credentials()
    status, body, _ = _execute_sigv4_request(
        method="GET", bucket=bucket, region=region, access_key=access_key, secret_key=secret_key,
        query_params={"list-type": "2", "prefix": prefix},
    )
    if status == 200:
        keys = []
        try:
            root = ET.fromstring(body)
            ns = {"s3": "http://s3.amazonaws.com/doc/2006-03-01/"}
            for elem in root.findall(".//s3:Contents/s3:Key", ns):
                if elem.text:
                    keys.append(elem.text)
            if not keys:
                for elem in root.findall(".//Contents/Key"):
                    if elem.text:
                        keys.append(elem.text)
        except Exception:
            pass
        return keys
    return []


def put_s3_object(bucket: str, key: str, body_bytes: bytes, content_type: str,
                  creds: Optional[Tuple[str, str, str]] = None) -> bool:
    """Uploads or overwrites an object in S3 and waits for the result."""
    creds = creds or _credentials()
    client = _boto_client(creds)
    if client is not None:
        try:
            client.put_object(Bucket=bucket, Key=key, Body=body_bytes, ContentType=content_type)
            return True
        except Exception as exc:
            print(f"[WARN] boto3 put_object failed for {key}: {exc}. Attempting SigV4 fallback...")

    access_key, secret_key, region = creds
    status, _, _ = _execute_sigv4_request(
        method="PUT", bucket=bucket, region=region, access_key=access_key, secret_key=secret_key,
        key_path=key, body=body_bytes, content_type=content_type,
    )
    if status not in [200, 201, 204]:
        print(f"[ERROR] S3 PUT failed for {key} with status {status}")
    return status in [200, 201, 204]


def put_s3_object_background(bucket: str, key: str, body_bytes: bytes, content_type: str) -> bool:
    """Queues an upload and returns immediately. Uploads run one at a time, in order."""
    creds = _credentials()  # read config on the calling (Streamlit) thread

    def _job():
        try:
            put_s3_object(bucket, key, body_bytes, content_type, creds=creds)
        except Exception as exc:
            print(f"[ERROR] Background S3 upload failed for {key}: {exc}")
    _WRITER.submit(_job)
    return True


def wait_for_background_uploads(timeout: float = 30.0) -> None:
    """Blocks until queued uploads are done (used before reading back what was just written)."""
    try:
        _WRITER.submit(lambda: None).result(timeout=timeout)
    except Exception:
        pass


def get_s3_object(bucket: str, key: str) -> Optional[bytes]:
    """Downloads an object from S3 as raw bytes, or None if it doesn't exist."""
    access_key, secret_key, region = _credentials()
    if not access_key or not secret_key:
        return None

    client = _boto_client()
    if client is not None:
        try:
            return client.get_object(Bucket=bucket, Key=key)["Body"].read()
        except Exception as exc:
            if _is_client_error(exc):
                return None  # missing object: no second round trip

    status, body, _ = _execute_sigv4_request(
        method="GET", bucket=bucket, region=region, access_key=access_key, secret_key=secret_key,
        key_path=key,
    )
    return body if status == 200 else None


def delete_s3_object(bucket: str, key: str) -> bool:
    """Deletes an object from S3."""
    wait_for_background_uploads()  # don't let a queued upload re-create it afterwards
    client = _boto_client()
    if client is not None:
        try:
            client.delete_object(Bucket=bucket, Key=key)
            return True
        except Exception as exc:
            if _is_client_error(exc):
                return False

    access_key, secret_key, region = _credentials()
    status, _, _ = _execute_sigv4_request(
        method="DELETE", bucket=bucket, region=region, access_key=access_key, secret_key=secret_key,
        key_path=key,
    )
    return status in [200, 204]


def save_bucket_name_to_config(bucket_name: str) -> bool:
    """
    Saves the user-provided S3 bucket name to .streamlit/secrets.toml and .env.
    Keeps credentials persistent and secure.
    """
    clean_b = bucket_name.strip()
    if not clean_b:
        return False

    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    secrets_path = os.path.join(base_dir, ".streamlit", "secrets.toml")
    env_path = os.path.join(base_dir, ".env")

    # 1. Update .streamlit/secrets.toml
    try:
        if os.path.exists(secrets_path):
            with open(secrets_path, "r", encoding="utf-8") as f:
                content = f.read()
            if "AWS_S3_BUCKET_NAME" in content:
                content = re.sub(r'AWS_S3_BUCKET_NAME\s*=\s*".*?"', f'AWS_S3_BUCKET_NAME = "{clean_b}"', content)
            else:
                content += f'\nAWS_S3_BUCKET_NAME = "{clean_b}"\n'
            with open(secrets_path, "w", encoding="utf-8") as f:
                f.write(content)
    except Exception:
        pass

    # 2. Update .env
    try:
        if os.path.exists(env_path):
            with open(env_path, "r", encoding="utf-8") as f:
                content = f.read()
            if "AWS_S3_BUCKET_NAME" in content:
                content = re.sub(r'AWS_S3_BUCKET_NAME=.*', f'AWS_S3_BUCKET_NAME={clean_b}', content)
            else:
                content += f'\nAWS_S3_BUCKET_NAME={clean_b}\n'
            with open(env_path, "w", encoding="utf-8") as f:
                f.write(content)
    except Exception:
        pass

    return True


# ============================================================================
# Main S3 Synchronization Process
# ============================================================================

def sync_project_to_s3(
    user_email: str,
    user_name: str,
    project_number: int,
    payload: Dict,
    uploaded_images: Optional[List[Dict]] = None,
    old_s3_prefix: Optional[str] = None,
    target_bucket: Optional[str] = None,
) -> Dict:
    """
    Synchronizes project JSON and uploaded images to AWS S3:
    1. Uploads or overwrites json_1.json inside: <email>/<current_project_number>_<name_of_the_user>/
    2. Uploads all images as img_1.<ext>, img_2.<ext> in the same directory.
    3. Iteratively deletes any removed images or obsolete files from S3.
    4. If old_s3_prefix was different (e.g., user changed their name), cleans up old prefix.
    5. Returns detailed synchronization result.
    """
    now_iso = datetime.datetime.now(timezone.utc).isoformat()
    cfg = get_aws_config()

    bucket = target_bucket or cfg.get("bucket_name")
    if not bucket:
        return {
            "status": "bucket_not_configured",
            "message": "AWS credentials ready, but AWS_S3_BUCKET_NAME is not set. Data staged locally.",
            "synced_at": now_iso,
            "prefix": build_s3_prefix(user_email, project_number, user_name),
        }

    target_prefix = build_s3_prefix(user_email, project_number, user_name)
    json_filename = "json_1.json"
    json_key = f"{target_prefix}{json_filename}"

    # 1. Prepare JSON payload
    json_bytes = json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")
    json_ok = put_s3_object(bucket, json_key, json_bytes, "application/json")
    if not json_ok:
        return {
            "status": "error",
            "error": f"Failed to upload {json_key} to S3 bucket '{bucket}'. Verify IAM permissions and bucket name.",
            "bucket": bucket,
            "prefix": target_prefix,
            "synced_at": now_iso,
        }

    # 2. Synchronize images
    active_keys: Set[str] = {json_key}
    synced_images: List[Dict] = []

    if uploaded_images:
        for idx, img in enumerate(uploaded_images, start=1):
            raw_name = img.get("name", "")
            mime = img.get("type", "image/jpeg")
            ext = get_image_extension(raw_name, mime)
            img_filename = f"img_{idx}{ext}"
            img_key = f"{target_prefix}{img_filename}"
            active_keys.add(img_key)

            img_bytes = img.get("bytes")
            if img_bytes:
                put_s3_object(bucket, img_key, img_bytes, mime)
                synced_images.append({
                    "original_name": raw_name,
                    "stored_name": img_filename,
                    "s3_key": img_key,
                    "size_bytes": len(img_bytes),
                    "mime_type": mime,
                })

    # 3. Iterative cleanup: delete removed images/obsolete files under target_prefix
    existing_keys = list_s3_objects_under_prefix(bucket, target_prefix)
    deleted_keys: List[str] = []
    for k in existing_keys:
        if k not in active_keys:
            if delete_s3_object(bucket, k):
                deleted_keys.append(k)

    # 4. Prefix migration cleanup: if folder changed, clean up previous prefix
    if old_s3_prefix and old_s3_prefix != target_prefix:
        old_keys = list_s3_objects_under_prefix(bucket, old_s3_prefix)
        for ok in old_keys:
            delete_s3_object(bucket, ok)
            deleted_keys.append(ok)

    return {
        "status": "synced",
        "bucket": bucket,
        "prefix": target_prefix,
        "json_key": json_key,
        "images": synced_images,
        "images_count": len(synced_images),
        "deleted_keys": deleted_keys,
        "synced_at": now_iso,
    }


# ============================================================================
# Project-Wise Chat S3 Synchronization & History Retrieval
# ============================================================================

def get_s3_chat_prefix(user_email: str, project_number: int, project_name: str) -> str:
    """
    Constructs the canonical S3 prefix for a project's chatbot directory:
    Format: <Email id>/<current_project_number>_<project_name>/
    """
    clean_email = sanitize_email_dir(user_email)
    clean_name = sanitize_folder_name(project_name)
    num = max(1, int(project_number or 1))
    return f"{clean_email}/{num}_{clean_name}/"


def get_s3_chat_key(user_email: str, project_number: int, project_name: str) -> str:
    """Constructs the canonical S3 object key for a project's chat_history.json."""
    prefix = get_s3_chat_prefix(user_email, project_number, project_name)
    return f"{prefix}chat_history.json"


def get_s3_project_info_key(user_email: str, project_number: int, project_name: str) -> str:
    """Constructs the canonical S3 object key for a project's project_info.json."""
    prefix = get_s3_chat_prefix(user_email, project_number, project_name)
    return f"{prefix}project_info.json"


def get_s3_summary_key(user_email: str, project_number: int, project_name: str) -> str:
    """Constructs the canonical S3 object key for a project's project_summary.json."""
    prefix = get_s3_chat_prefix(user_email, project_number, project_name)
    return f"{prefix}project_summary.json"


def sync_project_summary_to_s3(
    user_email: str,
    project_number: int,
    project_name: str,
    summary_data: Dict,
) -> bool:
    """Persists structured project summary to AWS S3 as project_summary.json."""
    cfg = get_aws_config()
    bucket = cfg.get("bucket_name")
    if not bucket or not cfg.get("is_configured"):
        return False
    try:
        s3_key = get_s3_summary_key(user_email, project_number, project_name)
        s_bytes = json.dumps(summary_data, indent=2, ensure_ascii=False).encode("utf-8")
        return put_s3_object_background(bucket, s3_key, s_bytes, "application/json")
    except Exception:
        return False


def fetch_project_summary_from_s3(
    user_email: str,
    project_number: int,
    project_name: str,
) -> Optional[Dict]:
    """Retrieves project_summary.json from S3, or None if missing."""
    wait_for_background_uploads()
    cfg = get_aws_config()
    bucket = cfg.get("bucket_name")
    if not bucket or not cfg.get("is_configured"):
        return None
    try:
        s3_key = get_s3_summary_key(user_email, project_number, project_name)
        raw_bytes = get_s3_object(bucket, s3_key)
        if raw_bytes:
            return json.loads(raw_bytes.decode("utf-8"))
        return None
    except Exception:
        return None


def get_s3_questionnaires_key(user_email: str, project_number: int, project_name: str) -> str:
    """Constructs the canonical S3 object key for a project's questionnaires.json."""
    prefix = get_s3_chat_prefix(user_email, project_number, project_name)
    return f"{prefix}questionnaires.json"


def sync_questionnaires_to_s3(
    user_email: str,
    project_number: int,
    project_name: str,
    questionnaires_data: Dict,
) -> bool:
    """Persists dynamic questionnaires to AWS S3 as questionnaires.json."""
    cfg = get_aws_config()
    bucket = cfg.get("bucket_name")
    if not bucket or not cfg.get("is_configured"):
        return False
    try:
        s3_key = get_s3_questionnaires_key(user_email, project_number, project_name)
        q_bytes = json.dumps(questionnaires_data, indent=2, ensure_ascii=False).encode("utf-8")
        return put_s3_object_background(bucket, s3_key, q_bytes, "application/json")
    except Exception:
        return False


def fetch_questionnaires_from_s3(
    user_email: str,
    project_number: int,
    project_name: str,
) -> Optional[Dict]:
    """Retrieves questionnaires.json from S3, or None if missing."""
    wait_for_background_uploads()
    cfg = get_aws_config()
    bucket = cfg.get("bucket_name")
    if not bucket or not cfg.get("is_configured"):
        return None
    try:
        s3_key = get_s3_questionnaires_key(user_email, project_number, project_name)
        raw_bytes = get_s3_object(bucket, s3_key)
        if raw_bytes:
            return json.loads(raw_bytes.decode("utf-8"))
        return None
    except Exception:
        return None


def get_s3_questionnaire_answers_key(user_email: str, project_number: int, project_name: str) -> str:
    """Constructs the canonical S3 object key for a project's questionnaire_answers.json."""
    prefix = get_s3_chat_prefix(user_email, project_number, project_name)
    return f"{prefix}questionnaire_answers.json"


def sync_questionnaire_answers_to_s3(
    user_email: str,
    project_number: int,
    project_name: str,
    answers_data: Dict,
) -> bool:
    """Persists submitted questionnaire answers to AWS S3 as questionnaire_answers.json."""
    cfg = get_aws_config()
    bucket = cfg.get("bucket_name")
    if not bucket or not cfg.get("is_configured"):
        return False
    try:
        s3_key = get_s3_questionnaire_answers_key(user_email, project_number, project_name)
        a_bytes = json.dumps(answers_data, indent=2, ensure_ascii=False).encode("utf-8")
        return put_s3_object_background(bucket, s3_key, a_bytes, "application/json")
    except Exception:
        return False


def fetch_questionnaire_answers_from_s3(
    user_email: str,
    project_number: int,
    project_name: str,
) -> Optional[Dict]:
    """Retrieves questionnaire_answers.json from S3, or None if missing."""
    wait_for_background_uploads()
    cfg = get_aws_config()
    bucket = cfg.get("bucket_name")
    if not bucket or not cfg.get("is_configured"):
        return None
    try:
        s3_key = get_s3_questionnaire_answers_key(user_email, project_number, project_name)
        raw_bytes = get_s3_object(bucket, s3_key)
        if raw_bytes:
            return json.loads(raw_bytes.decode("utf-8"))
        return None
    except Exception:
        return None


def sync_chat_to_s3(
    user_email: str,
    project_number: int,
    project_name: str,
    conversations: List[Dict],
    project_info: Optional[Dict] = None,
) -> bool:
    """
    Persists conversational turns directly to AWS S3 as chat_history.json.
    Also syncs project_info.json metadata.
    """
    cfg = get_aws_config()
    bucket = cfg.get("bucket_name")
    if not bucket or not cfg.get("is_configured"):
        return False

    try:
        chat_key = get_s3_chat_key(user_email, project_number, project_name)
        chat_bytes = json.dumps(conversations, indent=2, ensure_ascii=False).encode("utf-8")
        chat_ok = put_s3_object_background(bucket, chat_key, chat_bytes, "application/json")

        if project_info:
            info_key = get_s3_project_info_key(user_email, project_number, project_name)
            info_bytes = json.dumps(project_info, indent=2, ensure_ascii=False).encode("utf-8")
            put_s3_object_background(bucket, info_key, info_bytes, "application/json")

        return bool(chat_ok)
    except Exception:
        return False


def fetch_chat_from_s3(
    user_email: str,
    project_number: int,
    project_name: str,
) -> Optional[List[Dict[str, str]]]:
    """
    Retrieves the project's conversational turns from chat_history.json in S3.
    Returns list of {"user": "...", "assistant": "..."} turns, or None on failure/not found.
    """
    wait_for_background_uploads()
    cfg = get_aws_config()
    bucket = cfg.get("bucket_name")
    if not bucket or not cfg.get("is_configured"):
        return None

    try:
        chat_key = get_s3_chat_key(user_email, project_number, project_name)
        raw_bytes = get_s3_object(bucket, chat_key)
        if not raw_bytes:
            return None

        data = json.loads(raw_bytes.decode("utf-8"))
        if isinstance(data, list):
            turns = []
            for item in data:
                if isinstance(item, dict):
                    t = {
                        "user": str(item.get("user", "") or ""),
                        "assistant": str(item.get("assistant", "") or ""),
                    }
                    if item.get("audio_file"):
                        t["audio_file"] = str(item["audio_file"])
                    if item.get("transcription_file"):
                        t["transcription_file"] = str(item["transcription_file"])
                    if item.get("attachments"):
                        t["attachments"] = item["attachments"]
                    turns.append(t)
            return turns
        elif isinstance(data, dict):
            # Backward compatibility with messages list
            raw_msgs = data.get("messages", [])
            turns = []
            current_turn = {}
            for m in raw_msgs:
                role = m.get("role", "")
                content = str(m.get("content", "") or "")
                if role == "user":
                    if "user" in current_turn:
                        turns.append(current_turn)
                        current_turn = {}
                    current_turn["user"] = content
                    current_turn["assistant"] = ""
                    if m.get("audio_file"):
                        current_turn["audio_file"] = str(m["audio_file"])
                    if m.get("transcription_file"):
                        current_turn["transcription_file"] = str(m["transcription_file"])
                elif role == "assistant":
                    if "user" in current_turn:
                        current_turn["assistant"] = content
                        turns.append(current_turn)
                        current_turn = {}
                    else:
                        turns.append({"user": "", "assistant": content})
            if current_turn:
                turns.append(current_turn)
            return turns
    except Exception:
        pass

    return None


def delete_project_chat_from_s3(
    user_email: str,
    project_number: int,
    project_name: str,
) -> bool:
    """Deletes all project chat files from S3 under its prefix."""
    cfg = get_aws_config()
    bucket = cfg.get("bucket_name")
    if not bucket or not cfg.get("is_configured"):
        return False
    try:
        prefix = get_s3_chat_prefix(user_email, project_number, project_name)
        keys = list_s3_objects_under_prefix(bucket, prefix)
        for k in keys:
            delete_s3_object(bucket, k)
        return True
    except Exception:
        return False


def save_voice_recording_to_s3(
    user_email: str,
    project_number: int,
    project_name: str,
    audio_bytes: bytes,
    mime_type: str = "audio/wav",
    audio_filename: Optional[str] = None,
) -> Dict[str, str]:
    """
    Stores a user's voice prompt recording in S3 in its native audio format (.wav, .mp3, etc.)
    under the project's folder prefix:
    <Email id>/<current_project_number>_<project_name>/audio_<n>.<ext>
    """
    cfg = get_aws_config()
    bucket = cfg.get("bucket_name")
    if not bucket or not cfg.get("is_configured"):
        return {"status": "error", "message": "S3 not configured"}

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

    prefix = get_s3_chat_prefix(user_email, project_number, project_name)

    if not audio_filename:
        existing_keys = list_s3_objects_under_prefix(bucket, f"{prefix}audio_")
        next_num = len(existing_keys) + 1
        audio_filename = f"audio_{next_num}{ext}"

    s3_key = f"{prefix}{audio_filename}"

    ok = put_s3_object(bucket, s3_key, audio_bytes, clean_mime)
    if ok:
        return {
            "status": "uploaded",
            "bucket": bucket,
            "s3_key": s3_key,
            "filename": audio_filename,
            "mime_type": clean_mime,
            "size_bytes": len(audio_bytes),
        }
    return {"status": "error", "message": f"Failed to upload {s3_key} to S3"}


def get_s3_attachments_prefix(user_email: str, project_number: int, project_name: str) -> str:
    """
    Constructs the canonical S3 prefix for a project's dedicated attachments folder:
    <Email id>/<current_project_number>_<project_name>/attachments/
    """
    base_prefix = get_s3_chat_prefix(user_email, project_number, project_name)
    return f"{base_prefix}attachments/"


def save_attachment_to_s3(
    user_email: str,
    project_number: int,
    project_name: str,
    file_bytes: bytes,
    filename: str,
    mime_type: str = "application/octet-stream",
) -> Dict[str, str]:
    """
    Stores an uploaded attachment of any file type in Amazon S3
    under the project's dedicated attachments folder:
    <Email id>/<current_project_number>_<project_name>/attachments/<filename>
    """
    cfg = get_aws_config()
    bucket = cfg.get("bucket_name")
    if not bucket or not cfg.get("is_configured"):
        return {"status": "error", "message": "S3 not configured"}

    prefix = get_s3_attachments_prefix(user_email, project_number, project_name)
    raw_name = os.path.basename(filename).strip()
    safe_name = re.sub(r'[/\\?%*:|"<> ]', '_', raw_name)
    if not safe_name:
        safe_name = f"attachment_{uuid.uuid4().hex[:8]}"

    s3_key = f"{prefix}{safe_name}"
    clean_mime = (mime_type or "application/octet-stream").split(";")[0].strip().lower()

    ok = put_s3_object_background(bucket, s3_key, file_bytes, clean_mime)
    if ok:
        return {
            "status": "uploaded",
            "bucket": bucket,
            "s3_key": s3_key,
            "filename": safe_name,
            "mime_type": clean_mime,
            "size_bytes": len(file_bytes),
        }
    return {"status": "error", "message": f"Failed to upload {s3_key} to S3"}


def list_project_attachments_from_s3(
    user_email: str,
    project_number: int,
    project_name: str,
) -> List[Dict]:
    """Lists all files stored in the project's dedicated attachments/ folder in S3."""
    wait_for_background_uploads()
    cfg = get_aws_config()
    bucket = cfg.get("bucket_name")
    if not bucket or not cfg.get("is_configured"):
        return []

    prefix = get_s3_attachments_prefix(user_email, project_number, project_name)
    keys = list_s3_objects_under_prefix(bucket, prefix)
    attachments = []
    for k in keys:
        if k == prefix or k.endswith("/"):
            continue
        fname = k[len(prefix):]
        attachments.append({
            "filename": fname,
            "s3_key": k,
        })
    return attachments


def check_s3_connection() -> Dict:
    """
    Tests live connectivity to the configured AWS S3 bucket.
    Returns a dict with connected (bool), message, bucket, region, latency_ms.
    """
    cfg = get_aws_config()
    bucket = cfg.get("bucket_name")
    region = cfg.get("region") or "eu-north-1"
    if not bucket or not cfg.get("is_configured"):
        return {
            "connected": False,
            "message": "AWS S3 is not configured in .streamlit/secrets.toml or environment.",
            "bucket": bucket,
            "region": region,
            "latency_ms": 0,
        }

    try:
        import time
        start = time.time()
        try:
            import boto3
            s3 = boto3.client(
                "s3",
                aws_access_key_id=cfg["access_key_id"],
                aws_secret_access_key=cfg["secret_access_key"],
                region_name=region,
            )
            s3.head_bucket(Bucket=bucket)
        except Exception:
            status, _, _ = _execute_sigv4_request(
                "GET",
                bucket,
                region,
                cfg["access_key_id"],
                cfg["secret_access_key"],
                query_params={"max-keys": "1"},
            )
            if status not in (200, 204):
                raise RuntimeError(f"SigV4 request returned HTTP status {status}")

        elapsed = int((time.time() - start) * 1000)
        return {
            "connected": True,
            "message": f"Connected to AWS S3 ({bucket} in {region})",
            "bucket": bucket,
            "region": region,
            "latency_ms": elapsed,
        }
    except Exception as exc:
        return {
            "connected": False,
            "message": f"AWS S3 connection unavailable: {exc}",
            "bucket": bucket,
            "region": region,
            "latency_ms": 0,
        }


def fetch_user_profile_from_s3(user_email: str) -> Optional[Dict]:
    """
    Retrieves the user's profile from S3 under <user_email>/user_profile.json.
    Returns None if the user does not exist in S3.
    """
    cfg = get_aws_config()
    bucket = cfg.get("bucket_name")
    if not bucket or not cfg.get("is_configured"):
        return None

    clean_email = sanitize_email_dir(user_email)
    key = f"{clean_email}/user_profile.json"
    raw_bytes = get_s3_object(bucket, key)
    if not raw_bytes:
        return None
    try:
        return json.loads(raw_bytes.decode("utf-8"))
    except Exception:
        return None


def user_exists_in_s3(user_email: str) -> bool:
    """Checks whether the user's profile exists in AWS S3 cloud storage."""
    return fetch_user_profile_from_s3(user_email) is not None


def list_s3_registered_users() -> List[str]:
    """Returns a list of emails for all users with a user_profile.json in S3."""
    cfg = get_aws_config()
    bucket = cfg.get("bucket_name")
    if not bucket or not cfg.get("is_configured"):
        return []
    try:
        keys = list_s3_objects_under_prefix(bucket, "")
        user_emails = []
        for k in keys:
            if k.endswith("/user_profile.json"):
                email = k.split("/user_profile.json")[0].strip()
                if email and email not in user_emails:
                    user_emails.append(email)
        return user_emails
    except Exception:
        return []


def delete_user_from_s3(user_email: str) -> bool:
    """Deletes all objects belonging to a user under <user_email>/ in S3."""
    cfg = get_aws_config()
    bucket = cfg.get("bucket_name")
    if not bucket or not cfg.get("is_configured"):
        return False
    try:
        clean_email = sanitize_email_dir(user_email)
        prefix = f"{clean_email}/"
        keys = list_s3_objects_under_prefix(bucket, prefix)
        for k in keys:
            delete_s3_object(bucket, k)
        return True
    except Exception:
        return False


def list_user_projects_from_s3(user_email: str) -> List[Dict]:
    """
    Retrieves all projects belonging to the user directly from AWS S3.
    Scans <user_email>/ for all project_info.json objects.
    Returns list of parsed project metadata dicts sorted by project_number DESC.
    """
    cfg = get_aws_config()
    bucket = cfg.get("bucket_name")
    if not bucket or not cfg.get("is_configured"):
        return []

    clean_email = sanitize_email_dir(user_email)
    prefix = f"{clean_email}/"
    try:
        keys = list_s3_objects_under_prefix(bucket, prefix)
        projects = []
        for k in keys:
            if k.endswith("/project_info.json"):
                raw = get_s3_object(bucket, k)
                if raw:
                    try:
                        p_data = json.loads(raw.decode("utf-8"))
                        if isinstance(p_data, dict):
                            projects.append(p_data)
                    except Exception as e:
                        print(f"[WARN] Error decoding project_info from {k}: {e}")

        # Order by project_number descending
        projects.sort(key=lambda x: int(x.get("project_number", 0) or 0), reverse=True)
        return projects
    except Exception as exc:
        print(f"[ERROR] Failed to list projects from S3 for {user_email}: {exc}")
        return []


def sync_user_profile_to_s3(
    user_email: str,
    full_name: str,
    user_id: str,
    created_at: Optional[str] = None,
    password_hash: Optional[str] = None,
    salt: Optional[str] = None,
) -> bool:
    """
    Immediately persists user profile to S3 under <user_email>/user_profile.json
    upon new user registration or login, establishing the user root folder in S3.
    """
    cfg = get_aws_config()
    bucket = cfg.get("bucket_name")
    if not bucket or not cfg.get("is_configured"):
        return False

    clean_email = sanitize_email_dir(user_email)
    now_iso = datetime.datetime.now(timezone.utc).isoformat()
    c_at = created_at or now_iso

    profile_data = {
        "user_id": user_id,
        "email": clean_email,
        "full_name": full_name.strip(),
        "created_at": c_at,
        "registered_at": c_at,
        "updated_at": now_iso,
        "status": "registered",
    }
    if password_hash:
        profile_data["password_hash"] = password_hash
    if salt:
        profile_data["salt"] = salt

    key = f"{clean_email}/user_profile.json"
    body_bytes = json.dumps(profile_data, indent=2, ensure_ascii=False).encode("utf-8")
    ok = put_s3_object(bucket, key, body_bytes, "application/json")
    if not ok:
        print(f"[ERROR] Failed to upload user profile to S3 at key: {key}")
    return bool(ok)


def sync_new_project_to_s3(
    user_email: str,
    project_number: int,
    project_name: str,
    project_id: str = "",
    description: str = "",
    user_id: str = "",
    created_at: Optional[str] = None,
) -> bool:
    """
    Safely reflects project_info.json and chat_history.json to S3.
    Preserves any existing local or cloud conversation history and never overwrites with [].
    """
    cfg = get_aws_config()
    bucket = cfg.get("bucket_name")
    if not bucket or not cfg.get("is_configured"):
        return False

    now_iso = datetime.datetime.now(timezone.utc).isoformat()
    c_at = created_at or now_iso

    # 1. Check if local chat history exists with messages
    local_history_path = os.path.join(
        "data",
        "users",
        sanitize_email_dir(user_email),
        f"{project_number}_{sanitize_folder_name(project_name)}",
        "chat_history.json",
    )
    local_turns: List[Dict] = []
    if os.path.exists(local_history_path):
        try:
            with open(local_history_path, "r", encoding="utf-8") as f:
                d = json.load(f)
                if isinstance(d, list) and d:
                    local_turns = d
        except Exception:
            local_turns = []

    chat_key = get_s3_chat_key(user_email, project_number, project_name)
    ok2 = True
    total_conv = 0

    if local_turns:
        # Sync existing local turns to S3
        chat_bytes = json.dumps(local_turns, indent=2, ensure_ascii=False).encode("utf-8")
        ok2 = put_s3_object(bucket, chat_key, chat_bytes, "application/json")
        total_conv = len(local_turns)
    else:
        # Check if S3 already has chat history
        existing_s3_raw = get_s3_object(bucket, chat_key)
        if existing_s3_raw and existing_s3_raw.strip() not in (b"", b"[]"):
            try:
                s3_data = json.loads(existing_s3_raw.decode("utf-8"))
                total_conv = len(s3_data) if isinstance(s3_data, list) else 0
            except Exception:
                total_conv = 0
            ok2 = True
        else:
            # Truly brand new project without history
            chat_bytes = json.dumps([], indent=2, ensure_ascii=False).encode("utf-8")
            ok2 = put_s3_object(bucket, chat_key, chat_bytes, "application/json")
            total_conv = 0

    info_data = {
        "project_id": project_id,
        "project_number": project_number,
        "project_name": project_name,
        "description": description,
        "user_id": user_id,
        "user_email": user_email.strip().lower(),
        "created_at": c_at,
        "updated_at": now_iso,
        "status": "active",
        "total_conversations": total_conv,
    }

    # Upload project_info.json
    info_key = get_s3_project_info_key(user_email, project_number, project_name)
    info_bytes = json.dumps(info_data, indent=2, ensure_ascii=False).encode("utf-8")
    ok1 = put_s3_object(bucket, info_key, info_bytes, "application/json")

    return bool(ok1 and ok2)


def save_transcription_to_s3(
    user_email: str,
    project_number: int,
    project_name: str,
    transcription_text: str,
    audio_filename: str = "",
    transcription_filename: Optional[str] = None,
    extra_metadata: Optional[Dict] = None,
) -> Dict[str, str]:
    """
    Saves speech-to-text transcription as a JSON file directly in AWS S3 under:
    <Email id>/<current_project_number>_<project_name>/transcription_<n>.json
    """
    cfg = get_aws_config()
    bucket = cfg.get("bucket_name")
    if not bucket or not cfg.get("is_configured"):
        return {"status": "error", "message": "S3 not configured"}

    prefix = get_s3_chat_prefix(user_email, project_number, project_name)

    if not transcription_filename:
        # Match audio_n naming if available
        match = re.search(r"audio_(\d+)", audio_filename)
        if match:
            num = match.group(1)
            transcription_filename = f"transcription_{num}.json"
        else:
            existing_keys = list_s3_objects_under_prefix(bucket, f"{prefix}transcription_")
            next_num = len(existing_keys) + 1
            transcription_filename = f"transcription_{next_num}.json"

    s3_key = f"{prefix}{transcription_filename}"
    now_iso = datetime.datetime.now(timezone.utc).isoformat()

    transcription_payload = {
        "transcription_id": str(uuid.uuid4()) if "uuid" in globals() else f"tx_{int(datetime.datetime.now().timestamp())}",
        "audio_file": audio_filename,
        "audio_s3_key": f"{prefix}{audio_filename}" if audio_filename else "",
        "transcription": transcription_text,
        "transcribed_text": transcription_text,
        "user_email": user_email.strip().lower(),
        "project_number": project_number,
        "project_name": project_name,
        "created_at": now_iso,
    }
    if extra_metadata:
        transcription_payload.update(extra_metadata)

    body_bytes = json.dumps(transcription_payload, indent=2, ensure_ascii=False).encode("utf-8")
    ok = put_s3_object(bucket, s3_key, body_bytes, "application/json")
    if ok:
        return {
            "status": "uploaded",
            "bucket": bucket,
            "s3_key": s3_key,
            "filename": transcription_filename,
            "size_bytes": len(body_bytes),
        }
    return {"status": "error", "message": f"Failed to upload {s3_key} to S3"}
