"""Backtest of the stockout demand forecast.

Four non-overlapping 14-day holdout windows are hidden in turn, going back
from the latest consumption day. Each window is forecast from the 30 days
before it, using the stockout module's own functions (no second
implementation), and three forecasts are scored against the real average of
the hidden days:

* ``baseline``: the plain 30-day average.
* ``weighted``: the stockout module's weighted daily demand, exactly as the
  stockout, procurement and expiry pages use it. This is "what the app uses";
  the module reports the trend separately and never adds it to demand.
* ``weighted_trend``: an experimental variant that adds half the Holt trend,
  projected over the holdout and capped at 25% of the weighted level. It is
  measured only; the stockout module is not switched to it.

Scores are averaged over the four windows so one lucky or unlucky window
cannot decide the result.
"""

from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import func

from .. import models
from ..generator import SCENARIO_PROFILES
from .stockout import (
    WINDOW_DAYS,
    exponential_trend,
    weighted_daily_demand,
)

HORIZON_DAYS = 14
WINDOW_COUNT = 4
TREND_SHRINK = 0.5
MAX_ADJUSTMENT_SHARE = 0.25
CLEAR_MARGIN_POINTS = 1.0
CLEAR_MARGIN_WINDOWS = 3

FORECASTS = ("baseline", "weighted", "weighted_trend")
DESIGNED_NOTE = (
    "The designed demo pairs are scripted cases with demand ramps, spikes and "
    "fixed rates, so they test the scenario rather than the forecasting "
    "method and are not a fair accuracy test."
)


def _score(errors: List[float]) -> Dict[str, float]:
    """Mean absolute percentage error and the share within 20%."""
    if not errors:
        return {"mape": 0.0, "within_20_share": 0.0}
    return {
        "mape": round(sum(errors) / len(errors), 2),
        "within_20_share": round(
            sum(1 for error in errors if error <= 20.0) / len(errors), 4
        ),
    }


def _average(scores: List[Dict[str, float]]) -> Dict[str, float]:
    """Mean of per-window scores; each window counts the same."""
    if not scores:
        return {"mape": 0.0, "within_20_share": 0.0}
    return {
        "mape": round(sum(score["mape"] for score in scores) / len(scores), 2),
        "within_20_share": round(
            sum(score["within_20_share"] for score in scores) / len(scores), 4
        ),
    }


def forecast_demands(training: List[int]) -> Dict[str, float]:
    """The three forecasts for one training series, using stockout functions."""
    if not training:
        return {"baseline": 0.0, "weighted": 0.0, "weighted_trend": 0.0}

    level = weighted_daily_demand(training)  # what the stockout module uses
    trend = exponential_trend(training)
    adjustment = trend * TREND_SHRINK * HORIZON_DAYS / 2.0
    cap = abs(level) * MAX_ADJUSTMENT_SHARE
    adjustment = max(-cap, min(cap, adjustment))
    return {
        "baseline": sum(training) / len(training),
        "weighted": level,
        "weighted_trend": max(0.0, level + adjustment),
    }


def _best_of(scores: Dict[str, Dict[str, float]]) -> str:
    """Lowest average error wins; more pairs within 20% breaks a tie."""
    return min(
        FORECASTS,
        key=lambda key: (
            scores[key]["mape"],
            -scores[key]["within_20_share"],
            FORECASTS.index(key),
        ),
    )


def _clear_margin_windows(windows: List[Dict[str, Any]]) -> int:
    """Windows where the damped variant beats both other forecasts by >1pp."""
    count = 0
    for window in windows:
        rivals = min(window["baseline"]["mape"], window["weighted"]["mape"])
        if rivals - window["weighted_trend"]["mape"] > CLEAR_MARGIN_POINTS:
            count += 1
    return count


def _verdict(
    best: str,
    overall: Dict[str, Dict[str, float]],
    windows: int,
    clear_windows: int,
) -> str:
    """One plain-English sentence built from the measured numbers."""
    baseline = overall["baseline"]["mape"]
    weighted = overall["weighted"]["mape"]
    damped = overall["weighted_trend"]["mape"]

    if best == "weighted":
        gap = baseline - weighted
        if gap < 0.05:
            comparison = "level with"
        elif gap < 0.5:
            comparison = "only just ahead of"
        else:
            comparison = "ahead of"
        return (
            f"What the app uses, a weighted {WINDOW_DAYS}-day average, had the "
            f"lowest average error at {weighted:.1f}%, {comparison} the plain "
            f"{WINDOW_DAYS}-day average at {baseline:.1f}% and ahead of the "
            f"damped-trend variant at {damped:.1f}% across {windows} hidden "
            f"two-week windows."
        )
    if best == "baseline":
        return (
            f"The plain {WINDOW_DAYS}-day average beat what the app uses, "
            f"{baseline:.1f}% average error against {weighted:.1f}% for the "
            f"app's weighted average and {damped:.1f}% for the damped-trend "
            f"variant across {windows} hidden two-week windows, so the recent "
            f"days' extra weight did not pay off here."
        )
    if clear_windows >= CLEAR_MARGIN_WINDOWS:
        return (
            f"The experimental damped-trend variant scored best at "
            f"{damped:.1f}% against {weighted:.1f}% for what the app uses, and "
            f"it won by more than a point of error in {clear_windows} of "
            f"{windows} windows, but the stockout module still uses the plain "
            f"weighted average."
        )
    return (
        f"The experimental damped-trend variant had the lowest average error "
        f"({damped:.1f}% against {weighted:.1f}% for what the app uses), but its "
        f"lead was not consistent enough to act on, so the stockout module "
        f"still uses the plain weighted average."
    )


def backtest_pairs(
    db, today: Optional[date] = None
) -> List[Dict[str, Any]]:
    """Per-pair, per-window forecast errors for the four holdout windows."""
    latest = db.query(func.max(models.ConsumptionRecord.consumed_on)).scalar()
    if latest is None:
        return []
    if today is not None:
        latest = min(latest, today)

    lookback = HORIZON_DAYS * WINDOW_COUNT + WINDOW_DAYS - 1
    first_day = latest - timedelta(days=lookback - 1)

    records = (
        db.query(
            models.ConsumptionRecord.facility_id,
            models.ConsumptionRecord.medicine_id,
            models.ConsumptionRecord.consumed_on,
            models.ConsumptionRecord.quantity,
        )
        .filter(
            models.ConsumptionRecord.consumed_on >= first_day,
            models.ConsumptionRecord.consumed_on <= latest,
        )
        .all()
    )

    history: Dict[Tuple[int, int], Dict[date, int]] = {}
    for facility_id, medicine_id, consumed_on, quantity in records:
        day_map = history.setdefault((facility_id, medicine_id), {})
        day_map[consumed_on] = day_map.get(consumed_on, 0) + quantity

    if not history:
        return []

    facilities = {
        facility.id: facility.name
        for facility in db.query(models.Facility).all()
    }
    medicines = {
        medicine.id: medicine.name
        for medicine in db.query(models.Medicine).all()
    }

    rows: List[Dict[str, Any]] = []
    for index in range(WINDOW_COUNT):
        holdout_end = latest - timedelta(days=HORIZON_DAYS * index)
        holdout_start = holdout_end - timedelta(days=HORIZON_DAYS - 1)
        training_end = holdout_start - timedelta(days=1)
        training_start = training_end - timedelta(days=WINDOW_DAYS - 1)

        for (facility_id, medicine_id), day_map in sorted(history.items()):
            training = [
                day_map.get(training_start + timedelta(days=offset), 0)
                for offset in range(WINDOW_DAYS)
            ]
            hidden = [
                day_map.get(holdout_start + timedelta(days=offset), 0)
                for offset in range(HORIZON_DAYS)
            ]
            actual = sum(hidden) / HORIZON_DAYS
            if actual <= 0:
                # No demand to compare against; percentage error is undefined.
                continue

            forecasts = forecast_demands(training)
            facility_name = facilities[facility_id]
            medicine_name = medicines[medicine_id]
            row: Dict[str, Any] = {
                "window": index + 1,
                "facility_id": facility_id,
                "facility_name": facility_name,
                "medicine_id": medicine_id,
                "medicine_name": medicine_name,
                "designed": (facility_name, medicine_name) in SCENARIO_PROFILES,
                "actual": round(actual, 4),
            }
            for key in FORECASTS:
                value = forecasts[key]
                row[key] = round(value, 4)
                row[f"{key}_error"] = abs(value - actual) / actual * 100.0
            rows.append(row)
    return rows


def forecast_accuracy(db, today: Optional[date] = None) -> Dict[str, Any]:
    """Averaged and per-window accuracy for all three forecasts."""
    rows = backtest_pairs(db, today=today)
    if not rows:
        no_data = {"mape": 0.0, "within_20_share": 0.0}
        return {
            "horizon_days": HORIZON_DAYS,
            "training_days": WINDOW_DAYS,
            "window_count": WINDOW_COUNT,
            "latest_data_day": None,
            "windows": [],
            "baseline": no_data,
            "weighted": no_data,
            "weighted_trend": no_data,
            "best_forecast": "baseline",
            "app_forecast_is_best": False,
            "verdict": "There is no consumption history to score yet.",
            "random_pairs": {"pairs": 0, **{key: no_data for key in FORECASTS}},
            "designed_pairs": {"pairs": 0, **{key: no_data for key in FORECASTS}},
            "designed_note": DESIGNED_NOTE,
            "experimental_clear_win": False,
            "experimental_clear_windows": 0,
        }

    latest = db.query(func.max(models.ConsumptionRecord.consumed_on)).scalar()
    if today is not None:
        latest = min(latest, today)

    def window_scores(window_rows: List[Dict[str, Any]]) -> Dict[str, Dict[str, float]]:
        return {
            key: _score([row[f"{key}_error"] for row in window_rows])
            for key in FORECASTS
        }

    windows: List[Dict[str, Any]] = []
    for index in range(WINDOW_COUNT):
        window_rows = [row for row in rows if row["window"] == index + 1]
        holdout_end = latest - timedelta(days=HORIZON_DAYS * index)
        holdout_start = holdout_end - timedelta(days=HORIZON_DAYS - 1)
        training_end = holdout_start - timedelta(days=1)
        training_start = training_end - timedelta(days=WINDOW_DAYS - 1)
        scores = window_scores(window_rows)
        windows.append(
            {
                "window": index + 1,
                "holdout_start": holdout_start,
                "holdout_end": holdout_end,
                "training_start": training_start,
                "training_end": training_end,
                "pairs": len(window_rows),
                "baseline": scores["baseline"],
                "weighted": scores["weighted"],
                "weighted_trend": scores["weighted_trend"],
                "best_forecast": _best_of(scores),
            }
        )

    overall = {
        key: _average([window[key] for window in windows if window["pairs"]])
        for key in FORECASTS
    }
    best = _best_of(overall)
    clear_windows = _clear_margin_windows(windows)

    def group(group_rows: List[Dict[str, Any]]) -> Dict[str, Any]:
        per_window = []
        for window in windows:
            rows_in_window = [
                row for row in group_rows if row["window"] == window["window"]
            ]
            if rows_in_window:
                per_window.append(window_scores(rows_in_window))
        averaged = {
            key: _average([scores[key] for scores in per_window])
            for key in FORECASTS
        }
        return {"pairs": len(group_rows), **averaged}

    designed = [row for row in rows if row["designed"]]
    random_pairs = [row for row in rows if not row["designed"]]

    return {
        "horizon_days": HORIZON_DAYS,
        "training_days": WINDOW_DAYS,
        "window_count": WINDOW_COUNT,
        "latest_data_day": latest,
        "windows": windows,
        "baseline": overall["baseline"],
        "weighted": overall["weighted"],
        "weighted_trend": overall["weighted_trend"],
        "best_forecast": best,
        "app_forecast_is_best": best == "weighted",
        "verdict": _verdict(best, overall, len(windows), clear_windows),
        "random_pairs": group(random_pairs),
        "designed_pairs": group(designed),
        "designed_note": DESIGNED_NOTE,
        "experimental_clear_win": clear_windows >= CLEAR_MARGIN_WINDOWS,
        "experimental_clear_windows": clear_windows,
    }
