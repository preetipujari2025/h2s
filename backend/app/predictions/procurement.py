"""Procurement recommendations for gaps redistribution cannot cover.

The order quantity is 30 days of demand plus 7 days of safety stock, net of
current stock, pending transfers and approved (incoming) purchase orders.
Rising demand adds an uplift; projected expiry wastage trims the order.
"""

import json
import math
import os
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional, Tuple

from .. import models
from ..cache import bump
from .expiry import predict_expiry
from .redistribution import (
    AUTHORISED_ROLE,
    TransferConflict,
    TransferForbidden,
    TransferNotFound,
)
from .stockout import RISK_ORDER, predict_stockouts

COVER_DAYS = int(os.environ.get("MEDISYNC_PROCUREMENT_COVER_DAYS", "30"))
SAFETY_STOCK_DAYS = float(
    os.environ.get("MEDISYNC_PROCUREMENT_SAFETY_DAYS", "7")
)

SUPPLIERS = [
    "Karnataka Medical Supplies",
    "Bengaluru Pharma Distributors",
    "South India Health Logistics",
    "Namma Health Wholesale",
]

URGENCY_ORDER = {"URGENT": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}

SOURCE_SUPPLIER = "Order from supplier"
SOURCE_PARTLY_TRANSFER = "Partly covered by transfer, order the rest"
SOURCE_COVERED = "Covered by transfer"


@dataclass
class ProcurementRecommendation:
    purchase_order_id: Optional[int]
    facility_id: int
    facility_name: str
    medicine_id: int
    medicine_name: str
    supplier: str
    current_stock: int
    daily_demand: float
    trend_per_day: float
    risk_level: str
    days_until_stockout: Optional[float]
    incoming_transfers: int
    incoming_orders: int
    reorder_point: float
    recommended_quantity: int
    order_by_date: date
    expected_arrival_date: date
    estimated_cost: float
    urgency: str
    source: str


def supplier_for(medicine_id: int) -> str:
    return SUPPLIERS[medicine_id % len(SUPPLIERS)]


def _existing_pending_order(db, facility_id: int, medicine_id: int):
    return (
        db.query(models.PurchaseOrder)
        .filter_by(
            facility_id=facility_id,
            medicine_id=medicine_id,
            status="PENDING_APPROVAL",
        )
        .first()
    )


def _sync_purchase_order(
    db,
    recommendation: ProcurementRecommendation,
) -> Optional[int]:
    """Keep one draft purchase order per facility/medicine in step."""
    pending = _existing_pending_order(
        db, recommendation.facility_id, recommendation.medicine_id
    )
    if recommendation.recommended_quantity <= 0:
        if pending is not None:
            db.delete(pending)
            db.flush()
        return None
    if pending is None:
        pending = models.PurchaseOrder(
            facility_id=recommendation.facility_id,
            medicine_id=recommendation.medicine_id,
            status="PENDING_APPROVAL",
            created_at=datetime.utcnow(),
        )
        db.add(pending)
    pending.supplier = recommendation.supplier
    pending.quantity = recommendation.recommended_quantity
    pending.unit_cost = round(
        recommendation.estimated_cost / recommendation.recommended_quantity, 2
    )
    pending.estimated_cost = recommendation.estimated_cost
    pending.order_by_date = recommendation.order_by_date
    pending.expected_arrival_date = recommendation.expected_arrival_date
    pending.urgency = recommendation.urgency
    db.flush()
    return pending.id


def procurement_recommendations(
    db,
    today: Optional[date] = None,
    persist: bool = False,
) -> List[ProcurementRecommendation]:
    """Recommend orders for every pair that still has a supply gap."""
    today = today or date.today()
    predictions = predict_stockouts(db, today=today)
    facilities = {
        facility.id: facility for facility in db.query(models.Facility).all()
    }
    medicines = {
        medicine.id: medicine for medicine in db.query(models.Medicine).all()
    }

    incoming_transfers: Dict[Tuple[int, int], int] = {}
    for transfer in (
        db.query(models.Transfer)
        .filter(models.Transfer.status == "PENDING_APPROVAL")
        .all()
    ):
        key = (transfer.to_facility_id, transfer.medicine_id)
        incoming_transfers[key] = (
            incoming_transfers.get(key, 0) + transfer.quantity
        )

    incoming_orders: Dict[Tuple[int, int], int] = {}
    for order in (
        db.query(models.PurchaseOrder)
        .filter(
            models.PurchaseOrder.status == "APPROVED",
            models.PurchaseOrder.expected_arrival_date >= today,
        )
        .all()
    ):
        key = (order.facility_id, order.medicine_id)
        incoming_orders[key] = incoming_orders.get(key, 0) + order.quantity

    expiry_waste: Dict[Tuple[int, int], float] = {}
    for row in predict_expiry(db, today=today):
        if row.expected_wastage_units <= 0:
            continue
        key = (row.facility_id, row.medicine_id)
        expiry_waste[key] = (
            expiry_waste.get(key, 0.0) + row.expected_wastage_units
        )

    recommendations: List[ProcurementRecommendation] = []

    for prediction in predictions:
        if prediction.daily_demand <= 0 or prediction.days_until_stockout is None:
            continue
        pair = (prediction.facility_id, prediction.medicine_id)
        medicine = medicines[prediction.medicine_id]
        transfers_in = incoming_transfers.get(pair, 0)
        orders_in = incoming_orders.get(pair, 0)
        waste = expiry_waste.get(pair, 0.0)

        required = prediction.daily_demand * (COVER_DAYS + SAFETY_STOCK_DAYS)
        trend_uplift = (
            max(0.0, prediction.trend_per_day) * COVER_DAYS / 2.0
        )
        gap_before_transfers = (
            required
            + trend_uplift
            - prediction.current_stock
            - orders_in
        )
        base_quantity = gap_before_transfers - transfers_in - waste
        quantity = max(0, int(math.ceil(base_quantity)))

        if (
            quantity <= 0
            and prediction.risk_level == "LOW"
            and gap_before_transfers <= 0
        ):
            continue

        if transfers_in <= 0:
            source = SOURCE_SUPPLIER
        elif transfers_in >= max(0.0, gap_before_transfers):
            source = SOURCE_COVERED
        else:
            source = SOURCE_PARTLY_TRANSFER

        lead_time = medicine.supplier_lead_time_days
        zero_date = today + timedelta(
            days=max(0, int(math.ceil(prediction.days_until_stockout)))
        )
        raw_order_by = zero_date - timedelta(days=lead_time)
        order_by_date = max(raw_order_by, today)

        # URGENT only when stock runs out before a delivery could arrive, or
        # the last sensible order date has already passed.
        if quantity <= 0 and source == SOURCE_COVERED:
            urgency = "LOW"
        elif (
            raw_order_by <= today
            or prediction.days_until_stockout < lead_time
        ):
            urgency = "URGENT"
        elif raw_order_by <= today + timedelta(days=7):
            urgency = "HIGH"
        elif raw_order_by <= today + timedelta(days=14):
            urgency = "MEDIUM"
        else:
            urgency = "LOW"

        recommendation = ProcurementRecommendation(
            purchase_order_id=None,
            facility_id=prediction.facility_id,
            facility_name=prediction.facility_name,
            medicine_id=prediction.medicine_id,
            medicine_name=prediction.medicine_name,
            supplier=supplier_for(prediction.medicine_id),
            current_stock=prediction.current_stock,
            daily_demand=prediction.daily_demand,
            trend_per_day=prediction.trend_per_day,
            risk_level=prediction.risk_level,
            days_until_stockout=prediction.days_until_stockout,
            incoming_transfers=transfers_in,
            incoming_orders=orders_in,
            reorder_point=round(
                prediction.daily_demand
                * (lead_time + SAFETY_STOCK_DAYS),
                2,
            ),
            recommended_quantity=quantity,
            order_by_date=order_by_date,
            expected_arrival_date=order_by_date
            + timedelta(days=lead_time),
            estimated_cost=round(quantity * medicine.unit_cost, 2),
            urgency=urgency,
            source=source,
        )
        recommendations.append(recommendation)

    recommendations.sort(
        key=lambda item: (
            URGENCY_ORDER[item.urgency],
            item.order_by_date,
            item.facility_name,
            item.medicine_name,
        )
    )

    if persist:
        for recommendation in recommendations:
            recommendation.purchase_order_id = _sync_purchase_order(
                db, recommendation
            )
        db.commit()
        bump(db)
    else:
        # Read-only: expose the drafts that already exist, create nothing.
        pending_by_pair = {
            (order.facility_id, order.medicine_id): order.id
            for order in (
                db.query(models.PurchaseOrder)
                .filter(
                    models.PurchaseOrder.status == "PENDING_APPROVAL"
                )
                .all()
            )
        }
        for recommendation in recommendations:
            recommendation.purchase_order_id = pending_by_pair.get(
                (recommendation.facility_id, recommendation.medicine_id)
            )

    return recommendations


def approve_purchase_order(
    db, order_id: int, role: str
) -> models.PurchaseOrder:
    """Approve a draft purchase order, once, with an audit trail."""
    if role != AUTHORISED_ROLE:
        raise TransferForbidden(
            "X-Role must be {}".format(AUTHORISED_ROLE)
        )
    order = (
        db.query(models.PurchaseOrder)
        .filter(models.PurchaseOrder.id == order_id)
        .first()
    )
    if order is None:
        raise TransferNotFound(
            "Purchase order {} not found".format(order_id)
        )
    if order.status != "PENDING_APPROVAL":
        raise TransferConflict(
            "Purchase order {} is already {}".format(order.id, order.status)
        )

    now = datetime.utcnow()
    order.status = "APPROVED"
    order.decided_by = role
    order.decided_at = now
    db.add(
        models.AuditLog(
            transfer_id=None,
            action="PURCHASE_ORDER_APPROVED",
            actor=role,
            occurred_at=now,
            details=json.dumps(
                {
                    "purchase_order_id": order.id,
                    "facility_id": order.facility_id,
                    "medicine_id": order.medicine_id,
                    "supplier": order.supplier,
                    "quantity": order.quantity,
                    "estimated_cost": order.estimated_cost,
                }
            ),
        )
    )
    db.commit()
    bump(db)
    return order
