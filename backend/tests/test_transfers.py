"""Unit tests for the redistribution transfer engine.

Run from /backend with:  python -m unittest discover -s tests -v
"""

import unittest

from sqlalchemy import func

from app import models
from app.predictions.redistribution import (
    AUTHORISED_ROLE,
    TransferConflict,
    TransferForbidden,
    approve_transfer,
    generate_transfers,
)
from app.predictions.stockout import predict_stockouts

try:
    from .support import SeededDatabaseTestCase
except ImportError:  # unittest discover -s tests
    from support import SeededDatabaseTestCase


class TransferEngineTest(SeededDatabaseTestCase):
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

    def stock(self, facility_id, medicine_id):
        return (
            self.db.query(
                func.coalesce(func.sum(models.InventoryBatch.quantity), 0)
            )
            .filter(
                models.InventoryBatch.facility_id == facility_id,
                models.InventoryBatch.medicine_id == medicine_id,
            )
            .scalar()
        )

    def prediction(self, facility_name, medicine_name):
        return next(
            prediction
            for prediction in predict_stockouts(self.db)
            if prediction.facility_id == self.facility_ids[facility_name]
            and prediction.medicine_id == self.medicine_ids[medicine_name]
        )

    def test_no_donor_stock_is_double_promised(self):
        transfers = generate_transfers(self.db)
        self.assertTrue(transfers)

        promised = {}
        for transfer in transfers:
            promised[transfer.batch_id] = (
                promised.get(transfer.batch_id, 0) + transfer.quantity
            )
        for batch_id, quantity in promised.items():
            batch = (
                self.db.query(models.InventoryBatch)
                .filter_by(id=batch_id)
                .one()
            )
            self.assertLessEqual(quantity, batch.quantity)

        # Two insulin shortages share the nearest surplus donor.
        insulin_id = self.medicine_ids["Insulin (Regular) 100 IU"]
        victoria_id = self.facility_ids["Victoria Hospital"]
        st_johns_id = self.facility_ids[
            "St. John's Medical College Hospital"
        ]
        insulin = [
            transfer
            for transfer in transfers
            if transfer.medicine_id == insulin_id
        ]
        self.assertEqual(len(insulin), 2)
        self.assertEqual(
            {transfer.to_facility_id for transfer in insulin},
            {victoria_id, st_johns_id},
        )
        self.assertEqual(
            len({transfer.from_facility_id for transfer in insulin}), 1
        )
        self.assertTrue(all(item.quantity > 0 for item in insulin))

    def test_approve_moves_stock(self):
        transfer = generate_transfers(self.db)[0]
        donor_before = self.stock(transfer.from_facility_id, transfer.medicine_id)
        recipient_before = self.stock(
            transfer.to_facility_id, transfer.medicine_id
        )
        quantity = transfer.quantity

        approve_transfer(self.db, transfer.id, AUTHORISED_ROLE)

        self.assertEqual(
            self.stock(transfer.from_facility_id, transfer.medicine_id),
            donor_before - quantity,
        )
        self.assertEqual(
            self.stock(transfer.to_facility_id, transfer.medicine_id),
            recipient_before + quantity,
        )
        self.assertEqual(transfer.status, "APPROVED")

        audit = (
            self.db.query(models.AuditLog)
            .filter_by(transfer_id=transfer.id)
            .all()
        )
        self.assertEqual(len(audit), 1)
        self.assertEqual(audit[0].actor, AUTHORISED_ROLE)

    def test_viewer_role_gets_403(self):
        transfer = generate_transfers(self.db)[0]
        with self.assertRaises(TransferForbidden):
            approve_transfer(self.db, transfer.id, "viewer")
        self.assertEqual(transfer.status, "PENDING_APPROVAL")

    def test_double_approval_is_blocked(self):
        transfer = generate_transfers(self.db)[0]
        approve_transfer(self.db, transfer.id, AUTHORISED_ROLE)
        donor_after = self.stock(
            transfer.from_facility_id, transfer.medicine_id
        )
        recipient_after = self.stock(
            transfer.to_facility_id, transfer.medicine_id
        )

        with self.assertRaises(TransferConflict):
            approve_transfer(self.db, transfer.id, AUTHORISED_ROLE)

        self.assertEqual(
            self.stock(transfer.from_facility_id, transfer.medicine_id),
            donor_after,
        )
        self.assertEqual(
            self.stock(transfer.to_facility_id, transfer.medicine_id),
            recipient_after,
        )

    def test_generated_proposal_goes_bowring_to_victoria(self):
        before = self.prediction("Victoria Hospital", "Amoxicillin 500 mg")
        self.assertEqual(before.risk_level, "CRITICAL")

        bowring_id = self.facility_ids["Bowring & Lady Curzon Hospital"]
        victoria_id = self.facility_ids["Victoria Hospital"]
        amoxicillin_id = self.medicine_ids["Amoxicillin 500 mg"]

        proposals = [
            transfer
            for transfer in generate_transfers(self.db)
            if transfer.medicine_id == amoxicillin_id
        ]
        self.assertEqual(len(proposals), 1, proposals)
        transfer = proposals[0]
        self.assertEqual(transfer.from_facility_id, bowring_id)
        self.assertEqual(transfer.to_facility_id, victoria_id)
        self.assertAlmostEqual(transfer.quantity, 40, delta=2)
        self.assertAlmostEqual(transfer.distance_km, 4.84, delta=0.4)
        self.assertGreater(transfer.eta_hours, 0)
        self.assertIn("expire unused", transfer.reason)


        approve_transfer(self.db, transfer.id, AUTHORISED_ROLE)

        after = self.prediction("Victoria Hospital", "Amoxicillin 500 mg")
        self.assertGreater(
            after.days_until_stockout, before.days_until_stockout
        )
        self.assertEqual(after.risk_level, "LOW")


if __name__ == "__main__":
    unittest.main()
