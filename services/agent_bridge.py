# Bridge between the team's Streamlit frontend and the PydanticAI agent pipeline in ai_backend/
"""
The frontend stores a project as building details + 'now_twin' (the room today) + 'dream_twin' (what the
user wants). The agent pipeline (ai_backend/pipeline) expects one validated `RoomRequest`.
This module is the only place that translates between the two, so neither side has to change.

    frontend project  --to_room_request()-->  RoomRequest  --run_agents()-->  orchestrator.run()  -->  results

The LLM steps run on the remote Ollama server configured in ai_backend/.env (OLLAMA_URL, LLM_MODEL);
cost and schedule are deterministic Python on this laptop.
"""

import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

AI_BACKEND = Path(__file__).resolve().parents[1] / "ai_backend"
if str(AI_BACKEND) not in sys.path:
    sys.path.insert(0, str(AI_BACKEND))

from services.building_service import engine_metadata                     # noqa: E402
from services.deterministic_engine import compute_renovation_plan          # noqa: E402
from services.plan_service import budget_limit, planned_work               # noqa: E402

_FLAT_TYPES = ("apartment", "multi-family")


def _building_type(raw: str) -> str:
    return "Flat" if any(t in (raw or "").lower() for t in _FLAT_TYPES) else "House"


def _building_age(year_built: Any) -> str:
    try:
        return "Old (before 1990)" if int(year_built) < 1990 else "New (1990 or later)"
    except (TypeError, ValueError):
        return "Old (before 1990)"          # unknown: assume the older (more cautious) case


def _year(raw: Any) -> Optional[int]:
    """Year built for the Risk agent; None if missing or not a plausible year."""
    try:
        year = int(raw)
    except (TypeError, ValueError):
        return None
    return year if 1000 <= year <= 2100 else None


def risk_check(request):
    """'Before you start' rules on the digital twin. Code only (no LLM), so it works when the model server is offline."""
    from pipeline import risk_agent
    return risk_agent.check(request)


def _window_type(now: Dict[str, Any]) -> str:
    text = " ".join(str(v) for k, v in now.items() if "window" in k).lower()
    for word, label in (("triple", "Triple glazed"), ("double", "Double glazed"), ("single", "Single glazed")):
        if word in text:
            return label
    return "Not sure"


def _heating(now: Dict[str, Any]) -> str:
    text = " ".join(str(v) for k, v in now.items() if "heat" in k).lower()
    for word, label in (("heat pump", "Heat pump"), ("district", "District heating"), ("gas", "Gas"),
                        ("oil", "Oil"), ("electric", "Electric")):
        if word in text:
            return label
    return "None / not sure"


def _describe(project: Dict[str, Any], dream: Dict[str, Any], work: List[str]) -> str:
    """The user's wish in words, for the Scope agent: description + chosen work + dream answers."""
    parts = [project.get("description") or ""]
    if work:
        parts.append("Work to do: " + ", ".join(work) + ".")
    for key, value in dream.items():
        if key.startswith("dream_") and key != "dream_scope" and value not in (None, "", [], {}):
            shown = ", ".join(map(str, value)) if isinstance(value, list) else str(value)
            parts.append(f"{key.removeprefix('dream_').replace('_', ' ')}: {shown}.")
    text = " ".join(p.strip() for p in parts if p and p.strip())
    return text if len(text) >= 5 else f"Renovate the {project.get('project_name') or 'room'}."


def to_room_request(project: Dict[str, Any], building: Dict[str, Any], answers: Dict[str, Any]):
    """Frontend project -> RoomRequest. Returns (request, assumptions) so the UI can show what was assumed."""
    from pipeline.risk_matrix import MOULD_ANSWERS
    from pipeline.schemas import RoomRequest

    now, dream = answers.get("now_twin") or {}, answers.get("dream_twin") or {}
    assumptions: List[str] = []
    boq = compute_renovation_plan(now_twin=now, dream_twin={}, building_metadata=engine_metadata(building)
                                  ).bill_of_quantities                   # same room size the offers use
    area = min(max(float(boq.floor_area_m2), 3.5), 99.0)
    if not now.get("now_floor_area"):
        assumptions.append(f"room size {area:g} m² (not given on My building)")
    work, _, _ = planned_work(dream, project.get("project_name", ""), project.get("description", ""))
    role = building.get("ownership_role") or ""
    budget = budget_limit(dream.get("dream_budget_scope"))
    city = building.get("city") or "Frankfurt am Main"
    if building.get("federal_state") and building["federal_state"] != "Hessen":
        assumptions.append(f"the legal documents cover Hessen and federal law, not {building['federal_state']}")

    request = RoomRequest(
        building_type=_building_type(building.get("building_type", "")),
        building_age=_building_age(building.get("year_built")),
        occupancy="People living in it",
        tenure="Rented" if role == "Tenant" else "Own",
        city=city,
        room_name=(project.get("project_name") or "Room")[:80].ljust(2),
        floor_area=area,
        ceiling_height_m=min(max(float(now.get("now_ceiling_height") or 2.5), 2.1), 4.9),
        windows_count=min(max(int(now.get("now_window_count") or 1), 0), 10),
        window_type=_window_type(now),
        heating=_heating(now),
        query=_describe(project, dream, work),
        budget_eur=budget if budget and budget >= 500 else None,
        year_built=_year(building.get("year_built")),
        floor_covering=(str(now.get("now_floor_covering")).strip() or None) if now.get("now_floor_covering") else None,
        defects=[str(d) for d in (now.get("now_existing_defects") or []) if d],
        mould_category=MOULD_ANSWERS.get(str(now.get("now_mould_size") or "")),
    )
    if role == "Landlord":
        assumptions.append("a landlord is treated like an owner for grants")
    return request, assumptions


def run_agents(request, listener: Optional[Callable[[Dict], None]] = None) -> Tuple[str, Any, List[Dict]]:
    """Run the full agent workflow (planner -> scope -> regulations -> cost -> schedule).
    The 'after' picture is not requested here: the Renovation plan page already makes three of them."""
    from pipeline import orchestrator
    return orchestrator.run(request, None, "image/jpeg", listener=listener, want_image=False)


def backend_status() -> Dict[str, Any]:
    """Is the remote model reachable, and is the search index there? Used by the page's status line."""
    import httpx
    from pipeline import rag
    from pipeline.config import LLM_MODEL, OLLAMA_URL

    status: Dict[str, Any] = {"model": LLM_MODEL, "ollama_ok": False, "model_ok": False, "chunks": 0}
    try:
        names = [m["name"] for m in httpx.get(f"{OLLAMA_URL}/api/tags", timeout=4).json()["models"]]
        status.update(ollama_ok=True, model_ok=LLM_MODEL in names)
    except Exception as exc:
        status["error"] = f"Model server not reachable ({type(exc).__name__})"
    try:
        status["chunks"] = rag.index_size()
    except Exception as exc:
        status["index_error"] = f"{type(exc).__name__}: {exc}"
    return status
