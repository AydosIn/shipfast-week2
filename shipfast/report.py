"""T8: carrier report."""
from __future__ import annotations

import datetime as dt
from decimal import ROUND_HALF_UP, Decimal

import pandas as pd

from .parsing import parse_amount, parse_datetime

REPORT_COLUMNS = ["carrier_code", "carrier_name", "shipments", "delivered", "on_time_rate",
                  "avg_transit_hours", "revenue_usd"]


def _missing(value) -> bool:
    if value is None:
        return True
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def _day(value) -> dt.date:
    """created_at (datetime, Timestamp or string) -> its date."""
    if isinstance(value, str):
        value = parse_datetime(value)
    if isinstance(value, dt.datetime):  # pandas.Timestamp is a datetime too
        return value.date()
    if isinstance(value, dt.date):
        return value
    return pd.Timestamp(value).date()


def _decimal(value) -> Decimal:
    if isinstance(value, Decimal):
        return value
    if isinstance(value, float):
        return Decimal(repr(value))
    if isinstance(value, str):
        return parse_amount(value)
    if hasattr(value, "item"):  # numpy scalar
        return _decimal(value.item())
    return Decimal(value)


def _round(value: Decimal, places: int) -> float:
    return float(value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP))


def carrier_report(clean: pd.DataFrame, metrics: pd.DataFrame, carriers: list[dict], get_rate) -> pd.DataFrame:
    """T8. One row per carrier in carriers.json, sorted by carrier_code. get_rate(date, currency) -> float."""
    # Delivery metrics by shipment id (cancelled shipments are dropped below anyway).
    by_id: dict = {}
    if metrics is not None and len(metrics):
        for rec in metrics.to_dict("records"):
            by_id[str(rec["shipment_id"]).strip()] = rec

    stats: dict[str, dict] = {}
    rate_cache: dict = {}
    for rec in clean.to_dict("records"):
        status = str(rec.get("status") or "").strip().lower()
        if status in ("cancelled", "canceled"):
            continue  # excluded from every column
        code = str(rec.get("carrier_code") or "").strip().upper()
        s = stats.setdefault(code, {"shipments": 0, "delivered": 0, "on_time": 0, "on_time_known": 0,
                                    "transit": [], "revenue": Decimal(0)})
        s["shipments"] += 1

        m = by_id.get(str(rec["shipment_id"]).strip(), {})
        if not _missing(m.get("delivered_at")):
            s["delivered"] += 1
            if not _missing(m.get("transit_hours")):
                s["transit"].append(float(m["transit_hours"]))
        on_time = m.get("on_time")
        if not _missing(on_time):
            s["on_time_known"] += 1
            if bool(on_time):
                s["on_time"] += 1

        day = _day(rec["created_at"])
        currency = str(rec.get("currency") or "").strip().upper()
        key = (day, currency)
        if key not in rate_cache:
            # USD is the base currency: 1 USD = 1 USD, no lookup needed.
            rate_cache[key] = 1.0 if currency == "USD" else get_rate(day, currency)
        s["revenue"] += _decimal(rec["cost"]) / _decimal(float(rate_cache[key]))

    rows = []
    for carrier in carriers:
        code = str(carrier.get("code") or "").strip().upper()
        s = stats.get(code)
        if s is None:
            rows.append({"carrier_code": code, "carrier_name": carrier.get("name"), "shipments": 0,
                         "delivered": 0, "on_time_rate": None, "avg_transit_hours": None, "revenue_usd": 0.0})
            continue
        on_time_rate = None
        if s["on_time_known"]:
            on_time_rate = round(s["on_time"] / s["on_time_known"], 4)
        avg_transit = None
        if s["transit"]:
            avg_transit = round(sum(s["transit"]) / len(s["transit"]), 2)
        rows.append({"carrier_code": code, "carrier_name": carrier.get("name"), "shipments": s["shipments"],
                     "delivered": s["delivered"], "on_time_rate": on_time_rate,
                     "avg_transit_hours": avg_transit, "revenue_usd": _round(s["revenue"], 2)})

    rows.sort(key=lambda r: r["carrier_code"])
    return pd.DataFrame({
        "carrier_code": pd.Series([r["carrier_code"] for r in rows], dtype=object),
        "carrier_name": pd.Series([r["carrier_name"] for r in rows], dtype=object),
        "shipments": pd.Series([r["shipments"] for r in rows], dtype="int64"),
        "delivered": pd.Series([r["delivered"] for r in rows], dtype="int64"),
        "on_time_rate": pd.Series([r["on_time_rate"] for r in rows], dtype=object),
        "avg_transit_hours": pd.Series([r["avg_transit_hours"] for r in rows], dtype=object),
        "revenue_usd": pd.Series([r["revenue_usd"] for r in rows], dtype="float64"),
    }, columns=REPORT_COLUMNS)
