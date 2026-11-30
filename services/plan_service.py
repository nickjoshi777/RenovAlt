# Renovation plan: measures, legal checks, funding, order and tax options
"""
Turns the user's answers, building details and chosen offers into a plan:

- one Measure per piece of work the user wants (deterministic engine for floor,
  walls and windows; lighting, heating and storage are listed without a price),
- a legal check and funding result per measure,
- totals (cost, possible BEG grants, left to finance),
- a suggested order of work and tax notes.

If the user picked an offer for a measure on "Documents and offers", its price
(and window Uw value) replaces the estimate.
"""

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from services.building_service import engine_metadata
from services.deterministic_engine import (
    calculate_beg_em_grant,
    calculate_tax_credit_35c,
    check_gmodg_compliance,
    compute_renovation_plan,
)

WINDOW_LIMIT_UW = 1.30
BEG_WINDOW_UW = 0.95
WINDOW_DEFAULT_UW = 0.90

# Scope choices that are listed but not priced by the engine.
UNPRICED = {
    "Heating": ("heating", "Heating", "Heating engineer"),
    "Lighting": ("lighting", "Lighting & electrics", "Electrician"),
    "Storage": ("storage", "Storage & built-ins", "Carpenter"),
}
TRADE_INFO = {
    "flooring": ("New floor", "Floor layer"),
    "walls": ("Walls & paint", "Painter"),
    "windows": ("Replace windows", "Window fitter"),
}
ORDER = ["windows", "heating", "lighting", "walls", "flooring", "storage"]


@dataclass
class Measure:
    key: str
    name: str
    detail: str
    quantity: str = ""
    quantity_note: str = ""
    cost_min: float = 0.0
    cost_max: float = 0.0
    priced: bool = True
    legal: str = "No energy rule"
    legal_tone: str = "neutral"
    funding: str = "Tax option"
    funding_tone: str = "info"
    funding_note: str = "§ 35a on labour costs"
    grant_min: float = 0.0
    grant_max: float = 0.0
    labour_min: float = 0.0
    labour_max: float = 0.0
    offer: Optional[Dict[str, Any]] = None


@dataclass
class Plan:
    measures: List[Measure] = field(default_factory=list)
    floor_area: float = 0.0
    floor_order_qty: float = 0.0
    wall_area: float = 0.0
    used_default_size: bool = True
    owner_occupier: bool = True
    building_age: Optional[int] = None

    @property
    def priced(self) -> List[Measure]:
        return [m for m in self.measures if m.priced]

    @property
    def cost_min(self) -> float:
        return sum(m.cost_min for m in self.priced)

    @property
    def cost_max(self) -> float:
        return sum(m.cost_max for m in self.priced)

    @property
    def grant_min(self) -> float:
        return sum(m.grant_min for m in self.measures)

    @property
    def grant_max(self) -> float:
        return sum(m.grant_max for m in self.measures)

    def suggested_order(self) -> List[str]:
        steps = []
        if any(m.grant_max > 0 for m in self.measures):
            steps.append("Apply for BEG funding before signing any contract")
        by_key = {m.key: m for m in self.measures}
        steps += [by_key[k].name for k in ORDER if k in by_key]
        return steps

    def tax_notes(self) -> List[str]:
        notes = []
        if any(m.key == "windows" for m in self.measures):
            if self.owner_occupier and (self.building_age is None or self.building_age >= 10):
                notes.append("For the windows you can use either the BEG grant or the § 35c tax reduction "
                             "(20 % of eligible costs over three years), not both for the same measure.")
            else:
                notes.append("The § 35c tax reduction needs an owner-occupied building older than 10 years, "
                             "so for the windows only the BEG grant applies.")
        if any(m.key in ("flooring", "walls", "heating", "lighting", "storage") for m in self.measures):
            notes.append("For craftsman work, § 35a allows 20 % of the labour costs, up to €1,200 per year. "
                         "Pay by bank transfer and keep invoices that show labour separately.")
        return notes


def _window_checks(m: Measure, uw: float, cost_min: float, cost_max: float) -> None:
    legal = check_gmodg_compliance("window", uw)
    m.legal = f"Meets limit {legal.statutory_limit:.1f}" if legal.is_compliant else f"Above limit {legal.statutory_limit:.1f}"
    m.legal_tone = "ok" if legal.is_compliant else "bad"
    grant = calculate_beg_em_grant("window", uw, cost_min, cost_max)
    if grant.is_eligible:
        m.funding, m.funding_tone = "Eligible", "ok"
        m.grant_min, m.grant_max = grant.grant_eur_min, grant.grant_eur_max
        lo, hi = grant.grant_eur_min, grant.grant_eur_max
        m.funding_note = f"Grant €{lo:,.0f}" + (f" – €{hi:,.0f}" if round(lo) != round(hi) else "")
    else:
        m.funding, m.funding_tone = "Not eligible", "warn"
        m.grant_min = m.grant_max = 0.0
        m.funding_note = f"BEG needs Uw {BEG_WINDOW_UW:.2f} or better"


def build_plan(
    now_answers: Dict[str, Any],
    dream_answers: Dict[str, Any],
    building: Dict[str, Any],
    documents: Optional[Dict[str, Any]] = None,
    project_name: str = "",
) -> Plan:
    meta = {"project_name": project_name, **engine_metadata(building)}
    engine = compute_renovation_plan(now_twin=now_answers, dream_twin=dream_answers, building_metadata=meta)
    boq = engine.bill_of_quantities

    plan = Plan(
        floor_area=boq.floor_area_m2,
        floor_order_qty=boq.flooring_order_quantity_m2,
        wall_area=boq.net_wall_area_m2,
        used_default_size=not now_answers.get("now_floor_area"),
        owner_occupier=meta.get("ownership_role", "owner_occupier") == "owner_occupier",
        building_age=meta.get("building_age_years"),
    )

    flooring = str(dream_answers.get("dream_flooring_choice") or "")
    for t in engine.trades:
        name, trade = TRADE_INFO.get(t.trade_key, (t.trade_name, ""))
        m = Measure(key=t.trade_key, name=name, detail="", cost_min=t.cost_range.min_total,
                    cost_max=t.cost_range.max_total, labour_min=t.cost_range.min_labor,
                    labour_max=t.cost_range.max_labor)
        if t.trade_key == "flooring":
            m.detail = " · ".join(x for x in (flooring.split(" (")[0], trade) if x)
            m.quantity = f"{boq.floor_area_m2:.1f} m²"
            m.quantity_note = f"Order {t.quantity:.1f} m² incl. waste"
        elif t.trade_key == "walls":
            m.detail = trade
            m.quantity = f"{t.quantity:.1f} m² wall"
        elif t.trade_key == "windows":
            m.detail = f"Planned Uw {WINDOW_DEFAULT_UW:.2f} · {trade}"
            m.quantity = f"{t.quantity:.1f} m²"
            m.quantity_note = "1 standard window, estimate"
            _window_checks(m, WINDOW_DEFAULT_UW, m.cost_min, m.cost_max)
        plan.measures.append(m)

    for choice in dream_answers.get("dream_scope") or []:
        if choice in UNPRICED:
            key, name, trade = UNPRICED[choice]
            plan.measures.append(Measure(key=key, name=name, detail=trade, priced=False,
                                         quantity="—", funding_note="§ 35a on labour costs"))

    # Chosen offers replace the estimate for their measure.
    docs = documents or {}
    by_id = {d["id"]: d for d in docs.get("documents", [])}
    for m in plan.measures:
        offer = by_id.get((docs.get("selected_offers") or {}).get(m.key))
        if not offer or not offer.get("amount_eur"):
            continue
        price = float(offer["amount_eur"])
        m.offer, m.priced = offer, True
        m.cost_min = m.cost_max = price
        label = offer.get("supplier") or offer.get("filename", "Offer")
        if m.key == "windows" and offer.get("uw_value"):
            uw = float(offer["uw_value"])
            m.detail = f"{label} · Uw {uw:.2f}"
            _window_checks(m, uw, price, price)
        else:
            m.detail = f"Offer: {label}"
            if m.key == "windows":
                _window_checks(m, WINDOW_DEFAULT_UW, price, price)
        if offer.get("labour_eur"):
            m.labour_min = m.labour_max = float(offer["labour_eur"])

    return plan


def offer_after_funding(measure: str, price: float, uw: Optional[float]) -> Dict[str, Any]:
    """Legal check and BEG grant for one offer (used by the offer comparison)."""
    result = {"legal_ok": None, "limit": None, "grant": 0.0, "after": price}
    if measure != "windows" or uw is None:
        return result
    legal = check_gmodg_compliance("window", uw)
    grant = calculate_beg_em_grant("window", uw, price, price)
    result.update(legal_ok=legal.is_compliant, limit=legal.statutory_limit,
                  grant=grant.grant_eur_max if grant.is_eligible else 0.0)
    result["after"] = price - result["grant"]
    return result


def tax_35c_estimate(cost: float, building: Dict[str, Any]) -> float:
    meta = engine_metadata(building)
    res = calculate_tax_credit_35c(cost, cost, meta.get("building_age_years", 30),
                                   meta.get("ownership_role", "owner_occupier") == "owner_occupier")
    return res.total_credit_max if res.is_eligible else 0.0
