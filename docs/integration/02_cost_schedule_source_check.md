# Cost and schedule data: check against published cost guides

Checked: 12.12.2026 · Files: `ai_backend/data/cost_catalog.json`, `ai_backend/data/schedule_rules.json`

## What kind of source this is

The prices in our catalogue are **estimates**. The only **official** figure is the painters' minimum wage
(€16.13/h from 1 July 2026, collective agreement, gesetze-im-internet.de), which anchors the labour rate.
All other figures are compared with **published commercial cost guides** (craftsman platforms, invoicing-software
and renovation portals). These are publicly available but run by companies, they contradict each other in places,
and they are not official statistics. A contractor's quote is the only real price.

## Method

- Our catalogue stores hours per unit and material per unit, so the all-in price per unit was calculated as
  `hours × €58–66/h + material` (net) and `× 1.19` (incl. 19 % VAT).
- Most guides do not say clearly whether prices include VAT; they are consumer guides, so they were compared with
  our **gross** value.
- The guide figures were read from search-result extracts of the pages below, not from a full reading of every page.
  Ranges marked "sum" were added up from separate guide items (removal + levelling + laying + material).

## Results: cost catalogue

| Job (unit) | Ours, gross | Published guide range | Verdict |
|---|---|---|---|
| Labour rate (net €/h) | 58–66 | Painters 50–65 or 55–75; electricians 55–95; plumbing/heating 60–100 | ✅ painters · 🟡 low for electrical and plumbing work |
| Painting walls (m² wall) | 12.5–17.8 | 8–15, extremes 7–20 | ✅ within (includes filling and priming) |
| Ceiling (m² ceiling) | 13.0–19.9 | 10–18 | ✅ within, upper end slightly above |
| Flooring: remove, level, lay (m² floor) | 71–130 | sum: remove 5–25 + level 10–40 + lay 20–35 (laminate) + material | ✅ within |
| Interior wall insulation (m² wall) | 71–110 | 40–180; 70–140 (vapour-tight) | ✅ within |
| Bathroom refurbishment (m² floor) | 1,404–2,170 | 1,000–2,500 rule of thumb; 1,200–3,500; mid-range 2,500–3,500 | ✅ within, lower-middle |
| Kitchen (room) | 6,140–11,876 | 5,000–10,000 standard; 7,000–15,000 mid-range incl. appliances and fitting | ✅ within |
| Built-in wardrobe (room) | 1,504–3,242 | from ~800; 600–1,500 per running metre; 1,600–5,000 for 2 m | ✅ within |
| Lighting and electrical points (room) | 455–828 | sockets 25–45 or 80–150 each; spots 80–150 each; full rewiring 80–150 per m² | 🟡 plausible for 3–6 points; the unit "room" is not defined |
| **Windows, triple glazed (piece)** | **930–1,285** | PVC 500–850; wood 560–1,070; aluminium 1,000–1,400 | 🔴 **above** the standard PVC range |
| **Interior door incl. frame (piece)** | **470–810** | standard 250–450; veneered 400–700 | 🔴 **above** the standard range |
| **Plastering / skim coat (m² wall)** | **28.9–47.6** | about 15–25 (single coat incl. material); forum extremes 15–45 | 🔴 **above** the typical range |
| **Heating: radiator / thermostat (room)** | **574–1,007** | thermostat only 100–250; new radiator incl. fitting 300–600 | 🔴 **above**, even for a full radiator replacement |

## Results: schedule rules

| Rule | Ours | Published | Verdict |
|---|---|---|---|
| Window delivery time | 28 days | 4–8 weeks from order to delivery | 🟡 at the lower bound |
| Drying times (plaster 5 d, paint 1 d, insulation 2 d, bathroom 3 d, floor 1 d) | — | not found in these searches; manufacturer data sheets are the right source | ⚪ not verified |
| Other delivery times (heating 14 d, kitchen 28 d, doors 14 d, wardrobe 21 d) | — | not found | ⚪ not verified |
| Crew size 1, 8 h/day, 14 preparation days | — | not a published figure | ⚪ assumption |

## Update 12.12.2026: prices now come from the published ranges (approved by the product manager)

- The guide pages were then **opened and read in full** (not only search extracts). 4 pages could not be read:
  my-hammer.de (2 pages, HTTP 403), co2online.de (HTTP 503 twice). Insulation now uses 42watt.de (Aug 2026) instead.
- `cost_catalog.json`: every job has `price_min` / `price_max` (EUR per unit **incl. VAT**), `price_basis`, `source`,
  `url`, `accessed`, `status` (guide / guide (sum) / derived from guide), `cross_check` and `premium_note`.
- Rule: the range for a **standard** specification (budget to mid-range). Premium options are excluded and kept in
  `premium_note` for a later Premium package.
- `cost_agent.py`: line = quantity × published price ÷ 1.19 (net), then surcharges and VAT as before.
  Hours per unit are kept as **our assumption**, used only by the Schedule agent. The websites are not read at run time.
- Still assumptions: site set-up line, surcharges (occupied 5–7 %, old building 5–8 %), schedule rules, region factor 1.0.
- Economy option (budget loop): upper price = geometric middle √(min × max) of the range (before: material × 0.75).
- Lighting is **derived**: our package of 3 new sockets + 1 ceiling light, priced with clean-invoice.com unit prices.
- Wardrobe: trustlocal.de does not say whether its table is incl. VAT.
- Tests: `tests/test_cost_agent.py` (6 offline tests). Full suite: 50 tests OK.

| Job | Published range used (incl. VAT) | Source |
|---|---|---|
| Painting walls | 8–15 €/m² | clean-invoice.com (Mar 2026) |
| Ceiling | 10–18 €/m² | clean-invoice.com (Mar 2026) |
| Flooring (remove + level + new) | 45–190 €/m² (sum) | aroundhome.de (29.09.2026) |
| Window, PVC, triple glazed | 600–1,000 €/piece | clean-invoice.com (Aug 2026) |
| Radiator incl. fitting | 300–600 €/room | toom.de (2026) |
| Interior insulation | 55–130 €/m² | 42watt.de (05.08.2026) |
| Lighting (3 sockets + 1 light) | 290–640 €/room (derived) | clean-invoice.com (Mar 2026) |
| Plaster (gypsum) | 15–36 €/m² | clean-invoice.com (Mar 2026) |
| Interior door (standard) | 250–450 €/piece | clean-invoice.com (Aug 2026) |
| Built-in wardrobe (simple) | 800–1,500 €/room | trustlocal.de (11.12.2026) |
| Bathroom (budget to mid-range) | 900–2,200 €/m² | clean-invoice.com (Mar 2026) |
| Kitchen (budget to mid-range) | 3,000–15,000 €/room | clean-invoice.com (Mar 2026) |

Earlier version of the catalogue: kept as a copy outside the repository (scratchpad), recoverable from this report.

## Update 12.12.2026: Basic / Standard / Premium packages

- Data: `ai_backend/data/cost_packages.json` (sources with URL, date, VAT statement and reliability; trade hourly
  rates; market range, specification, published quality rows, published material / labour prices per job and package).
- Code: `ai_backend/pipeline/cost_packages.py` (deterministic, no LLM), called by the Cost step of the orchestrator;
  shown under "Cost estimate" on the AI agents page.
- Per activity and package, up to three estimates of the unit price:
  1. **band**: equal split of the published market range into thirds;
  2. **published row**: a guide's own price for that quality (benchmark);
  3. **bottom-up**: published material price + labour (published labour price, or our hours × published trade rate).
  They are combined by a **weighted mean** (method weight × source reliability). The weights are **our assumption**:
  there is no historical accuracy data yet.
- An estimate more than 25 % away from the band is flagged as unusually high or low. A package without any published
  price for its quality is flagged and listed as unverified.
- Labour / material split: labour share from the published labour price or hours × rate, material = the rest.
- Additional costs: site set-up and contingency (occupied 5–7 %, old building 5–8 %) are assumptions. VAT 19 %.
- Confidence: high = two or more recent sources, no flag, no assumed labour; low = derived bundle or only old
  sources; medium = otherwise.
- Region Hessen: factor 1.0, no regional source (unverified).
- Known effect of the equal split: where the premium end of the market is long (painting, kitchen), the Standard band
  is higher than the guides' "standard" price. This is shown by the benchmark flags, not hidden.
- Tests: `tests/test_cost_packages.py` (13 offline tests). Full suite: 63 tests OK.

## Update 12.12.2026: "Standard" name, PERT ranges, PydanticAI cost advisor

- "Moderate" is renamed **Standard** everywhere.
- **PERT** per activity: O = lowest weighted price, P = highest, M = weighted middle of the published evidence
  (band only if nothing else); E = (O + 4M + P) / 6, σ = (P − O) / 6. Package: expected = ΣE (+ set-up and
  contingency at their middle values), σ = √(Σσ²) (root-sum-square, assumes independent activities).
  Shown: **expected ± σ** (likely range, about 68 %) and, smaller, the full possible range.
  Sample bedroom (painting, flooring, 1 window, lighting; old, occupied): Basic €3,392 ± 240, Standard €4,318 ± 219,
  Premium €6,125 ± 266. Before: possible ranges about €2,700 wide and overlapping.
- **Cost advisor** `ai_backend/pipeline/cost_advisor.py`: a PydanticAI agent with three tools (`get_packages`,
  `get_package_detail`, `check_budget`) over the calculated packages, structured output `CostAdvice`, and an output
  validator (tool must be called, one note per package, only numbers returned by a tool, no over-budget pick when a
  package fits). It recommends a package; it never calculates prices. Model unreachable or invalid → code rule
  (best package within budget, else Basic; no budget → Standard), labelled "code (fallback)".
- Tested only with a scripted model (FunctionModel) that calls the real tools: `tests/test_cost_advisor.py`
  (8 tests). **Not yet run against mistral on Ollama** (server unreachable 12.12.2026). Full suite: 74 tests OK.

## Sources (published commercial cost guides)

- clean-invoice.com: [hourly rates 2026](https://www.clean-invoice.com/de/wissen/allgemein/handwerker-stundenlohn-kosten-2026) · [painter per m²](https://www.clean-invoice.com/wissen/allgemein/maler-kosten-pro-qm) · [windows](https://www.clean-invoice.com/wissen/allgemein/fenster-austauschen-kosten) · [interior plaster 2026](https://www.clean-invoice.com/de/wissen/allgemein/innenputz-kosten-pro-qm) · [door installation](https://www.clean-invoice.com/wissen/allgemein/tuer-einbauen-kosten) · [bathroom](https://www.clean-invoice.com/wissen/allgemein/badezimmer-sanieren-kosten) · [electrical](https://www.clean-invoice.com/wissen/allgemein/elektroinstallation-kosten) · [kitchen fitting](https://www.clean-invoice.com/wissen/allgemein/kueche-montieren-kosten)
- aroundhome.de: [painter](https://www.aroundhome.de/maler/preise-kosten/) · [windows](https://www.aroundhome.de/fenster/kosten/) · [flooring](https://www.aroundhome.de/bodenverlegung/preise-kosten/) · [bathroom](https://aroundhome.de/badezimmer/preise-kosten/)
- my-hammer.de: [electrical](https://www.my-hammer.de/elektrik/preisradar/was-kostet-elektroinstallation) · [kitchen](https://www.my-hammer.de/kueche/preisradar/kosten-kueche)
- sanier.de: [windows](https://www.sanier.de/fenster/was-kostet-ein-fenstereinbau) · [doors](https://www.sanier.de/innentueren/neue-zimmertueren-einbauen-lassen-wie-viel-kostet-das)
- co2online.de: [interior insulation](https://www.co2online.de/modernisieren-und-bauen/daemmung/innendaemmung/)
- hausjournal.net: [flooring](https://www.hausjournal.net/fussboden-erneuern-kosten) · [radiators](https://www.hausjournal.net/heizkoerper-austauschen-kosten)
- toom.de: [radiator replacement](https://toom.de/selbermachen/wohnen-haushalt/waerme-energie/heizen/heizkoerper-austauschen/)
- trustlocal.de: [wall painting](https://trustlocal.de/kosten/maler-kosten/waende-streichen-kosten/) · [carpenter](https://trustlocal.de/kosten/schreiner-kosten/) (contains an obviously wrong total on one page, used with care)
- 42watt.de: [interior insulation 2026](https://42watt.de/magazin/innendaemmung) · hausjournal.net: [interior insulation](https://www.hausjournal.net/innendaemmung-kosten)
- bau.net: [window replacement timing](https://bau.net/text/241020-fenster-austauschen-zeitpunkt-ratgeber-planung)
