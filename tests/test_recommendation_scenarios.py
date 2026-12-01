"""Scenario-level checks for whether preferences change the ranking sensibly."""
import unittest

from phone_recommender.recommender import SessionState, recommend


class TestRecommendationScenarios(unittest.TestCase):
    def _run(self, preferences, **constraints):
        state = SessionState(
            intake_complete=True,
            preferences=preferences,
            **constraints,
        )
        return recommend(state, top_k=3)

    def test_distinct_primary_preferences_can_change_top_recommendation(self):
        performance = self._run({"performance": 1.0})
        battery = self._run({"battery": 1.0})
        portability = self._run({"portability": 1.0})

        self.assertEqual(performance.status, "ready")
        self.assertEqual(battery.status, "ready")
        self.assertEqual(portability.status, "ready")
        self.assertNotEqual(performance.items[0].phone_slug, battery.items[0].phone_slug)
        self.assertNotEqual(battery.items[0].phone_slug, portability.items[0].phone_slug)

    def test_combined_preferences_expose_missing_feature_coverage(self):
        result = self._run({"performance": 1.0, "battery": 0.5})
        self.assertEqual(result.status, "ready")
        self.assertEqual(len(result.items), 3)
        # Fit is calculated only from available features; coverage separately
        # reports whether each candidate has the requested source data.
        self.assertTrue(all(0.0 <= item.data_coverage <= 1.0 for item in result.items))
        self.assertTrue(any(item.data_coverage < 1.0 for item in result.items))
        self.assertTrue(any("資料" in warning for warning in result.warnings))

    def test_brand_constraint_changes_candidate_pool(self):
        result = self._run({"battery": 1.0}, brand="Apple")
        self.assertEqual(result.status, "ready")
        self.assertGreater(result.filtered_count, 0)
        self.assertLess(result.filtered_count, result.candidate_count)

    def test_top_k_is_respected_for_multiple_scenarios(self):
        for prefs in (
            {"performance": 1.0},
            {"battery": 1.0, "portability": 0.5},
            {"display": 1.0, "performance": 0.5},
        ):
            with self.subTest(preferences=prefs):
                result = self._run(prefs)
                self.assertEqual(len(result.items), 3)
                self.assertEqual(
                    [item.score for item in result.items],
                    sorted((item.score for item in result.items), reverse=True),
                )


if __name__ == "__main__":
    unittest.main()
