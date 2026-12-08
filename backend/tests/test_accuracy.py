"""Tests for the four-window demand forecast backtest."""

import unittest

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import schemas
from app.database import Base
from app.generator import SCENARIO_PROFILES, seed_database
from app.main import app
from app.predictions.accuracy import (
    FORECASTS,
    HORIZON_DAYS,
    MAX_ADJUSTMENT_SHARE,
    TREND_SHRINK,
    WINDOW_DAYS,
    backtest_pairs,
    forecast_accuracy,
    forecast_demands,
)
from app.predictions.stockout import (
    exponential_trend,
    weighted_daily_demand,
)


class ForecastAccuracyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(bind=cls.engine)
        cls.Session = sessionmaker(bind=cls.engine)
        cls.db = cls.Session()
        seed_database(cls.db)
        cls.report = forecast_accuracy(cls.db)
        cls.rows = backtest_pairs(cls.db)

    @classmethod
    def tearDownClass(cls):
        cls.db.close()

    def test_uses_four_two_week_windows_trained_on_thirty_days(self):
        self.assertEqual(self.report["horizon_days"], HORIZON_DAYS)
        self.assertEqual(self.report["training_days"], WINDOW_DAYS)
        self.assertEqual(self.report["window_count"], 4)
        self.assertEqual(len(self.report["windows"]), 4)

    def test_windows_are_non_overlapping_and_go_back_from_latest_data(self):
        windows = self.report["windows"]
        self.assertEqual(
            windows[0]["holdout_end"], self.report["latest_data_day"]
        )
        for index, window in enumerate(windows):
            self.assertEqual(window["window"], index + 1)
            self.assertEqual(
                (window["holdout_end"] - window["holdout_start"]).days + 1,
                HORIZON_DAYS,
            )
            self.assertEqual(
                (window["training_end"] - window["training_start"]).days + 1,
                WINDOW_DAYS,
            )
            # Training sits immediately before its own holdout.
            self.assertEqual(
                (window["holdout_start"] - window["training_end"]).days, 1
            )
            if index:
                previous = windows[index - 1]
                self.assertEqual(
                    (previous["holdout_start"] - window["holdout_end"]).days,
                    1,
                )

    def test_weighted_forecast_is_the_stockout_module_demand(self):
        training = [
            3, 5, 4, 6, 7, 6, 8, 9, 7, 10,
            9, 11, 10, 12, 11, 13, 12, 14, 13, 15,
            14, 16, 15, 17, 16, 18, 17, 19, 18, 20,
        ]
        forecasts = forecast_demands(training)
        self.assertEqual(forecasts["weighted"], weighted_daily_demand(training))
        self.assertEqual(forecasts["baseline"], sum(training) / len(training))

    def test_damped_variant_shrinks_the_trend_and_caps_it(self):
        training = [10] * 29 + [100]
        forecasts = forecast_demands(training)
        level = forecasts["weighted"]
        adjustment = forecasts["weighted_trend"] - level
        expected = min(
            exponential_trend(training) * TREND_SHRINK * HORIZON_DAYS / 2.0,
            level * MAX_ADJUSTMENT_SHARE,
        )
        self.assertAlmostEqual(adjustment, expected, places=9)
        self.assertLessEqual(adjustment, level * MAX_ADJUSTMENT_SHARE + 1e-9)

    def test_flat_series_leaves_the_weighted_forecast_unchanged(self):
        forecasts = forecast_demands([4] * 30)
        self.assertAlmostEqual(forecasts["weighted"], 4.0, places=9)
        self.assertAlmostEqual(forecasts["baseline"], 4.0, places=9)
        self.assertAlmostEqual(forecasts["weighted_trend"], 4.0, places=6)

    def test_scores_are_percentages_and_shares_for_every_forecast(self):
        for key in FORECASTS:
            score = self.report[key]
            self.assertGreater(score["mape"], 0.0)
            self.assertGreaterEqual(score["within_20_share"], 0.0)
            self.assertLessEqual(score["within_20_share"], 1.0)

    def test_overall_scores_average_the_windows(self):
        for key in FORECASTS:
            expected = (
                sum(window[key]["mape"] for window in self.report["windows"])
                / len(self.report["windows"])
            )
            self.assertAlmostEqual(
                self.report[key]["mape"], expected, delta=0.02
            )
            expected_share = (
                sum(
                    window[key]["within_20_share"]
                    for window in self.report["windows"]
                )
                / len(self.report["windows"])
            )
            self.assertAlmostEqual(
                self.report[key]["within_20_share"], expected_share, delta=0.0001
            )

    def test_each_window_reports_all_three_forecasts(self):
        for window in self.report["windows"]:
            self.assertGreater(window["pairs"], 0)
            for key in FORECASTS:
                self.assertIn(key, window)
                self.assertIsInstance(window[key]["mape"], float)
            self.assertIn(window["best_forecast"], FORECASTS)
            lowest = min(window[key]["mape"] for key in FORECASTS)
            self.assertEqual(window[window["best_forecast"]]["mape"], lowest)

    def test_random_and_designed_groups_cover_every_pair_window(self):
        random_group = self.report["random_pairs"]
        designed_group = self.report["designed_pairs"]
        self.assertEqual(
            random_group["pairs"] + designed_group["pairs"], len(self.rows)
        )
        self.assertGreater(random_group["pairs"], 0)
        self.assertGreater(designed_group["pairs"], 0)
        self.assertLessEqual(
            designed_group["pairs"], len(SCENARIO_PROFILES) * 4
        )

    def test_best_forecast_flags_match_the_numbers(self):
        best = self.report["best_forecast"]
        self.assertIn(best, FORECASTS)
        self.assertEqual(
            self.report[best]["mape"],
            min(self.report[key]["mape"] for key in FORECASTS),
        )
        self.assertEqual(
            self.report["app_forecast_is_best"], best == "weighted"
        )
        self.assertEqual(
            self.report["experimental_clear_win"],
            self.report["experimental_clear_windows"] >= 3,
        )

    def test_verdict_is_one_sentence_naming_the_winner(self):
        verdict = self.report["verdict"]
        self.assertTrue(verdict.endswith("."))
        self.assertNotIn(". ", verdict)
        winner = self.report["best_forecast"]
        if winner == "weighted":
            self.assertIn("What the app uses", verdict)
        elif winner == "baseline":
            self.assertIn("plain", verdict)
        else:
            self.assertIn("damped-trend", verdict)
        self.assertIn(
            f"{self.report[winner]['mape']:.1f}%", verdict
        )

    def test_steady_pair_tracks_the_hidden_average(self):
        # Ibuprofen at Victoria runs at exactly 1/day through the newest
        # window, so its hidden average is 1.0 and both simple forecasts land
        # close to it (the older training days sit a little lower).
        pair = next(
            row
            for row in self.rows
            if row["window"] == 1
            and row["facility_name"] == "Victoria Hospital"
            and row["medicine_name"] == "Ibuprofen 400 mg"
        )
        self.assertTrue(pair["designed"])
        self.assertAlmostEqual(pair["actual"], 1.0, delta=0.001)
        self.assertGreater(pair["weighted"], 0.7)
        self.assertLess(pair["weighted"], 1.05)
        self.assertLess(pair["weighted_error"], 25.0)
        self.assertLess(pair["baseline_error"], 25.0)

    def test_note_explains_that_designed_pairs_are_unfair(self):
        note = self.report["designed_note"]
        self.assertIn("not a fair accuracy test", note)
        self.assertEqual(note.count("."), 1)

    def test_endpoint_is_wired_to_the_report(self):
        routes = {route.path: route for route in app.routes}
        route = routes["/api/predictions/accuracy"]
        self.assertEqual(route.response_model, schemas.ForecastAccuracyOut)
        body = schemas.ForecastAccuracyOut(**self.report)
        self.assertEqual(body.horizon_days, 14)
        self.assertEqual(len(body.windows), 4)
        self.assertEqual(
            body.random_pairs.pairs + body.designed_pairs.pairs, len(self.rows)
        )
        self.assertTrue(body.verdict)


if __name__ == "__main__":
    unittest.main()
