# Digital Twin Dynamic Questionnaire Service (NowTwin & DreamTwin)
"""
Service managing dynamic questionnaire generation powered by Google Gemini.
Analyzes Project Name and Renovation Description to generate two separate forms:
1. NowTwin:
   - Section 1: Standard Questions (Architectural, geometric & physical baseline).
   - Section 2: AI-Generated Questions (Room-specific baseline, missing details & ambiguity resolution).
2. DreamTwin:
   - Section 1: Standard Questions (Target modernization, style, materials, storage, lighting, budget).
   - Section 2: AI-Generated Questions (AI-guided vision, design suggestions, inspiration & trade recommendations).

Important: Does NOT use default or prefilled values as answers. Only user-provided answers are persisted.
Persists questionnaires and answers locally in JSON format and syncs them with Amazon S3.
"""

import json
import os
import re
from datetime import datetime, timezone
from typing import Dict, List, Optional, Any

from services.chat_service import (
    get_project_directory,
    get_project_questionnaires_path,
    get_project_questionnaire_answers_path,
    save_attachment_locally,
)
from services.s3_storage_service import (
    sync_questionnaires_to_s3,
    fetch_questionnaires_from_s3,
    sync_questionnaire_answers_to_s3,
    fetch_questionnaire_answers_from_s3,
    save_attachment_to_s3,
)
from services.gemini_service import get_gemini_api_key, DEFAULT_MODEL, _generate_via_rest


def get_static_nowtwin_questions() -> List[Dict[str, Any]]:
    """
    Returns the standardized German residential physical baseline questions for NowTwin.
    Covers core dimensions, surfaces, subfloor, thermal envelope, heating, defects, and photos.
    No default or prefilled answers.
    """
    return [
        # --- Category 1: Room Geometry & Dimensions ---
        {
            "id": "now_floor_area",
            "section": "Room Geometry & Dimensions",
            "question": "Effective Room Floor Area (m²)",
            "help": "Total usable interior floor area according to German WoFlV measurement norms.",
            "type": "number",
            "min_value": 2.0,
            "max_value": 150.0,
            "step": 0.5,
            "unit": "m²",
            "required": True,
            "is_ai_generated": False,
            "default": None,
        },
        {
            "id": "now_ceiling_height",
            "section": "Room Geometry & Dimensions",
            "question": "Clear Ceiling Height (meters)",
            "help": "Floor-to-ceiling clearance. Standard German residential height is ~2.45m to 2.60m.",
            "type": "number",
            "min_value": 1.80,
            "max_value": 4.50,
            "step": 0.05,
            "unit": "m",
            "required": True,
            "is_ai_generated": False,
            "default": None,
        },
        {
            "id": "now_room_shape",
            "section": "Room Geometry & Dimensions",
            "question": "Room Floorplan Shape",
            "help": "Identifies geometric irregularities, nooks, alcoves, or attic roof pitches.",
            "type": "select",
            "options": [
                "Rectangular / Square (Standard)",
                "L-Shaped with alcove / nook",
                "Trapezoidal / Angled walls",
                "Attic room with roof pitch (Dachschräge)",
            ],
            "required": False,
            "is_ai_generated": False,
            "default": None,
        },
        # --- Category 2: Building Fabric & Existing Surfaces ---
        {
            "id": "now_floor_covering",
            "section": "Building Fabric & Existing Surfaces",
            "question": "Current Surface Floor Covering",
            "help": "Existing top surface finish to be removed, sanded, or overlaid.",
            "type": "select",
            "options": [
                "Worn Carpet (Teppichboden)",
                "Old Laminate",
                "Existing Parquet / Wood Planks (Dielen)",
                "Vinyl / PVC Floor",
                "Ceramic Tiles",
                "Bare Subfloor / Pre-renovation state",
            ],
            "required": True,
            "is_ai_generated": False,
            "default": None,
        },
        {
            "id": "now_subfloor_type",
            "section": "Building Fabric & Existing Surfaces",
            "question": "Existing Subfloor Construction",
            "help": "Determines leveling requirements, adhesive bonding, and DIN 4109 acoustic decoupling.",
            "type": "radio",
            "options": [
                "Cement Screed (Zementestrich DIN 18560) — Solid concrete substrate",
                "Wooden Joist Beams (Holzbalkendecke) — Typical in German Altbau older buildings",
                "Anhydrite / Calcium Sulfate Flow Screed (Anhydritestrich)",
                "Unsure / Requires on-site technical inspection",
            ],
            "required": True,
            "is_ai_generated": False,
            "default": None,
        },
        {
            "id": "now_wall_finish",
            "section": "Building Fabric & Existing Surfaces",
            "question": "Existing Wall Surface & Plaster",
            "help": "Vapor permeability and substrate condition for paint and coating selection.",
            "type": "select",
            "options": [
                "Woodchip Wallpaper (Rauhfaser) with multiple paint coats",
                "Smooth Mineral Plaster (Gipsputz / Kalkputz)",
                "Drywall / Gypsum Wallboards (Gipskarton)",
                "Exposed Brick / Solid Masonry",
                "Unsure / Mixed substrates",
            ],
            "required": True,
            "is_ai_generated": False,
            "default": None,
        },
        {
            "id": "now_ceiling_condition",
            "section": "Building Fabric & Existing Surfaces",
            "question": "Existing Ceiling Condition & Finish",
            "help": "Structural integrity, cracks, or existing wallpaper on ceiling.",
            "type": "select",
            "options": [
                "Smooth plaster in sound condition",
                "Wallpapered ceiling (Rauhfaser)",
                "Cracks, flaking paint, or loose plaster requiring repair",
                "Wooden clad / exposed timber beams",
                "Suspended drywall ceiling panels",
                "Unsure",
            ],
            "required": False,
            "is_ai_generated": False,
            "default": None,
        },
        # --- Category 3: Windows, Thermal Envelope & Shading ---
        {
            "id": "now_window_glazing",
            "section": "Windows, Thermal Envelope & Shading",
            "question": "Existing Window Glazing & Frame",
            "help": "Thermal insulation baseline for GEG compliance and federal BEG EM subsidies.",
            "type": "radio",
            "options": [
                "Double-Glazed Insulating Glass (Standard 1995-2015, Uw ~ 1.3 - 1.7)",
                "Triple-Glazed Thermal Units (Modern, Uw <= 0.95 W/m²K)",
                "Older Double-Glazing (Pre-1995 wooden frames with air leakage)",
                "Single-Glazed Windows (High heat loss and condensation)",
                "Unsure",
            ],
            "required": True,
            "is_ai_generated": False,
            "default": None,
        },
        {
            "id": "now_window_frame",
            "section": "Windows, Thermal Envelope & Shading",
            "question": "Window Frame Material",
            "help": "Frame composition for sealing and maintenance assessment.",
            "type": "select",
            "options": [
                "White Plastic / PVC",
                "Natural Wood / Timber",
                "Aluminum",
                "Wood-Aluminum Composite",
                "Unsure",
            ],
            "required": False,
            "is_ai_generated": False,
            "default": None,
        },
        {
            "id": "now_window_shading",
            "section": "Windows, Thermal Envelope & Shading",
            "question": "Exterior Shading & Blackout Capability",
            "help": "Summer thermal protection and room darkening for restful sleep.",
            "type": "radio",
            "options": [
                "External Roller Shutters (Rollläden) — Full blackout and thermal shield",
                "Internal Roller Blinds / Cellular Shades",
                "Standard Curtains Only",
                "No Shading Installed",
            ],
            "required": False,
            "is_ai_generated": False,
            "default": None,
        },
        # --- Category 4: Heating & Technical Installations ---
        {
            "id": "now_heating_system",
            "section": "Heating & Technical Installations",
            "question": "Current Heating Distribution in Room",
            "help": "Heat delivery mechanism and low-temperature suitability.",
            "type": "radio",
            "options": [
                "Standard Wall-Mounted Flat Radiator (Flachheizkörper)",
                "Older Ribbed Cast-Iron Radiator (Rippenheizkörper)",
                "Underfloor Heating (Fußbodenheizung)",
                "Electric Convector / Radiator",
                "No Dedicated Heat Source in Room",
            ],
            "required": True,
            "is_ai_generated": False,
            "default": None,
        },
        {
            "id": "now_radiator_valves",
            "section": "Heating & Technical Installations",
            "question": "Radiator Valve & Control Mechanism",
            "help": "Temperature regulation efficiency and smart home compatibility.",
            "type": "select",
            "options": [
                "Mechanical thermostatic head (Standard 1-5 dial)",
                "Manual screw valve without temperature sensor",
                "Smart digital wireless thermostat",
                "Underfloor heating manifold control",
                "Unsure",
            ],
            "required": False,
            "is_ai_generated": False,
            "default": None,
        },
        {
            "id": "now_electrical_sockets",
            "section": "Heating & Technical Installations",
            "question": "Existing Electrical Outlets & Wiring Condition",
            "help": "Baseline outlet density and electrical safety (DIN 18015).",
            "type": "select",
            "options": [
                "1 to 3 sockets (Insufficient device density, requires multi-plugs)",
                "4 to 6 sockets (Standard residential arrangement)",
                "7 or more sockets with modern ground and RCD protection",
                "Older Altbau wiring without modern safety breaker",
            ],
            "required": False,
            "is_ai_generated": False,
            "default": None,
        },
        # --- Category 5: Observed Deficiencies & Structural Issues ---
        {
            "id": "now_existing_defects",
            "section": "Observed Deficiencies & Constraints",
            "question": "Observed Deficiencies & Structural Issues (Select all that apply)",
            "help": "Pinpoints remedial works required before applying surface finishes.",
            "type": "multiselect",
            "options": [
                "Drafts or cold air sensation near window perimeter",
                "Acoustic footfall noise audible from floor above (DIN 4109 deficit)",
                "Subfloor creaking, uneven floor levelness, or loose boards",
                "Wall micro-cracks, peeling wallpaper, or past moisture marks",
                "High summer heat accumulation under roof or south-facing facade",
                "Insufficient or awkwardly positioned electrical sockets",
                "None / Room is structurally sound and dry",
            ],
            "required": False,
            "is_ai_generated": False,
            "default": None,
        },
        # --- Category 6: Site Documentation & Photos ---
        {
            "id": "now_photos_upload",
            "section": "Site Documentation & Photos",
            "question": "Upload Existing Room Photography or Floorplan Sketches",
            "help": "Upload photos of the current floor, walls, windows, and ceiling (PNG, JPG, PDF).",
            "type": "file_upload",
            "accept_types": ["png", "jpg", "jpeg", "pdf"],
            "caption": "Site photos help the AI consultant accurately assess existing substrates and boundary conditions.",
            "required": False,
            "is_ai_generated": False,
            "default": None,
        },
    ]


def get_static_dreamtwin_questions() -> List[Dict[str, Any]]:
    """
    Returns the standardized German residential target modernization questions for DreamTwin.
    Derived from the 23-field master schema & 6-step wizard (target style, finishes, windows, storage, lighting, budget).
    No default or prefilled answers.
    """
    return [
        # --- Category 1: Design Atmosphere & Style Inspiration ---
        {
            "id": "dream_design_style",
            "section": "Design Atmosphere & Style Inspiration",
            "question": "Target Design Style & Aesthetic Atmosphere",
            "help": "Select an architectural style below to set the creative direction.",
            "type": "radio",
            "options": [
                "🌿 Nordic Warm Minimalist: Natural pale oak, soft warm beige & muted sage, tactile linens, uncluttered lines (Recommended)",
                "🪵 Modern Japandi: Dark smoked oak accents, warm textured limewash walls, low-profile furniture, tranquil harmony",
                "📐 Contemporary Bauhaus: Precise architectural lines, pure white & prussian navy accents, timber balance",
                "🏰 Timeless German Classic: High-profile white baseboards, natural engineered wood parquet, quiet elegance",
                "🧸 Cozy Warm & Tactile: Soft cashmere tones, acoustic fluted oak slat accents, integrated warm 2700K lighting",
                "💡 Architect's Recommendation: Warm neutral tones, certified eco-materials, and acoustic comfort",
            ],
            "required": True,
            "is_ai_generated": False,
            "default": None,
        },
        {
            "id": "dream_color_palette",
            "section": "Design Atmosphere & Style Inspiration",
            "question": "Curated Wall Color Harmony & Accents",
            "help": "Architectural color schemes designed for rest, well-being, and spatial harmony.",
            "type": "radio",
            "options": [
                "Cashmere Beige & Soft Linen (Calming, natural light reflecting, timeless — Recommended)",
                "Soft Sage Green & Warm Natural Wood (Promotes relaxation and restful sleep)",
                "Warm Ethereal Blue & Crisp White Accents (Serene, airy, and refreshing)",
                "Warm Oat & Sand with Contrasting Oak Trim (High visual clarity, calming)",
                "Rich Warm Earth Tones (Oatmeal, terracotta, and warm charcoal)",
                "Custom color palette (Specify your preferred paint shades below)",
            ],
            "required": True,
            "is_ai_generated": False,
            "default": None,
        },
        {
            "id": "dream_color_custom",
            "section": "Design Atmosphere & Style Inspiration",
            "question": "Custom Paint Codes or Color Notes (Optional)",
            "help": "e.g. Farrow & Ball Setting Plaster, RAL 9010 Warm White, or specific manufacturer swatches.",
            "type": "text",
            "placeholder": "e.g. Warm off-white RAL 9010 with a pale sage accent wall behind the bed",
            "required": False,
            "is_ai_generated": False,
            "default": None,
        },
        # --- Category 2: Planned Surface Finishes & Materials ---
        {
            "id": "dream_flooring_choice",
            "section": "Planned Surface Finishes & Materials",
            "question": "Preferred Flooring Material & Tactile Feel",
            "help": "Evaluating tactile comfort, durability, and acoustic impact sound insulation under DIN 4109.",
            "type": "radio",
            "options": [
                "Engineered Oak Parquet with Natural Hardwax Oil (Warm tactile feel, natural wood, repairable, DIN 4109 acoustic decoupling — Recommended)",
                "Natural Linoleum on Cork Underlay (Naturally antibacterial, soft elastic feel, zero chemical emissions)",
                "High-Grade Ecological Laminate with Sound-Absorbing Underlay (Durable, scratch-resistant)",
                "Premium Low-Emission Wool Carpet with Certified Backing (Maximum softness, high acoustic damping)",
                "Ceramic Tiles / Fine Stoneware (Durable, optimal thermal conductivity for underfloor heating)",
            ],
            "required": True,
            "is_ai_generated": False,
            "default": None,
        },
        {
            "id": "dream_wall_coating",
            "section": "Planned Surface Finishes & Materials",
            "question": "Wall Coating & Environmental Health Standards",
            "help": "German DIN and eco-label standards protecting indoor air quality and mold prevention.",
            "type": "radio",
            "options": [
                "Mineral Silicate Anti-Mold Paint (Vapor-permeable, zero VOC, Blauer Engel eco-certified — Highly Recommended)",
                "Natural Clay Plaster / Lehmputz (Humidity regulating, natural allergen defense)",
                "Ecological Washable Bio-Emulsion Paint (Easy to wipe clean, certified low emissions)",
                "One Feature Accent Wall (Eco-Wallpaper) + Low-VOC Mineral Silicate Paint",
            ],
            "required": True,
            "is_ai_generated": False,
            "default": None,
        },
        {
            "id": "dream_baseboards",
            "section": "Planned Surface Finishes & Materials",
            "question": "Preferred Baseboard & Trim Finish",
            "help": "Perimeter transition aesthetic connecting floor and wall surfaces.",
            "type": "radio",
            "options": [
                "High-Profile German Altbau White Baseboards (Berliner Profil 80-120mm)",
                "Modern Flush / Minimalist Skirting (Clean shadow gap or 40mm square edge)",
                "Matching Hardwood / Parquet Veneer Baseboards",
                "Standard White Modern Baseboard (60mm)",
            ],
            "required": False,
            "is_ai_generated": False,
            "default": None,
        },
        # --- Category 3: Windows, Thermal & Heating Upgrades ---
        {
            "id": "dream_window_shading_goal",
            "section": "Windows, Thermal & Heating Upgrades",
            "question": "Target Window & Shading Modernization",
            "help": "Thermal insulation, noise attenuation, and energy grant eligibility.",
            "type": "radio",
            "options": [
                "Upgrade to Triple-Glazed Acoustic Window + Motorized Blackout Rollläden (Eligible for 15% BEG EM federal subsidy grant — Recommended)",
                "Keep Existing Window + Install Custom Thermal Blackout Honeycomb Cellular Shades",
                "Floor-to-Ceiling Drapes with Acoustic & Thermal Blackout Interlining",
                "Standard Blackout Roller Blind is Sufficient",
            ],
            "required": True,
            "is_ai_generated": False,
            "default": None,
        },
        {
            "id": "dream_heating_upgrade",
            "section": "Windows, Thermal & Heating Upgrades",
            "question": "Heating System Modernization",
            "help": "Low-temperature operation and energy efficiency optimization.",
            "type": "radio",
            "options": [
                "Install Thin-Bed Underfloor Heating (Fußbodenheizung — Optimal comfort & heat pump ready)",
                "Replace with Modern Low-Temperature Flat Radiator (High efficiency)",
                "Install Smart Wireless Radiator Thermostats (App & schedule controlled)",
                "Keep Existing Radiator System as is",
            ],
            "required": True,
            "is_ai_generated": False,
            "default": None,
        },
        # --- Category 4: Built-In Storage & Functional Layout ---
        {
            "id": "dream_storage_requirements",
            "section": "Built-In Storage & Functional Layout",
            "question": "Built-In Cabinetry & Storage Requirements",
            "help": "Custom architectural joinery vs. loose furniture.",
            "type": "radio",
            "options": [
                "Floor-to-Ceiling Custom Built-In Wardrobe System with interior lighting",
                "Built-In Alcove Shelving / Nook Cabinetry",
                "Under-Window Bench with Integrated Storage Drawers",
                "Freestanding Wardrobe / Furniture Only (No built-in cabinetry)",
            ],
            "required": False,
            "is_ai_generated": False,
            "default": None,
        },
        {
            "id": "dream_functional_zones",
            "section": "Built-In Storage & Functional Layout",
            "question": "Essential Functional Zones to Plan For",
            "help": "Select all functional zones to incorporate into the room layout.",
            "type": "multiselect",
            "options": [
                "Primary Bed Zone with ergonomic orientation",
                "Floor-to-Ceiling Built-In Wardrobe & Dressing Zone",
                "Dedicated Workstation / Desk Zone with cable management",
                "Cozy Reading Armchair with dedicated side lighting",
                "Padded Play / Exercise Rug Zone",
                "Acoustic Wall Slat Paneling Zone",
            ],
            "required": False,
            "is_ai_generated": False,
            "default": None,
        },
        # --- Category 5: Lighting Concept & Electrical Plan ---
        {
            "id": "dream_lighting_concept",
            "section": "Lighting Concept & Electrical Plan",
            "question": "Lighting Concept & Circadian Atmosphere",
            "help": "Glare-free illumination, dimmability, and circadian well-being.",
            "type": "radio",
            "options": [
                "Multi-Tiered Circadian Lighting (Dimmable warm 2700K ceiling ambient + bedside reading lamps — Recommended)",
                "Indirect LED Ceiling Cove Lighting (Glare-free, gentle ambient wash across ceiling)",
                "Smart Connected Lighting with Automated Scenes (Relax, Reading, Morning energy)",
                "Standard Central Pendant Fixture with Wall Dimmer",
            ],
            "required": True,
            "is_ai_generated": False,
            "default": None,
        },
        {
            "id": "dream_electrical_upgrades",
            "section": "Lighting Concept & Electrical Plan",
            "question": "Electrical Modernization & Socket Expansion",
            "help": "Wiring updates conforming to German DIN 18015 standards.",
            "type": "radio",
            "options": [
                "Comprehensive Rewiring with Bedside Master Off-Switch and USB-C Outlets",
                "Additional Wall Sockets along bed and workstation perimeters (DIN 18015)",
                "Surface-Mounted Decorative Conduits / Minimal Intervention",
                "Keep Existing Electrical Layout as is",
            ],
            "required": False,
            "is_ai_generated": False,
            "default": None,
        },
        # --- Category 6: Project Constraints, Budget & Timeline ---
        {
            "id": "dream_must_keep",
            "section": "Project Constraints, Budget & Timeline",
            "question": "Elements to Preserve / Must Keep (Optional)",
            "help": "Specific structural elements, historic doors, moldings, or furniture not to be removed.",
            "type": "text",
            "placeholder": "e.g. Do not demolish existing ceiling stucco; preserve original wooden door",
            "required": False,
            "is_ai_generated": False,
            "default": None,
        },
        {
            "id": "dream_timeline",
            "section": "Project Constraints, Budget & Timeline",
            "question": "Target Renovation Completion Horizon",
            "help": "Desired timeframe for trade execution and completion.",
            "type": "radio",
            "options": [
                "Immediate (within 1 to 2 months)",
                "Quarterly Planning (3 to 6 months)",
                "Flexible / Strategic planning horizon (6+ months)",
            ],
            "required": False,
            "is_ai_generated": False,
            "default": None,
        },
        {
            "id": "dream_budget_scope",
            "section": "Project Constraints, Budget & Timeline",
            "question": "Target Investment / Budget Scope",
            "help": "Guides material grade selection, trade scheduling, and subsidy matching.",
            "type": "select",
            "options": [
                "Essential Upgrade (€5,000 - €10,000) — Parquet/floor overlay, mineral paint, and lighting updates",
                "Quality Architectural Modernization (€10,000 - €20,000) — New engineered wood parquet, acoustic subfloor, mineral paint, custom built-ins, and smart circadian lighting",
                "Comprehensive High-End Transformation (€20,000+) — Triple-pane windows, underfloor heating, premium bespoke cabinetry",
                "Flexible / Seeking architect's recommendation based on value and BEG subsidies",
            ],
            "required": False,
            "is_ai_generated": False,
            "default": None,
        },
        # --- Category 7: Design Inspiration & Special Wishes ---
        {
            "id": "dream_inspiration_upload",
            "section": "Design Inspiration & Special Wishes",
            "question": "Upload Design Inspiration, Pinterest Saves or Moodboards",
            "help": "Upload visual images that capture the mood, colors, or furniture you love.",
            "type": "file_upload",
            "accept_types": ["png", "jpg", "jpeg", "pdf"],
            "caption": "The AI consultant will analyze visual aesthetics and align trade specifications accordingly.",
            "required": False,
            "is_ai_generated": False,
            "default": None,
        },
        {
            "id": "dream_additional_notes",
            "section": "Design Inspiration & Special Wishes",
            "question": "Additional Special Wishes or Non-Negotiables (Optional)",
            "help": "Describe any unique preferences, family heirlooms, or custom trade requirements.",
            "type": "textarea",
            "placeholder": "e.g. Prefer natural oak wood finishes, need integrated charging ports near the bed, want to minimize visible cables...",
            "required": False,
            "is_ai_generated": False,
            "default": None,
        },
    ]


def get_fallback_questionnaires(
    project_name: str,
    project_description: str = "",
    user_name: str = "",
) -> Dict[str, Any]:
    """
    Intelligent architectural template fallback that provides room-specific AI questions
    (Baby's room, Grandfather's room, Home office, Attic/Loft, Master bedroom, etc.) if AI is offline.
    """
    p_lower = (project_name + " " + project_description).lower()

    # Determine Room Focus Profile
    is_baby = any(w in p_lower for w in ["baby", "kinder", "child", "nursery", "kid", "kleinkind", "säugling"])
    is_senior = any(w in p_lower for w in ["grandpa", "grandma", "grandfather", "grandmother", "senior", "elderly", "barriere", "accessible", "opa", "oma", "barrier"])
    is_office = any(w in p_lower for w in ["office", "arbeitszimmer", "büro", "study", "desk", "studio", "work"])
    is_attic = any(w in p_lower for w in ["attic", "dachgeschoss", "dach", "loft", "schräge", "mansard", "drempel", "kniestock"])

    # -------------------------------------------------------------
    # 1. AI-Generated Baseline Questions for NowTwin
    # -------------------------------------------------------------
    if is_baby:
        now_ai = [
            {
                "id": "now_acoustic_noise",
                "section": "Room-Specific Baseline & Safety",
                "question": "Acoustic Noise Transmission from Adjoining Spaces",
                "help": "Soundproofing baseline for infant sleep and undisturbed rest (DIN 4109).",
                "type": "radio",
                "options": [
                    "Quiet: Minimal sound penetration from adjoining rooms",
                    "Moderate: Footfall from above or living room sounds clearly audible",
                    "High: Significant street traffic or loud household noise transmission",
                ],
                "required": False,
                "is_ai_generated": True,
                "default": None,
            },
            {
                "id": "now_drafts_condensation",
                "section": "Room-Specific Baseline & Safety",
                "question": "Cold Window Drafts & Winter Condensation near Crib Zone",
                "help": "Evaluates thermal comfort and moisture risk near sleep and crawl zones.",
                "type": "radio",
                "options": [
                    "None: Window area remains warm and dry",
                    "Occasional condensation droplets on window sill on cold mornings",
                    "Noticeable cold draft near window sill requiring radiator compensation",
                ],
                "required": False,
                "is_ai_generated": True,
                "default": None,
            },
            {
                "id": "now_radiator_safety",
                "section": "Room-Specific Baseline & Safety",
                "question": "Radiator Surface Temperature & Burn Hazard",
                "help": "Evaluates child-proofing requirements for heating elements.",
                "type": "radio",
                "options": [
                    "Moderate warmth: Radiator is comfortable to touch during winter",
                    "Very hot: Surface reaches high temperatures and needs safety casing",
                    "Underfloor heating present: No hot surface hazard",
                ],
                "required": False,
                "is_ai_generated": True,
                "default": None,
            },
            {
                "id": "now_socket_count",
                "section": "Room-Specific Baseline & Safety",
                "question": "Number of Existing Low Wall Sockets (Child Protection Baseline)",
                "help": "Counts low electrical sockets requiring child-safety shutters (DIN 18015).",
                "type": "number",
                "min_value": 1,
                "max_value": 24,
                "step": 1,
                "unit": "sockets",
                "required": False,
                "is_ai_generated": True,
                "default": None,
            },
        ]
        dream_ai = [
            {
                "id": "dream_nursery_zones",
                "section": "Pediatric & Nursery Vision",
                "question": "Essential Nursery Functional Zones to Prioritize",
                "help": "Select functional zones to be ergonomically arranged in the nursery layout.",
                "type": "multiselect",
                "options": [
                    "Safe Crib/Cot position away from window drafts and radiators",
                    "Ergonomic Nursing / Feeding Armchair with side table and warm task lamp",
                    "Diaper Changing Station with wipe-clean surface and nearby storage",
                    "Built-in Wardrobe with soft-close drawers and child-height hanging",
                    "Low Montessori Toy Shelving and open accessible storage",
                    "Padded Play Rug Zone for tummy time and crawling",
                    "Low Book Display Nook (forward-facing book shelves)",
                ],
                "required": False,
                "is_ai_generated": True,
                "default": None,
            },
            {
                "id": "dream_child_safety",
                "section": "Pediatric & Nursery Vision",
                "question": "Child Safety & Toxic-Free Certifications",
                "help": "Recommended pediatric standards for healthy infant development.",
                "type": "radio",
                "options": [
                    "Full Pediatric Eco-Certification: AgBB zero-emission paints, rounded corners, concealed socket shutters (Recommended)",
                    "Standard Child-Proofing: Socket covers, soft-close hardware, low-VOC paint",
                    "Custom safety plan to be reviewed with architect",
                ],
                "required": False,
                "is_ai_generated": True,
                "default": None,
            },
            {
                "id": "dream_nursery_lighting",
                "section": "Pediatric & Nursery Vision",
                "question": "Nocturnal Nursery Feeding & Sleep Lighting",
                "help": "Amber/red spectrum nightlights that protect infant and parent melatonin levels.",
                "type": "radio",
                "options": [
                    "Ultra-low amber nightlight (1800K, non-disruptive for 2 AM feedings) + warm dimmable ceiling light (Recommended)",
                    "Smart bedside touch lamp with stepless dimming",
                    "Standard warm bedside table lamp",
                ],
                "required": False,
                "is_ai_generated": True,
                "default": None,
            },
        ]
    elif is_senior:
        now_ai = [
            {
                "id": "now_door_thresholds",
                "section": "Accessibility & Safety Baseline",
                "question": "Doorway Thresholds & Step Heights (DIN 18040-2)",
                "help": "Barrier-free access assessment for mobility aids and rollator clearance.",
                "type": "radio",
                "options": [
                    "Flush / Zero threshold: Level transition from hallway (DIN 18040 compliant)",
                    "Low wooden/metal threshold step (1 - 2 cm trip hazard)",
                    "Raised threshold or step (over 2.5 cm requiring ramp modification)",
                ],
                "required": False,
                "is_ai_generated": True,
                "default": None,
            },
            {
                "id": "now_slip_hazard",
                "section": "Accessibility & Safety Baseline",
                "question": "Existing Floor Grip & Slip Resistance",
                "help": "Fall-prevention assessment under German safety norms.",
                "type": "radio",
                "options": [
                    "Adequate grip: Non-slip surface with good tactile traction",
                    "Slippery: Polished tiles or slick laminate requiring caution",
                    "Uneven: Loose carpet edges or uneven floor transitions presenting trip risk",
                ],
                "required": False,
                "is_ai_generated": True,
                "default": None,
            },
            {
                "id": "now_light_switch_access",
                "section": "Accessibility & Safety Baseline",
                "question": "Lighting Switch Placement from Bed Position",
                "help": "Accessible illumination for nocturnal movement and fall reduction.",
                "type": "radio",
                "options": [
                    "Switch accessible directly from bed position without standing",
                    "Switch located only at doorway entrance",
                    "No illuminated or easy-reach switches installed",
                ],
                "required": False,
                "is_ai_generated": True,
                "default": None,
            },
            {
                "id": "now_door_width",
                "section": "Accessibility & Safety Baseline",
                "question": "Clear Door Opening Width (cm)",
                "help": "DIN 18040-2 recommends at least 80 cm (standard) or 90 cm (wheelchair/rollator accessible).",
                "type": "number",
                "min_value": 60,
                "max_value": 120,
                "step": 5,
                "unit": "cm",
                "required": False,
                "is_ai_generated": True,
                "default": None,
            },
        ]
        dream_ai = [
            {
                "id": "dream_barrier_free_features",
                "section": "Barrier-Free Senior Living (DIN 18040)",
                "question": "Key Accessibility & Safety Features to Integrate",
                "help": "Select safety modifications to design into the room.",
                "type": "multiselect",
                "options": [
                    "Level zero-threshold entrance transition from hallway (DIN 18040)",
                    "Non-slip R10 certified wood-look flooring with joint cushioning",
                    "Automatic night pathway lighting (motion-activated amber guide to door)",
                    "Bedside master power switch & emergency call cord preparation",
                    "Wide 90cm door leaf with ergonomic lever handles",
                    "Reinforced wall zones for grab bars or support rails",
                ],
                "required": False,
                "is_ai_generated": True,
                "default": None,
            },
            {
                "id": "dream_kfw_subsidy",
                "section": "Barrier-Free Senior Living (DIN 18040)",
                "question": "KfW Program 159 Barrier Reduction Grant Coordination",
                "help": "Federal funding providing low-interest loans or grants for age-appropriate living.",
                "type": "radio",
                "options": [
                    "Yes: Align all specifications with KfW 159 technical requirements for subsidy grant (Recommended)",
                    "Self-funded: Standard senior-friendly comfort without formal grant application",
                    "Seeking architect's advice on eligibility",
                ],
                "required": False,
                "is_ai_generated": True,
                "default": None,
            },
        ]
    elif is_office:
        now_ai = [
            {
                "id": "now_acoustic_reverberation",
                "section": "Acoustic & Technical Baseline",
                "question": "Acoustic Reverberation & Echo in Space",
                "help": "Evaluates room acoustics for video conferencing and focused work.",
                "type": "radio",
                "options": [
                    "High echo / hollow sound: Hard surfaces reflect voice noticeably",
                    "Moderate: Some reverberation during calls",
                    "Good damping: Existing furnishings provide acoustic absorption",
                ],
                "required": False,
                "is_ai_generated": True,
                "default": None,
            },
            {
                "id": "now_window_glare",
                "section": "Acoustic & Technical Baseline",
                "question": "Screen Glare & Direct Solar Irradiation on Workspace",
                "help": "Evaluates natural daylight angle on computer monitors.",
                "type": "radio",
                "options": [
                    "Significant direct sun causing screen glare during workday",
                    "Indirect daylight: Comfortable light levels with minor reflections",
                    "Low natural daylight: Room is shaded or north-facing",
                ],
                "required": False,
                "is_ai_generated": True,
                "default": None,
            },
            {
                "id": "now_socket_lan",
                "section": "Acoustic & Technical Baseline",
                "question": "Number of Wall Outlets & LAN / Network Connection",
                "help": "Baseline for workstation power distribution and DIN 18015 home office standards.",
                "type": "select",
                "options": [
                    "Only 2-3 sockets, no hardwired LAN (relies on extension cables)",
                    "4-6 sockets, Wi-Fi only",
                    "Dedicated circuits with hardwired CAT-6/7 LAN outlet",
                ],
                "required": False,
                "is_ai_generated": True,
                "default": None,
            },
        ]
        dream_ai = [
            {
                "id": "dream_acoustic_slats",
                "section": "Home Office Acoustic & Workstation Vision",
                "question": "Acoustic Wall Paneling & Video Call Backdrop",
                "help": "Absorbs voice reverberation and creates a professional video presence.",
                "type": "radio",
                "options": [
                    "Fluted Real-Wood Oak Slat Panels on Recycled Acoustic Felt (Class A sound absorption — Recommended)",
                    "Acoustic Fabric Wall Panels behind desk position",
                    "Mineral Silicate Wall Paint with Bookshelves for natural acoustic scattering",
                ],
                "required": False,
                "is_ai_generated": True,
                "default": None,
            },
            {
                "id": "dream_workstation_specs",
                "section": "Home Office Acoustic & Workstation Vision",
                "question": "Dedicated Workstation Ergonomics & Cable Management",
                "help": "Select workstation requirements.",
                "type": "multiselect",
                "options": [
                    "Motorized Height-Adjustable Standing Desk zone (160x80cm minimum)",
                    "In-wall concealed cable conduit for dual/triple monitor arms",
                    "High-CRI 95+ non-flicker video call task lighting (500 lux DIN EN 12464)",
                    "Dedicated lockable document cabinetry / library shelving",
                    "Hardwired high-speed CAT-7 LAN outlet",
                ],
                "required": False,
                "is_ai_generated": True,
                "default": None,
            },
        ]
    elif is_attic:
        now_ai = [
            {
                "id": "now_knee_wall_height",
                "section": "Attic Geometry & Insulation Baseline",
                "question": "Vertical Knee-Wall Height (Kniestock / Drempel)",
                "help": "Height of the vertical wall below the roof slope; dictates bed and furniture placement.",
                "type": "number",
                "min_value": 0.0,
                "max_value": 2.20,
                "step": 0.05,
                "unit": "m",
                "required": False,
                "is_ai_generated": True,
                "default": None,
            },
            {
                "id": "now_summer_heat",
                "section": "Attic Geometry & Insulation Baseline",
                "question": "Summer Overheating under Roof Rafters",
                "help": "Assesses rafter insulation performance (GEG requirements).",
                "type": "radio",
                "options": [
                    "Severe summer overheating: Room gets uncomfortably hot (>28°C)",
                    "Moderate warmth: Noticeably warmer than lower floors",
                    "Well insulated: Room temperature remains stable year-round",
                ],
                "required": False,
                "is_ai_generated": True,
                "default": None,
            },
            {
                "id": "now_roof_skylights",
                "section": "Attic Geometry & Insulation Baseline",
                "question": "Existing Roof Skylights (Velux / Roto)",
                "help": "Assesses condition, condensation, and rain noise transmission.",
                "type": "select",
                "options": [
                    "Older wooden roof windows (>15 years, thermal loss / condensation)",
                    "Modern double/triple-glazed roof windows in good condition",
                    "No roof windows currently installed",
                ],
                "required": False,
                "is_ai_generated": True,
                "default": None,
            },
        ]
        dream_ai = [
            {
                "id": "dream_attic_knee_storage",
                "section": "Attic Optimization & Thermal Vision",
                "question": "Bespoke Knee-Wall (Kniestock) Storage Solution",
                "help": "Maximizes otherwise wasted floor area under low roof slopes.",
                "type": "radio",
                "options": [
                    "Custom built-in sliding drawer units tailored to roof angle (Recommended)",
                    "Open bespoke low shelving with integrated warm LED strip lighting",
                    "Standard freestanding low furniture",
                ],
                "required": False,
                "is_ai_generated": True,
                "default": None,
            },
            {
                "id": "dream_skylight_automation",
                "section": "Attic Optimization & Thermal Vision",
                "question": "Automated Solar Roof Windows & Shading",
                "help": "Rain sensors and external solar heat blinds for roof windows.",
                "type": "radio",
                "options": [
                    "Solar-powered motorized skylights with rain sensors and external blackout heat shutters (Recommended)",
                    "Manual high-performance triple-glazed roof window with thermal blind",
                    "Keep existing roof windows as are",
                ],
                "required": False,
                "is_ai_generated": True,
                "default": None,
            },
        ]
    else:
        # Default / Master Bedroom
        now_ai = [
            {
                "id": "now_acoustic_noise",
                "section": "Acoustic & Environmental Baseline",
                "question": "Acoustic Noise Transmission from Adjoining Spaces",
                "help": "Soundproofing baseline for sleep and concentration (DIN 4109).",
                "type": "radio",
                "options": [
                    "Quiet: Minimal sound penetration from adjoining rooms",
                    "Moderate: Footfall from above or living room sounds audible",
                    "High: Significant street traffic or household noise transmission",
                ],
                "required": False,
                "is_ai_generated": True,
                "default": None,
            },
            {
                "id": "now_socket_count",
                "section": "Electrical & Installation Baseline",
                "question": "Number of Existing Wall Sockets in Room",
                "help": "Baseline for modern device density and DIN 18015 compliance.",
                "type": "number",
                "min_value": 1,
                "max_value": 24,
                "step": 1,
                "unit": "sockets",
                "required": False,
                "is_ai_generated": True,
                "default": None,
            },
            {
                "id": "now_drafts_condensation",
                "section": "Thermal Envelope & Baseline",
                "question": "Winter Drafts & Window Sill Condensation",
                "help": "Evaluates thermal comfort and thermal bridging.",
                "type": "radio",
                "options": [
                    "None: Window area remains warm and dry",
                    "Occasional condensation on window sill in winter",
                    "Noticeable cold draft near window sill",
                ],
                "required": False,
                "is_ai_generated": True,
                "default": None,
            },
        ]
        dream_ai = [
            {
                "id": "dream_custom_wardrobe_type",
                "section": "Master Suite & Storage Vision",
                "question": "Custom Wardrobe Division & Interior Fittings",
                "help": "Architectural cabinetry specification for organized storage.",
                "type": "radio",
                "options": [
                    "Full-height built-in wardrobe with floor-to-ceiling smoked glass doors and warm interior sensor lighting (Recommended)",
                    "Minimalist flush matte lacquer hinged doors with integrated handle profiles",
                    "Walk-in dressing corner separated by acoustic room divider",
                    "Freestanding classic wooden wardrobe",
                ],
                "required": False,
                "is_ai_generated": True,
                "default": None,
            },
            {
                "id": "dream_bed_headboard_wall",
                "section": "Master Suite & Storage Vision",
                "question": "Feature Headboard Wall Finish",
                "help": "Focal design element providing acoustic damping and visual warmth.",
                "type": "radio",
                "options": [
                    "Acoustic fluted oak slats on dark felt with concealed indirect LED wash (Recommended)",
                    "Textured mineral lime plaster in warm earth tone",
                    "Designer botanical or geometric eco-wallpaper mural",
                    "Monochromatic smooth mineral paint",
                ],
                "required": False,
                "is_ai_generated": True,
                "default": None,
            },
        ]

    return {
        "project_name": project_name,
        "project_description": project_description,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "now_twin": {
            "title": "NowTwin — Physical Site Baseline Survey",
            "description": "Section 1: Standard Core Baseline Questions • Section 2: AI-Generated Baseline Analysis.",
            "questions": get_static_nowtwin_questions() + now_ai,
        },
        "dream_twin": {
            "title": "DreamTwin — Target Modernization & Aesthetic Vision",
            "description": "Section 1: Standard Modernization Specifications • Section 2: AI-Generated Design Guidance.",
            "questions": get_static_dreamtwin_questions() + dream_ai,
        },
    }


def generate_questionnaires(
    project_name: str,
    project_description: str = "",
    user_name: str = "",
) -> Dict[str, Any]:
    """
    Uses Google Gemini AI agent to dynamically generate AI questions for NowTwin and DreamTwin
    tailored strictly to the Project Name and Renovation Description.
    Merges with the standardized questions for both twins.
    Falls back gracefully to intelligent architectural templates if AI is offline or rate-limited.
    """
    key = get_gemini_api_key()
    fallback = get_fallback_questionnaires(project_name, project_description, user_name)

    if not key:
        return fallback

    prompt = f"""You are the Lead Digital Twin Architect at RenovAIte Germany.
Project Name: "{project_name}"
Renovation Idea & Scope: "{project_description or 'Residential room modernization'}"
Client: "{user_name or 'Homeowner'}"

Task: Deeply analyze the user's project name and renovation idea. Generate two sets of AI-GENERATED questions that complement our existing standard architectural questions:

1. NowTwin AI-Generated Questions (3 to 5 questions):
   - Analyze the current physical space baseline for "{project_name}" and "{project_description}".
   - Identify missing baseline information, structural constraints, acoustic deficits, draft sources, or safety hazards that the homeowner didn't explicitly describe.
   - Clarify ambiguities in the existing space.
   - For all questions, set "is_ai_generated": true and "default": null.
   - Include diverse types: "radio", "select", "multiselect", "number", "text".

2. DreamTwin AI-Generated Questions (4 to 7 questions):
   - Analyze the homeowner's envisioned target renovation.
   - Identify missing details in their design vision, lifestyle habits, functional layout, and material preferences.
   - Clarify ambiguities (e.g. if they want a modern, cozy, child-safe, or quiet room).
   - If the user has no clear idea of how they want the room to look, do NOT leave them with blank or overly open-ended questions. Provide helpful questions with predefined options, design suggestions, inspiration, and recommendations to guide them through the decision-making process. Prepend "(Recommended)" to the top architectural choice.
   - For all questions, set "is_ai_generated": true and "default": null.
   - Include diverse types: "radio", "select", "multiselect", "number", "text", "textarea".

IMPORTANT: Do NOT supply default or prefilled values as user answers. "default" must always be null.

Return ONLY raw JSON with this exact schema:
{{
  "now_ai_questions": [
    {{
      "id": "now_ai_1",
      "section": "Room-Specific Baseline & Safety",
      "question": "Question text",
      "help": "Help explanation",
      "type": "radio|select|multiselect|number|text",
      "options": ["Option 1", "Option 2"],
      "default": null,
      "unit": "optional unit",
      "min_value": 0,
      "max_value": 100,
      "step": 1,
      "required": false,
      "is_ai_generated": true
    }}
  ],
  "dream_ai_questions": [
    {{
      "id": "dream_ai_1",
      "section": "Room-Specific Target Vision",
      "question": "Question text",
      "help": "Help explanation",
      "type": "radio|select|multiselect|text|textarea",
      "options": ["Option 1 (Recommended)", "Option 2", "Option 3"],
      "default": null,
      "required": false,
      "is_ai_generated": true
    }}
  ]
}}"""

    try:
        raw_text = _generate_via_rest(
            api_key=key,
            contents=[{"role": "user", "parts": [{"text": prompt}]}],
            system_prompt="You are a Lead German Architectural Digital Twin Engine. Output only strictly valid JSON matching the requested schema.",
            model=DEFAULT_MODEL,
        )

        clean_text = raw_text.strip()
        if "```json" in clean_text:
            clean_text = re.search(r"```json\s*(\{.*?\})\s*```", clean_text, re.DOTALL).group(1)
        elif "```" in clean_text:
            clean_text = re.search(r"```\s*(\{.*?\})\s*```", clean_text, re.DOTALL).group(1)

        parsed = json.loads(clean_text)
        now_ai_list = parsed.get("now_ai_questions", [])
        dream_ai_list = parsed.get("dream_ai_questions", [])

        # Validate that we received at least some AI questions
        if isinstance(now_ai_list, list) and isinstance(dream_ai_list, list) and len(dream_ai_list) >= 2:
            # Ensure every question has is_ai_generated: True and default: None
            for q in now_ai_list:
                q["is_ai_generated"] = True
                q["default"] = None
            for q in dream_ai_list:
                q["is_ai_generated"] = True
                q["default"] = None

            return {
                "project_name": project_name,
                "project_description": project_description,
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "now_twin": {
                    "title": "NowTwin — Physical Site Baseline Survey",
                    "description": "Section 1: Standard Core Baseline Questions • Section 2: AI-Generated Baseline Analysis.",
                    "questions": get_static_nowtwin_questions() + now_ai_list,
                },
                "dream_twin": {
                    "title": "DreamTwin — Target Modernization & Aesthetic Vision",
                    "description": "Section 1: Standard Modernization Specifications • Section 2: AI-Generated Design Guidance.",
                    "questions": get_static_dreamtwin_questions() + dream_ai_list,
                },
            }
    except Exception as exc:
        print(f"[QUESTIONNAIRE] AI generation error: {exc}. Falling back to architectural template.")

    return fallback


def get_or_create_project_questionnaires(
    user_email: str,
    project_number: int,
    project_name: str,
    project_description: str = "",
    user_name: str = "",
    force_regenerate: bool = False,
) -> Dict[str, Any]:
    """
    Retrieves project questionnaires from local disk or S3,
    or generates them via AI agent on first access.
    Guarantees both Standard Questions and AI-Generated Questions are present.
    """
    q_path = get_project_questionnaires_path(user_email, project_number, project_name)

    def _ensure_standard_questions_present(data: Dict[str, Any]) -> Dict[str, Any]:
        """Ensures both twins have their standard questions even if loaded from older format."""
        if not isinstance(data, dict):
            return data
        now_t = data.get("now_twin", {})
        dream_t = data.get("dream_twin", {})

        # NowTwin standard check
        now_qs = now_t.get("questions", [])
        existing_now_ids = {q.get("id") for q in now_qs if isinstance(q, dict)}
        std_now = get_static_nowtwin_questions()
        missing_now = [q for q in std_now if q["id"] not in existing_now_ids]
        if missing_now:
            now_t["questions"] = missing_now + now_qs

        # DreamTwin standard check
        dream_qs = dream_t.get("questions", [])
        existing_dream_ids = {q.get("id") for q in dream_qs if isinstance(q, dict)}
        std_dream = get_static_dreamtwin_questions()
        missing_dream = [q for q in std_dream if q["id"] not in existing_dream_ids]
        if missing_dream:
            dream_t["questions"] = missing_dream + dream_qs

        return data

    # 1. Local Cache check (unless force_regenerate)
    if not force_regenerate and os.path.exists(q_path):
        try:
            with open(q_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and "now_twin" in data and "dream_twin" in data:
                return _ensure_standard_questions_present(data)
        except Exception as e:
            print(f"[QUESTIONNAIRE] Error reading local questionnaire: {e}")

    # 2. AWS S3 check
    if not force_regenerate:
        try:
            s3_data = fetch_questionnaires_from_s3(user_email, project_number, project_name)
            if s3_data and isinstance(s3_data, dict) and "now_twin" in s3_data and "dream_twin" in s3_data:
                enriched = _ensure_standard_questions_present(s3_data)
                with open(q_path, "w", encoding="utf-8") as f:
                    json.dump(enriched, f, indent=2, ensure_ascii=False)
                return enriched
        except Exception as s3_err:
            print(f"[QUESTIONNAIRE] S3 fetch notice: {s3_err}")

    # 3. Generate dynamically via Gemini AI Agent
    generated = generate_questionnaires(
        project_name=project_name,
        project_description=project_description,
        user_name=user_name,
    )

    # Save locally
    try:
        with open(q_path, "w", encoding="utf-8") as f:
            json.dump(generated, f, indent=2, ensure_ascii=False)
    except Exception as save_err:
        print(f"[QUESTIONNAIRE] Error saving generated questionnaires: {save_err}")

    # Sync to AWS S3
    try:
        sync_questionnaires_to_s3(user_email, project_number, project_name, generated)
    except Exception as s3_sync_err:
        print(f"[QUESTIONNAIRE] S3 sync notice: {s3_sync_err}")

    return generated


def load_questionnaire_answers(
    user_email: str,
    project_number: int,
    project_name: str,
    sync_from_s3: bool = True,
) -> Dict[str, Any]:
    """
    Loads saved NowTwin and DreamTwin questionnaire answers from local disk or AWS S3.
    Only returns answers explicitly provided by the user.
    """
    ans_path = get_project_questionnaire_answers_path(user_email, project_number, project_name)

    # 1. Local disk read
    if os.path.exists(ans_path):
        try:
            with open(ans_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except Exception as err:
            print(f"[QUESTIONNAIRE] Error reading local answers: {err}")

    # 2. AWS S3 read
    if sync_from_s3:
        try:
            s3_answers = fetch_questionnaire_answers_from_s3(user_email, project_number, project_name)
            if s3_answers and isinstance(s3_answers, dict):
                with open(ans_path, "w", encoding="utf-8") as f:
                    json.dump(s3_answers, f, indent=2, ensure_ascii=False)
                return s3_answers
        except Exception as s3_err:
            print(f"[QUESTIONNAIRE] S3 answers notice: {s3_err}")

    return {
        "now_twin": {},
        "dream_twin": {},
        "last_updated": None,
    }


def save_questionnaire_answers(
    user_email: str,
    project_number: int,
    project_name: str,
    twin_type: str,  # 'now_twin' or 'dream_twin'
    answers: Dict[str, Any],
    project_id: str = "",
    project_desc: str = "",
    user_name: str = "",
) -> str:
    """
    Persists questionnaire answers locally and syncs them to Amazon S3.
    Only considers non-empty values explicitly provided by the user.
    Iteratively updates the Executive Project Summary so answered questions
    directly verify parameters and reflect trade decisions.
    """
    ans_path = get_project_questionnaire_answers_path(user_email, project_number, project_name)
    now_iso = datetime.now(timezone.utc).isoformat()

    current_data = load_questionnaire_answers(user_email, project_number, project_name, sync_from_s3=False)
    if twin_type not in current_data:
        current_data[twin_type] = {}

    # Filter out empty or None answers so only explicitly provided info is saved
    clean_answers = {}
    for k, v in answers.items():
        if v is not None and v != "" and v != []:
            clean_answers[k] = v

    current_data[twin_type].update(clean_answers)
    current_data["last_updated"] = now_iso
    current_data["project_name"] = project_name
    current_data["project_number"] = project_number

    # 1. Save local JSON file
    try:
        with open(ans_path, "w", encoding="utf-8") as f:
            json.dump(current_data, f, indent=2, ensure_ascii=False)
    except Exception as exc:
        print(f"[QUESTIONNAIRE] Error saving answers locally: {exc}")

    # 2. Sync to AWS S3
    try:
        sync_questionnaire_answers_to_s3(user_email, project_number, project_name, current_data)
    except Exception as s3_exc:
        print(f"[QUESTIONNAIRE] S3 answers sync warning: {s3_exc}")

    # 3. Iteratively Feed Answers into Project Summary & Digital Twin
    try:
        from services.summary_service import load_project_summary, save_project_summary
        summary = load_project_summary(
            user_email=user_email,
            project_number=project_number,
            project_name=project_name,
            project_desc=project_desc,
            user_name=user_name,
            sync_from_s3=False,
        )

        living_params = summary.get("living_parameters", [])
        param_dict = {p["param"]: p for p in living_params if isinstance(p, dict) and "param" in p}

        # Update from NowTwin answers
        now_ans = current_data.get("now_twin", {})
        if "now_floor_area" in now_ans and now_ans["now_floor_area"]:
            area_val = f"{now_ans['now_floor_area']} m²"
            if "Effective Floor Area" in param_dict:
                param_dict["Effective Floor Area"]["value"] = area_val
                param_dict["Effective Floor Area"]["confirmed"] = True
            else:
                living_params.append({"param": "Effective Floor Area", "value": area_val, "confirmed": True})

        if "now_subfloor_type" in now_ans and now_ans["now_subfloor_type"]:
            sub_val = str(now_ans["now_subfloor_type"]).split("—")[0].strip()
            if "Subfloor Substrate" in param_dict:
                param_dict["Subfloor Substrate"]["value"] = sub_val
                param_dict["Subfloor Substrate"]["confirmed"] = True
            else:
                living_params.append({"param": "Subfloor Substrate", "value": sub_val, "confirmed": True})

        if "now_ceiling_height" in now_ans and now_ans["now_ceiling_height"]:
            h_val = f"{now_ans['now_ceiling_height']} m"
            if "Clear Ceiling Height" in param_dict:
                param_dict["Clear Ceiling Height"]["value"] = h_val
                param_dict["Clear Ceiling Height"]["confirmed"] = True
            else:
                living_params.append({"param": "Clear Ceiling Height", "value": h_val, "confirmed": True})

        # Update from DreamTwin answers
        dream_ans = current_data.get("dream_twin", {})
        trades_matrix = summary.get("trades_matrix", [])
        trades_dict = {t["trade_key"]: t for t in trades_matrix if isinstance(t, dict) and "trade_key" in t}

        if "dream_flooring_choice" in dream_ans and dream_ans["dream_flooring_choice"]:
            fl_val = str(dream_ans["dream_flooring_choice"]).split("(")[0].strip()
            if "Flooring Material Specification" in param_dict:
                param_dict["Flooring Material Specification"]["value"] = fl_val
                param_dict["Flooring Material Specification"]["confirmed"] = True
            if "flooring" in trades_dict:
                trades_dict["flooring"]["status"] = "Selected"
                trades_dict["flooring"]["progress_pct"] = 90
                trades_dict["flooring"]["selected_spec"] = fl_val
            else:
                trades_matrix.append({
                    "trade_key": "flooring",
                    "name": "Flooring & Subfloor",
                    "icon": "🪵",
                    "status": "Selected",
                    "progress_pct": 90,
                    "selected_spec": fl_val,
                    "alternatives": "Evaluated in DreamTwin questionnaire",
                    "rationale": "Selected via user design questionnaire.",
                    "subsidy_eligible": False,
                    "inquiry_prompt": f"Detail the subfloor preparation for {fl_val}.",
                })

        if "dream_wall_coating" in dream_ans and dream_ans["dream_wall_coating"]:
            w_val = str(dream_ans["dream_wall_coating"]).split("(")[0].strip()
            if "Wall & Ceiling Surface Coating" in param_dict:
                param_dict["Wall & Ceiling Surface Coating"]["value"] = w_val
                param_dict["Wall & Ceiling Surface Coating"]["confirmed"] = True
            if "walls" in trades_dict:
                trades_dict["walls"]["status"] = "Selected"
                trades_dict["walls"]["progress_pct"] = 95
                trades_dict["walls"]["selected_spec"] = w_val
            else:
                trades_matrix.append({
                    "trade_key": "walls",
                    "name": "Wall & Ceiling Surface Coatings",
                    "icon": "🎨",
                    "status": "Selected",
                    "progress_pct": 95,
                    "selected_spec": w_val,
                    "alternatives": "Evaluated in DreamTwin questionnaire",
                    "rationale": "Selected via user design questionnaire.",
                    "subsidy_eligible": False,
                    "inquiry_prompt": f"Detail surface preparation for {w_val}.",
                })

        # Update objectives
        objectives = summary.get("objectives", {})
        if "dream_design_style" in dream_ans and dream_ans["dream_design_style"]:
            style_str = str(dream_ans["dream_design_style"]).split(":")[0].replace("🌿", "").replace("🧸", "").replace("🏡", "").replace("🪵", "").strip()
            objectives["target_vision"] = style_str

        if "dream_color_palette" in dream_ans and dream_ans["dream_color_palette"]:
            pal_str = str(dream_ans["dream_color_palette"]).split("(")[0].strip()
            objectives["color_harmony"] = pal_str

        if "dream_budget_scope" in dream_ans and dream_ans["dream_budget_scope"]:
            b_str = str(dream_ans["dream_budget_scope"]).split("—")[0].strip()
            objectives["investment_scope"] = b_str

        summary["objectives"] = objectives
        summary["is_empty"] = False
        summary["living_parameters"] = living_params
        summary["trades_matrix"] = list(trades_dict.values()) if trades_dict else trades_matrix

        # Update milestones
        milestones = summary.get("milestones", [])
        milestone_title = f"{'NowTwin Baseline' if twin_type == 'now_twin' else 'DreamTwin Target Specifications'} Survey Saved"
        if not any(m.get("stage_title") == milestone_title for m in milestones):
            milestones.append({
                "stage_title": milestone_title,
                "timestamp": now_iso,
                "summary": f"Completed structured {twin_type.replace('_', ' ').title()} survey data collection.",
                "icon": "📋" if twin_type == "now_twin" else "✨",
                "status": "Verified",
            })
        summary["milestones"] = milestones
        summary["progress_pct"] = min(90, max(summary.get("progress_pct", 30), 55))

        save_project_summary(user_email, project_number, project_name, summary)
    except Exception as sum_upd_err:
        print(f"[QUESTIONNAIRE] Summary auto-update note: {sum_upd_err}")

    return ans_path
