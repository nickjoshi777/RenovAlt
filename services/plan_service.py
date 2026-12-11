# Renovation plan: three offers with different materials and prices
"""
Turns the answers from My building into three offers (Budget, Balanced, Premium).

Each offer covers the same work with a different material per item. Prices come from
services/offer_catalog.py and quantities from the deterministic engine; no AI is involved.
Windows also get the legal check and the BEG grant for their U-value.
"""

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from services.building_service import engine_metadata
from services.deterministic_engine import (
    calculate_beg_em_grant,
    calculate_cost_range,
    calculate_flooring_order_quantity,
    check_gmodg_compliance,
    compute_renovation_plan,
)
from services.offer_catalog import (
    FLOORS,
    HEATING,
    LIGHTING,
    STORAGE,
    STORAGE_WIDTH_M,
    TIERS,
    WALLS,
    WET_ROOM_SEALING,
    WINDOWS,
    Material,
)
from services.questionnaire_service import detect_topics

BEG_WINDOW_UW = 0.95

# "What do you want to renovate?" option -> (measure key, name shown, share of labour in the price)
WORK: Dict[str, Tuple[str, str, float]] = {
    "Windows": ("windows", "Windows", 0.45),
    "Heating": ("heating", "Heating", 0.50),
    "Lighting": ("lighting", "Lighting", 0.60),
    "Walls & paint": ("walls", "Walls", 0.70),
    "Floor": ("flooring", "Floor", 0.55),
    "Storage": ("storage", "Storage", 0.50),
}
_TOPIC_TO_WORK = {"floor": "Floor", "walls": "Walls & paint", "windows": "Windows",
                  "lighting": "Lighting", "heating": "Heating"}
_WET_WORDS = ("bath", "shower", "toilet", "wc", "badezimmer", "dusche", "gäste-bad")

BUDGET_LIMITS = {"Under €5,000": 5000, "€5,000 – €10,000": 10000, "€10,000 – €20,000": 20000}


@dataclass
class Measure:
    key: str
    name: str
    material: str
    look: str
    quantity: str
    cost_min: float
    cost_max: float
    labour_min: float
    labour_max: float
    legal: str = ""
    legal_ok: bool = True
    grant_min: float = 0.0
    grant_max: float = 0.0


@dataclass
class Offer:
    key: str
    number: int
    name: str
    tagline: str
    measures: List[Measure] = field(default_factory=list)

    @property
    def cost_min(self) -> float:
        return sum(m.cost_min for m in self.measures)

    @property
    def cost_max(self) -> float:
        return sum(m.cost_max for m in self.measures)

    @property
    def grant_min(self) -> float:
        return sum(m.grant_min for m in self.measures)

    @property
    def grant_max(self) -> float:
        return sum(m.grant_max for m in self.measures)


@dataclass
class OfferSet:
    offers: List[Offer] = field(default_factory=list)
    work: List[str] = field(default_factory=list)
    work_from_description: bool = False
    floor_area: float = 0.0
    wall_area: float = 0.0
    assumptions: List[str] = field(default_factory=list)
    budget_limit: Optional[int] = None
    owner_occupier: bool = True
    building_age: Optional[int] = None

    def tax_notes(self) -> List[str]:
        notes = []
        if "Windows" in self.work:
            if self.owner_occupier and (self.building_age is None or self.building_age >= 10):
                notes.append("For the windows you can use either the BEG grant or the § 35c tax reduction "
                             "(20 % of eligible costs over three years), not both for the same measure.")
            else:
                notes.append("The § 35c tax reduction needs an owner-occupied building older than 10 years, "
                             "so for the windows only the BEG grant applies.")
        if any(w != "Windows" for w in self.work):
            notes.append("For craftsman work, § 35a allows 20 % of the labour costs, up to €1,200 per year. "
                         "Pay by bank transfer and keep invoices that show labour separately.")
        return notes


def is_wet_room(project_name: str, description: str = "") -> bool:
    # "bad" only as a whole word: "Abad" or "bad condition" must not turn a bedroom into a bathroom.
    name = (project_name or "").lower()
    return any(w in name for w in _WET_WORDS) or "bad" in name.replace("-", " ").split()


def planned_work(dream: Dict[str, Any], project_name: str, description: str = "") -> Tuple[List[str], bool]:
    """
    What to price, in order of work. Returns (work, taken_from_description): if the user has not
    answered "What do you want to renovate?", it is read from the project name and description.
    """
    scope = [s for s in dream.get("dream_scope") or [] if s in WORK]
    inferred = not scope
    if inferred:
        topics = detect_topics(project_name, description)
        scope = [work for topic, work in _TOPIC_TO_WORK.items() if topic in topics]
    if str(dream.get("dream_flooring_choice") or "").startswith("Keep current"):
        scope = [s for s in scope if s != "Floor"]
    if str(dream.get("dream_lighting_concept") or "").startswith("Keep current"):
        scope = [s for s in scope if s != "Lighting"]
    return [w for w in WORK if w in scope], inferred


def _measure(work: str, mat: Material, quantity: float, label: str,
             extra: Tuple[float, float] = (0.0, 0.0)) -> Measure:
    key, name, labour = WORK[work]
    cost = calculate_cost_range(quantity, mat.price_min + extra[0], mat.price_max + extra[1],
                                fixed_items=mat.fixed, labor_share=labour)
    m = Measure(key=key, name=name, material=mat.name, look=mat.look, quantity=label,
                cost_min=cost.min_total, cost_max=cost.max_total,
                labour_min=cost.min_labor, labour_max=cost.max_labor)
    if mat.uw:
        legal = check_gmodg_compliance("window", mat.uw)
        m.legal_ok = legal.is_compliant
        m.legal = (f"Uw {mat.uw:.2f} · " + ("meets" if legal.is_compliant else "above")
                   + f" the legal limit of {legal.statutory_limit:.2f}")
        grant = calculate_beg_em_grant("window", mat.uw, cost.min_total, cost.max_total)
        if grant.is_eligible:
            m.grant_min, m.grant_max = grant.grant_eur_min, grant.grant_eur_max
    return m


def build_offers(
    now: Dict[str, Any],
    dream: Dict[str, Any],
    building: Dict[str, Any],
    project_name: str = "",
    description: str = "",
) -> OfferSet:
    """The three offers. `offers` is empty if nothing to renovate is known yet."""
    meta = engine_metadata(building)
    boq = compute_renovation_plan(now_twin=now, dream_twin={}, building_metadata=meta).bill_of_quantities
    work, inferred = planned_work(dream, project_name, description)
    wet = is_wet_room(project_name, description)
    area, walls = boq.floor_area_m2, boq.net_wall_area_m2
    windows = int(now.get("now_window_count") or 1)

    result = OfferSet(
        work=work, work_from_description=inferred, floor_area=area, wall_area=walls,
        budget_limit=BUDGET_LIMITS.get(dream.get("dream_budget_scope")),
        owner_occupier=meta.get("ownership_role", "owner_occupier") == "owner_occupier",
        building_age=meta.get("building_age_years"),
    )
    if not work:
        return result

    uses_size = {"Floor", "Walls & paint", "Lighting", "Heating"} & set(work)
    if uses_size and not now.get("now_floor_area"):
        result.assumptions.append(f"a typical {area:g} m² room, because the room size is missing")
    if "Walls & paint" in work and not now.get("now_ceiling_height"):
        result.assumptions.append("a 2.5 m ceiling")
    if "Windows" in work and not now.get("now_window_count"):
        result.assumptions.append("one standard window")
    if "Storage" in work:
        result.assumptions.append(f"a cupboard {STORAGE_WIDTH_M:g} m wide")

    family = str(dream.get("dream_flooring_choice") or "")
    if family not in FLOORS:
        family = "Tiles" if wet else "mixed"
    sealing = WET_ROOM_SEALING if wet and family == "Tiles" else (0.0, 0.0)
    spots = max(4, math.ceil(area / 2.5))

    for i, (key, name, tagline) in enumerate(TIERS):
        offer = Offer(key=key, number=i + 1, name=name, tagline=tagline)
        for w in work:
            if w == "Floor":
                mat = FLOORS[family][i]
                _, order = calculate_flooring_order_quantity(area, mat.pattern)
                label = f"{area:g} m², order {order:g} m² incl. offcuts" + (", incl. sealing" if any(sealing) else "")
                offer.measures.append(_measure(w, mat, order, label, sealing))
            elif w == "Walls & paint":
                offer.measures.append(_measure(w, WALLS["wet" if wet else "dry"][i], walls, f"{walls:.0f} m² of wall"))
            elif w == "Windows":
                offer.measures.append(_measure(w, WINDOWS[i], windows, f"{windows} window{'s' if windows != 1 else ''}"))
            elif w == "Lighting":
                count = 1 if i == 0 else spots
                offer.measures.append(_measure(w, LIGHTING[i], count, "1 light" if i == 0 else f"{count} spotlights"))
            elif w == "Heating":
                qty, label = (area, f"{area:g} m²") if i == 2 else (1, "1 radiator")
                offer.measures.append(_measure(w, HEATING[i], qty, label))
            elif w == "Storage":
                offer.measures.append(_measure(w, STORAGE[i], STORAGE_WIDTH_M, f"{STORAGE_WIDTH_M:g} m wide"))
        result.offers.append(offer)
    return result


def offers_for_chat(offer_set: OfferSet) -> Dict[str, Any]:
    """The offers as plain data for the assistant, so it quotes the same prices the page shows."""
    return {
        "note": "The three estimated offers shown on the Renovation plan page. Not binding quotes. "
                "Quote these amounts exactly; do not calculate new ones.",
        "assumptions": offer_set.assumptions,
        "offers": [{
            "offer": f"Offer {o.number} ({o.name})",
            "total_eur": [round(o.cost_min), round(o.cost_max)],
            "possible_beg_grant_eur": [round(o.grant_min), round(o.grant_max)],
            "items": [{"work": m.name, "material": m.material, "quantity": m.quantity,
                       "price_eur": [round(m.cost_min), round(m.cost_max)], "legal_check": m.legal or None}
                      for m in o.measures],
        } for o in offer_set.offers],
    }


def offer_after_funding(measure: str, price: float, uw: Optional[float]) -> Dict[str, Any]:
    """Legal check and BEG grant for one contractor quote (used by the quote comparison)."""
    result = {"legal_ok": None, "limit": None, "grant": 0.0, "after": price}
    if measure != "windows" or uw is None:
        return result
    legal = check_gmodg_compliance("window", uw)
    grant = calculate_beg_em_grant("window", uw, price, price)
    result.update(legal_ok=legal.is_compliant, limit=legal.statutory_limit,
                  grant=grant.grant_eur_max if grant.is_eligible else 0.0)
    result["after"] = price - result["grant"]
    return result
