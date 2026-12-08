"""Unit tests for procurement recommendations.

Run from /backend with:  python -m unittest discover -s tests -v
"""

import unittest
from datetime import date, datetime, timedelta
from math import ceil

from app import models
from app.predictions.procurement import (
    SOURCE_COVERED,
    SOURCE_SUPPLIER,
    approve_purchase_order,
    procurement_recommendations,
)
from app.predictions.redistribution import (
    AUTHORISED_ROLE,
    TransferConflict,
    TransferForbidden,
)

try:
    from .support import SeededDatabaseTestCase
except ImportError:  # unittest discover -s tests
    from support import SeededDatabaseTestCase


class ProcurementTest(SeededDatabaseTestCase):
    def setUp(self):
        super().setUp()
        self.facility_ids = {
            facility.name: facility.id
            for facility in self.db.query(models.Facility).all()
        }
        self.medicine_ids = {
            medicine.name: medicine.id
            for medicine in self.db.query(models.Medicine).all()
        }

    def recommendation(self, recommendations, facility_name, medicine_name):
        return next(
            item
            for item in recommendations
            if item.facility_id == self.facility_ids[facility_name]
            and item.medicine_id == self.medicine_ids[medicine_name]
        )

    def test_reorder_point_maths(self):
        recommendations = procurement_recommendations(self.db)
        item = self.recommendation(
            recommendations,
            "Anekal Rural Primary Health Centre",
            "Metformin 500 mg",
        )
        daily = item.daily_demand
        medicine = (
            self.db.query(models.Medicine)
            .filter_by(id=item.medicine_id)
            .one()
        )
        expected = daily * (medicine.supplier_lead_time_days + 7)
        self.assertAlmostEqual(item.reorder_point, round(expected, 2))
        self.assertGreater(item.recommended_quantity, 0)

    def test_fully_covered_shortage_recommends_no_order(self):
        victoria_id = self.facility_ids["Victoria Hospital"]
        amoxicillin_id = self.medicine_ids["Amoxicillin 500 mg"]
        batch = (
            self.db.query(models.InventoryBatch)
            .filter_by(
                facility_id=victoria_id, medicine_id=amoxicillin_id
            )
            .order_by(models.InventoryBatch.expiry_date)
            .first()
        )
        transfer = models.Transfer(
            from_facility_id=self.facility_ids[
                "Bowring & Lady Curzon Hospital"
            ],
            to_facility_id=victoria_id,
            medicine_id=amoxicillin_id,
            batch_id=batch.id,
            quantity=100,
            distance_km=4.84,
            eta_hours=2.2,
            priority="CRITICAL",
            reason="Test incoming transfer",
            status="PENDING_APPROVAL",
            created_at=datetime.utcnow(),
        )
        self.db.add(transfer)
        self.db.commit()

        recommendations = procurement_recommendations(self.db)
        item = self.recommendation(
            recommendations, "Victoria Hospital", "Amoxicillin 500 mg"
        )
        self.assertEqual(item.source, SOURCE_COVERED)
        self.assertEqual(item.recommended_quantity, 0)
        self.assertEqual(item.incoming_transfers, 100)

    def test_anekal_metformin_is_urgent_supplier_order(self):
        recommendations = procurement_recommendations(self.db)
        item = self.recommendation(
            recommendations,
            "Anekal Rural Primary Health Centre",
            "Metformin 500 mg",
        )
        self.assertEqual(item.source, SOURCE_SUPPLIER)
        self.assertEqual(item.incoming_transfers, 0)
        # Stock runs out before a delivery could arrive: order today.
        medicine = (
            self.db.query(models.Medicine)
            .filter_by(id=item.medicine_id)
            .one()
        )
        self.assertLess(
            item.days_until_stockout, medicine.supplier_lead_time_days
        )
        self.assertEqual(item.order_by_date, date.today())
        self.assertEqual(item.urgency, "URGENT")

    def test_reading_recommendations_creates_no_draft_orders(self):
        procurement_recommendations(self.db)
        self.assertEqual(
            self.db.query(models.PurchaseOrder).count(),
            0,
        )

        procurement_recommendations(self.db, persist=True)
        self.assertGreater(self.db.query(models.PurchaseOrder).count(), 0)

    def test_urgent_only_when_stock_runs_out_before_delivery(self):
        recommendations = procurement_recommendations(self.db)
        urgent = [
            item for item in recommendations if item.urgency == "URGENT"
        ]
        self.assertGreater(len(urgent), 0)
        today = date.today()
        for item in recommendations:
            medicine = (
                self.db.query(models.Medicine)
                .filter_by(id=item.medicine_id)
                .one()
            )
            last_sensible_order = today + timedelta(
                days=max(0, ceil(item.days_until_stockout))
            ) - timedelta(days=medicine.supplier_lead_time_days)
            covered = (
                item.recommended_quantity <= 0 and item.source == SOURCE_COVERED
            )
            expected = not covered and (
                last_sensible_order <= today
                or item.days_until_stockout < medicine.supplier_lead_time_days
            )
            self.assertEqual(
                item.urgency == "URGENT",
                expected,
                item,
            )

    def test_purchase_order_approval_needs_role_and_is_single_use(self):
        recommendations = procurement_recommendations(self.db, persist=True)
        item = self.recommendation(
            recommendations,
            "Anekal Rural Primary Health Centre",
            "Metformin 500 mg",
        )
        self.assertIsNotNone(item.purchase_order_id)

        with self.assertRaises(TransferForbidden):
            approve_purchase_order(
                self.db, item.purchase_order_id, "viewer"
            )

        order = approve_purchase_order(
            self.db, item.purchase_order_id, AUTHORISED_ROLE
        )
        self.assertEqual(order.status, "APPROVED")
        audit = (
            self.db.query(models.AuditLog)
            .filter_by(action="PURCHASE_ORDER_APPROVED")
            .all()
        )
        self.assertEqual(len(audit), 1)

        with self.assertRaises(TransferConflict):
            approve_purchase_order(
                self.db, item.purchase_order_id, AUTHORISED_ROLE
            )


if __name__ == "__main__":
    unittest.main()
