"""T10: the pipeline.

    python -m shipfast.main --data data --out out --api-url http://localhost:8000 --api-key dev-key [--dsn ...]
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import pathlib
import sys
from decimal import ROUND_HALF_UP, Decimal

import pandas as pd

from .api import ApiClient
from .cleaning import CLEAN_COLUMNS, REJECT_COLUMNS, clean_shipments, load_reference, read_shipments
from .events import METRIC_COLUMNS, delivery_metrics, read_events
from .report import REPORT_COLUMNS, carrier_report



# ------------------------------------------------------------- formatting

def _missing(value) -> bool:
    if value is None:
        return True
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def fmt_datetime(value) -> str:
    return "" if _missing(value) else pd.Timestamp(value).strftime("%Y-%m-%d %H:%M:%S")


def fmt_date(value) -> str:
    if _missing(value):
        return ""
    if isinstance(value, dt.datetime):
        value = value.date()
    return value.strftime("%Y-%m-%d")


def fmt_number(value, places: int) -> str:
    """Fixed number of decimals, half-up; empty for None/NaN."""
    if _missing(value):
        return ""
    d = value if isinstance(value, Decimal) else Decimal(repr(float(value)))
    return str(d.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP))


def fmt_bool(value) -> str:
    return "" if _missing(value) else ("true" if bool(value) else "false")


def fmt_text(value) -> str:
    return "" if _missing(value) else str(value)


def write_csv(path: pathlib.Path, df: pd.DataFrame, columns: list[str], formatters: dict) -> None:
    with open(path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(columns)
        for rec in df.to_dict("records"):
            writer.writerow([formatters.get(c, fmt_text)(rec.get(c)) for c in columns])


# --------------------------------------------------------------- pipeline

def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--api-url", required=True)
    ap.add_argument("--api-key", required=True)
    ap.add_argument("--dsn", help="optional: also load the clean shipments into PostgreSQL")
    a = ap.parse_args(argv)

    data = pathlib.Path(a.data)
    out = pathlib.Path(a.out)
    out.mkdir(parents=True, exist_ok=True)

    # 1. reference data + shipments -> clean / rejects (T4)
    carriers, cities = load_reference(data)
    raw = read_shipments(data / "shipments.csv")
    clean, rejects = clean_shipments(raw, carriers, cities)

    # 2. events (T5) -> delivery metrics (T6)
    events, event_stats = read_events(data / "events")
    metrics = delivery_metrics(clean, events)

    # 3. carrier report with exchange rates from the API (T7, T8)
    api = ApiClient(a.api_url, a.api_key)
    report = carrier_report(clean, metrics, carriers, api.get_rate)

    # 4. all customers (T7)
    customers = api.get_all_customers()

    # 5. optional load into PostgreSQL (T9)
    if a.dsn:
        from .load import load_shipments
        load_shipments(clean, a.dsn)

    # outputs
    write_csv(out / "clean_shipments.csv", clean, CLEAN_COLUMNS, {
        "created_at": fmt_datetime,
        "updated_at": fmt_datetime,
        "promised_date": fmt_date,
        "weight_kg": lambda v: fmt_number(v, 3),
        "cost": lambda v: fmt_number(v, 2),
    })
    write_csv(out / "rejects.csv", rejects, REJECT_COLUMNS, {})
    write_csv(out / "delivery_metrics.csv", metrics, METRIC_COLUMNS, {
        "delivered_at": fmt_datetime,
        "transit_hours": lambda v: fmt_number(v, 2),
        "on_time": fmt_bool,
    })
    write_csv(out / "carrier_report.csv", report, REPORT_COLUMNS, {
        "on_time_rate": lambda v: fmt_number(v, 4),
        "avg_transit_hours": lambda v: fmt_number(v, 2),
        "revenue_usd": lambda v: fmt_number(v, 2),
    })

    by_reason = rejects["reason"].value_counts()
    summary = {
        "rows_read": int(len(raw)),
        "clean": int(len(clean)),
        "rejected": int(len(rejects)),
        "rejects_by_reason": {reason: int(by_reason[reason]) for reason in sorted(by_reason.index)},
        "events": {k: int(v) for k, v in event_stats.items()},
        "customers": int(len(customers)),
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    print(f"clean={summary['clean']} rejected={summary['rejected']} events={event_stats['events']} "
          f"customers={summary['customers']} -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
