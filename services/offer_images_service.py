# Before and after images for the three renovation offers
"""
Shows how the user's room could look with the materials of each offer.

Room photos come from:
1. My building uploads (answers["now_twin"]["now_photos_upload_manifest"]),
   stored in data/users/<email>/<n>_<project>/attachments/
2. intake form uploads, stored as img_<n>.<ext> in data/storage_staging/

An image is generated once per photo + offer + look (the fingerprint) and stored as
before_after/offer_<tier>_<fingerprint>.jpg, locally and in S3. It is only generated again
when the photo or something that changes the look changes.
"""

import hashlib
import io
import json
import os
import re
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageOps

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

# Answers from "What do you want to change?" that affect the look.
LOOK_FIELDS = [
    ("dream_design_style", "Style"),
    ("dream_color_palette", "Colours"),
    ("dream_lighting_concept", "Light mood"),
    ("dream_additional_notes", "Other wishes"),
]
MAX_SIDE = 1400  # photos are scaled down to this before they are sent or shown

QUOTA_MESSAGE = ("Your Gemini API key has no quota left for image generation. Image models are not "
                 "included in the free tier: enable billing for the key's project in Google AI Studio "
                 "(https://aistudio.google.com), or try again later.")

_WORKERS = ThreadPoolExecutor(max_workers=3, thread_name_prefix="offer-image")
_JOBS: Dict[str, Future] = {}
_JOBS_LOCK = threading.Lock()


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

_NOT_IN_S3: set = set()


def _restore_from_s3(user_email: str, project_number: int, project_name: str, attach_dir: str, original: str) -> None:
    """Fetches an uploaded photo that isn't on this computer, e.g. after logging in on another one."""
    name = _safe_name(original)
    path = os.path.join(attach_dir, name)
    if not name or path in _NOT_IN_S3:
        return
    try:
        from services.s3_storage_service import get_aws_config, get_s3_attachments_prefix, get_s3_object
        cfg = get_aws_config()
        if not cfg.get("is_configured") or not cfg.get("bucket_name"):
            return
        data = get_s3_object(cfg["bucket_name"], get_s3_attachments_prefix(user_email, project_number, project_name) + name)
        if not data:
            _NOT_IN_S3.add(path)
            return
        with open(path, "wb") as f:
            f.write(data)
    except Exception as err:
        print(f"[OFFER_IMAGES] Could not restore {name}: {err}")


def list_room_photos(
    user_email: str,
    project_number: int,
    project_name: str,
    answers: Dict[str, Any],
    user_id: str = "",
    user_name: str = "",
    project_id: str = "",
) -> List[Dict[str, Any]]:
    """Returns the room photos uploaded as {name, bytes, mime, source}."""
    photos: List[Dict[str, Any]] = []
    seen = set()

    # 1. NowTwin questionnaire uploads
    manifest = (answers.get("now_twin") or {}).get("now_photos_upload_manifest") or []
    attach_dir = get_project_attachments_directory(user_email, project_number, project_name)
    for original in manifest:
        if not any(os.path.isfile(os.path.join(attach_dir, os.path.basename(c))) for c in (original, _safe_name(original))):
            _restore_from_s3(user_email, project_number, project_name, attach_dir, original)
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
                    "source": "My building",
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
        print(f"[OFFER_IMAGES] Could not load intake photos: {err}")

    return photos


def room_photos(user: Dict[str, Any], project: Dict[str, Any], answers: Dict[str, Any]) -> List[Dict[str, Any]]:
    """All room photos of the project. Without one, no offers are shown."""
    return list_room_photos(
        user.get("email", ""), project.get("project_number", 1), project.get("project_name", ""), answers,
        user_id=project.get("user_id", ""), user_name=user.get("full_name", ""), project_id=project.get("id", ""),
    )


def is_readable_photo(data: bytes) -> bool:
    try:
        normalise_photo(data)
        return True
    except Exception:
        return False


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


# ---------------------------------------------------------------------------
# Image generation
# ---------------------------------------------------------------------------

def describe_offer(offer: Any, dream: Dict[str, Any], wishes: Dict[str, Any]) -> str:
    """The change to show: the offer's materials, then the user's style and other wishes."""
    lines = [f"- {m.name}: {m.look}" for m in offer.measures]
    style = [f"- {label}: {_fmt(dream.get(key))}" for key, label in LOOK_FIELDS if _fmt(dream.get(key))]
    style += [f"- {question} {_fmt(answer)}" for question, answer in wishes.items() if _fmt(answer)]
    text = "Change only these parts of the room:\n" + "\n".join(lines)
    if style:
        text += ("\n\nWhat the homeowner asked for. Follow it where it fits the parts above; "
                 "if it conflicts with a material above, the material wins:\n" + "\n".join(style))
    return text


def _build_prompt(change_description: str, must_keep: str) -> str:
    prompt = (
        "Edit this photo of a real room to show how it would look after a renovation.\n"
        "Keep the same camera angle, perspective, image proportions, room geometry, window and door "
        "positions, and furniture. Only change what is described below and keep the result photorealistic. "
        "Do not add text.\n\n"
        f"{change_description.strip()}\n"
    )
    if must_keep:
        prompt += f"\nKeep these elements unchanged: {must_keep}\n"
    return prompt


def generate_after_image(
    photo_bytes: bytes,
    photo_mime: str,
    change_description: str,
    must_keep: str,
    api_key: str,
) -> Tuple[Optional[bytes], str]:
    """
    Sends the room photo and change description to a Gemini image model.
    Returns (image_bytes, mime_type) on success, or (None, error_message).
    """
    try:
        from google import genai
        from google.genai import types
    except ImportError:
        return None, "The google-genai package is not installed. Run: pip install -r requirements.txt"

    client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})
    prompt = _build_prompt(change_description, must_keep)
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
            print(f"[OFFER_IMAGES] Image generation failed on {model}: {err}")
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
        return None, QUOTA_MESSAGE
    return None, last_error


# ---------------------------------------------------------------------------
# One image per offer: cache and background jobs
# ---------------------------------------------------------------------------

def normalise_photo(data: bytes) -> bytes:
    """Upright JPEG of a sensible size (phone photos are large and often stored rotated)."""
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    img.thumbnail((MAX_SIDE, MAX_SIDE))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=85)
    return out.getvalue()


def _images_dir(user_email: str, project_number: int, project_name: str) -> str:
    path = os.path.join(get_project_directory(user_email, project_number, project_name), "before_after")
    os.makedirs(path, exist_ok=True)
    return path


def _s3_target(user_email: str, project_number: int, project_name: str, filename: str) -> Optional[Tuple[str, str]]:
    from services.aws_config import get_aws_config
    from services.s3_storage_service import get_s3_chat_prefix
    cfg = get_aws_config()
    if not (cfg.get("is_configured") and cfg.get("bucket_name")):
        return None
    return cfg["bucket_name"], f"{get_s3_chat_prefix(user_email, project_number, project_name)}before_after/{filename}"


def _make_image(path: str, s3_target: Optional[Tuple[str, str]], photo: bytes, change: str,
                must_keep: str, api_key: str) -> str:
    """Worker: fetches the image from S3 or generates it, and saves it. Returns "" or an error text."""
    from services.s3_storage_service import get_s3_object, put_s3_object
    data = None
    if s3_target:
        try:
            data = get_s3_object(*s3_target)
        except Exception as err:
            print(f"[OFFER_IMAGES] S3 read notice: {err}")
    from_s3 = bool(data)
    if not data:
        raw, result = generate_after_image(photo, "image/jpeg", change, must_keep, api_key)
        if not raw:
            return result
        data = normalise_photo(raw)
    # Write to a temporary name first, so a half-written file is never shown.
    tmp = f"{path}.part"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)
    if s3_target and not from_s3:
        try:
            put_s3_object(s3_target[0], s3_target[1], data, "image/jpeg")
        except Exception as err:
            print(f"[OFFER_IMAGES] S3 save notice: {err}")
    return ""


@dataclass
class OfferImage:
    """Where one offer's image will be stored, and the job making it (if it isn't ready yet)."""
    path: str
    job: Optional[Future] = None

    @property
    def ready(self) -> bool:
        return os.path.isfile(self.path)

    def read(self) -> bytes:
        with open(self.path, "rb") as f:
            return f.read()

    def wait(self) -> str:
        """Blocks until the job is done. Returns "" or an error text."""
        if self.ready or not self.job:
            return ""
        try:
            return self.job.result()
        except Exception as err:
            print(f"[OFFER_IMAGES] Job failed: {err}")
            return "Something went wrong while creating the picture."


def request_offer_image(
    user_email: str,
    project_number: int,
    project_name: str,
    offer_key: str,
    photo: bytes,
    change: str,
    must_keep: str,
    retry: bool = False,
) -> OfferImage:
    """
    Returns the offer's image, starting a background job if it doesn't exist yet.
    A job that is running or has failed is reused, so page reruns never pay twice;
    pass retry=True to try again after a failure.
    """
    fingerprint = hashlib.sha256(photo + f"|{change}|{must_keep}".encode("utf-8")).hexdigest()[:16]
    filename = f"offer_{offer_key}_{fingerprint}.jpg"
    image = OfferImage(os.path.join(_images_dir(user_email, project_number, project_name), filename))
    if image.ready:
        return image
    with _JOBS_LOCK:
        job = _JOBS.get(image.path)
        if job is None or (retry and job.done()):
            api_key = get_gemini_api_key()  # read here: workers have no Streamlit session
            if not api_key:
                job = Future()
                job.set_result("No Gemini API key is configured, so the pictures can't be created.")
            else:
                target = _s3_target(user_email, project_number, project_name, filename)
                job = _WORKERS.submit(_make_image, image.path, target, photo, change, must_keep, api_key)
            _JOBS[image.path] = job
        image.job = job
    return image
