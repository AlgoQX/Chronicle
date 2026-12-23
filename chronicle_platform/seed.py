"""Synthetic data for the demo platform.

PIN directory: the real All India Pincode Directory (data.gov.in) could not be downloaded from the
build environment, so this generates a synthetic table with the same columns. Pass a real CSV to
`load_pincode_csv` to use the official directory instead.

Shipment events carry fake PII (GSTIN, PAN, Aadhaar-like ids, mobile numbers) on purpose, so the
masking layer has something to mask.
"""
from __future__ import annotations

import csv
import datetime as dt
import random
from pathlib import Path

PIN_COLUMNS = ["circlename", "regionname", "divisionname", "officename", "pincode",
               "officetype", "delivery", "district", "statename", "latitude", "longitude"]

# (state, first two PIN digits, districts, lat, lon, region bucket)
STATES = [
    ("TAMIL NADU", "60", ["Chennai", "Kanchipuram", "Tiruvallur"], 13.08, 80.27, "south"),
    ("TAMIL NADU", "64", ["Coimbatore", "Tiruppur", "Erode"], 11.01, 76.96, "south"),
    ("KARNATAKA", "56", ["Bengaluru Urban", "Bengaluru Rural", "Mysuru"], 12.97, 77.59, "south"),
    ("KERALA", "68", ["Ernakulam", "Thrissur", "Kottayam"], 9.93, 76.27, "south"),
    ("TELANGANA", "50", ["Hyderabad", "Rangareddy", "Medchal"], 17.38, 78.48, "south"),
    ("MAHARASHTRA", "40", ["Mumbai", "Thane", "Palghar"], 19.07, 72.88, "west"),
    ("MAHARASHTRA", "41", ["Pune", "Satara", "Ahmednagar"], 18.52, 73.86, "west"),
    ("GUJARAT", "38", ["Ahmedabad", "Gandhinagar", "Kheda"], 23.02, 72.57, "west"),
    ("DELHI", "11", ["New Delhi", "South Delhi", "North West Delhi"], 28.61, 77.21, "north"),
    ("UTTAR PRADESH", "20", ["Gautam Buddha Nagar", "Ghaziabad", "Aligarh"], 28.53, 77.39, "north"),
    ("PUNJAB", "14", ["Ludhiana", "Jalandhar", "Amritsar"], 30.90, 75.85, "north"),
    ("WEST BENGAL", "70", ["Kolkata", "Howrah", "North 24 Parganas"], 22.57, 88.36, "east"),
    ("ODISHA", "75", ["Khordha", "Cuttack", "Puri"], 20.30, 85.82, "east"),
    ("BIHAR", "80", ["Patna", "Nalanda", "Vaishali"], 25.59, 85.14, "east"),
]

STATUSES = ["PICKED_UP", "IN_TRANSIT", "ARRIVED_AT_HUB", "OUT_FOR_DELIVERY", "DELIVERED"]


def generate_pincodes(seed: int = 7, per_state: int = 120) -> list[dict]:
    rng = random.Random(seed)
    rows, seen = [], set()
    for state, prefix, districts, lat, lon, _ in STATES:
        n = 0
        while n < per_state:
            # third digit 0-8 so that x9xxxx stays free for "newly allotted" PINs
            pin = f"{prefix}{rng.randint(0, 8)}{rng.randint(0, 999):03d}"
            if pin in seen:
                continue
            seen.add(pin)
            district = rng.choice(districts)
            rows.append({
                "circlename": f"{state.title()} Circle", "regionname": f"{district} Region",
                "divisionname": f"{district} Division", "officename": f"{district} SO {n:03d}",
                "pincode": pin, "officetype": rng.choice(["SO", "BO", "HO"]),
                "delivery": rng.choice(["Delivery", "Delivery", "Non-Delivery"]),
                "district": district, "statename": state,
                "latitude": round(lat + rng.uniform(-0.4, 0.4), 4),
                "longitude": round(lon + rng.uniform(-0.4, 0.4), 4),
            })
            n += 1
    return rows


def write_pincodes_csv(rows: list[dict], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=PIN_COLUMNS)
        w.writeheader()
        w.writerows(rows)


def load_pincode_csv(path: Path) -> list[dict]:
    """Load the official All India Pincode Directory CSV (columns are lower-cased)."""
    with path.open(newline="", encoding="utf-8-sig") as f:
        out = []
        for r in csv.DictReader(f):
            r = {k.strip().lower(): (v or "").strip() for k, v in r.items()}
            if r.get("pincode"):
                out.append({c: r.get(c, "") for c in PIN_COLUMNS})
        return out


def region_of(pin: str) -> str:
    for _, prefix, _, _, _, region in STATES:
        if pin.startswith(prefix):
            return region
    return "south"


def _fake_gstin(rng: random.Random) -> str:
    letters = "ABCDEFGHJKLMNPQRSTUVWXYZ"
    pan = "".join(rng.choice(letters) for _ in range(5)) + f"{rng.randint(0, 9999):04d}" + rng.choice(letters)
    return f"{rng.randint(1, 37):02d}{pan}{rng.randint(1, 9)}Z{rng.choice('0123456789ABCDEF')}"


def _fake_mobile(rng: random.Random) -> str:
    return f"+91{rng.choice('6789')}{rng.randint(0, 999999999):09d}"


def _fake_aadhaar(rng: random.Random) -> str:
    d = f"{rng.randint(2, 9)}{rng.randint(0, 99999999999):011d}"
    return f"{d[:4]} {d[4:8]} {d[8:]}"


def generate_events(batch_date: dt.date, n: int, pins: list[str], seed: int, *,
                    n_test: int = 25, n_malformed: int = 15, new_pins: list[str] | None = None,
                    n_new_pin: int = 0) -> list[dict]:
    """One IST day of shipment status events, one event per shipment.

    Times follow a logistics day: busy 09:00-21:00 IST, quiet at night (~5% before 05:30).
    """
    if n == 0:
        return []
    rng = random.Random(seed)
    ist = dt.timezone(dt.timedelta(hours=5, minutes=30))
    hours = list(range(24))
    weights = [0.6, 0.5, 0.4, 0.4, 0.5, 0.8, 1.5, 2.5, 4, 6, 7, 7, 7, 7, 7, 7, 7, 7, 6, 6, 5, 4, 2, 1]
    events = []
    special = (["test"] * n_test + ["malformed"] * n_malformed + ["newpin"] * n_new_pin)
    kinds = ["normal"] * (n - len(special)) + special
    rng.shuffle(kinds)
    for i, kind in enumerate(kinds):
        h = rng.choices(hours, weights)[0]
        local = dt.datetime.combine(batch_date, dt.time(h, rng.randint(0, 59), rng.randint(0, 59)), ist)
        ts_utc = local.astimezone(dt.timezone.utc)
        origin, dest = rng.choice(pins), rng.choice(pins)
        status = rng.choice(STATUSES)
        if kind == "test":
            status = "TEST"
        elif kind == "malformed":
            dest = rng.choice(["000000", "60001", "ABC123", "1234567"])
        elif kind == "newpin":
            dest = rng.choice(new_pins or ["600999"])
        events.append({
            "event_id": f"EVT-{batch_date:%Y%m%d}-{i:06d}",
            "shipment_id": f"SHP{batch_date:%y%m%d}{i:06d}",
            "status": status,
            "event_ts": ts_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "origin_pin": origin, "dest_pin": dest,
            "region": region_of(origin),
            "weight_kg": round(rng.uniform(0.2, 30.0), 2),
            "payment_mode": rng.choice(["PREPAID", "COD"]),
            "shipper_gstin": _fake_gstin(rng),
            "consignee_mobile": _fake_mobile(rng),
            "consignee_kyc": _fake_aadhaar(rng) if rng.random() < 0.1 else None,
        })
    return events
