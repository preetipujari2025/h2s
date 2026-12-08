"""Guided-demo scenarios: reset, what-if simulation and platform impact.

Both simulations run on a private in-memory copy of the database, built from
the same tables and rows, so every number comes from the existing prediction,
transfer and procurement code while the live database is never written to.
"""

import sqlite3
from datetime import date, timedelta
from math import ceil
from typing import Dict, List, Optional, Set, Tuple

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from . import models, schemas
from .cache import bump, cache_key
from .database import Base
from .generator import seed_database
from .predictions.expiry import expiry_summary, predict_expiry
from .predictions.procurement import (
    approve_purchase_order,
    procurement_recommendations,
)
from .predictions.redistribution import (
    AUTHORISED_ROLE,
    TransferError,
    approve_transfer,
    generate_transfers,
)
from .predictions.stockout import RISK_ORDER, predict_stockouts

PENDING = "PENDING_APPROVAL"


# ---------------------------------------------------------------------------
# Private copies of the database
# ---------------------------------------------------------------------------
def _new_copy_engine():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    # The simulation runs the same predictions several times. Give this copy
    # its own cache version; writes on the copy never disturb the live cache.
    engine._medisync_cache_enabled = True
    engine._medisync_cache_version = 0
    return engine


def _copy_database(source: Session) -> Tuple[Session, object]:
    """An in-memory copy of the database; commits there never touch the file.

    SQLite's native backup API copies the whole database in C. The previous
    row-by-row copy spent about three seconds inserting 36,000 consumption
    rows on every impact simulation. A table copy remains as a fallback for
    non-SQLite test doubles.
    """
    engine = _new_copy_engine()
    copied = False
    try:
        source_connection = source.connection().connection.driver_connection
        target_connection = engine.raw_connection()
        source_connection.backup(target_connection.driver_connection)
        target_connection.driver_connection.commit()
        target_connection.close()
        copied = True
    except (AttributeError, TypeError, sqlite3.Error):
        engine.dispose()
        engine = _new_copy_engine()

    if not copied:
        Base.metadata.create_all(bind=engine)
        target = sessionmaker(bind=engine, autoflush=False, future=True)()
        for table in Base.metadata.sorted_tables:
            rows = source.execute(select(table)).mappings().all()
            if rows:
                target.execute(table.insert(), [dict(row) for row in rows])
        target.commit()
        return target, engine

    target = sessionmaker(bind=engine, autoflush=False, future=True)()
    return target, engine


def _close_copy(db: Session, engine) -> None:
    db.close()
    engine.dispose()


def _in_scope(
    facility_id: Optional[int],
    medicine_id: Optional[int],
    pair_facility_id: int,
    pair_medicine_id: int,
) -> bool:
    return (
        facility_id is None or pair_facility_id == facility_id
    ) and (
        medicine_id is None or pair_medicine_id == medicine_id
    )


def _rupees(value: float) -> str:
    return "₹{:,}".format(int(round(value)))


# ---------------------------------------------------------------------------
# Demo reset
# ---------------------------------------------------------------------------
def reset_demo(db: Session) -> schemas.DemoResetOut:
    """Rebuild the clean demo dataset and report the row counts."""
    seed_database(db)
    return schemas.DemoResetOut(
        facilities=db.query(models.Facility).count(),
        medicines=db.query(models.Medicine).count(),
        inventory_batches=db.query(models.InventoryBatch).count(),
        consumption_records=db.query(models.ConsumptionRecord).count(),
        transfers=db.query(models.Transfer).count(),
        purchase_orders=db.query(models.PurchaseOrder).count(),
        audit_entries=db.query(models.AuditLog).count(),
    )


# ---------------------------------------------------------------------------
# What-if simulation
# ---------------------------------------------------------------------------
def _scoped_predictions(
    db: Session,
    facility_id: Optional[int],
    medicine_id: Optional[int],
):
    return predict_stockouts(
        db, facility_id=facility_id, medicine_id=medicine_id
    )


def _apply_scenario(
    db: Session,
    demand_change_percent: float,
    supplier_delay_days: int,
    facility_id: Optional[int],
    medicine_id: Optional[int],
) -> None:
    """Scale forecast demand and lengthen supplier lead times on the copy."""
    factor = 1.0 + demand_change_percent / 100.0
    # The prediction reads this multiplier in place, so a 36,000-row bulk
    # update (about 1.5s on Windows) is not needed for a simulated scenario.
    engine = db.get_bind()
    engine._medisync_scenario = (
        (factor, facility_id, medicine_id) if factor != 1.0 else None
    )

    medicine_query = db.query(models.Medicine)
    if medicine_id is not None:
        medicine_query = medicine_query.filter(
            models.Medicine.id == medicine_id
        )
    for medicine in medicine_query.all():
        medicine.supplier_lead_time_days += supplier_delay_days

    db.flush()
    bump(db)


def _risk_changes(before, after) -> List[schemas.RiskChangeOut]:
    before_by_pair = {
        (prediction.facility_id, prediction.medicine_id): prediction
        for prediction in before
    }
    changes: List[schemas.RiskChangeOut] = []
    for prediction in after:
        old = before_by_pair.get(
            (prediction.facility_id, prediction.medicine_id)
        )
        if old is None or old.risk_level == prediction.risk_level:
            continue
        changes.append(
            schemas.RiskChangeOut(
                facility_id=prediction.facility_id,
                facility_name=prediction.facility_name,
                medicine_id=prediction.medicine_id,
                medicine_name=prediction.medicine_name,
                old_risk=old.risk_level,
                new_risk=prediction.risk_level,
                days_before=old.days_until_stockout,
                days_after=prediction.days_until_stockout,
            )
        )
    changes.sort(
        key=lambda change: (
            RISK_ORDER[change.new_risk],
            change.days_after
            if change.days_after is not None
            else float("inf"),
            change.facility_name,
            change.medicine_name,
        )
    )
    return changes


def _count_levels(predictions, level: str) -> int:
    return sum(
        1 for prediction in predictions if prediction.risk_level == level
    )


def _count_before_delivery(predictions) -> int:
    return sum(
        1
        for prediction in predictions
        if prediction.will_run_out_before_replenishment
    )


_WHATIF_CACHE = {}
_IMPACT_CACHE = {}


def what_if(
    db: Session,
    demand_change_percent: float,
    supplier_delay_days: int,
    facility_id: Optional[int] = None,
    medicine_id: Optional[int] = None,
) -> schemas.WhatIfOut:
    """Re-run every prediction under a demand/lead-time change, then roll back."""
    if facility_id is not None:
        if db.query(models.Facility).filter_by(id=facility_id).first() is None:
            raise ValueError(
                "Facility {} not found".format(facility_id)
            )
    if medicine_id is not None:
        if db.query(models.Medicine).filter_by(id=medicine_id).first() is None:
            raise ValueError(
                "Medicine {} not found".format(medicine_id)
            )
    key = cache_key(
        db,
        "whatif",
        date.today(),
        demand_change_percent,
        supplier_delay_days,
        facility_id,
        medicine_id,
    )
    if key is not None and key in _WHATIF_CACHE:
        return _WHATIF_CACHE[key]

    copy_db, engine = _copy_database(db)
    try:
        before = _scoped_predictions(copy_db, facility_id, medicine_id)
        wastage_before = expiry_summary(
            copy_db, facility_id=facility_id, medicine_id=medicine_id
        )

        _apply_scenario(
            copy_db,
            demand_change_percent,
            supplier_delay_days,
            facility_id,
            medicine_id,
        )

        after = _scoped_predictions(copy_db, facility_id, medicine_id)
        wastage_after = expiry_summary(
            copy_db, facility_id=facility_id, medicine_id=medicine_id
        )

        # Same order as the live workflow: transfers first, then orders that
        # net off the stock those transfers promise.
        created_transfers = generate_transfers(copy_db)
        recommendations = procurement_recommendations(copy_db)

        transfers_proposed = sum(
            1
            for transfer in created_transfers
            if _in_scope(
                facility_id,
                medicine_id,
                transfer.to_facility_id,
                transfer.medicine_id,
            )
        )
        orders_proposed = sum(
            1
            for recommendation in recommendations
            if recommendation.recommended_quantity > 0
            and _in_scope(
                facility_id,
                medicine_id,
                recommendation.facility_id,
                recommendation.medicine_id,
            )
        )

        result = schemas.WhatIfOut(
            demand_change_percent=demand_change_percent,
            supplier_delay_days=supplier_delay_days,
            facility_id=facility_id,
            medicine_id=medicine_id,
            critical_shortages_before=_count_levels(before, "CRITICAL"),
            critical_shortages_after=_count_levels(after, "CRITICAL"),
            high_shortages_before=_count_levels(before, "HIGH"),
            high_shortages_after=_count_levels(after, "HIGH"),
            runs_out_before_delivery_before=_count_before_delivery(before),
            runs_out_before_delivery_after=_count_before_delivery(after),
            transfers_proposed=transfers_proposed,
            procurement_orders_proposed=orders_proposed,
            expected_wastage_units_before=wastage_before[
                "total_wastage_units"
            ],
            expected_wastage_units_after=wastage_after[
                "total_wastage_units"
            ],
            expected_wastage_value_before=wastage_before[
                "total_wastage_value"
            ],
            expected_wastage_value_after=wastage_after[
                "total_wastage_value"
            ],
            risk_changes=_risk_changes(before, after),
        )
        if key is not None:
            if len(_WHATIF_CACHE) > 32:
                _WHATIF_CACHE.clear()
            _WHATIF_CACHE[key] = result
        return result
    finally:
        # The copy is thrown away whether this worked or raised; the live
        # database only ever saw reads.
        _close_copy(copy_db, engine)


# ---------------------------------------------------------------------------
# Platform impact (before and after)
# ---------------------------------------------------------------------------
def _measure(db: Session):
    """Current shortages and expiry figures, straight from the predictions."""
    predictions = predict_stockouts(db)
    expiry = expiry_summary(db)

    shortages: Dict[Tuple[int, int], object] = {
        (prediction.facility_id, prediction.medicine_id): prediction
        for prediction in predictions
        if prediction.will_run_out_before_replenishment
    }
    wastage_pairs = {
        (row.facility_id, row.medicine_id)
        for row in predict_expiry(db)
        if row.expected_wastage_units > 0 and row.status != "EXPIRED"
    }
    return shortages, wastage_pairs, expiry


def _impact_numbers(shortages, wastage_pairs, expiry) -> schemas.ImpactNumbers:
    return schemas.ImpactNumbers(
        stockouts=len(shortages),
        wastage_units=expiry["total_wastage_units"],
        wastage_value=expiry["total_wastage_value"],
        affected_pairs=len(set(shortages) | wastage_pairs),
    )


def _generate_missing_proposals(db: Session) -> bool:
    """Create transfer proposals on the copy when the demo has none yet."""
    pending = (
        db.query(models.Transfer)
        .filter(models.Transfer.status == PENDING)
        .count()
    )
    if pending:
        return False
    generate_transfers(db)
    return True


def _apply_transfers(db: Session) -> int:
    """Approve every proposed transfer on the copy; returns how many moved."""
    transfer_ids = [
        transfer.id
        for transfer in db.query(models.Transfer)
        .filter(models.Transfer.status == PENDING)
        .order_by(models.Transfer.id)
        .all()
    ]
    applied = 0
    for transfer_id in transfer_ids:
        try:
            approve_transfer(db, transfer_id, AUTHORISED_ROLE)
        except TransferError:
            db.rollback()
        else:
            applied += 1
    return applied


def _stockout_date(prediction) -> date:
    return date.today() + timedelta(
        days=max(0, int(ceil(prediction.days_until_stockout or 0)))
    )


def _apply_orders(
    db: Session, shortages
) -> Tuple[int, Set[Tuple[int, int]], Set[Tuple[int, int]]]:
    """Approve draft orders; only an arrival before the stockout covers it.

    Returns (applied count, shortage pairs the orders cover, pairs whose
    order arrives too late to prevent the shortage).
    """
    orders = (
        db.query(models.PurchaseOrder)
        .filter(models.PurchaseOrder.status == PENDING)
        .order_by(models.PurchaseOrder.id)
        .all()
    )

    applied = 0
    covered: Set[Tuple[int, int]] = set()
    too_late: Set[Tuple[int, int]] = set()
    for order in orders:
        pair = (order.facility_id, order.medicine_id)
        prediction = shortages.get(pair)
        covers = False
        if prediction is not None:
            # A delivery that lands on the day stock hits zero is too late.
            covers = order.expected_arrival_date < _stockout_date(prediction)
            if not covers:
                too_late.add(pair)
        try:
            approve_purchase_order(db, order.id, AUTHORISED_ROLE)
        except TransferError:
            db.rollback()
            continue
        applied += 1
        if covers:
            covered.add(pair)
    return applied, covered, too_late


def _impact_summary(
    before: schemas.ImpactNumbers,
    after: schemas.ImpactNumbers,
    avoided: int,
    partly_fixed: int,
) -> str:
    saved_value = before.wastage_value - after.wastage_value
    saved_units = before.wastage_units - after.wastage_units
    parts: List[str] = []
    if avoided:
        parts.append(
            "{} stockout{} avoided".format(
                avoided, "" if avoided == 1 else "s"
            )
        )
    if saved_value >= 1:
        parts.append(
            "{} of medicine saved from expiry".format(_rupees(saved_value))
        )
    elif saved_units > 0:
        parts.append(
            "{:.0f} units of medicine saved from expiry".format(
                saved_units
            )
        )
    if parts:
        summary = (
            "If authorised staff approve all proposals: "
            + " and ".join(parts)
            + "."
        )
    else:
        summary = (
            "If authorised staff approve all proposals: no pre-delivery "
            "stockout is prevented and no medicine is saved from expiry."
        )
    if partly_fixed:
        summary += " {} stockout{} only partly covered.".format(
            partly_fixed, "" if partly_fixed == 1 else "s"
        )
    remaining = after.stockouts
    if remaining:
        summary += " {} shortage{} still need{} a supplier order.".format(
            remaining,
            "" if remaining == 1 else "s",
            "s" if remaining == 1 else "",
        )
    return summary


def impact(db: Session) -> schemas.ImpactOut:
    """Compare the network before and after all current proposals, on a copy."""
    key = cache_key(db, "impact", date.today())
    if key is not None and key in _IMPACT_CACHE:
        return _IMPACT_CACHE[key]
    copy_db, engine = _copy_database(db)
    try:
        before_shortages, before_wastage, before_expiry = _measure(copy_db)
        before_numbers = _impact_numbers(
            before_shortages, before_wastage, before_expiry
        )

        proposals_generated = _generate_missing_proposals(copy_db)
        applied_transfers = _apply_transfers(copy_db)

        after_shortages, after_wastage, after_expiry = _measure(copy_db)
        applied_orders, covered_pairs, late_pairs = _apply_orders(
            copy_db, after_shortages
        )

        # An order that lands after the stockout does not fix it.
        remaining_shortages = {
            pair: prediction
            for pair, prediction in after_shortages.items()
            if pair not in covered_pairs
        }
        after_numbers = _impact_numbers(
            remaining_shortages, after_wastage, after_expiry
        )

        before_pairs = set(before_shortages)
        after_pairs = set(remaining_shortages)
        fixed_by_transfers = before_pairs - set(after_shortages)
        fixed_by_orders = (set(covered_pairs) & before_pairs) - fixed_by_transfers
        still_short = (
            before_pairs & set(after_shortages)
        ) - covered_pairs
        partly_fixed = {
            pair
            for pair in still_short
            if after_shortages[pair].current_stock
            > before_shortages[pair].current_stock
        }
        new_shortages = after_pairs - before_pairs

        partly_pairs = [
            schemas.ImpactPairOut(
                facility_id=pair[0],
                facility_name=after_shortages[pair].facility_name,
                medicine_id=pair[1],
                medicine_name=after_shortages[pair].medicine_name,
                days_before=before_shortages[pair].days_until_stockout,
                days_after=after_shortages[pair].days_until_stockout,
            )
            for pair in sorted(partly_fixed)
        ]
        avoided = len(fixed_by_transfers) + len(fixed_by_orders)

        result = schemas.ImpactOut(
            without_platform=before_numbers,
            with_platform=after_numbers,
            difference=schemas.ImpactDifference(
                stockouts_avoided=avoided,
                stockouts_remaining=after_numbers.stockouts,
                new_stockouts=len(new_shortages),
                wastage_units_saved=round(
                    before_numbers.wastage_units
                    - after_numbers.wastage_units,
                    2,
                ),
                wastage_value_saved=round(
                    before_numbers.wastage_value
                    - after_numbers.wastage_value,
                    2,
                ),
                affected_pairs_reduced=(
                    before_numbers.affected_pairs
                    - after_numbers.affected_pairs
                ),
            ),
            fully_fixed_stockouts=len(fixed_by_transfers),
            partly_fixed_stockouts=len(partly_fixed),
            unfixed_stockouts=len(still_short - partly_fixed),
            new_stockouts=len(new_shortages),
            stockouts_fixed_by_orders=len(fixed_by_orders),
            stockouts_not_fixed_by_order=len(late_pairs),
            proposals_generated_on_copy=proposals_generated,
            partly_fixed_pairs=partly_pairs,
            pending_transfers_applied=applied_transfers,
            draft_orders_applied=applied_orders,
            summary=_impact_summary(
                before_numbers, after_numbers, avoided, len(partly_fixed)
            ),
        )
        if key is not None:
            if len(_IMPACT_CACHE) > 8:
                _IMPACT_CACHE.clear()
            _IMPACT_CACHE[key] = result
        return result
    finally:
        _close_copy(copy_db, engine)
