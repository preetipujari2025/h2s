from datetime import datetime

from sqlalchemy import (
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from .database import Base


class Facility(Base):
    __tablename__ = "facilities"

    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False, unique=True)
    facility_type = Column(String, nullable=False)  # Hospital | Clinic | PHC
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    beds = Column(Integer, nullable=False, default=0)

    inventory = relationship("InventoryBatch", back_populates="facility")
    consumption = relationship("ConsumptionRecord", back_populates="facility")


class Medicine(Base):
    __tablename__ = "medicines"

    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False, unique=True)
    category = Column(String, nullable=False)
    unit = Column(String, nullable=False)
    unit_cost = Column(Float, nullable=False)
    supplier_lead_time_days = Column(Integer, nullable=False)
    reorder_level = Column(Integer, nullable=False, default=0)

    inventory = relationship("InventoryBatch", back_populates="medicine")
    consumption = relationship("ConsumptionRecord", back_populates="medicine")


class InventoryBatch(Base):
    __tablename__ = "inventory_batches"
    __table_args__ = (
        UniqueConstraint("facility_id", "medicine_id", "batch_number", name="uq_batch"),
        Index("ix_inventory_facility_medicine", "facility_id", "medicine_id"),
    )

    id = Column(Integer, primary_key=True)
    facility_id = Column(Integer, ForeignKey("facilities.id"), nullable=False)
    medicine_id = Column(Integer, ForeignKey("medicines.id"), nullable=False)
    batch_number = Column(String, nullable=False)
    quantity = Column(Integer, nullable=False, default=0)
    expiry_date = Column(Date, nullable=False)
    received_date = Column(Date, nullable=False)

    facility = relationship("Facility", back_populates="inventory")
    medicine = relationship("Medicine", back_populates="inventory")


class Transfer(Base):
    __tablename__ = "transfers"

    id = Column(Integer, primary_key=True)
    from_facility_id = Column(
        Integer, ForeignKey("facilities.id"), nullable=False
    )
    to_facility_id = Column(
        Integer, ForeignKey("facilities.id"), nullable=False
    )
    medicine_id = Column(Integer, ForeignKey("medicines.id"), nullable=False)
    batch_id = Column(
        Integer, ForeignKey("inventory_batches.id"), nullable=False
    )
    quantity = Column(Integer, nullable=False)
    distance_km = Column(Float, nullable=False)
    eta_hours = Column(Float, nullable=False)
    priority = Column(String, nullable=False)  # CRITICAL | HIGH | EXPIRY
    reason = Column(Text, nullable=False)
    status = Column(String, nullable=False, default="PENDING_APPROVAL")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    decided_by = Column(String, nullable=True)
    decided_at = Column(DateTime, nullable=True)

    from_facility = relationship("Facility", foreign_keys=[from_facility_id])
    to_facility = relationship("Facility", foreign_keys=[to_facility_id])
    medicine = relationship("Medicine")
    batch = relationship("InventoryBatch")


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"

    id = Column(Integer, primary_key=True)
    facility_id = Column(
        Integer, ForeignKey("facilities.id"), nullable=False
    )
    medicine_id = Column(Integer, ForeignKey("medicines.id"), nullable=False)
    supplier = Column(String, nullable=False)
    quantity = Column(Integer, nullable=False)
    unit_cost = Column(Float, nullable=False)
    estimated_cost = Column(Float, nullable=False)
    order_by_date = Column(Date, nullable=False)
    expected_arrival_date = Column(Date, nullable=False)
    urgency = Column(String, nullable=False)
    status = Column(String, nullable=False, default="PENDING_APPROVAL")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    decided_by = Column(String, nullable=True)
    decided_at = Column(DateTime, nullable=True)

    facility = relationship("Facility")
    medicine = relationship("Medicine")


class AuditLog(Base):
    __tablename__ = "audit_log"

    id = Column(Integer, primary_key=True)
    transfer_id = Column(Integer, ForeignKey("transfers.id"), nullable=True)
    action = Column(String, nullable=False)
    actor = Column(String, nullable=False)
    occurred_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    details = Column(Text, nullable=False, default="{}")


class ConsumptionRecord(Base):
    __tablename__ = "consumption_records"
    __table_args__ = (
        UniqueConstraint(
            "facility_id", "medicine_id", "consumed_on", name="uq_consumption_day"
        ),
        Index("ix_consumption_lookup", "facility_id", "medicine_id", "consumed_on"),
    )

    id = Column(Integer, primary_key=True)
    facility_id = Column(Integer, ForeignKey("facilities.id"), nullable=False)
    medicine_id = Column(Integer, ForeignKey("medicines.id"), nullable=False)
    consumed_on = Column(Date, nullable=False)
    quantity = Column(Integer, nullable=False, default=0)

    facility = relationship("Facility", back_populates="consumption")
    medicine = relationship("Medicine", back_populates="consumption")
