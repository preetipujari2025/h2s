import logging
import os
from contextlib import asynccontextmanager
from datetime import date, timedelta
from typing import Dict, List, Optional, Tuple

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from . import models, schemas
from .audit import audit_entries
from .ai.explain import (
    ExplainBadRequest,
    ExplainNotFound,
    answer_question,
    explain,
)
from .bootstrap import ensure_database
from .dashboard import overview
from .database import BASE_DIR, SessionLocal, get_db
from .demo import impact as impact_report
from .demo import reset_demo, what_if
from .predictions.accuracy import forecast_accuracy
from .predictions.expiry import (
    EXPIRY_STATUSES,
    expiry_summary,
    predict_expiry,
)
from .predictions.procurement import (
    SOURCE_COVERED,
    SOURCE_PARTLY_TRANSFER,
    SOURCE_SUPPLIER,
    approve_purchase_order,
    procurement_recommendations,
)
from .predictions.redistribution import (
    AUTHORISED_ROLE,
    MAX_DELIVERY_KM,
    TransferConflict,
    TransferForbidden,
    TransferNotFound,
    approve_transfer,
    evaluate_donors,
    generate_transfers,
    reject_transfer,
)
from .predictions.stockout import predict_stockouts
from .predictions.surplus import surplus_rows

logger = logging.getLogger("medisync")

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
DIST_DIR = os.path.join(os.path.dirname(BASE_DIR), "frontend", "dist")
TRANSFER_STATUSES = {"PENDING_APPROVAL", "APPROVED", "REJECTED"}
TRANSFER_PRIORITIES = {"CRITICAL", "HIGH", "EXPIRY"}
PROCUREMENT_URGENCIES = {"URGENT", "HIGH", "MEDIUM", "LOW"}
PROCUREMENT_SOURCES = {
    SOURCE_SUPPLIER,
    SOURCE_PARTLY_TRANSFER,
    SOURCE_COVERED,
}
FACILITY_TYPES = {"Hospital", "Clinic", "PHC"}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    ensure_database()
    # Warm the two shared prediction caches before the first page load; the
    # same work would otherwise run once for each of the five overview calls.
    with SessionLocal() as db:
        predict_stockouts(db)
        predict_expiry(db)
    print(
        "MediSync AI is ready at {} - open that address in a browser.".format(
            os.environ.get("MEDISYNC_PUBLIC_URL", "http://127.0.0.1:8000")
        )
    )
    yield


app = FastAPI(
    title="MediSync AI",
    description="Medicine supply intelligence platform for hospitals.",
    version="1.0.0",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_request: Request, exc: RequestValidationError):
    """One plain sentence instead of FastAPI's nested validation payload."""
    first = exc.errors()[0]
    field = ".".join(
        str(part) for part in first.get("loc", ()) if part not in ("body", "query", "path")
    )
    message = first.get("msg", "invalid value")
    detail = (
        "Invalid input for {}: {}".format(field, message)
        if field
        else "Invalid input: {}".format(message)
    )
    return JSONResponse(status_code=422, content={"detail": detail})


@app.exception_handler(Exception)
async def unexpected_error_handler(request: Request, exc: Exception):
    """Log the trace server-side; never send a stack trace to the browser."""
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=500,
        content={
            "detail": "Something went wrong on the server. Please retry.",
        },
    )


@app.get("/docs", include_in_schema=False)
def swagger_docs():
    """Offline API docs: Swagger UI assets are served from /static."""
    return get_swagger_ui_html(
        openapi_url=app.openapi_url,
        title="{} — API docs".format(app.title),
        swagger_js_url="/static/swagger-ui/swagger-ui-bundle.js",
        swagger_css_url="/static/swagger-ui/swagger-ui.css",
        swagger_favicon_url="/static/swagger-ui/favicon-32x32.png",
    )


def _validate_filters(
    db: Session,
    facility_id: Optional[int] = None,
    medicine_id: Optional[int] = None,
) -> None:
    if facility_id is not None and db.query(models.Facility.id).filter_by(id=facility_id).first() is None:
        raise HTTPException(
            status_code=404, detail="Facility {} was not found".format(facility_id)
        )
    if medicine_id is not None and db.query(models.Medicine.id).filter_by(id=medicine_id).first() is None:
        raise HTTPException(
            status_code=404, detail="Medicine {} was not found".format(medicine_id)
        )

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


def _days_to_expiry(expiry: date, today: date) -> int:
    return (expiry - today).days


def _procurement_out(rec) -> schemas.ProcurementRecommendationOut:
    return schemas.ProcurementRecommendationOut(
        purchase_order_id=rec.purchase_order_id,
        facility_id=rec.facility_id,
        facility_name=rec.facility_name,
        medicine_id=rec.medicine_id,
        medicine_name=rec.medicine_name,
        supplier=rec.supplier,
        current_stock=rec.current_stock,
        daily_demand=rec.daily_demand,
        trend_per_day=rec.trend_per_day,
        risk_level=rec.risk_level,
        days_until_stockout=rec.days_until_stockout,
        incoming_transfers=rec.incoming_transfers,
        incoming_orders=rec.incoming_orders,
        reorder_point=rec.reorder_point,
        recommended_quantity=rec.recommended_quantity,
        order_by_date=rec.order_by_date,
        expected_arrival_date=rec.expected_arrival_date,
        estimated_cost=rec.estimated_cost,
        urgency=rec.urgency,
        source=rec.source,
    )


def _transfer_out(transfer: models.Transfer) -> schemas.TransferOut:
    return schemas.TransferOut(
        id=transfer.id,
        from_facility_id=transfer.from_facility_id,
        from_facility=transfer.from_facility.name,
        to_facility_id=transfer.to_facility_id,
        to_facility=transfer.to_facility.name,
        medicine_id=transfer.medicine_id,
        medicine=transfer.medicine.name,
        batch_id=transfer.batch_id,
        batch=transfer.batch.batch_number,
        quantity=transfer.quantity,
        distance_km=transfer.distance_km,
        eta_hours=transfer.eta_hours,
        priority=transfer.priority,
        reason=transfer.reason,
        status=transfer.status,
        created_at=transfer.created_at,
        decided_by=transfer.decided_by,
        decided_at=transfer.decided_at,
    )


def _decline_message(decision) -> str:
    """Explain why no redistribution match was found for a shortage pair."""
    if not decision.declines:
        return (
            " No other facility stocks this medicine; procurement is "
            "recommended instead."
        )
    surplus_declines = [
        decline for decline in decision.declines if decline.reason == "too_far"
    ]
    nearest = min(
        surplus_declines or decision.declines,
        key=lambda decline: decline.distance_km,
    )
    if nearest.reason == "too_far":
        return (
            " Nearest surplus is {} {:.1f} km away, over the {:.0f} km "
            "delivery limit; procurement is recommended instead."
        ).format(
            nearest.facility_name, nearest.distance_km, MAX_DELIVERY_KM
        )
    if nearest.reason == "expires_before_arrival":
        return (
            " Nearest surplus is {} {:.1f} km away but expires before "
            "delivery; procurement is recommended instead."
        ).format(nearest.facility_name, nearest.distance_km)
    if nearest.reason == "below_safety_stock":
        return (
            " Closest donor is {} {:.1f} km away with only {:.0f} days of "
            "cover; procurement is recommended instead."
        ).format(
            nearest.facility_name,
            nearest.distance_km,
            nearest.days_of_cover or 0,
        )
    return (
        " Closest donor {} has no releasable surplus; procurement is "
        "recommended instead."
    ).format(nearest.facility_name)


# ---------------------------------------------------------------------------
# Facilities
# ---------------------------------------------------------------------------
@app.get("/api/health")
def health():
    return {"status": "ok", "service": "MediSync AI"}


@app.get("/api/facilities", response_model=List[schemas.FacilityDetail])
def list_facilities(db: Session = Depends(get_db)):
    facilities = db.query(models.Facility).order_by(models.Facility.id).all()
    batches = (
        db.query(models.InventoryBatch, models.Medicine.unit_cost)
        .join(models.Medicine, models.Medicine.id == models.InventoryBatch.medicine_id)
        .all()
    )

    aggregates = {}
    for batch, unit_cost in batches:
        entry = aggregates.setdefault(
            batch.facility_id, {"medicines": set(), "units": 0, "value": 0.0}
        )
        entry["medicines"].add(batch.medicine_id)
        entry["units"] += batch.quantity
        entry["value"] += batch.quantity * unit_cost

    results = []
    for facility in facilities:
        agg = aggregates.get(
            facility.id, {"medicines": set(), "units": 0, "value": 0.0}
        )
        results.append(
            schemas.FacilityDetail(
                **schemas.FacilityOut.model_validate(facility).model_dump(),
                medicines_stocked=len(agg["medicines"]),
                total_units=agg["units"],
                inventory_value=round(agg["value"], 2),
            )
        )
    return results


@app.get("/api/facilities/{facility_id}", response_model=schemas.FacilityDetail)
def get_facility(facility_id: int, db: Session = Depends(get_db)):
    facility = db.query(models.Facility).filter_by(id=facility_id).first()
    if facility is None:
        raise HTTPException(status_code=404, detail="Facility not found")

    batches = (
        db.query(models.InventoryBatch, models.Medicine.unit_cost)
        .join(models.Medicine, models.Medicine.id == models.InventoryBatch.medicine_id)
        .filter(models.InventoryBatch.facility_id == facility_id)
        .all()
    )
    value = sum(batch.quantity * unit_cost for batch, unit_cost in batches)
    return schemas.FacilityDetail(
        **schemas.FacilityOut.model_validate(facility).model_dump(),
        medicines_stocked=len({batch.medicine_id for batch, _ in batches}),
        total_units=sum(batch.quantity for batch, _ in batches),
        inventory_value=round(value, 2),
    )


# ---------------------------------------------------------------------------
# Medicines
# ---------------------------------------------------------------------------
@app.get("/api/medicines", response_model=List[schemas.MedicineOut])
def list_medicines(
    category: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    query = db.query(models.Medicine)
    if category:
        query = query.filter(models.Medicine.category == category)
    return query.order_by(models.Medicine.name).all()


@app.get("/api/medicines/{medicine_id}", response_model=schemas.MedicineOut)
def get_medicine(medicine_id: int, db: Session = Depends(get_db)):
    medicine = db.query(models.Medicine).filter_by(id=medicine_id).first()
    if medicine is None:
        raise HTTPException(status_code=404, detail="Medicine not found")
    return medicine


# ---------------------------------------------------------------------------
# Inventory
# ---------------------------------------------------------------------------
@app.get("/api/inventory", response_model=List[schemas.InventoryItem])
def list_inventory(
    facility_id: Optional[int] = Query(None),
    medicine_id: Optional[int] = Query(None),
    facility_type: Optional[str] = Query(None),
    expiring_within_days: Optional[int] = Query(
        None, ge=0, description="Only batches expiring within this many days"
    ),
    include_expired: bool = Query(True),
    limit: int = Query(2000, ge=1, le=20000),
    db: Session = Depends(get_db),
):
    _validate_filters(db, facility_id, medicine_id)
    if facility_type and facility_type not in FACILITY_TYPES:
        raise HTTPException(
            status_code=400,
            detail="facility_type must be one of " + ", ".join(sorted(FACILITY_TYPES)),
        )
    today = date.today()
    query = (
        db.query(models.InventoryBatch, models.Facility, models.Medicine)
        .join(models.Facility, models.Facility.id == models.InventoryBatch.facility_id)
        .join(models.Medicine, models.Medicine.id == models.InventoryBatch.medicine_id)
    )
    if facility_id is not None:
        query = query.filter(models.InventoryBatch.facility_id == facility_id)
    if medicine_id is not None:
        query = query.filter(models.InventoryBatch.medicine_id == medicine_id)
    if facility_type:
        query = query.filter(models.Facility.facility_type == facility_type)
    if expiring_within_days is not None:
        query = query.filter(
            models.InventoryBatch.expiry_date
            <= today + timedelta(days=expiring_within_days)
        )
    if not include_expired:
        query = query.filter(models.InventoryBatch.expiry_date >= today)

    rows = query.order_by(models.InventoryBatch.expiry_date).limit(limit).all()

    return [
        schemas.InventoryItem(
            id=batch.id,
            facility_id=facility.id,
            facility_name=facility.name,
            facility_type=facility.facility_type,
            medicine_id=medicine.id,
            medicine_name=medicine.name,
            medicine_category=medicine.category,
            batch_number=batch.batch_number,
            quantity=batch.quantity,
            expiry_date=batch.expiry_date,
            days_to_expiry=_days_to_expiry(batch.expiry_date, today),
            unit_cost=medicine.unit_cost,
            stock_value=round(batch.quantity * medicine.unit_cost, 2),
        )
        for batch, facility, medicine in rows
    ]


# ---------------------------------------------------------------------------
# Consumption
# ---------------------------------------------------------------------------
@app.get("/api/consumption", response_model=schemas.ConsumptionResponse)
def list_consumption(
    facility_id: Optional[int] = Query(None),
    medicine_id: Optional[int] = Query(None),
    days: Optional[int] = Query(
        None, ge=1, le=180, description="Only the most recent N days"
    ),
    start_date: Optional[date] = Query(None),
    end_date: Optional[date] = Query(None),
    limit: int = Query(5000, ge=1, le=40000),
    db: Session = Depends(get_db),
):
    _validate_filters(db, facility_id, medicine_id)
    if start_date is not None and end_date is not None and start_date > end_date:
        raise HTTPException(
            status_code=400, detail="start_date must be on or before end_date"
        )
    query = (
        db.query(models.ConsumptionRecord, models.Facility, models.Medicine)
        .join(
            models.Facility,
            models.Facility.id == models.ConsumptionRecord.facility_id,
        )
        .join(
            models.Medicine,
            models.Medicine.id == models.ConsumptionRecord.medicine_id,
        )
    )
    if facility_id is not None:
        query = query.filter(models.ConsumptionRecord.facility_id == facility_id)
    if medicine_id is not None:
        query = query.filter(models.ConsumptionRecord.medicine_id == medicine_id)
    if start_date is not None:
        query = query.filter(models.ConsumptionRecord.consumed_on >= start_date)
    if end_date is not None:
        query = query.filter(models.ConsumptionRecord.consumed_on <= end_date)
    if days is not None:
        query = query.filter(
            models.ConsumptionRecord.consumed_on
            >= date.today() - timedelta(days=days - 1)
        )

    rows = query.order_by(models.ConsumptionRecord.consumed_on).limit(limit).all()

    items = [
        schemas.ConsumptionPoint(
            date=record.consumed_on,
            quantity=record.quantity,
            facility_id=facility.id,
            facility_name=facility.name,
            medicine_id=medicine.id,
            medicine_name=medicine.name,
        )
        for record, facility, medicine in rows
    ]
    return schemas.ConsumptionResponse(
        count=len(items),
        total_quantity=sum(item.quantity for item in items),
        items=items,
    )


# ---------------------------------------------------------------------------
# Stockout predictions
# ---------------------------------------------------------------------------
@app.get(
    "/api/predictions/stockout",
    response_model=List[schemas.StockoutPredictionOut],
)
def list_stockout_predictions(
    facility_id: Optional[int] = Query(None),
    medicine_id: Optional[int] = Query(None),
    risk: Optional[str] = Query(
        None, description="CRITICAL, HIGH, MEDIUM or LOW"
    ),
    db: Session = Depends(get_db),
):
    return _stockout_predictions(db, facility_id, medicine_id, risk)


@app.get(
    "/api/predictions/accuracy",
    response_model=schemas.ForecastAccuracyOut,
)
def get_forecast_accuracy(db: Session = Depends(get_db)):
    """Backtest four 14-day windows and score the plain average, the
    stockout module's weighted demand, and a damped-trend variant."""
    return forecast_accuracy(db)


@app.get(
    "/api/predictions/expiry",
    response_model=List[schemas.BatchExpiryOut],
)
def list_expiry_predictions(
    facility_id: Optional[int] = Query(None),
    medicine_id: Optional[int] = Query(None),
    status: Optional[str] = Query(
        None,
        description="EXPIRED, WILL_EXPIRE_UNUSED, AT_RISK or SAFE",
    ),
    db: Session = Depends(get_db),
):
    _validate_filters(db, facility_id, medicine_id)
    wanted = status.strip().upper() if status else None
    if wanted is not None and wanted not in EXPIRY_STATUSES:
        raise HTTPException(
            status_code=400,
            detail="status must be one of " + ", ".join(EXPIRY_STATUSES),
        )
    return predict_expiry(
        db,
        facility_id=facility_id,
        medicine_id=medicine_id,
        status=wanted,
    )


@app.get(
    "/api/predictions/surplus",
    response_model=List[schemas.SurplusRowOut],
)
def list_surplus_predictions(
    facility_id: Optional[int] = Query(None),
    medicine_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
):
    _validate_filters(db, facility_id, medicine_id)
    return surplus_rows(
        db, facility_id=facility_id, medicine_id=medicine_id
    )


@app.get(
    "/api/predictions/expiry/summary",
    response_model=schemas.ExpirySummary,
)
def get_expiry_summary(db: Session = Depends(get_db)):
    summary = expiry_summary(db)
    return schemas.ExpirySummary(
        total_wastage_units=summary["total_wastage_units"],
        total_wastage_value=summary["total_wastage_value"],
        already_expired_units=summary["already_expired_units"],
        already_expired_value=summary["already_expired_value"],
        by_facility=[
            schemas.FacilityExpirySummary(**item)
            for item in summary["by_facility"]
        ],
    )


def _stockout_predictions(db, facility_id, medicine_id, risk):
    _validate_filters(db, facility_id, medicine_id)
    predictions = predict_stockouts(
        db, facility_id=facility_id, medicine_id=medicine_id
    )
    if risk:
        wanted = risk.strip().upper()
        if wanted not in {"CRITICAL", "HIGH", "MEDIUM", "LOW"}:
            raise HTTPException(
                status_code=400,
                detail="risk must be one of CRITICAL, HIGH, MEDIUM, LOW",
            )
        predictions = [
            prediction
            for prediction in predictions
            if prediction.risk_level == wanted
        ]
    return predictions


# ---------------------------------------------------------------------------
# Redistribution transfers
# ---------------------------------------------------------------------------
@app.get("/api/transfers", response_model=List[schemas.TransferOut])
def list_transfers(
    facility_id: Optional[int] = Query(None),
    medicine_id: Optional[int] = Query(None),
    status: Optional[str] = Query(None),
    priority: Optional[str] = Query(None),
    limit: int = Query(200, ge=1, le=1000),
    db: Session = Depends(get_db),
):
    _validate_filters(db, facility_id, medicine_id)
    wanted_status = status.strip().upper() if status else None
    wanted_priority = priority.strip().upper() if priority else None
    if wanted_status and wanted_status not in TRANSFER_STATUSES:
        raise HTTPException(
            status_code=400,
            detail="status must be one of " + ", ".join(sorted(TRANSFER_STATUSES)),
        )
    if wanted_priority and wanted_priority not in TRANSFER_PRIORITIES:
        raise HTTPException(
            status_code=400,
            detail="priority must be one of "
            + ", ".join(sorted(TRANSFER_PRIORITIES)),
        )
    query = db.query(models.Transfer)
    if facility_id is not None:
        query = query.filter(
            or_(
                models.Transfer.from_facility_id == facility_id,
                models.Transfer.to_facility_id == facility_id,
            )
        )
    if medicine_id is not None:
        query = query.filter(models.Transfer.medicine_id == medicine_id)
    if wanted_status:
        query = query.filter(models.Transfer.status == wanted_status)
    if wanted_priority:
        query = query.filter(models.Transfer.priority == wanted_priority)
    transfers = (
        query.order_by(
            models.Transfer.created_at.desc(), models.Transfer.id.desc()
        )
        .limit(limit)
        .all()
    )
    return [_transfer_out(transfer) for transfer in transfers]


@app.post("/api/transfers/generate", response_model=List[schemas.TransferOut])
def generate_transfer_proposals(db: Session = Depends(get_db)):
    return [_transfer_out(transfer) for transfer in generate_transfers(db)]


@app.post(
    "/api/transfers/{transfer_id}/approve",
    response_model=schemas.TransferOut,
)
def approve_transfer_endpoint(
    transfer_id: int,
    x_role: Optional[str] = Header(None, alias="X-Role"),
    db: Session = Depends(get_db),
):
    try:
        transfer = approve_transfer(db, transfer_id, x_role or "")
    except TransferForbidden as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except TransferNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except TransferConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return _transfer_out(transfer)


@app.post(
    "/api/transfers/{transfer_id}/reject",
    response_model=schemas.TransferOut,
)
def reject_transfer_endpoint(
    transfer_id: int,
    x_role: Optional[str] = Header(None, alias="X-Role"),
    db: Session = Depends(get_db),
):
    try:
        transfer = reject_transfer(db, transfer_id, x_role or "")
    except TransferForbidden as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except TransferNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except TransferConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return _transfer_out(transfer)


# ---------------------------------------------------------------------------
# Procurement
# ---------------------------------------------------------------------------
@app.get(
    "/api/procurement/recommendations",
    response_model=List[schemas.ProcurementRecommendationOut],
)
def list_procurement_recommendations(
    facility_id: Optional[int] = Query(None),
    medicine_id: Optional[int] = Query(None),
    urgency: Optional[str] = Query(None),
    source: Optional[str] = Query(None),
    supplier: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    _validate_filters(db, facility_id, medicine_id)
    wanted_urgency = urgency.strip().upper() if urgency else None
    if wanted_urgency and wanted_urgency not in PROCUREMENT_URGENCIES:
        raise HTTPException(
            status_code=400,
            detail="urgency must be one of "
            + ", ".join(sorted(PROCUREMENT_URGENCIES)),
        )
    if source and source not in PROCUREMENT_SOURCES:
        raise HTTPException(
            status_code=400,
            detail="source must be one of "
            + "; ".join(sorted(PROCUREMENT_SOURCES)),
        )
    recommendations = procurement_recommendations(db)
    if facility_id is not None:
        recommendations = [
            item
            for item in recommendations
            if item.facility_id == facility_id
        ]
    if medicine_id is not None:
        recommendations = [
            item
            for item in recommendations
            if item.medicine_id == medicine_id
        ]
    if wanted_urgency:
        recommendations = [
            item
            for item in recommendations
            if item.urgency == wanted_urgency
        ]
    if source:
        recommendations = [
            item for item in recommendations if item.source == source
        ]
    if supplier:
        recommendations = [
            item
            for item in recommendations
            if item.supplier == supplier
        ]
    return [_procurement_out(item) for item in recommendations]


@app.post(
    "/api/procurement/generate",
    response_model=List[schemas.ProcurementRecommendationOut],
)
def generate_procurement_drafts(
    facility_id: Optional[int] = Query(None),
    medicine_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
):
    """Create or refresh one draft purchase order per facility/medicine."""
    _validate_filters(db, facility_id, medicine_id)
    recommendations = procurement_recommendations(db, persist=True)
    if facility_id is not None:
        recommendations = [
            item for item in recommendations if item.facility_id == facility_id
        ]
    if medicine_id is not None:
        recommendations = [
            item for item in recommendations if item.medicine_id == medicine_id
        ]
    return [_procurement_out(item) for item in recommendations]


@app.get(
    "/api/procurement/by-supplier",
    response_model=schemas.ProcurementBySupplier,
)
def procurement_by_supplier(db: Session = Depends(get_db)):
    groups: Dict[str, Dict] = {}
    for recommendation in procurement_recommendations(db):
        if recommendation.recommended_quantity <= 0:
            continue
        group = groups.setdefault(
            recommendation.supplier,
            {
                "order_count": 0,
                "total_quantity": 0,
                "total_value": 0.0,
                "items": [],
            },
        )
        group["order_count"] += 1
        group["total_quantity"] += recommendation.recommended_quantity
        group["total_value"] += recommendation.estimated_cost
        group["items"].append(_procurement_out(recommendation))

    supplier_groups = [
        schemas.SupplierGroup(
            supplier=supplier,
            order_count=group["order_count"],
            total_quantity=group["total_quantity"],
            total_value=round(group["total_value"], 2),
            items=group["items"],
        )
        for supplier, group in sorted(
            groups.items(), key=lambda item: -item[1]["total_value"]
        )
    ]
    return schemas.ProcurementBySupplier(
        groups=supplier_groups,
        total_quantity=sum(
            group.total_quantity for group in supplier_groups
        ),
        total_value=round(
            sum(group.total_value for group in supplier_groups), 2
        ),
    )


@app.post(
    "/api/procurement/{order_id}/approve",
    response_model=schemas.PurchaseOrderOut,
)
def approve_purchase_order_endpoint(
    order_id: int,
    x_role: Optional[str] = Header(None, alias="X-Role"),
    db: Session = Depends(get_db),
):
    try:
        order = approve_purchase_order(db, order_id, x_role or "")
    except TransferForbidden as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except TransferNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except TransferConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return schemas.PurchaseOrderOut(
        id=order.id,
        facility_id=order.facility_id,
        facility_name=order.facility.name,
        medicine_id=order.medicine_id,
        medicine_name=order.medicine.name,
        supplier=order.supplier,
        quantity=order.quantity,
        estimated_cost=order.estimated_cost,
        order_by_date=order.order_by_date,
        expected_arrival_date=order.expected_arrival_date,
        urgency=order.urgency,
        status=order.status,
        decided_by=order.decided_by,
        decided_at=order.decided_at,
    )


# ---------------------------------------------------------------------------
# Audit log
# ---------------------------------------------------------------------------
@app.get("/api/audit-log", response_model=List[schemas.AuditEntryOut])
def list_audit_log(
    action: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=500),
    db: Session = Depends(get_db),
):
    wanted = action.strip().upper() if action else None
    if wanted and wanted not in {
        "APPROVED",
        "REJECTED",
        "PURCHASE_ORDER_APPROVED",
    }:
        raise HTTPException(
            status_code=400,
            detail="action must be APPROVED, REJECTED or PURCHASE_ORDER_APPROVED",
        )
    return audit_entries(db, action=wanted, limit=limit)


# ---------------------------------------------------------------------------
# Explanations and questions
# ---------------------------------------------------------------------------
@app.get("/api/explain/{kind}/{key}", response_model=schemas.ExplanationOut)
def explain_endpoint(kind: str, key: str, db: Session = Depends(get_db)):
    try:
        return explain(kind, key, db)
    except ExplainBadRequest as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except ExplainNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.post("/api/ask", response_model=schemas.AskResponse)
def ask_endpoint(
    request: schemas.AskRequest, db: Session = Depends(get_db)
):
    if not request.question or not request.question.strip():
        raise HTTPException(status_code=400, detail="Question cannot be empty")
    result = answer_question(db, request.question)
    return schemas.AskResponse(question=request.question, **result)


# ---------------------------------------------------------------------------
# Guided demo: reset, what-if and platform impact
# ---------------------------------------------------------------------------
@app.post("/api/demo/reset", response_model=schemas.DemoResetOut)
def reset_demo_endpoint(
    x_role: Optional[str] = Header(None, alias="X-Role"),
    db: Session = Depends(get_db),
):
    if (x_role or "") != AUTHORISED_ROLE:
        raise HTTPException(
            status_code=403,
            detail="X-Role must be {}".format(AUTHORISED_ROLE),
        )
    return reset_demo(db)


@app.post("/api/whatif", response_model=schemas.WhatIfOut)
def what_if_endpoint(
    request: schemas.WhatIfRequest, db: Session = Depends(get_db)
):
    try:
        return what_if(
            db,
            demand_change_percent=request.demand_change_percent,
            supplier_delay_days=request.supplier_delay_days,
            facility_id=request.facility_id,
            medicine_id=request.medicine_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get("/api/impact", response_model=schemas.ImpactOut)
def impact_endpoint(db: Session = Depends(get_db)):
    return impact_report(db)


# ---------------------------------------------------------------------------
# Supply intelligence (powers the dashboard)
# ---------------------------------------------------------------------------
@app.get("/api/dashboard/overview", response_model=schemas.DashboardOverview)
def get_dashboard_overview(db: Session = Depends(get_db)):
    return overview(db)


@app.get("/api/summary", response_model=schemas.Summary)
def get_summary(db: Session = Depends(get_db)):
    today = date.today()
    facilities = {f.id: f for f in db.query(models.Facility).all()}
    medicines = {m.id: m for m in db.query(models.Medicine).all()}
    batches = db.query(models.InventoryBatch).all()

    value = sum(
        batch.quantity * medicines[batch.medicine_id].unit_cost for batch in batches
    )
    near_expiry = [
        batch
        for batch in batches
        if 0 <= _days_to_expiry(batch.expiry_date, today) <= 90
    ]

    predictions = predict_stockouts(db, today=today)
    stockout_risks = sum(
        1 for prediction in predictions if prediction.will_run_out_before_replenishment
    )
    overstocked = sum(
        1
        for prediction in predictions
        if prediction.risk_level == "LOW"
        and prediction.days_until_stockout is not None
        and prediction.days_until_stockout > 120
    )

    consumption_30d = (
        db.query(func.coalesce(func.sum(models.ConsumptionRecord.quantity), 0))
        .filter(models.ConsumptionRecord.consumed_on >= today - timedelta(days=29))
        .scalar()
    )

    return schemas.Summary(
        facilities=len(facilities),
        medicines=len(medicines),
        inventory_batches=len(batches),
        total_units=sum(batch.quantity for batch in batches),
        inventory_value=round(value, 2),
        near_expiry_batches=len(near_expiry),
        near_expiry_units=sum(batch.quantity for batch in near_expiry),
        stockout_risks=stockout_risks,
        overstocked_items=overstocked,
        consumption_last_30_days=int(consumption_30d),
    )


@app.get("/api/alerts", response_model=List[schemas.Alert])
def get_alerts(db: Session = Depends(get_db)):
    today = date.today()
    facilities = {f.id: f for f in db.query(models.Facility).all()}
    medicines = {m.id: m for m in db.query(models.Medicine).all()}
    batches = db.query(models.InventoryBatch).all()
    predictions = predict_stockouts(db, today=today)

    alerts: List[schemas.Alert] = []
    batches_by_pair = {}
    for batch in batches:
        batches_by_pair.setdefault(
            (batch.facility_id, batch.medicine_id), []
        ).append(batch)

    # Near-expiry stock that will actually be left unused, grouped per pair.
    waste_by_pair: Dict[Tuple[int, int], Dict] = {}
    for row in predict_expiry(db, today=today):
        if row.status not in ("EXPIRED", "WILL_EXPIRE_UNUSED"):
            continue
        entry = waste_by_pair.setdefault(
            (row.facility_id, row.medicine_id),
            {
                "units": 0.0,
                "value": 0.0,
                "soonest": row.days_to_expiry,
                "largest": row.expected_wastage_units,
                "action": row.recommended_action,
            },
        )
        entry["units"] += row.expected_wastage_units
        entry["value"] += row.wastage_value
        entry["soonest"] = min(entry["soonest"], row.days_to_expiry)
        if row.expected_wastage_units > entry["largest"]:
            entry["largest"] = row.expected_wastage_units
            entry["action"] = row.recommended_action

    for (fid, mid), entry in waste_by_pair.items():
        soonest = entry["soonest"]
        if soonest <= 30:
            severity = "critical"
        elif soonest <= 60:
            severity = "warning"
        else:
            severity = "info"
        units = round(entry["units"], 1)
        alerts.append(
            schemas.Alert(
                type="near_expiry",
                severity=severity,
                facility_id=fid,
                facility_name=facilities[fid].name,
                medicine_id=mid,
                medicine_name=medicines[mid].name,
                quantity=int(round(units)),
                days_to_expiry=soonest,
                message="{} units (₹{:.0f}) will expire unused. {}".format(
                    units, entry["value"], entry["action"]
                ),
            )
        )

    # Stockout and redistribution alerts come from the prediction module.
    for prediction in predictions:
        if prediction.risk_level == "LOW":
            continue
        severity = (
            "critical" if prediction.risk_level == "CRITICAL" else "warning"
        )
        message = (
            "{:.1f} days of stock ({} units) against a {}-day supplier lead "
            "time; confidence {:.2f}.".format(
                prediction.days_until_stockout,
                prediction.current_stock,
                prediction.lead_time_days,
                prediction.confidence,
            )
        )
        decision = evaluate_donors(
            prediction, predictions, facilities, batches_by_pair, today
        )
        declines: List[schemas.DonorDeclineOut] = []
        if decision.donor is not None:
            donor = decision.donor
            message += (
                " {} can spare {} units ({:.0f} days cover, {:.1f} km away, "
                "about {:.1f} h in transit)."
            ).format(
                donor.facility_name,
                donor.spare_units,
                donor.days_of_cover,
                donor.distance_km,
                donor.transit_hours,
            )
            if donor.near_expiry_units:
                message += " {} of them expire within 90 days.".format(
                    donor.near_expiry_units
                )
        else:
            message += _decline_message(decision)
            declines = [
                schemas.DonorDeclineOut(
                    facility_id=decline.facility_id,
                    facility_name=decline.facility_name,
                    reason=decline.reason,
                    distance_km=decline.distance_km,
                    days_of_cover=decline.days_of_cover,
                )
                for decline in decision.declines
            ]
        alerts.append(
            schemas.Alert(
                type="stockout_risk",
                severity=severity,
                facility_id=prediction.facility_id,
                facility_name=prediction.facility_name,
                medicine_id=prediction.medicine_id,
                medicine_name=prediction.medicine_name,
                quantity=prediction.current_stock,
                days_of_stock=prediction.days_until_stockout,
                message=message,
                donor_declines=declines,
            )
        )

    # Overstocked pairs (more than 120 days of predicted cover).
    for prediction in predictions:
        if (
            prediction.risk_level != "LOW"
            or prediction.days_until_stockout is None
            or prediction.days_until_stockout <= 120
        ):
            continue
        alerts.append(
            schemas.Alert(
                type="overstock",
                severity="info",
                facility_id=prediction.facility_id,
                facility_name=prediction.facility_name,
                medicine_id=prediction.medicine_id,
                medicine_name=prediction.medicine_name,
                quantity=prediction.current_stock,
                days_of_stock=prediction.days_until_stockout,
                message="{:.0f} days of cover ({} units). Consider redirecting "
                "to a low-stock facility.".format(
                    prediction.days_until_stockout, prediction.current_stock
                ),
            )
        )

    priority = {"critical": 0, "warning": 1, "info": 2}
    alerts.sort(key=lambda alert: (priority[alert.severity], alert.type))
    return alerts


# Local Swagger UI assets: /docs works with no internet access.
if os.path.isdir(STATIC_DIR):
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

# Serve the production frontend from the same process (one command, one URL).
if os.path.isdir(DIST_DIR):
    app.mount("/", StaticFiles(directory=DIST_DIR, html=True), name="frontend")
else:
    @app.get("/", include_in_schema=False)
    def frontend_missing():
        return JSONResponse(
            status_code=503,
            content={
                "detail": "Frontend build not found. Run `python run.py` from the project root."
            },
        )
