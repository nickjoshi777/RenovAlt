"""SCOPE AGENT: the bridge between the user's own words and the jobs the other agents understand.

The problem: the Cost, Regulation and Schedule agents can only work with jobs from the price list
(windows, plaster, painting ...). Users do not write those words. They write "the room is cold and the
walls are cracked".

What this agent does: a Pydantic AI agent reads the text and returns a validated list of jobs, e.g.
["insulation", "plaster"]. Every later agent uses THIS list instead of re-reading the user's text.

Why an LLM?   It understands meaning ("cold" -> insulation), which a keyword list cannot.
Why validated? The LLM may only return jobs that exist in the price list (the JSON schema is built from
               the catalogue), so it cannot invent a job that nobody can price.
Safety net:   the old keyword matching still runs. If the LLM fails, or misses a job that the text names
               explicitly (e.g. the word 'windows'), the keyword result is used / added, and the trace says so."""
from typing import Literal

from pydantic import Field, create_model
from pydantic_ai import Agent, NativeOutput
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.ollama import OllamaProvider

from pipeline import cost_agent, dbg
from pipeline.config import LLM_MODEL, OLLAMA_URL
from pipeline.schemas import RoomRequest, Scope

_agent: Agent | None = None


def _instructions(cat: dict) -> str:
    """The prompt lists every job the price list knows, with its meaning, so the LLM can map words to jobs."""
    jobs = "\n".join(f"- {key}: {it['label']}" for key, it in cat["items"].items())
    return f"""You read a home-renovation request and list which JOBS it asks for.
Only use these job names:
{jobs}

Rules:
- Return every job the user wants or clearly needs, and no job they did not ask for.
- Map everyday words to jobs: 'cold room' or 'draughty walls' -> insulation, 'cracks' or 'uneven walls' -> plaster,
  'brighter room' -> lighting and painting, 'new colour' -> painting.
- If the request names no job from the list, return an empty list.
- summary: one short sentence describing the work in plain words.

Examples:
"The room is cold and the walls have cracks"   -> items: [insulation, plaster]
"I want to paint the room red"                 -> items: [painting]
"New windows and a new floor"                  -> items: [windows, flooring]
"Build a swimming pool"                        -> items: []"""


def _get_agent(cat: dict) -> Agent:
    """Create the agent once. The output model is built from the catalogue so only real jobs are allowed."""
    global _agent
    if _agent is None:
        Job = Literal[tuple(cat["items"])]          # Literal["windows", "painting", ...] built at run time
        ScopeOut = create_model("ScopeOut",
                                summary=(str, Field(description="One short sentence in plain words")),
                                items=(list[Job], Field(description="Jobs from the price list this request needs")))
        model = OpenAIChatModel(LLM_MODEL, provider=OllamaProvider(base_url=f"{OLLAMA_URL}/v1"))
        _agent = Agent(model, output_type=NativeOutput(ScopeOut), instructions=_instructions(cat), retries=3,
                       model_settings={"temperature": 0, "seed": 7, "max_tokens": 300})
    return _agent


async def extract(room: RoomRequest, emit) -> Scope:
    """Turn the user's text into a Scope (list of jobs). `emit(who, title, detail)` writes to the timeline."""
    cat = cost_agent._catalog()
    keyword_items = cost_agent.detect_items(room.query, cat)        # the old method, kept as backup
    user_msg = f"Request: {room.query}\nRoom: {room.room_name}, {room.floor_area} m2."
    emit("Scope agent", f"Asking the LLM ({LLM_MODEL}) which jobs the request needs", user_msg)

    # ===== BREAKPOINT 7 (debug mode): inside the SCOPE agent. =========================================
    # `user_msg` is what the LLM will read, `keyword_items` is what plain keyword matching would find.
    if dbg.attached():
        breakpoint()

    try:
        out = (await _get_agent(cat).run(user_msg)).output
        items, source = [i for i in out.items if i in cat["items"]], "LLM"
        summary = out.summary
        emit(f"Scope LLM ({LLM_MODEL})", f"Jobs understood: {items or 'none'}", summary)
        # SAFETY NET: if the text names a job explicitly (keyword) but the LLM missed it, add it.
        missing = [i for i in keyword_items if i not in items]
        if missing:
            items += missing
            source = "LLM + code safety net"
            emit("Code (not the LLM)", f"Safety net: the text names {missing}, the LLM missed it", f"Jobs now: {items}")
    except Exception as exc:        # the small model produced no valid answer after its retries
        items, source, summary = keyword_items, "code fallback", "Jobs found by keyword matching (LLM failed)."
        emit("Code (not the LLM)", f"Scope LLM failed ({type(exc).__name__}); keyword matching used", f"Jobs: {items or 'none'}")
    return Scope(items=items, summary=summary, source=source)
