"""COST AGENT: estimates the price of the renovation work. NO LLM inside, on purpose.

Why plain maths instead of asking an LLM?  Prices must be repeatable and explainable: same input -> same
number, and every line can be traced to a published price range. An LLM would invent numbers.
Why a JSON file for prices?  Prices change every year and differ by region. A non-programmer can update
data/cost_catalog.json without touching code, and the file records the source, URL and date of every price.

Formula per work item:  quantity x published price per unit (guide range, incl. VAT) / 1.19   (net)
The site set-up line has no published price, so it stays: hours x hourly rate + material (an assumption).
Then: + surcharges (people living there, old building), + 19 % VAT, minus a possible grant.
Labour hours per unit are still calculated: the Schedule agent turns them into working days.
The guide pages are NOT read at run time: the ranges were copied into the JSON, so no website is needed.

Two inputs come from OTHER agents (this is the 'chain' between agents):
  * grant   - found by the Regulation agent in the BEG funding document (see regulation_agent.find_grant)
  * economy - set by the orchestrator's budget loop when the first estimate is over the user's budget"""
import json
import math

from pipeline import dbg
from pipeline.config import COST_CATALOG
from pipeline.schemas import CostEstimate, CostLine, Grant, RoomRequest

WINDOW_AREA_M2 = 1.5      # assumed average window size, deducted from the wall area to be painted
DOOR_AREA_M2 = 1.85       # one standard door, deducted too


def _catalog() -> dict:
    """Load the price list. Read on every call so that editing the JSON takes effect immediately."""
    return json.loads(COST_CATALOG.read_text(encoding="utf-8"))


def detect_items(query: str, catalog: dict) -> list[str]:
    """Which work types does the user's text mention? Simple keyword match against the catalogue
    (e.g. 'window', 'glazing' -> 'windows'). The result decides which price lines are added up."""
    q = query.lower()
    return [k for k, v in catalog["items"].items() if any(w in q for w in v["keywords"])]


def quantities(room: RoomRequest) -> dict:
    """Room -> quantities per unit type (also used by the package engine in cost_packages.py)."""
    net_wall = max(room.wall_area - room.windows_count * WINDOW_AREA_M2 - DOOR_AREA_M2, 1.0)
    return {"floor": room.floor_area, "net_wall": round(net_wall, 2), "windows": max(room.windows_count, 1), "room": 1}


def _line(label: str, qty: float, unit: str, h_min: float, h_max: float, m_min: float, m_max: float,
          lab: dict, factor: float) -> CostLine:
    """One price line = labour (hours x rate) + material. Min uses the low values, max the high values."""
    hours_min, hours_max = qty * h_min, qty * h_max
    labour_min, labour_max = hours_min * lab["rate_min"] * factor, hours_max * lab["rate_max"] * factor
    mat_min, mat_max = qty * m_min, qty * m_max
    return CostLine(item=label, quantity=round(qty, 2), unit=unit,
                    hours_min=round(hours_min, 1), hours_max=round(hours_max, 1),
                    labour_min=round(labour_min, 2), labour_max=round(labour_max, 2),
                    material_min=round(mat_min, 2), material_max=round(mat_max, 2),
                    min_total=round(labour_min + mat_min, 2), max_total=round(labour_max + mat_max, 2),
                    source="assumption")


def _guide_line(it: dict, qty: float, vat: float, factor: float, economy: bool) -> CostLine:
    """One price line from a PUBLISHED price range (incl. VAT) per unit. Converted to net here because
    surcharges and VAT are added on the net total later. Hours are kept only for the Schedule agent.
    Economy = the cheaper half of the market range: the upper price becomes sqrt(min x max)."""
    p_min, p_max = it["price_min"], it["price_max"]
    if economy:
        p_max = math.sqrt(p_min * p_max)
    net_min, net_max = qty * p_min / (1 + vat) * factor, qty * p_max / (1 + vat) * factor
    return CostLine(item=it["label"], quantity=round(qty, 2), unit=it["unit"],
                    hours_min=round(qty * it["hours_min"], 1), hours_max=round(qty * it["hours_max"], 1),
                    min_total=round(net_min, 2), max_total=round(net_max, 2),
                    unit_price_min=round(p_min, 2), unit_price_max=round(p_max, 2),
                    source=f"{it['source']}, accessed {it['accessed']}", url=it["url"],
                    note=f"EUR {p_min:,.0f}-{p_max:,.0f} per {it['unit']} incl. VAT ({it['status']}: {it['source']})")


def estimate(room: RoomRequest, grant: Grant | None = None, economy: bool = False,
             items: list[str] | None = None) -> CostEstimate:
    cat = _catalog()
    lab, factor = cat["labour"], cat["region_factor"]

    # --- 1. Which work did the user ask for? -------------------------------------------------------
    # Normally the Scope agent's list. Without it (e.g. called directly) fall back to keyword matching.
    items = [i for i in items if i in cat["items"]] if items is not None else detect_items(room.query, cat)
    if not items:
        # Guardrail: never guess a price for work we cannot price. Say so instead of returning a number.
        priced = ", ".join(v["label"].split(":")[0].split(" (")[0] for v in cat["items"].values())
        return CostEstimate(lines=[], total_min=0, total_max=0, region_factor=factor, assumptions=[
            "None of the requested work matches the price list, so nothing was priced (no guessing).",
            f"Work types currently priced: {priced}. Add an entry to data/cost_catalog.json to cover more.",
            cat["_status"]])

    # --- 2. Turn the room into quantities (m2 of wall, m2 of floor, number of windows ...) ---------
    base = quantities(room)
    net_wall = base["net_wall"]
    assumptions: list[str] = []
    if room.windows_count == 0:
        assumptions.append("0 windows given, priced as 1 piece for the window item.")

    # ===== BREAKPOINT 5 (debug mode): inside the COST agent. No LLM here, only maths. =================
    # `items` = work found in the user's text, `base` = the room quantities used, `lab` = hourly rate + VAT.
    if dbg.attached():
        breakpoint()

    # --- 3. One price line per work item (plus the fixed site set-up line) -------------------------
    lines: list[CostLine] = []
    s = cat["setup"]
    lines.append(_line(s["label"], 1, "job", s["hours_min"], s["hours_max"],
                       s["material_min"], s["material_max"], lab, factor))
    item_lines: dict[str, CostLine] = {}
    for key in items:
        it = cat["items"][key]
        item_lines[key] = _guide_line(it, float(base[it["base"]]), lab["vat"], factor, economy)
        lines.append(item_lines[key])

    # --- 4. Surcharges: extra effort when people live there / the building is old ------------------
    sub_min, sub_max = sum(l.min_total for l in lines), sum(l.max_total for l in lines)
    for flag, key in ((room.occupancy.startswith("People"), "occupied"),
                      (room.building_age.startswith("Old"), "old_building")):
        if flag:
            sc = cat["surcharges"][key]
            lines.append(CostLine(item=sc["label"], quantity=1, unit="surcharge",
                                  min_total=round(sub_min * sc["pct_min"], 2), max_total=round(sub_max * sc["pct_max"], 2),
                                  note=f"{int(sc['pct_min'] * 100)}-{int(sc['pct_max'] * 100)}% of work items"))

    # --- 5. Totals: net, then + VAT (a private customer pays 19 %) ---------------------------------
    net_min, net_max = sum(l.min_total for l in lines), sum(l.max_total for l in lines)
    vat = lab["vat"]
    total_min, total_max = net_min * (1 + vat), net_max * (1 + vat)

    # --- 6. Grant (only if the Regulation agent found one and it covers a work item we priced) -----
    grant_min = grant_max = 0.0
    if grant:
        covered = [k for k in grant.applies_to if k in item_lines]
        if covered:
            # Grants are paid on the gross (incl. VAT) eligible costs of the covered items.
            grant_min = round(grant.rate * sum(item_lines[k].min_total for k in covered) * (1 + vat), 2)
            grant_max = round(grant.rate * sum(item_lines[k].max_total for k in covered) * (1 + vat), 2)
        else:
            grant = None

    assumptions += [
        f"Floor {room.floor_area} m2; only the area is known, so the room is assumed 1.25:1 in shape. "
        f"Net wall {round(net_wall, 1)} m2 (ceiling {room.ceiling_height_m} m, {room.windows_count} window(s) and 1 door deducted).",
        cat["_status"],
        cat["_price_rule"],
        f"Price lines are shown net (guide price / {1 + vat:.2f}); {int(vat * 100)}% VAT is added on the total.",
        f"Site set-up: own assumption, hours x billed rate EUR {lab['rate_min']:.0f}-{lab['rate_max']:.0f}/h net + material.",
        f"Regional factor {factor}. {cat['region_note']}",
    ]
    if economy:
        assumptions.append(f"Economy option: {cat['economy']['note']}")
    return CostEstimate(lines=lines, net_min=round(net_min, 2), net_max=round(net_max, 2), vat_rate=vat,
                        total_min=round(total_min, 2), total_max=round(total_max, 2),
                        tier="economy" if economy else "standard",
                        grant=grant, grant_min=grant_min, grant_max=grant_max,
                        region_factor=factor, assumptions=assumptions)
