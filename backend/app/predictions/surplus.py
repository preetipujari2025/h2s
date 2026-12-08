"""Surplus intelligence: stock that can be given away without hurting cover.

A pair is a surplus when it holds more than the 45-day donor safety level used
by the redistribution matcher, or when the expiry forecast says some of its
units will expire unused. Units that are projected to expire unused are set
aside first: they cannot cover demand beyond their expiry date, so they count
as expiry surplus rather than usable cover. The best recipient for each pair
comes from the same donor matching that drives transfer proposals, so the
surplus view and the transfer engine can never disagree.
"""

from dataclasses import dataclass
from datetime import date
from typing import Dict, List, Optional, Tuple

from .. import models
from .expiry import predict_expiry
from .redistribution import (
    DONOR_SAFETY_DAYS,
    delivery_hours,
    distance_km,
    evaluate_donors,
)
from .stockout import StockoutPrediction, predict_stockouts


@dataclass
class SurplusRow:
    facility_id: int
    facility_name: str
    medicine_id: int
    medicine_name: str
    stock: int
    daily_demand: float
    days_of_cover: Optional[float]
    surplus_units: int
    surplus_value: float
    units_expiring_unused: float
    expiry_value: float
    expiry_surplus: bool
    recipient_facility_id: Optional[int]
    recipient_facility_name: Optional[str]
    distance_km: Optional[float]
    eta_hours: Optional[float]


def _best_recipients(
    predictions: List[StockoutPrediction],
    facilities: Dict[int, models.Facility],
    batches_by_pair: Dict[Tuple[int, int], List[models.InventoryBatch]],
    today: date,
) -> Dict[Tuple[int, int], StockoutPrediction]:
    """The most urgent shortage each donor pair is matched to, if any.

    This is the same donor matching used by transfer proposals, read from the
    donor's side: one pass over the shortages instead of one per pair.
    """
    best: Dict[Tuple[int, int], Tuple[float, StockoutPrediction]] = {}
    for shortage in predictions:
        if shortage.risk_level == "LOW":
            continue
        decision = evaluate_donors(
            shortage, predictions, facilities, batches_by_pair, today
        )
        if decision.donor is None:
            continue
        key = (decision.donor.facility_id, shortage.medicine_id)
        urgency = (
            shortage.days_until_stockout
            if shortage.days_until_stockout is not None
            else float("inf")
        )
        if key not in best or urgency < best[key][0]:
            best[key] = (urgency, shortage)
    return {key: value[1] for key, value in best.items()}


def surplus_rows(
    db,
    today: Optional[date] = None,
    facility_id: Optional[int] = None,
    medicine_id: Optional[int] = None,
) -> List[SurplusRow]:
    """Every facility/medicine pair that can spare stock, richest first."""
    today = today or date.today()
    predictions = predict_stockouts(db, today=today)
    facilities = {
        facility.id: facility for facility in db.query(models.Facility).all()
    }
    medicines = {
        medicine.id: medicine for medicine in db.query(models.Medicine).all()
    }
    batches_by_pair: Dict[Tuple[int, int], List[models.InventoryBatch]] = {}
    for batch in db.query(models.InventoryBatch).all():
        batches_by_pair.setdefault(
            (batch.facility_id, batch.medicine_id), []
        ).append(batch)

    expiring_by_pair: Dict[Tuple[int, int], float] = {}
    for row in predict_expiry(
        db, today=today, status="WILL_EXPIRE_UNUSED"
    ):
        if row.expected_wastage_units <= 0:
            continue
        key = (row.facility_id, row.medicine_id)
        expiring_by_pair[key] = (
            expiring_by_pair.get(key, 0.0) + row.expected_wastage_units
        )

    recipients = _best_recipients(
        predictions, facilities, batches_by_pair, today
    )

    rows: List[SurplusRow] = []
    for prediction in predictions:
        if facility_id is not None and prediction.facility_id != facility_id:
            continue
        if medicine_id is not None and prediction.medicine_id != medicine_id:
            continue
        pair = (prediction.facility_id, prediction.medicine_id)
        medicine = medicines[prediction.medicine_id]
        expiring_units = round(expiring_by_pair.get(pair, 0.0), 2)

        surplus_units = 0
        if prediction.daily_demand > 0 and prediction.days_until_stockout:
            usable_stock = prediction.current_stock - expiring_units
            surplus_units = max(
                0,
                int(
                    round(
                        usable_stock
                        - prediction.daily_demand * DONOR_SAFETY_DAYS
                    )
                ),
            )
        if surplus_units <= 0 and expiring_units <= 0:
            continue

        recipient = recipients.get(pair)
        recipient_distance: Optional[float] = None
        recipient_eta: Optional[float] = None
        if recipient is not None:
            donor_facility = facilities[prediction.facility_id]
            recipient_facility = facilities[recipient.facility_id]
            recipient_distance = round(
                distance_km(
                    donor_facility.latitude,
                    donor_facility.longitude,
                    recipient_facility.latitude,
                    recipient_facility.longitude,
                ),
                2,
            )
            recipient_eta = delivery_hours(recipient_distance)

        rows.append(
            SurplusRow(
                facility_id=prediction.facility_id,
                facility_name=prediction.facility_name,
                medicine_id=prediction.medicine_id,
                medicine_name=prediction.medicine_name,
                stock=prediction.current_stock,
                daily_demand=prediction.daily_demand,
                days_of_cover=prediction.days_until_stockout,
                surplus_units=surplus_units,
                surplus_value=round(surplus_units * medicine.unit_cost, 2),
                units_expiring_unused=expiring_units,
                expiry_value=round(expiring_units * medicine.unit_cost, 2),
                expiry_surplus=surplus_units <= 0,
                recipient_facility_id=(
                    recipient.facility_id if recipient else None
                ),
                recipient_facility_name=(
                    recipient.facility_name if recipient else None
                ),
                distance_km=recipient_distance,
                eta_hours=recipient_eta,
            )
        )

    # Largest releasable value first: ordinary surplus plus at-risk units.
    rows.sort(
        key=lambda row: (
            -(row.surplus_value + row.expiry_value),
            row.facility_name,
            row.medicine_name,
        )
    )
    return rows
