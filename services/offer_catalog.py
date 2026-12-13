# Materials and price ranges for the three renovation offers
"""
Each offer uses one material per piece of work. Prices are rough German consumer prices
(2025/2026, incl. VAT, material and installation) collected from public cost guides such as
aroundhome.de, clean-invoice.com, co2online.de and energie-fachberater.de. They are estimates,
not quotes: review them regularly.

Entries marked "assumption" had no usable public source and need checking first.
"""

from dataclasses import dataclass
from typing import Dict, List, Tuple


@dataclass(frozen=True)
class Material:
    name: str          # shown to the user (English; German in locales/de/plan.json, see catalog_texts)
    look: str          # used to describe the result to the image model (stays English)
    price_min: float   # € per unit
    price_max: float
    fixed: float = 0.0  # € per job: travel, small parts
    uw: float = 0.0     # windows only
    pattern: str = "straight"  # floors only: "herringbone" needs more offcut


TIERS = [
    ("budget", "Budget", "Solid materials at the lowest price"),
    ("balanced", "Balanced", "Better quality and a longer life"),
    ("premium", "Premium", "The best materials and finish"),
]

Trio = Tuple[Material, Material, Material]

FLOORS: Dict[str, Trio] = {
    # No floor chosen yet: three different kinds of floor
    "mixed": (
        Material("Laminate, oak look", "light oak-look laminate planks", 35, 50, 120),
        Material("Rigid vinyl, wood look", "natural oak-look rigid vinyl planks", 50, 70, 120),
        Material("Real oak parquet", "matt oiled real oak parquet planks", 85, 130, 120),
    ),
    "Oak parquet": (
        Material("Oak parquet, click system", "light real oak parquet strips", 65, 95, 120),
        Material("Oak planks, glued down", "wide matt oiled oak floor planks", 95, 140, 120),
        # assumption: herringbone surcharge
        Material("Oak herringbone parquet", "oiled oak parquet in a herringbone pattern", 140, 200, 120, pattern="herringbone"),
    ),
    "Laminate": (
        Material("Laminate, 7 mm", "light oak-look laminate planks", 27, 40, 120),
        Material("Laminate, 8 mm, hard-wearing", "natural oak-look laminate planks with a fine wood texture", 40, 55, 120),
        Material("Laminate, 12 mm, water-resistant", "wide oak-look laminate planks with bevelled edges", 55, 75, 120),
    ),
    "Vinyl": (
        Material("Click vinyl", "light wood-look vinyl planks", 35, 50, 120),
        Material("Rigid vinyl with sound layer", "natural oak-look rigid vinyl planks", 50, 70, 120),
        Material("Glued design vinyl, herringbone", "oak-look design vinyl in a herringbone pattern", 70, 100, 120, pattern="herringbone"),
    ),
    "Linoleum": (  # assumption
        Material("Linoleum sheet", "plain light grey linoleum floor", 45, 65, 120),
        Material("Click linoleum planks", "warm grey marbled linoleum planks", 60, 80, 120),
        Material("Linoleum with inlay pattern", "two-tone linoleum floor with a subtle inlay border", 80, 115, 120),
    ),
    "Carpet": (  # assumption
        Material("Short-pile carpet", "short-pile light grey fitted carpet", 25, 40, 120),
        Material("Soft velour carpet", "soft beige velour fitted carpet", 42, 62, 120),
        Material("Wool carpet", "thick natural wool fitted carpet", 75, 115, 120),
    ),
    "Tiles": (
        Material("Ceramic tiles, 30 × 60 cm", "light grey ceramic floor tiles, 30 by 60 cm", 45, 70, 120),
        Material("Porcelain tiles, 60 × 60 cm", "warm stone-look porcelain floor tiles, 60 by 60 cm", 65, 90, 120),
        Material("Large porcelain tiles, 60 × 120 cm", "large marble-look porcelain floor tiles, 60 by 120 cm, with very thin joints", 95, 140, 120),
    ),
}
# Sealing under floor tiles in bathrooms, € per m²
WET_ROOM_SEALING = (25, 45)

WALLS: Dict[str, Trio] = {
    "dry": (
        Material("Matt emulsion paint", "smooth matt painted walls", 8, 15, 80),
        Material("Mineral silicate paint", "velvety matt mineral-painted walls", 14, 22, 80),
        Material("Clay plaster", "natural clay-plastered walls with a soft, slightly textured surface", 35, 60, 80),
    ),
    "wet": (
        Material("Moisture-resistant paint", "smooth matt painted walls", 10, 17, 80),
        Material("Mineral silicate paint", "velvety matt mineral-painted walls", 14, 22, 80),
        Material("Lime plaster", "smooth lime-plastered walls with a subtle natural texture", 28, 42, 80),
    ),
}

# € per standard window of about 1.2 × 1.35 m, old window removed
WINDOWS: Trio = (
    Material("Double glazing, PVC frame", "new white PVC window frames", 450, 750, 100, uw=1.10),
    Material("Triple glazing, PVC frame", "new slim white triple-glazed window frames", 650, 1000, 100, uw=0.90),
    Material("Triple glazing, wood-aluminium frame", "new window frames in natural wood on the inside", 1050, 1600, 100, uw=0.80),
)

# First entry: € for one ceiling light. Others: € per spotlight.
LIGHTING: Trio = (
    Material("LED ceiling light", "one simple modern LED ceiling light", 140, 280),
    Material("Dimmable LED spotlights", "evenly spaced recessed dimmable LED ceiling spotlights", 60, 110, 100),
    # assumption: smart surcharge
    Material("Smart spotlights and LED strips", "recessed LED ceiling spotlights plus soft indirect LED strip lighting", 110, 190, 350),
)

# First two: € per radiator. Third: € per m² of floor.
HEATING: Trio = (
    Material("New compact radiator", "a new white compact panel radiator", 350, 650),
    Material("Flat design radiator", "a slim flat-front design radiator", 550, 950),
    Material("Underfloor heating", "no visible radiator, underfloor heating instead", 60, 120, 400),
)

# € per metre of cupboard width
STORAGE: Trio = (
    Material("Freestanding wardrobe", "a simple white freestanding wardrobe", 200, 400),  # assumption
    Material("Made-to-measure built-in", "a plain built-in wardrobe that fits the wall exactly", 800, 1500),
    Material("Floor-to-ceiling built-in, wood fronts", "a floor-to-ceiling built-in wardrobe with real wood fronts", 1800, 3000),
)
STORAGE_WIDTH_M = 2.0


def catalog_texts() -> List[str]:
    """Every text from this file that is shown to the user (offer names, taglines, material names)."""
    texts = [x for _, name, tagline in TIERS for x in (name, tagline)]
    trios = [*FLOORS.values(), *WALLS.values(), WINDOWS, LIGHTING, HEATING, STORAGE]
    texts += [m.name for trio in trios for m in trio]
    return texts
