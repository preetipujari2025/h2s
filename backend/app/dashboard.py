"""One-call overview numbers: shortages, wastage, transfers, procurement."""

from datetime import date
from typing import Any, Dict, Optional

from . import models
from .predictions.expiry import expiry_summary
from .predictions.procurement import procurement_recommendations
from .predictions.stockout import predict_stockouts


def overview(db, today: Optional[date] = None) -> Dict[str, Any]:
    """Everything the overview page shows, from the existing predictions."""
    today = today or date.today()
    predictions = predict_stockouts(db, today=today)
    expiry = expiry_summary(db, today=today)

    pending_transfers = (
        db.query(models.Transfer)
        .filter(models.Transfer.status == "PENDING_APPROVAL")
        .count()
    )

    orderable = [
        recommendation
        for recommendation in procurement_recommendations(db, today=today)
        if recommendation.recommended_quantity > 0
    ]
    urgent = [
        recommendation
        for recommendation in orderable
        if recommendation.urgency == "URGENT"
    ]

    return {
        "critical_shortages": sum(
            1
            for prediction in predictions
            if prediction.risk_level == "CRITICAL"
        ),
        "high_shortages": sum(
            1 for prediction in predictions if prediction.risk_level == "HIGH"
        ),
        "expected_wastage_units": expiry["total_wastage_units"],
        "expected_wastage_value": expiry["total_wastage_value"],
        "pending_transfers": pending_transfers,
        "urgent_procurement_orders": len(urgent),
        "procurement_order_count": len(orderable),
        "procurement_total_value": round(
            sum(
                recommendation.estimated_cost
                for recommendation in orderable
            ),
            2,
        ),
        "facilities": db.query(models.Facility).count(),
        "medicines": db.query(models.Medicine).count(),
    }
