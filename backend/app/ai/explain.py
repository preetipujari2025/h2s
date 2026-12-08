"""Plain-English explanations built from the calculated supply numbers.

Every explanation is generated from the same figures the APIs return, so each
number can be traced back to a stockout prediction, inventory batch, transfer
proposal or procurement recommendation. Template mode is the default and needs
no network access.

Optional LLM mode: when ANTHROPIC_API_KEY is set the calculated facts are sent
to Claude to be rewritten in simple, friendly English. A rewrite is only used
if every number in it already appears in the facts; otherwise (or on any
error) the template text is kept. The model never supplies a number.
"""

import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

from .. import models
from ..generator import HISTORY_DAYS
from ..predictions.expiry import predict_expiry
from ..predictions.procurement import procurement_recommendations
from ..predictions.redistribution import (
    DONOR_SAFETY_DAYS,
    MAX_DELIVERY_KM,
    MAX_TRANSFER_UNITS,
    distance_km,
    evaluate_donors,
)
from ..predictions.stockout import predict_stockouts

LLM_URL = "https://api.anthropic.com/v1/messages"
LLM_MODEL = os.environ.get(
    "MEDISYNC_EXPLAIN_MODEL", "claude-3-5-haiku-20241022"
)
LLM_TIMEOUT = float(os.environ.get("MEDISYNC_EXPLAIN_TIMEOUT", "12"))

KINDS = ("stockout", "transfer", "expiry", "decline", "procurement")


class ExplainError(Exception):
    """Base error for explanation lookups."""


class ExplainNotFound(ExplainError):
    """The requested record does not exist."""


class ExplainBadRequest(ExplainError):
    """The explanation type or id is malformed."""


@dataclass
class Explained:
    type: str
    id: str
    title: str
    why: str
    affected: List[str]
    action: str
    risk: str
    confidence: float
    data_used: List[str]
    facts: Dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Number guard: a rewrite may only reuse numbers that are already in the facts
# ---------------------------------------------------------------------------
_NUMBER = re.compile(r"\d+(?:\.\d+)?")


def numbers_in(text: str) -> List[str]:
    return _NUMBER.findall(text)


def allowed_numbers(facts: Dict[str, Any]) -> set:
    """Every way the fact numbers may legitimately be written down."""
    allowed = set()
    for value in facts.values():
        if isinstance(value, bool) or value is None:
            continue
        if isinstance(value, (int, float)):
            for places in (0, 1, 2):
                allowed.add(("{:." + str(places) + "f}").format(float(value)))
            continue
        allowed.update(numbers_in(str(value)))
    return allowed


def numbers_match(text: str, facts: Dict[str, Any]) -> bool:
    """True when every number in `text` is one of the calculated facts."""
    if not text:
        return False
    allowed = allowed_numbers(facts)
    return all(number in allowed for number in numbers_in(text))


def _fmt(value: Optional[float], places: int = 1) -> str:
    if value is None:
        return "n/a"
    return ("{:." + str(places) + "f}").format(float(value))


def _count(number: int, word: str) -> str:
    return "{} {}".format(number, word if number == 1 else word + "s")


# ---------------------------------------------------------------------------
# Snapshot of the calculated state, shared by every explainer
# ---------------------------------------------------------------------------
class Snapshot:
    def __init__(self, db, today: Optional[date] = None):
        self.db = db
        self.today = today or date.today()
        self.predictions = predict_stockouts(db, today=self.today)
        self.by_pair = {
            (prediction.facility_id, prediction.medicine_id): prediction
            for prediction in self.predictions
        }
        self.facilities = {
            facility.id: facility
            for facility in db.query(models.Facility).all()
        }
        self.medicines = {
            medicine.id: medicine
            for medicine in db.query(models.Medicine).all()
        }
        self.batches_by_pair: Dict[Tuple[int, int], List] = {}
        for batch in db.query(models.InventoryBatch).all():
            self.batches_by_pair.setdefault(
                (batch.facility_id, batch.medicine_id), []
            ).append(batch)
        self.transfers = (
            db.query(models.Transfer)
            .filter(models.Transfer.status == "PENDING_APPROVAL")
            .all()
        )
        self.expiry_rows = predict_expiry(db, today=self.today)
        self._recommendations: Optional[List] = None

    # -- lookups -----------------------------------------------------------
    def recommendations(self) -> List:
        if self._recommendations is None:
            self._recommendations = procurement_recommendations(
                self.db, today=self.today
            )
        return self._recommendations

    def recommendation(self, facility_id: int, medicine_id: int):
        for item in self.recommendations():
            if (
                item.facility_id == facility_id
                and item.medicine_id == medicine_id
            ):
                return item
        return None

    def pending_transfer(self, to_facility_id: int, medicine_id: int):
        matches = [
            transfer
            for transfer in self.transfers
            if transfer.to_facility_id == to_facility_id
            and transfer.medicine_id == medicine_id
        ]
        return matches[0] if matches else None

    def transfer(self, transfer_id: int):
        return (
            self.db.query(models.Transfer)
            .filter(models.Transfer.id == transfer_id)
            .first()
        )

    def decision(self, prediction):
        return evaluate_donors(
            prediction,
            self.predictions,
            self.facilities,
            self.batches_by_pair,
            self.today,
        )

    # -- shared wording ----------------------------------------------------
    def data_used(self) -> List[str]:
        lead_times = [
            medicine.supplier_lead_time_days
            for medicine in self.medicines.values()
        ]
        batch_count = sum(
            len(batches) for batches in self.batches_by_pair.values()
        )
        return [
            "{} days of consumption history".format(HISTORY_DAYS),
            "{} inventory batches".format(batch_count),
            "supplier lead times of {} to {} days".format(
                min(lead_times), max(lead_times)
            ),
            "{} pending transfer proposals".format(len(self.transfers)),
        ]


# ---------------------------------------------------------------------------
# Stockout alerts
# ---------------------------------------------------------------------------
def explain_stockout(prediction, snapshot: Snapshot) -> Explained:
    facility = prediction.facility_name
    medicine = prediction.medicine_name
    stock = prediction.current_stock
    daily = prediction.daily_demand
    days = prediction.days_until_stockout
    trend = prediction.trend_per_day
    lead = prediction.lead_time_days
    pair = (prediction.facility_id, prediction.medicine_id)

    if trend >= 0.05:
        trend_text = " and demand is rising by {} units a day".format(
            _fmt(trend, 2)
        )
    elif trend <= -0.05:
        trend_text = " and demand is easing by {} units a day".format(
            _fmt(abs(trend), 2)
        )
    else:
        trend_text = ""

    if days is None:
        why = (
            "{} uses {} units of {} a day{} and holds {} units, so no "
            "stockout is projected with current demand."
        ).format(facility, _fmt(daily, 2), medicine, trend_text, stock)
    else:
        why = (
            "Demand for {} at {} runs at {} units a day{} and only {} units "
            "remain: {} days of cover against a {} day supplier lead time."
        ).format(
            medicine, facility, _fmt(daily, 2), trend_text, stock,
            _fmt(days), lead,
        )

    pending = snapshot.pending_transfer(
        prediction.facility_id, prediction.medicine_id
    )
    recommendation = snapshot.recommendation(*pair)
    donor_decision = None
    if prediction.risk_level != "LOW" or pending is not None:
        donor_decision = snapshot.decision(prediction)

    facts: Dict[str, Any] = {
        "facility": facility,
        "medicine": medicine,
        "current_stock": stock,
        "daily_demand": round(daily, 2),
        "trend_per_day": round(trend, 2),
        "days_until_stockout": None if days is None else round(days, 1),
        "risk_level": prediction.risk_level,
        "lead_time_days": lead,
        "confidence": round(prediction.confidence, 2),
        "safety_stock_days": DONOR_SAFETY_DAYS,
        "max_delivery_km": MAX_DELIVERY_KM,
        "max_transfer_units": MAX_TRANSFER_UNITS,
    }

    affected = [facility]
    if pending is not None:
        donor_name = snapshot.facilities[pending.from_facility_id].name
        lift = pending.quantity / daily if daily > 0 else 0.0
        affected.append(donor_name)
        action = (
            "Approve transfer {}: {} units from {} ({} km, {} hours in "
            "transit). It adds about {} days of cover."
        ).format(
            pending.id, pending.quantity, donor_name,
            _fmt(pending.distance_km), _fmt(pending.eta_hours), _fmt(lift),
        )
        facts.update(
            {
                "pending_transfer_id": pending.id,
                "pending_transfer_units": pending.quantity,
                "pending_transfer_from": donor_name,
                "pending_transfer_distance_km": round(
                    pending.distance_km, 2
                ),
                "pending_transfer_eta_hours": round(pending.eta_hours, 1),
                "cover_gained_days": round(lift, 1),
            }
        )
    elif recommendation is not None and recommendation.recommended_quantity > 0:
        action = (
            "Place a supplier order for {} units of {} from {} by {}; it "
            "arrives {}. Source: {}."
        ).format(
            recommendation.recommended_quantity,
            medicine,
            recommendation.supplier,
            recommendation.order_by_date,
            recommendation.expected_arrival_date,
            recommendation.source,
        )
        facts.update(
            {
                "order_quantity": recommendation.recommended_quantity,
                "order_by_date": str(recommendation.order_by_date),
                "expected_arrival_date": str(
                    recommendation.expected_arrival_date
                ),
                "supplier": recommendation.supplier,
                "order_source": recommendation.source,
            }
        )
    elif donor_decision is not None and donor_decision.donor is not None:
        donor = donor_decision.donor
        affected.append(donor.facility_name)
        action = (
            "Generate a transfer proposal: {} is the best donor, {} km away "
            "with {} days of cover, and it keeps {} days of safety stock."
        ).format(
            donor.facility_name, _fmt(donor.distance_km),
            _fmt(donor.days_of_cover), _fmt(DONOR_SAFETY_DAYS, 0),
        )
        facts.update(
            {
                "donor": donor.facility_name,
                "donor_distance_km": round(donor.distance_km, 2),
                "donor_cover_days": round(
                    min(donor.days_of_cover, 999.0), 1
                ),
            }
        )
    else:
        action = (
            "No donor within {} km can spare stock; the supplier order is "
            "the only route."
        ).format(_fmt(MAX_DELIVERY_KM, 0))

    if days is None:
        risk = (
            "No stockout projected: {} units at {} units a day is {} days "
            "of cover."
        ).format(stock, _fmt(daily, 2), _fmt(daily and stock / daily))
    elif lead > days:
        risk = (
            "Stock runs out in {} days, {} days before a supplier delivery "
            "could arrive; {} units are exposed."
        ).format(_fmt(days), _fmt(lead - days), stock)
        facts["days_short_of_delivery"] = round(lead - days, 1)
    else:
        risk = (
            "Stock runs out in {} days, {} days after a {} day supplier "
            "delivery could arrive; {} units are exposed."
        ).format(_fmt(days), _fmt(lead - days), lead, stock)
        facts["days_of_spare_cover"] = round(lead - days, 1)

    return Explained(
        type="stockout",
        id="{}-{}".format(prediction.facility_id, prediction.medicine_id),
        title="Stockout risk: {} at {}".format(medicine, facility),
        why=why,
        affected=affected,
        action=action,
        risk=risk,
        confidence=round(prediction.confidence, 2),
        data_used=snapshot.data_used(),
        facts=facts,
    )


# ---------------------------------------------------------------------------
# Transfer proposals
# ---------------------------------------------------------------------------
def explain_transfer(transfer, snapshot: Snapshot) -> Explained:
    recipient = snapshot.by_pair.get(
        (transfer.to_facility_id, transfer.medicine_id)
    )
    donor_prediction = snapshot.by_pair.get(
        (transfer.from_facility_id, transfer.medicine_id)
    )
    from_name = snapshot.facilities[transfer.from_facility_id].name
    to_name = snapshot.facilities[transfer.to_facility_id].name
    medicine = snapshot.medicines[transfer.medicine_id].name

    daily = recipient.daily_demand if recipient else 0.0
    days = recipient.days_until_stockout if recipient else None
    lead = recipient.lead_time_days if recipient else 0
    stock = recipient.current_stock if recipient else 0
    lift = transfer.quantity / daily if daily > 0 else 0.0

    why = (
        "{} runs at {} units a day with {} units left, so it has {} days of "
        "cover against a {} day supplier lead time. {} units are available at "
        "{}."
    ).format(
        to_name, _fmt(daily, 2), stock, _fmt(days), lead,
        transfer.quantity, from_name,
    )

    decision = snapshot.decision(recipient) if recipient else None
    chosen = None
    if decision is not None:
        chosen = next(
            (
                match
                for match in decision.alternatives
                if match.facility_id == transfer.from_facility_id
            ),
            None,
        )
    alternatives = []
    if decision is not None:
        alternatives = [
            match
            for match in decision.alternatives
            if match.facility_id != transfer.from_facility_id
        ]

    facts: Dict[str, Any] = {
        "transfer_id": transfer.id,
        "from_facility": from_name,
        "to_facility": to_name,
        "medicine": medicine,
        "quantity": transfer.quantity,
        "distance_km": round(transfer.distance_km, 2),
        "eta_hours": round(transfer.eta_hours, 1),
        "daily_demand": round(daily, 2),
        "current_stock": stock,
        "days_until_stockout": None if days is None else round(days, 1),
        "lead_time_days": lead,
        "cover_gained_days": round(lift, 1),
        "safety_stock_days": DONOR_SAFETY_DAYS,
        "confidence": round(recipient.confidence if recipient else 0.8, 2),
    }

    if chosen is not None and chosen.expiry_units > 0:
        because = "{} of its units would otherwise expire unused".format(
            chosen.expiry_units
        )
        facts["chosen_expiry_units"] = chosen.expiry_units
    elif chosen is not None:
        because = "it is {} km away and holds {} days of cover".format(
            _fmt(chosen.distance_km), _fmt(chosen.days_of_cover)
        )
    else:
        because = "it has stock this medicine can be moved from"

    if alternatives:
        passed_over = alternatives[0]
        action = (
            "Send {} units from {} ({} km, {} hours). {} was chosen over {} "
            "because {}; it still keeps {} days of safety stock for the stock "
            "it uses."
        ).format(
            transfer.quantity, from_name, _fmt(transfer.distance_km),
            _fmt(transfer.eta_hours), from_name,
            passed_over.facility_name, because,
            _fmt(DONOR_SAFETY_DAYS, 0),
        )
        facts.update(
            {
                "alternative_facility": passed_over.facility_name,
                "alternative_distance_km": round(passed_over.distance_km, 2),
                "alternative_cover_days": round(
                    min(passed_over.days_of_cover, 999.0), 1
                ),
                "alternative_expiry_units": passed_over.expiry_units,
            }
        )
    else:
        action = (
            "Send {} units from {} ({} km, {} hours). No other facility can "
            "spare this medicine, and {} keeps {} days of safety stock for the "
            "stock it uses."
        ).format(
            transfer.quantity, from_name, _fmt(transfer.distance_km),
            _fmt(transfer.eta_hours), from_name,
            _fmt(DONOR_SAFETY_DAYS, 0),
        )

    after = (days or 0.0) + lift
    risk = (
        "Without it, {} runs out in {} days. The {} units add about {} days "
        "of cover, taking it to {} days."
    ).format(to_name, _fmt(days), transfer.quantity, _fmt(lift), _fmt(after))
    facts["cover_after_days"] = round(after, 1)

    if donor_prediction is not None:
        facts["donor_cover_days"] = round(
            min(donor_prediction.days_until_stockout or 0.0, 999.0), 1
        )

    return Explained(
        type="transfer",
        id=str(transfer.id),
        title="Transfer: {} to {} ({})".format(
            from_name, to_name, medicine
        ),
        why=why,
        affected=[to_name, from_name],
        action=action,
        risk=risk,
        confidence=round(
            recipient.confidence if recipient else 0.8, 2
        ),
        data_used=snapshot.data_used(),
        facts=facts,
    )


# ---------------------------------------------------------------------------
# Expiry risk
# ---------------------------------------------------------------------------
def explain_expiry(row, snapshot: Snapshot) -> Explained:
    pair = (row.facility_id, row.medicine_id)
    prediction = snapshot.by_pair.get(pair)
    transfer = next(
        (
            item
            for item in snapshot.transfers
            if item.batch_id == row.batch_id
        ),
        None,
    )

    if row.expected_wastage_units <= 0:
        why = (
            "Batch {} at {} holds {} units of {} expiring in {} days. At {} "
            "units a day the facility will use all {} units before then."
        ).format(
            row.batch_number, row.facility_name, row.quantity,
            row.medicine_name, row.days_to_expiry,
            _fmt(row.daily_demand, 2), row.quantity,
        )
    else:
        why = (
            "Batch {} at {} holds {} units of {} expiring in {} days. At {} "
            "units a day the facility will use about {} units before then, "
            "leaving {} units unused."
        ).format(
            row.batch_number, row.facility_name, row.quantity,
            row.medicine_name, row.days_to_expiry,
            _fmt(row.daily_demand, 2),
            _fmt(row.units_used_before_expiry),
            _fmt(row.expected_wastage_units),
        )

    facts: Dict[str, Any] = {
        "batch_number": row.batch_number,
        "facility": row.facility_name,
        "medicine": row.medicine_name,
        "quantity": row.quantity,
        "expiry_date": str(row.expiry_date),
        "days_to_expiry": row.days_to_expiry,
        "daily_demand": round(row.daily_demand, 2),
        "units_used_before_expiry": round(
            row.units_used_before_expiry, 1
        ),
        "wastage_units": round(row.expected_wastage_units, 1),
        "wastage_value": round(row.wastage_value, 2),
        "confidence": round(
            prediction.confidence if prediction else 0.8, 2
        ),
    }

    action = row.recommended_action
    affected = [row.facility_name]
    if transfer is not None:
        destination = snapshot.facilities[transfer.to_facility_id].name
        affected.append(destination)
        action = "{} (transfer {}, {} km, {} hours in transit).".format(
            row.recommended_action, transfer.id,
            _fmt(transfer.distance_km), _fmt(transfer.eta_hours),
        )
        facts.update(
            {
                "transfer_id": transfer.id,
                "transfer_to": destination,
                "transfer_distance_km": round(transfer.distance_km, 2),
                "transfer_eta_hours": round(transfer.eta_hours, 1),
            }
        )
    elif row.days_to_expiry > 0:
        action = "{}; the units the facility will actually use are untouched.".format(
            row.recommended_action
        )

    if row.expected_wastage_units <= 0:
        risk = (
            "No wastage is projected: the batch is used before it expires in "
            "{} days."
        ).format(row.days_to_expiry)
    else:
        risk = (
            "If nothing is done, {} units worth ₹{} are lost in {} "
            "days."
        ).format(
            _fmt(row.expected_wastage_units), _fmt(row.wastage_value, 2),
            row.days_to_expiry,
        )

    return Explained(
        type="expiry",
        id=str(row.batch_id),
        title="Expiry risk: {} at {}".format(
            row.medicine_name, row.facility_name
        ),
        why=why,
        affected=affected,
        action=action,
        risk=risk,
        confidence=round(prediction.confidence if prediction else 0.8, 2),
        data_used=snapshot.data_used(),
        facts=facts,
    )


# ---------------------------------------------------------------------------
# Declined transfers
# ---------------------------------------------------------------------------
_DECLINE_REASONS = {
    "too_far": "it is {} km away, beyond the {} km delivery limit",
    "below_safety_stock": (
        "its {} days of cover sit inside the {} day donor safety stock"
    ),
    "expires_before_arrival": (
        "its batches expire before the {} hour delivery run arrives"
    ),
    "quantity_too_small": "it has no surplus above its own safety stock",
}


def explain_decline(
    shortage_facility_id: int,
    medicine_id: int,
    donor_facility_id: int,
    snapshot: Snapshot,
) -> Explained:
    shortage = snapshot.by_pair.get((shortage_facility_id, medicine_id))
    if shortage is None:
        raise ExplainNotFound("No stockout record for this facility/medicine")
    decision = snapshot.decision(shortage)
    decline = next(
        (
            item
            for item in decision.declines
            if item.facility_id == donor_facility_id
        ),
        None,
    )
    if decline is None:
        raise ExplainNotFound(
            "{} was not declined for this shortage; it is a viable donor".format(
                snapshot.facilities[donor_facility_id].name
            )
        )

    donor = snapshot.facilities[decline.facility_id]
    medicine = snapshot.medicines[medicine_id].name
    donor_batches = snapshot.batches_by_pair.get(
        (donor_facility_id, medicine_id), []
    )
    donor_stock = sum(batch.quantity for batch in donor_batches)
    donor_daily = (
        snapshot.by_pair.get((donor_facility_id, medicine_id))
    )
    donor_daily = donor_daily.daily_demand if donor_daily else 0.0
    cover = decline.days_of_cover or 0.0

    template = _DECLINE_REASONS[decline.reason]
    if decline.reason == "too_far":
        reason_text = template.format(
            _fmt(decline.distance_km), _fmt(MAX_DELIVERY_KM, 0)
        )
    elif decline.reason == "below_safety_stock":
        reason_text = template.format(
            _fmt(cover), _fmt(DONOR_SAFETY_DAYS, 0)
        )
    elif decline.reason == "expires_before_arrival":
        hours = distance_km(
            donor.latitude, donor.longitude,
            snapshot.facilities[shortage_facility_id].latitude,
            snapshot.facilities[shortage_facility_id].longitude,
        )
        reason_text = template.format(_fmt(hours / 25 + 2))
    else:
        reason_text = template

    why = (
        "{} holds {} units of {} at {} units a day ({} days of cover), but {}."
    ).format(
        donor.name, donor_stock, medicine, _fmt(donor_daily, 2),
        _fmt(cover), reason_text,
    )

    facts: Dict[str, Any] = {
        "donor_facility": donor.name,
        "shortage_facility": shortage.facility_name,
        "medicine": medicine,
        "donor_stock": donor_stock,
        "donor_daily_demand": round(donor_daily, 2),
        "donor_cover_days": round(cover, 1),
        "distance_km": round(decline.distance_km, 2),
        "max_delivery_km": MAX_DELIVERY_KM,
        "safety_stock_days": DONOR_SAFETY_DAYS,
        "decline_reason": decline.reason,
        "days_until_stockout": (
            None
            if shortage.days_until_stockout is None
            else round(shortage.days_until_stockout, 1)
        ),
        "current_stock": shortage.current_stock,
        "shortage_daily_demand": round(shortage.daily_demand, 2),
        "confidence": round(shortage.confidence, 2),
    }

    recommendation = snapshot.recommendation(
        shortage_facility_id, medicine_id
    )
    if recommendation is not None and recommendation.recommended_quantity > 0:
        action = (
            "Procurement is the remaining route: order {} units from {} by "
            "{}; it arrives {}. Source: {}."
        ).format(
            recommendation.recommended_quantity,
            recommendation.supplier,
            recommendation.order_by_date,
            recommendation.expected_arrival_date,
            recommendation.source,
        )
        facts.update(
            {
                "order_quantity": recommendation.recommended_quantity,
                "supplier": recommendation.supplier,
                "order_by_date": str(recommendation.order_by_date),
                "expected_arrival_date": str(
                    recommendation.expected_arrival_date
                ),
                "order_source": recommendation.source,
            }
        )
    elif decision.donor is not None:
        action = (
            "Use {} instead: it is {} km away with {} days of cover."
        ).format(
            decision.donor.facility_name,
            _fmt(decision.donor.distance_km),
            _fmt(decision.donor.days_of_cover),
        )
        facts.update(
            {
                "alternative_facility": decision.donor.facility_name,
                "alternative_distance_km": round(
                    decision.donor.distance_km, 2
                ),
            }
        )
    else:
        action = "No donor is reachable, so a supplier order is required."

    risk = (
        "{} runs out in {} days at {} units a day with {} left."
    ).format(
        shortage.facility_name,
        _fmt(shortage.days_until_stockout),
        _fmt(shortage.daily_demand, 2),
        _count(shortage.current_stock, "unit"),
    )

    return Explained(
        type="decline",
        id="{}-{}-{}".format(
            shortage_facility_id, medicine_id, donor_facility_id
        ),
        title="Declined transfer: {} to {}".format(
            donor.name, shortage.facility_name
        ),
        why=why,
        affected=[shortage.facility_name, donor.name],
        action=action,
        risk=risk,
        confidence=round(shortage.confidence, 2),
        data_used=snapshot.data_used(),
        facts=facts,
    )


# ---------------------------------------------------------------------------
# Procurement recommendations
# ---------------------------------------------------------------------------
def explain_procurement(recommendation, snapshot: Snapshot) -> Explained:
    medicine = snapshot.medicines[recommendation.medicine_id]
    daily = recommendation.daily_demand
    days = recommendation.days_until_stockout
    lead = medicine.supplier_lead_time_days

    cover_text = "{} holds {} of {} at {} units a day ({} days of cover).".format(
        recommendation.facility_name,
        _count(recommendation.current_stock, "unit"),
        recommendation.medicine_name,
        _fmt(daily, 2),
        _fmt(days),
    )
    if recommendation.incoming_transfers > 0 or recommendation.incoming_orders > 0:
        cover_text += (
            " {} units are promised by pending transfers and {} by approved "
            "orders."
        ).format(
            recommendation.incoming_transfers,
            recommendation.incoming_orders,
        )
    why = cover_text

    facts: Dict[str, Any] = {
        "facility": recommendation.facility_name,
        "medicine": recommendation.medicine_name,
        "current_stock": recommendation.current_stock,
        "daily_demand": round(daily, 2),
        "trend_per_day": round(recommendation.trend_per_day, 2),
        "days_until_stockout": None if days is None else round(days, 1),
        "lead_time_days": lead,
        "reorder_point": round(recommendation.reorder_point, 2),
        "incoming_transfers": recommendation.incoming_transfers,
        "incoming_orders": recommendation.incoming_orders,
        "recommended_quantity": recommendation.recommended_quantity,
        "estimated_cost": round(recommendation.estimated_cost, 2),
        "order_by_date": str(recommendation.order_by_date),
        "expected_arrival_date": str(recommendation.expected_arrival_date),
        "urgency": recommendation.urgency,
        "source": recommendation.source,
        "safety_stock_days": 7,
        "max_delivery_km": MAX_DELIVERY_KM,
        "confidence": round(
            (
                snapshot.by_pair.get(
                    (recommendation.facility_id, recommendation.medicine_id)
                ).confidence
                if snapshot.by_pair.get(
                    (recommendation.facility_id, recommendation.medicine_id)
                )
                else 0.8
            ),
            2,
        ),
    }

    if recommendation.recommended_quantity > 0:
        action = (
            "Order {} units from {} by {} for ₹{}; it arrives {}. "
            "Urgency: {}. Source: {}."
        ).format(
            recommendation.recommended_quantity,
            recommendation.supplier,
            recommendation.order_by_date,
            _fmt(recommendation.estimated_cost, 2),
            recommendation.expected_arrival_date,
            recommendation.urgency,
            recommendation.source,
        )
        if recommendation.incoming_transfers > 0:
            action += (
                " Transfers cover part of the gap, so only the remaining {} "
                "units are ordered."
            ).format(recommendation.recommended_quantity)
        else:
            action += (
                " No facility within {} km can spare this medicine, so a "
                "supplier order is the only route."
            ).format(_fmt(MAX_DELIVERY_KM, 0))
    else:
        action = (
            "No order needed: transfers already cover the gap ({} units "
            "inbound)."
        ).format(recommendation.incoming_transfers)

    if days is None:
        risk = "No stockout projected at current demand."
    elif lead > days:
        risk = (
            "Stock runs out in {} days while a delivery takes {} days: {} "
            "days short, so {} units must be sourced now."
        ).format(
            _fmt(days), lead, _fmt(lead - days),
            recommendation.recommended_quantity,
        )
        facts["days_short_of_delivery"] = round(lead - days, 1)
    else:
        risk = (
            "Stock runs out in {} days while a delivery takes {} days, so "
            "there are {} days of margin; waiting costs ₹{} of cover."
        ).format(
            _fmt(days), lead, _fmt(lead - days),
            _fmt(recommendation.estimated_cost, 2),
        )
        facts["days_of_spare_cover"] = round(lead - days, 1)

    return Explained(
        type="procurement",
        id="{}-{}".format(
            recommendation.facility_id, recommendation.medicine_id
        ),
        title="Procurement: {} at {}".format(
            recommendation.medicine_name, recommendation.facility_name
        ),
        why=why,
        affected=[recommendation.facility_name],
        action=action,
        risk=risk,
        confidence=facts["confidence"],
        data_used=snapshot.data_used()
        + [
            "{} approved purchase orders".format(
                len(
                    [
                        order
                        for order in snapshot.db.query(
                            models.PurchaseOrder
                        ).all()
                        if order.status == "APPROVED"
                    ]
                )
            )
        ],
        facts=facts,
    )


# ---------------------------------------------------------------------------
# Dispatch
# ---------------------------------------------------------------------------
def _pair(key: str) -> Tuple[int, int]:
    parts = key.split("-")
    if len(parts) != 2:
        raise ExplainBadRequest(
            "id must look like <facility_id>-<medicine_id>"
        )
    try:
        return int(parts[0]), int(parts[1])
    except ValueError:
        raise ExplainBadRequest(
            "id must look like <facility_id>-<medicine_id>"
        )


def _build(kind: str, key: str, snapshot: Snapshot) -> Explained:
    kind = kind.strip().lower()
    if kind not in KINDS:
        raise ExplainBadRequest(
            "type must be one of " + ", ".join(KINDS)
        )

    if kind == "stockout":
        facility_id, medicine_id = _pair(key)
        prediction = snapshot.by_pair.get((facility_id, medicine_id))
        if prediction is None:
            raise ExplainNotFound("No stockout record for {}".format(key))
        return explain_stockout(prediction, snapshot)

    if kind == "procurement":
        facility_id, medicine_id = _pair(key)
        recommendation = snapshot.recommendation(facility_id, medicine_id)
        if (
            recommendation is None
            or recommendation.recommended_quantity <= 0
        ):
            raise ExplainNotFound(
                "No procurement recommendation for {}".format(key)
            )
        return explain_procurement(recommendation, snapshot)

    if kind == "transfer":
        try:
            transfer_id = int(key)
        except ValueError:
            raise ExplainBadRequest("id must be a transfer id")
        transfer = snapshot.transfer(transfer_id)
        if transfer is None:
            raise ExplainNotFound(
                "Transfer {} not found".format(transfer_id)
            )
        return explain_transfer(transfer, snapshot)

    if kind == "expiry":
        try:
            batch_id = int(key)
        except ValueError:
            raise ExplainBadRequest("id must be an inventory batch id")
        row = next(
            (item for item in snapshot.expiry_rows if item.batch_id == batch_id),
            None,
        )
        if row is None:
            raise ExplainNotFound(
                "Batch {} has no expiry projection".format(batch_id)
            )
        return explain_expiry(row, snapshot)

    # decline: <shortage facility>-<medicine>-<donor facility>
    parts = key.split("-")
    if len(parts) != 3:
        raise ExplainBadRequest(
            "id must look like <shortage_facility>-<medicine>-<donor>"
        )
    try:
        shortage_id, medicine_id, donor_id = (int(part) for part in parts)
    except ValueError:
        raise ExplainBadRequest(
            "id must look like <shortage_facility>-<medicine>-<donor>"
        )
    return explain_decline(shortage_id, medicine_id, donor_id, snapshot)


def render(explained: Explained) -> str:
    return (
        "WHY: {why}\n"
        "AFFECTED: {affected}\n"
        "ACTION: {action}\n"
        "RISK: {risk}\n"
        "CONFIDENCE: {confidence:.2f}"
    ).format(
        why=explained.why,
        affected=", ".join(explained.affected),
        action=explained.action,
        risk=explained.risk,
        confidence=explained.confidence,
    )


# ---------------------------------------------------------------------------
# Optional LLM rewrite (facts only, numbers verified)
# ---------------------------------------------------------------------------
def _llm_prompt(explained: Explained) -> str:
    return (
        "You explain hospital medicine supply to a busy pharmacist. Rewrite "
        "the facts below as 3 short, friendly sentences in plain English.\n"
        "Rules: use ONLY these facts; never add, estimate or round a new "
        "number; keep every number exactly as written; do not use bullet "
        "points.\n"
        "FACTS:\n{}"
    ).format(json.dumps(explained.facts, indent=2, default=str))


def llm_rewrite(explained: Explained) -> Optional[str]:
    """The model's rewrite, or None when unavailable or unsafe to use."""
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        return None
    payload = json.dumps(
        {
            "model": LLM_MODEL,
            "max_tokens": 400,
            "messages": [{"role": "user", "content": _llm_prompt(explained)}],
        }
    ).encode("utf-8")
    request = urllib.request.Request(
        LLM_URL,
        data=payload,
        method="POST",
        headers={
            "content-type": "application/json",
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=LLM_TIMEOUT) as response:
            body = json.load(response)
        text = body["content"][0]["text"].strip()
    except (urllib.error.URLError, KeyError, IndexError, ValueError, OSError):
        return None
    if not text or not numbers_match(text, explained.facts):
        return None
    return text


def explain(
    kind: str,
    key: str,
    db,
    today: Optional[date] = None,
) -> Dict[str, Any]:
    snapshot = Snapshot(db, today=today)
    explained = _build(kind, key, snapshot)
    narrative = render(explained)
    mode = "template"
    rewrite = llm_rewrite(explained)
    # The guard is applied here as well as inside llm_rewrite: only text whose
    # numbers all come from the facts may replace the template.
    if rewrite and numbers_match(rewrite, explained.facts):
        narrative = rewrite
        mode = "llm"
    return {
        "type": explained.type,
        "id": explained.id,
        "title": explained.title,
        "why": explained.why,
        "affected": explained.affected,
        "action": explained.action,
        "risk": explained.risk,
        "confidence": explained.confidence,
        "data_used": explained.data_used,
        "facts": explained.facts,
        "narrative": narrative,
        "mode": mode,
    }


# ---------------------------------------------------------------------------
# Questions ("/api/ask")
# ---------------------------------------------------------------------------
def _normalise(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", text.lower())


def _facility_aliases(facilities) -> List[Tuple[str, models.Facility]]:
    aliases = []
    for facility in facilities:
        words = [
            word
            for word in _normalise(facility.name).split()
            if len(word) >= 4
        ]
        if words:
            aliases.append((words[0], facility))
    return aliases


def _mentioned_facilities(question: str, facilities) -> List[models.Facility]:
    found = []
    for alias, facility in _facility_aliases(facilities):
        if alias in question and facility not in found:
            found.append(facility)
    return found


def _mentioned_medicine(question: str, medicines) -> Optional[models.Medicine]:
    for medicine in medicines:
        keyword = _normalise(medicine.name).split()[0]
        if len(keyword) >= 3 and keyword in question:
            return medicine
    return None


def _answer_risk(
    medicine, snapshot: Snapshot
) -> Dict[str, Any]:
    at_risk = [
        prediction
        for prediction in snapshot.predictions
        if prediction.medicine_id == medicine.id
        and prediction.risk_level in ("CRITICAL", "HIGH")
        and prediction.days_until_stockout is not None
    ]
    at_risk.sort(key=lambda prediction: prediction.days_until_stockout)
    facts: Dict[str, Any] = {"medicine": medicine.name}
    if not at_risk:
        return {
            "answered": True,
            "intent": "medicine_risk",
            "answer": (
                "No facility is projected to run out of {} in the near term: "
                "every pair has more than 20 days of cover."
            ).format(medicine.name),
            "facts": facts,
        }

    parts = []
    for prediction in at_risk:
        parts.append(
            "{} has {} units at {} units a day ({} days of cover)".format(
                prediction.facility_name,
                prediction.current_stock,
                _fmt(prediction.daily_demand, 2),
                _fmt(prediction.days_until_stockout),
            )
        )
        transfer = snapshot.pending_transfer(
            prediction.facility_id, prediction.medicine_id
        )
        if transfer is not None:
            parts[-1] += (
                "; a transfer of {} units from {} is already proposed".format(
                    transfer.quantity,
                    snapshot.facilities[transfer.from_facility_id].name,
                )
            )
        facts["facility_{}".format(prediction.facility_id)] = (
            prediction.facility_name
        )
        facts["days_{}".format(prediction.facility_id)] = round(
            prediction.days_until_stockout, 1
        )
        facts["stock_{}".format(prediction.facility_id)] = (
            prediction.current_stock
        )
        facts["daily_{}".format(prediction.facility_id)] = round(
            prediction.daily_demand, 2
        )

    answer = "{} {}: {}.".format(
        "Facilities that may run out of",
        medicine.name,
        "; ".join(parts),
    )
    if any(
        prediction.days_until_stockout > 7 for prediction in at_risk
    ):
        answer += (
            " Only stock running out within 7 days needs action this week; the "
            "rest is early warning."
        )
    return {
        "answered": True,
        "intent": "medicine_risk",
        "answer": answer,
        "facts": facts,
    }


def answer_question(
    db, question: str, today: Optional[date] = None
) -> Dict[str, Any]:
    snapshot = Snapshot(db, today=today)
    text = _normalise(question)
    facilities = list(snapshot.facilities.values())
    mentioned = _mentioned_facilities(text, facilities)
    medicine = _mentioned_medicine(text, snapshot.medicines.values())

    if not text.strip():
        return {
            "answered": False,
            "intent": "empty",
            "answer": "Ask a question about stock risk, transfers or procurement.",
            "facts": {},
        }

    # Why was this transfer or donor chosen?
    if "transfer" in text or "pick" in text or "chose" in text:
        if len(mentioned) >= 2:
            pair = [
                transfer
                for transfer in snapshot.transfers
                if {transfer.from_facility_id, transfer.to_facility_id}
                == {mentioned[0].id, mentioned[1].id}
            ]
            if pair:
                explained = explain_transfer(pair[0], snapshot)
                return {
                    "answered": True,
                    "intent": "transfer_choice",
                    "answer": "{} {} {}".format(
                        explained.why, explained.action, explained.risk
                    ),
                    "facts": explained.facts,
                    "data_used": explained.data_used,
                }
        # Why was something NOT transferred?
        if medicine is not None and mentioned:
            shortage = snapshot.by_pair.get(
                (mentioned[0].id, medicine.id)
            )
            if shortage is not None:
                decision = snapshot.decision(shortage)
                if (
                    decision.donor is None
                    and decision.declines
                ):
                    nearest = min(
                        decision.declines,
                        key=lambda decline: decline.distance_km,
                    )
                    explained = explain_decline(
                        shortage.facility_id,
                        medicine.id,
                        nearest.facility_id,
                        snapshot,
                    )
                    return {
                        "answered": True,
                        "intent": "declined_transfer",
                        "answer": "{} {} {}".format(
                            explained.why,
                            explained.action,
                            explained.risk,
                        ),
                        "facts": explained.facts,
                        "data_used": explained.data_used,
                    }

    # Which facilities may run out of a medicine?
    if medicine is not None and any(
        word in text
        for word in ("run out", "stockout", "stock out", "short", "risk")
    ):
        result = _answer_risk(medicine, snapshot)
        result["data_used"] = snapshot.data_used()
        return result

    # Which medicine is short at a named facility?
    if mentioned:
        shortage = next(
            (
                prediction
                for prediction in snapshot.predictions
                if prediction.facility_id == mentioned[0].id
                and prediction.risk_level in ("CRITICAL", "HIGH", "MEDIUM")
                and prediction.days_until_stockout is not None
            ),
            None,
        )
        if shortage is not None:
            explained = explain_stockout(shortage, snapshot)
            return {
                "answered": True,
                "intent": "facility_risk",
                "answer": "{} {} {}".format(
                    explained.why, explained.action, explained.risk
                ),
                "facts": explained.facts,
                "data_used": explained.data_used,
            }

    return {
        "answered": False,
        "intent": "unknown",
        "answer": (
            "I cannot answer that from the current data. I can explain "
            "stockout risk for a medicine, why a transfer donor was chosen, "
            "why a transfer was declined, expiry waste and procurement "
            "orders."
        ),
        "facts": {},
        "data_used": snapshot.data_used(),
    }
