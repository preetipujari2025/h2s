"""Unit tests for plain-English explanations and questions.

Run from /backend with:  python -m unittest discover -s tests -v
"""

import os
import unittest
from datetime import date
from unittest import mock

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models
from app.ai.explain import (
    answer_question,
    explain,
    numbers_match,
)
from app.database import Base
from app.generator import seed_database
from app.predictions.expiry import predict_expiry
from app.predictions.procurement import procurement_recommendations
from app.predictions.redistribution import evaluate_donors, generate_transfers
from app.predictions.stockout import predict_stockouts


class ExplanationTest(unittest.TestCase):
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
            cls.predictions = predict_stockouts(db, today=cls.today)
            cls.by_pair = {
                (prediction.facility_id, prediction.medicine_id): prediction
                for prediction in cls.predictions
            }
            cls.facility_ids = {
                facility.name: facility.id
                for facility in db.query(models.Facility).all()
            }
            cls.medicine_ids = {
                medicine.name: medicine.id
                for medicine in db.query(models.Medicine).all()
            }

    def setUp(self):
        self.db = self.Session()

    def tearDown(self):
        self.db.close()

    def explanation(self, kind, key):
        with mock.patch.dict(
            os.environ, {"ANTHROPIC_API_KEY": ""}, clear=False
        ):
            return explain(kind, key, self.db, today=self.today)

    def assertNumbersFromFacts(self, explanation):
        self.assertTrue(
            numbers_match(explanation["narrative"], explanation["facts"]),
            explanation["narrative"],
        )
        self.assertEqual(explanation["mode"], "template")

    # -- stockout ----------------------------------------------------------
    def test_stockout_explanation_uses_api_numbers(self):
        prediction = self.by_pair[
            (
                self.facility_ids["Victoria Hospital"],
                self.medicine_ids["Amoxicillin 500 mg"],
            )
        ]
        explanation = self.explanation(
            "stockout",
            "{}-{}".format(prediction.facility_id, prediction.medicine_id),
        )
        facts = explanation["facts"]
        self.assertEqual(facts["current_stock"], prediction.current_stock)
        self.assertAlmostEqual(
            facts["daily_demand"], round(prediction.daily_demand, 2)
        )
        self.assertAlmostEqual(
            facts["days_until_stockout"], prediction.days_until_stockout, 1
        )
        self.assertEqual(facts["risk_level"], "CRITICAL")
        self.assertIn("Victoria Hospital", explanation["affected"])
        self.assertNumbersFromFacts(explanation)

    # -- transfer proposal -------------------------------------------------
    def test_transfer_explanation_explains_donor_choice(self):
        amoxicillin_id = self.medicine_ids["Amoxicillin 500 mg"]
        transfer = next(
            item
            for item in self.db.query(models.Transfer)
            .filter_by(medicine_id=amoxicillin_id)
            .all()
            if item.status == "PENDING_APPROVAL"
        )
        explanation = self.explanation("transfer", str(transfer.id))
        facts = explanation["facts"]
        self.assertEqual(facts["quantity"], transfer.quantity)
        self.assertEqual(facts["from_facility"], "Bowring & Lady Curzon Hospital")
        self.assertEqual(facts["to_facility"], "Victoria Hospital")
        self.assertIn("Bowring", explanation["action"])
        self.assertIn("chosen over", explanation["action"])
        self.assertIn("alternative_facility", facts)
        self.assertEqual(facts["chosen_expiry_units"], 40)
        self.assertNumbersFromFacts(explanation)

    # -- expiry ------------------------------------------------------------
    def test_expiry_explanation_matches_batch_data(self):
        row = next(
            item
            for item in predict_expiry(self.db)
            if item.facility_name.startswith("Bowring")
            and item.medicine_name == "Amoxicillin 500 mg"
        )
        explanation = self.explanation("expiry", str(row.batch_id))
        facts = explanation["facts"]
        self.assertEqual(facts["quantity"], row.quantity)
        self.assertAlmostEqual(facts["wastage_units"], round(row.expected_wastage_units, 1))
        self.assertAlmostEqual(facts["wastage_value"], round(row.wastage_value, 2))
        self.assertIn(row.recommended_action, explanation["action"])
        self.assertNumbersFromFacts(explanation)

    # -- declined transfer -------------------------------------------------
    def test_decline_explanation_gives_the_blocking_reason(self):
        anekal_id = self.facility_ids["Anekal Rural Primary Health Centre"]
        metformin_id = self.medicine_ids["Metformin 500 mg"]
        shortage = self.by_pair[(anekal_id, metformin_id)]
        facilities = {
            facility.id: facility
            for facility in self.db.query(models.Facility).all()
        }
        batches = {}
        for batch in self.db.query(models.InventoryBatch).all():
            batches.setdefault(
                (batch.facility_id, batch.medicine_id), []
            ).append(batch)
        decision = evaluate_donors(
            shortage, self.predictions, facilities, batches, self.today
        )
        self.assertIsNone(decision.donor)
        nearest = min(
            (item for item in decision.declines if item.reason == "too_far"),
            key=lambda item: item.distance_km,
        )

        explanation = self.explanation(
            "decline",
            "{}-{}-{}".format(anekal_id, metformin_id, nearest.facility_id),
        )
        facts = explanation["facts"]
        self.assertEqual(facts["decline_reason"], "too_far")
        self.assertAlmostEqual(facts["max_delivery_km"], 25.0)
        self.assertIn("25 km", explanation["why"])
        self.assertIn("Procurement", explanation["action"])
        self.assertNumbersFromFacts(explanation)

    # -- procurement -------------------------------------------------------
    def test_procurement_explanation_matches_recommendation(self):
        anekal_id = self.facility_ids["Anekal Rural Primary Health Centre"]
        metformin_id = self.medicine_ids["Metformin 500 mg"]
        recommendation = next(
            item
            for item in procurement_recommendations(
                self.db, today=self.today
            )
            if item.facility_id == anekal_id
            and item.medicine_id == metformin_id
        )
        explanation = self.explanation(
            "procurement", "{}-{}".format(anekal_id, metformin_id)
        )
        facts = explanation["facts"]
        self.assertEqual(
            facts["recommended_quantity"],
            recommendation.recommended_quantity,
        )
        self.assertAlmostEqual(
            facts["estimated_cost"], round(recommendation.estimated_cost, 2)
        )
        self.assertAlmostEqual(
            facts["reorder_point"], round(recommendation.reorder_point, 2)
        )
        self.assertEqual(facts["urgency"], "URGENT")
        self.assertIn("Order", explanation["action"])
        self.assertNumbersFromFacts(explanation)

    # -- number guard ------------------------------------------------------
    def test_llm_guard_rejects_numbers_not_in_the_facts(self):
        facts = {"current_stock": 5, "daily_demand": 1.25}
        self.assertTrue(numbers_match("Only 5 units remain.", facts))
        self.assertFalse(numbers_match("Only 99 units remain.", facts))
        self.assertFalse(numbers_match("Roughly 7.5 days left.", facts))

    def test_unsafe_llm_rewrite_falls_back_to_template(self):
        prediction = self.by_pair[
            (
                self.facility_ids["Victoria Hospital"],
                self.medicine_ids["Amoxicillin 500 mg"],
            )
        ]
        key = "{}-{}".format(
            prediction.facility_id, prediction.medicine_id
        )
        with mock.patch(
            "app.ai.explain.llm_rewrite",
            return_value="Demand jumped to 99 units and only 7 days remain.",
        ):
            explanation = explain("stockout", key, self.db, today=self.today)
        self.assertEqual(explanation["mode"], "template")
        self.assertTrue(explanation["narrative"].startswith("WHY:"))

    def test_safe_llm_rewrite_is_used(self):
        prediction = self.by_pair[
            (
                self.facility_ids["Victoria Hospital"],
                self.medicine_ids["Amoxicillin 500 mg"],
            )
        ]
        key = "{}-{}".format(
            prediction.facility_id, prediction.medicine_id
        )
        rewrite = (
            "Victoria Hospital has 5 units left and 3.9 days of cover."
        )
        with mock.patch(
            "app.ai.explain.llm_rewrite", return_value=rewrite
        ):
            explanation = explain("stockout", key, self.db, today=self.today)
        self.assertEqual(explanation["mode"], "llm")
        self.assertEqual(explanation["narrative"], rewrite)

    # -- questions ---------------------------------------------------------
    def test_insulin_question_lists_victoria_and_st_johns(self):
        result = answer_question(
            self.db,
            "Which facilities may run out of insulin this week?",
            today=self.today,
        )
        self.assertTrue(result["answered"])
        self.assertIn("Victoria Hospital", result["answer"])
        self.assertIn("St. John's Medical College Hospital", result["answer"])

    def test_anekal_question_explains_distance_limit_and_procurement(self):
        result = answer_question(
            self.db,
            "Why was Anekal Metformin not transferred?",
            today=self.today,
        )
        self.assertTrue(result["answered"])
        self.assertIn("25 km", result["answer"])
        self.assertIn("procurement", result["answer"].lower())

    def test_pick_bowring_question_mentions_expiry(self):
        result = answer_question(
            self.db,
            "Why did you pick Bowring for Victoria?",
            today=self.today,
        )
        self.assertTrue(result["answered"])
        self.assertIn("Bowring", result["answer"])
        self.assertIn("expire unused", result["answer"])

    def test_unanswerable_question_says_so(self):
        result = answer_question(
            self.db, "What is the capital of France?", today=self.today
        )
        self.assertFalse(result["answered"])
        self.assertIn("cannot answer", result["answer"])


if __name__ == "__main__":
    unittest.main()
