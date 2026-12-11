# The five-step renovation journey shown in the workspace and project list
"""Where a project stands: describe the room, choose changes, look at the three offers,
compare contractor quotes, ready for craftsmen."""

from typing import Dict

JOURNEY = [
    "Describe your room",
    "Choose what to change",
    "See your three offers",
    "Compare contractor quotes",
    "Ready for craftsmen",
]


def journey_step(answers: Dict, documents: Dict) -> int:
    """1-based step the project is on."""
    now, dream = answers.get("now_twin") or {}, answers.get("dream_twin") or {}
    if not now:
        return 1
    if not dream:
        return 2
    quotes = [d for d in documents.get("documents", []) if d.get("doc_type") == "Quote"]
    if not quotes:
        return 3
    if not documents.get("selected_offers"):
        return 4
    return 5
