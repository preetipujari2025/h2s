"""Cross-view consistency checks on a clean demo reset.

The demo has several views over the same underlying state: the Overview cards,
the stockout table, the heatmap, the transfer list, procurement, what-if at
0%/0 days and the before/after impact report. This test calls the real HTTP
endpoints through FastAPI's test client and asserts that the numbers agree.
"""

import time
import unittest

from fastapi.testclient import TestClient

from app.database import get_db
from app.main import app

try:
    from .support import SeededDatabaseTestCase
except ImportError:  # unittest discover -s tests
    from support import SeededDatabaseTestCase

AUTHORISED = {"X-Role": "authorised_personnel"}


class ApiConsistencyTest(SeededDatabaseTestCase):
    def setUp(self):
        super().setUp()
        session_factory = self.Session

        def override_db():
            db = session_factory()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = override_db
        self.client = TestClient(app)
        response = self.client.post("/api/demo/reset", headers=AUTHORISED)
        self.assertEqual(response.status_code, 200, response.text)

    def tearDown(self):
        app.dependency_overrides.pop(get_db, None)

    def get(self, path):
        response = self.client.get("/api" + path)
        self.assertEqual(response.status_code, 200, (path, response.text))
        return response.json()

    def post(self, path, body=None):
        response = self.client.post("/api" + path, json=body)
        self.assertEqual(response.status_code, 200, (path, response.text))
        return response.json()

    def test_clean_reset_all_views_agree(self):
        overview = self.get("/dashboard/overview")
        summary = self.get("/summary")
        predictions = self.get("/predictions/stockout")
        expiry = self.get("/predictions/expiry")
        alerts = self.get("/alerts")
        transfers = self.get("/transfers")
        procurement = self.get("/procurement/recommendations")
        whatif = self.post(
            "/whatif",
            {"demand_change_percent": 0, "supplier_delay_days": 0},
        )
        impact = self.get("/impact")

        # Overview <-> stockout table.
        critical = [p for p in predictions if p["risk_level"] == "CRITICAL"]
        high = [p for p in predictions if p["risk_level"] == "HIGH"]
        before_delivery = [
            p for p in predictions if p["will_run_out_before_replenishment"]
        ]
        self.assertEqual(overview["critical_shortages"], len(critical))
        self.assertEqual(overview["high_shortages"], len(high))
        self.assertEqual(summary["stockout_risks"], len(before_delivery))

        # The heatmap consumes the same complete facility x medicine grid.
        self.assertEqual(
            len(predictions),
            overview["facilities"] * overview["medicines"],
        )
        self.assertEqual(
            len({(p["facility_id"], p["medicine_id"]) for p in predictions}),
            len(predictions),
        )

        # Heatmap/list risk levels agree with the stockout alert pairs.
        stockout_alerts = [
            alert for alert in alerts if alert["type"] == "stockout_risk"
        ]
        self.assertEqual(len(stockout_alerts), len(critical) + len(high) + len(
            [p for p in predictions if p["risk_level"] == "MEDIUM"]
        ))
        self.assertEqual(
            sum(1 for alert in stockout_alerts if alert["severity"] == "critical"),
            len(critical),
        )

        # Overview <-> expiry table.
        expected_waste = sum(
            row["expected_wastage_units"]
            for row in expiry
            if row["status"] != "EXPIRED" and row["expected_wastage_units"] > 0
        )
        self.assertAlmostEqual(
            overview["expected_wastage_units"], round(expected_waste, 2), places=2
        )
        self.assertAlmostEqual(
            overview["expected_wastage_value"],
            round(
                sum(
                    row["wastage_value"]
                    for row in expiry
                    if row["status"] != "EXPIRED"
                    and row["expected_wastage_units"] > 0
                ),
                2,
            ),
            places=2,
        )

        # Clean reset: no proposals or orders, and every view agrees.
        self.assertEqual(transfers, [])
        self.assertEqual(overview["pending_transfers"], 0)
        orderable = [item for item in procurement if item["recommended_quantity"] > 0]
        self.assertEqual(overview["procurement_order_count"], len(orderable))
        self.assertEqual(
            overview["urgent_procurement_orders"],
            sum(1 for item in orderable if item["urgency"] == "URGENT"),
        )
        self.assertAlmostEqual(
            overview["procurement_total_value"],
            round(sum(item["estimated_cost"] for item in orderable), 2),
            places=2,
        )

        # What-if at 0% / 0 days must reproduce the current state exactly.
        self.assertEqual(whatif["critical_shortages_before"], len(critical))
        self.assertEqual(whatif["high_shortages_before"], len(high))
        self.assertEqual(
            whatif["runs_out_before_delivery_before"], len(before_delivery)
        )
        self.assertAlmostEqual(
            whatif["expected_wastage_value_before"],
            overview["expected_wastage_value"],
            places=2,
        )
        self.assertEqual(
            whatif["critical_shortages_after"], whatif["critical_shortages_before"]
        )
        self.assertEqual(
            whatif["high_shortages_after"], whatif["high_shortages_before"]
        )
        self.assertEqual(
            whatif["runs_out_before_delivery_after"],
            whatif["runs_out_before_delivery_before"],
        )
        self.assertAlmostEqual(
            whatif["expected_wastage_value_after"],
            whatif["expected_wastage_value_before"],
            places=2,
        )
        self.assertEqual(whatif["risk_changes"], [])

        # Impact before/after starts from the same current state.
        self.assertEqual(impact["without_platform"]["stockouts"], len(before_delivery))
        self.assertAlmostEqual(
            impact["without_platform"]["wastage_value"],
            overview["expected_wastage_value"],
            places=2,
        )
        self.assertLessEqual(
            impact["with_platform"]["stockouts"],
            impact["without_platform"]["stockouts"],
        )
        self.assertLessEqual(
            impact["with_platform"]["wastage_value"],
            impact["without_platform"]["wastage_value"],
        )
        self.assertTrue(impact["proposals_generated_on_copy"])
        self.assertEqual(
            impact["difference"]["stockouts_avoided"],
            impact["fully_fixed_stockouts"]
            + impact["stockouts_fixed_by_orders"],
        )

    def test_generated_transfers_agree_with_pending_counts(self):
        prediction_pairs = {
            (p["facility_id"], p["medicine_id"]): p
            for p in self.get("/predictions/stockout")
        }
        generated = self.post("/transfers/generate")
        self.assertTrue(generated)

        transfers = self.get("/transfers?status=PENDING_APPROVAL")
        overview = self.get("/dashboard/overview")
        procurement = self.get("/procurement/recommendations")
        whatif = self.post(
            "/whatif",
            {"demand_change_percent": 0, "supplier_delay_days": 0},
        )

        self.assertEqual(len(transfers), len(generated))
        self.assertEqual(overview["pending_transfers"], len(transfers))

        for transfer in transfers:
            pair = (transfer["to_facility_id"], transfer["medicine_id"])
            self.assertIn(pair, prediction_pairs)
            self.assertGreater(transfer["quantity"], 0)

        incoming = [
            item for item in procurement if item["incoming_transfers"] > 0
        ]
        self.assertTrue(incoming)
        for item in incoming:
            promised = sum(
                transfer["quantity"]
                for transfer in transfers
                if transfer["to_facility_id"] == item["facility_id"]
                and transfer["medicine_id"] == item["medicine_id"]
            )
            self.assertEqual(item["incoming_transfers"], promised)

        # A 0% scenario after generation still matches the current state.
        current_critical = sum(
            1
            for p in prediction_pairs.values()
            if p["risk_level"] == "CRITICAL"
        )
        self.assertEqual(whatif["critical_shortages_before"], current_critical)
        self.assertEqual(
            whatif["critical_shortages_after"], whatif["critical_shortages_before"]
        )
        self.assertEqual(whatif["risk_changes"], [])

    def test_input_errors_are_plain_language(self):
        missing = self.client.get("/api/predictions/stockout?facility_id=9999")
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(missing.json()["detail"], "Facility 9999 was not found")

        bad_status = self.client.get("/api/transfers?status=NOPE")
        self.assertEqual(bad_status.status_code, 400)
        self.assertIn("status must be one of", bad_status.json()["detail"])

        bad_number = self.client.post(
            "/api/whatif",
            json={"demand_change_percent": 999, "supplier_delay_days": 0},
        )
        self.assertEqual(bad_number.status_code, 422)
        detail = bad_number.json()["detail"]
        self.assertIn("demand_change_percent", detail)
        self.assertNotIn("Traceback", detail)

    def test_core_endpoints_answer_within_two_seconds(self):
        endpoints = [
            "/dashboard/overview",
            "/summary",
            "/predictions/stockout",
            "/predictions/expiry",
            "/predictions/surplus",
            "/predictions/accuracy",
            "/alerts",
            "/transfers",
            "/procurement/recommendations",
            "/impact",
        ]
        for endpoint in endpoints:
            started = time.perf_counter()
            response = self.client.get("/api" + endpoint)
            elapsed = time.perf_counter() - started
            self.assertEqual(response.status_code, 200, endpoint)
            self.assertLess(elapsed, 2.0, "{} took {:.2f}s".format(endpoint, elapsed))


if __name__ == "__main__":
    unittest.main()
