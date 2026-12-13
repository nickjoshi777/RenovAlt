"""Cost advisor (PydanticAI agent with tools), tested with a scripted model instead of Ollama (MOCKED).
The scripted model really calls the tools through PydanticAI; only the LLM's choices are scripted.
Room data is made up, not real user data."""
import asyncio
import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ai_backend"))
os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")

from pydantic_ai import ModelRetry                                    # noqa: E402
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart, ToolReturnPart   # noqa: E402
from pydantic_ai.models.function import AgentInfo, FunctionModel      # noqa: E402

from pipeline import cost_advisor, cost_packages                      # noqa: E402
from pipeline.schemas import CostAdvice, PackageNote, RoomRequest     # noqa: E402


def room(**kw) -> RoomRequest:
    base = dict(building_type="Flat", building_age="New (1990 or later)", occupancy="Empty / vacant",
                tenure="Own", room_name="Bedroom", floor_area=14, windows_count=1,
                query="New floor and paint the walls, should last long")
    base.update(kw)
    return RoomRequest(**base)


def tool_results(messages) -> dict:
    """All tool results the agent has received so far, by tool name."""
    return {p.tool_name: p.content for m in messages for p in getattr(m, "parts", []) if isinstance(p, ToolReturnPart)}


def answer(recommended: str, totals: dict, extra: str = "") -> ModelResponse:
    notes = [{"package": n, "text": f"{n.capitalize()} costs about EUR {t:,} expected.{extra}"} for n, t in totals.items()]
    return ModelResponse(parts=[TextPart(json.dumps({"recommended": recommended,
                                                      "reason": "It fits the request for a durable result.",
                                                      "notes": notes}))])


class AdvisorMockedTest(unittest.TestCase):
    def setUp(self):
        self.room = room()
        self.pk = cost_packages.build(self.room, ["painting", "flooring"])

    def run_with(self, fn, r=None):
        r = r or self.room
        pk = cost_packages.build(r, ["painting", "flooring"])
        with cost_advisor._get_agent().override(model=FunctionModel(fn)):
            return asyncio.run(cost_advisor.advise(pk, r))

    def test_tool_call_then_valid_advice(self):
        def fn(messages, info: AgentInfo) -> ModelResponse:
            res = tool_results(messages)
            if "get_packages" not in res:
                return ModelResponse(parts=[ToolCallPart(tool_name="get_packages", args={})])
            return answer("standard", {p["package"]: p["expected_total_eur"] for p in res["get_packages"]})

        out = self.run_with(fn)
        self.assertEqual(out.advice.recommended, "standard")
        self.assertIn("get_packages", out.advised_by)
        self.assertTrue(out.advised_by.startswith("LLM"))
        # prices themselves are untouched by the LLM
        self.assertEqual([p.expected_total for p in out.packages], [p.expected_total for p in self.pk.packages])

    def test_answer_without_tool_call_is_retried(self):
        calls = []

        def fn(messages, info: AgentInfo) -> ModelResponse:
            calls.append(1)
            res = tool_results(messages)
            if len(calls) == 1:                                   # skips the tool and guesses
                return answer("basic", {"basic": 1, "standard": 2, "premium": 3})
            if "get_packages" not in res:
                return ModelResponse(parts=[ToolCallPart(tool_name="get_packages", args={})])
            return answer("basic", {p["package"]: p["expected_total_eur"] for p in res["get_packages"]})

        out = self.run_with(fn)
        self.assertTrue(out.advised_by.startswith("LLM"))
        self.assertEqual(len(calls), 3)                           # guess -> retry -> tool call -> answer

    def test_invented_number_is_retried(self):
        calls = []

        def fn(messages, info: AgentInfo) -> ModelResponse:
            res = tool_results(messages)
            if "get_packages" not in res:
                return ModelResponse(parts=[ToolCallPart(tool_name="get_packages", args={})])
            calls.append(1)
            totals = {p["package"]: p["expected_total_eur"] for p in res["get_packages"]}
            return answer("premium", totals, " Saves 777 euros." if len(calls) == 1 else "")

        out = self.run_with(fn)
        self.assertEqual(len(calls), 2)
        self.assertNotIn("777", " ".join(n.text for n in out.advice.notes))

    def test_over_budget_pick_is_retried(self):
        r = room(budget_eur=round(self.pk.packages[0].likely_max + 10))       # only Basic fits
        picks = []

        def fn(messages, info: AgentInfo) -> ModelResponse:
            res = tool_results(messages)
            if "get_packages" not in res:
                return ModelResponse(parts=[ToolCallPart(tool_name="get_packages", args={})])
            if "check_budget" not in res:
                return ModelResponse(parts=[ToolCallPart(tool_name="check_budget", args={"package": "premium"})])
            pick = "premium" if not picks else "basic"
            picks.append(pick)
            return answer(pick, {p["package"]: p["expected_total_eur"] for p in res["get_packages"]})

        out = self.run_with(fn, r)
        self.assertEqual(picks, ["premium", "basic"])
        self.assertEqual(out.advice.recommended, "basic")
        self.assertIn("check_budget", out.advised_by)

    def test_model_failure_uses_code_rule(self):
        def fn(messages, info: AgentInfo) -> ModelResponse:
            raise ConnectionError("model server offline")

        out = self.run_with(fn)
        self.assertEqual(out.advised_by, "code (fallback)")
        self.assertEqual(out.advice.recommended, "standard")     # no budget -> middle package


class AdvisorRulesTest(unittest.TestCase):
    def setUp(self):
        self.pk = cost_packages.build(room(), ["painting", "flooring"])

    def test_number_parsing(self):
        self.assertEqual(cost_advisor.numbers_in("EUR 4,318 or 4.318 and 980, 3 packages"), {4318, 980})

    def test_code_rule_picks_best_package_within_budget(self):
        budget = round(self.pk.packages[1].likely_max + 1)
        adv = cost_advisor.code_advice(self.pk, room(budget_eur=budget))
        self.assertEqual(adv.recommended, "standard")
        adv = cost_advisor.code_advice(self.pk, room(budget_eur=500))
        self.assertEqual(adv.recommended, "basic")

    def test_validator_requires_tool_call(self):
        deps = cost_advisor.CostDeps(room=room(), packages=self.pk)
        out = CostAdvice(recommended="basic", reason="Cheapest option for you.",
                         notes=[PackageNote(package=n, text="A fine choice here.") for n in ("basic", "standard", "premium")])
        with self.assertRaises(ModelRetry):
            cost_advisor.validate_advice(deps, out)
        deps.called.add("get_packages")
        self.assertIs(cost_advisor.validate_advice(deps, out), out)


if __name__ == "__main__":
    unittest.main()
