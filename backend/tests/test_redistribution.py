"""Unit tests for redistribution donor matching.

Run from /backend with:  python -m unittest discover -s tests -v
"""

import unittest
from datetime import date, timedelta
from types import SimpleNamespace

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models
from app.database import Base
from app.generator import seed_database
from app.predictions.redistribution import (
    HANDLING_HOURS,
    evaluate_donors,
)
from app.predictions.stockout import StockoutPrediction, predict_stockouts


def _prediction(
    facility_id,
    facility_name,
    stock,
    daily,
    days,
    risk,
    medicine_id=1,
    medicine_name="Test Medicine",
):
    return StockoutPrediction(
        facility_id=facility_id,
        facility_name=facility_name,
        facility_type="Hospital",
        medicine_id=medicine_id,
        medicine_name=medicine_name,
        current_stock=stock,
        daily_demand=daily,
        trend_per_day=0.0,
        days_until_stockout=days,
        risk_level=risk,
        confidence=0.9,
        lead_time_days=5,
        will_run_out_before_replenishment=days < 5,
    )


class SeededRedistributionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(bind=engine)
        cls.Session = sessionmaker(bind=engine)
        cls.today = date.today()
        with cls.Session() as db:
            seed_database(db)
            cls.predictions = predict_stockouts(db, today=cls.today)
            cls.facilities = {
                facility.id: facility
                for facility in db.query(models.Facility).all()
            }
            cls.facility_ids = {
                facility.name: facility.id
                for facility in cls.facilities.values()
            }
            cls.medicine_ids = {
                medicine.name: medicine.id
                for medicine in db.query(models.Medicine).all()
            }
            cls.batches = {}
            for batch in db.query(models.InventoryBatch).all():
                cls.batches.setdefault(
                    (batch.facility_id, batch.medicine_id), []
                ).append(batch)
        cls.by_pair = {
            (prediction.facility_id, prediction.medicine_id): prediction
            for prediction in cls.predictions
        }

    def prediction(self, facility_name, medicine_name):
        pair = (
            self.facility_ids[facility_name],
            self.medicine_ids[medicine_name],
        )
        return self.by_pair[pair]

    def test_bowring_ceftriaxone_matches_st_johns_at_about_7_4_km(self):
        shortage = self.prediction(
            "Bowring & Lady Curzon Hospital", "Ceftriaxone 1 g Injection"
        )
        decision = evaluate_donors(
            shortage,
            self.predictions,
            self.facilities,
            self.batches,
            self.today,
        )
        self.assertIsNotNone(decision.donor)
        self.assertEqual(
            decision.donor.facility_name,
            "St. John's Medical College Hospital",
        )
        self.assertAlmostEqual(decision.donor.distance_km, 7.4, delta=0.3)

    def test_anekal_metformin_declined_because_surplus_is_too_far(self):
        shortage = self.prediction(
            "Anekal Rural Primary Health Centre", "Metformin 500 mg"
        )
        decision = evaluate_donors(
            shortage,
            self.predictions,
            self.facilities,
            self.batches,
            self.today,
        )
        self.assertIsNone(decision.donor)
        too_far = [
            decline
            for decline in decision.declines
            if decline.reason == "too_far"
        ]
        self.assertTrue(too_far)
        nearest = min(too_far, key=lambda decline: decline.distance_km)
        self.assertAlmostEqual(nearest.distance_km, 26.0, delta=0.2)


class DonorDistanceTest(unittest.TestCase):
    def test_donor_three_km_away_is_accepted(self):
        today = date.today()
        facilities = {
            1: SimpleNamespace(
                id=1,
                name="Shortage Hospital",
                latitude=12.9000,
                longitude=77.6000,
            ),
            2: SimpleNamespace(
                id=2,
                name="Nearby Hospital",
                latitude=12.9000 + 3 / 111.0,
                longitude=77.6000,
            ),
        }
        shortage = _prediction(1, "Shortage Hospital", 5, 1.0, 5.0, "CRITICAL")
        donor = _prediction(2, "Nearby Hospital", 80, 1.0, 80.0, "LOW")
        batches = {
            (2, 1): [
                SimpleNamespace(
                    quantity=80, expiry_date=today + timedelta(days=30)
                )
            ]
        }

        decision = evaluate_donors(
            shortage, [shortage, donor], facilities, batches, today
        )

        self.assertIsNotNone(decision.donor)
        self.assertEqual(decision.donor.facility_name, "Nearby Hospital")
        self.assertAlmostEqual(decision.donor.distance_km, 3.0, delta=0.1)
        self.assertGreater(decision.donor.transit_hours, HANDLING_HOURS)


if __name__ == "__main__":
    unittest.main()
