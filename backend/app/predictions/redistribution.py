"""Redistribution matching: move stock from a surplus facility to a shortage.

A donor must be a low-risk pair for the same medicine at another facility,
holding more than the safety stock of cover. Distance is capped by a config
value (no minimum), and stock must still be usable when the delivery run
arrives. Every rejected candidate keeps a reason so alerts can explain why a
donation was declined.
"""

import json
import os
from dataclasses import dataclass, field
from datetime import date, datetime
from math import asin, ceil, cos, radians, sin, sqrt
from types import SimpleNamespace
from typing import Dict, List, Optional, Tuple

from .. import models
from ..cache import bump
from .stockout import RISK_ORDER, StockoutPrediction, predict_stockouts

# Redistribution configuration (override with environment variables).
MAX_DELIVERY_KM = float(os.environ.get("MEDISYNC_MAX_DELIVERY_KM", "25"))
CITY_SPEED_KMH = float(os.environ.get("MEDISYNC_CITY_SPEED_KMH", "25"))
HANDLING_HOURS = float(os.environ.get("MEDISYNC_HANDLING_HOURS", "2"))
DONOR_SAFETY_DAYS = float(os.environ.get("MEDISYNC_DONOR_SAFETY_DAYS", "45"))
MAX_TRANSFER_UNITS = int(os.environ.get("MEDISYNC_MAX_TRANSFER_UNITS", "100"))
TARGET_COVER_DAYS = float(
    os.environ.get("MEDISYNC_TRANSFER_TARGET_COVER_DAYS", "30")
)
NEAR_EXPIRY_DAYS = 90
AUTHORISED_ROLE = "authorised_personnel"


class TransferError(Exception):
    """Base error for transfer workflow actions."""


class TransferNotFound(TransferError):
    """The transfer does not exist."""


class TransferForbidden(TransferError):
    """The caller's role may not decide transfers."""


class TransferConflict(TransferError):
    """The transfer was already decided or cannot move stock."""


@dataclass
class DonorMatch:
    facility_id: int
    facility_name: str
    distance_km: float
    transit_hours: float
    days_of_cover: float
    spare_units: int
    near_expiry_units: int
    expiry_units: int = 0
    earliest_expiry_days: Optional[int] = None


def _batches_with_available(
    batches: List[models.InventoryBatch],
    available,
) -> List[SimpleNamespace]:
    """Read-only copies of the batches with any reserved units removed."""
    return [
        SimpleNamespace(
            id=batch.id,
            quantity=available(batch),
            expiry_date=batch.expiry_date,
        )
        for batch in batches
    ]


def _expiry_donation(
    batches: List,
    daily_demand: float,
    today: date,
    hours_in_transit: float,
) -> Tuple[int, Optional[int]]:
    """Units that would expire unused at the donor and survive the delivery.

    These units are a free donation: they cost the donor no cover it will
    actually use, so the 45-day surplus rule does not apply to them.
    """
    # Local import: expiry imports this module for the shared donor matching.
    from .expiry import fefo_allocation

    if daily_demand <= 0 or not batches:
        return 0, None
    # Normalise plain batch-like objects (tests build them by hand).
    planned = [
        SimpleNamespace(
            id=getattr(batch, "id", index),
            quantity=batch.quantity,
            expiry_date=batch.expiry_date,
        )
        for index, batch in enumerate(batches)
    ]
    wasted_units = 0.0
    earliest: Optional[int] = None
    for batch, days_to_expiry, _used, wasted, _before in fefo_allocation(
        planned, daily_demand, today
    ):
        if wasted <= 0 or days_to_expiry < 0:
            continue
        if days_to_expiry * 24 < hours_in_transit:
            continue
        wasted_units += wasted
        if earliest is None or days_to_expiry < earliest:
            earliest = days_to_expiry
    return int(round(wasted_units)), earliest


@dataclass
class DonorDecline:
    facility_id: int
    facility_name: str
    reason: str  # below_safety_stock | too_far | expires_before_arrival | quantity_too_small
    distance_km: float
    days_of_cover: Optional[float] = None


@dataclass
class DonorDecision:
    donor: Optional[DonorMatch]
    declines: List[DonorDecline] = field(default_factory=list)
    # Every workable donor, best first, so explainers can say what was passed
    # over and why.
    alternatives: List[DonorMatch] = field(default_factory=list)


def distance_km(
    latitude_a: float,
    longitude_a: float,
    latitude_b: float,
    longitude_b: float,
) -> float:
    """Great-circle distance between two points, in kilometres."""
    radius = 6371.0
    delta_lat = radians(latitude_b - latitude_a)
    delta_lon = radians(longitude_b - longitude_a)
    haversine = (
        sin(delta_lat / 2) ** 2
        + cos(radians(latitude_a))
        * cos(radians(latitude_b))
        * sin(delta_lon / 2) ** 2
    )
    return 2 * radius * asin(sqrt(haversine))


def delivery_hours(distance: float) -> float:
    """Estimated delivery time: city speed plus fixed handling at both ends."""
    return round(distance / CITY_SPEED_KMH + HANDLING_HOURS, 1)


def evaluate_donors(
    shortage: StockoutPrediction,
    predictions: List[StockoutPrediction],
    facilities: Dict[int, models.Facility],
    batches_by_pair: Dict[Tuple[int, int], List[models.InventoryBatch]],
    today: date,
) -> DonorDecision:
    """Match a shortage to the deepest surplus, explaining rejected donors."""
    shortage_facility = facilities[shortage.facility_id]
    candidates: List[DonorMatch] = []
    declines: List[DonorDecline] = []

    for candidate in predictions:
        if (
            candidate.medicine_id != shortage.medicine_id
            or candidate.facility_id == shortage.facility_id
        ):
            continue

        donor_facility = facilities[candidate.facility_id]
        distance = round(
            distance_km(
                donor_facility.latitude,
                donor_facility.longitude,
                shortage_facility.latitude,
                shortage_facility.longitude,
            ),
            2,
        )
        cover = candidate.days_until_stockout

        if distance > MAX_DELIVERY_KM:
            declines.append(
                DonorDecline(
                    facility_id=candidate.facility_id,
                    facility_name=candidate.facility_name,
                    reason="too_far",
                    distance_km=distance,
                    days_of_cover=cover,
                )
            )
            continue

        hours_in_transit = delivery_hours(distance)
        batches = batches_by_pair.get(
            (candidate.facility_id, candidate.medicine_id), []
        )
        expiry_units, earliest_expiry = _expiry_donation(
            batches, candidate.daily_demand, today, hours_in_transit
        )

        # Units that would expire unused are free to give away, even when the
        # donor's overall cover sits under the surplus rule.
        if (cover is None or cover <= DONOR_SAFETY_DAYS) and expiry_units <= 0:
            declines.append(
                DonorDecline(
                    facility_id=candidate.facility_id,
                    facility_name=candidate.facility_name,
                    reason="below_safety_stock",
                    distance_km=distance,
                    days_of_cover=cover,
                )
            )
            continue

        if expiry_units <= 0:
            usable_units = sum(
                batch.quantity
                for batch in batches
                if (batch.expiry_date - today).days * 24 >= hours_in_transit
            )
            if usable_units <= 0:
                declines.append(
                    DonorDecline(
                        facility_id=candidate.facility_id,
                        facility_name=candidate.facility_name,
                        reason="expires_before_arrival",
                        distance_km=distance,
                        days_of_cover=cover,
                    )
                )
                continue

        near_expiry = sum(
            batch.quantity
            for batch in batches
            if 0 <= (batch.expiry_date - today).days <= NEAR_EXPIRY_DAYS
        )
        surplus = int(
            candidate.current_stock - candidate.daily_demand * DONOR_SAFETY_DAYS
        )
        spare_units = max(expiry_units, near_expiry, max(0, surplus))
        if spare_units <= 0:
            declines.append(
                DonorDecline(
                    facility_id=candidate.facility_id,
                    facility_name=candidate.facility_name,
                    reason="quantity_too_small",
                    distance_km=distance,
                    days_of_cover=cover,
                )
            )
            continue

        candidates.append(
            DonorMatch(
                facility_id=candidate.facility_id,
                facility_name=candidate.facility_name,
                distance_km=distance,
                transit_hours=hours_in_transit,
                days_of_cover=(
                    cover if cover is not None else float("inf")
                ),
                spare_units=spare_units,
                near_expiry_units=near_expiry,
                expiry_units=expiry_units,
                earliest_expiry_days=earliest_expiry,
            )
        )

    # Stock that would expire unused first, then the nearest donor, then the
    # deepest surplus.
    candidates.sort(
        key=lambda match: (
            0 if match.expiry_units > 0 else 1,
            match.earliest_expiry_days or 0,
            match.distance_km,
            -match.days_of_cover,
        )
    )
    return DonorDecision(
        donor=candidates[0] if candidates else None,
        declines=declines,
        alternatives=candidates,
    )


def find_transfer_recipient(
    donor_facility_id: int,
    medicine_id: int,
    predictions: List[StockoutPrediction],
    facilities: Dict[int, models.Facility],
    batches_by_pair: Dict[Tuple[int, int], List[models.InventoryBatch]],
    today: date,
) -> Optional[StockoutPrediction]:
    """Most urgent shortage that the matcher would pull from this donor pair."""
    best: Optional[Tuple[float, StockoutPrediction]] = None
    for shortage in predictions:
        if (
            shortage.medicine_id != medicine_id
            or shortage.facility_id == donor_facility_id
            or shortage.risk_level == "LOW"
        ):
            continue
        decision = evaluate_donors(
            shortage, predictions, facilities, batches_by_pair, today
        )
        if (
            decision.donor is None
            or decision.donor.facility_id != donor_facility_id
        ):
            continue
        urgency = (
            shortage.days_until_stockout
            if shortage.days_until_stockout is not None
            else float("inf")
        )
        if best is None or urgency < best[0]:
            best = (urgency, shortage)
    return best[1] if best else None


def _units_reserved(transfer: models.Transfer) -> int:
    return transfer.quantity


def generate_transfers(db, today: Optional[date] = None) -> List[models.Transfer]:
    """Create PENDING_APPROVAL proposals for shortages and near-expiry stock."""
    # Local import: expiry imports this module for the shared donor matching.
    from .expiry import predict_expiry

    today = today or date.today()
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
    batches_by_pair: Dict[Tuple[int, int], List[models.InventoryBatch]] = {}
    batches_by_id: Dict[int, models.InventoryBatch] = {}
    for batch in db.query(models.InventoryBatch).all():
        batches_by_pair.setdefault(
            (batch.facility_id, batch.medicine_id), []
        ).append(batch)
        batches_by_id[batch.id] = batch

    reserved: Dict[int, int] = {}
    pending_batches = set()
    existing_pairs = set()
    for transfer in (
        db.query(models.Transfer)
        .filter(models.Transfer.status == "PENDING_APPROVAL")
        .all()
    ):
        reserved[transfer.batch_id] = (
            reserved.get(transfer.batch_id, 0) + _units_reserved(transfer)
        )
        pending_batches.add(transfer.batch_id)
        existing_pairs.add((transfer.to_facility_id, transfer.medicine_id))

    def available(batch: models.InventoryBatch) -> int:
        return max(0, batch.quantity - reserved.get(batch.id, 0))

    created: List[models.Transfer] = []
    created_pairs = set()
    recipient_cache: Dict[Tuple[int, int], Optional[StockoutPrediction]] = {}

    def recipient_for(
        donor_facility_id: int, medicine_id: int
    ) -> Optional[StockoutPrediction]:
        key = (donor_facility_id, medicine_id)
        if key not in recipient_cache:
            recipient_cache[key] = find_transfer_recipient(
                donor_facility_id,
                medicine_id,
                predictions,
                facilities,
                batches_by_pair,
                today,
            )
        return recipient_cache[key]

    # Shortages first: most urgent pair first, sharing donor stock fairly.
    shortages = [
        prediction
        for prediction in predictions
        if prediction.risk_level in ("CRITICAL", "HIGH")
    ]
    shortages.sort(
        key=lambda prediction: (
            RISK_ORDER[prediction.risk_level],
            prediction.days_until_stockout
            if prediction.days_until_stockout is not None
            else float("inf"),
        )
    )
    remaining_shortages: Dict[int, int] = {}
    for shortage in shortages:
        remaining_shortages[shortage.medicine_id] = (
            remaining_shortages.get(shortage.medicine_id, 0) + 1
        )

    for shortage in shortages:
        share_count = remaining_shortages[shortage.medicine_id]
        remaining_shortages[shortage.medicine_id] = share_count - 1
        if shortage.days_until_stockout is None:
            continue
        # Generating again must not queue a second proposal for the same
        # recipient and medicine; the first one is still being decided.
        if (shortage.facility_id, shortage.medicine_id) in existing_pairs:
            continue
        need = max(
            1,
            int(
                round(
                    shortage.daily_demand * TARGET_COVER_DAYS
                    - shortage.current_stock
                )
            ),
        )

        donors = []
        for candidate in predictions:
            if (
                candidate.medicine_id != shortage.medicine_id
                or candidate.facility_id == shortage.facility_id
                or candidate.daily_demand <= 0
            ):
                continue
            donor_facility = facilities[candidate.facility_id]
            shortage_facility = facilities[shortage.facility_id]
            distance = round(
                distance_km(
                    donor_facility.latitude,
                    donor_facility.longitude,
                    shortage_facility.latitude,
                    shortage_facility.longitude,
                ),
                2,
            )
            if distance > MAX_DELIVERY_KM:
                continue
            hours = delivery_hours(distance)
            donor_batches = batches_by_pair.get(
                (candidate.facility_id, candidate.medicine_id), []
            )
            available_stock = sum(available(batch) for batch in donor_batches)
            available_surplus = int(
                available_stock - candidate.daily_demand * DONOR_SAFETY_DAYS
            )
            expiry_units, earliest_expiry = _expiry_donation(
                _batches_with_available(donor_batches, available),
                candidate.daily_demand,
                today,
                hours,
            )
            if available_surplus <= 0 and expiry_units <= 0:
                continue
            donors.append(
                {
                    "cover": candidate.days_until_stockout or 0,
                    "distance": distance,
                    "hours": hours,
                    "surplus": max(0, available_surplus),
                    "expiry_units": expiry_units,
                    "earliest_expiry": earliest_expiry,
                    "donor": candidate,
                }
            )

        # Stock that would expire unused first, then distance, then surplus.
        donors.sort(
            key=lambda item: (
                0 if item["expiry_units"] > 0 else 1,
                item["earliest_expiry"] or 0,
                item["distance"],
                -item["cover"],
                item["donor"].facility_name,
            )
        )

        for candidate_donor in donors:
            donor = candidate_donor["donor"]
            distance = candidate_donor["distance"]
            hours = candidate_donor["hours"]
            surplus = candidate_donor["surplus"]
            expiry_units = candidate_donor["expiry_units"]
            donor_batches = sorted(
                batches_by_pair[(donor.facility_id, donor.medicine_id)],
                key=lambda batch: (batch.expiry_date, batch.id),
            )
            batch = next(
                (
                    option
                    for option in donor_batches
                    if available(option) > 0
                    and (option.expiry_date - today).days * 24 >= hours
                ),
                None,
            )
            if batch is None:
                continue

            if expiry_units > 0:
                # Move everything that would be wasted, even past the target
                # cover for the recipient: the alternative is throwing it away.
                quantity = min(
                    expiry_units,
                    MAX_TRANSFER_UNITS,
                    available(batch),
                )
                reason = (
                    "{} has {:.1f} days of cover. These units would otherwise "
                    "expire unused at {}."
                ).format(
                    shortage.facility_name,
                    shortage.days_until_stockout,
                    donor.facility_name,
                )
            else:
                fair_share = max(1, int(ceil(surplus / share_count)))
                quantity = min(
                    need,
                    surplus,
                    fair_share,
                    MAX_TRANSFER_UNITS,
                    available(batch),
                )
                reason = (
                    "{} has {:.1f} days of cover; {} keeps {:.0f} days of "
                    "safety stock after this transfer."
                ).format(
                    shortage.facility_name,
                    shortage.days_until_stockout,
                    donor.facility_name,
                    DONOR_SAFETY_DAYS,
                )
            if quantity <= 0:
                continue
            created_pairs.add((donor.facility_id, donor.medicine_id))
            transfer = models.Transfer(
                from_facility_id=donor.facility_id,
                to_facility_id=shortage.facility_id,
                medicine_id=shortage.medicine_id,
                batch_id=batch.id,
                quantity=quantity,
                distance_km=distance,
                eta_hours=hours,
                priority=(
                    "CRITICAL"
                    if shortage.risk_level == "CRITICAL"
                    else "HIGH"
                ),
                reason=reason,
                status="PENDING_APPROVAL",
                created_at=datetime.utcnow(),
            )
            db.add(transfer)
            created.append(transfer)
            existing_pairs.add((shortage.facility_id, shortage.medicine_id))
            reserved[batch.id] = reserved.get(batch.id, 0) + quantity
            break

    # Near-expiry surplus: lower priority than every shortage proposal.
    for row in predict_expiry(db, today=today):
        if row.status != "WILL_EXPIRE_UNUSED":
            continue
        if (row.facility_id, row.medicine_id) in created_pairs:
            continue
        donor_prediction = predictions_by_pair.get(
            (row.facility_id, row.medicine_id)
        )
        if donor_prediction is None or donor_prediction.risk_level != "LOW":
            continue
        batch = batches_by_id.get(row.batch_id)
        if batch is None or batch.id in pending_batches:
            continue
        quantity = min(
            max(1, int(round(row.expected_wastage_units))),
            available(batch),
            MAX_TRANSFER_UNITS,
        )
        if quantity <= 0:
            continue
        recipient = recipient_for(row.facility_id, row.medicine_id)
        if recipient is None:
            continue
        if (recipient.facility_id, row.medicine_id) in existing_pairs:
            continue
        donor_facility = facilities[row.facility_id]
        recipient_facility = facilities[recipient.facility_id]
        distance = round(
            distance_km(
                donor_facility.latitude,
                donor_facility.longitude,
                recipient_facility.latitude,
                recipient_facility.longitude,
            ),
            2,
        )
        if distance > MAX_DELIVERY_KM:
            continue
        transfer = models.Transfer(
            from_facility_id=row.facility_id,
            to_facility_id=recipient.facility_id,
            medicine_id=row.medicine_id,
            batch_id=batch.id,
            quantity=quantity,
            distance_km=distance,
            eta_hours=delivery_hours(distance),
            priority="EXPIRY",
            reason=(
                "Batch {} expires in {} days with {:.1f} units expected "
                "unused."
            ).format(
                row.batch_number,
                row.days_to_expiry,
                row.expected_wastage_units,
            ),
            status="PENDING_APPROVAL",
            created_at=datetime.utcnow(),
        )
        db.add(transfer)
        created.append(transfer)
        existing_pairs.add((recipient.facility_id, row.medicine_id))
        reserved[batch.id] = reserved.get(batch.id, 0) + quantity

    db.commit()
    bump(db)
    return created


def approve_transfer(
    db, transfer_id: int, role: str, today: Optional[date] = None
) -> models.Transfer:
    """Approve a pending transfer, moving stock once and auditing the change."""
    if role != AUTHORISED_ROLE:
        raise TransferForbidden(
            "X-Role must be {}".format(AUTHORISED_ROLE)
        )
    transfer = (
        db.query(models.Transfer).filter(models.Transfer.id == transfer_id).first()
    )
    if transfer is None:
        raise TransferNotFound("Transfer {} not found".format(transfer_id))
    if transfer.status != "PENDING_APPROVAL":
        raise TransferConflict(
            "Transfer {} is already {}".format(transfer.id, transfer.status)
        )

    today = today or date.today()
    source_batches = sorted(
        db.query(models.InventoryBatch)
        .filter_by(
            facility_id=transfer.from_facility_id,
            medicine_id=transfer.medicine_id,
        )
        .all(),
        key=lambda batch: (batch.expiry_date, batch.id),
    )

    remaining = transfer.quantity
    moved = 0
    created_batches = 0
    moved_batches = []
    for batch in source_batches:
        if remaining <= 0:
            break
        if batch.quantity <= 0:
            continue
        take = min(batch.quantity, remaining)
        batch.quantity -= take
        remaining -= take
        moved += take

        destination = (
            db.query(models.InventoryBatch)
            .filter_by(
                facility_id=transfer.to_facility_id,
                medicine_id=transfer.medicine_id,
                expiry_date=batch.expiry_date,
            )
            .first()
        )
        if destination is None:
            created_batches += 1
            destination = models.InventoryBatch(
                facility_id=transfer.to_facility_id,
                medicine_id=transfer.medicine_id,
                batch_number="TR-{}-{}".format(
                    transfer.id, created_batches
                ),
                quantity=take,
                expiry_date=batch.expiry_date,
                received_date=today,
            )
            db.add(destination)
        else:
            destination.quantity += take
        moved_batches.append(
            {
                "batch_id": batch.id,
                "quantity": take,
                "expiry_date": batch.expiry_date.isoformat(),
            }
        )

    if moved <= 0:
        raise TransferConflict(
            "No stock available to move for transfer {}".format(transfer.id)
        )

    now = datetime.utcnow()
    transfer.status = "APPROVED"
    transfer.decided_by = role
    transfer.decided_at = now
    db.add(
        models.AuditLog(
            transfer_id=transfer.id,
            action="APPROVED",
            actor=role,
            occurred_at=now,
            details=json.dumps(
                {
                    "transfer_id": transfer.id,
                    "from_facility_id": transfer.from_facility_id,
                    "to_facility_id": transfer.to_facility_id,
                    "medicine_id": transfer.medicine_id,
                    "requested_units": transfer.quantity,
                    "moved_units": moved,
                    "batches": moved_batches,
                }
            ),
        )
    )
    db.commit()
    bump(db)
    return transfer


def reject_transfer(
    db, transfer_id: int, role: str
) -> models.Transfer:
    """Reject a pending transfer without moving stock."""
    if role != AUTHORISED_ROLE:
        raise TransferForbidden(
            "X-Role must be {}".format(AUTHORISED_ROLE)
        )
    transfer = (
        db.query(models.Transfer).filter(models.Transfer.id == transfer_id).first()
    )
    if transfer is None:
        raise TransferNotFound("Transfer {} not found".format(transfer_id))
    if transfer.status != "PENDING_APPROVAL":
        raise TransferConflict(
            "Transfer {} is already {}".format(transfer.id, transfer.status)
        )

    now = datetime.utcnow()
    transfer.status = "REJECTED"
    transfer.decided_by = role
    transfer.decided_at = now
    db.add(
        models.AuditLog(
            transfer_id=transfer.id,
            action="REJECTED",
            actor=role,
            occurred_at=now,
            details=json.dumps(
                {
                    "transfer_id": transfer.id,
                    "requested_units": transfer.quantity,
                    "moved_units": 0,
                }
            ),
        )
    )
    db.commit()
    bump(db)
    return transfer
