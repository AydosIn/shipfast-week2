"""T5–T6: tracking events and delivery metrics."""
from __future__ import annotations

import datetime as dt
import json
import pathlib

import pandas as pd

from .parsing import TASHKENT, parse_date, parse_datetime

EVENT_FIELDS = ["event_id", "shipment_id", "type", "ts"]
EVENT_COLUMNS = EVENT_FIELDS
METRIC_COLUMNS = ["shipment_id", "delivered_at", "transit_hours", "on_time"]


def _field(obj: dict, key: str):
    """The field as a trimmed string, or None if it is missing or empty."""
    if key not in obj:
        return None
    value = obj[key]
    if value is None or (isinstance(value, (dict, list)) and not value):
        return None
    text = value.strip() if isinstance(value, str) else str(value)
    return text or None


def _parse_line(line: str):
    """One non-blank line -> event dict, or None if it is a bad line (DATASET.md §3)."""
    try:
        obj = json.loads(line)
    except ValueError:  # includes json.JSONDecodeError
        return None
    if not isinstance(obj, dict):
        return None
    event = {}
    for key in EVENT_FIELDS:
        value = _field(obj, key)
        if value is None:
            return None
        event[key] = value
    try:
        ts = parse_datetime(event["ts"])
    except ValueError:
        return None
    if ts is None:
        return None
    event["ts"] = ts
    return event


def _events_frame(rows: list[dict]) -> pd.DataFrame:
    df = pd.DataFrame({
        "event_id": pd.Series([r["event_id"] for r in rows], dtype=object),
        "shipment_id": pd.Series([r["shipment_id"] for r in rows], dtype=object),
        "type": pd.Series([r["type"] for r in rows], dtype=object),
        "ts": pd.to_datetime(pd.Series([r["ts"] for r in rows], dtype=object)),
    }, columns=EVENT_COLUMNS)
    return df.sort_values(["ts", "event_id"], kind="mergesort").reset_index(drop=True)


def read_events(folder) -> tuple[pd.DataFrame, dict]:
    """T5. Read every *.jsonl file in folder -> (events DataFrame, stats dict)."""
    folder = pathlib.Path(folder)
    files = sorted((p for p in folder.iterdir() if p.is_file() and p.suffix == ".jsonl"), key=lambda p: p.name)

    stats = {"files": 0, "lines": 0, "bad_lines": 0, "duplicates": 0, "events": 0}
    seen: set[str] = set()
    rows: list[dict] = []

    for path in files:  # file-name order, lines top to bottom
        stats["files"] += 1
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if not line.strip():  # blank lines are skipped and not counted
                    continue
                stats["lines"] += 1
                event = _parse_line(line)
                if event is None:
                    stats["bad_lines"] += 1
                    continue
                if event["event_id"] in seen:  # keep the first occurrence only
                    stats["duplicates"] += 1
                    continue
                seen.add(event["event_id"])
                rows.append(event)

    events = _events_frame(rows)
    stats["events"] = len(events)
    return events, stats


# --------------------------------------------------------------------- T6

def _is_missing(value) -> bool:
    if value is None:
        return True
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def _as_datetime(value):
    """datetime/Timestamp/str -> naive pd.Timestamp, or None."""
    if _is_missing(value):
        return None
    if isinstance(value, str):
        value = parse_datetime(value)
        if value is None:
            return None
    ts = pd.Timestamp(value)
    if ts.tzinfo is not None:
        ts = ts.tz_convert(TASHKENT).tz_localize(None)
    return ts


def _as_date(value):
    """date/datetime/Timestamp/str -> datetime.date, or None."""
    if _is_missing(value):
        return None
    if isinstance(value, pd.Timestamp):
        return value.date()
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    if isinstance(value, str):
        return parse_date(value)
    return pd.Timestamp(value).date()


def delivery_metrics(clean: pd.DataFrame, events: pd.DataFrame) -> pd.DataFrame:
    """T6. One row per clean shipment: shipment_id, delivered_at, transit_hours, on_time."""
    # Every delivered event per shipment, as naive Tashkent timestamps.
    delivered: dict[str, list] = {}
    if events is not None and len(events):
        ev = events[["shipment_id", "type", "ts"]]
        for sid, typ, ts in zip(ev["shipment_id"], ev["type"], ev["ts"]):
            if _is_missing(sid) or _is_missing(typ) or str(typ).strip().lower() != "delivered":
                continue
            ts = _as_datetime(ts)
            if ts is not None:
                delivered.setdefault(str(sid).strip(), []).append(ts)

    rows = []
    for rec in clean.to_dict("records"):
        sid = str(rec["shipment_id"]).strip()
        created = _as_datetime(rec.get("created_at"))
        promised = _as_date(rec.get("promised_date"))
        status = str(rec.get("status") or "").strip().lower()

        delivered_at = None
        if status not in ("cancelled", "canceled") and created is not None:
            # The earliest delivered event that is not before created_at.
            candidates = [ts for ts in delivered.get(sid, ()) if ts >= created]
            if candidates:
                delivered_at = min(candidates)

        transit_hours = None
        on_time = None
        if delivered_at is not None:
            transit_hours = round((delivered_at - created).total_seconds() / 3600, 2)
            if promised is not None:
                on_time = bool(delivered_at.date() <= promised)
        rows.append({"shipment_id": rec["shipment_id"], "delivered_at": delivered_at,
                     "transit_hours": transit_hours, "on_time": on_time})

    rows.sort(key=lambda r: r["shipment_id"])
    return pd.DataFrame({
        "shipment_id": pd.Series([r["shipment_id"] for r in rows], dtype=object),
        "delivered_at": pd.Series([r["delivered_at"] for r in rows], dtype=object),
        "transit_hours": pd.Series([r["transit_hours"] for r in rows], dtype=object),
        "on_time": pd.Series([r["on_time"] for r in rows], dtype=object),
    }, columns=METRIC_COLUMNS)
