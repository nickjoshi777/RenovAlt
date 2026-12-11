# Tests: only questions related to the planned work are asked, and typed answers are understood
import unittest

from services.plan_service import budget_limit, build_offers
from services.question_relevance import detect_topics, shown_questions, split_scope, suggested_scope
from services.questionnaire_service import get_fallback_questionnaires


def _ids(twin, scope, **twin_data):
    data = get_fallback_questionnaires("Room")[twin]
    return {q["id"] for q in shown_questions(twin, {**data, **twin_data}, scope)}


class TestTopics(unittest.TestCase):
    def test_colours_are_not_heating_or_lighting(self):
        self.assertEqual(detect_topics("Warm white walls and a light oak parquet"), {"walls", "floor"})

    def test_underfloor_heating_is_not_a_floor(self):
        self.assertEqual(detect_topics("Underfloor heating"), {"heating"})
        self.assertEqual(detect_topics("Fußbodenheizung einbauen"), {"heating"})

    def test_scope_suggested_from_description(self):
        self.assertEqual(suggested_scope({}, "Bad", "Neue Fliesen und Fenster"), ["Floor", "Windows"])
        self.assertEqual(suggested_scope({}, "Guest room", "Make it nicer"), [])
        self.assertEqual(suggested_scope({"scope_options": ["Bathtub"]}, "Bad", "Fenster"), ["Bathtub"])

    def test_typed_scope(self):
        self.assertEqual(split_scope(["Floor", "repaint the ceiling", "Bathtub"]), (["Floor", "Walls & paint"], ["Bathtub"]))


class TestRelatedQuestions(unittest.TestCase):
    def test_windows_only(self):
        now = _ids("now_twin", ["Windows"])
        self.assertTrue({"now_window_glazing", "now_window_count", "now_window_age"} <= now)
        self.assertFalse({"now_floor_area", "now_floor_covering", "now_heating_system", "now_ceiling_height"} & now)
        self.assertFalse({"dream_flooring_choice", "dream_design_style"} & _ids("dream_twin", ["Windows"]))

    def test_problem_options_follow_the_scope(self):
        data = get_fallback_questionnaires("Room")["now_twin"]
        q = next(q for q in shown_questions("now_twin", data, ["Floor"]) if q["id"] == "now_existing_defects")
        self.assertIn("Uneven or creaky floor", q["options"])
        self.assertNotIn("Cracks in walls", q["options"])

    def test_removed_question_stays_away(self):
        self.assertNotIn("now_window_age", _ids("now_twin", ["Windows"], removed_ids=["now_window_age"]))

    def test_photo_question_cannot_be_removed(self):
        self.assertIn("now_photos_upload", _ids("now_twin", ["Windows"], removed_ids=["now_photos_upload"]))

    def test_ai_question_replaces_the_fallback_for_its_topic(self):
        data = get_fallback_questionnaires("Room")["now_twin"]
        data["questions"].append({"id": "now_ai_1", "question": "Which frames?", "type": "text",
                                  "topics": ["windows"], "is_ai_generated": True})
        ids = {q["id"] for q in shown_questions("now_twin", data, ["Windows", "Floor"])}
        self.assertIn("now_ai_1", ids)
        self.assertNotIn("now_window_age", ids)
        self.assertIn("now_subfloor_type", ids)
        self.assertNotIn("now_ai_1", {q["id"] for q in shown_questions("now_twin", data, ["Floor"])})


class TestTypedAnswersInOffers(unittest.TestCase):
    def test_budget(self):
        self.assertEqual(budget_limit("€5,000 – €10,000"), 10000)
        self.assertEqual(budget_limit("about 7.500 €"), 7500)
        self.assertEqual(budget_limit("8k"), 8000)
        self.assertIsNone(budget_limit("Over €20,000"))
        self.assertIsNone(budget_limit("Not sure yet"))

    def test_wishes_without_a_price_are_reported(self):
        result = build_offers({}, {"dream_scope": ["Floor", "Bathtub"], "dream_flooring_choice": "Cork"}, {}, "Room")
        self.assertEqual(result.work, ["Floor"])
        self.assertEqual(len(result.offers), 3)
        self.assertEqual(result.not_priced[0], "Bathtub")
        self.assertIn("Cork", result.not_priced[1])

    def test_offers_get_more_expensive(self):
        scope = ["Floor", "Walls & paint", "Windows", "Lighting", "Heating", "Storage"]
        costs = [o.cost_min for o in build_offers({}, {"dream_scope": scope}, {}, "Room").offers]
        self.assertEqual(costs, sorted(costs))


if __name__ == "__main__":
    unittest.main()
