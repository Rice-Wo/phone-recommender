"""Focused acceptance tests for SmartPick Scoring Model v1.0."""
import unittest
from unittest.mock import patch

from phone_recommender.catalog.model import Phone
from phone_recommender.recommender import (
    PreferenceSignal,
    SessionState,
    PREFERENCE_LEVEL_WEIGHTS,
    recommend,
    weight_for_importance,
)


def phone(slug, name, *, performance=None, battery=None, weight=180.0, brand="Test"):
    return Phone(
        slug=slug,
        name=name,
        brand=brand,
        release_date=None,
        ram_gb=8,
        battery_mah=battery,
        weight_g=weight,
        os="Android",
        storage_options_gb=(),
        soc=None,
        display_resolution=None,
        display_type=None,
        display_size_inch=None,
        display_ppi=None,
        soc_score=None,
        normalized_soc_score=performance,
    )


class TestScoringModelV1(unittest.TestCase):
    def _recommend(self, catalog, preferences, **kwargs):
        state = SessionState(intake_complete=True, preferences=preferences, **kwargs)
        with patch("phone_recommender.recommender.engine.load_all", return_value=catalog):
            return recommend(state, top_k=10)

    def test_four_level_preference_weights(self):
        self.assertEqual(PREFERENCE_LEVEL_WEIGHTS, {
            "非常重要": 1.00,
            "重要": 0.75,
            "有點在意": 0.40,
            "不在意": 0.00,
        })
        self.assertEqual(weight_for_importance("重要"), 0.75)
        with self.assertRaises(ValueError):
            weight_for_importance("普通")

    def test_fit_uses_available_effective_weights_and_coverage_uses_raw_weights(self):
        catalog = [
            phone("p1", "Phone One", battery=3000),
            phone("p2", "Phone Two", battery=4000),
        ]
        result = self._recommend(catalog, {
            "battery": PreferenceSignal(weight=0.75, confidence=0.5),
            "camera": PreferenceSignal(weight=1.0, confidence=1.0),
        })
        by_slug = {item.phone_slug: item for item in result.items}
        self.assertEqual(by_slug["p1"].score, 0.0)
        self.assertEqual(by_slug["p2"].score, 100.0)
        self.assertAlmostEqual(by_slug["p1"].data_coverage, 0.75 / 1.75, places=3)
        self.assertAlmostEqual(by_slug["p2"].data_coverage, 0.75 / 1.75, places=3)

    def test_unconfirmed_inferred_preference_can_influence_by_confidence(self):
        catalog = [
            phone("a", "A Battery Strong", performance=0, battery=4000),
            phone("b", "B Performance Strong", performance=100, battery=2000),
        ]
        result = self._recommend(catalog, {
            "battery": PreferenceSignal(weight=1.0, confidence=1.0, confirmed=True),
            "performance": PreferenceSignal(weight=1.0, confidence=0.2, confirmed=False, source="llm_inference"),
        })
        self.assertEqual(result.items[0].phone_slug, "a")
        self.assertTrue(any("尚未經使用者確認" in c for c in result.items[0].caveats))

    def test_coverage_does_not_break_fit_score_ties(self):
        catalog = [
            phone("a", "A Missing Battery", performance=75, battery=None),
            phone("b", "B Complete Midpoint", performance=100, battery=3000),
            phone("c", "C Low", performance=0, battery=2000),
            phone("d", "D High", performance=75, battery=4000),
        ]
        result = self._recommend(catalog, {
            "performance": 1.0,
            "battery": 1.0,
        })
        # A and B both score 75. A sorts first alphabetically despite lower coverage.
        self.assertEqual(result.items[0].phone_slug, "d")
        self.assertEqual(result.items[1].phone_slug, "a")
        self.assertEqual(result.items[2].phone_slug, "b")
        self.assertEqual(result.items[1].score, result.items[2].score)
        self.assertLess(result.items[1].data_coverage, result.items[2].data_coverage)

    def test_zero_effective_weight_returns_needs_input(self):
        result = self._recommend(
            [phone("a", "A", battery=3000)],
            {"battery": PreferenceSignal(weight=1.0, confidence=0.0)},
        )
        self.assertEqual(result.status, "needs_input")
        self.assertEqual(result.items, ())

    def test_unknown_weight_is_supported_for_uncertain_signal(self):
        catalog = [
            phone("a", "A", battery=3000),
            phone("b", "B", battery=4000),
        ]
        result = self._recommend(catalog, {
            "battery": PreferenceSignal(weight=1.0),
            "camera": PreferenceSignal(weight=None, status="uncertain", confirmed=False),
        })
        self.assertEqual(result.status, "ready")
        self.assertTrue(any("尚不確定" in c for c in result.items[0].caveats))

    def test_only_unavailable_features_do_not_produce_fake_scores(self):
        catalog = [phone("a", "A", battery=3000)]
        result = self._recommend(catalog, {"camera": PreferenceSignal(weight=1.0)})
        self.assertEqual(result.status, "needs_input")
        self.assertEqual(result.items, ())


if __name__ == "__main__":
    unittest.main()
