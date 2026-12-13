# Building details (type, year, area, state, role, listed)
"""
Building-level facts shown on "My building" and used for legal and funding checks.

Values come from the project's intake form (payload) and can be edited by the user;
edits are stored under the "building" key of questionnaire_answers.json (local + S3).
"""

from services.i18n import num
import json
import re
from datetime import date, datetime, timezone
from typing import Any, Dict, List

from services.chat_service import get_project_questionnaire_answers_path
from services.questionnaire_service import load_questionnaire_answers
from services.s3_storage_service import sync_questionnaire_answers_to_s3

BUILDING_TYPES = [
    "Detached house", "Semi-detached house", "Terraced house",
    "Apartment", "Multi-family house", "Other",
]
LISTED_OPTIONS = ["No", "Yes", "Not sure"]
OWNERSHIP_ROLES = ["Owner-occupier", "Landlord", "Tenant"]
FEDERAL_STATES = [
    "Baden-Württemberg", "Bayern", "Berlin", "Brandenburg", "Bremen", "Hamburg", "Hessen",
    "Mecklenburg-Vorpommern", "Niedersachsen", "Nordrhein-Westfalen", "Rheinland-Pfalz",
    "Saarland", "Sachsen", "Sachsen-Anhalt", "Schleswig-Holstein", "Thüringen",
]

FIELDS = [
    ("building_type", "Building type"),
    ("year_built", "Year built"),
    ("living_area", "Heated living area"),
    ("postal_code", "Postal code"),
    ("city", "City"),
    ("federal_state", "Federal state"),
    ("ownership_role", "Your role"),
    ("listed", "Heritage-protected"),
]


def _payload(project: Dict[str, Any]) -> Dict[str, Any]:
    payload = project.get("payload") or {}
    if not payload and project.get("payload_json"):
        try:
            payload = json.loads(project["payload_json"])
        except Exception:
            payload = {}
    return payload


def _short_type(raw: str) -> str:
    """Maps the long intake list ("Terraced house / Reihenhaus") onto the short list."""
    low = (raw or "").lower()
    if not low:
        return ""
    for key, label in (("terrace", "Terraced house"), ("reihen", "Terraced house"),
                       ("semi-detached", "Semi-detached house"), ("doppel", "Semi-detached house"),
                       ("multi-family", "Multi-family house"), ("mehrfamilien", "Multi-family house"),
                       ("apartment", "Apartment"), ("wohnung", "Apartment"),
                       ("single-family", "Detached house"), ("einfamilien", "Detached house")):
        if key in low:
            return label
    return raw.split(" / ")[0]


def _short_role(raw: str) -> str:
    low = (raw or "").lower()
    if "owner" in low or "eigentümer" in low:
        return "Owner-occupier"
    if "landlord" in low or "vermieter" in low:
        return "Landlord"
    if "tenant" in low or "mieter" in low:
        return "Tenant"
    return ""


def get_building_details(project: Dict[str, Any], answers: Dict[str, Any]) -> Dict[str, Any]:
    """Merged building details: user edits win over intake form values."""
    meta = (_payload(project).get("project_record") or {}).get("project_metadata") or {}
    details = {
        "building_type": _short_type(meta.get("building_type", "")),
        "federal_state": meta.get("federal_state") or "",
        "ownership_role": _short_role(meta.get("ownership_role", "")),
        "city": meta.get("city") or project.get("city") or "",
        "postal_code": meta.get("postal_code") or project.get("postal_code") or "",
    }
    for k, v in (answers.get("building") or {}).items():
        if v not in (None, ""):
            details[k] = v
    return details


def format_value(key: str, value: Any) -> str:
    if value in (None, ""):
        return ""
    if key == "living_area":
        return f"{num(float(value))} m²"
    if key == "year_built":
        return str(int(value))
    return str(value)


def missing_fields(details: Dict[str, Any]) -> List[str]:
    """Labels of the building data still to fill in. All of it is required."""
    missing = [label for key, label in FIELDS if details.get(key) in (None, "")]
    code = str(details.get("postal_code") or "").strip()
    if code and not re.fullmatch(r"\d{5}", code):
        missing.append("Postal code (5 digits)")
    return missing


def engine_metadata(details: Dict[str, Any]) -> Dict[str, Any]:
    """Building facts in the form the deterministic engine expects."""
    meta: Dict[str, Any] = {}
    if details.get("year_built"):
        meta["building_age_years"] = max(0, date.today().year - int(details["year_built"]))
    role = details.get("ownership_role")
    if role:
        meta["ownership_role"] = "owner_occupier" if role == "Owner-occupier" else role.lower()
    return meta


def save_building_details(user_email: str, project_number: int, project_name: str, values: Dict[str, Any]) -> None:
    data = load_questionnaire_answers(user_email, project_number, project_name, sync_from_s3=False)
    building = data.get("building") or {}
    building.update({k: v for k, v in values.items()})
    data["building"] = {k: v for k, v in building.items() if v not in (None, "")}
    data["last_updated"] = datetime.now(timezone.utc).isoformat()
    path = get_project_questionnaire_answers_path(user_email, project_number, project_name)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    try:
        sync_questionnaire_answers_to_s3(user_email, project_number, project_name, data)
    except Exception as err:
        print(f"[BUILDING] S3 sync notice: {err}")
