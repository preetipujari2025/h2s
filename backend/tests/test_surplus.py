"""Unit tests for the surplus endpoint.

Run from /backend with:  python -m unittest discover -s tests -v
"""

import unittest
from datetime import date

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models
from app.database import Base
from app.generator import seed_database
from app.main import list_surplus_predictions
from app.predictions.expiry import predict_expiry
from app.predictions.redistribution import (
    DONOR_SAFETY_DAYS,
    delivery_hours,
    distance_km,
)


class SurplusEndpointTest(unittest.TestCase):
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
            cls.rows = list_surplus_predictions(
                facility_id=None, medicine_id=None, db=db
            )
            cls.facility_ids = {
                facility.name: facility.id
                for facility in db.query(models.Facility).all()
            }
            cls.medicine_ids = {
                medicine.name: medicine.id
                for medicine in db.query(models.Medicine).all()
            }

    def row_for(self, facility_name, medicine_name):
        return next(
            row
            for row in self.rows
            if row.facility_id == self.facility_ids[facility_name]
            and row.medicine_id == self.medicine_ids[medicine_name]
        )

    def test_pairs_are_above_the_safety_level_or_expiry_surplus(self):
        self.assertTrue(self.rows)
        for row in self.rows:
            self.assertTrue(
                row.surplus_units > 0 or row.units_expiring_unused > 0,
                row,
            )
            if row.surplus_units > 0:
                self.assertGreater(
                    row.days_of_cover, DONOR_SAFETY_DAYS, row
                )
                self.assertEqual(row.expiry_surplus, False)
            else:
                self.assertEqual(row.expiry_surplus, True, row)

    def test_surplus_units_are_units_above_45_days(self):
        for row in self.rows:
            expected = (
                row.stock
                - row.units_expiring_unused
                - row.daily_demand * DONOR_SAFETY_DAYS
            )
            self.assertAlmostEqual(
                row.surplus_units, max(0, round(expected)), delta=1
            )

    def test_sorted_by_largest_value_first(self):
        values = [
            row.surplus_value + row.expiry_value for row in self.rows
        ]
        self.assertEqual(values, sorted(values, reverse=True))

    def test_bowring_amoxicillin_is_an_expiry_surplus_for_victoria(self):
        row = self.row_for(
            "Bowring & Lady Curzon Hospital", "Amoxicillin 500 mg"
        )
        self.assertTrue(row.expiry_surplus)
        self.assertEqual(row.surplus_units, 0)
        self.assertAlmostEqual(row.units_expiring_unused, 40.0, delta=2.0)
        self.assertGreater(row.expiry_value, 0)
        self.assertEqual(row.recipient_facility_id, self.facility_ids["Victoria Hospital"])
        self.assertAlmostEqual(row.distance_km, 4.84, delta=0.4)
        self.assertGreater(row.eta_hours, 0)

    def test_expiring_units_match_the_expiry_prediction(self):
        db = self.Session()
        try:
            expected = {}
            for expiry_row in predict_expiry(db):
                if expiry_row.expected_wastage_units <= 0:
                    continue
                key = (expiry_row.facility_id, expiry_row.medicine_id)
                expected[key] = (
                    expected.get(key, 0.0)
                    + expiry_row.expected_wastage_units
                )
            for row in self.rows:
                key = (row.facility_id, row.medicine_id)
                self.assertAlmostEqual(
                    row.units_expiring_unused, round(expected.get(key, 0.0), 2)
                )
        finally:
            db.close()

    def test_recipient_distance_and_eta_come_from_the_donor_matcher(self):
        pair = next(row for row in self.rows if row.recipient_facility_id)
        db = self.Session()
        try:
            donor = db.query(models.Facility).filter_by(id=pair.facility_id).one()
            recipient = (
                db.query(models.Facility)
                .filter_by(id=pair.recipient_facility_id)
                .one()
            )
        finally:
            db.close()
        expected_distance = round(
            distance_km(
                donor.latitude,
                donor.longitude,
                recipient.latitude,
                recipient.longitude,
            ),
            2,
        )
        self.assertAlmostEqual(pair.distance_km, expected_distance)
        self.assertAlmostEqual(pair.eta_hours, delivery_hours(expected_distance))

    def test_filters(self):
        bowring_id = self.facility_ids["Bowring & Lady Curzon Hospital"]
        amoxicillin_id = self.medicine_ids["Amoxicillin 500 mg"]
        db = self.Session()
        try:
            by_facility = list_surplus_predictions(
                facility_id=bowring_id, medicine_id=None, db=db
            )
            by_pair = list_surplus_predictions(
                facility_id=bowring_id, medicine_id=amoxicillin_id, db=db
            )
        finally:
            db.close()
        self.assertTrue(by_facility)
        self.assertTrue(
            all(row.facility_id == bowring_id for row in by_facility)
        )
        self.assertEqual(len(by_pair), 1)
        self.assertEqual(by_pair[0].medicine_id, amoxicillin_id)


if __name__ == "__main__":
    unittest.main()
