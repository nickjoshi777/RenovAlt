"""Offline tests for the Cost agent priced from published guide ranges (no network, no LLM).
Room data is made up, not real user data."""
import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ai_backend"))

from pipeline import cost_agent, schedule_agent                      # noqa: E402
from pipeline.schemas import RoomRequest                              # noqa: E402

CAT = cost_agent._catalog()
VAT = CAT["labour"]["vat"]


def room(**kw) -> RoomRequest:
    base = dict(building_type="Flat", building_age="New (1990 or later)", occupancy="Empty / vacant",
                tenure="Own", room_name="Bedroom", floor_area=14, query="New floor and paint the walls")
    base.update(kw)
    return RoomRequest(**base)


class CatalogSourcesTest(unittest.TestCase):
    def test_every_item_has_a_dated_source(self):
        for key, it in CAT["items"].items():
            with self.subTest(item=key):
                self.assertLess(0, it["price_min"])
                self.assertLessEqual(it["price_min"], it["price_max"])
                self.assertTrue(it["url"].startswith("https://"))
                self.assertRegex(it["accessed"], r"^\d{4}-\d{2}-\d{2}$")
                self.assertTrue(it["source"] and it["status"])
                self.assertIn("hours_min", it)          # still needed by the Schedule agent


class GuidePricingTest(unittest.TestCase):
    def test_line_is_quantity_times_guide_price_net(self):
        est = cost_agent.estimate(room(), items=["flooring"])
        line = next(l for l in est.lines if l.item == CAT["items"]["flooring"]["label"])
        it = CAT["items"]["flooring"]
        self.assertAlmostEqual(line.min_total, 14 * it["price_min"] / (1 + VAT), places=1)
        self.assertAlmostEqual(line.max_total, 14 * it["price_max"] / (1 + VAT), places=1)
        self.assertEqual(line.unit_price_min, it["price_min"])
        self.assertIn("aroundhome.de", line.source)
        self.assertEqual(line.url, it["url"])

    def test_single_item_gross_matches_guide_range_plus_setup(self):
        est = cost_agent.estimate(room(windows_count=2), items=["windows"])
        setup = est.lines[0]
        it = CAT["items"]["windows"]
        self.assertAlmostEqual(est.total_min, 2 * it["price_min"] + setup.min_total * (1 + VAT), delta=0.05)
        self.assertAlmostEqual(est.total_max, 2 * it["price_max"] + setup.max_total * (1 + VAT), delta=0.05)
        self.assertEqual(setup.source, "assumption")

    def test_economy_uses_geometric_middle_as_upper_price(self):
        std = cost_agent.estimate(room(), items=["bathroom"])
        eco = cost_agent.estimate(room(), items=["bathroom"], economy=True)
        it = CAT["items"]["bathroom"]
        line = eco.lines[1]
        self.assertAlmostEqual(line.unit_price_max, math.sqrt(it["price_min"] * it["price_max"]), places=1)
        self.assertEqual(line.min_total, std.lines[1].min_total)
        self.assertLess(eco.total_max, std.total_max)
        self.assertEqual(eco.tier, "economy")

    def test_unknown_work_is_not_priced(self):
        est = cost_agent.estimate(room(query="build a swimming pool"))
        self.assertEqual(est.lines, [])

    def test_schedule_still_gets_hours(self):
        est = cost_agent.estimate(room(), items=["flooring", "painting"])
        sch = schedule_agent.build(room(), ["flooring", "painting"], est)
        names = [p.name for p in sch.phases]
        self.assertTrue(any("loor" in n for n in names))
        self.assertGreaterEqual(sch.work_days_min, 1)


if __name__ == "__main__":
    unittest.main()
