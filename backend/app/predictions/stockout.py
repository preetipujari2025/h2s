"""Stockout risk prediction for every facility/medicine pair.

Demand is a weighted moving average of the last 30 days (recent days count
more). The trend comes from Holt's double exponential smoothing, and confidence
reflects how stable the daily consumption series is.

This module is the single source of truth for stockout risk: the alerts and
summary endpoints call `predict_stockouts` instead of recomputing demand.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from math import sqrt
from typing import Dict, List, Optional, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from .. import models
from ..cache import cache_key

_CACHE = {}

WINDOW_DAYS = 30
HOLT_ALPHA = 0.4
HOLT_BETA = 0.1
WEIGHT_GROWTH = 0.5  # newest day weighs 1.5x the oldest day

RISK_ORDER = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}


@dataclass
class StockoutPrediction:
    facility_id: int
    facility_name: str
    facility_type: str
    medicine_id: int
    medicine_name: str
    current_stock: int
    daily_demand: float
    trend_per_day: float
    days_until_stockout: Optional[float]
    risk_level: str
    confidence: float
    lead_time_days: int
    will_run_out_before_replenishment: bool


def weighted_daily_demand(quantities: List[int]) -> float:
    """Weighted moving average; later (more recent) days carry more weight."""
    if not quantities:
        return 0.0
    count = len(quantities)
    span = max(1, count - 1)
    weights = [1.0 + WEIGHT_GROWTH * index / span for index in range(count)]
    return sum(quantity * weight for quantity, weight in zip(quantities, weights)) / sum(
        weights
    )


def exponential_trend(quantities: List[int]) -> float:
    """Per-day trend from Holt's double exponential smoothing."""
    if len(quantities) < 2:
        return 0.0
    level = float(quantities[0])
    trend = float(quantities[1] - quantities[0])
    for value in quantities[1:]:
        previous_level = level
        level = HOLT_ALPHA * value + (1 - HOLT_ALPHA) * (level + trend)
        trend = HOLT_BETA * (level - previous_level) + (1 - HOLT_BETA) * trend
    return trend


def _confidence_raw(quantities: List[int]) -> float:
    """Unrounded confidence score for a series with positive mean demand."""
    count = len(quantities)
    mean = sum(quantities) / count
    # Population standard deviation, written directly: statistics.pstdev is
    # exact but much slower, and this runs for every facility/medicine pair.
    variance = sum((value - mean) ** 2 for value in quantities) / count
    variation = sqrt(variance) / mean
    return max(0.05, min(1.0, 1.0 - variation / 2.0))


def confidence_score(quantities: List[int]) -> float:
    """1.0 for rock-steady demand, lower when consumption swings or is sparse."""
    if len(quantities) < 7:
        return 0.2
    if sum(quantities) <= 0:
        return 0.1
    return round(_confidence_raw(quantities), 2)


def risk_level(days_until_stockout: Optional[float]) -> str:
    """CRITICAL <= 5 days, HIGH <= 10, MEDIUM <= 20, LOW beyond that."""
    if days_until_stockout is None:
        return "LOW"
    if days_until_stockout <= 5:
        return "CRITICAL"
    if days_until_stockout <= 10:
        return "HIGH"
    if days_until_stockout <= 20:
        return "MEDIUM"
    return "LOW"


def predict_stockouts(
    db: Session,
    today: Optional[date] = None,
    facility_id: Optional[int] = None,
    medicine_id: Optional[int] = None,
) -> List[StockoutPrediction]:
    """Predict stockout risk for every facility/medicine pair, most urgent first."""
    today = today or date.today()
    key = cache_key(db, "stockouts", today, facility_id, medicine_id)
    if key is not None and key in _CACHE:
        return _CACHE[key]
    start = today - timedelta(days=WINDOW_DAYS - 1)

    facility_query = db.query(models.Facility)
    if facility_id is not None:
        facility_query = facility_query.filter(models.Facility.id == facility_id)
    facilities = {facility.id: facility for facility in facility_query.all()}

    medicine_query = db.query(models.Medicine)
    if medicine_id is not None:
        medicine_query = medicine_query.filter(models.Medicine.id == medicine_id)
    medicines = {medicine.id: medicine for medicine in medicine_query.all()}

    consumption_query = db.query(
        models.ConsumptionRecord.facility_id,
        models.ConsumptionRecord.medicine_id,
        models.ConsumptionRecord.consumed_on,
        models.ConsumptionRecord.quantity,
    ).filter(
        models.ConsumptionRecord.consumed_on >= start,
        models.ConsumptionRecord.consumed_on <= today,
    )
    if facility_id is not None:
        consumption_query = consumption_query.filter(
            models.ConsumptionRecord.facility_id == facility_id
        )
    if medicine_id is not None:
        consumption_query = consumption_query.filter(
            models.ConsumptionRecord.medicine_id == medicine_id
        )

    # A simulation copy can scale demand without rewriting 36,000 rows. The
    # scope keeps a facility/medicine-filtered what-if from changing the rest
    # of the network that transfer and procurement planning still looks at.
    scenario = getattr(db.get_bind(), "_medisync_scenario", None)

    history: Dict[Tuple[int, int], Dict[date, int]] = {}
    for record_facility, record_medicine, consumed_on, quantity in consumption_query.all():
        if scenario is not None:
            factor, scope_facility, scope_medicine = scenario
            if (
                (scope_facility is None or record_facility == scope_facility)
                and (scope_medicine is None or record_medicine == scope_medicine)
            ):
                quantity = max(0, int(round(quantity * factor)))
        key = (record_facility, record_medicine)
        if record_facility not in facilities or record_medicine not in medicines:
            continue
        days = history.setdefault(key, {})
        days[consumed_on] = days.get(consumed_on, 0) + quantity

    stock_query = (
        db.query(
            models.InventoryBatch.facility_id,
            models.InventoryBatch.medicine_id,
            func.sum(models.InventoryBatch.quantity),
        )
        .filter(models.InventoryBatch.expiry_date >= today)
        .group_by(
            models.InventoryBatch.facility_id,
            models.InventoryBatch.medicine_id,
        )
    )
    if facility_id is not None:
        stock_query = stock_query.filter(
            models.InventoryBatch.facility_id == facility_id
        )
    if medicine_id is not None:
        stock_query = stock_query.filter(
            models.InventoryBatch.medicine_id == medicine_id
        )
    stock = {
        (stock_facility, stock_medicine): int(quantity or 0)
        for stock_facility, stock_medicine, quantity in stock_query.all()
    }

    predictions: List[StockoutPrediction] = []
    for key in sorted(set(history) | set(stock)):
        pair_facility_id, pair_medicine_id = key
        facility = facilities.get(pair_facility_id)
        medicine = medicines.get(pair_medicine_id)
        if facility is None or medicine is None:
            continue

        day_map = history.get(key, {})
        quantities = [
            day_map.get(start + timedelta(days=offset), 0)
            for offset in range(WINDOW_DAYS)
        ]

        daily_demand = round(weighted_daily_demand(quantities), 2)
        trend = round(exponential_trend(quantities), 3)
        confidence = confidence_score(quantities)
        current_stock = stock.get(key, 0)
        days_until_stockout = (
            round(current_stock / daily_demand, 2) if daily_demand > 0 else None
        )
        risk = risk_level(days_until_stockout)
        lead_time = medicine.supplier_lead_time_days
        will_run_out = (
            days_until_stockout is not None and days_until_stockout < lead_time
        )

        predictions.append(
            StockoutPrediction(
                facility_id=pair_facility_id,
                facility_name=facility.name,
                facility_type=facility.facility_type,
                medicine_id=pair_medicine_id,
                medicine_name=medicine.name,
                current_stock=current_stock,
                daily_demand=daily_demand,
                trend_per_day=trend,
                days_until_stockout=days_until_stockout,
                risk_level=risk,
                confidence=confidence,
                lead_time_days=lead_time,
                will_run_out_before_replenishment=will_run_out,
            )
        )

    predictions.sort(
        key=lambda prediction: (
            RISK_ORDER[prediction.risk_level],
            prediction.days_until_stockout
            if prediction.days_until_stockout is not None
            else float("inf"),
            prediction.facility_name,
        )
    )
    if key is not None:
        if len(_CACHE) > 128:
            _CACHE.clear()
        _CACHE[key] = predictions
    return predictions
