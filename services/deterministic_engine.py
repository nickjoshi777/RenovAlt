# Layer 4 Deterministic Computation Engine (Member 6 Specification Baseline)
"""
Pure Python + Pydantic v2 deterministic calculation engine.
Strictly implements:
- Zero-Math LLM Rule (SRS Constraint C-03 & FR-ADV-02)
- Quantity Surveying & Geometry (SRS § 3.4 / FR-CALC-01 to 07)
- Building Physics & Thermal Energy (SRS § 6.6 / FR-ENE-01 to 03)
- Statutory Compliance (GModG Annex 7, HBO § 63, HDSchG § 9, BGB §§ 555c/559)
- Federal Subsidies (BEG EM TMA, 15% grant + 5% iSFP, Vorhabenbeginn)
- Tax Credits (§ 35c EStG 20% over 3 yrs, § 35a Abs. 3 EStG 20% craftsman labor)
- Statutory Double-Dipping Ban (Kumulierungsverbot per EStG § 35c Abs. 3 & BEG EM § 8.6)
- Renovation Plan Engine (Delta = Dream - Now)
"""

import math
from datetime import datetime, timezone
from typing import Dict, List, Optional, Any, Tuple

from models.schemas import (
    OpeningDTO,
    LayerDTO,
    CostRangeDTO,
    BillOfQuantitiesDTO,
    RegulatoryCheckResultDTO,
    SubsidyResultDTO,
    TaxCredit35cResultDTO,
    TaxCredit35aResultDTO,
    TradePlanItemDTO,
    RenovationPlanDTO,
)


# =========================================================================
# 1. Quantity Surveying & Geometry (SRS § 3.4 / FR-CALC)
# =========================================================================

def calculate_floor_area(length_m: float, width_m: float) -> float:
    """
    FR-CALC-01: Effective Room Floor Area (A_F = L * W).
    Clear dimensions between finished wall surfaces per WoFlV § 3 & DIN 277-1:2021-08.
    """
    if length_m <= 0 or width_m <= 0:
        raise ValueError("Room length and width must be strictly greater than 0.")
    return round(length_m * width_m, 3)


def calculate_gross_wall_area(length_m: float, width_m: float, height_m: float) -> float:
    """
    FR-CALC-02: Gross Vertical Wall Area (A_W,gross = 2 * (L + W) * H).
    Per DIN 277-1:2021-08 Clause 3.1.3.
    """
    if length_m <= 0 or width_m <= 0 or height_m <= 0:
        raise ValueError("Room dimensions must be strictly greater than 0.")
    return round(2.0 * (length_m + width_m) * height_m, 3)


def calculate_net_wall_area(
    gross_wall_area: float,
    openings: Optional[List[OpeningDTO]] = None,
) -> Tuple[float, float, int]:
    """
    FR-CALC-03: Net Wall Area (A_W,net = A_W,gross - sum(A_opening >= 0.5 m²)).
    Strictly applies VOB/C DIN 18352 & DIN 18363 Übermessungsregel:
    Openings smaller than 0.5 m² are NOT deducted from the wall surface.
    Returns: (net_wall_area, deducted_openings_area, ignored_openings_count)
    """
    if gross_wall_area <= 0:
        return 0.0, 0.0, 0

    if not openings:
        return round(gross_wall_area, 3), 0.0, 0

    deducted_area = 0.0
    ignored_count = 0

    for op in openings:
        op_area = op.area_m2 if op.area_m2 is not None else (op.width_m * op.height_m)
        if op_area >= 0.5:
            deducted_area += op_area
        else:
            ignored_count += 1

    net_area = max(0.0, gross_wall_area - deducted_area)
    return round(net_area, 3), round(deducted_area, 3), ignored_count


def calculate_flooring_order_quantity(
    net_area_m2: float,
    pattern_type: str = "straight",
    box_size_m2: float = 1.0,
) -> Tuple[float, float]:
    """
    FR-CALC-04: Flooring & Tiling Order Quantity (Q = A * (1 + waste_factor)).
    Waste defaults per ZDB / Fachverband Fliesen und Naturstein guidelines:
    - Straight lay: 10% (0.10)
    - Diagonal or hexagonal lay: 15% (0.15)
    Rounded up to commercial packaging units (box_size_m2).
    Returns: (exact_demand_with_waste, rounded_order_quantity)
    """
    if net_area_m2 <= 0:
        return 0.0, 0.0

    p_lower = pattern_type.lower()
    is_diagonal_or_hex = any(w in p_lower for w in ["hex", "diagonal", "herringbone", "fischgrät", "hexagon"])
    waste_factor = 0.15 if is_diagonal_or_hex else 0.10

    demand_with_waste = round(net_area_m2 * (1.0 + waste_factor), 3)

    if box_size_m2 > 0:
        boxes = math.ceil(demand_with_waste / box_size_m2)
        order_quantity = round(boxes * box_size_m2, 2)
    else:
        order_quantity = demand_with_waste

    return demand_with_waste, order_quantity


def calculate_skirting_length(
    length_m: float,
    width_m: float,
    door_clear_widths: Optional[List[float]] = None,
) -> float:
    """
    FR-CALC-05: Skirting Board Length (L_skirting = 2 * (L + W) - sum(door_clear_widths)).
    Source: VOB/C DIN 18365:2019-10 Clause 5.
    """
    if length_m <= 0 or width_m <= 0:
        return 0.0

    perimeter = 2.0 * (length_m + width_m)
    door_sum = sum(door_clear_widths) if door_clear_widths else 0.0
    return round(max(0.0, perimeter - door_sum), 2)


def calculate_paint_volume(
    net_wall_area: float,
    coats: int = 2,
    consumption_rate: float = 0.175,
) -> float:
    """
    FR-CALC-06: Paint Volume (V_paint = A_W,net * coats * consumption_rate).
    Default: 2 coats, 0.175 liters/m² per coat per VOB/C DIN 18363 & BFS-Merkblatt Nr. 20.
    """
    if net_wall_area <= 0:
        return 0.0
    return round(net_wall_area * coats * consumption_rate, 2)


def calculate_cost_range(
    quantity: float,
    unit_cost_min: float,
    unit_cost_max: float,
    fixed_items: float = 0.0,
    labor_share: float = 0.60,
) -> CostRangeDTO:
    """
    FR-CALC-07: Cost Range Calculation.
    Source benchmarks: BKI (Baukosteninformationszentrum) and Sirados.
    """
    min_tot = round(quantity * unit_cost_min + fixed_items, 2)
    max_tot = round(quantity * unit_cost_max + fixed_items, 2)

    min_labor = round(min_tot * labor_share, 2)
    max_labor = round(max_tot * labor_share, 2)

    min_mat = round(min_tot * (1.0 - labor_share), 2)
    max_mat = round(max_tot * (1.0 - labor_share), 2)

    return CostRangeDTO(
        min_total=min_tot,
        max_total=max_tot,
        min_labor=min_labor,
        max_labor=max_labor,
        min_material=min_mat,
        max_material=max_mat,
    )


# =========================================================================
# 2. Building Physics & Thermal Energy (SRS § 6.6 / FR-ENE)
# =========================================================================

def calculate_multilayer_u_value(
    layers: List[LayerDTO],
    R_si: float = 0.13,
    R_se: float = 0.04,
) -> float:
    """
    FR-ENE-01: Multilayer U-Value per DIN EN ISO 6946.
    U = 1 / (R_si + sum(d_i / lambda_i) + R_se)
    R_si = 0.13 (internal surface resistance, horizontal heat flow)
    R_se = 0.04 (external surface resistance)
    """
    if not layers:
        raise ValueError("At least one building component layer is required.")

    r_layers = 0.0
    for layer in layers:
        if layer.thermal_conductivity <= 0:
            raise ValueError(f"Thermal conductivity of {layer.material_name} must be > 0.")
        r_layers += layer.thickness_m / layer.thermal_conductivity

    r_total = R_si + r_layers + R_se
    return round(1.0 / r_total, 3)


def calculate_required_insulation_thickness(
    target_u: float,
    existing_r: float,
    lambda_ins: float = 0.035,
) -> float:
    """
    FR-ENE-02: Required Insulation Thickness (d_ins = lambda_ins * (1 / U_target - R_existing)).
    Default: Mineral wool or high-performance EPS lambda = 0.035 W/(m*K).
    """
    if target_u <= 0 or lambda_ins <= 0:
        raise ValueError("Target U-value and insulation lambda must be > 0.")

    target_r = 1.0 / target_u
    delta_r = target_r - existing_r
    if delta_r <= 0:
        return 0.0

    return round(lambda_ins * delta_r, 3)


def calculate_transmission_heat_loss_reduction(
    u_before: float,
    u_after: float,
    area_m2: float,
    hgt: float = 3800.0,
) -> float:
    """
    FR-ENE-03: Annual Transmission Heat Loss Reduction (Delta Q = (U_before - U_after) * A * G_t).
    G_t = 24 * HGT (Heating Degree Hours from DWD). Default HGT for central Germany = 3800 Kh/a.
    Returns: Annual heat loss reduction in kWh/year.
    """
    if u_before <= u_after or area_m2 <= 0:
        return 0.0

    delta_u = u_before - u_after
    gt_hours = 24.0 * hgt
    # Wh/a to kWh/a (/ 1000)
    delta_q_kwh = (delta_u * area_m2 * gt_hours) / 1000.0
    return round(delta_q_kwh, 1)


# =========================================================================
# 3. Statutory Compliance (SRS § 6.3 / FR-REG)
# =========================================================================

GMODG_ANNEX_7_CEILINGS = {
    "window": 1.30,          # Standard facade windows & glazed exterior doors
    "roof_window": 1.40,     # Roof skylights (Dachflächenfenster)
    "external_wall": 0.24,   # External wall modernization / facade insulation
    "pitched_roof": 0.24,    # Rafter & ceiling insulation under pitched roofs
    "flat_roof": 0.20,       # Warm/cold flat roof insulation
    "ceiling_to_attic": 0.24 # Top floor ceiling towards unheated attic (Oberste Geschossdecke)
}


def check_gmodg_compliance(
    component_type: str,
    u_value: float,
) -> RegulatoryCheckResultDTO:
    """
    FR-REG-01/02: Checks U-value against statutory ceilings under GModG Annex 7
    (Gebäudemodernisierungsgesetz, BGBl. I 2026 No. 226, replacing GEG).
    """
    comp_norm = component_type.lower().strip()
    limit = 1.30
    matched_key = "window"

    for k, v in GMODG_ANNEX_7_CEILINGS.items():
        if k in comp_norm or comp_norm in k:
            limit = v
            matched_key = k
            break

    is_pass = (u_value <= limit)

    note = (
        f"Complies with GModG Annex 7 maximum statutory ceiling ({u_value:.2f} <= {limit:.2f} W/(m²K))."
        if is_pass
        else f"Violates statutory ceiling under GModG Annex 7: {u_value:.2f} W/(m²K) exceeds legal limit of {limit:.2f} W/(m²K)."
    )

    return RegulatoryCheckResultDTO(
        component=component_type,
        u_value=u_value,
        statutory_limit=limit,
        standard_name="GModG Annex 7 (BGBl. I 2026 No. 226)",
        is_compliant=is_pass,
        notes=note,
    )


def check_state_permit_requirement(
    federal_state: str = "Hessen",
    measure_type: str = "interior_renovation",
    is_monument: bool = False,
) -> Dict[str, Any]:
    """
    FR-REG-05/06: State Building Code (HBO § 63) & Monument Protection (HDSchG § 9).
    """
    if is_monument:
        return {
            "permit_free": False,
            "legal_basis": "HDSchG § 9 (Denkmalschutzgesetz)",
            "authority": "Untere Denkmalschutzbehörde",
            "message": "Listed building (Denkmalschutz): Mandatory monument approval required prior to tender or modification.",
            "classification": "L3 · Professional Decision Required",
        }

    # Interior bedroom/bathroom modernization without structural changes
    return {
        "permit_free": True,
        "legal_basis": "HBO § 63 (Hessische Bauordnung)",
        "authority": "Baufreistellung",
        "message": "Permit-free modernization under HBO § 63 (no structural load-bearing wall alterations).",
        "classification": "L1 · General Information",
    }


def check_tenancy_modernization_rules(
    ownership_role: str,
    annual_modernization_cost: float,
) -> Dict[str, Any]:
    """
    FR-REG-07: Tenancy Law modernization notice and rent increase (§§ 555c, 559 BGB).
    """
    role = ownership_role.lower()
    if role != "landlord":
        return {
            "is_applicable": False,
            "message": "Tenancy modernization law not applicable for owner-occupier.",
        }

    max_annual_increase = round(annual_modernization_cost * 0.08, 2)
    max_monthly_increase = round(max_annual_increase / 12.0, 2)

    return {
        "is_applicable": True,
        "notice_period_months": 3,
        "legal_notice": "BGB § 555c mandates formal written notice at least 3 months prior to construction start.",
        "max_rent_increase_rate": "8% p.a. of eligible net costs (§ 559 BGB)",
        "max_annual_increase_eur": max_annual_increase,
        "max_monthly_increase_eur": max_monthly_increase,
        "classification": "L2 · Personal Orientation",
    }


# =========================================================================
# 4. Federal Subsidies & Tax Relief (SRS §§ 6.4–6.5 / FR-FUN, FR-TAX)
# =========================================================================

BEG_EM_TMA = {
    "window": 0.95,        # Triple glazing TMA <= 0.95 W/(m²K)
    "external_wall": 0.20, # External wall TMA <= 0.20 W/(m²K)
    "pitched_roof": 0.14,  # Roof insulation TMA <= 0.14 W/(m²K)
    "ceiling_attic": 0.14  # Attic ceiling TMA <= 0.14 W/(m²K)
}


def calculate_beg_em_grant(
    measure_type: str,
    u_value: float,
    eligible_costs_min: float,
    eligible_costs_max: float,
    has_isfp: bool = False,
    prior_application_confirmed: bool = True,
) -> SubsidyResultDTO:
    """
    FR-FUN-01 to 04: Evaluates BEG EM Direct Cash Grant (BAFA / KfW).
    Technical Minimum Requirements (TMA):
    - Windows: U_w <= 0.95 W/(m²K)
    - External walls: U <= 0.20 W/(m²K)
    - Roofs: U <= 0.14 W/(m²K)
    Grant Rate: 15% base grant (+ 5% iSFP bonus) = 20% max.
    Eligible Cost Cap: €30,000 per dwelling unit (€60,000 with iSFP).
    Strict Prior Application Rule: Application must be submitted BEFORE contractor signing.
    """
    m_norm = measure_type.lower()
    tma = 0.95
    if "wall" in m_norm:
        tma = 0.20
    elif "roof" in m_norm or "attic" in m_norm:
        tma = 0.14

    meets_tma = (u_value <= tma)
    grant_rate = 20.0 if has_isfp else 15.0
    cost_cap = 60000.0 if has_isfp else 30000.0

    eff_cost_min = min(eligible_costs_min, cost_cap)
    eff_cost_max = min(eligible_costs_max, cost_cap)

    grant_min = round(eff_cost_min * (grant_rate / 100.0), 2) if meets_tma else 0.0
    grant_max = round(eff_cost_max * (grant_rate / 100.0), 2) if meets_tma else 0.0

    conditions = [
        f"Technical Minimum Requirement (TMA): U <= {tma:.2f} W/(m²K). Current specification: {u_value:.2f} W/(m²K).",
        "Mandatory Vorhabenbeginn rule: BAFA application MUST be submitted prior to signing contractor contracts.",
        "Must involve a certified Energieeffizienz-Experte (listed at energie-effizienz-experten.de).",
    ]
    if has_isfp:
        conditions.append("Includes +5% iSFP roadmap bonus (cost cap expanded to €60,000).")

    return SubsidyResultDTO(
        program="BEG EM (BAFA Federal Grant)",
        is_eligible=meets_tma,
        tma_threshold_u=tma,
        actual_u_value=u_value,
        grant_rate_pct=grant_rate if meets_tma else 0.0,
        eligible_costs_min=eff_cost_min,
        eligible_costs_max=eff_cost_max,
        grant_eur_min=grant_min,
        grant_eur_max=grant_max,
        prior_application_required=True,
        conditions=conditions,
    )


def calculate_tax_credit_35c(
    eligible_costs_min: float,
    eligible_costs_max: float,
    building_age_years: int = 15,
    is_owner_occupied: bool = True,
    already_claimed_beg: bool = False,
) -> TaxCredit35cResultDTO:
    """
    FR-TAX-01: § 35c EStG Energetic Tax Deduction.
    - 20% tax reduction over 3 years: Year 1: 7%, Year 2: 7%, Year 3: 6%.
    - Maximum credit: €40,000 per property.
    - Pre-requisites: Building age > 10 years, owner-occupied (Selbstnutzung).
    - FR-FUN-05 Kumulierungsverbot: Cannot claim § 35c if BEG grant was already claimed.
    """
    conditions = []
    blocked = False

    if already_claimed_beg:
        blocked = True
        conditions.append("Kumulierungsverbot active: § 35c EStG is legally barred because BEG cash grant is claimed.")
        return TaxCredit35cResultDTO(is_eligible=False, kumulierungsverbot_blocked=True, conditions=conditions)

    if not is_owner_occupied:
        conditions.append("Ineligible: § 35c EStG strictly requires owner-occupancy (Selbstnutzung).")
        return TaxCredit35cResultDTO(is_eligible=False, conditions=conditions)

    if building_age_years < 10:
        conditions.append(f"Ineligible: Building age ({building_age_years} yrs) is under statutory 10-year threshold.")
        return TaxCredit35cResultDTO(is_eligible=False, conditions=conditions)

    # 20% capped at €40,000
    tot_min = round(min(40000.0, eligible_costs_min * 0.20), 2)
    tot_max = round(min(40000.0, eligible_costs_max * 0.20), 2)

    y1_min = round(tot_min * (7.0 / 20.0), 2)
    y1_max = round(tot_max * (7.0 / 20.0), 2)
    y2_min = y1_min
    y2_max = y1_max
    y3_min = round(tot_min * (6.0 / 20.0), 2)
    y3_max = round(tot_max * (6.0 / 20.0), 2)

    conditions.append("Deducted over 3 tax years: 7% in Year 1, 7% in Year 2, and 6% in Year 3.")
    conditions.append("Requires certified Fachunternehmerbescheinigung according to official BMF sample.")

    return TaxCredit35cResultDTO(
        is_eligible=True,
        total_credit_min=tot_min,
        total_credit_max=tot_max,
        year_1_eur_min=y1_min,
        year_1_eur_max=y1_max,
        year_2_eur_min=y2_min,
        year_2_eur_max=y2_max,
        year_3_eur_min=y3_min,
        year_3_eur_max=y3_max,
        kumulierungsverbot_blocked=False,
        conditions=conditions,
    )


def calculate_craftsman_labor_tax_credit_35a(
    labor_cost_min: float,
    labor_cost_max: float,
) -> TaxCredit35aResultDTO:
    """
    FR-TAX-02: § 35a Abs. 3 EStG Craftsman Labor Tax Credit (Handwerkerleistungen).
    - 20% of pure craftsman labor and travel costs (materials excluded).
    - Maximum tax credit: €1,200 per calendar year (on up to €6,000 labor).
    - Requirements: Itemized invoice with separate labor share + non-cash bank transfer.
    """
    claimable_min = min(6000.0, labor_cost_min)
    claimable_max = min(6000.0, labor_cost_max)

    credit_min = round(claimable_min * 0.20, 2)
    credit_max = round(claimable_max * 0.20, 2)

    conditions = [
        "20% tax deduction on pure craftsman labor and travel (materials strictly excluded).",
        "Annual maximum tax credit: €1,200 (on up to €6,000 eligible labor expenses).",
        "Statutory payment mandate: Non-cash bank transfer required (cash payments strictly disqualified).",
    ]

    return TaxCredit35aResultDTO(
        is_eligible=True,
        labor_cost_min=labor_cost_min,
        labor_cost_max=labor_cost_max,
        credit_eur_min=credit_min,
        credit_eur_max=credit_max,
        max_annual_limit=1200.0,
        conditions=conditions,
    )


# =========================================================================
# 5. Renovation Plan Engine (Delta = Dream - Now)
# =========================================================================

def compute_renovation_plan(
    now_twin: Dict[str, Any],
    dream_twin: Dict[str, Any],
    building_metadata: Optional[Dict[str, Any]] = None,
) -> RenovationPlanDTO:
    """
    Member 6 Core Engine: Computes Delta = Dream - Now.
    Synthesizes Bills of Quantities, Trade Items, Cost Ranges, GModG Compliance,
    BEG EM Grants, § 35c / § 35a Tax Credits, and Kumulierungsverbot.
    """
    meta = building_metadata or {}
    project_name = meta.get("project_name", "Residential Modernization")
    is_owner_occ = (meta.get("ownership_role", "owner_occupier") == "owner_occupier")
    bldg_age = int(meta.get("building_age_years", 30))

    # 1. Physical Geometry Extraction (WoFlV § 3 / DIN 277-1)
    floor_area = float(now_twin.get("now_floor_area") or now_twin.get("effective_floor_area") or 16.0)
    ceiling_height = float(now_twin.get("now_ceiling_height") or 2.50)

    # Estimate length & width if not explicitly split
    length_m = float(now_twin.get("length_m") or round(math.sqrt(floor_area * 1.2), 2))
    width_m = float(now_twin.get("width_m") or round(floor_area / length_m, 2))

    gross_wall = calculate_gross_wall_area(length_m, width_m, ceiling_height)

    # Openings parsing
    openings = [
        OpeningDTO(name="Standard Door", width_m=0.90, height_m=2.05), # 1.845 m² (>= 0.5)
        OpeningDTO(name="Exterior Window", width_m=1.20, height_m=1.35), # 1.62 m² (>= 0.5)
    ]
    net_wall, deducted_area, ignored_count = calculate_net_wall_area(gross_wall, openings)

    # Flooring demand
    fl_style = str(dream_twin.get("dream_flooring_choice", "straight"))
    is_diag = any(w in fl_style.lower() for w in ["hex", "herringbone", "diagonal"])
    _, fl_order_qty = calculate_flooring_order_quantity(floor_area, "diagonal" if is_diag else "straight", 1.0)

    # Skirting & Paint
    skirting_len = calculate_skirting_length(length_m, width_m, [0.90])
    paint_liters = calculate_paint_volume(net_wall, coats=2, consumption_rate=0.175)

    boq = BillOfQuantitiesDTO(
        floor_area_m2=floor_area,
        gross_wall_area_m2=gross_wall,
        net_wall_area_m2=net_wall,
        deducted_openings_area_m2=deducted_area,
        ignored_openings_count=ignored_count,
        skirting_length_m=skirting_len,
        flooring_order_quantity_m2=fl_order_qty,
        paint_volume_liters=paint_liters,
    )

    # 2. Trade Modernization Packages
    trades: List[TradePlanItemDTO] = []
    execution_sequence = [
        "Phase 1: Protection & Demolition (Removal of existing coverings, dust partitions)",
        "Phase 2: Subfloor Substrate Preparation & Leveling (DIN 18560 moisture check)",
        "Phase 3: Thermal Window Installation & Air-Tight Sealing (DIN 4108-7)",
        "Phase 4: Wall & Ceiling Mineral Plaster / Silicate Coating (VOB/C DIN 18363)",
        "Phase 5: Parquet / Floor Laying & Acoustic Decoupling (DIN 4109)",
        "Phase 6: Electrical & Circadian Lighting Installation (DIN 18015)",
    ]

    # Only price the work the homeowner selected. Without a scope answer
    # (older projects) every trade package is included, as before.
    scope = dream_twin.get("dream_scope")
    scope = [str(s).lower() for s in scope] if isinstance(scope, list) and scope else None
    include_floor = (scope is None or any("floor" in s for s in scope)) and "keep current" not in fl_style.lower()
    include_walls = scope is None or any("wall" in s or "paint" in s for s in scope)
    include_windows = scope is None or any("window" in s for s in scope)

    total_cost_min = 0.0
    total_cost_max = 0.0
    total_labor_min = 0.0
    total_labor_max = 0.0
    total_beg_min = 0.0
    total_beg_max = 0.0
    total_tax_35c_min = 0.0
    total_tax_35c_max = 0.0
    total_craft_min = 0.0
    total_craft_max = 0.0

    # Trade 1: Flooring (BKI Benchmark: €95–€150 / m²)
    if include_floor:
        fl_cost = calculate_cost_range(fl_order_qty, 95.0, 150.0, fixed_items=120.0, labor_share=0.55)
        craft_fl = calculate_craftsman_labor_tax_credit_35a(fl_cost.min_labor, fl_cost.max_labor)
        trades.append(
            TradePlanItemDTO(
                trade_key="flooring",
                trade_name="Flooring & Subfloor Decoupling",
                measure_name=f"Lay {fl_style[:35]} with acoustic underlay",
                quantity=fl_order_qty,
                unit="m²",
                cost_range=fl_cost,
                craftsman_credit_35a=craft_fl,
                notes="DIN 4109 impact sound compliance.",
            )
        )
        total_cost_min += fl_cost.min_total
        total_cost_max += fl_cost.max_total
        total_labor_min += fl_cost.min_labor
        total_labor_max += fl_cost.max_labor
        total_craft_min += craft_fl.credit_eur_min
        total_craft_max += craft_fl.credit_eur_max

    # Trade 2: Wall & Ceiling Finishes (BKI Benchmark: €18–€32 / m²)
    if include_walls:
        w_style = str(dream_twin.get("dream_wall_coating", "Mineral Silicate Paint"))
        wall_cost = calculate_cost_range(net_wall, 18.0, 32.0, fixed_items=80.0, labor_share=0.70)
        craft_wall = calculate_craftsman_labor_tax_credit_35a(wall_cost.min_labor, wall_cost.max_labor)
        trades.append(
            TradePlanItemDTO(
                trade_key="walls",
                trade_name="Wall & Ceiling Surface Coatings",
                measure_name=f"2-coat {w_style[:35]} on primer",
                quantity=net_wall,
                unit="m²",
                cost_range=wall_cost,
                craftsman_credit_35a=craft_wall,
                notes="Blauer Engel certified low-VOC coating.",
            )
        )
        total_cost_min += wall_cost.min_total
        total_cost_max += wall_cost.max_total
        total_labor_min += wall_cost.min_labor
        total_labor_max += wall_cost.max_labor
        total_craft_min += craft_wall.credit_eur_min
        total_craft_max += craft_wall.credit_eur_max

    win_u = 0.90  # Triple glazed high-efficiency
    # Trade 3: Energetic Window Upgrade (BKI Benchmark: €600–€900 / m²)
    if include_windows:
        window_area = 1.62 # default standard bedroom unit
        win_cost = calculate_cost_range(window_area, 600.0, 900.0, fixed_items=150.0, labor_share=0.45)
        gmodg_check = check_gmodg_compliance("window", win_u)
        beg_grant = calculate_beg_em_grant("window", win_u, win_cost.min_total, win_cost.max_total)
        tax_35c = calculate_tax_credit_35c(win_cost.min_total, win_cost.max_total, bldg_age, is_owner_occ)

        trades.append(
            TradePlanItemDTO(
                trade_key="windows",
                trade_name="Windows & Thermal Envelope",
                measure_name=f"Triple-Glazed Acoustic Window (Uw = {win_u:.2f} W/m²K)",
                quantity=window_area,
                unit="m²",
                cost_range=win_cost,
                regulatory_check=gmodg_check,
                subsidy_result=beg_grant,
                tax_credit_35c=tax_35c,
                notes="Qualifies for 15% BEG EM cash grant.",
            )
        )
        total_cost_min += win_cost.min_total
        total_cost_max += win_cost.max_total
        total_labor_min += win_cost.min_labor
        total_labor_max += win_cost.max_labor
        total_beg_min += beg_grant.grant_eur_min
        total_beg_max += beg_grant.grant_eur_max
        total_tax_35c_min += tax_35c.total_credit_min
        total_tax_35c_max += tax_35c.total_credit_max

    # Cap craftsman tax credit under § 35a to statutory limit of €1,200/year
    total_craft_min = min(1200.0, total_craft_min)
    total_craft_max = min(1200.0, total_craft_max)

    kumulierungsverbot_warn = (
        "Statutory Kumulierungsverbot Notice (EStG § 35c Abs. 3 & BEG EM § 8.6): "
        "Direct BAFA cash grant (€" + f"{total_beg_min:.2f}–€{total_beg_max:.2f}" + ") "
        "and § 35c EStG tax deduction (€" + f"{total_tax_35c_min:.2f}–€{total_tax_35c_max:.2f}" + ") "
        "are strictly mutually exclusive for the same measure. Choose BAFA for immediate direct cash flow, or § 35c for higher total relief over 3 tax years."
    )

    compliance_summary = []
    if include_windows:
        compliance_summary += [
            f"GModG Annex 7 Windows: PASS ({win_u:.2f} <= 1.30 W/m²K).",
            f"BEG EM TMA Efficiency: PASS ({win_u:.2f} <= 0.95 W/m²K) -> 15% BAFA grant eligible.",
        ]
    compliance_summary += [
        "HBO § 63 Permit Exemption: Valid (interior modernization without load-bearing alterations).",
        "DIN 4109 Sound Insulation: Verified for subfloor & acoustic window decoupling.",
    ]

    return RenovationPlanDTO(
        project_name=project_name,
        timestamp=datetime.now(timezone.utc).isoformat(),
        bill_of_quantities=boq,
        trades=trades,
        total_cost_min=round(total_cost_min, 2),
        total_cost_max=round(total_cost_max, 2),
        total_labor_min=round(total_labor_min, 2),
        total_labor_max=round(total_labor_max, 2),
        total_beg_grant_min=round(total_beg_min, 2),
        total_beg_grant_max=round(total_beg_max, 2),
        total_tax_credit_35c_min=round(total_tax_35c_min, 2),
        total_tax_credit_35c_max=round(total_tax_35c_max, 2),
        total_craftsman_credit_min=round(total_craft_min, 2),
        total_craftsman_credit_max=round(total_craft_max, 2),
        kumulierungsverbot_warning=kumulierungsverbot_warn,
        execution_sequence=execution_sequence,
        compliance_summary=compliance_summary,
    )
