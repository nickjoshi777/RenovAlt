"""REAL A/B timing: sequential vs parallel on the real Ollama server (mistral), Juli's request, no picture
(the team app never asks for one). Runs alternate S, P, S, P. Uses a COPY of the search index so the running
app and the real index are not touched. Writes one JSON line per run to results.jsonl."""
import asyncio
import json
import sys
import time
from pathlib import Path

ROOT = Path(sys.argv[1])                       # ...\RenovAIte_merged
INDEX_COPY = Path(sys.argv[2])                 # copy of ai_backend\qdrant_data
OUT = Path(sys.argv[3])
RUNS = sys.argv[4] if len(sys.argv) > 4 else "SPSP"
sys.path.insert(0, str(ROOT / "ai_backend"))

from pipeline import config, orchestrator, rag     # noqa: E402
from pipeline.schemas import RoomRequest           # noqa: E402

rag.QDRANT_PATH = INDEX_COPY                       # rag imported the name; patch where it is used
config.QDRANT_PATH = INDEX_COPY

JULI = dict(building_type="Flat", building_age="Old (before 1990)", occupancy="People living in it", tenure="Rented",
            city="Frankfurt am Main", room_name="Bedroom", floor_area=14, windows_count=1, year_built=1965,
            query="My bedroom is old and the walls are cracked. What will it cost, how long will it take to paint "
                  "pink and make it esthetic look?", budget_eur=4000)


def one(mode: str) -> dict:
    config.PARALLEL_STEPS = mode == "P"
    t = time.perf_counter()
    answer, deps, steps = asyncio.run(orchestrator.run_async(RoomRequest(**JULI), None, "image/jpeg", want_image=False))
    wall = round(time.perf_counter() - t, 1)
    r = deps.results
    reg = r.get("regulations")
    findings = reg.findings if reg else []
    return {
        "mode": "parallel" if mode == "P" else "sequential", "wall_s": wall, "timings": r.get("timings", {}),
        "model": config.LLM_MODEL, "plan_source": r.get("plan_source"),
        "agents": [s["agent"] for s in steps], "jobs": r["scope"].items if r.get("scope") else None,
        "passages": len(findings),
        "translations_failed": sum("translation failed" in f.statement for f in findings),
        "risk_flags": len(r["risk"].flags) if r.get("risk") else 0,
        "risk_explained_by": r["risk"].explained_by if r.get("risk") else None,
        "advised_by": r["packages"].advised_by if r.get("packages") else None,
        "answer": answer,
    }


for i, m in enumerate(RUNS, 1):
    print(f"run {i}/{len(RUNS)} {m} ...", flush=True)
    try:
        row = one(m)
    except Exception as exc:
        row = {"mode": m, "error": f"{type(exc).__name__}: {exc}"}
    row["run"] = i
    with OUT.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(json.dumps({k: row.get(k) for k in ("mode", "wall_s", "timings", "passages", "translations_failed",
                                              "risk_explained_by", "advised_by", "error")}, ensure_ascii=False),
          flush=True)
