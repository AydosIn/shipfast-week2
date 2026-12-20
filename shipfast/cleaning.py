"""T4: shipment cleaning."""
from __future__ import annotations

import datetime as dt
import json
import pathlib

import pandas as pd

from .parsing import normalize_phone, parse_amount, parse_date, parse_datetime, parse_weight  # noqa: F401

CLEAN_COLUMNS = ["shipment_id", "customer_phone", "carrier_code", "origin_city", "dest_city", "created_at",
                 "promised_date", "weight_kg", "cost", "currency", "status", "updated_at"]
REJECT_COLUMNS = ["row", "shipment_id", "reason"]

VALID_STATUSES = {"created", "in_transit", "delivered", "cancelled", "lost"}


def load_reference(data_dir) -> tuple[list[dict], dict]:
    """Given: returns (carriers, cities) from carriers.json and cities.json."""
    d = pathlib.Path(data_dir)
    carriers = json.loads((d / "carriers.json").read_text(encoding="utf-8"))["carriers"]
    cities = json.loads((d / "cities.json").read_text(encoding="utf-8"))
    return carriers, cities


def read_shipments(path) -> pd.DataFrame:
    """Given: every column as a string, empty cells as "" (not NaN)."""
    return pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8")


# ------------------------------------------------------------------ helpers

def _text(value) -> str:
    """A raw cell as a trimmed string ('' for None/NaN)."""
    if value is None:
        return ""
    if not isinstance(value, str):
        try:
            if pd.isna(value):
                return ""
        except (TypeError, ValueError):
            pass
        value = str(value)
    return value.strip()


def normalize_status(value) -> str:
    """Trim, lower-case, '-' and spaces -> '_', 'canceled' -> 'cancelled'."""
    s = _text(value).lower().replace("-", "_").replace(" ", "_")
    return "cancelled" if s == "canceled" else s


def carrier_codes(carriers: list[dict]) -> set[str]:
    return {_text(c.get("code")).upper() for c in carriers if _text(c.get("code"))}


def city_lookup(cities: dict) -> dict[str, str]:
    """casefolded canonical name or alias -> canonical name."""
    lookup: dict[str, str] = {}
    for canonical, aliases in cities.items():
        if isinstance(aliases, str):
            aliases = [aliases]
        for name in [canonical, *(aliases or [])]:
            lookup.setdefault(_text(name).casefold(), canonical)
    return lookup


def _safe_datetime(value):
    try:
        return parse_datetime(_text(value))
    except ValueError:
        return None


def _validate(rec: dict, codes: set[str], lookup: dict[str, str]):
    """Returns (clean_row, None) or (None, reason). Checks run in the order of TASKS.md."""
    # 1. BAD_DATE
    try:
        created_at = parse_datetime(_text(rec.get("created_at")))
        promised_date = parse_date(_text(rec.get("promised_date")))
    except ValueError:
        return None, "BAD_DATE"
    if created_at is None:
        return None, "BAD_DATE"

    # 2. BAD_WEIGHT
    try:
        weight = parse_weight(_text(rec.get("weight_kg")))
    except ValueError:
        return None, "BAD_WEIGHT"
    if weight is None or weight <= 0:
        return None, "BAD_WEIGHT"

    # 3. BAD_COST
    try:
        cost = parse_amount(_text(rec.get("cost")))
    except ValueError:
        return None, "BAD_COST"
    if cost is None or cost <= 0:
        return None, "BAD_COST"

    # 4. UNKNOWN_CARRIER
    carrier = _text(rec.get("carrier_code")).upper()
    if carrier not in codes:
        return None, "UNKNOWN_CARRIER"

    # 5. UNKNOWN_CITY
    origin = lookup.get(_text(rec.get("origin_city")).casefold())
    dest = lookup.get(_text(rec.get("dest_city")).casefold())
    if origin is None or dest is None:
        return None, "UNKNOWN_CITY"

    # 6. BAD_STATUS
    status = normalize_status(rec.get("status"))
    if status not in VALID_STATUSES:
        return None, "BAD_STATUS"

    return {
        "shipment_id": _text(rec.get("shipment_id")),
        "customer_phone": normalize_phone(_text(rec.get("customer_phone"))),
        "carrier_code": carrier,
        "origin_city": origin,
        "dest_city": dest,
        "created_at": created_at,
        "promised_date": promised_date,
        "weight_kg": weight,
        "cost": cost,
        "currency": _text(rec.get("currency")).upper(),
        "status": status,
        "updated_at": rec["_updated_at"],
    }, None


def _clean_frame(rows: list[dict]) -> pd.DataFrame:
    """Builds the clean DataFrame with stable dtypes (None stays None, datetimes are datetime64)."""
    data = {}
    for col in CLEAN_COLUMNS:
        values = [r[col] for r in rows]
        if col in ("created_at", "updated_at"):
            data[col] = pd.to_datetime(pd.Series(values, dtype=object))
        elif col == "weight_kg":
            data[col] = pd.Series(values, dtype="float64")
        else:
            data[col] = pd.Series(values, dtype=object)
    return pd.DataFrame(data, columns=CLEAN_COLUMNS)


# --------------------------------------------------------------------- T4

def clean_shipments(raw: pd.DataFrame, carriers: list[dict], cities: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    """T4. Returns (clean, rejects). See TASKS.md for the exact rules, columns and order."""
    codes = carrier_codes(carriers)
    lookup = city_lookup(cities)

    rejects: list[dict] = []
    # shipment_id -> (updated_at, row number, record) of the latest version seen so far
    latest: dict[str, tuple] = {}

    for n, rec in enumerate(raw.to_dict("records"), start=1):  # n = n-th data row, from 1
        sid = _text(rec.get("shipment_id"))
        # Step 1: missing id
        if not sid:
            rejects.append({"row": n, "shipment_id": "", "reason": "MISSING_ID"})
            continue
        # Step 2: keep the greatest updated_at; on a tie the later row wins (>=).
        updated = _safe_datetime(rec.get("updated_at"))
        key = (updated is not None, updated or dt.datetime.min)
        prev = latest.get(sid)
        if prev is None or key >= prev[0]:
            rec["_updated_at"] = updated
            latest[sid] = (key, n, rec)

    # Step 3: validate the kept version of every shipment
    clean_rows: list[dict] = []
    for sid, (_, n, rec) in latest.items():
        row, reason = _validate(rec, codes, lookup)
        if reason:
            rejects.append({"row": n, "shipment_id": sid, "reason": reason})
        else:
            clean_rows.append(row)

    clean_rows.sort(key=lambda r: r["shipment_id"])
    clean = _clean_frame(clean_rows)

    rejects.sort(key=lambda r: r["row"])
    rejects_df = pd.DataFrame({
        "row": pd.Series([r["row"] for r in rejects], dtype="int64"),
        "shipment_id": pd.Series([r["shipment_id"] for r in rejects], dtype=object),
        "reason": pd.Series([r["reason"] for r in rejects], dtype=object),
    }, columns=REJECT_COLUMNS)
    return clean, rejects_df
