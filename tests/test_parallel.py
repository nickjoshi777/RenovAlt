"""Parallel steps (config.PARALLEL_STEPS), tested offline (MOCKED: every LLM, Qdrant and Gemini call is replaced
by a fake that only waits a fixed time). What is real: the orchestrator's control flow and asyncio.
Checks: (1) the 3 independent steps really overlap, (2) the order of all other steps is the same in both modes,
(3) translations keep their order. Timings here prove the MECHANISM, not the speed of the real Ollama server."""
import asyncio
import os
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ai_backend"))
os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")

from pydantic_ai.messages import ModelResponse, TextPart              # noqa: E402
from pydantic_ai.models.function import AgentInfo, FunctionModel      # noqa: E402

from pipeline import config, orchestrator, regulation_agent           # noqa: E402
from pipeline.schemas import ImageResult, Plan, RoomRequest, Scope    # noqa: E402

WAIT = 0.4          # seconds each fake LLM call takes
IMAGE_WAIT = 0.6    # seconds the fake Gemini call takes


def room() -> RoomRequest:
    return RoomRequest(building_type="Flat", building_age="Old (before 1990)", occupancy="Empty / vacant",
                       tenure="Own", room_name="Bedroom", floor_area=14, windows_count=1,
                       query="New floor and paint the walls", year_built=1970)


async def fake_plan(room, has_photo, emit):      # Ollama planner: 0.3 s
    await asyncio.sleep(0.3)
    return Plan(reason="test", agents=["cost", "schedule"]), "LLM"


async def fake_scope(room, emit):                # Ollama scope agent: 0.3 s
    await asyncio.sleep(0.3)
    return Scope(items=["flooring", "painting"], summary="test", source="LLM")


async def slow_explain(report, room, emit=None):
    await asyncio.sleep(WAIT)
    return report


async def slow_advise(packages, room, emit=None):
    await asyncio.sleep(WAIT)
    return packages


def slow_image(room, photo, mime="image/jpeg"):
    time.sleep(IMAGE_WAIT)                       # Gemini's client is synchronous, like the real one
    return ImageResult(path="fake.png", prompt="test")


def run(parallel: bool):
    with patch.object(config, "PARALLEL_STEPS", parallel), \
         patch("pipeline.planner.make_plan", fake_plan), patch("pipeline.scope_agent.extract", fake_scope), \
         patch("pipeline.risk_agent.explain", slow_explain), patch("pipeline.cost_advisor.advise", slow_advise), \
         patch("pipeline.image_agent.generate", slow_image):
        t = time.perf_counter()
        answer, deps, steps = asyncio.run(orchestrator.run_async(room(), b"photo", "image/jpeg", want_image=True))
        return time.perf_counter() - t, deps, steps


class OrchestratorParallelTest(unittest.TestCase):
    def test_parallel_overlaps_and_keeps_order(self):
        t_seq, d_seq, s_seq = run(parallel=False)
        t_par, d_par, s_par = run(parallel=True)
        # Sequential: plan 0.3 + scope 0.3 + image 0.6 + risk wording 0.4 + advisor 0.4 = about 2.0 s.
        # Parallel: the image (0.6) runs during plan + scope (0.6), then 4b and 4c together (0.4) = about 1.0 s.
        # The limit 1.4 s is far below sequential but leaves room for a slow test machine.
        self.assertGreater(t_seq, 0.6 + IMAGE_WAIT + 2 * WAIT - 0.05)
        self.assertLess(t_par, 0.6 + IMAGE_WAIT + WAIT - 0.2)
        # Same agents, same order, same results in both modes.
        running = lambda d: [e["title"] for e in d.events if e["title"].startswith(("3b.", "4. Running"))]
        self.assertEqual(running(d_seq), running(d_par))
        self.assertEqual([s["agent"] for s in s_seq], [s["agent"] for s in s_par])
        self.assertEqual(d_par.results["image"].path, "fake.png")
        self.assertEqual(d_seq.results["packages"].model_dump(), d_par.results["packages"].model_dump())
        self.assertTrue(d_par.results["parallel"])
        self.assertIn("total", d_par.results["timings"])

    def test_image_is_started_before_the_ollama_agents(self):
        _, deps, _ = run(parallel=True)
        started = next(e for e in deps.events if e["title"].startswith("Started the Gemini image model"))
        self.assertLess(started["t"], 0.2)            # at once, not after the 0.3 s planner
        self.assertIn("planner", deps.results["timings"])

    def test_no_image_without_photo_or_checkbox(self):
        with patch.object(config, "PARALLEL_STEPS", True), patch("pipeline.planner.make_plan", fake_plan), \
             patch("pipeline.scope_agent.extract", fake_scope), patch("pipeline.risk_agent.explain", slow_explain), \
             patch("pipeline.cost_advisor.advise", slow_advise), patch("pipeline.image_agent.generate") as gen:
            asyncio.run(orchestrator.run_async(room(), None, "image/jpeg", want_image=True))       # no photo
            asyncio.run(orchestrator.run_async(room(), b"photo", "image/jpeg", want_image=False))  # not ticked
        gen.assert_not_called()


class TranslationParallelTest(unittest.TestCase):
    PASSAGES = [{"text": f"Titel\nDeutscher Text {n}", "found_by": "test", "doc_type": "law", "title": "Doc",
                 "section": f"§ {n}", "page": n, "score": 0.9} for n in (1, 2, 3)]

    def check(self, parallel: bool):
        async def model(messages, info: AgentInfo) -> ModelResponse:
            await asyncio.sleep(WAIT)
            text = messages[-1].parts[-1].content
            return ModelResponse(parts=[TextPart("EN: " + text.split()[-1])])

        with patch.object(config, "PARALLEL_STEPS", parallel), \
             patch.object(regulation_agent, "retrieve", lambda room, focus="", items=None: self.PASSAGES), \
             regulation_agent._get_agent().override(model=FunctionModel(model)):
            t = time.perf_counter()
            report, _ = asyncio.run(regulation_agent.check(room(), items=["flooring"]))
            return time.perf_counter() - t, report

    def test_translations_overlap_and_keep_order(self):
        t_seq, r_seq = self.check(parallel=False)
        t_par, r_par = self.check(parallel=True)
        self.assertGreater(t_seq, 3 * WAIT - 0.05)
        self.assertLess(t_par, 2 * WAIT)
        self.assertEqual([f.statement for f in r_par.findings], ["EN: 1", "EN: 2", "EN: 3"])
        self.assertEqual([f.model_dump() for f in r_seq.findings], [f.model_dump() for f in r_par.findings])


if __name__ == "__main__":
    unittest.main()
