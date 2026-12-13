"""RISK AGENT ("Before you start"): what can go wrong in THIS room that the user cannot see.

The digital twin already knows the room today: year built, floor covering, defects, and the jobs the user wants.
This agent turns that into a short list of things to check BEFORE work starts: asbestos in old materials,
damp and mould, and the legal duty to tell the contractor the building year.

How it is built (same idea as the rest of the pipeline: code where it must be reliable, LLM for wording):
  1. RULES (code, check())   Each rule fires from twin data and carries a citation (document, section, PDF page)
                             that was checked by hand against the files in ai_backend/knowledge/.
                             No LLM involved, so this part also works when the model server is offline.
  2. WORDING (PydanticAI, explain())
                             An agent rewrites each warning in plain words for this room. An OUTPUT VALIDATOR
                             rejects the answer and makes the model try again (ModelRetry) if it drops a warning,
                             invents one, or writes a number that is not in the warning. If the LLM still fails,
                             the code's own text is shown. The citations never come from the LLM.

Sources (ai_backend/knowledge/):
  GefStoffV  Gefahrstoffverordnung, as amended 19.11.2026     - § 5a: duties of whoever commissions building work
  TRGS 519   Asbest: Abbruch-, Sanierungs- oder Instandhaltungsarbeiten, version 28.2.2025 (BAuA)
  UBA        Leitfaden zur Vorbeugung, Erfassung und Sanierung von Schimmelbefall in Gebäuden, 2024
  TRGS 521   Tätigkeiten mit alter Mineralwolle, version 4.5.2026 (BAuA)
  TrinkwV    Trinkwasserverordnung 2023                     - § 17: lead drinking-water pipes
  HBO        Hessische Bauordnung, ministry reading version as of October 2025 - Anlage zu § 63
  Asbest-Richtlinie  Fassung Januar 1996, as printed in DGUV Information 201-050 (March 2007)

HOW SERIOUS (risk_matrix.py): hazards get a level from the published DGUV Nohl matrix (likelihood x harm);
mould gets the UBA Tabelle 8 category by size. Legal duties and tips are not hazards and are not scored.
The likelihood and harm per rule are OUR judgement; each rule states its reason, and the matrix is the published one.
"""
import re
from dataclasses import dataclass

from pydantic import BaseModel, Field
from pydantic_ai import Agent, ModelRetry, NativeOutput, RunContext
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.ollama import OllamaProvider

from pipeline import cost_agent
from pipeline.risk_matrix import MOULD_LEVEL, MOULD_TEXT, NOHL_SOURCE, nohl
from pipeline.config import LLM_MODEL, OLLAMA_URL
from pipeline.schemas import RiskFlag, RiskReport, RoomRequest, SourceRef

GEFSTOFFV = "GefStoffV Gefahrstoffverordnung 2026-11"
TRGS519 = "TRGS 519 Asbest 2025-02"
UBA = "UBA Schimmelleitfaden 2024"
TRGS521 = "TRGS 521 Alte Mineralwolle 2026-05"
TRINKWV = "TrinkwV Trinkwasserverordnung 2023"
HBO = "hessen HBO Bauordnung 2025-10"
ASBEST_RL = "Asbest-Richtlinie 1996 DGUV 201-050"

# Jobs from the price list that remove, sand or break into old floors, walls or ceilings.
SURFACE_JOBS = ("flooring", "plaster", "painting", "ceiling", "insulation", "bathroom", "kitchen")
DAMP = "damp or mould"
WATER_JOBS = ("bathroom", "kitchen")                # jobs that open up drinking-water pipes
WOOL_JOBS = ("insulation", "ceiling")               # jobs that may remove old insulation
# Words that mean a wall is removed or opened up. No price-list job exists for this, so the user's text is read.
WALL_WORDS = ("remove wall", "remove the wall", "knock down", "knock through", "tear down the wall", "tear down a wall", "take down the wall",
              "wall opening", "open plan", "open-plan", "load-bearing", "load bearing", "break through",
              "wand entfernen", "wand raus", "durchbruch", "tragende wand")


def _scored(likelihood: str, harm: str, reason: str) -> dict:
    """Level from the published Nohl matrix. `reason` explains our choice of likelihood and harm."""
    return dict(severity=nohl(likelihood, harm), method=f"Nohl matrix ({NOHL_SOURCE})",
                likelihood=likelihood, harm=harm, reason=reason)


def _not_scored(level: str, reason: str) -> dict:
    return dict(severity=level, method="not scored (not a hazard)", reason=reason)


def _year_text(year: int | None) -> str:
    return f"built {year}" if year else "year built unknown"


def _asbestos_age(year: int | None) -> str:
    """'before' (< 1993), 'transition' (1993-1996), 'after' (> 1996) or 'unknown'.
    The 1993-1996 band is the one GefStoffV § 5a (2) treats separately."""
    if year is None:
        return "unknown"
    return "before" if year < 1993 else "transition" if year <= 1996 else "after"


# ---------------------------------------------------------------------------------------------------
# 1. RULES (code)
# ---------------------------------------------------------------------------------------------------
def check(room: RoomRequest, items: list[str] | None = None) -> RiskReport:
    """Run the rules on the twin data. `items` = jobs from the Scope agent; if None, keyword matching is used."""
    jobs = list(items) if items is not None else cost_agent.detect_items(room.query, cost_agent._catalog())
    year, age = room.year_built, _asbestos_age(room.year_built)
    defects = [d.lower() for d in room.defects]
    damp = any(DAMP in d for d in defects)
    surface = [j for j in jobs if j in SURFACE_JOBS]
    flags: list[RiskFlag] = []

    # Rule 1: GefStoffV § 5a - tell the contractor the building year (applies to private households too, (4)).
    if jobs:
        if age == "unknown":
            action = ("Find out the year the building was built (for example from the purchase or rental contract, "
                      "the landlord or the building records). Before work starts you must give it to the company "
                      "doing the work, in writing or by email.")
        elif age == "transition":
            action = (f"Before work starts, give the company doing the work the date construction of the building "
                      f"began (not only the year {year}), in writing or by email, so they can judge whether "
                      "asbestos may be present. Also pass on anything you know about harmful materials in the building.")
        else:
            action = (f"Before work starts, give the company doing the work the year the building was built ({year}) "
                      "in writing or by email, plus anything you know about harmful materials in the building.")
        refs = [SourceRef(source=GEFSTOFFV, section="§ 5a (1), (2), (4)", page=9)]
        wool_band = year is not None and 1996 <= year <= 2000 and any(j in WOOL_JOBS for j in jobs)
        if wool_band:                                # TRGS 521 asks the same for old mineral wool, 1996-2000
            action += (" Because insulation or ceiling work is planned, also give the date construction began, "
                       "so the company can judge whether old mineral wool may be present.")
            refs.append(SourceRef(source=TRGS521, section="Nr. 3.1 (6)", page=5))
        flags.append(RiskFlag(
            id="tell_contractor_year", title="Tell the contractor when the building was built",
            category="Legal duty",
            **_not_scored("medium", "A legal duty (GefStoffV § 5a): it must be done before work starts, whatever the risk."),
            why=f"Work is planned ({', '.join(jobs)}); {_year_text(year)}.", action=action, refs=refs))

    # Rule 2: TRGS 519 - old materials may contain asbestos when they are removed, sanded or broken out.
    if surface and age != "after":
        flags.append(RiskFlag(
            id="asbestos_materials", title="Old materials may contain asbestos",
            category="Health",
            **_scored({"before": "medium", "unknown": "low"}.get(age, "very low"), "fatal",
                      {"before": "Likelihood medium: built before 1993, when building products could still contain asbestos.",
                       "unknown": "Likelihood low: the year built is unknown, so asbestos cannot be ruled out."}.get(
                          age, "Likelihood very low: built 1993-1996, the transition years named in GefStoffV § 5a (2).")
                      + " Harm 'possible death': TRGS 519 links asbestos fibres to a cancer risk."),
            why=f"{_year_text(year).capitalize()}; the plan touches old surfaces ({', '.join(surface)}).",
            action=("Old plasters, fillers, tile adhesives, floor coverings, floor adhesives, screeds and paints can "
                    "contain asbestos. Have suspicious materials tested before they are removed, sanded or broken "
                    "out, and let a qualified company do that work. How high the risk really is can only be measured: "
                    "TRGS 519 links fibre levels under 10,000 fibres per m³ to a low cancer risk and over 100,000 to a "
                    "high one. If loosely bound asbestos is found (for example sprayed asbestos or light boards), an "
                    "expert rates how urgent its removal is with the Asbest-Richtlinie form: 80 points or more means "
                    "remove without delay, 70 to 79 check again within 2 years, under 70 within 5 years."),
            refs=[SourceRef(source=TRGS519, section="Nr. 1 (7)", page=6),
                  SourceRef(source=TRGS519, section="Nr. 1 (5)", page=6),
                  SourceRef(source=TRGS519, section="Nr. 2.1 (2)", page=7),
                  SourceRef(source=ASBEST_RL, section="Nr. 3.2 Dringlichkeit einer Sanierung", page=8),
                  SourceRef(source=ASBEST_RL, section="Nr. 3.2 (3)", page=9)]))
        # Rule 2b: TRGS 519 Annex 9 - a new floor laid on top, without working the old layer, avoids the risk.
        if "flooring" in jobs:
            flags.append(RiskFlag(
                id="floor_on_top", title="Consider laying the new floor on top",
                category="Tip", **_not_scored("low", "A tip that can avoid work with asbestos, not a hazard."),
                why=f"New flooring is planned in a building {_year_text(year)}"
                    + (f"; the floor today: {room.floor_covering}." if room.floor_covering else "."),
                action=("If the old floor covering is intact and itself free of asbestos, laying the new floor on top "
                        "of it, without sanding or removing what is underneath, does not count as work with asbestos "
                        "even if the adhesive or filler below contains it."),
                refs=[SourceRef(source=TRGS519, section="Anlage 9", page=79)]))

    # Rule 3: UBA mould guide - fix the cause of damp first; small vs. large mould.
    if damp:
        flags.append(RiskFlag(
            id="damp_first", title="Fix the damp before renovating",
            category="Building damage",
            **(dict(severity=MOULD_LEVEL[room.mould_category], method="UBA Schimmelleitfaden, Tabelle 8",
                    reason=MOULD_TEXT[room.mould_category] + " (sizes are for orientation, UBA).")
               if room.mould_category else
               _not_scored("medium", "The size of the mould is not known, so the UBA category cannot be set. "
                                     "Add it on My building.")),
            why="You reported damp or mould in this room.",
            action=("Find and remove the cause of the damp first, otherwise the mould comes back. Mould smaller than "
                    "0.5 m² with a known cause can often be removed by the residents (not by people with a mould "
                    "allergy or a weak immune system); larger mould, or mould with an unknown cause, needs a "
                    "specialist company."),
            refs=[SourceRef(source=UBA, section="Kap. 1.2.3", page=30),
                  SourceRef(source=UBA, section="Kap. 5, Tabelle 8", page=115),
                  SourceRef(source=UBA, section="Kap. 6.2", page=128)]))

    # Rule 4: UBA mould guide, Infobox 8 - new tight windows change the air exchange.
    if "windows" in jobs:
        flags.append(RiskFlag(
            id="windows_airing", title="Plan the airing after new windows",
            category="Building damage",
            **_scored("medium" if damp else "low", "moderate",
                      ("Likelihood medium: the room already has damp or mould. " if damp else
                       "Likelihood low: no damp reported so far. ")
                      + "Harm 'moderate illness': mould in living rooms can harm health (UBA guide)."),
            why="New windows are planned" + (" and the room already has damp or mould." if damp else "."),
            action=("New, tighter windows change how air is exchanged in the room, so the mould risk has to be "
                    "assessed again. Plan how the room will be aired after the change."),
            refs=[SourceRef(source=UBA, section="Infobox 8", page=68)]))

    # Rule 5: UBA mould guide, Infobox 8 - inside insulation.
    if "insulation" in jobs:
        flags.append(RiskFlag(
            id="inside_insulation", title="Inside insulation: check for mould first",
            category="Building damage",
            **_scored("medium" if damp else "low", "moderate",
                      ("Likelihood medium: the room already has damp or mould. " if damp else
                       "Likelihood low: no damp reported so far. ")
                      + "Harm 'moderate illness': mould in living rooms can harm health (UBA guide)."),
            why="Insulation is planned" + (" and the room already has damp or mould." if damp else "."),
            action=("If the walls are insulated from the inside: check first whether there has been mould where the "
                    "outer wall meets the ceiling, and fix its cause. The insulation boards must be glued to the "
                    "outer wall over their full surface, so that room air cannot get behind them."),
            refs=[SourceRef(source=UBA, section="Infobox 8", page=68)]))

    # Rule 6: TRGS 521 - old mineral wool insulation (installed before 1996; not products from 1.6.2000).
    wool = [j for j in jobs if j in WOOL_JOBS]
    if wool and (year is None or year < 2000):
        flags.append(RiskFlag(
            id="old_mineral_wool", title="Old insulation may be harmful mineral wool",
            category="Health",
            **_scored("medium" if year is not None and year < 1996 else "low", "serious",
                      ("Likelihood medium: built before 1996. " if year is not None and year < 1996 else
                       "Likelihood low: built 1996-2000 or year unknown. ")
                      + "Harm 'serious illness': TRGS 521 treats mineral wool installed before 1996 as possibly "
                        "cancer-causing."),
            why=f"{_year_text(year).capitalize()}; the plan includes {', '.join(wool)}.",
            action=("Mineral wool insulation installed before 1996 has to be treated as possibly cancer-causing; "
                    "products made from 1 June 2000 on are not affected. If old insulation is removed, have it "
                    "identified first and make sure the company follows the protective rules for old mineral wool."),
            refs=[SourceRef(source=TRGS521, section="Nr. 1 (5)", page=3),
                  SourceRef(source=TRGS521, section="Nr. 3.1 (7)", page=5)]))

    # Rule 7: TrinkwV § 17 - lead drinking-water pipes. The year cut-off (before 1990, or unknown) is OUR
    # assumption for "older building": the ordinance itself names no building year.
    water = [j for j in jobs if j in WATER_JOBS]
    if water and (year is None or year < 1990):
        flags.append(RiskFlag(
            id="lead_pipes", title="Check the water pipes for lead",
            category="Health",
            **_scored("low", "serious",
                      "Likelihood low: lead pipes exist only in some older buildings (our cut-off: built before 1990 "
                      "or year unknown). Harm 'serious illness': lead is toxic, which is why the TrinkwV required "
                      "lead pipes to be removed or shut off."),
            why=f"{_year_text(year).capitalize()}; the plan includes {', '.join(water)}, which opens up the pipes.",
            action=("Have a plumber check whether any drinking-water pipes are made of lead. Lead pipes had to be "
                    "removed or shut off by the end of 12 January 2026; this is the duty of whoever operates the "
                    "building's water system, usually the owner or landlord. Tenants should ask the landlord."),
            refs=[SourceRef(source=TRINKWV, section="§ 2 (Gebäudewasserversorgungsanlagen)", page=7),
                  SourceRef(source=TRINKWV, section="§ 17 (1)", page=14)]))

    # Rule 8: HBO (Hessen) - load-bearing walls: no permit, but a structural check BEFORE work starts.
    text = room.query.lower()
    wall_words = [w for w in WALL_WORDS if w in text]
    if wall_words:
        flags.append(RiskFlag(
            id="load_bearing_wall", title="Removing a wall: structural check first",
            category="Legal duty",
            **_scored("low", "fatal",
                      "Likelihood low: we do not know whether this wall is load-bearing. Harm 'possible death': "
                      "removing a load-bearing wall without a structural check can make parts of the building collapse."),
            why=f"Your description mentions changing a wall ('{wall_words[0]}').",
            action=("In Hessen, changing load-bearing or stiffening walls inside an existing building needs no "
                    "building permit, but the work may only start after a qualified person has checked that it is "
                    "structurally safe and certified this to you. Ask a structural engineer before any wall is "
                    "removed or opened up."),
            refs=[SourceRef(source=HBO, section="Anlage zu § 63, I Nr. 2.1", page=96),
                  SourceRef(source=HBO, section="Anlage zu § 63, IV Nr. 3", page=106)]))

    missing = []
    if year is None:
        missing.append("Year built (My building)")
    if damp and not room.mould_category:
        missing.append("How large the mould is (My building)")
    if "flooring" in jobs and not room.floor_covering:
        missing.append("What is on the floor now (My building)")
    order = {"high": 0, "medium": 1, "low": 2}
    flags.sort(key=lambda f: order[f.severity])
    return RiskReport(flags=flags, missing=missing, jobs=jobs)


# ---------------------------------------------------------------------------------------------------
# 2. WORDING (PydanticAI agent with an output validator)
# ---------------------------------------------------------------------------------------------------
class Note(BaseModel):
    id: str = Field(description="The id of the warning, copied exactly")
    text: str = Field(description="The advice in plain, friendly words for this room, at most 2 sentences")


class Wording(BaseModel):
    notes: list[Note] = Field(description="Exactly one note per warning, same ids")


@dataclass
class RiskDeps:
    """Handed to the agent run; the validator reads it to check the answer against the code's warnings."""
    flags: list[RiskFlag]
    room_name: str


_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
_agent: Agent | None = None

INSTRUCTIONS = """You explain renovation warnings to a homeowner in plain, friendly English.
For EACH warning you get, write one note with the same id: at most 2 short sentences that say what to do and why.
Rules:
- Keep the meaning. Do not add new facts, rules, numbers, prices or legal claims.
- Do not drop any warning and do not invent new ones.
- No citations, the app shows them itself."""


def _allowed_numbers(flag: RiskFlag) -> set[str]:
    text = " ".join([flag.title, flag.why, flag.action])
    return {n.replace(",", ".") for n in _NUMBER.findall(text)}


def validate_wording(flags: list[RiskFlag], out: Wording) -> Wording:
    """The checks the output validator runs. Separate function so it can be unit-tested without an LLM."""
    by_id = {f.id: f for f in flags}
    got = [n.id for n in out.notes]
    if sorted(got) != sorted(by_id):
        raise ModelRetry(f"Return exactly one note for each of these ids: {sorted(by_id)}. You returned: {got}.")
    for n in out.notes:
        if not 10 <= len(n.text.strip()) <= 400:
            raise ModelRetry(f"Note '{n.id}' must be 1-2 sentences (10-400 characters).")
        extra = {x.replace(",", ".") for x in _NUMBER.findall(n.text)} - _allowed_numbers(by_id[n.id])
        if extra:
            raise ModelRetry(f"Note '{n.id}' contains numbers that are not in the warning: {sorted(extra)}. "
                             "Use only numbers from the warning, or none.")
    return out


def _get_agent() -> Agent:
    global _agent
    if _agent is None:
        model = OpenAIChatModel(LLM_MODEL, provider=OllamaProvider(base_url=f"{OLLAMA_URL}/v1"))
        _agent = Agent(model, deps_type=RiskDeps, output_type=NativeOutput(Wording), instructions=INSTRUCTIONS,
                       retries=2, model_settings={"temperature": 0, "seed": 7, "max_tokens": 700})

        @_agent.output_validator
        def _validate(ctx: RunContext[RiskDeps], out: Wording) -> Wording:
            return validate_wording(ctx.deps.flags, out)
    return _agent


def _prompt(flags: list[RiskFlag], room_name: str) -> str:
    lines = [f"Room: {room_name}", "Warnings:"]
    for f in flags:
        lines.append(f"- id: {f.id}\n  title: {f.title}\n  why: {f.why}\n  what to do: {f.action}")
    return "\n".join(lines)


async def explain(report: RiskReport, room: RoomRequest, emit=None) -> RiskReport:
    """Add plain-language wording from the LLM. On any failure the report is returned unchanged (code text)."""
    emit = emit or (lambda who, title, detail="": None)
    if not report.flags:
        return report
    deps = RiskDeps(flags=report.flags, room_name=room.room_name)
    emit("Risk agent", f"Asking the LLM ({LLM_MODEL}) to word {len(report.flags)} warnings for this room",
         "The validator rejects missing or invented warnings and new numbers.")
    try:
        out = (await _get_agent().run(_prompt(report.flags, room.room_name), deps=deps)).output
    except Exception as exc:
        emit("Code (not the LLM)", f"Risk wording failed ({type(exc).__name__}); the code's text is shown",
             str(exc)[:200])
        return report
    text = {n.id: n.text.strip() for n in out.notes}
    flags = [f.model_copy(update={"plain": text.get(f.id, "")}) for f in report.flags]
    emit(f"Risk LLM ({LLM_MODEL})", "Warnings worded and validated", "\n".join(f"{k}: {v}" for k, v in text.items()))
    return report.model_copy(update={"flags": flags, "explained_by": f"LLM {LLM_MODEL}"})
