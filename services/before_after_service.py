# Before & After Visualisation Service
"""
Builds AI-generated "after" previews of a room from the photos uploaded during
Data Collection.

Photo sources (room photos only, moodboard/inspiration images are excluded):
1. NowTwin questionnaire uploads (answers["now_twin"]["now_photos_upload_manifest"]),
   stored in data/users/<email>/<n>_<project>/attachments/
2. 6-step intake wizard uploads, stored as img_<n>.<ext> in data/storage_staging/

Generated previews are stored in data/users/<email>/<n>_<project>/before_after/
together with a renders.json index, and mirrored to S3 under the same prefix.
"""

import json
import os
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from services.chat_service import get_project_attachments_directory, get_project_directory
from services.gemini_service import get_gemini_api_key

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp")
DEFAULT_IMAGE_MODEL = os.getenv("GEMINI_IMAGE_MODEL", "gemini-3.1-flash-image")
FALLBACK_IMAGE_MODELS = ["gemini-2.5-flash-image", "gemini-3-pro-image"]

# DreamTwin answers that describe the target look of the room.
DREAM_FIELDS = [
    ("dream_scope", "Parts to renovate"),
    ("dream_design_style", "Design style"),
    ("dream_color_palette", "Colour palette"),
    ("dream_color_custom", "Custom colours"),
    ("dream_flooring_choice", "Flooring"),
    ("dream_wall_coating", "Walls"),
    ("dream_baseboards", "Baseboards"),
    ("dream_window_shading_goal", "Window shading"),
    ("dream_storage_requirements", "Storage"),
    ("dream_lighting_concept", "Lighting"),
    ("dream_functional_zones", "Functional zones"),
    ("dream_additional_notes", "Notes"),
]


def _mime_for(filename: str) -> str:
    lower = filename.lower()
    if lower.endswith(".png"):
        return "image/png"
    if lower.endswith(".webp"):
        return "image/webp"
    return "image/jpeg"


def _safe_name(filename: str) -> str:
    """Mirrors the filename sanitisation used by save_attachment_locally."""
    return re.sub(r'[/\\?%*:|"<> ]', "_", os.path.basename(filename).strip())


def _fmt(value: Any) -> str:
    if isinstance(value, list):
        return ", ".join(str(v) for v in value if v not in (None, ""))
    return str(value).strip() if value not in (None, "") else ""


# ---------------------------------------------------------------------------
# Room photos
# ---------------------------------------------------------------------------

def list_room_photos(
    user_email: str,
    project_number: int,
    project_name: str,
    answers: Dict[str, Any],
    user_id: str = "",
    user_name: str = "",
    project_id: str = "",
) -> List[Dict[str, Any]]:
    """Returns the room photos uploaded in Data Collection as {name, bytes, mime, source}."""
    photos: List[Dict[str, Any]] = []
    seen = set()

    # 1. NowTwin questionnaire uploads
    manifest = (answers.get("now_twin") or {}).get("now_photos_upload_manifest") or []
    attach_dir = get_project_attachments_directory(user_email, project_number, project_name)
    for original in manifest:
        for candidate in (original, _safe_name(original)):
            path = os.path.join(attach_dir, os.path.basename(candidate))
            if path in seen or not os.path.isfile(path):
                continue
            if not path.lower().endswith(IMAGE_EXTENSIONS):
                continue
            with open(path, "rb") as f:
                photos.append({
                    "name": os.path.basename(path),
                    "bytes": f.read(),
                    "mime": _mime_for(path),
                    "source": "Room questionnaire",
                })
            seen.add(path)
            break

    # 2. Intake wizard uploads
    try:
        from services.storage_prep_service import load_staged_project_images
        staged = load_staged_project_images(
            user_id=user_id,
            email=user_email,
            project_number=project_number,
            user_name=user_name,
            project_id=project_id,
        )
        for p in staged:
            if p.get("name", "").lower().endswith(IMAGE_EXTENSIONS) and p.get("bytes"):
                photos.append({
                    "name": p["name"],
                    "bytes": p["bytes"],
                    "mime": p.get("type") or _mime_for(p["name"]),
                    "source": "Intake form",
                })
    except Exception as err:
        print(f"[BEFORE_AFTER] Could not load intake photos: {err}")

    return photos


# ---------------------------------------------------------------------------
# Change description
# ---------------------------------------------------------------------------

def build_default_change_description(project: Dict[str, Any], answers: Dict[str, Any]) -> str:
    """Builds a starting description of the planned change from the DreamTwin answers."""
    dream = answers.get("dream_twin") or {}
    lines = []
    for key, label in DREAM_FIELDS:
        value = _fmt(dream.get(key))
        if value:
            lines.append(f"{label}: {value}")

    if not lines:
        payload = project.get("payload") or {}
        if not payload and project.get("payload_json"):
            try:
                payload = json.loads(project["payload_json"])
            except Exception:
                payload = {}
        intake_dream = (payload.get("project_record") or {}).get("dream_twin_envisioned") or {}
        for key, label in [
            ("target_style", "Design style"),
            ("target_floor", "Flooring"),
            ("target_walls", "Walls"),
            ("target_window", "Windows"),
            ("built_in_storage", "Storage"),
        ]:
            value = _fmt(intake_dream.get(key))
            if value:
                lines.append(f"{label}: {value}")

    if not lines and project.get("description"):
        lines.append(project["description"])
    return "\n".join(lines)


def get_must_keep_elements(project: Dict[str, Any], answers: Dict[str, Any]) -> str:
    """Elements the user wants to keep unchanged (DreamTwin answer or intake guardrails)."""
    value = _fmt((answers.get("dream_twin") or {}).get("dream_must_keep"))
    if value:
        return value
    payload = project.get("payload") or {}
    if not payload and project.get("payload_json"):
        try:
            payload = json.loads(project["payload_json"])
        except Exception:
            payload = {}
    guard = (payload.get("project_record") or {}).get("project_guardrails") or {}
    return _fmt(guard.get("must_keep_elements"))


def get_room_facts(answers: Dict[str, Any]) -> List[Tuple[str, str]]:
    """Key facts about the current room for the side panel."""
    now = answers.get("now_twin") or {}
    dream = answers.get("dream_twin") or {}
    facts = []
    if now.get("now_floor_area"):
        facts.append(("Floor area", f"{now['now_floor_area']} m²"))
    if now.get("now_ceiling_height"):
        facts.append(("Ceiling height", f"{now['now_ceiling_height']} m"))
    if dream.get("dream_budget_scope"):
        facts.append(("Budget", _fmt(dream["dream_budget_scope"])))
    if dream.get("dream_timeline"):
        facts.append(("Timeline", _fmt(dream["dream_timeline"])))
    return facts


# ---------------------------------------------------------------------------
# Image generation
# ---------------------------------------------------------------------------

def _build_prompt(change_description: str, must_keep: str, variant_hint: str = "") -> str:
    prompt = (
        "Edit this photo of a real room to show how it would look after a renovation.\n"
        "Keep the same camera angle, perspective, room geometry, window and door positions, "
        "and lighting conditions. Only change what the renovation below describes, and keep "
        "the result photorealistic.\n\n"
        f"Planned renovation:\n{change_description.strip()}\n"
    )
    if must_keep:
        prompt += f"\nKeep these elements unchanged: {must_keep}\n"
    if variant_hint:
        prompt += f"\n{variant_hint}\n"
    return prompt


def generate_after_image(
    photo_bytes: bytes,
    photo_mime: str,
    change_description: str,
    must_keep: str = "",
    variant_hint: str = "",
) -> Tuple[Optional[bytes], str]:
    """
    Sends the room photo and change description to a Gemini image model.
    Returns (image_bytes, mime_type) on success, or (None, error_message).
    """
    api_key = get_gemini_api_key()
    if not api_key:
        return None, "No Gemini API key is configured. Add GEMINI_API_KEY to your .env file."

    try:
        from google import genai
        from google.genai import types
    except ImportError:
        return None, "The google-genai package is not installed. Run: pip install -r requirements.txt"

    client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})
    prompt = _build_prompt(change_description, must_keep, variant_hint)
    contents = [
        types.Part.from_bytes(data=photo_bytes, mime_type=photo_mime),
        prompt,
    ]
    config = types.GenerateContentConfig(response_modalities=["TEXT", "IMAGE"])

    models = [DEFAULT_IMAGE_MODEL] + [m for m in FALLBACK_IMAGE_MODELS if m != DEFAULT_IMAGE_MODEL]
    last_error = "The model did not return an image."
    quota_hit = False
    for model in models:
        try:
            response = client.models.generate_content(model=model, contents=contents, config=config)
        except Exception as err:
            print(f"[BEFORE_AFTER] Image generation failed on {model}: {err}")
            if "RESOURCE_EXHAUSTED" in str(err) or "429" in str(err):
                quota_hit = True
            last_error = f"{model}: {str(err)[:300]}"
            continue

        text_parts = []
        for candidate in response.candidates or []:
            for part in (candidate.content.parts if candidate.content else None) or []:
                inline = getattr(part, "inline_data", None)
                if inline and inline.data:
                    return inline.data, inline.mime_type or "image/png"
                if getattr(part, "text", None):
                    text_parts.append(part.text)
        if text_parts:
            last_error = f"{model} returned no image: {' '.join(text_parts)[:300]}"

    if quota_hit:
        return None, (
            "Your Gemini API key has no quota left for image generation. Image models are not "
            "included in the free tier: enable billing for the key's project in Google AI Studio "
            "(https://aistudio.google.com), or try again later."
        )
    return None, last_error


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------

def _renders_dir(user_email: str, project_number: int, project_name: str) -> str:
    path = os.path.join(get_project_directory(user_email, project_number, project_name), "before_after")
    os.makedirs(path, exist_ok=True)
    return path


def _index_path(user_email: str, project_number: int, project_name: str) -> str:
    return os.path.join(_renders_dir(user_email, project_number, project_name), "renders.json")


def load_renders(user_email: str, project_number: int, project_name: str) -> List[Dict[str, Any]]:
    """Returns saved previews (newest first) whose image files still exist."""
    path = _index_path(user_email, project_number, project_name)
    if not os.path.exists(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return []
    folder = _renders_dir(user_email, project_number, project_name)
    renders = [r for r in data if os.path.isfile(os.path.join(folder, r.get("after_file", "")))]
    return sorted(renders, key=lambda r: r.get("created_at", ""), reverse=True)


def _write_index(user_email: str, project_number: int, project_name: str, renders: List[Dict]) -> None:
    with open(_index_path(user_email, project_number, project_name), "w", encoding="utf-8") as f:
        json.dump(renders, f, indent=2, ensure_ascii=False)


def save_render(
    user_email: str,
    project_number: int,
    project_name: str,
    before_name: str,
    after_bytes: bytes,
    after_mime: str,
    change_description: str,
) -> Dict[str, Any]:
    """Saves a generated preview locally, mirrors it to S3, and records it in renders.json."""
    folder = _renders_dir(user_email, project_number, project_name)
    ext = ".jpg" if "jpeg" in after_mime else ".png"
    render_id = uuid.uuid4().hex[:10]
    after_file = f"after_{render_id}{ext}"
    with open(os.path.join(folder, after_file), "wb") as f:
        f.write(after_bytes)

    record = {
        "id": render_id,
        "before_file": before_name,
        "after_file": after_file,
        "after_mime": after_mime,
        "change_description": change_description,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    renders = load_renders(user_email, project_number, project_name)
    renders.append(record)
    _write_index(user_email, project_number, project_name, renders)

    try:
        from services.aws_config import get_aws_config
        from services.s3_storage_service import get_s3_chat_prefix, put_s3_object
        cfg = get_aws_config()
        if cfg.get("is_configured") and cfg.get("bucket_name"):
            prefix = f"{get_s3_chat_prefix(user_email, project_number, project_name)}before_after/"
            put_s3_object(cfg["bucket_name"], prefix + after_file, after_bytes, after_mime)
            put_s3_object(
                cfg["bucket_name"],
                prefix + "renders.json",
                json.dumps(renders, indent=2, ensure_ascii=False).encode("utf-8"),
                "application/json",
            )
    except Exception as err:
        print(f"[BEFORE_AFTER] S3 sync notice: {err}")

    return record


def read_render_image(user_email: str, project_number: int, project_name: str, after_file: str) -> Optional[bytes]:
    path = os.path.join(_renders_dir(user_email, project_number, project_name), os.path.basename(after_file))
    if not os.path.isfile(path):
        return None
    with open(path, "rb") as f:
        return f.read()


def delete_render(user_email: str, project_number: int, project_name: str, render_id: str) -> None:
    """Removes a preview locally (S3 copy is left as an archive)."""
    folder = _renders_dir(user_email, project_number, project_name)
    renders = load_renders(user_email, project_number, project_name)
    keep = []
    for r in renders:
        if r.get("id") == render_id:
            try:
                os.remove(os.path.join(folder, r["after_file"]))
            except OSError:
                pass
        else:
            keep.append(r)
    _write_index(user_email, project_number, project_name, keep)
