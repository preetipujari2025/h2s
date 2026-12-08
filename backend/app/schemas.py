from datetime import date, datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field


class FacilityOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    facility_type: str
    latitude: float
    longitude: float
    beds: int


class FacilityDetail(FacilityOut):
    medicines_stocked: int
    total_units: int
    inventory_value: float


class MedicineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    category: str
    unit: str
    unit_cost: float
    supplier_lead_time_days: int
    reorder_level: int


class InventoryItem(BaseModel):
    id: int
    facility_id: int
    facility_name: str
    facility_type: str
    medicine_id: int
    medicine_name: str
    medicine_category: str
    batch_number: str
    quantity: int
    expiry_date: date
    days_to_expiry: int
    unit_cost: float
    stock_value: float


class ConsumptionPoint(BaseModel):
    date: date
    quantity: int
    facility_id: int
    facility_name: str
    medicine_id: int
    medicine_name: str


class ConsumptionResponse(BaseModel):
    count: int
    total_quantity: int
    items: List[ConsumptionPoint]


class StockoutPredictionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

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


class AccuracyScore(BaseModel):
    mape: float
    within_20_share: float


class AccuracyWindow(BaseModel):
    window: int
    holdout_start: date
    holdout_end: date
    training_start: date
    training_end: date
    pairs: int
    baseline: AccuracyScore
    weighted: AccuracyScore
    weighted_trend: AccuracyScore
    best_forecast: str


class AccuracyBreakdown(BaseModel):
    pairs: int
    baseline: AccuracyScore
    weighted: AccuracyScore
    weighted_trend: AccuracyScore


class ForecastAccuracyOut(BaseModel):
    horizon_days: int
    training_days: int
    window_count: int
    latest_data_day: Optional[date] = None
    windows: List[AccuracyWindow]
    baseline: AccuracyScore
    weighted: AccuracyScore
    weighted_trend: AccuracyScore
    best_forecast: str  # baseline | weighted | weighted_trend
    app_forecast_is_best: bool
    verdict: str
    random_pairs: AccuracyBreakdown
    designed_pairs: AccuracyBreakdown
    designed_note: str
    experimental_clear_win: bool
    experimental_clear_windows: int


class ProcurementRecommendationOut(BaseModel):
    purchase_order_id: Optional[int] = None
    facility_id: int
    facility_name: str
    medicine_id: int
    medicine_name: str
    supplier: str
    current_stock: int
    daily_demand: float
    trend_per_day: float
    risk_level: str
    days_until_stockout: Optional[float] = None
    incoming_transfers: int
    incoming_orders: int
    reorder_point: float
    recommended_quantity: int
    order_by_date: date
    expected_arrival_date: date
    estimated_cost: float
    urgency: str
    source: str


class PurchaseOrderOut(BaseModel):
    id: int
    facility_id: int
    facility_name: str
    medicine_id: int
    medicine_name: str
    supplier: str
    quantity: int
    estimated_cost: float
    order_by_date: date
    expected_arrival_date: date
    urgency: str
    status: str
    decided_by: Optional[str] = None
    decided_at: Optional[datetime] = None


class SupplierGroup(BaseModel):
    supplier: str
    order_count: int
    total_quantity: int
    total_value: float
    items: List[ProcurementRecommendationOut]


class ProcurementBySupplier(BaseModel):
    groups: List[SupplierGroup]
    total_quantity: int
    total_value: float


class TransferOut(BaseModel):
    id: int
    from_facility_id: int
    from_facility: str
    to_facility_id: int
    to_facility: str
    medicine_id: int
    medicine: str
    batch_id: int
    batch: str
    quantity: int
    distance_km: float
    eta_hours: float
    priority: str
    reason: str
    status: str
    created_at: datetime
    decided_by: Optional[str] = None
    decided_at: Optional[datetime] = None


class BatchExpiryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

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


class FacilityExpirySummary(BaseModel):
    facility_id: int
    facility_name: str
    wastage_units: float
    wastage_value: float


class ExpirySummary(BaseModel):
    total_wastage_units: float
    total_wastage_value: float
    already_expired_units: float = 0.0
    already_expired_value: float = 0.0
    by_facility: List[FacilityExpirySummary]


class SurplusRowOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    facility_id: int
    facility_name: str
    medicine_id: int
    medicine_name: str
    stock: int
    daily_demand: float
    days_of_cover: Optional[float] = None
    surplus_units: int
    surplus_value: float
    units_expiring_unused: float
    expiry_value: float
    expiry_surplus: bool
    recipient_facility_id: Optional[int] = None
    recipient_facility_name: Optional[str] = None
    distance_km: Optional[float] = None
    eta_hours: Optional[float] = None


class AuditEntryOut(BaseModel):
    time: datetime
    action: str
    actor: str
    summary: str
    details: Dict[str, Any] = Field(default_factory=dict)


class DashboardOverview(BaseModel):
    critical_shortages: int
    high_shortages: int
    expected_wastage_units: float
    expected_wastage_value: float
    pending_transfers: int
    urgent_procurement_orders: int
    procurement_order_count: int
    procurement_total_value: float
    facilities: int
    medicines: int


class DonorDeclineOut(BaseModel):
    facility_id: int
    facility_name: str
    reason: str  # below_safety_stock | too_far | expires_before_arrival | quantity_too_small
    distance_km: float
    days_of_cover: Optional[float] = None


class Alert(BaseModel):
    type: str  # stockout_risk | near_expiry | overstock
    severity: str  # critical | warning | info
    facility_id: int
    facility_name: str
    medicine_id: int
    medicine_name: str
    quantity: int
    days_of_stock: Optional[float] = None
    days_to_expiry: Optional[int] = None
    message: str
    donor_declines: List[DonorDeclineOut] = Field(default_factory=list)


class ExplanationOut(BaseModel):
    type: str
    id: str
    title: str
    why: str
    affected: List[str]
    action: str
    risk: str
    confidence: float
    data_used: List[str]
    facts: Dict[str, Any]
    narrative: str
    mode: str  # template | llm


class AskRequest(BaseModel):
    question: str


class AskResponse(BaseModel):
    question: str
    answered: bool
    intent: str
    answer: str
    facts: Dict[str, Any] = Field(default_factory=dict)
    data_used: List[str] = Field(default_factory=list)
    mode: str = "template"


class DemoResetOut(BaseModel):
    facilities: int
    medicines: int
    inventory_batches: int
    consumption_records: int
    transfers: int
    purchase_orders: int
    audit_entries: int


class WhatIfRequest(BaseModel):
    demand_change_percent: float = Field(..., ge=-50, le=200)
    supplier_delay_days: int = Field(..., ge=0, le=14)
    facility_id: Optional[int] = None
    medicine_id: Optional[int] = None


class RiskChangeOut(BaseModel):
    facility_id: int
    facility_name: str
    medicine_id: int
    medicine_name: str
    old_risk: str
    new_risk: str
    days_before: Optional[float] = None
    days_after: Optional[float] = None


class WhatIfOut(BaseModel):
    demand_change_percent: float
    supplier_delay_days: int
    facility_id: Optional[int] = None
    medicine_id: Optional[int] = None
    critical_shortages_before: int
    critical_shortages_after: int
    high_shortages_before: int
    high_shortages_after: int
    runs_out_before_delivery_before: int
    runs_out_before_delivery_after: int
    transfers_proposed: int
    procurement_orders_proposed: int
    expected_wastage_units_before: float
    expected_wastage_units_after: float
    expected_wastage_value_before: float
    expected_wastage_value_after: float
    risk_changes: List[RiskChangeOut]


class ImpactNumbers(BaseModel):
    stockouts: int
    wastage_units: float
    wastage_value: float
    affected_pairs: int


class ImpactDifference(BaseModel):
    stockouts_avoided: int
    stockouts_remaining: int
    new_stockouts: int
    wastage_units_saved: float
    wastage_value_saved: float
    affected_pairs_reduced: int


class ImpactPairOut(BaseModel):
    facility_id: int
    facility_name: str
    medicine_id: int
    medicine_name: str
    days_before: Optional[float] = None
    days_after: Optional[float] = None


class ImpactOut(BaseModel):
    without_platform: ImpactNumbers
    with_platform: ImpactNumbers
    difference: ImpactDifference
    fully_fixed_stockouts: int
    partly_fixed_stockouts: int
    unfixed_stockouts: int
    new_stockouts: int
    stockouts_fixed_by_orders: int
    stockouts_not_fixed_by_order: int
    proposals_generated_on_copy: bool
    partly_fixed_pairs: List[ImpactPairOut]
    pending_transfers_applied: int
    draft_orders_applied: int
    summary: str


class Summary(BaseModel):
    facilities: int
    medicines: int
    inventory_batches: int
    total_units: int
    inventory_value: float
    near_expiry_batches: int
    near_expiry_units: int
    stockout_risks: int
    overstocked_items: int
    consumption_last_30_days: int
