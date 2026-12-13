"""COST PACKAGES: Basic / Standard / Premium estimates for the requested work. NO LLM inside, on purpose.

Every number comes from data/cost_packages.json (published commercial cost guides, with URL and date) or from
data/cost_catalog.json (quantities, labour hours). Nothing is invented: a package that has no published price
row is priced from the market band only, and this is flagged.

Per activity and package, up to three independent estimates of the unit price (EUR incl. VAT) are made:
  1. band           equal split of the published market range (lowest to highest price) into three thirds
  2. published_row  a guide's own price for a named quality (e.g. 'Holzfenster 750-1,200')  = benchmark
  3. bottom_up      published material price + labour (published labour price, or our hours x trade rate)
They are combined by a weighted mean (weight = method weight x source reliability, both in the JSON).
An estimate that is more than 'deviation_flag' away from the band is flagged as unusually high or low.
Then: quantity x unit price / 1.19 = net line; + site set-up and contingency (assumptions); + 19 % VAT.

Expected price and uncertainty: PERT three-point estimate (US Navy, 1958), per activity
  O = lowest weighted price, P = highest weighted price, M = most likely = weighted middle of the evidence
  (published prices for this quality and bottom-up; the band only if there is no other evidence)
  E = (O + 4M + P) / 6        sigma = (P - O) / 6
For the package: expected = sum of E, sigma = root-sum-square sqrt(sum sigma^2) of the activities (standard PERT
rule for independent activities). Likely range = expected +/- 1 sigma (about 68 %). The full possible range
(every activity at its cheapest / most expensive at once) is kept as well."""
import json
import math

from pipeline import cost_agent
from pipeline.config import COST_PACKAGES
from pipeline.schemas import (CostPackage, PackageExtra, PackageLine, PackageSet, PriceEstimate, PriceSource,
                              RoomRequest)

PACKAGES = [("basic", "Basic", "Economical materials, standard workmanship"),
            ("standard", "Standard", "Standard-quality materials, professional finishing"),
            ("premium", "Premium", "Higher-quality materials, superior finishing")]


def _data() -> dict:
    """Read on every call so that editing the JSON takes effect immediately."""
    return json.loads(COST_PACKAGES.read_text(encoding="utf-8"))


def _year(src: dict) -> int:
    return int(str(src["published"])[:4])


def band(market_min: float, market_max: float, index: int) -> tuple[float, float]:
    """Equal split: third number `index` (0 = Basic, 1 = Standard, 2 = Premium) of the market range."""
    width = (market_max - market_min) / 3
    return market_min + index * width, market_min + (index + 1) * width


def weighted(estimates: list[PriceEstimate]) -> tuple[float, float]:
    """Weighted mean of the lower and of the upper prices."""
    total = sum(e.weight for e in estimates)
    lo = sum(e.min * e.weight for e in estimates) / total
    hi = sum(e.max * e.weight for e in estimates) / total
    return min(lo, hi), max(lo, hi)


def pert(estimates: list[PriceEstimate], low: float, high: float) -> tuple[float, float, float]:
    """PERT on one unit price: returns (M most likely, E expected, sigma). O = low, P = high.
    M = weighted middle of the evidence (published rows + bottom-up), the band only if nothing else exists."""
    evidence = [e for e in estimates if e.method != "band"] or estimates
    total = sum(e.weight for e in evidence)
    likely = sum((e.min + e.max) / 2 * e.weight for e in evidence) / total
    likely = min(max(likely, low), high)
    return likely, (low + 4 * likely + high) / 6, (high - low) / 6


def _line(key: str, item: dict, cat_item: dict, pkg_name: str, index: int, qty: float, data: dict,
          vat: float, factor: float) -> PackageLine:
    srcs, w, pkg = data["sources"], data["weights"], item["packages"][pkg_name]
    flags: list[str] = []
    used: list[str] = []

    # --- 1. band: equal split of the published market range ---------------------------------------
    m = item["market"]
    b_min, b_max = band(m["min"], m["max"], index)
    rel = sum(srcs[s]["reliability"] for s in m["sources"]) / len(m["sources"])
    est = [PriceEstimate(method="band", min=round(b_min, 2), max=round(b_max, 2), weight=round(w["band"] * rel, 3),
                         source=", ".join(srcs[s]["name"] for s in m["sources"]),
                         note=f"third {index + 1} of 3 of the market range EUR {m['min']:,}-{m['max']:,} ({m['basis']})")]
    used += m["sources"]

    # --- 2. published rows for this quality = benchmarks ------------------------------------------
    for row in pkg.get("rows", []):
        s = srcs[row["source"]]
        est.append(PriceEstimate(method="published_row", min=row["min"], max=row["max"],
                                 weight=round(w["published_row"] * s["reliability"], 3), source=s["name"], note=row["label"]))
        used.append(row["source"])

    # --- 3. bottom-up: material + labour per unit -------------------------------------------------
    labour_unit, labour_basis, labour_is_assumption = None, "", False
    if "labour" in pkg:
        lab = pkg["labour"]
        labour_unit = (lab["min"], lab["max"])
        labour_basis = f"published labour price {lab['min']:,}-{lab['max']:,} EUR/{cat_item['unit']} ({lab['label']}; {srcs[lab['source']]['name']})"
        used.append(lab["source"])
    elif item.get("trade"):
        rate = data["trade_rates"][item["trade"]]
        labour_unit = (cat_item["hours_min"] * rate["min"], cat_item["hours_max"] * rate["max"])
        labour_basis = (f"our hours {cat_item['hours_min']}-{cat_item['hours_max']} h/{cat_item['unit']} (assumption) x published "
                        f"{item['trade']} rate {rate['min']}-{rate['max']} EUR/h ({srcs[rate['source']]['name']})")
        labour_is_assumption = True
    if "material" in pkg and labour_unit:
        mat = pkg["material"]
        s = srcs[mat["source"]]
        bu_w = w["bottom_up"] * s["reliability"]
        est.append(PriceEstimate(method="bottom_up", min=round(mat["min"] + labour_unit[0], 2),
                                 max=round(mat["max"] + labour_unit[1], 2), weight=round(bu_w, 3), source=s["name"],
                                 note=f"material {mat['min']:,}-{mat['max']:,} ({mat['label']}) + labour "
                                      f"{labour_unit[0]:,.0f}-{labour_unit[1]:,.0f}"))
        used.append(mat["source"])

    # --- 4. benchmark check: is any estimate unusually high or low against the band? ---------------
    b_mid = (b_min + b_max) / 2
    for e in est[1:]:
        dev = ((e.min + e.max) / 2 - b_mid) / b_mid
        if abs(dev) > data["deviation_flag"]:
            flags.append(f"{e.method.replace('_', ' ')} '{e.note[:60]}' is {abs(dev):.0%} "
                         f"{'above' if dev > 0 else 'below'} the equal-split band")
    if len(est) == 1:
        flags.append("No published price for this quality: priced from the market band only")

    # --- 5. weighted aggregation -> unit price, then quantity, net, labour / material split ---------
    u_min, u_max = weighted(est)
    to_net = qty * factor / (1 + vat)
    sub_min, sub_max = u_min * to_net, u_max * to_net
    likely, expected, sigma = pert(est, u_min, u_max)
    if labour_unit:
        # Labour share = mid labour price / mid unit price. Applying one share to min and max keeps
        # labour + material == subtotal (subtracting min from min and max from max can cross over).
        share = ((labour_unit[0] + labour_unit[1]) / 2) / ((u_min + u_max) / 2)
        if share > 0.9:
            flags.append(f"Labour estimate is {share:.0%} of the price: the labour / material split is unreliable")
        share = min(share, 1.0)
        lab_min, lab_max = sub_min * share, sub_max * share
        mat_min, mat_max = sub_min - lab_min, sub_max - lab_max
        labour_basis = f"labour share {share:.0%} of the price, from " + labour_basis
        material_basis = f"remainder ({1 - share:.0%} of the price)"
        if "material" in pkg:
            material_basis += f"; published material alone: {pkg['material']['min']:,}-{pkg['material']['max']:,} EUR/{cat_item['unit']}"
    else:
        lab_min = lab_max = mat_min = mat_max = 0.0
        labour_basis = "not published for this job"
        material_basis = "not published for this job (only the all-in price is known)"
        flags.append("Labour / material split not published: only the all-in price is shown")

    # --- 6. confidence -----------------------------------------------------------------------------
    distinct = {s for s in used if _year(srcs[s]) > data["old_source_year"]}
    if item.get("derived") or not distinct:
        confidence = "low"
    elif len(distinct) >= 2 and not flags and not labour_is_assumption:
        confidence = "high"
    else:
        confidence = "medium"
    if item.get("derived"):
        flags.append("Derived: our own bundle priced with published unit prices")
    for s in dict.fromkeys(used):
        if _year(srcs[s]) <= data["old_source_year"]:
            flags.append(f"Older source ({srcs[s]['published']}): {srcs[s]['name']}")

    return PackageLine(
        key=key, activity=cat_item["label"], spec=pkg["spec"], quantity=round(qty, 2), unit=cat_item["unit"],
        unit_price_min=round(u_min, 2), unit_price_max=round(u_max, 2),
        labour_min=round(lab_min, 2), labour_max=round(lab_max, 2), labour_basis=labour_basis,
        material_min=round(mat_min, 2), material_max=round(mat_max, 2), material_basis=material_basis,
        subtotal_min=round(sub_min, 2), subtotal_max=round(sub_max, 2),
        unit_price_likely=round(likely, 2), unit_price_expected=round(expected, 2),
        expected_net=round(expected * to_net, 2), sigma_net=round(sigma * to_net, 2), estimates=est,
        sources=[PriceSource(name=srcs[s]["name"], url=srcs[s]["url"], published=str(srcs[s]["published"]),
                             official=srcs[s].get("official", False)) for s in dict.fromkeys(used)],
        confidence=confidence, flags=flags)


def build(room: RoomRequest, items: list[str] | None = None) -> PackageSet:
    """Three comparable packages for the requested work. Same quantities, different quality."""
    data, cat = _data(), cost_agent._catalog()
    vat, factor = cat["labour"]["vat"], data["region"]["factor"]
    items = [i for i in items if i in data["items"]] if items is not None else \
        [i for i in cost_agent.detect_items(room.query, cat) if i in data["items"]]
    base = cost_agent.quantities(room)
    rank = {"low": 0, "medium": 1, "high": 2}

    packages: list[CostPackage] = []
    for index, (name, title, desc) in enumerate(PACKAGES):
        lines = [_line(k, data["items"][k], cat["items"][k], name, index, float(base[cat["items"][k]["base"]]),
                       data, vat, factor) for k in items]
        sub_min, sub_max = sum(l.subtotal_min for l in lines), sum(l.subtotal_max for l in lines)

        extras: list[PackageExtra] = []
        exp_sub = sum(l.expected_net for l in lines)
        exp_extras = 0.0
        if lines:
            s = cat["setup"]
            setup = cost_agent._line(s["label"], 1, "job", s["hours_min"], s["hours_max"], s["material_min"],
                                     s["material_max"], cat["labour"], factor)
            extras.append(PackageExtra(label=s["label"], min=setup.min_total, max=setup.max_total,
                                       basis="assumption: hours x billed rate + material, no published source"))
            exp_extras += (setup.min_total + setup.max_total) / 2
            for flag, key in ((room.occupancy.startswith("People"), "occupied"),
                              (room.building_age.startswith("Old"), "old_building")):
                if flag:
                    sc = cat["surcharges"][key]
                    extras.append(PackageExtra(label=sc["label"], min=round(sub_min * sc["pct_min"], 2),
                                               max=round(sub_max * sc["pct_max"], 2),
                                               basis=f"contingency {sc['pct_min']:.0%}-{sc['pct_max']:.0%} of the work items "
                                                     f"(assumption, no published source)"))
                    exp_extras += exp_sub * (sc["pct_min"] + sc["pct_max"]) / 2
        net_min = sub_min + sum(e.min for e in extras)
        net_max = sub_max + sum(e.max for e in extras)
        expected = (exp_sub + exp_extras) * (1 + vat)
        sigma = math.sqrt(sum(l.sigma_net ** 2 for l in lines)) * (1 + vat)
        flags = [f"{l.activity}: {f}" for l in lines for f in l.flags]
        confidence = min((l.confidence for l in lines), key=rank.get, default="low")
        packages.append(CostPackage(
            name=name, title=f"{title}: {desc}", lines=lines, extras=extras,
            net_min=round(net_min, 2), net_max=round(net_max, 2), vat_rate=vat,
            vat_min=round(net_min * vat, 2), vat_max=round(net_max * vat, 2),
            total_min=round(net_min * (1 + vat), 2), total_max=round(net_max * (1 + vat), 2),
            expected_total=round(expected, 2), sigma_total=round(sigma, 2),
            likely_min=round(expected - sigma, 2), likely_max=round(expected + sigma, 2),
            confidence=confidence, flags=flags))

    unverified = [f"Region {data['region']['name']}: {data['region']['note']}",
                  "Likely range = PERT expected value +/- 1 sigma; it assumes the activities' price errors are "
                  "independent. The full possible range is shown as well.",
                  "Method weights and source reliability are our assumption: no historical accuracy data exists yet.",
                  "Site set-up and contingency percentages are assumptions.",
                  *[f"Source not reachable on {data['accessed']}: {u}" for u in data["unreachable"]],
                  *[f"{cat['items'][k]['label']} / {n}: no published price for this quality"
                    for k in items for n, _, _ in PACKAGES if not data["items"][k]["packages"][n].get("rows")]]
    if not items:
        unverified.insert(0, "None of the requested work is in the package price list, so nothing was priced.")
    return PackageSet(packages=packages, method=list(data["method"].values()), unverified=unverified)
