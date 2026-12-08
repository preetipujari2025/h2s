"""Unit tests for batch expiry intelligence.

Run from /backend with:  python -m unittest discover -s tests -v
"""

import unittest

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.generator import seed_database
from app.predictions.expiry import predict_expiry


class ExpiryPredictionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(bind=engine)
        cls.Session = sessionmaker(bind=engine)
        with cls.Session() as db:
            seed_database(db)
            cls.rows = predict_expiry(db)

    def rows_for(self, facility_name, medicine_name):
        return [
            row
            for row in self.rows
            if row.facility_name == facility_name
            and row.medicine_name == medicine_name
        ]

    def test_bowring_amoxicillin_will_expire_unused(self):
        rows = self.rows_for(
            "Bowring & Lady Curzon Hospital", "Amoxicillin 500 mg"
        )
        self.assertTrue(rows)
        self.assertTrue(
            all(row.status == "WILL_EXPIRE_UNUSED" for row in rows)
        )
        wasted = sum(row.expected_wastage_units for row in rows)
        self.assertAlmostEqual(wasted, 40.0, delta=2.0)

        actions = [row.recommended_action for row in rows]
        transfers = [
            action for action in actions if action.startswith("Transfer")
        ]
        self.assertTrue(transfers, actions)
        self.assertTrue(
            all("Victoria Hospital" in action for action in transfers),
            actions,
        )

    def test_st_johns_ceftriaxone_recommends_transfer_to_bowring(self):
        rows = [
            row
            for row in self.rows_for(
                "St. John's Medical College Hospital",
                "Ceftriaxone 1 g Injection",
            )
            if row.status == "WILL_EXPIRE_UNUSED"
        ]
        self.assertTrue(rows)
        self.assertTrue(
            any(
                row.recommended_action.startswith("Transfer")
                and "Bowring" in row.recommended_action
                for row in rows
            ),
            [row.recommended_action for row in rows],
        )

    def test_fast_moving_batch_is_safe(self):
        rows = self.rows_for(
            "St. John's Medical College Hospital", "ORS Powder"
        )
        self.assertTrue(rows)
        self.assertTrue(any(row.status == "SAFE" for row in rows))
        safe = [row for row in rows if row.status == "SAFE"]
        self.assertTrue(
            all(row.recommended_action == "Use first here" for row in safe)
        )


if __name__ == "__main__":
    unittest.main()
