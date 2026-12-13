# Tests: catalogue texts shown on Renovation plan (offer names, materials, work) have German versions
import unittest
from unittest import mock

from services import i18n
from services.building_service import BUILDING_TYPES, FIELDS, LISTED_OPTIONS, OWNERSHIP_ROLES
from services.plan_service import build_offers, display_texts


class TestPlanGerman(unittest.TestCase):
    def test_catalogue_texts_have_german(self):
        german = i18n._german()
        shown = display_texts() + [label for _, label in FIELDS] + BUILDING_TYPES + LISTED_OPTIONS + OWNERSHIP_ROLES
        self.assertEqual([x for x in shown if x not in german], [])

    def test_offers_in_german_keep_english_data(self):
        scope = ["Floor", "Walls & paint", "Windows", "Lighting", "Heating", "Storage"]
        with mock.patch.object(i18n, "current", lambda: "de"):
            offers = build_offers({}, {"dream_scope": scope}, {}, "Room")
            first = offers.offers[0]
            self.assertEqual(first.name, "Budget")          # data stays English (image prompt, comparisons)
            self.assertEqual(offers.offers[1].shown_name, "Ausgewogen")
            floor = next(m for m in first.measures if m.key == "flooring")
            self.assertEqual((floor.name, floor.shown_name), ("Floor", "Boden"))
            self.assertIn("Verschnitt", floor.quantity)
            self.assertIn("Arbeitskosten", " ".join(offers.tax_notes()))


if __name__ == "__main__":
    unittest.main()
