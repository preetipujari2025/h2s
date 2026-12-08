"""Startup safety: create, validate and rebuild the demo database.

A demo should never open to a blank screen. If the SQLite file is missing,
empty, or damaged, it is moved aside and the deterministic dataset is rebuilt
before the first request. A freshly seeded database has no pending proposals,
purchase orders or audit rows.
"""

import os
from datetime import datetime
from typing import Optional

from sqlalchemy.exc import SQLAlchemyError

from . import models
from .cache import bump
from .database import DATABASE_URL, Base, SessionLocal, engine
from .generator import seed_database


def _sqlite_path() -> Optional[str]:
    prefix = "sqlite:///"
    if not DATABASE_URL.startswith(prefix) or ":memory:" in DATABASE_URL:
        return None
    return DATABASE_URL[len(prefix):]


def _core_counts(db) -> dict:
    return {
        "facilities": db.query(models.Facility).count(),
        "medicines": db.query(models.Medicine).count(),
        "inventory_batches": db.query(models.InventoryBatch).count(),
        "consumption_records": db.query(models.ConsumptionRecord).count(),
    }


def _healthy(db) -> bool:
    return all(count > 0 for count in _core_counts(db).values())


def _move_broken_file() -> None:
    path = _sqlite_path()
    if not path or not os.path.exists(path) or os.path.getsize(path) == 0:
        return
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = "{}.corrupt-{}".format(path, stamp)
    try:
        os.replace(path, backup)
        print("MediSync AI: damaged database moved to {}".format(backup))
    except OSError as exc:
        print("MediSync AI: could not move the damaged database: {}".format(exc))


def _rebuild(reason: str, move_broken: bool = False) -> None:
    print("MediSync AI: {} - rebuilding the simulated dataset.".format(reason))
    engine.dispose()
    if move_broken:
        _move_broken_file()
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        seed_database(db)
        # A first start is always clean: no leftover decisions.
        db.query(models.Transfer).delete()
        db.query(models.PurchaseOrder).delete()
        db.query(models.AuditLog).delete()
        db.commit()
        bump(db)
        counts = _core_counts(db)
    print(
        "MediSync AI: seeded {facilities} facilities, {medicines} medicines, "
        "{inventory_batches} batches, {consumption_records} consumption rows.".format(
            **counts
        )
    )


def ensure_database() -> None:
    """Create, repair or seed the database before the app serves requests."""
    try:
        Base.metadata.create_all(bind=engine)
        with engine.connect() as connection:
            check = connection.exec_driver_sql("PRAGMA quick_check").scalar()
        if check not in (None, "ok"):
            _rebuild("database integrity check failed", move_broken=True)
            return
        with SessionLocal() as db:
            if not _healthy(db):
                _rebuild("database is empty or incomplete")
    except (SQLAlchemyError, OSError, ValueError) as exc:
        _rebuild("database could not be opened ({})".format(exc))
