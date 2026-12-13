"""Offline tests for the Basic / Standard / Premium package engine (no network, no LLM).
Room data is made up, not real user data."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ai_backend"))

from pipeline import cost_packages                                    # noqa: E402
from pipeline.schemas import PriceEstimate, RoomRequest               # noqa: E402

DATA = cost_packages._data()


def room(**kw) -> RoomRequest:
    base = dict(building_type="Flat", building_age="New (1990 or later)", occupancy="Empty / vacant",
                tenure="Own", room_name="Bedroom", floor_area=14, windows_count=1, query="New floor and paint the walls")
    base.update(kw)
    return RoomRequest(**base)


class DataIntegrityTest(unittest.TestCase):
    def test_every_reference_points_to_a_listed_source(self):
        srcs = DATA["sources"]
        for key, it in DATA["items"].items():
            for s in it["market"]["sources"]:
                self.assertIn(s, srcs, key)
            for name in ("basic", "standard", "premium"):
                pkg = it["packages"][name]
                self.assertTrue(pkg["spec"], f"{key}/{name}")
                for part in [*pkg.get("rows", []), *(pkg[k] for k in ("material", "labour") if k in pkg)]:
                    self.assertIn(part["source"], srcs, f"{key}/{name}")
                    self.assertLessEqual(part["min"], part["max"])
        for s in srcs.values():
            self.assertTrue(s["url"].startswith("https://"))

    def test_only_the_minimum_wage_is_official(self):
        official = [k for k, s in DATA["sources"].items() if s.get("official")]
        self.assertEqual(official, ["official_mindestlohn"])


class MathTest(unittest.TestCase):
    def test_equal_split(self):
        self.assertEqual(cost_packages.band(8, 14, 0), (8, 10))
        self.assertEqual(cost_packages.band(8, 14, 1), (10, 12))
        self.assertEqual(cost_packages.band(8, 14, 2), (12, 14))

    def test_weighted_mean(self):
        est = [PriceEstimate(method="band", min=100, max=200, weight=1, source="a"),
               PriceEstimate(method="bottom_up", min=40, max=80, weight=0.5, source="b")]
        lo, hi = cost_packages.weighted(est)
        self.assertAlmostEqual(lo, (100 + 20) / 1.5)
        self.assertAlmostEqual(hi, (200 + 40) / 1.5)


class PertTest(unittest.TestCase):
    def test_pert_formula(self):
        est = [PriceEstimate(method="band", min=8, max=14, weight=1, source="a"),
               PriceEstimate(method="published_row", min=10, max=12, weight=1, source="b")]
        m, e, sigma = cost_packages.pert(est, 8, 14)
        self.assertEqual(m, 11)                                  # middle of the published evidence
        self.assertAlmostEqual(e, (8 + 4 * 11 + 14) / 6)
        self.assertAlmostEqual(sigma, 1)                         # (14 - 8) / 6

    def test_band_only_uses_band_middle(self):
        est = [PriceEstimate(method="band", min=8, max=14, weight=1, source="a")]
        self.assertEqual(cost_packages.pert(est, 8, 14)[0], 11)

    def test_package_sigma_is_root_sum_square(self):
        ps = cost_packages.build(room(), ["painting", "flooring", "windows"])
        for p in ps.packages:
            rss = sum(l.sigma_net ** 2 for l in p.lines) ** 0.5 * 1.19
            self.assertAlmostEqual(p.sigma_total, rss, delta=0.1)
            self.assertAlmostEqual(p.likely_max - p.likely_min, 2 * p.sigma_total, delta=0.1)
            self.assertTrue(p.total_min <= p.likely_min <= p.expected_total <= p.likely_max <= p.total_max)
            self.assertLess(p.likely_max - p.likely_min, (p.total_max - p.total_min) / 2)


class PackagesTest(unittest.TestCase):
    def setUp(self):
        self.ps = cost_packages.build(room(), ["painting", "flooring", "windows", "kitchen"])

    def test_three_ordered_packages(self):
        names = [p.name for p in self.ps.packages]
        self.assertEqual(names, ["basic", "standard", "premium"])
        totals = [p.total_max for p in self.ps.packages]
        self.assertEqual(totals, sorted(totals))

    def test_line_arithmetic_and_vat(self):
        for p in self.ps.packages:
            for l in p.lines:
                self.assertAlmostEqual(l.labour_min + l.material_min, l.subtotal_min, delta=0.05)
                self.assertAlmostEqual(l.labour_max + l.material_max, l.subtotal_max, delta=0.05)
                self.assertAlmostEqual(l.subtotal_max, l.quantity * l.unit_price_max / 1.19, delta=0.5)
                self.assertTrue(l.sources)
            self.assertAlmostEqual(p.net_max, sum(l.subtotal_max for l in p.lines) + sum(e.max for e in p.extras), delta=0.1)
            self.assertAlmostEqual(p.total_max, p.net_max * 1.19, delta=0.1)

    def test_unit_price_stays_inside_published_estimates(self):
        for p in self.ps.packages:
            for l in p.lines:
                self.assertGreaterEqual(l.unit_price_min, min(e.min for e in l.estimates) - 0.01)
                self.assertLessEqual(l.unit_price_max, max(e.max for e in l.estimates) + 0.01)

    def test_unusual_benchmark_is_flagged(self):
        basic_kitchen = next(l for l in self.ps.packages[0].lines if l.key == "kitchen")
        self.assertTrue(any("below the equal-split band" in f for f in basic_kitchen.flags))

    def test_band_only_package_is_flagged_and_listed(self):
        standard_paint = next(l for l in self.ps.packages[1].lines if l.key == "painting")
        self.assertEqual(len(standard_paint.estimates), 1)
        self.assertTrue(any("market band only" in f for f in standard_paint.flags))
        self.assertTrue(any("standard: no published price" in u for u in self.ps.unverified))

    def test_assumptions_are_disclosed(self):
        text = " ".join(self.ps.unverified)
        self.assertIn("Hessen", text)
        self.assertIn("no historical accuracy data", text)

    def test_derived_item_has_low_confidence(self):
        ps = cost_packages.build(room(), ["lighting"])
        self.assertTrue(all(p.confidence == "low" for p in ps.packages))

    def test_contingency_for_old_occupied_building(self):
        ps = cost_packages.build(room(building_age="Old (before 1990)", occupancy="People living in it"), ["painting"])
        self.assertEqual(len(ps.packages[0].extras), 3)       # set-up + occupied + old building
        self.assertTrue(all("assumption" in e.basis for e in ps.packages[0].extras))

    def test_unknown_work_is_not_priced(self):
        ps = cost_packages.build(room(query="build a swimming pool"))
        self.assertTrue(all(not p.lines for p in ps.packages))
        self.assertIn("nothing was priced", ps.unverified[0])


if __name__ == "__main__":
    unittest.main()
