"""ORCHESTRATOR: the 'controller' of the whole demo. One request goes through these steps:

  1. VALIDATE   The form data is a Pydantic object (RoomRequest); bad input never gets this far.
  2. PLAN       A Pydantic AI agent (planner.py, LLM) decides WHICH agents this request needs -> Plan.
  3. GUARDRAILS Code checks the plan: nothing relevant? photo missing for the image? -> explain, don't crash.
  3b. SCOPE     The Scope agent (scope_agent.py, LLM) turns the user's words into a list of JOBS
                (e.g. 'cold room, cracked walls' -> insulation, plaster). It is the bridge: every later agent
                works from this list. It runs automatically whenever an agent that needs jobs will run.
  3b+ RISK      The Risk agent (risk_agent.py) checks the digital twin for hidden risks (asbestos, damp, the
                duty to tell the contractor the building year). Rules in code with cited sources; the LLM only
                rewords the warnings at the end (step 4b), checked by a PydanticAI output validator.
  3c. RULES     Code adds agents that are always needed in a situation (owner -> grant lookup, tenant -> tenancy
                law, schedule -> needs the cost hours).
  4. WORKFLOW   The chosen agents run in a fixed dependency order:
                   Regulation -> Cost (+ budget loop) -> Schedule -> Image
                 * Cost reads the grant the Regulation agent found           (agent -> agent hand-over)
                 * Schedule reads the cost hours and the tenant notice period (agent -> agent hand-over)
                 * If the cost is over the user's budget, Cost runs again with cheaper materials (loop)
  5. ANSWER     A short summary is built from the structured results (no LLM, so no invented numbers).

PARALLEL (config.PARALLEL_STEPS, on by default): the ORDER above never changes. Only three steps that do not
depend on anything else overlap in time:
  * the Gemini image is STARTED right after the guardrails in a background thread and COLLECTED at its usual place;
  * the Regulation agent translates its passages together (asyncio.gather, order kept);
  * the Risk wording (4b) and the Cost advisor (4c) run together (asyncio.gather).
Timings per step are stored in results["timings"] so sequential and parallel runs can be compared.

Why is the order in code and not decided by the LLM?  Because it is a real dependency, not a judgement call.
The LLM is used where it is strong (understanding wording); code is used where it must be reliable.
Every step is written to deps.events: that list is the live timeline shown in the browser."""
import asyncio
import os
import time

os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")   # silence Pydantic AI's start-up banner
from dataclasses import dataclass, field
from typing import Any, Callable

from pipeline import config, cost_advisor, cost_agent, cost_packages, dbg, image_agent, planner, regulation_agent, risk_agent, schedule_agent, scope_agent
from pipeline.schemas import RoomRequest

AGENT_NAME = {"scope": "Scope agent", "risk": "Risk agent", "regulations": "Regulation agent", "cost": "Cost agent",
              "schedule": "Schedule agent", "image": "Image agent"}
ORDER = ["regulations", "cost", "schedule", "image"]   # the dependency order of the planner's agents, see docstring


@dataclass
class Deps:
    """Everything one request needs, passed to every step: the input, the results so far, and the timeline."""
    room: RoomRequest
    photo: bytes | None = None
    photo_mime: str = "image/jpeg"
    results: dict[str, Any] = field(default_factory=dict)      # outputs of the agents (shown in the result tabs)
    events: list[dict] = field(default_factory=list)           # the timeline (shown in the live view + trace tab)
    listener: Callable[[dict], None] | None = None             # called for each new event so the UI can draw it live
    t0: float = field(default_factory=time.perf_counter)

    def emit(self, who: str, title: str, detail: str = "") -> None:
        """Add one line to the timeline: who did what, and when (seconds since the request started)."""
        ev = {"t": round(time.perf_counter() - self.t0, 1), "who": who, "title": title, "detail": detail}
        self.events.append(ev)
        if self.listener:
            self.listener(ev)

    @property
    def items(self) -> list[str] | None:
        """The jobs found by the Scope agent (None if it did not run)."""
        scope = self.results.get("scope")
        return scope.items if scope else None


# ---------------------------------------------------------------------------------------------------
# STEP 4: the agents, each wrapped so the orchestrator can call them the same way
# ---------------------------------------------------------------------------------------------------
async def _run_regulations(deps: Deps) -> None:
    """Regulation agent: search the law documents in Qdrant, translate the passages, and look up two facts
    for the agents after it: the grant (for Cost) and the tenant notice period (for Schedule)."""
    log = lambda title, detail="": deps.emit("Regulation agent", title, detail)
    report, passages = await regulation_agent.check(deps.room, log=log, items=deps.items)
    deps.results["regulations"], deps.results["passages"] = report, passages
    # Both facts are read from the stored documents by code (no LLM) and kept for the agents that run next.
    deps.results["grant"] = regulation_agent.find_grant(deps.room, log=log, items=deps.items)
    deps.results["notice"] = regulation_agent.find_notice(deps.room, deps.items or [], log=log)


def _run_cost(deps: Deps) -> None:
    """Cost agent + BUDGET LOOP. Runs after the Regulation agent so it can use the grant that agent found."""
    room = deps.room
    grant = deps.results.get("grant")          # None if the Regulation agent did not run or found no grant
    deps.emit("Cost agent", "Deterministic maths (no LLM)",
              f"Jobs from the Scope agent: {deps.items}. {room.floor_area} m2, {room.windows_count} window(s), "
              f"{room.occupancy}, {room.building_age}. "
              f"Grant from Regulation agent: {'yes, ' + str(int(grant.rate * 100)) + ' %' if grant else 'none'}")
    est = cost_agent.estimate(room, grant=grant, items=deps.items)
    deps.emit("Cost agent", f"Estimate: EUR {est.total_min:,.0f} to {est.total_max:,.0f} incl. VAT", _lines(est))

    # --- Basic / Standard / Premium packages (same quantities, published price per quality) ----------
    pk = cost_packages.build(room, deps.items)
    deps.results["packages"] = pk
    if pk.packages and pk.packages[0].lines:
        deps.emit("Cost agent", "Packages: " + " | ".join(
            f"{p.name} EUR {p.total_min:,.0f}-{p.total_max:,.0f} ({p.confidence} confidence)" for p in pk.packages),
            "Equal split of the published market range + published quality prices + bottom-up, weighted.")

    # --- the loop: compare with the user's budget, try a cheaper option, check again -------------------
    if room.budget_eur and est.lines:
        budget = room.budget_eur
        if est.total_max <= budget:
            deps.results["budget"] = {"status": "within", "budget": budget,
                                      "note": f"Even the upper estimate (EUR {est.total_max:,.0f}) is within your budget."}
        else:
            deps.emit("Orchestrator", f"Over budget: upper estimate EUR {est.total_max:,.0f} > budget EUR {budget:,.0f}",
                      "Asking the Cost agent again with economy materials.")
            eco = cost_agent.estimate(room, grant=grant, economy=True, items=deps.items)
            deps.emit("Cost agent", f"Economy estimate: EUR {eco.total_min:,.0f} to {eco.total_max:,.0f}", _lines(eco))
            billable = [l for l in eco.lines if l.unit != "surcharge"]
            est = eco
            if eco.total_max <= budget:
                deps.results["budget"] = {"status": "economy", "budget": budget, "note":
                    f"Standard materials were over budget, so this is the economy option (EUR {eco.total_max:,.0f} max)."}
            elif len(billable) <= 2:     # set-up + one job: there is nothing to postpone
                deps.results["budget"] = {"status": "over", "budget": budget, "note":
                    f"The budget is too low for this work: even the economy option is up to EUR {eco.total_max - budget:,.0f} over."}
            else:
                biggest = max(billable, key=lambda l: l.max_total)
                deps.results["budget"] = {"status": "over", "budget": budget, "note":
                    f"Still over budget by up to EUR {eco.total_max - budget:,.0f}. Largest item: {biggest.item} "
                    f"(EUR {biggest.max_total:,.0f}). Consider postponing it."}
        deps.emit("Orchestrator", "Budget check: " + deps.results["budget"]["status"], deps.results["budget"]["note"])
    deps.results["cost"] = est


def _lines(est) -> str:
    """Readable price lines for the timeline."""
    def one(l) -> str:
        if l.unit == "surcharge":
            return f"{l.item}: {l.note} = {l.min_total:.0f}-{l.max_total:.0f}"
        if l.unit_price_max:      # priced from a published guide range
            return (f"{l.item}: {l.quantity} {l.unit} x EUR {l.unit_price_min:,.0f}-{l.unit_price_max:,.0f} incl. VAT "
                    f"= {l.min_total:.0f}-{l.max_total:.0f} net ({l.source}); {l.hours_min}-{l.hours_max} h")
        return (f"{l.item}: {l.hours_min}-{l.hours_max} h, labour {l.labour_min:.0f}-{l.labour_max:.0f}, "
                f"material {l.material_min:.0f}-{l.material_max:.0f} (assumption)")
    return "\n".join(one(l) for l in est.lines)


def _run_schedule(deps: Deps) -> None:
    """Schedule agent: turns the Cost agent's hours into working days and dates. Runs after Cost."""
    cost = deps.results.get("cost")
    if not cost or not cost.lines:
        deps.results["skipped"]["schedule"] = "nothing was priced, so there are no working hours to schedule"
        deps.emit("Orchestrator", "Schedule skipped", deps.results["skipped"]["schedule"])
        return
    notice = deps.results.get("notice")
    deps.emit("Schedule agent", "Deterministic maths (no LLM)",
              f"Hours from the Cost agent ({len(cost.lines)} lines). "
              f"Tenant notice from the Regulation agent: {str(notice.months) + ' months' if notice else 'none'}. "
              f"Grant: {'yes' if deps.results.get('grant') else 'no'}")
    sched = schedule_agent.build(deps.room, deps.items or [], cost, notice=notice, grant=deps.results.get("grant"))
    deps.results["schedule"] = sched
    days = (f"{sched.work_days_min}" if sched.work_days_min == sched.work_days_max
            else f"{sched.work_days_min}-{sched.work_days_max}")                      # "2" instead of "2-2"
    end = (f"{sched.finish_min:%d.%m.%Y}" if sched.finish_min == sched.finish_max
           else f"{sched.finish_min:%d.%m.%Y} to {sched.finish_max:%d.%m.%Y}")
    deps.emit("Schedule agent", f"{days} working days, start {sched.start:%d.%m.%Y}, finish {end}",
              "\n".join(f"{p.order:>3} {p.name}: {p.work_days_min}-{p.work_days_max} days (+{p.wait_days} drying)"
                        for p in sched.phases))


def _run_image(deps: Deps) -> None:
    """Image agent: send the user's photo + wish to Gemini and save the 'after' picture."""
    deps.emit("Image agent", "Calling the Gemini image model", image_agent.build_prompt(deps.room))
    _finish_image(deps, image_agent.generate(deps.room, deps.photo, deps.photo_mime))


def _start_image(deps: Deps) -> asyncio.Task:
    """PARALLEL: start the Gemini call in a background thread now; it needs only the room and the photo.
    The thread only calls Gemini: all timeline messages are written from the main loop (Streamlit draws there)."""
    deps.emit("Image agent", "Started the Gemini image model in the background (runs alongside the other agents)",
              image_agent.build_prompt(deps.room))
    return asyncio.create_task(asyncio.to_thread(image_agent.generate, deps.room, deps.photo, deps.photo_mime))


def _finish_image(deps: Deps, img) -> None:
    deps.results["image"] = img
    deps.emit("Image agent", "Image generated" if img.path else "Image failed", img.error or img.path or "")


class _Timer:
    """Measures one step and stores the seconds in deps.results['timings'][name]."""
    def __init__(self, deps: Deps, name: str):
        self.deps, self.name = deps, name

    def __enter__(self):
        self.t = time.perf_counter()

    def __exit__(self, *exc):
        self.deps.results.setdefault("timings", {})[self.name] = round(time.perf_counter() - self.t, 2)


# ---------------------------------------------------------------------------------------------------
# The whole request
# ---------------------------------------------------------------------------------------------------
async def run_async(room: RoomRequest, photo: bytes | None, photo_mime: str,
                    listener: Callable[[dict], None] | None = None,
                    want_image: bool = False) -> tuple[str, Deps, list[dict]]:
    # want_image = the user's checkbox "Also generate a picture of the new look". The USER decides about the image,
    # not the planner: ticked -> the Image agent runs (needs a photo), not ticked -> it never runs.
    deps = Deps(room=room, photo=photo, photo_mime=photo_mime, listener=listener)

    # STEP 1: the input is already a validated Pydantic object here.
    deps.emit("Orchestrator", "1. Request received (validated by Pydantic)", room.model_dump_json())

    deps.results["parallel"] = config.PARALLEL_STEPS
    # PARALLEL: the image depends only on the checkbox and the photo (not on the planner or any other agent),
    # so Gemini can start now and work while the Ollama agents run. Its result is still used at its usual step 4.
    image_task = _start_image(deps) if config.PARALLEL_STEPS and want_image and photo else None

    # STEP 2: the planner LLM decides which agents are needed.
    with _Timer(deps, "planner"):
        plan, plan_source = await planner.make_plan(room, has_photo=photo is not None, emit=deps.emit)
    deps.results["plan"], deps.results["plan_source"] = plan, plan_source

    # ===== BREAKPOINT 3 (debug mode) ==================================================================
    # THE KEY MOMENT. `plan.agents` is the LLM's decision, `plan.reason` its explanation, `plan_source` says
    # whether the LLM or the backup made it. Nothing has run yet.
    if dbg.attached():
        breakpoint()

    # STEP 3: guardrails. Code checks the plan before spending time on agents.
    # The planner's choice counts for the other agents only; the image comes from the checkbox.
    wanted = [a for a in ORDER if a in plan.agents and a != "image"]
    if want_image:
        wanted.append("image")
        deps.emit("Orchestrator", "Image agent requested by the user (checkbox)", "The planner does not decide about the image.")
    skipped: dict[str, str] = {}
    deps.results["skipped"] = skipped
    no_image = "not requested: tick 'Also generate a picture of the new look' to get one"
    if not wanted:
        deps.emit("Orchestrator", "Guardrail: no agent needed", plan.reason)
        skipped.update({a: "not needed for this request" for a in ORDER})
        skipped["image"] = no_image
        if "image" in plan.agents:                               # the planner thought of a picture, the user did not ask for one
            return "To see the new look, tick 'Also generate a picture of the new look' and upload a photo.", deps, []
        return plan.reason or "This is not a room-renovation request, so no agent was called.", deps, []
    if "image" in wanted and not photo:
        wanted.remove("image")
        skipped["image"] = "no photo uploaded: please upload a photo of the room to get a new look"
        deps.emit("Orchestrator", "Guardrail: image skipped", skipped["image"])
        if not wanted:                                           # the image was the only thing requested
            skipped.update({a: "not needed for this request" for a in ORDER if a != "image"})
            return "Please upload a photo of the room: the new look is generated from your photo.", deps, []

    steps: list[dict] = []

    # STEP 3b: the Scope agent (bridge). Needed whenever Regulation, Cost or Schedule will run.
    if any(a in wanted for a in ("regulations", "cost", "schedule")):
        deps.emit("Orchestrator", "3b. Running Scope agent", "Turns the user's words into a list of jobs for the other agents.")
        with _Timer(deps, "scope"):
            scope = await scope_agent.extract(room, deps.emit)
        deps.results["scope"] = scope
        steps.append({"agent": AGENT_NAME["scope"], "source": "automatic (bridge)"})
        deps.emit("Orchestrator", f"Jobs for the other agents: {scope.items or 'none'}", f"source: {scope.source}")

    # STEP 3b+: RISK agent rules ("Before you start"). Code only, so it takes milliseconds; it runs for every
    # renovation request because hidden risks (asbestos, damp) matter whatever the user asked for.
    # Without the Scope agent (image-only request) it falls back to keyword matching for the jobs.
    risk = risk_agent.check(deps.room, deps.items)
    deps.results["risk"] = risk
    steps.append({"agent": AGENT_NAME["risk"], "source": "always (safety check)"})
    deps.emit("Risk agent", f"{len(risk.flags)} things to check before work starts",
              "\n".join(f"[{f.severity}] {f.title} - {f.why}" for f in risk.flags) or "none")

    # STEP 3c: BUSINESS RULES (code, not LLM). They are always true, and a small LLM does not apply them reliably.
    #   Rule 1  OWNER + windows/insulation + cost or schedule -> a federal grant may apply; only the Regulation
    #           agent can look it up in the BEG document, and it must run BEFORE Cost.
    #   Rule 2  TENANT + modernisation work       -> landlord/tenant law applies (BGB 555b-559: announcement
    #           3 months ahead, duty to tolerate, rent increase), so the Regulation agent is needed.
    #   Rule 3  SCHEDULE needs labour hours       -> the Cost agent must run first, because working days are
    #           calculated from its hours.
    by_rule: set[str] = set()                                    # agents added by a code rule, shown in the trace
    items = deps.items or []
    grant_work = [i for i in items if i in regulation_agent.GRANT_APPLIES_TO]
    modernisation = [i for i in items if i in regulation_agent.MODERNISATION_ITEMS]
    if "regulations" not in wanted and room.tenure == "Own" and grant_work and ("cost" in wanted or "schedule" in wanted):
        by_rule.add("regulations")
        deps.emit("Orchestrator", "Business rule: added the Regulation agent",
                  f"Rule 1: owner + {', '.join(grant_work)} work. A federal grant may apply, and only the Regulation "
                  "agent can look it up in the BEG document.")
    elif "regulations" not in wanted and room.tenure == "Rented" and modernisation:
        by_rule.add("regulations")
        deps.emit("Orchestrator", "Business rule: added the Regulation agent",
                  f"Rule 2: tenant + {', '.join(modernisation)} work. Landlord/tenant law (BGB 555b-559) applies, "
                  "so the Regulation agent is needed.")
    if "schedule" in wanted and "cost" not in wanted and items:
        by_rule.add("cost")
        deps.emit("Orchestrator", "Business rule: added the Cost agent",
                  "Rule 3: the Schedule agent calculates working days from the Cost agent's labour hours.")
    wanted = [a for a in ORDER if a in wanted or a in by_rule]
    skipped.update({a: (no_image if a == "image" else "not needed for this request")
                    for a in ORDER if a not in wanted and a not in skipped})

    # STEP 4: run the agents in dependency order.
    for name in wanted:
        # ===== BREAKPOINT 4 (debug mode) ==============================================================
        # An agent is about to start. `name` says which. Press F11 (step into) to enter its code.
        agent_starting = AGENT_NAME[name]
        if dbg.attached():
            breakpoint()
        chosen_by = ("user checkbox" if name == "image"
                     else "business rule (code)" if name in by_rule else plan_source)
        deps.emit("Orchestrator", f"4. Running {agent_starting}", f"chosen by: {chosen_by}")
        with _Timer(deps, name):
            if name == "regulations":
                await _run_regulations(deps)
            elif name == "cost":
                _run_cost(deps)
            elif name == "schedule":
                _run_schedule(deps)
            elif image_task:                                 # started earlier: only wait for what is left
                _finish_image(deps, await image_task)
            else:
                _run_image(deps)
        steps.append({"agent": agent_starting, "source": chosen_by})

    # STEP 4b: the Risk agent's wording (LLM). Last, so it never delays Cost and Schedule; on failure the
    # warnings keep the code's own text.
    # STEP 4c: the Cost advisor (PydanticAI agent with tools). Code has already calculated every package price;
    # the LLM calls tools to read them and the budget check, then recommends one package. On failure: code rule.
    # 4b and 4c do not depend on each other: PARALLEL runs them together, otherwise 4b then 4c.
    final: dict[str, Any] = {}
    if risk.flags:
        final["risk"] = risk_agent.explain(risk, deps.room, deps.emit)
    if (pk := deps.results.get("packages")) and pk.packages and pk.packages[0].lines:
        final["packages"] = cost_advisor.advise(pk, deps.room, deps.emit)
    with _Timer(deps, "risk wording + cost advisor"):
        if config.PARALLEL_STEPS and len(final) > 1:
            deps.emit("Orchestrator", "4b + 4c. Risk wording and Cost advisor run in parallel")
            deps.results.update(zip(final, await asyncio.gather(*final.values())))
        else:
            for key, job in final.items():
                deps.results[key] = await job

    # STEP 5: the answer is built from the structured results, never written freely by the LLM.
    answer = summarise(deps)
    deps.results["timings"]["total"] = round(time.perf_counter() - deps.t0, 2)
    deps.emit("Orchestrator", "5. Done", answer + "\nTimings (s, " + ("parallel" if config.PARALLEL_STEPS else "sequential")
              + "): " + ", ".join(f"{k} {v}" for k, v in deps.results["timings"].items()))
    return answer, deps, steps


def summarise(deps: Deps) -> str:
    """Short answer assembled from the agents' results (no LLM, so no invented numbers)."""
    r, out = deps.results, []
    if (c := r.get("cost")) and c.lines:
        out.append(f"Estimated cost: €{c.total_min:,.0f} to €{c.total_max:,.0f} incl. VAT.")
        if c.grant_max:
            out.append(f"Possible {int(c.grant.rate * 100)} % grant: €{c.grant_min:,.0f} to €{c.grant_max:,.0f} back.")
    if (b := r.get("budget")):
        out.append(b["note"])
    if (pk := r.get("packages")) and pk.advice:
        p = next(x for x in pk.packages if x.name == pk.advice.recommended)
        out.append(f"Suggested package: {p.name.capitalize()}, expected €{p.expected_total:,.0f} "
                   f"(likely €{p.likely_min:,.0f} to €{p.likely_max:,.0f}).")
    if (s := r.get("schedule")):
        days = f"{s.work_days_min}" if s.work_days_min == s.work_days_max else f"{s.work_days_min}-{s.work_days_max}"
        end = (f"{s.finish_min:%d.%m.%Y}" if s.finish_min == s.finish_max
               else f"between {s.finish_min:%d.%m.%Y} and {s.finish_max:%d.%m.%Y}")
        out.append(f"Work takes {days} working days; earliest start {s.start:%d.%m.%Y}, finished {end}.")
    if (k := r.get("risk")) and k.flags:
        high = sum(f.severity == "high" for f in k.flags)
        out.append(f"{len(k.flags)} things to check before you start" + (f" ({high} important)." if high else "."))
    if (g := r.get("regulations")):
        out.append(f"{len(g.findings)} relevant passages found in the legal documents.")
    if (i := r.get("image")):
        out.append("New-look image generated." if i.path else f"New-look image not generated: {i.error}")
    for agent, why in r.get("skipped", {}).items():
        if "photo" in why:
            out.append(f"Image skipped: {why}.")
    return " ".join(out)


def run(room: RoomRequest, photo: bytes | None = None, photo_mime: str = "image/jpeg",
        listener: Callable[[dict], None] | None = None,
        want_image: bool = False) -> tuple[str, Deps, list[dict]]:
    """Entry point used by the Streamlit page when the user clicks Generate."""
    return asyncio.run(run_async(room, photo, photo_mime, listener, want_image))
