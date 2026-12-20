"""Tests for every task, written from the rules in DATASET.md and TASKS.md.  Run:  pytest -q

T9 needs PostgreSQL: set SHIPFAST_TEST_DSN (e.g. postgresql://shipfast:shipfast@localhost:5433/shipfast)
to run it; otherwise it is skipped.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import pathlib
import sys
import threading
from decimal import Decimal

import pandas as pd
import pytest
import requests

from shipfast.api import ApiClient, ApiError
from shipfast.cleaning import CLEAN_COLUMNS, clean_shipments
from shipfast.events import delivery_metrics, read_events
from shipfast.parsing import normalize_phone, parse_amount, parse_date, parse_datetime, parse_weight
from shipfast.report import REPORT_COLUMNS, carrier_report

ROOT = pathlib.Path(__file__).resolve().parents[1]
D = dt.datetime


# ------------------------------------------------------------------ T1

@pytest.mark.parametrize("text, expected", [
    ("125 000", "125000.00"),
    ("1,250.50", "1250.50"),
    ("1.250,50", "1250.50"),
    ("1 250,50", "1250.50"),
    ("$12.50", "12.50"),
    ("98 000 so'm", "98000.00"),
    ("98000 SOM", "98000.00"),
    ("100 UZS", "100.00"),
    ("3.10 USD", "3.10"),
    ("2952.51 KZT", "2952.51"),
    ("12,50", "12.50"),
    ("12,5", "12.50"),
    ("125,000", "125000.00"),
    ("1.250.000", "1250000.00"),
    ("1,874,500", "1874500.00"),
    ("12.345", "12345.00"),
    ("12.505", "12505.00"),
    ("-12.50", "-12.50"),
    ("-$12.50", "-12.50"),
    ("41\u00a0300", "41300.00"),
    ("1\u202f250\u2009000", "1250000.00"),
    ("62.163,19", "62163.19"),
    ("17,935.72", "17935.72"),
    ("140899,49", "140899.49"),
    ("7", "7.00"),
])
def test_amount_valid(text, expected):
    result = parse_amount(text)
    assert result == Decimal(expected)
    assert result.as_tuple().exponent == -2  # exactly 2 decimal places


@pytest.mark.parametrize("text", [None, "", "   ", "-", "n/a", "N/A", "na", "NA", "null", "NULL", "none", "None",
                                  " \u00a0 "])
def test_amount_empty(text):
    assert parse_amount(text) is None


@pytest.mark.parametrize("text", ["free", "12.345.67", "1,2345", "1,25,000", "12.5050", "1.234,567", "1,250.505",
                                  "12.", ".50", "1..5", "$", "UZS", "abc", "1,2,3", "12a", "--5", "1.5,0"])
def test_amount_invalid(text):
    with pytest.raises(ValueError):
        parse_amount(text)


def test_amount_non_string():
    assert parse_amount(1250) == Decimal("1250.00")
    assert parse_amount(Decimal("12.5")) == Decimal("12.50")
    with pytest.raises(ValueError):
        parse_amount(Decimal("12.345"))


# ------------------------------------------------------------------ T2

@pytest.mark.parametrize("text, expected", [
    ("2026-11-03 14:22:05", D(2026, 11, 3, 14, 22, 5)),
    ("2026-11-03 14:22", D(2026, 11, 3, 14, 22)),
    ("2026-11-03T14:22:05", D(2026, 11, 3, 14, 22, 5)),
    ("2026-11-03T14:22", D(2026, 11, 3, 14, 22)),
    ("03.11.2026 14:22", D(2026, 11, 3, 14, 22)),
    ("03.11.2026 14:22:09", D(2026, 11, 3, 14, 22, 9)),
    ("11/03/2026 14:22", D(2026, 11, 3, 14, 22)),
    ("11/03/2026 14:22:09", D(2026, 11, 3, 14, 22, 9)),
    ("2026-11-03T09:22:05Z", D(2026, 11, 3, 14, 22, 5)),
    ("2026-11-03T12:22:05+03:00", D(2026, 11, 3, 14, 22, 5)),
    ("2026-11-03T14:22:05+05:00", D(2026, 11, 3, 14, 22, 5)),
    ("2026-11-03T22:22:05+03:00", D(2026, 11, 4, 0, 22, 5)),  # crosses midnight
    ("1795879181", D(2026, 11, 28, 20, 19, 41)),               # epoch seconds, UTC
    ("  2026-11-03 14:22  ", D(2026, 11, 3, 14, 22)),
])
def test_datetime_valid(text, expected):
    result = parse_datetime(text)
    assert result == expected
    assert result.tzinfo is None


@pytest.mark.parametrize("text", [None, "", "   "])
def test_datetime_empty(text):
    assert parse_datetime(text) is None


@pytest.mark.parametrize("text", ["31.11.2026 10:00", "2026-13-01 08:00", "2026-11-03", "03.11.2026", "yesterday",
                                  "2026-11-03 25:00", "12345678", "123456789012", "02/30/2026 10:00", "n/a",
                                  "2026/11/03 10:00"])
def test_datetime_invalid(text):
    with pytest.raises(ValueError):
        parse_datetime(text)


def test_date():
    assert parse_date("2026-11-05") == dt.date(2026, 11, 5)
    assert parse_date("05.11.2026") == dt.date(2026, 11, 5)
    assert parse_date("11/05/2026") == dt.date(2026, 11, 5)
    assert parse_date(" 2026-11-05 ") == dt.date(2026, 11, 5)
    assert parse_date("") is None and parse_date(None) is None
    for bad in ["soon", "32.11.2026", "2026-11-31", "2026-11-05 10:00", "5.11.2026"]:
        with pytest.raises(ValueError):
            parse_date(bad)


# ------------------------------------------------------------------ T3

@pytest.mark.parametrize("text, expected", [
    ("1.5", 1.5), ("1,5", 1.5), ("2.25 kg", 2.25), ("1500g", 1.5), ("0.7KG", 0.7), ("1 kg", 1.0),
    ("12894g", 12.894), ("1.2345", 1.235), ("1234 G", 1.234), ("3", 3.0), ("0", 0.0),
])
def test_weight(text, expected):
    assert parse_weight(text) == expected


def test_weight_empty_and_invalid():
    assert parse_weight("") is None and parse_weight(None) is None
    for bad in ["heavy", "1.5 lbs", "kg", "1.5.0", "1,5,0"]:
        with pytest.raises(ValueError):
            parse_weight(bad)


@pytest.mark.parametrize("text, expected", [
    ("+998 90 123 45 67", "+998901234567"),
    ("+998901234567", "+998901234567"),
    ("998901234567", "+998901234567"),
    ("90-123-45-67", "+998901234567"),
    ("8 90 123-45-67", "+998901234567"),
    ("(90) 123 4567", "+998901234567"),
    ("n/a", None), ("", None), (None, None), ("12345", None), ("+7 701 123 4567", None),
])
def test_phone(text, expected):
    assert normalize_phone(text) == expected


# ------------------------------------------------------------------ T4

CARRIERS = [{"code": "SWF", "name": "Swift Cargo", "active": True},
            {"code": "ORZ", "name": "Orzu Express", "active": False},
            {"code": "YLD", "name": "Yo'ldosh Freight", "active": True}]
CITIES = {"Tashkent": ["toshkent", "ташкент"], "Bukhara": ["buxoro", "бухара"], "Almaty": ["alma-ata"]}


def raw_row(**kw):
    row = {"shipment_id": "SF-1", "customer_phone": "90-123-45-67", "carrier_code": "SWF",
           "origin_city": "Tashkent", "dest_city": "Bukhara", "created_at": "2026-11-03 10:00:00",
           "promised_date": "2026-11-05", "weight_kg": "1.5", "cost": "125 000", "currency": "UZS",
           "status": "In Transit", "updated_at": "2026-11-03 10:00:00"}
    row.update(kw)
    return row


def test_clean_shipments_rules():
    raw = pd.DataFrame([
        raw_row(shipment_id="  "),                                                      # 1 MISSING_ID
        raw_row(shipment_id="SF-2", updated_at="2026-11-03 10:00:00"),                  # 2 older version
        raw_row(shipment_id=" SF-2 ", status="Delivered", updated_at="2026-11-04 10:00:00"),  # 3 latest
        raw_row(shipment_id="SF-3", status="created"),                                  # 4 tie, earlier
        raw_row(shipment_id="SF-3", status="lost"),                                     # 5 tie, later wins
        raw_row(shipment_id="SF-4", updated_at="2026-11-03 10:00:00"),                  # 6 valid but older
        raw_row(shipment_id="SF-4", carrier_code="DHL", updated_at="2026-11-05 10:00:00"),  # 7 latest invalid
        raw_row(shipment_id="SF-5", created_at="yesterday", weight_kg="heavy"),         # 8 BAD_DATE first
        raw_row(shipment_id="SF-6", promised_date="soon"),                              # 9 BAD_DATE
        raw_row(shipment_id="SF-7", promised_date=""),                                  # 10 ok, no promise
        raw_row(shipment_id="SF-8", weight_kg="-2", cost="free"),                       # 11 BAD_WEIGHT first
        raw_row(shipment_id="SF-9", cost="0"),                                          # 12 BAD_COST
        raw_row(shipment_id="SF-10", dest_city="Moscow", status="??"),                  # 13 UNKNOWN_CITY
        raw_row(shipment_id="SF-11", status="returned??"),                              # 14 BAD_STATUS
        raw_row(shipment_id="SF-12", carrier_code=" orz ", origin_city="  ТАШКЕНТ ", dest_city="Alma-Ata",
                status=" Canceled ", currency=" usd ", cost="$12.50", customer_phone="n/a",
                created_at="2026-11-03T05:00:00Z"),                                     # 15 normalisation
        raw_row(shipment_id="SF-13", created_at=""),                                    # 16 BAD_DATE
        raw_row(shipment_id="SF-14", weight_kg="0"),                                    # 17 BAD_WEIGHT
    ])
    clean, rejects = clean_shipments(raw, CARRIERS, CITIES)

    assert list(clean.columns) == CLEAN_COLUMNS
    assert list(rejects.columns) == ["row", "shipment_id", "reason"]
    assert rejects.to_dict("records") == [
        {"row": 1, "shipment_id": "", "reason": "MISSING_ID"},
        {"row": 7, "shipment_id": "SF-4", "reason": "UNKNOWN_CARRIER"},
        {"row": 8, "shipment_id": "SF-5", "reason": "BAD_DATE"},
        {"row": 9, "shipment_id": "SF-6", "reason": "BAD_DATE"},
        {"row": 11, "shipment_id": "SF-8", "reason": "BAD_WEIGHT"},
        {"row": 12, "shipment_id": "SF-9", "reason": "BAD_COST"},
        {"row": 13, "shipment_id": "SF-10", "reason": "UNKNOWN_CITY"},
        {"row": 14, "shipment_id": "SF-11", "reason": "BAD_STATUS"},
        {"row": 16, "shipment_id": "SF-13", "reason": "BAD_DATE"},
        {"row": 17, "shipment_id": "SF-14", "reason": "BAD_WEIGHT"},
    ]
    assert list(clean["shipment_id"]) == ["SF-12", "SF-2", "SF-3", "SF-7"]  # sorted by id
    c = clean.set_index("shipment_id")
    assert c.loc["SF-2", "status"] == "delivered"
    assert c.loc["SF-3", "status"] == "lost"
    assert c.loc["SF-7", "promised_date"] is None
    r = c.loc["SF-12"]
    assert r["carrier_code"] == "ORZ" and r["origin_city"] == "Tashkent" and r["dest_city"] == "Almaty"
    assert r["status"] == "cancelled" and r["currency"] == "USD" and r["cost"] == Decimal("12.50")
    assert r["customer_phone"] is None
    assert r["created_at"] == D(2026, 11, 3, 10, 0)
    s2 = c.loc["SF-2"]
    assert s2["customer_phone"] == "+998901234567"
    assert s2["promised_date"] == dt.date(2026, 11, 5)
    assert s2["weight_kg"] == 1.5 and isinstance(s2["cost"], Decimal)
    assert s2["updated_at"] == D(2026, 11, 4, 10, 0)


def test_clean_shipments_empty():
    raw = pd.DataFrame(columns=list(raw_row().keys()))
    clean, rejects = clean_shipments(raw, CARRIERS, CITIES)
    assert list(clean.columns) == CLEAN_COLUMNS and len(clean) == 0
    assert list(rejects.columns) == ["row", "shipment_id", "reason"] and len(rejects) == 0


# ------------------------------------------------------------------ T5

def test_read_events(tmp_path):
    def ev(eid, sid, typ, ts):
        return json.dumps({"event_id": eid, "shipment_id": sid, "type": typ, "ts": ts})

    (tmp_path / "2026-11-02.jsonl").write_text("\n".join([
        ev("E1", "SF-1", "delivered", "2026-11-02T10:00:00+05:00"),   # duplicate of the file read first
        ev("E3", "SF-1", "picked_up", "2026-11-02T05:00:00Z"),
    ]) + "\n", encoding="utf-8")
    (tmp_path / "2026-11-01.jsonl").write_text("\n".join([
        ev("E1", "SF-1", "in_transit", "2026-11-01T08:00:00+03:00"),  # first occurrence wins
        "",
        "   ",
        '{"event_id": "E9", "shipment_id": "SF-9", "ty',              # truncated
        '["not", "an", "object"]',
        "null",
        json.dumps({"event_id": "E4", "shipment_id": "SF-1", "type": "delivered"}),      # missing ts
        json.dumps({"event_id": "", "shipment_id": "SF-1", "type": "x", "ts": "2026-11-01T00:00:00Z"}),
        ev("E5", "SF-1", "delivered", "not a time"),                   # unparseable ts
        ev("E2", "SF-2", "delivered", "2026-11-01T06:00:00Z"),
    ]), encoding="utf-8")
    (tmp_path / "notes.txt").write_text("ignored", encoding="utf-8")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "x.jsonl").write_text(ev("E7", "SF-7", "delivered", "2026-11-01T06:00:00Z"))

    events, stats = read_events(tmp_path)
    assert stats == {"files": 2, "lines": 10, "bad_lines": 6, "duplicates": 1, "events": 3}
    assert list(events.columns) == ["event_id", "shipment_id", "type", "ts"]
    # sorted by ts (naive Tashkent time): +03:00 -> +2h, Z -> +5h
    assert events.to_dict("records") == [
        {"event_id": "E1", "shipment_id": "SF-1", "type": "in_transit", "ts": D(2026, 11, 1, 10, 0)},
        {"event_id": "E2", "shipment_id": "SF-2", "type": "delivered", "ts": D(2026, 11, 1, 11, 0)},
        {"event_id": "E3", "shipment_id": "SF-1", "type": "picked_up", "ts": D(2026, 11, 2, 10, 0)},
    ]


def test_read_events_sort_tie_breaks_on_event_id(tmp_path):
    lines = [json.dumps({"event_id": e, "shipment_id": "SF-1", "type": "in_transit", "ts": "2026-11-01T00:00:00Z"})
             for e in ["E2", "E1"]]
    (tmp_path / "a.jsonl").write_text("\n".join(lines), encoding="utf-8")
    events, stats = read_events(tmp_path)
    assert list(events["event_id"]) == ["E1", "E2"]
    assert events["ts"].iloc[0] == D(2026, 11, 1, 5, 0)


# ------------------------------------------------------------------ T6

def test_delivery_metrics():
    clean = pd.DataFrame({
        "shipment_id": ["SF-3", "SF-1", "SF-2", "SF-4", "SF-5", "SF-6"],
        "created_at": [D(2026, 11, 3, 10), D(2026, 11, 1, 10), D(2026, 11, 2, 10), D(2026, 11, 4, 10),
                       D(2026, 11, 5, 10), D(2026, 11, 6, 10)],
        "promised_date": [dt.date(2026, 11, 3), dt.date(2026, 11, 2), dt.date(2026, 11, 3), None,
                          dt.date(2026, 11, 6), dt.date(2026, 11, 7)],
        "status": ["delivered", "in_transit", "cancelled", "delivered", "delivered", "lost"],
    })
    events = pd.DataFrame({
        "event_id": ["a", "b", "c", "d", "e", "f", "g"],
        "shipment_id": ["SF-1", "SF-1", "SF-1", "SF-2", "SF-3", "SF-4", "SF-6"],
        "type": ["delivered", "delivered", "in_transit", "delivered", "delivered", "delivered", "picked_up"],
        "ts": [D(2026, 11, 1, 9), D(2026, 11, 3, 1, 30), D(2026, 11, 2, 1), D(2026, 11, 2, 12),
               D(2026, 11, 4, 0, 0, 1), D(2026, 11, 4, 22, 15), D(2026, 11, 6, 11)],
    })
    m = delivery_metrics(clean, events)
    assert list(m.columns) == ["shipment_id", "delivered_at", "transit_hours", "on_time"]
    assert list(m["shipment_id"]) == ["SF-1", "SF-2", "SF-3", "SF-4", "SF-5", "SF-6"]
    r = m.set_index("shipment_id")
    # SF-1: event before created_at ignored; in_transit status but delivered by events; late
    assert r.loc["SF-1", "delivered_at"] == D(2026, 11, 3, 1, 30)
    assert r.loc["SF-1", "transit_hours"] == 39.5
    assert r.loc["SF-1", "on_time"] is False
    # SF-2: cancelled -> never delivered
    assert r.loc["SF-2", "delivered_at"] is None and r.loc["SF-2", "on_time"] is None
    assert r.loc["SF-2", "transit_hours"] is None
    # SF-3: delivered the day after the promise
    assert r.loc["SF-3", "on_time"] is False
    assert r.loc["SF-3", "transit_hours"] == round((14 * 3600 + 1) / 3600, 2)
    # SF-4: no promised date -> on_time None
    assert r.loc["SF-4", "transit_hours"] == 12.25 and r.loc["SF-4", "on_time"] is None
    # SF-5 / SF-6: no delivered event
    assert r.loc["SF-5", "delivered_at"] is None and r.loc["SF-6", "delivered_at"] is None


# ------------------------------------------------------------------ T7

class FakeResponse:
    def __init__(self, status, body=None, headers=None):
        self.status_code, self._body, self.headers = status, body, headers or {}

    def json(self):
        return self._body


@pytest.fixture
def fake_api(monkeypatch):
    """Replaces requests.get with a scripted sequence of answers; records every call."""
    state = {"script": [], "calls": []}

    def fake_get(url, params=None, headers=None, timeout=None, **kw):
        state["calls"].append({"url": url, "params": params, "headers": headers, "timeout": timeout})
        item = state["script"].pop(0)
        if callable(item):
            item = item(url, params)
        if isinstance(item, Exception):
            raise item
        return item

    monkeypatch.setattr(requests, "get", fake_get)
    return state


def make_client(**kw):
    sleeps = []
    return ApiClient("http://api.test", "secret", sleep=sleeps.append, **kw), sleeps


def test_get_json_success_and_headers(fake_api):
    fake_api["script"] = [FakeResponse(200, {"ok": True})]
    client, sleeps = make_client(timeout=3.5)
    assert client.get_json("/rates", {"date": "2026-11-03"}) == {"ok": True}
    call = fake_api["calls"][0]
    assert call["url"] == "http://api.test/rates" and call["params"] == {"date": "2026-11-03"}
    assert call["headers"]["X-API-Key"] == "secret" and call["timeout"] == 3.5
    assert sleeps == []


def test_get_json_backoff_then_give_up(fake_api):
    fake_api["script"] = [FakeResponse(503)] * 5
    client, sleeps = make_client()
    with pytest.raises(ApiError) as err:
        client.get_json("/x")
    assert err.value.status == 503
    assert len(fake_api["calls"]) == 5
    assert sleeps == [0.5, 1.0, 2.0, 4.0]


def test_get_json_retry_after_and_recovery(fake_api):
    fake_api["script"] = [FakeResponse(429, headers={"Retry-After": "3"}), FakeResponse(500), FakeResponse(502),
                          FakeResponse(504), FakeResponse(200, [1, 2])]
    client, sleeps = make_client()
    assert client.get_json("/x") == [1, 2]
    assert sleeps == [3.0, 1.0, 2.0, 4.0]


def test_get_json_timeouts_and_connection_errors(fake_api):
    fake_api["script"] = [requests.exceptions.ReadTimeout(), requests.exceptions.ConnectionError(),
                          requests.exceptions.ConnectTimeout()]
    client, sleeps = make_client(max_retries=2, backoff=1)
    with pytest.raises(ApiError) as err:
        client.get_json("/x")
    assert err.value.status is None
    assert sleeps == [1, 2]


def test_get_json_last_status_after_mixed_failures(fake_api):
    fake_api["script"] = [requests.exceptions.ReadTimeout(), FakeResponse(503)]
    client, _ = make_client(max_retries=1)
    with pytest.raises(ApiError) as err:
        client.get_json("/x")
    assert err.value.status == 503


@pytest.mark.parametrize("status", [400, 401, 403, 404])
def test_get_json_no_retry_on_other_status(fake_api, status):
    fake_api["script"] = [FakeResponse(status)]
    client, sleeps = make_client()
    with pytest.raises(ApiError) as err:
        client.get_json("/x")
    assert err.value.status == status and len(fake_api["calls"]) == 1 and sleeps == []


def test_get_rates_fallback_and_cache(fake_api):
    answers = {"2026-11-08": FakeResponse(404), "2026-11-07": FakeResponse(200, {"rates": {"UZS": 12800.0}})}
    fake_api["script"] = [lambda url, params: answers[params["date"]]] * 2
    client, _ = make_client()
    assert client.get_rates(dt.date(2026, 11, 8)) == {"UZS": 12800.0}
    assert [c["params"]["date"] for c in fake_api["calls"]] == ["2026-11-08", "2026-11-07"]
    assert client.get_rates(dt.date(2026, 11, 8)) == {"UZS": 12800.0}   # cached
    assert client.get_rates(dt.date(2026, 11, 7)) == {"UZS": 12800.0}   # cached too
    assert client.get_rate(dt.date(2026, 11, 8), "UZS") == 12800.0
    assert len(fake_api["calls"]) == 2


def test_get_rates_gives_up_after_7_days(fake_api):
    fake_api["script"] = [FakeResponse(404)] * 8
    client, _ = make_client()
    with pytest.raises(ApiError):
        client.get_rates(dt.date(2026, 11, 10))
    assert [c["params"]["date"] for c in fake_api["calls"]] == [
        (dt.date(2026, 11, 10) - dt.timedelta(days=k)).isoformat() for k in range(8)]


def test_get_rate_usd_needs_no_request(fake_api):
    client, _ = make_client()
    assert client.get_rate(dt.date(2026, 11, 3), "USD") == 1.0
    assert fake_api["calls"] == []


def test_get_all_customers_pagination(fake_api):
    fake_api["script"] = [FakeResponse(200, {"items": [1, 2], "page": 1, "next_page": 2}),
                          FakeResponse(503),
                          FakeResponse(200, {"items": [3], "page": 2, "next_page": 3}),
                          FakeResponse(200, {"items": [4], "page": 3, "next_page": None})]
    client, _ = make_client()
    assert client.get_all_customers() == [1, 2, 3, 4]
    assert [c["params"]["page"] for c in fake_api["calls"]] == [1, 2, 2, 3]


@pytest.fixture
def mock_server():
    sys.path.insert(0, str(ROOT / "mock_api"))
    try:
        from server import make_server
    finally:
        sys.path.pop(0)
    srv = make_server(port=0, slow_seconds=1.5)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv, f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


def test_api_against_flaky_mock_server(mock_server):
    srv, url = mock_server
    sleeps = []
    client = ApiClient(url, "dev-key", timeout=0.5, sleep=sleeps.append)
    for day in range(2, 7):  # covers the 503 and the 429 first answers
        assert client.get_rate(dt.date(2026, 11, day), "UZS") > 10000
    assert client.get_rates(dt.date(2026, 11, 8)) == client.get_rates(dt.date(2026, 11, 7))  # Sunday
    assert client.get_rates(dt.date(2026, 11, 18))                                           # holiday
    n = len(srv.state.log)
    client.get_rates(dt.date(2026, 11, 3))
    assert len(srv.state.log) == n
    assert len(client.get_all_customers()) == 2500  # page 2 fails once, page 3 is slow once
    with pytest.raises(ApiError) as err:
        ApiClient(url, "wrong-key", sleep=sleeps.append).get_json("/customers", {"page": 1})
    assert err.value.status == 401


# ------------------------------------------------------------------ T8

def test_carrier_report():
    clean = pd.DataFrame({
        "shipment_id": ["A", "B", "C", "D", "E"],
        "carrier_code": ["SWF", "SWF", "SWF", "ORZ", "SWF"],
        "created_at": [D(2026, 11, 3, 10), D(2026, 11, 4, 10), D(2026, 11, 4, 11), D(2026, 11, 3, 10),
                       D(2026, 11, 3, 10)],
        "cost": [Decimal("128000.00"), Decimal("10.00"), Decimal("512.50"), Decimal("5.00"), Decimal("999.00")],
        "currency": ["UZS", "USD", "KZT", "USD", "USD"],
        "status": ["delivered", "in_transit", "created", "delivered", "cancelled"],
    })
    metrics = pd.DataFrame({
        "shipment_id": ["A", "B", "C", "D", "E"],
        "delivered_at": [D(2026, 11, 4, 10), D(2026, 11, 6, 22), None, None, D(2026, 11, 4)],
        "transit_hours": [24.0, 60.0, None, None, 14.0],
        "on_time": [True, False, None, None, True],
    })
    calls = []

    def get_rate(day, currency):
        calls.append((day, currency))
        return {"UZS": 12800.0, "KZT": 512.5}[currency]

    r = carrier_report(clean, metrics, CARRIERS, get_rate)
    assert list(r.columns) == REPORT_COLUMNS
    assert list(r["carrier_code"]) == ["ORZ", "SWF", "YLD"]
    rows = r.set_index("carrier_code")
    swf = rows.loc["SWF"]
    assert swf["carrier_name"] == "Swift Cargo"
    assert swf["shipments"] == 3 and swf["delivered"] == 2   # the cancelled one is excluded
    assert swf["on_time_rate"] == 0.5
    assert swf["avg_transit_hours"] == 42.0
    assert swf["revenue_usd"] == round(128000 / 12800 + 10 + 512.5 / 512.5, 2)
    orz = rows.loc["ORZ"]
    assert orz["shipments"] == 1 and orz["delivered"] == 0
    assert orz["on_time_rate"] is None and orz["avg_transit_hours"] is None
    assert orz["revenue_usd"] == 5.0
    yld = rows.loc["YLD"]
    assert yld["shipments"] == 0 and yld["revenue_usd"] == 0.0 and yld["on_time_rate"] is None
    assert (dt.date(2026, 11, 3), "UZS") in calls and (dt.date(2026, 11, 4), "KZT") in calls


def test_carrier_report_accepts_nan_style_metrics():
    clean = pd.DataFrame({"shipment_id": ["A", "B"], "carrier_code": ["SWF", "SWF"],
                          "created_at": [D(2026, 11, 3), D(2026, 11, 3)], "cost": [Decimal("1"), Decimal("2")],
                          "currency": ["USD", "USD"], "status": ["delivered", "lost"]})
    metrics = pd.DataFrame({"shipment_id": ["A", "B"],
                            "delivered_at": pd.to_datetime([D(2026, 11, 4), None]),
                            "transit_hours": [24.0, float("nan")],
                            "on_time": pd.array([True, None], dtype="boolean")})
    r = carrier_report(clean, metrics, CARRIERS, lambda d, c: 1.0).set_index("carrier_code")
    assert r.loc["SWF", "delivered"] == 1 and r.loc["SWF", "on_time_rate"] == 1.0
    assert r.loc["SWF", "avg_transit_hours"] == 24.0 and r.loc["SWF", "revenue_usd"] == 3.0


# ------------------------------------------------------------------ T9

@pytest.mark.skipif(not os.environ.get("SHIPFAST_TEST_DSN"), reason="set SHIPFAST_TEST_DSN to test T9")
def test_load_shipments_idempotent_upsert():
    import psycopg

    from shipfast.load import load_shipments

    dsn = os.environ["SHIPFAST_TEST_DSN"]
    ids = ["T9-TEST-1", "T9-TEST-2"]
    with psycopg.connect(dsn) as conn:
        conn.execute("CREATE SCHEMA IF NOT EXISTS shipfast")
        conn.execute("DROP TABLE IF EXISTS shipfast.shipments")

    raw = pd.DataFrame([raw_row(shipment_id=ids[0]), raw_row(shipment_id=ids[1], customer_phone="", promised_date="")])
    clean, _ = clean_shipments(raw, CARRIERS, CITIES)
    load_shipments(clean, dsn)
    load_shipments(clean, dsn)

    def rows():
        with psycopg.connect(dsn) as conn:
            return conn.execute("SELECT shipment_id, status, updated_at, customer_phone, promised_date, cost "
                                "FROM shipfast.shipments ORDER BY 1").fetchall()

    assert len(rows()) == 2
    assert rows()[1][3] is None and rows()[1][4] is None and rows()[0][5] == Decimal("125000.00")

    newer = clean.copy()
    newer["status"] = "lost"
    newer.loc[0, "updated_at"] = newer.loc[0, "updated_at"] + pd.Timedelta(hours=1)   # newer: wins
    newer.loc[1, "updated_at"] = newer.loc[1, "updated_at"] - pd.Timedelta(hours=1)   # older: ignored
    load_shipments(newer, dsn)
    r = rows()
    assert [x[1] for x in r] == ["lost", "in_transit"]


# ------------------------------------------------------------------ T10

def test_pipeline_on_public_data(tmp_path):
    from shipfast.main import main

    sys.path.insert(0, str(ROOT / "mock_api"))
    try:
        from server import make_server
    finally:
        sys.path.pop(0)
    srv = make_server(port=0, flaky=False)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{srv.server_address[1]}"
        assert main(["--data", str(ROOT / "data"), "--out", str(tmp_path / "out"),
                     "--api-url", url, "--api-key", "dev-key"]) == 0
    finally:
        srv.shutdown()
        srv.server_close()

    out = tmp_path / "out"
    summary = json.loads((out / "summary.json").read_text())
    assert summary["rows_read"] == 35680 and summary["clean"] == 28068 and summary["rejected"] == 1970
    assert summary["rejects_by_reason"]["BAD_COST"] == 257
    assert summary["customers"] == 2500
    assert set(summary["events"]) == {"files", "lines", "bad_lines", "duplicates", "events"}

    clean_csv = (out / "clean_shipments.csv").read_text().splitlines()
    assert clean_csv[0] == ",".join(CLEAN_COLUMNS)
    assert len(clean_csv) == 28068 + 1
    assert (out / "rejects.csv").read_text().splitlines()[0] == "row,shipment_id,reason"
    metrics_csv = (out / "delivery_metrics.csv").read_text().splitlines()
    assert metrics_csv[0] == "shipment_id,delivered_at,transit_hours,on_time"
    assert {line.rsplit(",", 1)[1] for line in metrics_csv[1:]} <= {"true", "false", ""}
    report_csv = (out / "carrier_report.csv").read_text().splitlines()
    assert report_csv[0] == ",".join(REPORT_COLUMNS) and len(report_csv) == 7


# ------------------------------------------------------------ hardening

@pytest.mark.parametrize("func, text", [
    (parse_datetime, "\u0662\u0660\u0662\u0666-11-03 14:22"),  # Arabic-Indic digits
    (parse_datetime, "\uff11\uff17\uff19\uff15\uff18\uff17\uff19\uff11\uff18\uff11"),  # full-width epoch
    (parse_date, "\u0662\u0660\u0662\u0666-11-03"),
    (parse_weight, "\u0661.5"),
    (parse_amount, "\u0661\u0662.50"),
])
def test_only_ascii_digits_are_numbers(func, text):
    with pytest.raises(ValueError):
        func(text)


def test_weight_numeric_input_is_kilograms():
    assert parse_weight(1.5) == 1.5
    assert parse_weight(2) == 2.0
    assert parse_weight(Decimal("1.2345")) == 1.235
