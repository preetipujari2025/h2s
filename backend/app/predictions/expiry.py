"""Batch-level expiry intelligence.

Wastage is projected with the same first-expiry-first-out allocation used by
the seed report: each batch is consumed after every earlier-expiring batch,
and only units still left at expiry count as wastage. Demand comes from the
stockout forecast, and transfers reuse the redistribution donor matching.
"""

from dataclasses import dataclass
from datetime import date
from typing import Dict, List, Optional, Tuple

from .. import models
from ..cache import cache_key
from .redistribution import evaluate_donors, find_transfer_recipient
from .stockout import predict_stockouts

_CACHE = {}

TIGHT_SLACK_DAYS = 7
SUPPLIER_RETURN_DAYS = 30
EXPIRY_STATUSES = ("EXPIRED", "WILL_EXPIRE_UNUSED", "AT_RISK", "SAFE")
STATUS_ORDER = {
    "EXPIRED": 0,
    "WILL_EXPIRE_UNUSED": 1,
    "AT_RISK": 2,
    "SAFE": 3,
}


@dataclass
class BatchExpiry:
    batch_id: int
    facility_id: int
    facility_name: str
    medicine_id: int
    medicine_name: str
    batch_number: str
    quantity: int
    expiry_date: date
    days_to_expiry: int
    daily_demand: float
    units_used_before_expiry: float
    expected_wastage_units: float
    wastage_value: float
    status: str
    recommended_action: str


def fefo_allocation(
    batches: List[models.InventoryBatch],
    daily_demand: float,
    today: date,
) -> List[Tuple[models.InventoryBatch, int, float, float, float]]:
    """Split projected use across batches, earliest expiry first.

    Returns (batch, days_to_expiry, used_units, wasted_units, consumed_before)
    per batch, where `consumed_before` is the demand already absorbed by
    earlier-expiring batches.
    """
    ordered = sorted(batches, key=lambda batch: (batch.expiry_date, batch.id))
    consumed = 0.0
    allocation = []
    for batch in ordered:
        days_to_expiry = (batch.expiry_date - today).days
        usable = max(0.0, days_to_expiry * daily_demand - consumed)
        used = min(float(batch.quantity), usable)
        allocation.append(
            (batch, days_to_expiry, used, batch.quantity - used, consumed)
        )
        consumed += used
    return allocation


def _recommended_action(
    status: str,
    wasted_units: float,
    days_to_expiry: int,
    recipient: Optional[str],
) -> str:
    if status == "EXPIRED":
        return "Remove expired stock"
    if status == "WILL_EXPIRE_UNUSED":
        if recipient:
            return "Transfer {} units to {}".format(
                max(1, int(round(wasted_units))), recipient
            )
        if days_to_expiry > SUPPLIER_RETURN_DAYS:
            return "Return to supplier"
        return "Donate or discount before expiry"
    return "Use first here"


def predict_expiry(
    db,
    today: Optional[date] = None,
    facility_id: Optional[int] = None,
    medicine_id: Optional[int] = None,
    status: Optional[str] = None,
) -> List[BatchExpiry]:
    """Project use, wastage and the best action for every inventory batch."""
    today = today or date.today()
    key = cache_key(db, "expiry", today, facility_id, medicine_id, status)
    if key is not None and key in _CACHE:
        return _CACHE[key]
    predictions = predict_stockouts(db, today=today)
    predictions_by_pair = {
        (prediction.facility_id, prediction.medicine_id): prediction
        for prediction in predictions
    }
    facilities = {
        facility.id: facility for facility in db.query(models.Facility).all()
    }
    medicines = {
        medicine.id: medicine for medicine in db.query(models.Medicine).all()
    }

    batches_by_pair: Dict[Tuple[int, int], List] = {}
    for batch in db.query(models.InventoryBatch).all():
        batches_by_pair.setdefault(
            (batch.facility_id, batch.medicine_id), []
        ).append(batch)

    transfer_targets: Dict[Tuple[int, int], Optional[str]] = {}

    def transfer_target(pair_facility_id: int, pair_medicine_id: int) -> Optional[str]:
        """Best shortage facility that the donor matcher would pull from here."""
        key = (pair_facility_id, pair_medicine_id)
        if key not in transfer_targets:
            recipient = find_transfer_recipient(
                pair_facility_id,
                pair_medicine_id,
                predictions,
                facilities,
                batches_by_pair,
                today,
            )
            transfer_targets[key] = (
                recipient.facility_name if recipient else None
            )
        return transfer_targets[key]

    wanted_status = status.upper() if status else None
    rows: List[BatchExpiry] = []

    for (pair_facility_id, pair_medicine_id), batches in batches_by_pair.items():
        prediction = predictions_by_pair.get(
            (pair_facility_id, pair_medicine_id)
        )
        if prediction is None:
            continue
        facility = facilities[pair_facility_id]
        medicine = medicines[pair_medicine_id]
        demand = prediction.daily_demand
        recipient = transfer_target(pair_facility_id, pair_medicine_id)

        for batch, days_to_expiry, used, wasted, consumed_before in fefo_allocation(
            batches, demand, today
        ):
            if days_to_expiry < 0:
                batch_status = "EXPIRED"
            elif wasted > 0:
                batch_status = "WILL_EXPIRE_UNUSED"
            else:
                consume_days = (
                    (consumed_before + used) / demand
                    if demand > 0
                    else float("inf")
                )
                batch_status = (
                    "AT_RISK"
                    if days_to_expiry - consume_days < TIGHT_SLACK_DAYS
                    else "SAFE"
                )

            if facility_id is not None and pair_facility_id != facility_id:
                continue
            if medicine_id is not None and pair_medicine_id != medicine_id:
                continue
            if wanted_status is not None and batch_status != wanted_status:
                continue

            rows.append(
                BatchExpiry(
                    batch_id=batch.id,
                    facility_id=pair_facility_id,
                    facility_name=facility.name,
                    medicine_id=pair_medicine_id,
                    medicine_name=medicine.name,
                    batch_number=batch.batch_number,
                    quantity=batch.quantity,
                    expiry_date=batch.expiry_date,
                    days_to_expiry=days_to_expiry,
                    daily_demand=demand,
                    units_used_before_expiry=round(used, 2),
                    expected_wastage_units=round(wasted, 2),
                    wastage_value=round(wasted * medicine.unit_cost, 2),
                    status=batch_status,
                    recommended_action=_recommended_action(
                        batch_status,
                        wasted,
                        days_to_expiry,
                        recipient,
                    ),
                )
            )

    rows.sort(
        key=lambda row: (
            STATUS_ORDER[row.status],
            row.days_to_expiry,
            row.facility_name,
            row.medicine_name,
            row.batch_number,
        )
    )
    if key is not None:
        if len(_CACHE) > 128:
            _CACHE.clear()
        _CACHE[key] = rows
    return rows


def expiry_summary(
    db,
    today: Optional[date] = None,
    facility_id: Optional[int] = None,
    medicine_id: Optional[int] = None,
) -> Dict:
    """Expected wastage per facility; already-expired stock kept separate."""
    by_facility: Dict[int, Dict] = {}
    expired_units = 0.0
    expired_value = 0.0
    for row in predict_expiry(
        db,
        today=today,
        facility_id=facility_id,
        medicine_id=medicine_id,
    ):
        if row.status == "EXPIRED":
            # Already gone: reported separately, never part of the forecast.
            expired_units += row.quantity
            expired_value += row.wastage_value
            continue
        if row.expected_wastage_units <= 0:
            continue
        entry = by_facility.setdefault(
            row.facility_id,
            {"facility_name": row.facility_name, "units": 0.0, "value": 0.0},
        )
        entry["units"] += row.expected_wastage_units
        entry["value"] += row.wastage_value

    facilities_summary = [
        {
            "facility_id": facility_id,
            "facility_name": entry["facility_name"],
            "wastage_units": round(entry["units"], 2),
            "wastage_value": round(entry["value"], 2),
        }
        for facility_id, entry in sorted(
            by_facility.items(), key=lambda item: -item[1]["value"]
        )
    ]
    return {
        "total_wastage_units": round(
            sum(item["wastage_units"] for item in facilities_summary), 2
        ),
        "total_wastage_value": round(
            sum(item["wastage_value"] for item in facilities_summary), 2
        ),
        "already_expired_units": round(expired_units, 2),
        "already_expired_value": round(expired_value, 2),
        "by_facility": facilities_summary,
    }
