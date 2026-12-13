"""Pydantic contracts shared by the UI, the orchestrator and the three agents."""
from datetime import date
from typing import Literal, Optional
from pydantic import BaseModel, Field


class RoomRequest(BaseModel):
    building_type: Literal["Flat", "House", "Villa"]
    building_age: Literal["Old (before 1990)", "New (1990 or later)"]
    occupancy: Literal["People living in it", "Empty / vacant"]
    tenure: Literal["Own", "Rented"]
    city: str = "Frankfurt am Main"
    room_name: str = Field(min_length=2)
    floor_area: float = Field(gt=3, lt=100, description="Room floor area in m2 (square metres)")
    ceiling_height_m: float = Field(default=2.5, gt=2, lt=5)
    windows_count: int = Field(default=1, ge=0, le=10)
    window_type: Literal["Single glazed", "Double glazed", "Triple glazed", "Not sure"] = "Not sure"
    heating: Literal["Gas", "Oil", "Electric", "District heating", "Heat pump", "None / not sure"] = "None / not sure"
    query: str = Field(min_length=5, description="What the user wants to do, in their own words")
    budget_eur: Optional[float] = Field(default=None, ge=500, description="Optional budget; the orchestrator checks the cost against it")
    # Digital-twin details used by the Risk agent. Optional, so older callers keep working.
    year_built: Optional[int] = Field(default=None, ge=1000, le=2100, description="Year the building was built, if known")
    floor_covering: Optional[str] = Field(default=None, description="What is on the floor now, e.g. 'Tiles'")
    defects: list[str] = Field(default_factory=list, description="Problems the user ticked, e.g. 'Damp or mould'")
    mould_category: Optional[int] = Field(default=None, ge=1, le=3,
                                          description="Size of visible mould as UBA Tabelle 8 category 1-3; None = not known")

    @property
    def wall_area(self) -> float:
        """Gross wall area. Only the floor area is known, so assume a typical room shape (length = 1.25 x width)."""
        width = (self.floor_area / 1.25) ** 0.5
        length = self.floor_area / width
        return round(2 * (length + width) * self.ceiling_height_m, 2)


class Plan(BaseModel):
    """What the planner LLM must return. Pydantic validates it: any agent name outside this list is rejected,
    so the LLM can only choose from agents that really exist."""
    # reason comes FIRST: the model writes its reasoning before it commits to the agent list.
    reason: str = Field(description="At most 20 words: why these agents (or why none)")
    agents: list[Literal["regulations", "cost", "schedule", "image"]] = Field(
        description="Only the agents this request needs. Empty list if the request is not about renovating a room.")


class Scope(BaseModel):
    """The SCOPE agent's result: which jobs (from the price list) the user's text asks for.
    Every other agent works from this list instead of re-reading the user's words."""
    items: list[str]                  # keys of data/cost_catalog.json, e.g. ["plaster", "painting"]
    summary: str = ""                 # one sentence in plain words
    source: str = "LLM"               # "LLM", "LLM + code safety net" or "code fallback"


class Notice(BaseModel):
    """Tenant protection read from the BGB text: the landlord must announce modernisation this long before it starts."""
    months: int
    source: str
    section: str


class Phase(BaseModel):
    """One block of work in the schedule."""
    order: int
    name: str
    work_days_min: int
    work_days_max: int
    wait_days: int = 0                # drying / curing time after the work
    lead_days: int = 0                # delivery time of materials before the work can start
    note: str = ""


class Schedule(BaseModel):
    """The SCHEDULE agent's result: how long the work takes and the earliest realistic dates."""
    phases: list[Phase]
    work_days_min: int
    work_days_max: int
    prep_days: int                    # time to get quotes and book a contractor
    lead_days: int                    # longest material delivery time
    notice: Optional[Notice] = None   # tenant notice period, if any
    start: date                       # earliest realistic start
    finish_min: date
    finish_max: date
    milestones: list[str]             # what has to happen, in order, before and during the work
    assumptions: list[str]


class Grant(BaseModel):
    """A funding rule FOUND IN A SOURCE DOCUMENT by the Regulation agent and handed to the Cost agent."""
    rate: float                       # 0.15 = 15 %
    applies_to: list[str]             # cost-catalogue items the rate covers, e.g. ["windows"]
    source: str                       # document title
    section: str                      # where in the document
    note: str = ""


class Finding(BaseModel):
    topic: str = Field(description="Short topic, e.g. 'Permit', 'Grant', 'Heritage', 'Tax credit'")
    statement: str = Field(description="What the rule means for this project, 1-2 sentences, based only on the sources")
    source: str = Field(description="Document title")
    section: str = ""
    page: Optional[int] = None


class RegulationReport(BaseModel):
    findings: list[Finding]
    caveat: str = "Informational only - not legal advice."


class CostLine(BaseModel):
    item: str
    quantity: float
    unit: str
    hours_min: float = 0
    hours_max: float = 0
    labour_min: float = 0
    labour_max: float = 0
    material_min: float = 0
    material_max: float = 0
    min_total: float
    max_total: float
    note: str = ""
    unit_price_min: float = 0         # published guide price per unit, incl. VAT (0 = not from a guide)
    unit_price_max: float = 0
    source: str = ""                  # where the unit price comes from (guide name + date), or "assumption"
    url: str = ""


class CostEstimate(BaseModel):
    lines: list[CostLine]
    net_min: float = 0
    net_max: float = 0
    vat_rate: float = 0
    total_min: float            # incl. VAT
    total_max: float            # incl. VAT
    tier: str = "standard"      # "standard" or "economy" (cheaper materials, used by the budget loop)
    grant: Optional[Grant] = None
    grant_min: float = 0        # potential grant (EUR), taken from the Regulation agent's finding
    grant_max: float = 0
    region_factor: float
    assumptions: list[str]


class PriceEstimate(BaseModel):
    """One independent estimate of a unit price (EUR per unit incl. VAT) for one package."""
    method: Literal["band", "published_row", "bottom_up"]
    min: float
    max: float
    weight: float                     # method weight x source reliability (our assumption, see cost_packages.json)
    source: str
    note: str = ""


class PriceSource(BaseModel):
    name: str
    url: str
    published: str
    official: bool = False


class PackageLine(BaseModel):
    """One renovation activity inside one package. Money: unit prices incl. VAT, everything else net."""
    key: str
    activity: str
    spec: str
    quantity: float
    unit: str
    unit_price_min: float             # weighted result, incl. VAT
    unit_price_max: float
    labour_min: float                 # net, for the whole quantity
    labour_max: float
    labour_basis: str
    material_min: float
    material_max: float
    material_basis: str
    subtotal_min: float               # net, full possible range
    subtotal_max: float
    unit_price_likely: float = 0      # PERT 'most likely' M, incl. VAT
    unit_price_expected: float = 0    # PERT expected E = (O + 4M + P) / 6, incl. VAT
    expected_net: float = 0           # quantity x E, net
    sigma_net: float = 0              # PERT uncertainty (P - O) / 6, net
    estimates: list[PriceEstimate]
    sources: list[PriceSource]
    confidence: Literal["high", "medium", "low"]
    flags: list[str] = []


class PackageExtra(BaseModel):
    """Additional cost or contingency (net). All are assumptions unless the basis says otherwise."""
    label: str
    min: float
    max: float
    basis: str


class CostPackage(BaseModel):
    name: Literal["basic", "standard", "premium"]
    title: str
    lines: list[PackageLine]
    extras: list[PackageExtra]
    net_min: float
    net_max: float
    vat_rate: float
    vat_min: float
    vat_max: float
    total_min: float                  # incl. VAT, full possible range (everything cheapest / most expensive)
    total_max: float
    expected_total: float = 0         # incl. VAT, sum of PERT expected values
    sigma_total: float = 0            # incl. VAT, root-sum-square of the activities' sigmas
    likely_min: float = 0             # expected - 1 sigma (about 68 % likely, if activities are independent)
    likely_max: float = 0             # expected + 1 sigma
    confidence: Literal["high", "medium", "low"]
    flags: list[str] = []


class PackageNote(BaseModel):
    package: Literal["basic", "standard", "premium"]
    text: str = Field(description="1-3 sentences: what this package gives the user and what it costs")


class CostAdvice(BaseModel):
    """Output of the PydanticAI cost advisor. Every number in it must come from a tool result."""
    recommended: Literal["basic", "standard", "premium"]
    reason: str = Field(description="Why this package fits the user's request and budget, 1-3 sentences")
    notes: list[PackageNote] = Field(description="Exactly one note per package")


class PackageSet(BaseModel):
    packages: list[CostPackage]
    advice: Optional[CostAdvice] = None
    advised_by: str = ""              # "LLM <model>" or "code (fallback)" 
    method: list[str]
    unverified: list[str]
    caveat: str = ("Estimates from published commercial cost guides, not official statistics and not a quote. "
                   "Only a contractor's quote gives a real price.")


class SourceRef(BaseModel):
    """Where a risk rule comes from. Page = PDF page of the file in ai_backend/knowledge/."""
    source: str
    section: str
    page: int


class RiskFlag(BaseModel):
    """One thing to check BEFORE work starts, found by a code rule from the digital twin."""
    id: str                                                 # stable rule id, e.g. "asbestos_materials"
    title: str
    severity: Literal["high", "medium", "low"]
    category: Literal["Legal duty", "Health", "Building damage", "Tip"]
    why: str                                                # which twin data triggered it, in plain words
    action: str                                             # what to do (written by code, always shown)
    refs: list[SourceRef]
    plain: str = ""                                         # same advice reworded for this room by the LLM (optional)
    # How the level was set (shown to the user):
    method: str = ""                                        # "Nohl matrix (DGUV)", "UBA Tabelle 8", "not scored: ..."
    likelihood: str = ""                                    # Nohl column, e.g. "medium"
    harm: str = ""                                          # Nohl row, e.g. "fatal"
    reason: str = ""                                        # why this likelihood and harm (our judgement), in words


class RiskReport(BaseModel):
    """The RISK agent's result: hidden risks of this room, from the twin data, each with a checked source."""
    flags: list[RiskFlag]
    missing: list[str] = []                                 # twin data that would make the check more precise
    jobs: list[str] = []                                    # the jobs the check was based on
    explained_by: str = "code"                              # "code" or "LLM <model>" (who wrote the `plain` text)
    caveat: str = ("Based on the building data you entered and the cited sources. It does not replace an "
                   "on-site inspection by an expert. Levels: hazards use the DGUV Nohl risk matrix (likelihood x harm; "
                   "the likelihood and harm chosen per rule are our judgement), mould uses the UBA size categories.")


class ImageResult(BaseModel):
    path: Optional[str] = None
    prompt: str = ""
    error: Optional[str] = None
