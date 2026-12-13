"""Tests for the Risk agent ("Before you start").

OFFLINE / MOCKED: no Ollama, no network. The rules are real code. The LLM step is replaced by
PydanticAI's FunctionModel, which returns scripted answers, so these tests check the validator and the
fallback logic, NOT the quality of a real model's wording. A real end-to-end run is a separate step.
"""
import asyncio
import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ai_backend"))
os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")

from pydantic_ai import ModelRetry                                    # noqa: E402
from pydantic_ai.messages import ModelResponse, TextPart              # noqa: E402
from pydantic_ai.models.function import AgentInfo, FunctionModel      # noqa: E402

from pipeline import risk_agent                                       # noqa: E402
from pipeline.schemas import RoomRequest                              # noqa: E402


def room(**kw) -> RoomRequest:
    base = dict(building_type="Flat", building_age="Old (before 1990)", occupancy="People living in it",
                tenure="Own", room_name="Bedroom", floor_area=14, query="New floor and paint the walls")
    base.update(kw)
    return RoomRequest(**base)


def ids(report) -> list[str]:
    return [f.id for f in report.flags]


class RiskRulesTest(unittest.TestCase):
    def test_old_building_flooring_and_damp(self):
        r = risk_agent.check(room(year_built=1972, floor_covering="Tiles", defects=["Damp or mould"], mould_category=2),
                             ["flooring", "painting"])
        self.assertEqual(set(ids(r)), {"tell_contractor_year", "asbestos_materials", "floor_on_top", "damp_first"})
        asb = next(f for f in r.flags if f.id == "asbestos_materials")
        self.assertEqual(asb.severity, "high")
        self.assertEqual([(x.page, x.section) for x in asb.refs],
                         [(6, "Nr. 1 (7)"), (6, "Nr. 1 (5)"), (7, "Nr. 2.1 (2)"),
                          (8, "Nr. 3.2 Dringlichkeit einer Sanierung"), (9, "Nr. 3.2 (3)")])
        self.assertEqual((asb.likelihood, asb.harm), ("medium", "fatal"))        # built before 1993
        self.assertEqual(r.flags[0].severity, "high")              # sorted: most important first
        self.assertEqual(r.missing, [])

    def test_new_building_has_no_asbestos_warning(self):
        r = risk_agent.check(room(year_built=2005), ["painting"])
        self.assertEqual(ids(r), ["tell_contractor_year"])
        self.assertEqual(r.flags[0].severity, "medium")          # a legal duty: not scored, always 'do it'
        self.assertEqual(r.flags[0].method, "not scored (not a hazard)")
        self.assertIn("2005", r.flags[0].action)

    def test_transition_years_ask_for_construction_start(self):
        r = risk_agent.check(room(year_built=1994), ["plaster"])
        year_flag = next(f for f in r.flags if f.id == "tell_contractor_year")
        self.assertIn("date construction of the building began", year_flag.action)
        self.assertEqual(next(f for f in r.flags if f.id == "asbestos_materials").severity, "medium")

    def test_unknown_year_is_reported_as_missing_twin_data(self):
        r = risk_agent.check(room(year_built=None), ["flooring"])
        self.assertIn("Year built (My building)", r.missing)
        self.assertIn("What is on the floor now (My building)", r.missing)
        self.assertIn("asbestos_materials", ids(r))

    def test_windows_with_damp_is_medium_by_the_matrix(self):
        r = risk_agent.check(room(year_built=2001, defects=["Damp or mould"]), ["windows"])
        f = next(f for f in r.flags if f.id == "windows_airing")
        self.assertEqual((f.likelihood, f.harm, f.severity), ("medium", "moderate", "medium"))

    def test_no_work_no_contractor_flag(self):
        r = risk_agent.check(room(year_built=1960, defects=["Noisy"]), [])
        self.assertEqual(ids(r), [])

    def test_keyword_fallback_when_scope_did_not_run(self):
        r = risk_agent.check(room(year_built=1960, query="We want new windows"))
        self.assertIn("windows", r.jobs)
        self.assertIn("windows_airing", ids(r))


class NewSourceRulesTest(unittest.TestCase):
    """Rules from TRGS 521 (old mineral wool), TrinkwV (lead pipes) and HBO (load-bearing walls)."""

    def test_old_mineral_wool_before_1996_is_high(self):
        r = risk_agent.check(room(year_built=1985), ["insulation"])
        wool = next(f for f in r.flags if f.id == "old_mineral_wool")
        self.assertEqual(wool.severity, "high")
        self.assertEqual([(x.section, x.page) for x in wool.refs], [("Nr. 1 (5)", 3), ("Nr. 3.1 (7)", 5)])

    def test_mineral_wool_1996_to_2000_asks_for_start_date(self):
        r = risk_agent.check(room(year_built=1998), ["ceiling"])
        self.assertEqual(next(f for f in r.flags if f.id == "old_mineral_wool").severity, "medium")
        year_flag = next(f for f in r.flags if f.id == "tell_contractor_year")
        self.assertIn("date construction began", year_flag.action)
        self.assertIn(("TRGS 521 Alte Mineralwolle 2026-05", 5), [(x.source, x.page) for x in year_flag.refs])

    def test_no_mineral_wool_warning_after_2000(self):
        self.assertNotIn("old_mineral_wool", ids(risk_agent.check(room(year_built=2003), ["insulation"])))

    def test_lead_pipes_for_old_bathroom(self):
        r = risk_agent.check(room(year_built=1965), ["bathroom"])
        lead = next(f for f in r.flags if f.id == "lead_pipes")
        self.assertIn("12 January 2026", lead.action)
        self.assertEqual([x.page for x in lead.refs], [7, 14])

    def test_no_lead_warning_for_newer_building_or_other_work(self):
        self.assertNotIn("lead_pipes", ids(risk_agent.check(room(year_built=1995), ["bathroom"])))
        self.assertNotIn("lead_pipes", ids(risk_agent.check(room(year_built=1965), ["painting"])))

    def test_wall_removal_needs_structural_check(self):
        r = risk_agent.check(room(year_built=2010, query="We want to remove the wall to the kitchen"), ["kitchen"])
        wall = next(f for f in r.flags if f.id == "load_bearing_wall")
        self.assertEqual((wall.severity, wall.category), ("high", "Legal duty"))
        self.assertEqual([x.page for x in wall.refs], [96, 106])

    def test_wallpaper_is_not_a_wall_removal(self):
        r = risk_agent.check(room(year_built=2010, query="Tear down the old wallpaper and paint"), ["painting"])
        self.assertNotIn("load_bearing_wall", ids(r))


class RiskValidatorTest(unittest.TestCase):
    def setUp(self):
        self.flags = risk_agent.check(room(year_built=1972, defects=["Damp or mould"]), ["painting"]).flags

    def wording(self, **override):
        notes = [{"id": f.id, "text": f"Please check this first: {f.title.lower()}."} for f in self.flags]
        for n in notes:
            n["text"] = override.get(n["id"], n["text"])
        return risk_agent.Wording(notes=notes)

    def test_good_wording_passes(self):
        risk_agent.validate_wording(self.flags, self.wording())

    def test_missing_warning_is_rejected(self):
        out = self.wording()
        out.notes.pop()
        with self.assertRaises(ModelRetry):
            risk_agent.validate_wording(self.flags, out)

    def test_invented_number_is_rejected(self):
        with self.assertRaises(ModelRetry):
            risk_agent.validate_wording(self.flags, self.wording(damp_first="Removing mould costs about 300 euros."))

    def test_number_from_the_warning_is_allowed(self):
        risk_agent.validate_wording(self.flags, self.wording(damp_first="Small mould under 0.5 m² you can remove yourself."))


class RiskExplainMockedTest(unittest.TestCase):
    """explain() with a scripted model instead of Ollama (MOCKED)."""

    def setUp(self):
        self.room = room(year_built=1972, defects=["Damp or mould"])
        self.report = risk_agent.check(self.room, ["painting"])

    def run_with(self, fn):
        agent = risk_agent._get_agent()
        with agent.override(model=FunctionModel(fn)):
            return asyncio.run(risk_agent.explain(self.report, self.room))

    def test_retry_after_invented_number_then_success(self):
        calls = []

        def fn(messages, info: AgentInfo) -> ModelResponse:
            calls.append(1)
            bad = len(calls) == 1                                    # first answer invents a number
            notes = [{"id": f.id, "text": ("It costs 999 euros." if bad else f"Check first: {f.title.lower()}.")}
                     for f in self.report.flags]
            return ModelResponse(parts=[TextPart(json.dumps({"notes": notes}))])

        out = self.run_with(fn)
        self.assertEqual(len(calls), 2, "the validator should have forced exactly one retry")
        self.assertTrue(all(f.plain.startswith("Check first") for f in out.flags))
        self.assertTrue(out.explained_by.startswith("LLM"))
        self.assertEqual([r.model_dump() for f in out.flags for r in f.refs],
                         [r.model_dump() for f in self.report.flags for r in f.refs])   # citations untouched

    def test_model_failure_keeps_code_text(self):
        def fn(messages, info: AgentInfo) -> ModelResponse:
            raise ConnectionError("model server offline")

        out = self.run_with(fn)
        self.assertEqual(out.explained_by, "code")
        self.assertTrue(all(f.plain == "" and f.action for f in out.flags))


class RiskLevelTest(unittest.TestCase):
    """Levels come from the published DGUV Nohl matrix and the UBA mould categories."""

    def test_matrix_is_the_published_one(self):
        from pipeline.risk_matrix import nohl
        # Rows = harm, columns = likelihood very low / low / medium / high (DGUV, Risikomatrix nach Nohl, 09/2020)
        expected = {"minor": ["low", "low", "medium", "medium"],
                    "moderate": ["low", "medium", "medium", "high"],
                    "serious": ["medium", "medium", "high", "high"],
                    "fatal": ["medium", "high", "high", "high"]}
        for harm, row in expected.items():
            self.assertEqual([nohl(l, harm) for l in ("very low", "low", "medium", "high")], row, harm)

    def test_every_flag_explains_its_level(self):
        r = risk_agent.check(room(year_built=1960, defects=["Damp or mould"],
                                  query="New windows, insulation, bathroom and remove the wall"),
                             ["windows", "insulation", "bathroom", "flooring"])
        for f in r.flags:
            self.assertTrue(f.method and f.reason, f.id)
            if f.method.startswith("Nohl"):
                from pipeline.risk_matrix import nohl
                self.assertEqual(f.severity, nohl(f.likelihood, f.harm), f.id)

    def test_mould_uses_uba_category(self):
        for cat, level in ((1, "low"), (2, "medium"), (3, "high")):
            r = risk_agent.check(room(year_built=2001, defects=["Damp or mould"], mould_category=cat), ["painting"])
            f = next(f for f in r.flags if f.id == "damp_first")
            self.assertEqual((f.severity, f.method), (level, "UBA Schimmelleitfaden, Tabelle 8"))
            self.assertIn((115, "Kap. 5, Tabelle 8"), [(x.page, x.section) for x in f.refs])

    def test_unknown_mould_size_is_asked_for(self):
        r = risk_agent.check(room(year_built=2001, defects=["Damp or mould"]), ["painting"])
        self.assertIn("How large the mould is (My building)", r.missing)
        self.assertEqual(next(f for f in r.flags if f.id == "damp_first").severity, "medium")

    def test_asbestos_by_year(self):
        def level(year):
            r = risk_agent.check(room(year_built=year), ["flooring"])
            f = next(f for f in r.flags if f.id == "asbestos_materials")
            return f.likelihood, f.severity
        self.assertEqual(level(1970), ("medium", "high"))
        self.assertEqual(level(None), ("low", "high"))
        self.assertEqual(level(1995), ("very low", "medium"))


class BridgeTwinFieldsTest(unittest.TestCase):
    """The bridge copies the twin details the Risk agent needs (made-up project, no real user data)."""

    def test_twin_fields_reach_the_request(self):
        from services.agent_bridge import risk_check, to_room_request
        project = {"project_name": "Bedroom", "description": "New laminate floor and fresh paint"}
        building = {"building_type": "Apartment", "year_built": "1968", "city": "Frankfurt am Main",
                    "ownership_role": "Owner"}
        answers = {"now_twin": {"now_floor_area": 14, "now_floor_covering": "Tiles",
                                "now_existing_defects": ["Damp or mould", "Noisy"]},
                   "dream_twin": {"dream_scope": ["Floor", "Walls"]}}
        req, _ = to_room_request(project, building, answers)
        self.assertEqual((req.year_built, req.floor_covering), (1968, "Tiles"))
        self.assertEqual(req.defects, ["Damp or mould", "Noisy"])
        self.assertIn("damp_first", ids(risk_check(req)))
        self.assertIsNone(req.mould_category)                       # size not answered

    def test_mould_size_answer_becomes_uba_category(self):
        from services.agent_bridge import to_room_request
        from services.questionnaire_service import get_static_nowtwin_questions
        options = next(q for q in get_static_nowtwin_questions() if q["id"] == "now_mould_size")["options"]
        project = {"project_name": "Bedroom", "description": "Fresh paint"}
        building = {"building_type": "Apartment", "year_built": "1968", "city": "Frankfurt am Main",
                    "ownership_role": "Owner"}
        got = []
        for answer in options:
            answers = {"now_twin": {"now_floor_area": 14, "now_existing_defects": ["Damp or mould"],
                                    "now_mould_size": answer}, "dream_twin": {"dream_scope": ["Walls"]}}
            got.append(to_room_request(project, building, answers)[0].mould_category)
        self.assertEqual(got, [1, 2, 3, None])                      # "Not sure" -> unknown

    def test_bad_year_becomes_unknown(self):
        from services.agent_bridge import _year
        self.assertIsNone(_year("unknown"))
        self.assertIsNone(_year(""))
        self.assertEqual(_year(1990), 1990)


if __name__ == "__main__":
    unittest.main()
