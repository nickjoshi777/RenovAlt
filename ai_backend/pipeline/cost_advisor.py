"""COST ADVISOR (PydanticAI agent with tools): recommends Basic, Standard or Premium and explains why.

Division of work, on purpose:
  * CODE calculates every price (cost_packages.py: equal split, published benchmarks, bottom-up, weighted mean, PERT).
  * The LLM never calculates. It CALLS TOOLS to read the calculated packages and the budget check, then chooses
    a package for this user's request and explains it in plain words.

PydanticAI features used:
  * Agent with deps_type (CostDeps: the room and the calculated packages, shared with the tools)
  * @agent.tool  get_packages / get_package_detail / check_budget  (deterministic functions the model may call)
  * output_type=NativeOutput(CostAdvice)  (structured, validated answer)
  * @agent.output_validator + ModelRetry: the model must have called get_packages, write one note per package,
    use only numbers that a tool returned, and not recommend a package over budget when a cheaper one fits.
  * agent.override(model=FunctionModel(...)) in the tests (no Ollama needed)
If the model is unreachable or fails validation after retries, a code rule chooses the package (labelled as such)."""
import re
from dataclasses import dataclass, field
from typing import Literal

from pydantic_ai import Agent, ModelRetry, NativeOutput, RunContext
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.ollama import OllamaProvider

from pipeline.config import LLM_MODEL, OLLAMA_URL
from pipeline.schemas import CostAdvice, CostPackage, PackageNote, PackageSet, RoomRequest

PackageName = Literal["basic", "standard", "premium"]

INSTRUCTIONS = """You are the cost advisor of a German home-renovation assistant.
The prices are already calculated by code from published cost guides. You never calculate prices yourself.
1. Call get_packages first. Call get_package_detail or check_budget when you need more.
2. Recommend exactly one package (basic, standard or premium) for this user. Consider the user's own words
   (e.g. cheap, durable, high-end) and the budget. Never recommend a package whose likely maximum is over the
   budget if another package fits the budget.
3. Write one short note per package (basic, standard, premium): what it gives and what it costs.
Use only numbers that a tool returned, in euros, rounded as the tool gave them. No other numbers.
Plain, friendly English. Prices are estimates, not quotes."""


@dataclass
class CostDeps:
    room: RoomRequest
    packages: PackageSet
    called: set[str] = field(default_factory=set)        # which tools the model used (checked by the validator)
    seen: set[int] = field(default_factory=set)          # every number a tool returned (checked by the validator)


def _pkg(deps: CostDeps, name: str) -> CostPackage:
    return next(p for p in deps.packages.packages if p.name == name)


def _remember(deps: CostDeps, value: float) -> int:
    n = round(value)
    deps.seen.add(n)
    return n


# --- the tools: plain deterministic functions; they return code results, never LLM guesses -----------------
def get_packages(ctx: RunContext[CostDeps]) -> list[dict]:
    """Summary of the three calculated packages: expected total and likely range in EUR incl. VAT,
    confidence and number of warnings."""
    d = ctx.deps
    d.called.add("get_packages")
    return [{"package": p.name, "description": p.title.split(": ", 1)[-1],
             "expected_total_eur": _remember(d, p.expected_total),
             "likely_min_eur": _remember(d, p.likely_min), "likely_max_eur": _remember(d, p.likely_max),
             "confidence": p.confidence, "warnings": len(p.flags),
             "activities": [l.activity for l in p.lines]} for p in d.packages.packages]


def get_package_detail(ctx: RunContext[CostDeps], package: PackageName) -> dict:
    """Activities of one package: specification, quantity and expected price in EUR incl. VAT."""
    d = ctx.deps
    d.called.add("get_package_detail")
    p, vat = _pkg(d, package), 1 + _pkg(d, package).vat_rate
    return {"package": p.name,
            "activities": [{"activity": l.activity, "specification": l.spec, "quantity": l.quantity, "unit": l.unit,
                            "expected_eur": _remember(d, l.expected_net * vat), "confidence": l.confidence}
                           for l in p.lines],
            "warnings": p.flags[:6]}


def check_budget(ctx: RunContext[CostDeps], package: PackageName) -> dict:
    """Compare one package with the user's budget (EUR incl. VAT)."""
    d = ctx.deps
    d.called.add("check_budget")
    p, budget = _pkg(d, package), d.room.budget_eur
    if not budget:
        return {"package": package, "budget_eur": None, "note": "The user gave no budget."}
    return {"package": package, "budget_eur": _remember(d, budget),
            "likely_max_eur": _remember(d, p.likely_max),
            "within_budget": p.likely_max <= budget,
            "difference_eur": _remember(d, abs(budget - p.likely_max))}


_NUMBER = re.compile(r"\d{1,3}(?:[.,]\d{3})+|\d+")


def numbers_in(text: str) -> set[int]:
    """'4,318' / '4.318' / '4318' -> 4318. Single digits are allowed (e.g. '3 packages')."""
    return {int(re.sub(r"[.,]", "", n)) for n in _NUMBER.findall(text)} - set(range(10))


def affordable(packages: PackageSet, budget: float | None) -> list[str]:
    return [p.name for p in packages.packages if budget and p.likely_max <= budget]


def validate_advice(deps: CostDeps, out: CostAdvice) -> CostAdvice:
    if "get_packages" not in deps.called:
        raise ModelRetry("Call the get_packages tool first; do not answer without the calculated prices.")
    names = [n.package for n in out.notes]
    if sorted(names) != ["basic", "premium", "standard"]:
        raise ModelRetry(f"Write exactly one note for each package basic, standard, premium (got {names}).")
    for text in [out.reason, *(n.text for n in out.notes)]:
        if not 10 <= len(text) <= 400:
            raise ModelRetry("Each text must be 10 to 400 characters.")
        invented = {n for n in numbers_in(text) if not any(abs(n - s) <= 1 for s in deps.seen)}
        if invented:
            raise ModelRetry(f"These numbers were not returned by a tool: {sorted(invented)}. "
                             "Use only the numbers from the tool results.")
    fits = affordable(deps.packages, deps.room.budget_eur)
    if fits and out.recommended not in fits:
        raise ModelRetry(f"'{out.recommended}' is over the budget; packages within budget: {fits}.")
    return out


_agent: Agent | None = None


def _get_agent() -> Agent:
    global _agent
    if _agent is None:
        model = OpenAIChatModel(LLM_MODEL, provider=OllamaProvider(base_url=f"{OLLAMA_URL}/v1"))
        _agent = Agent(model, deps_type=CostDeps, output_type=NativeOutput(CostAdvice), instructions=INSTRUCTIONS,
                       tools=[get_packages, get_package_detail, check_budget], retries=2,
                       model_settings={"temperature": 0, "seed": 7, "max_tokens": 900})

        @_agent.output_validator
        def _validate(ctx: RunContext[CostDeps], out: CostAdvice) -> CostAdvice:
            return validate_advice(ctx.deps, out)
    return _agent


def code_advice(packages: PackageSet, room: RoomRequest) -> CostAdvice:
    """Fallback without the LLM: the best package that fits the budget, otherwise Basic; no budget -> Standard."""
    fits = affordable(packages, room.budget_eur)
    rec = fits[-1] if fits else ("basic" if room.budget_eur else "standard")
    why = (f"Highest-quality package whose likely maximum fits the budget of EUR {room.budget_eur:,.0f}." if fits
           else "No package fits the budget, so the cheapest is shown." if room.budget_eur
           else "No budget given, so the middle package is suggested.")
    notes = [PackageNote(package=p.name, text=f"{p.title.split(': ', 1)[-1]}: expected EUR {p.expected_total:,.0f} "
                                              f"(likely {p.likely_min:,.0f}-{p.likely_max:,.0f}).")
             for p in packages.packages]
    return CostAdvice(recommended=rec, reason=why, notes=notes)


async def advise(packages: PackageSet, room: RoomRequest, emit=None) -> PackageSet:
    """Ask the PydanticAI agent for a recommendation. On any failure a code rule decides (labelled)."""
    emit = emit or (lambda who, title, detail="": None)
    if not packages.packages or not packages.packages[0].lines:
        return packages
    deps = CostDeps(room=room, packages=packages)
    prompt = (f"Room: {room.room_name}. User request: {room.query}\n"
              f"Budget: {'EUR ' + format(room.budget_eur, ',.0f') if room.budget_eur else 'not given'}")
    emit("Cost advisor", f"Asking the LLM ({LLM_MODEL}) to choose a package using 3 tools",
         "Tools: get_packages, get_package_detail, check_budget. The validator rejects invented numbers "
         "and over-budget picks.")
    try:
        result = await _get_agent().run(prompt, deps=deps)
    except Exception as exc:
        emit("Code (not the LLM)", f"Cost advisor failed ({type(exc).__name__}); a code rule chose the package",
             str(exc)[:200])
        return packages.model_copy(update={"advice": code_advice(packages, room), "advised_by": "code (fallback)"})
    emit(f"Cost advisor LLM ({LLM_MODEL})", f"Recommended: {result.output.recommended}",
         f"Tools called: {sorted(deps.called)}. {result.output.reason}")
    return packages.model_copy(update={"advice": result.output, "advised_by": f"LLM {LLM_MODEL} (tools: "
                                                                              f"{', '.join(sorted(deps.called))})"})
