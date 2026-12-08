"""Simulated medicine supply data for Bengaluru healthcare facilities.

Everything is generated deterministically (fixed random seed) so the demo
dataset can be rebuilt reproducibly. Run `python -m app.seed` to rebuild it.
"""

import random
import re
from datetime import date, timedelta
from typing import Dict, List, Tuple

from sqlalchemy.orm import Session

from . import models
from .cache import bump
from .predictions.expiry import fefo_allocation
from .predictions.stockout import RISK_ORDER, predict_stockouts

HISTORY_DAYS = 180

FACILITIES = [
    {
        "name": "Victoria Hospital",
        "facility_type": "Hospital",
        "latitude": 12.9592,
        "longitude": 77.5753,
        "beds": 1400,
        "scale": 1.7,
    },
    {
        "name": "Bowring & Lady Curzon Hospital",
        "facility_type": "Hospital",
        "latitude": 12.9941,
        "longitude": 77.6020,
        "beds": 500,
        "scale": 1.1,
    },
    {
        "name": "St. John's Medical College Hospital",
        "facility_type": "Hospital",
        "latitude": 12.9299,
        "longitude": 77.6213,
        "beds": 1200,
        "scale": 1.5,
    },
    {
        "name": "Manipal Hospital Old Airport Road",
        "facility_type": "Hospital",
        "latitude": 12.9601,
        "longitude": 77.6490,
        "beds": 650,
        "scale": 1.3,
    },
    {
        "name": "Jayadeva Institute of Cardiology",
        "facility_type": "Hospital",
        "latitude": 12.9250,
        "longitude": 77.5990,
        "beds": 900,
        "scale": 1.4,
    },
    {
        "name": "Indiranagar Urban Health Clinic",
        "facility_type": "Clinic",
        "latitude": 12.9719,
        "longitude": 77.6412,
        "beds": 20,
        "scale": 0.35,
    },
    {
        "name": "Whitefield Primary Health Centre",
        "facility_type": "PHC",
        "latitude": 12.9698,
        "longitude": 77.7500,
        "beds": 10,
        "scale": 0.5,
    },
    {
        "name": "Anekal Rural Primary Health Centre",
        "facility_type": "PHC",
        "latitude": 12.7080,
        "longitude": 77.6960,
        "beds": 6,
        "scale": 0.4,
    },
]

# name, category, unit, unit_cost (INR), lead time (days), base daily demand, reorder level
MEDICINES = [
    ("Paracetamol 500 mg", "Analgesic", "tablet", 1.20, 3, 180, 4000),
    ("Ibuprofen 400 mg", "NSAID", "tablet", 1.80, 4, 90, 2000),
    ("Amoxicillin 500 mg", "Antibiotic", "capsule", 4.50, 5, 45, 900),
    ("Azithromycin 250 mg", "Antibiotic", "tablet", 9.00, 6, 25, 500),
    ("Cetirizine 10 mg", "Antihistamine", "tablet", 0.90, 12, 60, 1200),
    ("Metformin 500 mg", "Antidiabetic", "tablet", 2.10, 5, 120, 2500),
    ("Insulin (Regular) 100 IU", "Antidiabetic", "vial", 180.00, 9, 14, 300),
    ("Glimepiride 2 mg", "Antidiabetic", "tablet", 3.40, 6, 30, 700),
    ("Amlodipine 5 mg", "Antihypertensive", "tablet", 1.50, 4, 110, 2200),
    ("Telmisartan 40 mg", "Antihypertensive", "tablet", 3.20, 5, 95, 2000),
    ("Atorvastatin 10 mg", "Lipid-lowering", "tablet", 2.80, 6, 85, 1800),
    ("Aspirin 75 mg", "Antiplatelet", "tablet", 0.70, 3, 70, 1500),
    ("ORS Powder", "Rehydration", "sachet", 6.50, 3, 100, 2000),
    ("Pantoprazole 40 mg", "Gastrointestinal", "tablet", 2.40, 5, 55, 1200),
    ("Ondansetron 4 mg", "Antiemetic", "tablet", 4.00, 6, 32, 700),
    ("Salbutamol Inhaler 100 mcg", "Respiratory", "inhaler", 155.00, 8, 12, 200),
    ("Amoxicillin-Clavulanate 625 mg", "Antibiotic", "tablet", 14.00, 7, 20, 450),
    ("Ceftriaxone 1 g Injection", "Antibiotic", "vial", 42.00, 8, 10, 220),
    ("Diclofenac 50 mg", "NSAID", "tablet", 1.40, 4, 45, 1000),
    ("Ferrous Sulphate + Folic Acid", "Supplement", "tablet", 0.80, 4, 65, 1400),
    ("Vitamin D3 60000 IU", "Supplement", "sachet", 22.00, 7, 8, 180),
    ("Chlorhexidine 5% Solution", "Antiseptic", "bottle", 85.00, 6, 6, 120),
    ("Ringer's Lactate 500 ml", "IV Fluid", "bag", 48.00, 5, 18, 400),
    ("Normal Saline 0.9% 500 ml", "IV Fluid", "bag", 42.00, 5, 20, 450),
    ("Hydrocortisone 100 mg Injection", "Steroid", "vial", 36.00, 7, 7, 160),
]

VICTORIA = "Victoria Hospital"
BOWRING = "Bowring & Lady Curzon Hospital"
ST_JOHNS = "St. John's Medical College Hospital"
MANIPAL = "Manipal Hospital Old Airport Road"
JAYADEVA = "Jayadeva Institute of Cardiology"
INDIRANAGAR = "Indiranagar Urban Health Clinic"
WHITEFIELD = "Whitefield Primary Health Centre"
ANEKAL = "Anekal Rural Primary Health Centre"

INSULIN = "Insulin (Regular) 100 IU"
CEFTRIAXONE = "Ceftriaxone 1 g Injection"
SALBUTAMOL = "Salbutamol Inhaler 100 mcg"
AZITHROMYCIN = "Azithromycin 250 mg"
ORS = "ORS Powder"
PARACETAMOL = "Paracetamol 500 mg"
AMLODIPINE = "Amlodipine 5 mg"
METFORMIN = "Metformin 500 mg"

SCENARIO_FACILITY_A = VICTORIA
SCENARIO_FACILITY_B = BOWRING
SCENARIO_FACILITY_C = ST_JOHNS
SCENARIO_MEDICINE = "Amoxicillin 500 mg"

# The problem-statement table: medicine X is the existing Amoxicillin case
# (5 / 100 / 20 units), Y and Z use two medicines with no other designed case.
SCENARIO_MEDICINE_Y = "Ibuprofen 400 mg"
SCENARIO_MEDICINE_Z = "Cetirizine 10 mg"

# Per-day demand profile for the demo pairs. `rising` ramps the last 30 days
# upwards, `spike` lifts the last 10 days to 4x demand, and the 30-day mean
# stays `daily`.
SCENARIO_PROFILES: Dict[Tuple[str, str], Dict] = {
    # Amoxicillin story: tight cover against near-expiry surplus.
    (VICTORIA, SCENARIO_MEDICINE): {"daily": 1.25, "rising": True},
    (BOWRING, SCENARIO_MEDICINE): {"daily": 1.7},
    (ST_JOHNS, SCENARIO_MEDICINE): {"daily": 0.8},
    # Shortages: 3 CRITICAL (3-5 days), 3 HIGH (6-10), 3 MEDIUM (11-20).
    (VICTORIA, INSULIN): {"daily": 2.0},
    (BOWRING, CEFTRIAXONE): {"daily": 1.5},
    (INDIRANAGAR, SALBUTAMOL): {"daily": 1.0},
    (MANIPAL, AZITHROMYCIN): {"daily": 2.0},
    (ST_JOHNS, INSULIN): {"daily": 1.5},
    (VICTORIA, ORS): {"daily": 2.5},
    (JAYADEVA, PARACETAMOL): {"daily": 1.5},
    (WHITEFIELD, AMLODIPINE): {"daily": 0.5},
    (ANEKAL, METFORMIN): {"daily": 0.4},
    # Surplus donors, each within 5-25 km of its shortage pair. Three hold a
    # near-expiry batch that expires unused at their own demand rate.
    (INDIRANAGAR, INSULIN): {"daily": 0.6},
    (ST_JOHNS, CEFTRIAXONE): {"daily": 0.6},
    (ST_JOHNS, SALBUTAMOL): {"daily": 0.6},
    (VICTORIA, AZITHROMYCIN): {"daily": 1.0},
    (ST_JOHNS, ORS): {"daily": 0.6},
    (MANIPAL, PARACETAMOL): {"daily": 0.8},
    (BOWRING, AMLODIPINE): {"daily": 0.8},
    (WHITEFIELD, METFORMIN): {"daily": 0.3},
    # Sudden demand spike: Paracetamol at Victoria jumps 6x for 10 days.
    (VICTORIA, PARACETAMOL): {
        "daily": 1.0,
        "spike": True,
        "spike_multiplier": 6.0,
    },
    # Medicine Y (80 / 10 / 15 units): Victoria keeps 80 days of cover,
    # Bowring has 10 days and St. John's 7.5 days, both HIGH risk.
    (VICTORIA, SCENARIO_MEDICINE_Y): {"daily": 1},
    (BOWRING, SCENARIO_MEDICINE_Y): {"daily": 1},
    (ST_JOHNS, SCENARIO_MEDICINE_Y): {"daily": 2},
    # Medicine Z (20 / 15 / 120 units): St. John's keeps 60 days of cover,
    # Victoria has 6.7 days and Bowring 7.5 days, both HIGH risk.
    (VICTORIA, SCENARIO_MEDICINE_Z): {"daily": 3},
    (BOWRING, SCENARIO_MEDICINE_Z): {"daily": 2},
    (ST_JOHNS, SCENARIO_MEDICINE_Z): {"daily": 2},
    # The other facilities use Y and Z steadily at 30 days of cover, so they
    # neither donate nor run short.
    (MANIPAL, SCENARIO_MEDICINE_Y): {"daily": 1},
    (JAYADEVA, SCENARIO_MEDICINE_Y): {"daily": 1},
    (INDIRANAGAR, SCENARIO_MEDICINE_Y): {"daily": 1},
    (WHITEFIELD, SCENARIO_MEDICINE_Y): {"daily": 1},
    (ANEKAL, SCENARIO_MEDICINE_Y): {"daily": 1},
    (MANIPAL, SCENARIO_MEDICINE_Z): {"daily": 1},
    (JAYADEVA, SCENARIO_MEDICINE_Z): {"daily": 1},
    (INDIRANAGAR, SCENARIO_MEDICINE_Z): {"daily": 1},
    (WHITEFIELD, SCENARIO_MEDICINE_Z): {"daily": 1},
    (ANEKAL, SCENARIO_MEDICINE_Z): {"daily": 1},
}

# Y and Z were random pairs before they became designed cases. Keep drawing
# the same random values for them (and discarding them) so every other pair's
# generated data stays exactly as it was.
PRESERVED_RANDOM_PAIRS = {
    (facility["name"], medicine)
    for facility in FACILITIES
    for medicine in (SCENARIO_MEDICINE_Y, SCENARIO_MEDICINE_Z)
}

# Deterministic batches for the demo pairs: (quantity, days until expiry).
# Every other facility/medicine pair keeps the random generator.
SCENARIO_BATCH_PLANS: Dict[Tuple[str, str], List[Tuple[int, int]]] = {
    (VICTORIA, SCENARIO_MEDICINE): [(5, 180)],
    # 100 units forcing ~40 units to expire unused.
    (BOWRING, SCENARIO_MEDICINE): [(60, 20), (40, 35)],
    (ST_JOHNS, SCENARIO_MEDICINE): [(20, 140)],
    # Shortage stock.
    (VICTORIA, INSULIN): [(8, 300)],
    (BOWRING, CEFTRIAXONE): [(5, 240)],
    (INDIRANAGAR, SALBUTAMOL): [(4, 300)],
    (MANIPAL, AZITHROMYCIN): [(16, 300)],
    (ST_JOHNS, INSULIN): [(12, 300)],
    (VICTORIA, ORS): [(20, 300)],
    (JAYADEVA, PARACETAMOL): [(24, 300)],
    (WHITEFIELD, AMLODIPINE): [(7, 300)],
    # 2.5 days of cover and the only surplus is 26 km away (declined), so the
    # supplier order is urgent: stock runs out before a delivery could arrive.
    (ANEKAL, METFORMIN): [(1, 300)],
    # Surplus stock. Near-expiry first batches are the FEFO waste cases.
    (INDIRANAGAR, INSULIN): [(50, 300)],
    (ST_JOHNS, CEFTRIAXONE): [(20, 12), (40, 200)],
    (ST_JOHNS, SALBUTAMOL): [(30, 10), (20, 200)],
    (VICTORIA, AZITHROMYCIN): [(20, 10), (60, 250)],
    (ST_JOHNS, ORS): [(50, 300)],
    (MANIPAL, PARACETAMOL): [(65, 300)],
    (BOWRING, AMLODIPINE): [(65, 300)],
    # 100 days of cover, but 30 km from Anekal: the only donation is declined.
    (WHITEFIELD, METFORMIN): [(30, 300)],
    (VICTORIA, PARACETAMOL): [(25, 300)],
    # Medicine Y and Z: the stock levels from the problem-statement table.
    (VICTORIA, SCENARIO_MEDICINE_Y): [(80, 300)],
    (BOWRING, SCENARIO_MEDICINE_Y): [(10, 300)],
    (ST_JOHNS, SCENARIO_MEDICINE_Y): [(15, 300)],
    (VICTORIA, SCENARIO_MEDICINE_Z): [(20, 300)],
    (BOWRING, SCENARIO_MEDICINE_Z): [(15, 300)],
    (ST_JOHNS, SCENARIO_MEDICINE_Z): [(120, 300)],
    # 30 days of cover elsewhere, so the only surplus is at A (Y) and C (Z).
    (MANIPAL, SCENARIO_MEDICINE_Y): [(30, 300)],
    (JAYADEVA, SCENARIO_MEDICINE_Y): [(30, 300)],
    (INDIRANAGAR, SCENARIO_MEDICINE_Y): [(30, 300)],
    (WHITEFIELD, SCENARIO_MEDICINE_Y): [(30, 300)],
    (ANEKAL, SCENARIO_MEDICINE_Y): [(30, 300)],
    (MANIPAL, SCENARIO_MEDICINE_Z): [(30, 300)],
    (JAYADEVA, SCENARIO_MEDICINE_Z): [(30, 300)],
    (INDIRANAGAR, SCENARIO_MEDICINE_Z): [(30, 300)],
    (WHITEFIELD, SCENARIO_MEDICINE_Z): [(30, 300)],
    (ANEKAL, SCENARIO_MEDICINE_Z): [(30, 300)],
}

WEEKDAY_FACTORS = [1.02, 1.06, 1.04, 1.03, 1.00, 0.88, 0.62]  # Mon..Sun


def _allocate(total: int, weights: List[float]) -> List[int]:
    """Deterministically split `total` into integers proportional to weights.

    Cumulative rounding spreads whole units evenly (e.g. 0.8/day alternates
    1,0,1,0...) instead of stacking the leftovers on the first days.
    """
    weight_sum = sum(weights) or 1.0
    scale = total / weight_sum
    values: List[int] = []
    cumulative = 0.0
    previous = 0
    for weight in weights:
        cumulative += weight
        boundary = int(round(cumulative * scale))
        values.append(boundary - previous)
        previous = boundary
    return values


def _scenario_daily_series(profile: Dict) -> List[int]:
    """Integer daily demand; `daily` is the baseline rate for normal days."""
    recent_days = 30
    if profile.get("spike"):
        spike_days = 10
        multiplier = profile.get("spike_multiplier", 4.0)
        weights = [1.0] * (recent_days - spike_days) + [multiplier] * spike_days
    elif profile.get("rising"):
        weights = [0.5 + index / (recent_days - 1) for index in range(recent_days)]
    else:
        weights = [1.0] * recent_days
    recent_total = int(round(profile["daily"] * sum(weights)))
    recent = _allocate(recent_total, weights)

    older_days = HISTORY_DAYS - recent_days
    older_total = int(round(profile["daily"] * 0.65 * older_days))
    older = _allocate(older_total, [1.0] * older_days)
    return older + recent


def _scenario_series() -> Dict[Tuple[str, str], List[int]]:
    return {
        key: _scenario_daily_series(profile)
        for key, profile in SCENARIO_PROFILES.items()
    }


def _random_daily_series(
    rng: random.Random, daily_base: float, today: date
) -> List[int]:
    """Random consumption: 1-3 demand spikes and daily weekday noise."""
    spikes = []
    for _ in range(rng.randint(1, 3)):
        start = rng.randint(5, HISTORY_DAYS - 6)
        spikes.append((start, rng.randint(2, 5), rng.uniform(1.8, 3.2)))

    quantities: List[int] = []
    for day_index in range(HISTORY_DAYS):
        consumed_on = today - timedelta(days=HISTORY_DAYS - 1 - day_index)
        weekday = WEEKDAY_FACTORS[consumed_on.weekday()]
        noise = max(0.15, rng.gauss(1.0, 0.18))
        spike = 1.0
        for start, length, multiplier in spikes:
            if start <= day_index < start + length:
                spike = max(spike, multiplier)
        quantities.append(
            max(0, int(round(daily_base * weekday * noise * spike)))
        )
    return quantities


def generate_consumption(
    seed: int = 42, today: date = None
) -> List[Dict]:
    """180 days of daily consumption for every facility/medicine pair."""
    rng = random.Random(seed)
    today = today or date.today()
    rows: List[Dict] = []

    scenario_series = _scenario_series()

    for facility in FACILITIES:
        for name, _category, _unit, _cost, _lead, base, _reorder in MEDICINES:
            scenario_key = (facility["name"], name)
            if scenario_key in scenario_series:
                if scenario_key in PRESERVED_RANDOM_PAIRS:
                    # Draw the old random series and throw it away.
                    _random_daily_series(
                        rng, base * facility["scale"], today
                    )
                for day_index, quantity in enumerate(scenario_series[scenario_key]):
                    consumed_on = today - timedelta(days=HISTORY_DAYS - 1 - day_index)
                    rows.append(
                        {
                            "facility_name": facility["name"],
                            "medicine_name": name,
                            "consumed_on": consumed_on,
                            "quantity": quantity,
                        }
                    )
                continue

            quantities = _random_daily_series(
                rng, base * facility["scale"], today
            )
            for day_index, quantity in enumerate(quantities):
                rows.append(
                    {
                        "facility_name": facility["name"],
                        "medicine_name": name,
                        "consumed_on": today
                        - timedelta(days=HISTORY_DAYS - 1 - day_index),
                        "quantity": quantity,
                    }
                )
    return rows


def _batch_plan(
    rng: random.Random, avg_daily: float, today: date
) -> List[Tuple[int, date]]:
    """Plan 1-3 batches with healthy cover and mixed expiry windows.

    Random pairs stay comfortably above the 20-day MEDIUM threshold; stockout
    and surplus stories come from the explicit scenario pairs only.
    """
    total = max(6, int(round(avg_daily * rng.uniform(36, 70))))
    batch_count = rng.randint(1, 3)
    plan: List[Tuple[int, date]] = []
    remaining = total

    for index in range(batch_count):
        if index == batch_count - 1:
            quantity = remaining
        else:
            quantity = max(1, int(remaining * rng.uniform(0.3, 0.6)))
            quantity = min(quantity, remaining - (batch_count - index - 1))
        remaining -= quantity

        # Rare near-expiry stock, and never sooner than the pair's cover, so
        # random pairs almost never project wastage. The designed cases carry
        # the expiry story instead.
        if rng.random() < 0.03:
            expiry = today + timedelta(days=rng.randint(60, 120))
        else:
            expiry = today + timedelta(days=rng.randint(120, 720))
        plan.append((quantity, expiry))
    return plan


def generate_inventory(
    seed: int = 42, today: date = None
) -> List[Dict]:
    """Build batches so stock levels reflect each pair's recent consumption."""
    rng = random.Random(seed + 1)
    today = today or date.today()
    fresh: List[Dict] = []

    daily_quantities: Dict[Tuple[str, str], int] = {}
    for row in generate_consumption(seed=seed, today=today):
        key = (row["facility_name"], row["medicine_name"])
        daily_quantities[key] = daily_quantities.get(key, 0) + row["quantity"]

    for facility in FACILITIES:
        for name, *_rest in MEDICINES:
            key = (facility["name"], name)
            avg_daily = daily_quantities.get(key, 0) / HISTORY_DAYS

            fixed_received = False
            if key in SCENARIO_BATCH_PLANS:
                if key in PRESERVED_RANDOM_PAIRS:
                    # Draw the old random plan and its received dates, then
                    # discard them so the stream for other pairs is unchanged.
                    discarded = _batch_plan(rng, avg_daily, today)
                    for _ in discarded:
                        rng.randint(5, 90)
                    fixed_received = True
                plan = [
                    (quantity, today + timedelta(days=days))
                    for quantity, days in SCENARIO_BATCH_PLANS[key]
                ]
            else:
                plan = _batch_plan(rng, avg_daily, today)

            for index, (quantity, expiry) in enumerate(plan, start=1):
                fresh.append(
                    {
                        "facility_name": facility["name"],
                        "medicine_name": name,
                        "batch_number": "BN-{}-{}-{}".format(
                            re.sub(r"[^A-Z]", "", facility["name"].upper())[:3],
                            re.sub(r"[^A-Z]", "", name.upper())[:3],
                            index,
                        ),
                        "quantity": quantity,
                        "expiry_date": expiry,
                        "received_date": (
                            today - timedelta(days=30)
                            if fixed_received
                            else today - timedelta(days=rng.randint(5, 90))
                        ),
                    }
                )
    return fresh


def seed_database(db: Session, seed: int = 42, today: date = None) -> Dict[str, int]:
    """Wipe and rebuild all simulated tables. Returns inserted row counts."""
    today = today or date.today()

    db.query(models.AuditLog).delete()
    db.query(models.PurchaseOrder).delete()
    db.query(models.Transfer).delete()
    db.query(models.ConsumptionRecord).delete()
    db.query(models.InventoryBatch).delete()
    db.query(models.Medicine).delete()
    db.query(models.Facility).delete()
    db.commit()

    facility_lookup = {}
    for facility in FACILITIES:
        record = models.Facility(
            name=facility["name"],
            facility_type=facility["facility_type"],
            latitude=facility["latitude"],
            longitude=facility["longitude"],
            beds=facility["beds"],
        )
        db.add(record)
        facility_lookup[facility["name"]] = record

    medicine_lookup = {}
    for name, category, unit, cost, lead_time, _base, reorder in MEDICINES:
        record = models.Medicine(
            name=name,
            category=category,
            unit=unit,
            unit_cost=cost,
            supplier_lead_time_days=lead_time,
            reorder_level=reorder,
        )
        db.add(record)
        medicine_lookup[name] = record

    db.flush()

    consumption_rows = generate_consumption(seed=seed, today=today)
    for row in consumption_rows:
        row["facility_id"] = facility_lookup[row.pop("facility_name")].id
        row["medicine_id"] = medicine_lookup[row.pop("medicine_name")].id
    db.bulk_insert_mappings(models.ConsumptionRecord, consumption_rows)

    inventory_rows = generate_inventory(seed=seed, today=today)
    for row in inventory_rows:
        row["facility_id"] = facility_lookup[row.pop("facility_name")].id
        row["medicine_id"] = medicine_lookup[row.pop("medicine_name")].id
    db.bulk_insert_mappings(models.InventoryBatch, inventory_rows)

    db.commit()
    bump(db)

    return {
        "facilities": len(facility_lookup),
        "medicines": len(medicine_lookup),
        "inventory_batches": len(inventory_rows),
        "consumption_records": len(consumption_rows),
    }


def _expiry_waste_fefo(batches, daily_demand: float, today: date) -> float:
    """Units left at expiry when stock is used soonest-expiry-first."""
    return sum(
        wasted
        for _batch, _days, _used, wasted, _before in fefo_allocation(
            batches, daily_demand, today
        )
    )


def scenario_report(db: Session, today: date = None) -> List[str]:
    """Scenario table: stock cover, risk level and expected FEFO waste."""
    today = today or date.today()
    facility_ids = {
        facility.name: facility.id
        for facility in db.query(models.Facility).all()
    }
    medicine_ids = {
        medicine.name: medicine.id
        for medicine in db.query(models.Medicine).all()
    }
    prediction_by_pair = {
        (prediction.facility_id, prediction.medicine_id): prediction
        for prediction in predict_stockouts(db, today=today)
    }
    batches_by_pair: Dict[Tuple[int, int], List] = {}
    for batch in db.query(models.InventoryBatch).all():
        batches_by_pair.setdefault(
            (batch.facility_id, batch.medicine_id), []
        ).append(batch)

    rows = []
    for facility_name, medicine_name in SCENARIO_PROFILES:
        pair = (facility_ids[facility_name], medicine_ids[medicine_name])
        prediction = prediction_by_pair[pair]
        waste = _expiry_waste_fefo(
            batches_by_pair.get(pair, []), prediction.daily_demand, today
        )
        cover = (
            "{:>7.1f}".format(prediction.days_until_stockout)
            if prediction.days_until_stockout is not None
            else "      n/a"
        )
        line = "  {:<36} {:<30} {:>6} {:>7.2f} {} {:>8} {:>6.1f}".format(
            facility_name + ":",
            medicine_name,
            prediction.current_stock,
            prediction.daily_demand,
            cover,
            prediction.risk_level,
            waste,
        )
        rows.append((RISK_ORDER[prediction.risk_level], line))

    rows.sort(key=lambda row: row[0])
    header = "  {:<36} {:<30} {:>6} {:>7} {:>7} {:>8} {:>6}".format(
        "Facility", "Medicine", "Stock", "Daily", "Cover", "Risk", "Waste"
    )
    return [header] + [line for _order, line in rows]
