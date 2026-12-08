"""Tests for the guided-demo endpoints: reset, what-if and impact.

Run from /backend with:  python -m unittest discover -s tests -v
"""

import hashlib
import unittest
from datetime import date, datetime, timedelta
from unittest import mock

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models, schemas
from app.database import Base
from app.demo import impact, reset_demo, what_if
from app.generator import seed_database
from app.main import reset_demo_endpoint, what_if_endpoint
from app.predictions.procurement import procurement_recommendations
from app.predictions.redistribution import AUTHORISED_ROLE, generate_transfers
from app.predictions.stockout import RISK_ORDER

try:
    from .support import SeededDatabaseTestCase
except ImportError:  # unittest discover -s tests
    from support import SeededDatabaseTestCase


def make_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine, future=True)(), engine


def snapshot(db):
    """Row count and a content hash for every table."""
    result = {}
    for table in Base.metadata.sorted_tables:
        rows = [tuple(row) for row in db.execute(select(table)).all()]
        digest = hashlib.sha256(repr(rows).encode("utf-8")).hexdigest()
        result[table.name] = (len(rows), digest)
    return result


class ResetEndpointTest(SeededDatabaseTestCase):
    def test_reset_requires_the_authorised_role(self):
        before = snapshot(self.db)
        with self.assertRaises(HTTPException) as caught:
            reset_demo_endpoint(x_role="viewer", db=self.db)
        self.assertEqual(caught.exception.status_code, 403)
        self.assertEqual(snapshot(self.db), before)

        with self.assertRaises(HTTPException) as caught:
            reset_demo_endpoint(x_role=None, db=self.db)
        self.assertEqual(caught.exception.status_code, 403)

    def test_reset_clears_proposals_and_audit_rows(self):
        facility = self.db.query(models.Facility).first()
        medicine = self.db.query(models.Medicine).first()
        batch = self.db.query(models.InventoryBatch).first()
        self.db.add(
            models.Transfer(
                from_facility_id=facility.id,
                to_facility_id=facility.id,
                medicine_id=medicine.id,
                batch_id=batch.id,
                quantity=1,
                distance_km=1.0,
                eta_hours=2.0,
                priority="CRITICAL",
                reason="test",
                status="PENDING_APPROVAL",
                created_at=datetime.utcnow(),
            )
        )
        self.db.add(
            models.PurchaseOrder(
                facility_id=facility.id,
                medicine_id=medicine.id,
                supplier="Test supplier",
                quantity=10,
                unit_cost=1.0,
                estimated_cost=10.0,
                order_by_date=date.today(),
                expected_arrival_date=date.today() + timedelta(days=3),
                urgency="URGENT",
                status="PENDING_APPROVAL",
            )
        )
        self.db.add(
            models.AuditLog(action="APPROVED", actor="test", details="{}")
        )
        self.db.commit()
        self.assertEqual(self.db.query(models.Transfer).count(), 1)

        counts = reset_demo_endpoint(
            x_role=AUTHORISED_ROLE, db=self.db
        )

        self.assertEqual(counts.transfers, 0)
        self.assertEqual(counts.purchase_orders, 0)
        self.assertEqual(counts.audit_entries, 0)
        self.assertEqual(counts.facilities, 8)
        self.assertEqual(counts.medicines, 25)
        self.assertGreater(counts.inventory_batches, 0)
        self.assertGreater(counts.consumption_records, 0)
        self.assertEqual(self.db.query(models.Transfer).count(), 0)
        self.assertEqual(self.db.query(models.PurchaseOrder).count(), 0)
        self.assertEqual(self.db.query(models.AuditLog).count(), 0)
        self.assertEqual(
            self.db.query(models.Facility).count(), counts.facilities
        )


class WhatIfSimulationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db, cls.engine = make_session()
        seed_database(cls.db)
        cls.facility_id = (
            cls.db.query(models.Facility)
            .filter_by(name="Victoria Hospital")
            .one()
            .id
        )
        cls.medicine_id = (
            cls.db.query(models.Medicine)
            .filter_by(name="Amoxicillin 500 mg")
            .one()
            .id
        )

    @classmethod
    def tearDownClass(cls):
        cls.db.close()
        cls.engine.dispose()

    def test_demand_increase_never_improves_a_risk_level(self):
        result = what_if(
            self.db,
            demand_change_percent=100,
            supplier_delay_days=3,
        )

        self.assertIsInstance(result, schemas.WhatIfOut)
        self.assertGreater(result.critical_shortages_after, 0)
        self.assertGreaterEqual(
            result.critical_shortages_after,
            result.critical_shortages_before,
        )
        self.assertTrue(result.risk_changes)
        for change in result.risk_changes:
            self.assertNotEqual(change.old_risk, change.new_risk)
            self.assertLess(
                RISK_ORDER[change.new_risk],
                RISK_ORDER[change.old_risk],
                change,
            )
            self.assertLessEqual(
                change.days_after,
                change.days_before,
                change,
            )
        self.assertGreaterEqual(result.transfers_proposed, 0)
        self.assertGreaterEqual(result.procurement_orders_proposed, 0)
        self.assertGreaterEqual(
            result.expected_wastage_units_after,
            0,
        )
        self.assertGreaterEqual(
            result.expected_wastage_value_after,
            0,
        )

    def test_lead_time_delay_increases_pairs_running_out_before_delivery(self):
        result = what_if(
            self.db,
            demand_change_percent=0,
            supplier_delay_days=10,
        )
        self.assertGreaterEqual(
            result.runs_out_before_delivery_after,
            result.runs_out_before_delivery_before,
        )
        # Risk level ignores lead time, so a pure delay keeps them equal.
        self.assertEqual(
            result.critical_shortages_before,
            result.critical_shortages_after,
        )
        self.assertEqual(
            result.high_shortages_before,
            result.high_shortages_after,
        )
        self.assertEqual(result.risk_changes, [])

    def test_filters_scope_the_comparison(self):
        result = what_if(
            self.db,
            demand_change_percent=75,
            supplier_delay_days=0,
            facility_id=self.facility_id,
            medicine_id=self.medicine_id,
        )
        for change in result.risk_changes:
            self.assertEqual(change.facility_id, self.facility_id)
            self.assertEqual(change.medicine_id, self.medicine_id)

    def test_simulation_leaves_every_table_untouched(self):
        before = snapshot(self.db)

        what_if(
            self.db,
            demand_change_percent=200,
            supplier_delay_days=14,
        )

        after = snapshot(self.db)
        self.assertEqual(after, before)
        for table, (count, digest) in after.items():
            self.assertEqual(before[table][0], count, table)
            self.assertEqual(before[table][1], digest, table)

    def test_simulation_leaves_tables_untouched_when_it_fails(self):
        before = snapshot(self.db)

        with mock.patch(
            "app.demo.procurement_recommendations",
            side_effect=RuntimeError("boom"),
        ):
            with self.assertRaises(RuntimeError):
                what_if(
                    self.db,
                    demand_change_percent=50,
                    supplier_delay_days=5,
                )

        self.assertEqual(snapshot(self.db), before)

    def test_out_of_range_input_is_a_validation_error(self):
        for values in (
            {"demand_change_percent": 201, "supplier_delay_days": 0},
            {"demand_change_percent": -51, "supplier_delay_days": 0},
            {"demand_change_percent": 10, "supplier_delay_days": 15},
            {"demand_change_percent": 10, "supplier_delay_days": -1},
        ):
            with self.assertRaises(ValidationError) as caught:
                schemas.WhatIfRequest(**values)
            # FastAPI turns these into a 422 with this message.
            message = caught.exception.errors()[0]["msg"]
            self.assertTrue(
                "less than or equal" in message
                or "greater than or equal" in message,
                message,
            )

    def test_endpoint_validates_ranges_and_missing_ids(self):
        request = schemas.WhatIfRequest(
            demand_change_percent=25, supplier_delay_days=2
        )
        result = what_if_endpoint(request=request, db=self.db)
        self.assertEqual(result.demand_change_percent, 25)

        missing = schemas.WhatIfRequest(
            demand_change_percent=10,
            supplier_delay_days=1,
            facility_id=99999,
        )
        with self.assertRaises(HTTPException) as caught:
            what_if_endpoint(request=missing, db=self.db)
        self.assertEqual(caught.exception.status_code, 404)


class ImpactEndpointTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db, cls.engine = make_session()
        seed_database(cls.db)
        generate_transfers(cls.db)
        procurement_recommendations(cls.db, persist=True)
        cls.pending_before = (
            cls.db.query(models.Transfer)
            .filter(models.Transfer.status == "PENDING_APPROVAL")
            .count()
        )

    @classmethod
    def tearDownClass(cls):
        cls.db.close()
        cls.engine.dispose()

    def test_platform_reduces_shortages_and_wastage(self):
        before = snapshot(self.db)

        result = impact(self.db)

        self.assertIsInstance(result, schemas.ImpactOut)
        self.assertGreater(result.without_platform.stockouts, 0)
        self.assertGreater(result.without_platform.wastage_units, 0)
        self.assertGreater(
            result.without_platform.affected_pairs,
            result.without_platform.stockouts - 1,
        )
        self.assertLessEqual(
            result.with_platform.stockouts,
            result.without_platform.stockouts,
        )
        self.assertLessEqual(
            result.with_platform.wastage_units,
            result.without_platform.wastage_units,
        )
        self.assertEqual(
            result.difference.stockouts_avoided,
            result.fully_fixed_stockouts
            + result.stockouts_fixed_by_orders,
        )
        self.assertEqual(
            result.fully_fixed_stockouts
            + result.partly_fixed_stockouts
            + result.unfixed_stockouts
            + result.stockouts_fixed_by_orders,
            result.without_platform.stockouts,
        )
        self.assertEqual(
            result.pending_transfers_applied, self.pending_before
        )
        self.assertGreater(result.draft_orders_applied, 0)
        self.assertFalse(result.proposals_generated_on_copy)
        self.assertIn("₹", result.summary)
        self.assertTrue(
            result.summary.startswith(
                "If authorised staff approve all proposals:"
            )
        )
        self.assertTrue(result.summary.endswith("."))
        self.assertGreater(result.difference.wastage_value_saved, 0)
        self.assertEqual(snapshot(self.db), before)

    def test_summary_only_claims_what_happened(self):
        result = impact(self.db)
        avoided = (
            result.fully_fixed_stockouts
            + result.stockouts_fixed_by_orders
        )
        if avoided == 0:
            self.assertNotIn("stockout avoided", result.summary)
            self.assertNotIn("stockouts avoided", result.summary)
        if result.partly_fixed_stockouts:
            self.assertIn("partly covered", result.summary)
        else:
            self.assertNotIn("partly covered", result.summary)


class PartlyFixedImpactTest(unittest.TestCase):
    """A transfer that adds cover but still leaves a pre-delivery shortage."""

    def setUp(self):
        self.db, self.engine = make_session()
        today = date.today()
        donor = models.Facility(
            name="Donor Hospital",
            facility_type="Hospital",
            latitude=12.9500,
            longitude=77.5700,
            beds=100,
        )
        receiver = models.Facility(
            name="Receiver Hospital",
            facility_type="Hospital",
            latitude=12.9600,
            longitude=77.5800,
            beds=100,
        )
        medicine = models.Medicine(
            name="Test Medicine",
            category="Test",
            unit="tablet",
            unit_cost=10.0,
            supplier_lead_time_days=7,
            reorder_level=10,
        )
        self.db.add_all([donor, receiver, medicine])
        self.db.flush()

        for offset in range(30):
            consumed_on = today - timedelta(days=29 - offset)
            self.db.add_all(
                [
                    models.ConsumptionRecord(
                        facility_id=donor.id,
                        medicine_id=medicine.id,
                        consumed_on=consumed_on,
                        quantity=2,
                    ),
                    models.ConsumptionRecord(
                        facility_id=receiver.id,
                        medicine_id=medicine.id,
                        consumed_on=consumed_on,
                        quantity=2,
                    ),
                ]
            )

        donor_batch = models.InventoryBatch(
            facility_id=donor.id,
            medicine_id=medicine.id,
            batch_number="D-1",
            quantity=100,
            expiry_date=today + timedelta(days=300),
            received_date=today - timedelta(days=10),
        )
        receiver_batch = models.InventoryBatch(
            facility_id=receiver.id,
            medicine_id=medicine.id,
            batch_number="R-1",
            quantity=4,
            expiry_date=today + timedelta(days=300),
            received_date=today - timedelta(days=10),
        )
        self.db.add_all([donor_batch, receiver_batch])
        self.db.flush()

        self.db.add(
            models.Transfer(
                from_facility_id=donor.id,
                to_facility_id=receiver.id,
                medicine_id=medicine.id,
                batch_id=donor_batch.id,
                quantity=1,
                distance_km=1.5,
                eta_hours=2.1,
                priority="CRITICAL",
                reason="partial cover",
                status="PENDING_APPROVAL",
                created_at=datetime.utcnow(),
            )
        )
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_partial_transfer_is_not_counted_as_fixed(self):
        result = impact(self.db)

        self.assertEqual(result.without_platform.stockouts, 1)
        self.assertEqual(result.fully_fixed_stockouts, 0)
        self.assertEqual(result.partly_fixed_stockouts, 1)
        self.assertEqual(result.unfixed_stockouts, 0)
        self.assertEqual(result.difference.stockouts_avoided, 0)
        self.assertEqual(result.with_platform.stockouts, 1)
        self.assertEqual(len(result.partly_fixed_pairs), 1)
        pair = result.partly_fixed_pairs[0]
        self.assertEqual(pair.facility_name, "Receiver Hospital")
        self.assertGreater(pair.days_after, pair.days_before)
        self.assertIn("only partly covered", result.summary)
        self.assertNotIn("avoided", result.summary)
        self.assertIn("1 shortage still needs a supplier order.", result.summary)
        self.assertFalse(result.proposals_generated_on_copy)
        self.assertEqual(result.stockouts_fixed_by_orders, 0)
        self.assertEqual(result.pending_transfers_applied, 1)


class ImpactOnCleanDatabaseTest(SeededDatabaseTestCase):
    def test_clean_database_generates_proposals_on_the_copy(self):
        before = snapshot(self.db)

        result = impact(self.db)

        self.assertTrue(result.proposals_generated_on_copy)
        self.assertGreater(result.pending_transfers_applied, 0)
        self.assertGreater(result.without_platform.stockouts, 0)
        self.assertLess(
            result.with_platform.stockouts,
            result.without_platform.stockouts,
        )
        self.assertGreater(result.difference.stockouts_avoided, 0)
        self.assertIn(
            "If authorised staff approve all proposals:", result.summary
        )
        self.assertEqual(self.db.query(models.Transfer).count(), 0)
        self.assertEqual(snapshot(self.db), before)


class OrderCoverageTest(unittest.TestCase):
    """A draft order only covers a shortage if it arrives before zero stock."""

    def _build(self, stock, lead_time_days, arrival_days):
        self.db, self.engine = make_session()
        today = date.today()
        facility = models.Facility(
            name="Solo Hospital",
            facility_type="Hospital",
            latitude=12.9500,
            longitude=77.5700,
            beds=50,
        )
        medicine = models.Medicine(
            name="Ordered Medicine",
            category="Test",
            unit="tablet",
            unit_cost=10.0,
            supplier_lead_time_days=lead_time_days,
            reorder_level=0,
        )
        self.db.add_all([facility, medicine])
        self.db.flush()

        for offset in range(30):
            self.db.add(
                models.ConsumptionRecord(
                    facility_id=facility.id,
                    medicine_id=medicine.id,
                    consumed_on=today - timedelta(days=29 - offset),
                    quantity=10,
                )
            )
        self.db.add(
            models.InventoryBatch(
                facility_id=facility.id,
                medicine_id=medicine.id,
                batch_number="S-1",
                quantity=stock,
                expiry_date=today + timedelta(days=300),
                received_date=today - timedelta(days=10),
            )
        )
        self.db.add(
            models.PurchaseOrder(
                facility_id=facility.id,
                medicine_id=medicine.id,
                supplier="Test supplier",
                quantity=30,
                unit_cost=10.0,
                estimated_cost=300.0,
                order_by_date=today,
                expected_arrival_date=today + timedelta(days=arrival_days),
                urgency="URGENT",
                status="PENDING_APPROVAL",
            )
        )
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_order_arriving_after_the_stockout_does_not_fix_it(self):
        # 39 units at 10 a day is 3.9 days of cover; a 5-day order is too late.
        self._build(stock=39, lead_time_days=5, arrival_days=5)
        before = snapshot(self.db)

        result = impact(self.db)

        self.assertEqual(result.without_platform.stockouts, 1)
        self.assertEqual(result.with_platform.stockouts, 1)
        self.assertEqual(result.stockouts_fixed_by_orders, 0)
        self.assertEqual(result.stockouts_not_fixed_by_order, 1)
        self.assertEqual(result.difference.stockouts_avoided, 0)
        self.assertIn(
            "1 shortage still needs a supplier order.", result.summary
        )
        self.assertNotIn("avoided", result.summary)
        self.assertTrue(result.proposals_generated_on_copy)
        self.assertEqual(self.db.query(models.Transfer).count(), 0)
        self.assertEqual(snapshot(self.db), before)

    def test_order_arriving_before_the_stockout_covers_it(self):
        # 100 units at 10 a day is 10 days; a 3-day order beats the zero date.
        self._build(stock=100, lead_time_days=15, arrival_days=3)
        before = snapshot(self.db)

        result = impact(self.db)

        self.assertEqual(result.without_platform.stockouts, 1)
        self.assertEqual(result.with_platform.stockouts, 0)
        self.assertEqual(result.stockouts_fixed_by_orders, 1)
        self.assertEqual(result.stockouts_not_fixed_by_order, 0)
        self.assertEqual(result.difference.stockouts_avoided, 1)
        self.assertIn("1 stockout avoided", result.summary)
        self.assertNotIn("still needs", result.summary)
        self.assertEqual(self.db.query(models.Transfer).count(), 0)
        self.assertEqual(snapshot(self.db), before)


if __name__ == "__main__":
    unittest.main()
