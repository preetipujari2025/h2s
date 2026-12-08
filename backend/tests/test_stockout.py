"""Unit tests for the stockout prediction module.

Run from /backend with:  python -m unittest discover -s tests -v
"""

import unittest
from statistics import mean, pstdev

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.generator import seed_database
from app.predictions.stockout import (
    _confidence_raw,
    confidence_score,
    predict_stockouts,
)


class StockoutPredictionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(bind=cls.engine)
        cls.Session = sessionmaker(bind=cls.engine)
        with cls.Session() as db:
            seed_database(db)
            cls.predictions = predict_stockouts(db)

    def find(self, facility_name):
        matches = [
            prediction
            for prediction in self.predictions
            if prediction.facility_name == facility_name
            and prediction.medicine_name == "Amoxicillin 500 mg"
        ]
        self.assertTrue(matches, "no prediction for " + facility_name)
        return matches[0]

    def test_victoria_amoxicillin_is_critical_in_about_four_days(self):
        prediction = self.find("Victoria Hospital")
        self.assertEqual(prediction.risk_level, "CRITICAL")
        self.assertIsNotNone(prediction.days_until_stockout)
        self.assertGreaterEqual(prediction.days_until_stockout, 3.0)
        self.assertLessEqual(prediction.days_until_stockout, 4.6)
        self.assertTrue(prediction.will_run_out_before_replenishment)

    def test_confidence_score_matches_population_standard_deviation(self):
        series = {
            "flat": [12] * 14,
            "rising": [2, 4, 6, 8, 10, 12, 14, 16, 18, 20, 22, 24, 26, 28],
            "noisy": [3, 18, 5, 21, 2, 17, 9, 24, 1, 14, 7, 19, 4, 11],
        }
        for name, values in series.items():
            expected = max(
                0.05,
                min(1.0, 1.0 - (pstdev(values) / mean(values)) / 2.0),
            )
            self.assertAlmostEqual(
                _confidence_raw(values), expected, places=6, msg=name
            )
            self.assertEqual(confidence_score(values), round(expected, 2), msg=name)

        # All-zero demand has no meaningful mean; it keeps its fixed low score.
        self.assertEqual(confidence_score([0] * 14), 0.1)

    def test_st_johns_amoxicillin_is_low_risk(self):
        prediction = self.find("St. John's Medical College Hospital")
        self.assertEqual(prediction.risk_level, "LOW")
        self.assertIsNotNone(prediction.days_until_stockout)
        self.assertGreater(prediction.days_until_stockout, 20)
        self.assertFalse(prediction.will_run_out_before_replenishment)


if __name__ == "__main__":
    unittest.main()
