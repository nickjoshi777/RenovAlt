# Renovation plan: three offers with different materials and prices
"""
Turns the answers from My building into three offers (Budget, Balanced, Premium).

Each offer covers the same work with a different material per item. Prices come from
services/offer_catalog.py and quantities from the deterministic engine; no AI is involved.
Windows also get the legal check and the BEG grant for their U-value.

Language: names from the catalogue (offer names, taglines, work names, materials) stay English
in the data, because the image prompt and the comparisons use them; show them with shown() or
the shown_* properties. Texts built here (quantities, legal check, assumptions, wishes we can't
price, tax notes) are written in the chosen language with t().
"""

import math
import re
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
from services.i18n import t, num
from services.question_relevance import split_scope, suggested_scope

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
_WET_WORDS = ("bath", "shower", "toilet", "wc", "badezimmer", "dusche", "gäste-bad")

# Typed or chosen floor -> price family in FLOORS
_FLOOR_WORDS = [("Oak parquet", r"parquet|parkett|oak|wood|eiche|holz|dielen"), ("Laminate", r"laminat"),
                ("Vinyl", r"vinyl"), ("Linoleum", r"linoleum"), ("Carpet", r"carpet|teppich"),
                ("Tiles", r"\btil|fliese|stone|marble|porcelain|ceramic")]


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

    @property
    def shown_name(self) -> str:
        return shown(self.name)

    @property
    def shown_material(self) -> str:
        return shown(self.material)


@dataclass
class Offer:
    key: str
    number: int
    name: str
    tagline: str
    measures: List[Measure] = field(default_factory=list)

    @property
    def shown_name(self) -> str:
        return shown(self.name)

    @property
    def shown_tagline(self) -> str:
        return shown(self.tagline)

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
    not_priced: List[str] = field(default_factory=list)  # wishes we have no price for
    budget_limit: Optional[int] = None
    owner_occupier: bool = True
    building_age: Optional[int] = None

    def tax_notes(self) -> List[str]:
        notes = []
        if "Windows" in self.work:
            if self.owner_occupier and (self.building_age is None or self.building_age >= 10):
                notes.append(t("For the windows you can use either the BEG grant or the § 35c tax reduction "
                               "(20 % of eligible costs over three years), not both for the same measure."))
            else:
                notes.append(t("The § 35c tax reduction needs an owner-occupied building older than 10 years, "
                               "so for the windows only the BEG grant applies."))
        if any(w != "Windows" for w in self.work):
            notes.append(t("For craftsman work, § 35a allows 20 % of the labour costs, up to €1,200 per year. "
                           "Pay by bank transfer and keep invoices that show labour separately."))
        return notes


def shown(text: str) -> str:
    """A catalogue or option text (offer name, work, material, scope option) in the chosen language.
    Every catalogue text has a German entry in locales/de/plan.json (see display_texts())."""
    return t(text) if text else text


def display_texts() -> List[str]:
    """Every catalogue text shown with shown(); tests check that each has a German version."""
    from services.offer_catalog import catalog_texts
    return sorted(set(catalog_texts()) | set(WORK) | {name for _, name, _ in WORK.values()})


def is_wet_room(project_name: str, description: str = "") -> bool:
    # "bad" only as a whole word: "Abad" or "bad condition" must not turn a bedroom into a bathroom.
    name = (project_name or "").lower()
    return any(w in name for w in _WET_WORDS) or "bad" in name.replace("-", " ").split()


def planned_work(dream: Dict[str, Any], project_name: str, description: str = "") -> Tuple[List[str], List[str], bool]:
    """
    Returns (work to price in order of work, wishes we can't price, taken_from_description).
    If the user has not answered "What do you want to renovate?", the description is used.
    """
    scope = dream.get("dream_scope") or []
    inferred = not scope
    if inferred:
        scope = suggested_scope({}, project_name, description)
    names, other = split_scope(scope)
    # Older answers could say "Keep current floor" / "Keep current lighting".
    for work, key in (("Floor", "dream_flooring_choice"), ("Lighting", "dream_lighting_concept")):
        if str(dream.get(key) or "").startswith("Keep current"):
            names = [n for n in names if n != work]
    return [w for w in WORK if w in names], other, inferred


def budget_limit(answer: Any) -> Optional[int]:
    """Upper limit in euros from a chosen or typed budget ("€5,000 – €10,000", "about 7.500 €", "8k")."""
    text = str(answer or "").lower()
    if not text or text.startswith(("over", "more than", "über", "mehr als", "ab ")):
        return None
    amounts = []
    for number, thousand in re.findall(r"(\d+(?:[.,\s]\d{3})*)\s*(k\b|tsd)?", text):
        amounts.append(int(re.sub(r"\D", "", number)) * (1000 if thousand else 1))
    return max(amounts) if amounts and max(amounts) >= 100 else None


def _floor_family(choice: str, wet: bool) -> Tuple[str, bool]:
    """(price family, whether it matches what the user asked for)"""
    default = "Tiles" if wet else "mixed"
    if not choice or choice.startswith("Not sure"):
        return default, True
    if choice in FLOORS:
        return choice, True
    family = next((f for f, words in _FLOOR_WORDS if re.search(words, choice.lower())), None)
    return (family, True) if family else (default, False)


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
        if legal.is_compliant:
            m.legal = t("Uw {uw} · meets the legal limit of {limit}",
                        uw=num(mat.uw, ".2f"), limit=num(legal.statutory_limit, ".2f"))
        else:
            m.legal = t("Uw {uw} · above the legal limit of {limit}",
                        uw=num(mat.uw, ".2f"), limit=num(legal.statutory_limit, ".2f"))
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
    work, other, inferred = planned_work(dream, project_name, description)
    wet = is_wet_room(project_name, description)
    area, walls = boq.floor_area_m2, boq.net_wall_area_m2
    windows = int(now.get("now_window_count") or 1)

    result = OfferSet(
        work=work, work_from_description=inferred, floor_area=area, wall_area=walls,
        not_priced=[shown(x) for x in other], budget_limit=budget_limit(dream.get("dream_budget_scope")),
        owner_occupier=meta.get("ownership_role", "owner_occupier") == "owner_occupier",
        building_age=meta.get("building_age_years"),
    )
    if not work:
        return result

    uses_size = {"Floor", "Walls & paint", "Lighting", "Heating"} & set(work)
    if uses_size and not now.get("now_floor_area"):
        result.assumptions.append(t("a typical {area} m² room, because the room size is missing", area=num(area, "g")))
    if "Walls & paint" in work and not now.get("now_ceiling_height"):
        result.assumptions.append(t("a 2.5 m ceiling"))
    if "Windows" in work and not now.get("now_window_count"):
        result.assumptions.append(t("one standard window"))
    if "Storage" in work:
        result.assumptions.append(t("a cupboard {width} m wide", width=num(STORAGE_WIDTH_M, "g")))

    floor_choice = str(dream.get("dream_flooring_choice") or "")
    family, matches = _floor_family(floor_choice, wet)
    if "Floor" in work and not matches:
        result.not_priced.append(t("{floor} as the floor (the offers show other floors)", floor=shown(floor_choice)))
    wall_finish = str(dream.get("dream_wall_finish") or "")
    if "Walls & paint" in work and wall_finish and not re.search(r"paint|plaster|putz|farbe|streich", wall_finish.lower()):
        result.not_priced.append(t("{finish} on the walls (the offers show paint or plaster)", finish=shown(wall_finish)))
    sealing = WET_ROOM_SEALING if wet and family == "Tiles" else (0.0, 0.0)
    spots = max(4, math.ceil(area / 2.5))

    for i, (key, name, tagline) in enumerate(TIERS):
        offer = Offer(key=key, number=i + 1, name=name, tagline=tagline)
        for w in work:
            if w == "Floor":
                mat = FLOORS[family][i]
                _, order = calculate_flooring_order_quantity(area, mat.pattern)
                if any(sealing):
                    label = t("{area} m², order {order} m² incl. offcuts, incl. sealing", area=num(area, "g"), order=num(order, "g"))
                else:
                    label = t("{area} m², order {order} m² incl. offcuts", area=num(area, "g"), order=num(order, "g"))
                offer.measures.append(_measure(w, mat, order, label, sealing))
            elif w == "Walls & paint":
                offer.measures.append(_measure(w, WALLS["wet" if wet else "dry"][i], walls, t("{area} m² of wall", area=num(walls, ".0f"))))
            elif w == "Windows":
                label = t("1 window") if windows == 1 else t("{count} windows", count=windows)
                offer.measures.append(_measure(w, WINDOWS[i], windows, label))
            elif w == "Lighting":
                count = 1 if i == 0 else spots
                offer.measures.append(_measure(w, LIGHTING[i], count, t("1 light") if i == 0 else t("{count} spotlights", count=count)))
            elif w == "Heating":
                qty, label = (area, f"{num(area)} m²") if i == 2 else (1, t("1 radiator"))
                offer.measures.append(_measure(w, HEATING[i], qty, label))
            elif w == "Storage":
                offer.measures.append(_measure(w, STORAGE[i], STORAGE_WIDTH_M,
                                                t("{width} m wide", width=num(STORAGE_WIDTH_M, "g"))))
        result.offers.append(offer)
    return result


def offers_for_chat(offer_set: OfferSet) -> Dict[str, Any]:
    """The offers as plain data for the assistant, so it quotes the same prices the page shows."""
    return {
        "note": "The estimated offers shown on the Renovation plan page. Not binding quotes. "
                "Quote these amounts exactly; do not calculate new ones.",
        "assumptions": offer_set.assumptions,
        "wishes_not_included_in_prices": offer_set.not_priced,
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
