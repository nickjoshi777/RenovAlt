"""PLANNER: the Pydantic AI agent that DECIDES which agents are needed for this request.

Why this design?
  * The LLM does what it is good at: understanding the user's wording (a keyword list cannot cope with
    'can I swap my glazing?' vs 'is approval needed for new windows?').
  * Its answer is a Pydantic model (`Plan`). Pydantic validates it, so the LLM can only pick agents that
    exist. A wrong answer is rejected and retried automatically.
  * The orchestrator (orchestrator.py) then runs the chosen agents in a fixed, sensible order. The order is
    code, not LLM, because it is a dependency: rules first, then cost (which needs the grant found by the
    rules step), then the picture.
If the small local model fails to produce a valid Plan, a keyword backup plans instead and the trace says so."""
from pydantic_ai import Agent, NativeOutput
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.ollama import OllamaProvider

from pipeline import cost_agent, dbg
from pipeline.config import LLM_MODEL, OLLAMA_URL
from pipeline.schemas import Plan, RoomRequest

INSTRUCTIONS = """You plan which of OUR three built-in agents to call for a home-renovation request in Hessen, Germany.
All three agents exist and work. Never leave one out because "a contractor would do it".
(A picture of the new look is NOT your decision: the user has a checkbox for it. Never plan it.)
Agents:
- regulations: laws, permits, approval, landlord/tenant rules, grants, subsidies, tax benefits, heritage.
- cost: ANY question about price, cost, how much, or budget. Always include it when money is mentioned.
- schedule: how long the work takes, when it can start or finish, the timeline, how many days or weeks.
Choose ONLY the agents the request needs. Do not add agents "just in case".
If the request is not about renovating or changing a room (for example building a pool, buying a car),
return an empty agents list and explain in the reason.
Keep the reason short and factual.

Examples:
"Do I need a permit to replace my windows?"            -> agents: [regulations]
"How much to repaint a 14 m2 bedroom?"                 -> agents: [cost]
"Repaint the walls pink. How much, and do I need a permit?" -> agents: [regulations, cost]
"How long will it take to redo the floor?"             -> agents: [schedule]
"New windows: cost and how long does it take?"         -> agents: [cost, schedule]
"I rent. Replace the windows, what will it cost?"      -> agents: [regulations, cost]
"Renovate my bathroom, budget 10000"                   -> agents: [regulations, cost]
"Build a swimming pool on the roof"                    -> agents: []"""

# Words that EXPLICITLY ask for an agent. If the LLM's plan leaves such an agent out, code adds it (safety net).
COST_CUES = ("cost", "price", "how much", "budget", "expensive", "€", "eur", "kosten", "preis")
SCHEDULE_CUES = ("how long", "duration", "timeline", "schedule", "when can", "when will", "weeks", "days to", "finish by",
                 "start date", "wie lange", "dauer")
REGULATION_CUES = ("permit", "approval", "allowed", "legal", "law", "grant", "subsid", "tax", "heritage",
                   "landlord", "genehmig", "förder", "steuer", "denkmal")

_agent: Agent | None = None


def _get_agent() -> Agent:
    """Create the planner once. output_type=Plan is what makes the LLM answer in a validated structure.
    NativeOutput asks Ollama to force the reply to match Plan's JSON schema. We tested the alternatives with the
    small qwen2.5:3b model: the default 'tool-call' mode and PromptedOutput both failed repeatedly (the model
    answers in free text); NativeOutput worked every time, in about 8 seconds."""
    global _agent
    if _agent is None:
        model = OpenAIChatModel(LLM_MODEL, provider=OllamaProvider(base_url=f"{OLLAMA_URL}/v1"))
        # temperature 0 = the same request gives the same plan every time (important for a repeatable demo)
        _agent = Agent(model, output_type=NativeOutput(Plan), instructions=INSTRUCTIONS, retries=3,
                       model_settings={"temperature": 0, "seed": 7, "max_tokens": 300})
    return _agent


def keyword_plan(room: RoomRequest, has_photo: bool) -> Plan:
    """BACKUP ONLY: used if the LLM cannot produce a valid Plan. Cruder than the LLM, so it is labelled in the trace."""
    q = room.query.lower()
    agents = []
    if any(w in q for w in ("permit", "rule", "law", "allow", "grant", "subsid", "tax", "approval", "heritage",
                            "landlord", "tenant", "rent", "genehmig", "förder")):
        agents.append("regulations")
    priced = cost_agent.detect_items(q, cost_agent._catalog())
    if priced or any(w in q for w in ("cost", "price", "budget", "how much", "expensive", "€", "eur")):
        agents.append("cost")
    if any(w in q for w in SCHEDULE_CUES):
        agents.append("schedule")
    if not agents and not priced:
        return Plan(agents=[], reason="Backup planner: the request does not mention any renovation work.")
    return Plan(agents=agents, reason="Backup keyword planner (the LLM's plan was invalid).")


async def make_plan(room: RoomRequest, has_photo: bool, emit) -> tuple[Plan, str]:
    """Ask the LLM for a Plan. Returns (plan, source) where source is 'LLM' or 'code fallback'."""
    # The LLM receives the instructions above + this message. It is NOT given prices or laws: planning only.
    user_msg = (f"Request: {room.query}\nRoom: {room.room_name}, {room.floor_area} m2. "
                f"Tenure: {room.tenure}. Photo uploaded: {'yes' if has_photo else 'no'}.")
    emit("Orchestrator (Pydantic AI)", f"Asking the planner LLM ({LLM_MODEL}) which agents are needed",
         f"[system instructions]\n{INSTRUCTIONS}\n\n[user message]\n{user_msg}")

    # ===== BREAKPOINT 2 (debug mode) ==================================================================
    # About to call the LLM. `user_msg` is exactly what it will see (plus the instructions above).
    if dbg.attached():
        breakpoint()

    try:
        result = await _get_agent().run(user_msg)
        plan, source = result.output, "LLM"
        emit(f"Planner LLM ({LLM_MODEL})", f"Plan: {plan.agents or 'no agent'}", f"Reason: {plan.reason}")
        # SANITY CHECK: a small model sometimes answers "no agent" for a clear renovation request.
        # If the text names work we can price or asks about rules, an empty plan is not accepted.
        backup = keyword_plan(room, has_photo)
        if not plan.agents and backup.agents:
            plan, source = backup.model_copy(update={"reason": "Backup keyword planner (the LLM returned no agent for a renovation request)."}), "code fallback"
            emit("Code (not the LLM)", "LLM plan rejected: empty, but the request names renovation work",
                 f"Backup plan: {plan.agents}")
        elif plan.agents:
            # SAFETY NET 2: the plan is not empty but may be INCOMPLETE. If the user explicitly asks about cost or
            # rules (e.g. "how much", "do I need a permit") and the LLM left that agent out, add it.
            q = room.query.lower()
            missing = [a for a, cues in (("regulations", REGULATION_CUES), ("cost", COST_CUES),
                                         ("schedule", SCHEDULE_CUES))
                       if a not in plan.agents and any(c in q for c in cues)]
            if missing:
                plan = plan.model_copy(update={"agents": plan.agents + missing})
                source = "LLM + code safety net"
                emit("Code (not the LLM)", f"Safety net: the request explicitly asks for {missing}, the LLM left it out",
                     f"Plan is now: {plan.agents}")
    except Exception as exc:        # small model produced no valid Plan after its retries
        plan, source = keyword_plan(room, has_photo), "code fallback"
        emit("Code (not the LLM)", f"Planner LLM failed ({type(exc).__name__}); keyword backup used",
             f"Plan: {plan.agents or 'no agent'}\nReason: {plan.reason}")
    return plan, source
