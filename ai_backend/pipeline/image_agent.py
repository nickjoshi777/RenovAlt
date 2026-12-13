"""Image-generation agent: edits the user's room photo into the renovated look using Gemini."""
import time

from pipeline.config import GEMINI_API_KEY, GEMINI_IMAGE_MODEL, OUTPUT_DIR
from pipeline.schemas import ImageResult, RoomRequest


def build_prompt(room: RoomRequest) -> str:
    return (
        f"Edit this photo of a {room.room_name} so it shows the room AFTER renovation. "
        f"The owner's wish: \"{room.query}\". "
        "Keep the room's geometry, perspective, window and door positions and the camera angle exactly the same. "
        "Change only the surfaces and finishes the wish mentions. Photorealistic interior photograph, natural light."
    )


def generate(room: RoomRequest, photo: bytes | None, mime: str = "image/jpeg") -> ImageResult:
    prompt = build_prompt(room)
    if not GEMINI_API_KEY:
        return ImageResult(prompt=prompt, error="GEMINI_API_KEY is not set in demo/.env")
    if not photo:
        return ImageResult(prompt=prompt, error="No room photo uploaded, so there is nothing to edit.")
    try:
        from google import genai
        from google.genai import types
        client = genai.Client(api_key=GEMINI_API_KEY)
        resp = client.models.generate_content(
            model=GEMINI_IMAGE_MODEL,
            contents=[prompt, types.Part.from_bytes(data=photo, mime_type=mime)],
        )
        for cand in resp.candidates or []:
            for part in cand.content.parts or []:
                if getattr(part, "inline_data", None) and part.inline_data.data:
                    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
                    path = OUTPUT_DIR / f"new_look_{int(time.time())}.png"
                    path.write_bytes(part.inline_data.data)
                    return ImageResult(path=str(path), prompt=prompt)
        return ImageResult(prompt=prompt, error="Gemini returned no image (it may have refused or answered in text).")
    except Exception as exc:  # network, quota, wrong model name ...
        return ImageResult(prompt=prompt, error=f"{type(exc).__name__}: {exc}")
