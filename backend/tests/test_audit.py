"""Unit tests for the audit log endpoint.

Run from /backend with:  python -m unittest discover -s tests -v
"""

import unittest

from app import models
from app.main import list_audit_log
from app.predictions.procurement import (
    approve_purchase_order,
    procurement_recommendations,
)
from app.predictions.redistribution import (
    AUTHORISED_ROLE,
    approve_transfer,
    generate_transfers,
    reject_transfer,
)

try:
    from .support import SeededDatabaseTestCase
except ImportError:  # unittest discover -s tests
    from support import SeededDatabaseTestCase


class AuditLogEndpointTest(SeededDatabaseTestCase):
    def setUp(self):
        super().setUp()
        self.transfers = generate_transfers(self.db)
        self.facility_ids = {
            facility.name: facility.id
            for facility in self.db.query(models.Facility).all()
        }

    def entries(self, action=None, limit=50):
        return list_audit_log(action=action, limit=limit, db=self.db)

    def test_approved_transfer_has_a_plain_english_summary(self):
        transfer = next(
            item
            for item in self.transfers
            if item.from_facility.name.startswith("Bowring")
            and item.medicine.name == "Amoxicillin 500 mg"
        )
        approve_transfer(self.db, transfer.id, AUTHORISED_ROLE)

        entries = self.entries()
        self.assertEqual(len(entries), 1)
        entry = entries[0]
        self.assertEqual(entry["action"], "APPROVED")
        self.assertEqual(entry["actor"], AUTHORISED_ROLE)
        self.assertEqual(
            entry["summary"],
            "Approved transfer of {} Amoxicillin 500 mg from Bowring & Lady "
            "Curzon Hospital to Victoria Hospital".format(transfer.quantity),
        )
        self.assertEqual(entry["details"]["transfer_id"], transfer.id)
        self.assertEqual(
            entry["details"]["moved_units"], transfer.quantity
        )
        self.assertIsNotNone(entry["time"])

    def test_rejected_transfer_says_rejected(self):
        transfer = self.transfers[-1]
        reject_transfer(self.db, transfer.id, AUTHORISED_ROLE)
        entry = self.entries(action="rejected")[0]
        self.assertEqual(entry["action"], "REJECTED")
        self.assertTrue(entry["summary"].startswith("Rejected transfer of"))
        self.assertIn(transfer.medicine.name, entry["summary"])
        self.assertEqual(entry["details"]["moved_units"], 0)

    def test_purchase_order_summary_names_supplier_and_facility(self):
        recommendation = next(
            item
            for item in procurement_recommendations(self.db, persist=True)
            if item.recommended_quantity > 0
        )
        approve_purchase_order(
            self.db, recommendation.purchase_order_id, AUTHORISED_ROLE
        )
        entry = self.entries(action="PURCHASE_ORDER_APPROVED")[0]
        self.assertIn(recommendation.medicine_name, entry["summary"])
        self.assertIn(recommendation.supplier, entry["summary"])
        self.assertIn(recommendation.facility_name, entry["summary"])
        self.assertEqual(
            entry["details"]["quantity"], recommendation.recommended_quantity
        )

    def test_newest_first_filter_and_limit(self):
        approve_transfer(self.db, self.transfers[0].id, AUTHORISED_ROLE)
        reject_transfer(self.db, self.transfers[1].id, AUTHORISED_ROLE)

        entries = self.entries()
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0]["action"], "REJECTED")
        self.assertEqual(entries[1]["action"], "APPROVED")

        self.assertEqual(len(self.entries(limit=1)), 1)
        self.assertEqual(
            self.entries(action="APPROVED")[0]["action"], "APPROVED"
        )


if __name__ == "__main__":
    unittest.main()
