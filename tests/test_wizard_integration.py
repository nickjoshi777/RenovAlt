import unittest
from services.validators import validate_german_plz, validate_section_dict
from services.project_service import create_project, update_project, get_project_by_id
from services.database import get_connection, init_database
from state import reset_wizard_state, load_project_into_wizard, init_session_state
import streamlit as st


class TestWizardIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        init_database()

    def setUp(self):
        # Initialize session state for testing
        init_session_state()

    def test_german_plz_validation(self):
        self.assertTrue(validate_german_plz("10115"))
        self.assertTrue(validate_german_plz("80331"))
        self.assertFalse(validate_german_plz("1234"))
        self.assertFalse(validate_german_plz("123456"))
        self.assertFalse(validate_german_plz("ABCDE"))
        self.assertFalse(validate_german_plz(""))

    def test_reset_wizard_state_zero_prefills(self):
        test_user = {"id": "test_uid_123", "email": "test@example.com", "full_name": "Test User"}
        reset_wizard_state(test_user)

        # User info is populated from logged-in account
        self.assertEqual(st.session_state.email, "test@example.com")
        self.assertEqual(st.session_state.user_full_name, "Test User")

        # All questionnaire / room fields MUST be blank (zero defaults)
        self.assertEqual(st.session_state.project_name, "")
        self.assertEqual(st.session_state.street_address, "")
        self.assertEqual(st.session_state.city, "")
        self.assertEqual(st.session_state.postal_code, "")
        self.assertIsNone(st.session_state.federal_state)
        self.assertIsNone(st.session_state.building_type)
        self.assertIsNone(st.session_state.ownership_role)
        self.assertEqual(st.session_state.room_name, "")
        self.assertIsNone(st.session_state.bedroom_usage)
        self.assertEqual(st.session_state.existing_floor, "")
        self.assertEqual(st.session_state.existing_walls, "")
        self.assertEqual(st.session_state.existing_window, "")
        self.assertEqual(st.session_state.target_style, "")
        self.assertEqual(st.session_state.must_keep_elements, [])

    def test_load_project_into_wizard(self):
        # Create a sample project record
        test_proj = {
            "id": "proj_test_uuid_456",
            "user_id": "user_789",
            "project_number": 2,
            "project_name": "Nordic Bedroom Retreat",
            "room_name": "Master Bedroom",
            "city": "Berlin",
            "postal_code": "10117",
            "description": "Soundproof acoustic renovation",
            "payload": {
                "project_record": {
                    "project_metadata": {
                        "project_name": "Nordic Bedroom Retreat",
                        "city": "Berlin",
                        "postal_code": "10117",
                        "federal_state": "Berlin",
                        "building_type": "Altbau (pre-1949)",
                        "ownership_role": "Owner-occupier (Eigentümer)",
                    },
                    "spatial_identification": {
                        "room_name": "Master Bedroom",
                        "bedroom_usage": "Master bedroom (Elternschlafzimmer)",
                    },
                    "now_twin_baseline": {
                        "existing_floor": "Old squeaky pine planks",
                        "existing_walls": "Raufaser wallpaper with hairline cracks",
                    },
                    "dream_twin_envisioned": {
                        "target_style": "Minimalist Scandinavian with natural oak",
                    },
                    "project_guardrails": {
                        "must_keep_elements": ["Historic stucco moulding"],
                    },
                }
            },
        }

        load_project_into_wizard(test_proj, edit_mode=False)

        self.assertEqual(st.session_state.active_project_id, "proj_test_uuid_456")
        self.assertEqual(st.session_state.project_name, "Nordic Bedroom Retreat")
        self.assertEqual(st.session_state.city, "Berlin")
        self.assertEqual(st.session_state.postal_code, "10117")
        self.assertEqual(st.session_state.federal_state, "Berlin")
        self.assertEqual(st.session_state.existing_floor, "Old squeaky pine planks")
        self.assertEqual(st.session_state.target_style, "Minimalist Scandinavian with natural oak")
        self.assertEqual(st.session_state.must_keep_elements, ["Historic stucco moulding"])
        self.assertFalse(st.session_state.is_edit_mode)


if __name__ == "__main__":
    unittest.main()
