"""Unit tests for the dashboard overview endpoint.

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
from app.main import get_dashboard_overview
from app.predictions.expiry import expiry_summary
from app.predictions.procurement import procurement_recommendations
from app.predictions.redistribution import generate_transfers
from app.predictions.stockout import predict_stockouts


class DashboardOverviewTest(unittest.TestCase):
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
            generate_transfers(db, today=cls.today)
            cls.overview = get_dashboard_overview(db=db)

    def test_shortage_counts_match_the_stockout_predictions(self):
        db = self.Session()
        try:
            predictions = predict_stockouts(db, today=self.today)
        finally:
            db.close()
        self.assertEqual(
            self.overview["critical_shortages"],
            sum(1 for item in predictions if item.risk_level == "CRITICAL"),
        )
        self.assertEqual(
            self.overview["high_shortages"],
            sum(1 for item in predictions if item.risk_level == "HIGH"),
        )
        self.assertGreater(self.overview["critical_shortages"], 0)

    def test_wastage_matches_the_expiry_summary(self):
        db = self.Session()
        try:
            summary = expiry_summary(db, today=self.today)
        finally:
            db.close()
        self.assertAlmostEqual(
            self.overview["expected_wastage_units"],
            summary["total_wastage_units"],
        )
        self.assertAlmostEqual(
            self.overview["expected_wastage_value"],
            summary["total_wastage_value"],
        )
        self.assertGreater(self.overview["expected_wastage_units"], 0)
        self.assertGreater(self.overview["expected_wastage_value"], 0)

    def test_pending_transfers_are_counted(self):
        db = self.Session()
        try:
            pending = (
                db.query(models.Transfer)
                .filter_by(status="PENDING_APPROVAL")
                .count()
            )
        finally:
            db.close()
        self.assertEqual(self.overview["pending_transfers"], pending)
        self.assertGreater(pending, 0)

    def test_procurement_numbers_match_the_recommendations(self):
        db = self.Session()
        try:
            orderable = [
                item
                for item in procurement_recommendations(db, today=self.today)
                if item.recommended_quantity > 0
            ]
        finally:
            db.close()
        self.assertEqual(
            self.overview["procurement_order_count"], len(orderable)
        )
        self.assertEqual(
            self.overview["urgent_procurement_orders"],
            sum(1 for item in orderable if item.urgency == "URGENT"),
        )
        self.assertAlmostEqual(
            self.overview["procurement_total_value"],
            round(sum(item.estimated_cost for item in orderable), 2),
        )
        self.assertGreater(self.overview["urgent_procurement_orders"], 0)

    def test_facility_and_medicine_counts(self):
        db = self.Session()
        try:
            facilities = db.query(models.Facility).count()
            medicines = db.query(models.Medicine).count()
        finally:
            db.close()
        self.assertEqual(self.overview["facilities"], facilities)
        self.assertEqual(self.overview["medicines"], medicines)
        self.assertEqual(facilities, 8)
        self.assertEqual(medicines, 25)


if __name__ == "__main__":
    unittest.main()
