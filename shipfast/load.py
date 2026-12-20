"""T9: idempotent load into PostgreSQL."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pandas as pd
import psycopg  # noqa: F401

DDL = """
CREATE SCHEMA IF NOT EXISTS shipfast;
CREATE TABLE IF NOT EXISTS shipfast.shipments (
    shipment_id    text PRIMARY KEY,
    customer_phone text,
    carrier_code   text NOT NULL,
    origin_city    text NOT NULL,
    dest_city      text NOT NULL,
    created_at     timestamp NOT NULL,
    promised_date  date,
    weight_kg      numeric(10,3) NOT NULL,
    cost           numeric(14,2) NOT NULL,
    currency       char(3) NOT NULL,
    status         text NOT NULL,
    updated_at     timestamp NOT NULL
);
"""

COLUMNS = ["shipment_id", "customer_phone", "carrier_code", "origin_city", "dest_city", "created_at",
           "promised_date", "weight_kg", "cost", "currency", "status", "updated_at"]

# Insert new ids; update an existing id only when the incoming version is newer.
UPSERT = (
    f"INSERT INTO shipfast.shipments ({', '.join(COLUMNS)}) "
    f"VALUES ({', '.join(['%s'] * len(COLUMNS))}) "
    "ON CONFLICT (shipment_id) DO UPDATE SET "
    + ", ".join(f"{c} = EXCLUDED.{c}" for c in COLUMNS if c != "shipment_id")
    + " WHERE shipfast.shipments.updated_at < EXCLUDED.updated_at"
)


def _missing(value) -> bool:
    if value is None:
        return True
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def _db_value(col: str, value):
    """pandas/numpy values -> plain Python values psycopg can adapt (None for missing)."""
    if _missing(value):
        return None
    if col in ("created_at", "updated_at"):
        ts = pd.Timestamp(value)
        if ts.tzinfo is not None:
            ts = ts.tz_convert(dt.timezone(dt.timedelta(hours=5))).tz_localize(None)
        return ts.to_pydatetime()
    if col == "promised_date":
        if isinstance(value, dt.datetime):
            return value.date()
        if isinstance(value, dt.date):
            return value
        return pd.Timestamp(value).date()
    if col == "weight_kg":
        return Decimal(repr(float(value)))
    if col == "cost":
        if isinstance(value, Decimal):
            return value
        if isinstance(value, float):
            return Decimal(repr(value))
        return Decimal(str(value))
    if hasattr(value, "item"):  # numpy scalar
        value = value.item()
    return str(value)


def load_shipments(clean, dsn: str) -> None:
    """T9. Create the table if needed and upsert `clean` (re-running must not duplicate; older data never wins)."""
    rows = [tuple(_db_value(c, rec.get(c)) for c in COLUMNS) for rec in clean.to_dict("records")]
    with psycopg.connect(dsn) as conn:  # commits on success, rolls back on error
        with conn.cursor() as cur:
            cur.execute(DDL)
            if rows:
                cur.executemany(UPSERT, rows)
