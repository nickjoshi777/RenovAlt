# Pydantic validation schemas & data contracts
"""
Pydantic v2 data models for validating and structuring bedroom renovation records,
digital twins, and Layer 4 deterministic calculation contracts.
Enforces runtime type coercion, physical boundary constraints, and OpenAPI compliance (NFR-REL-03).
"""

from typing import List, Optional, Dict, Any
from pydantic import BaseModel, Field

EMAIL_PATTERN = r"^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+$"


class UserProfileDTO(BaseModel):
    user_full_name: str = Field(..., min_length=2, description="Full name of owner/tenant")
    email: str = Field(..., pattern=EMAIL_PATTERN, description="Contact and identification email")


class ProjectMetadataDTO(BaseModel):
    project_name: str = Field(..., min_length=2)
    street_address: Optional[str] = ""
    city: str = Field(..., min_length=2)
    postal_code: str = Field(..., min_length=5, max_length=5, pattern=r"^\d{5}$")
    federal_state: str = Field(default="Hessen")
    building_type: str = Field(default="Single-Family House")
    ownership_role: str = Field(default="owner_occupier")


class SpatialIdentificationDTO(BaseModel):
    room_name: str = Field(..., min_length=2)
    bedroom_usage: str = Field(default="Primary Master")


class NowTwinBaselineDTO(BaseModel):
    existing_floor: Optional[str] = ""
    existing_walls: Optional[str] = ""
    existing_window: Optional[str] = ""
    existing_heating: Optional[str] = ""
    observed_defects: Optional[str] = ""
    voice_transcript: Optional[str] = ""
    photo_captions: Optional[str] = ""


class DreamTwinEnvisionedDTO(BaseModel):
    target_style: Optional[str] = ""
    target_floor: Optional[str] = ""
    target_walls: Optional[str] = ""
    target_window: Optional[str] = ""
    heating_upgrade: Optional[str] = ""
    built_in_storage: Optional[str] = ""


class ProjectGuardrailsDTO(BaseModel):
    must_keep_elements: List[str] = Field(default_factory=list)
    target_timeline: Optional[str] = ""
    general_notes: Optional[str] = ""


class MasterBedroomRenovationPayload(BaseModel):
    system: str = "RenovAIte Germany - Bedroom Renovation Intake"
    schema_version: str = "1.0.0"
    user_profile: UserProfileDTO
    project_metadata: ProjectMetadataDTO
    spatial_identification: SpatialIdentificationDTO
    now_twin_baseline: NowTwinBaselineDTO
    dream_twin_envisioned: DreamTwinEnvisionedDTO
    project_guardrails: ProjectGuardrailsDTO


class UserAccountDTO(BaseModel):
    id: str
    email: str = Field(..., pattern=EMAIL_PATTERN)
    full_name: str
    created_at: str


class SavedProjectDTO(BaseModel):
    id: str
    user_id: str
    project_name: str
    room_name: Optional[str] = ""
    city: Optional[str] = ""
    postal_code: Optional[str] = ""
    payload: MasterBedroomRenovationPayload
    created_at: str
    updated_at: str


# =========================================================================
# Layer 4 Deterministic Tool Layer DTOs (Member 6 Specification Baseline)
# =========================================================================

class OpeningDTO(BaseModel):
    """Represents a window, door, or architectural opening."""
    name: str = Field(default="Opening")
    width_m: float = Field(..., gt=0.0, description="Clear opening width in meters")
    height_m: float = Field(..., gt=0.0, description="Clear opening height in meters")
    area_m2: Optional[float] = None

    def model_post_init(self, __context: Any) -> None:
        if self.area_m2 is None:
            self.area_m2 = round(self.width_m * self.height_m, 3)


class LayerDTO(BaseModel):
    """Represents a component layer in a multilayer building envelope element."""
    material_name: str
    thickness_m: float = Field(..., gt=0.0, description="Layer thickness in meters (d_i)")
    thermal_conductivity: float = Field(..., gt=0.0, description="Thermal conductivity lambda in W/(m*K)")


class CostRangeDTO(BaseModel):
    """Deterministic cost range following DIN 276 benchmarks."""
    min_total: float = Field(..., ge=0.0)
    max_total: float = Field(..., ge=0.0)
    min_labor: float = Field(default=0.0, ge=0.0)
    max_labor: float = Field(default=0.0, ge=0.0)
    min_material: float = Field(default=0.0, ge=0.0)
    max_material: float = Field(default=0.0, ge=0.0)
    currency: str = "EUR"


class BillOfQuantitiesDTO(BaseModel):
    """Itemized bill of quantities derived deterministically from spatial geometry."""
    floor_area_m2: float = Field(..., ge=0.0, description="Usable floor area per WoFlV § 3 / DIN 277-1")
    gross_wall_area_m2: float = Field(..., ge=0.0, description="Gross vertical wall area per DIN 277-1")
    net_wall_area_m2: float = Field(..., ge=0.0, description="Net wall area deducting openings >= 0.5 m2 (VOB/C Übermessungsregel)")
    deducted_openings_area_m2: float = Field(default=0.0, ge=0.0)
    ignored_openings_count: int = Field(default=0, description="Openings < 0.5 m2 not deducted per VOB/C")
    skirting_length_m: float = Field(..., ge=0.0, description="Perimeter minus clear door widths per DIN 18365")
    flooring_order_quantity_m2: float = Field(..., ge=0.0, description="Flooring demand including cutting waste rounded to packaging units")
    paint_volume_liters: float = Field(..., ge=0.0, description="Coating volume for 2 coats per BFS-Merkblatt Nr. 20")


class RegulatoryCheckResultDTO(BaseModel):
    """Regulatory compliance check against GModG Annex 7 and state building codes."""
    component: str
    u_value: float = Field(..., gt=0.0, le=6.0)
    statutory_limit: float = Field(..., gt=0.0)
    standard_name: str = "GModG Annex 7 (formerly GEG)"
    is_compliant: bool
    notes: str


class SubsidyResultDTO(BaseModel):
    """Federal subsidy evaluation under BEG EM (BAFA / KfW)."""
    program: str = "BEG EM (Federal Funding for Efficient Buildings)"
    is_eligible: bool
    tma_threshold_u: float
    actual_u_value: float
    grant_rate_pct: float = Field(default=15.0)
    eligible_costs_min: float = 0.0
    eligible_costs_max: float = 0.0
    grant_eur_min: float = 0.0
    grant_eur_max: float = 0.0
    prior_application_required: bool = True
    conditions: List[str] = Field(default_factory=list)


class TaxCredit35cResultDTO(BaseModel):
    """Energetic tax deduction under § 35c EStG."""
    is_eligible: bool
    total_credit_min: float = 0.0
    total_credit_max: float = 0.0
    year_1_eur_min: float = 0.0
    year_1_eur_max: float = 0.0
    year_2_eur_min: float = 0.0
    year_2_eur_max: float = 0.0
    year_3_eur_min: float = 0.0
    year_3_eur_max: float = 0.0
    kumulierungsverbot_blocked: bool = False
    conditions: List[str] = Field(default_factory=list)


class TaxCredit35aResultDTO(BaseModel):
    """Craftsman labor tax credit under § 35a Abs. 3 EStG."""
    is_eligible: bool
    labor_cost_min: float = 0.0
    labor_cost_max: float = 0.0
    credit_eur_min: float = 0.0
    credit_eur_max: float = 0.0
    max_annual_limit: float = 1200.0
    conditions: List[str] = Field(default_factory=list)


class TradePlanItemDTO(BaseModel):
    """Itemized trade modernization item (Gewerk)."""
    trade_key: str
    trade_name: str
    measure_name: str
    quantity: float
    unit: str
    cost_range: CostRangeDTO
    regulatory_check: Optional[RegulatoryCheckResultDTO] = None
    subsidy_result: Optional[SubsidyResultDTO] = None
    tax_credit_35c: Optional[TaxCredit35cResultDTO] = None
    craftsman_credit_35a: Optional[TaxCredit35aResultDTO] = None
    notes: Optional[str] = ""


class RenovationPlanDTO(BaseModel):
    """Comprehensive Renovation Plan (Delta = Dream - Now)."""
    project_name: str
    timestamp: str
    bill_of_quantities: BillOfQuantitiesDTO
    trades: List[TradePlanItemDTO]
    total_cost_min: float
    total_cost_max: float
    total_labor_min: float
    total_labor_max: float
    total_beg_grant_min: float
    total_beg_grant_max: float
    total_tax_credit_35c_min: float
    total_tax_credit_35c_max: float
    total_craftsman_credit_min: float
    total_craftsman_credit_max: float
    kumulierungsverbot_warning: str
    execution_sequence: List[str]
    compliance_summary: List[str]
