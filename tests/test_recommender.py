import unittest
from dataclasses import replace

from phone_recommender.catalog import load_all
from phone_recommender.recommender import (
    PreferenceSignal, SessionState, build_preferences, filter_by_budget,
    filter_by_storage, merge_preferences, recommend, score_camera_preference,
)


class TestRecommender(unittest.TestCase):
    def test_does_not_recommend_before_user_finishes_intake(self):
        result = recommend(SessionState(), top_k=3)
        self.assertTrue(result.needs_input)
        self.assertEqual(result.items, ())
        self.assertEqual(result.status, "needs_input")

    def test_both_modes_use_same_state_contract(self):
        for mode in ("structured", "conversational"):
            state = SessionState(
                interaction_mode=mode,
                intake_complete=True,
                preferences={"battery": PreferenceSignal(weight=1.0, source=mode)},
            )
            result = recommend(state, top_k=3)
            self.assertEqual(result.status, "ready")
            self.assertEqual(len(result.items), 3)

    def test_returns_top_three_after_intake_complete(self):
        state = SessionState(
            intake_complete=True,
            preferences={"battery": 1.0, "performance": 0.8},
        )
        result = recommend(state, top_k=3)
        self.assertEqual(len(result.items), 3)
        self.assertEqual(result.candidate_count, 412)
        self.assertGreaterEqual(result.items[0].score, result.items[-1].score)

    def test_known_hard_constraints_are_respected(self):
        state = SessionState(
            intake_complete=True, brand="Apple", min_ram_gb=4,
            max_weight_g=250, preferences={"battery": 1.0},
        )
        result = recommend(state, top_k=10)
        catalog = {p.slug: p for p in load_all()}
        self.assertTrue(all(catalog[item.phone_slug].brand.casefold() == "apple" for item in result.items))
        self.assertGreaterEqual(result.filtered_count, len(result.items))

    def test_budget_is_blocked_when_official_msrp_missing(self):
        state = SessionState(
            intake_complete=True, budget_max_twd=20000,
            preferences={"battery": 1.0},
        )
        result = recommend(state)
        self.assertEqual(result.status, "blocked")
        self.assertEqual(result.items, ())
        self.assertTrue(any("預算" in item for item in result.unverified_constraints))

    def test_storage_is_blocked_when_storage_missing(self):
        state = SessionState(
            intake_complete=True, min_storage_gb=256,
            preferences={"battery": 1.0},
        )
        result = recommend(state)
        self.assertEqual(result.status, "blocked")
        self.assertEqual(result.items, ())
        self.assertTrue(any("儲存容量" in item for item in result.unverified_constraints))

    def test_allow_unverified_constraints_returns_provisional_shortlist(self):
        state = SessionState(
            intake_complete=True, min_storage_gb=256,
            preferences={"battery": 1.0},
        )
        result = recommend(state, allow_unverified_constraints=True)
        self.assertEqual(result.status, "provisional")
        self.assertTrue(result.items)
        self.assertTrue(result.warnings)

    def test_uncertain_is_not_treated_as_zero_or_indifferent(self):
        state = SessionState(
            intake_complete=True,
            preferences={
                "battery": PreferenceSignal(weight=1.0),
                "camera": PreferenceSignal(status="uncertain", confirmed=False),
            },
        )
        result = recommend(state, top_k=1)
        self.assertEqual(result.status, "ready")
        self.assertTrue(any("尚不確定" in c for c in result.items[0].caveats))

    def test_build_and_merge_preferences(self):
        initial = build_preferences("performance", "battery")
        merged = merge_preferences(initial, {"portability": PreferenceSignal(0.7, 0.8, source="dialogue")})
        self.assertEqual(merged["performance"].weight, 1.0)
        self.assertEqual(merged["battery"].weight, 0.5)
        self.assertAlmostEqual(merged["portability"].confidence, 0.8)

    def test_future_functions_report_unavailable_instead_of_guessing(self):
        phone = load_all()[0]
        self.assertIsNone(filter_by_budget(phone, 20000).passed)
        self.assertIsNone(filter_by_storage(phone, 256).passed)
        score, message = score_camera_preference(phone)
        self.assertIsNone(score)
        self.assertIn("尚無相機", message)

    def test_invalid_top_k(self):
        with self.assertRaises(ValueError):
            recommend(SessionState(), top_k=0)

    def test_empty_preferences_after_finish_requests_more_input(self):
        result = recommend(SessionState(intake_complete=True))
        self.assertTrue(result.needs_input)
        self.assertEqual(result.status, "needs_input")


if __name__ == "__main__":
    unittest.main()
