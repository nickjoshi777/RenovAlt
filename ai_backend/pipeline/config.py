"""Central settings for the demo. Everything local; no AWS."""
import os
from pathlib import Path
from dotenv import load_dotenv

DEMO_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(DEMO_ROOT / ".env")

PARSED_DIR = DEMO_ROOT / "parsed"                      # the 7 documents already parsed by Docling (copied in)
KNOWLEDGE_DIR = DEMO_ROOT / "knowledge"                # drop NEW documents here (.pdf or .md)
QDRANT_PATH = DEMO_ROOT / "qdrant_data"                # embedded Qdrant (no server / Docker needed)
OUTPUT_DIR = DEMO_ROOT / "outputs"
COST_CATALOG = DEMO_ROOT / "data" / "cost_catalog.json"
SCHEDULE_RULES = DEMO_ROOT / "data" / "schedule_rules.json"
COST_PACKAGES = DEMO_ROOT / "data" / "cost_packages.json"

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")
LLM_MODEL = os.getenv("LLM_MODEL", "qwen2.5:3b")
EMBED_MODEL = os.getenv("EMBED_MODEL", "bge-m3")
EMBED_DIM = 1024
COLLECTION = "demo_legal"

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_IMAGE_MODEL = os.getenv("GEMINI_IMAGE_MODEL", "gemini-2.5-flash-image")

# Run the 3 independent steps at the same time (image alongside the chain, legal translations together,
# risk wording + cost advisor together). The ORDER of the other steps never changes. Set PARALLEL_STEPS=0 in .env
# to run everything one after another (for comparison / timing experiments).
PARALLEL_STEPS = os.getenv("PARALLEL_STEPS", "1").strip().lower() not in ("0", "false", "no", "off")
