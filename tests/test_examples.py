"""A few public examples. The hidden tests are many more, on a different dataset. Run:  pytest -q"""
import datetime as dt
from decimal import Decimal

from shipfast.parsing import normalize_phone, parse_amount, parse_date, parse_datetime, parse_weight


def test_amount():
    assert parse_amount("1 250,50") == Decimal("1250.50")
    assert parse_amount("$12.50") == Decimal("12.50")
    assert parse_amount("N/A") is None


def test_datetime():
    assert parse_datetime("03.11.2026 14:22") == dt.datetime(2026, 11, 3, 14, 22)
    assert parse_datetime("2026-11-03T09:22:05Z") == dt.datetime(2026, 11, 3, 14, 22, 5)
    assert parse_date("11/05/2026") == dt.date(2026, 11, 5)


def test_phone_and_weight():
    assert normalize_phone("90-123-45-67") == "+998901234567"
    assert parse_weight("1500g") == 1.5
