# Test Suite for Layer 4 Deterministic Engine (SRS Chapter 12 & Member 6 Benchmarks)
"""
Automated unit tests verifying:
- AC-03: Compliance Accuracy (GModG Annex 7, HBO § 63, HDSchG § 9)
- AC-04: Financial Precision (100% agreement on €1 tolerance with Section 4 Bathroom Benchmark)
- Zero-Math LLM Rule (Deterministic pure python output)
- FR-CALC: Quantity surveying & geometry (WoFlV § 3, DIN 277-1, VOB/C Übermessungsregel)
- FR-ENE: Building physics & U-value calculation (DIN EN ISO 6946)
- FR-FUN & FR-TAX: Federal subsidies & tax deductions (BEG EM, § 35c, § 35a, Kumulierungsverbot)
"""

import sys
import os
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from services.deterministic_engine import (
    calculate_floor_area,
    calculate_gross_wall_area,
    calculate_net_wall_area,
    calculate_flooring_order_quantity,
    calculate_skirting_length,
    calculate_paint_volume,
    calculate_cost_range,
    calculate_multilayer_u_value,
    calculate_required_insulation_thickness,
    calculate_transmission_heat_loss_reduction,
    check_gmodg_compliance,
    check_state_permit_requirement,
    calculate_beg_em_grant,
    calculate_tax_credit_35c,
    calculate_craftsman_labor_tax_credit_35a,
    compute_renovation_plan,
)
from models.schemas import OpeningDTO, LayerDTO


class TestWorkedBathroomBenchmark(unittest.TestCase):
    """
    Tests the authoritative Section 4 worked bathroom benchmark from the Engineering Guide.
    Parameters: Bathroom 3.0m x 2.5m x 2.5m in Hesse, built 1980 (46 yrs), owner-occupied.
    Measures: (1) Hexagonal floor tiles; (2) High-efficiency triple-glazed window (Uw = 0.90 W/m²K, 1.2m²).
    """

    def test_section_4_worked_bathroom_benchmark(self):
        # 1. Floor Geometry & Quantities
        af = calculate_floor_area(3.0, 2.5)
        self.assertEqual(af, 7.50, "Floor area A_F must be exactly 7.50 m²")

        exact_demand, order_qty = calculate_flooring_order_quantity(af, "hexagonal", box_size_m2=1.0)
        self.assertEqual(exact_demand, 8.625, "Hexagon tiling demand with 15% waste must be 8.625 m²")
        self.assertEqual(order_qty, 9.00, "Rounded order quantity must be 9.00 m² in whole 1.0 m² boxes")

        # Tiling Cost Range (€100–€160/m² with 60% labor share)
        tile_cost = calculate_cost_range(exact_demand, 100.0, 160.0, fixed_items=0.0, labor_share=0.60)
        self.assertEqual(tile_cost.min_total, 862.50)
        self.assertEqual(tile_cost.max_total, 1380.00)
        self.assertEqual(tile_cost.min_labor, 517.50)
        self.assertEqual(tile_cost.max_labor, 828.00)

        # § 35a Craftsman Labor Tax Credit (20% of labor)
        tiler_tax = calculate_craftsman_labor_tax_credit_35a(tile_cost.min_labor, tile_cost.max_labor)
        self.assertEqual(tiler_tax.credit_eur_min, 103.50)
        self.assertEqual(tiler_tax.credit_eur_max, 165.60)

        # 2. High-Efficiency Window (1.20 m², Uw = 0.90 W/(m²K))
        win_area = 1.20
        win_u = 0.90
        win_cost = calculate_cost_range(win_area, 600.0, 900.0, fixed_items=0.0, labor_share=0.50)
        self.assertEqual(win_cost.min_total, 720.00)
        self.assertEqual(win_cost.max_total, 1080.00)

        # GModG Annex 7 Compliance: 0.90 <= 1.30 -> PASS
        gmodg = check_gmodg_compliance("window", win_u)
        self.assertTrue(gmodg.is_compliant)
        self.assertEqual(gmodg.statutory_limit, 1.30)

        # BEG EM Funding: 0.90 <= 0.95 -> QUALIFIES for 15% BAFA cash grant
        beg = calculate_beg_em_grant("window", win_u, win_cost.min_total, win_cost.max_total)
        self.assertTrue(beg.is_eligible)
        self.assertEqual(beg.grant_eur_min, 108.00)
        self.assertEqual(beg.grant_eur_max, 162.00)

        # § 35c EStG Alternative: 20% over 3 years (7%/7%/6%)
        tax35c = calculate_tax_credit_35c(win_cost.min_total, win_cost.max_total, building_age_years=46, is_owner_occupied=True)
        self.assertTrue(tax35c.is_eligible)
        self.assertEqual(tax35c.total_credit_min, 144.00)
        self.assertEqual(tax35c.total_credit_max, 216.00)
        self.assertEqual(tax35c.year_1_eur_min, 50.40)
        self.assertEqual(tax35c.year_2_eur_min, 50.40)
        self.assertEqual(tax35c.year_3_eur_min, 43.20)

        # Total Investment Span
        tot_min = tile_cost.min_total + win_cost.min_total
        tot_max = tile_cost.max_total + win_cost.max_total
        self.assertEqual(tot_min, 1582.50)
        self.assertEqual(tot_max, 2460.00)


class TestVOBCOvermeasuringRule(unittest.TestCase):
    """
    Tests VOB/C DIN 18352 & 18363 Übermessungsregel:
    Openings smaller than 0.5 m² must NOT be deducted from gross wall area.
    """

    def test_overmeasuring_deductions(self):
        gross_wall = calculate_gross_wall_area(4.0, 3.0, 2.5)  # 2 * (4 + 3) * 2.5 = 35.0 m²
        self.assertEqual(gross_wall, 35.0)

        openings = [
            OpeningDTO(name="Standard Door", width_m=0.9, height_m=2.0),     # 1.80 m² (>= 0.5 -> DEDUCTED)
            OpeningDTO(name="Small Vent Window", width_m=0.5, height_m=0.6), # 0.30 m² (< 0.5 -> RETAINED per VOB/C)
            OpeningDTO(name="Utility Access", width_m=0.4, height_m=0.4),    # 0.16 m² (< 0.5 -> RETAINED per VOB/C)
        ]

        net_area, deducted, ignored = calculate_net_wall_area(gross_wall, openings)
        self.assertEqual(deducted, 1.80, "Only opening >= 0.5 m² should be deducted")
        self.assertEqual(ignored, 2, "Two openings < 0.5 m² should be ignored")
        self.assertEqual(net_area, 33.20, "35.0 - 1.80 = 33.20 m²")


class TestBuildingPhysics(unittest.TestCase):
    """Tests DIN EN ISO 6946 multilayer U-value and insulation thickness calculations."""

    def test_multilayer_u_value(self):
        # Wall: 24cm solid brick (lambda=0.70) + 12cm insulation (lambda=0.035) + 1.5cm plaster (lambda=0.80)
        layers = [
            LayerDTO(material_name="Solid Brick", thickness_m=0.24, thermal_conductivity=0.70),
            LayerDTO(material_name="EPS Insulation", thickness_m=0.12, thermal_conductivity=0.035),
            LayerDTO(material_name="Interior Plaster", thickness_m=0.015, thermal_conductivity=0.80),
        ]
        u_val = calculate_multilayer_u_value(layers, R_si=0.13, R_se=0.04)
        # R_layers = 0.24/0.70 (0.3428) + 0.12/0.035 (3.4285) + 0.015/0.80 (0.01875) = 3.790
        # R_total = 0.13 + 3.790 + 0.04 = 3.960 -> U = 1 / 3.960 = 0.252 W/(m²K)
        self.assertAlmostEqual(u_val, 0.252, places=2)


class TestKumulierungsverbot(unittest.TestCase):
    """Tests statutory double-dipping ban under EStG § 35c Abs. 3 & BEG EM § 8.6."""

    def test_kumulierungsverbot_blocking(self):
        result = calculate_tax_credit_35c(
            eligible_costs_min=5000.0,
            eligible_costs_max=10000.0,
            building_age_years=25,
            is_owner_occupied=True,
            already_claimed_beg=True,
        )
        self.assertFalse(result.is_eligible, "§ 35c must be blocked if BEG was already claimed")
        self.assertTrue(result.kumulierungsverbot_blocked)


if __name__ == "__main__":
    unittest.main()
