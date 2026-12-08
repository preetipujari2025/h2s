"""Readable audit trail for transfer and purchase-order decisions."""

import json
from typing import Any, Dict, List, Optional

from . import models


def _details(raw: Optional[str]) -> Dict[str, Any]:
    try:
        parsed = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _transfer_summary(
    verb: str, transfer: Optional[models.Transfer], details: Dict[str, Any]
) -> str:
    if transfer is None:
        units = details.get("moved_units") or details.get("requested_units")
        return "{} transfer of {} units".format(verb, units or "an unknown")
    units = (
        details.get("moved_units")
        or details.get("requested_units")
        or transfer.quantity
    )
    return "{} transfer of {} {} from {} to {}".format(
        verb,
        units,
        transfer.medicine.name,
        transfer.from_facility.name,
        transfer.to_facility.name,
    )


def _purchase_order_summary(
    details: Dict[str, Any],
    facilities: Dict[int, str],
    medicines: Dict[int, str],
) -> str:
    facility = facilities.get(details.get("facility_id"), "an unknown facility")
    medicine = medicines.get(details.get("medicine_id"), "an unknown medicine")
    return (
        "Approved purchase order for {} {} from {} for {}"
    ).format(
        details.get("quantity", "an unknown number of"),
        medicine,
        details.get("supplier", "an unknown supplier"),
        facility,
    )


def _summary(
    action: str,
    details: Dict[str, Any],
    transfer: Optional[models.Transfer],
    facilities: Dict[int, str],
    medicines: Dict[int, str],
) -> str:
    if action == "APPROVED":
        return _transfer_summary("Approved", transfer, details)
    if action == "REJECTED":
        return _transfer_summary("Rejected", transfer, details)
    if action == "PURCHASE_ORDER_APPROVED":
        return _purchase_order_summary(details, facilities, medicines)
    return action.replace("_", " ").capitalize()


def audit_entries(
    db,
    action: Optional[str] = None,
    limit: int = 50,
) -> List[Dict[str, Any]]:
    """Audit rows newest first, each with a plain-English summary."""
    query = db.query(models.AuditLog)
    if action:
        query = query.filter(models.AuditLog.action == action.strip().upper())
    logs = (
        query.order_by(
            models.AuditLog.occurred_at.desc(), models.AuditLog.id.desc()
        )
        .limit(limit)
        .all()
    )

    facilities = {
        facility.id: facility.name
        for facility in db.query(models.Facility).all()
    }
    medicines = {
        medicine.id: medicine.name
        for medicine in db.query(models.Medicine).all()
    }
    transfer_ids = {log.transfer_id for log in logs if log.transfer_id}
    transfers: Dict[int, models.Transfer] = {}
    if transfer_ids:
        for transfer in (
            db.query(models.Transfer)
            .filter(models.Transfer.id.in_(transfer_ids))
            .all()
        ):
            transfers[transfer.id] = transfer

    entries: List[Dict[str, Any]] = []
    for log in logs:
        details = _details(log.details)
        entries.append(
            {
                "time": log.occurred_at,
                "action": log.action,
                "actor": log.actor,
                "summary": _summary(
                    log.action,
                    details,
                    transfers.get(log.transfer_id),
                    facilities,
                    medicines,
                ),
                "details": details,
            }
        )
    return entries
