"""T1–T3: parsing helpers. Rules: TASKS.md and DATASET.md."""
from __future__ import annotations

import datetime as dt
import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

# Tashkent is UTC+5 all year (no daylight saving).
TASHKENT = dt.timezone(dt.timedelta(hours=5))

_CENT = Decimal("0.01")
_GRAM = Decimal("0.001")


def _strip(value: str) -> str:
    # str.strip() also removes non-breaking spaces (U+00A0, U+202F, U+2009...).
    return value.strip()


# ---------------------------------------------------------------- T1: money

_EMPTY_AMOUNT = {"", "-", "n/a", "na", "null", "none"}
_CURRENCY_TOKENS = re.compile(r"so'm|som|uzs|usd|kzt", re.IGNORECASE)


def _check_groups(groups: list[str]) -> None:
    """Thousands grouping: first group 1-3 digits, every later group exactly 3 digits."""
    if not (1 <= len(groups[0]) <= 3) or not groups[0].isdigit():
        raise ValueError("bad thousands grouping")
    for g in groups[1:]:
        if len(g) != 3 or not g.isdigit():
            raise ValueError("bad thousands grouping")


def _to_cents(value: Decimal) -> Decimal:
    if not value.is_finite():
        raise ValueError(f"not a finite amount: {value!r}")
    q = value.quantize(_CENT)
    if q != value:
        raise ValueError(f"more than 2 decimals: {value!r}")
    return q


def parse_amount(value) -> Decimal | None:
    """T1. A money string (or int/Decimal) -> Decimal with exactly 2 decimals, None if empty, ValueError if invalid."""
    if value is None:
        return None
    if isinstance(value, bool):  # bool is a subclass of int, but it is not money
        raise ValueError(f"not an amount: {value!r}")
    if isinstance(value, int):
        return Decimal(value).quantize(_CENT)
    if isinstance(value, Decimal):
        try:
            return _to_cents(value)
        except InvalidOperation as exc:
            raise ValueError(f"not an amount: {value!r}") from exc
    if not isinstance(value, str):
        raise ValueError(f"not an amount: {value!r}")

    s = _strip(value)
    if s.lower() in _EMPTY_AMOUNT:
        return None

    # Remove every kind of whitespace, '$' and the currency tokens.
    s = "".join(ch for ch in s if not ch.isspace())
    s = s.replace("$", "")
    s = _CURRENCY_TOKENS.sub("", s)

    negative = s.startswith("-")
    if negative:
        s = s[1:]

    if not s or not re.fullmatch(r"[0-9.,]+", s) or not s[0].isdigit() or not s[-1].isdigit():
        raise ValueError(f"not an amount: {value!r}")

    n_dot, n_comma = s.count("."), s.count(",")
    if n_dot and n_comma:
        # The separator that comes last is the decimal one; it must appear only once.
        dec = "." if s.rfind(".") > s.rfind(",") else ","
        thou = "," if dec == "." else "."
        if s.count(dec) != 1:
            raise ValueError(f"not an amount: {value!r}")
        int_part, frac = s.split(dec)
        _check_groups(int_part.split(thou))
        int_digits = int_part.replace(thou, "")
    elif n_dot or n_comma:
        sep = "." if n_dot else ","
        parts = s.split(sep)
        if len(parts) == 2 and 1 <= len(parts[1]) <= 2:
            int_digits, frac = parts  # decimal separator
        elif len(parts) > 2 or len(parts[1]) == 3:
            _check_groups(parts)  # thousands separator
            int_digits, frac = "".join(parts), ""
        else:
            raise ValueError(f"not an amount: {value!r}")
    else:
        int_digits, frac = s, ""

    if len(frac) > 2:
        raise ValueError(f"more than 2 decimals: {value!r}")
    result = Decimal(f"{int_digits}.{frac or '0'}").quantize(_CENT)
    return -result if negative else result


# ------------------------------------------------------------ T2: datetimes

_TIME = r"(?P<H>\d{2}):(?P<M>\d{2})(?::(?P<S>\d{2}))?"
_ISO_RE = re.compile(
    r"(?P<y>\d{4})-(?P<m>\d{2})-(?P<d>\d{2})(?:T|\s+)" + _TIME
    + r"(?P<tz>[Zz]|[+-]\d{2}:?\d{2})?", re.ASCII
)
_DMY_RE = re.compile(r"(?P<d>\d{2})\.(?P<m>\d{2})\.(?P<y>\d{4})\s+" + _TIME, re.ASCII)
_MDY_RE = re.compile(r"(?P<m>\d{2})/(?P<d>\d{2})/(?P<y>\d{4})\s+" + _TIME, re.ASCII)
_EPOCH_RE = re.compile(r"\d{9,11}", re.ASCII)
_EPOCH = dt.datetime(1970, 1, 1)


def _build(m: re.Match) -> dt.datetime:
    # datetime() raises ValueError for impossible values (31.11.2026, 25:00, ...).
    return dt.datetime(int(m["y"]), int(m["m"]), int(m["d"]),
                       int(m["H"]), int(m["M"]), int(m["S"] or 0))


def _offset(tz: str) -> dt.timezone:
    if tz in ("Z", "z"):
        return dt.timezone.utc
    sign = 1 if tz[0] == "+" else -1
    digits = tz[1:].replace(":", "")
    hours, minutes = int(digits[:2]), int(digits[2:])
    if hours > 23 or minutes > 59:
        raise ValueError(f"bad UTC offset: {tz!r}")
    return dt.timezone(sign * dt.timedelta(hours=hours, minutes=minutes))


def to_tashkent(value: dt.datetime) -> dt.datetime:
    """Aware datetime -> naive Tashkent time. A naive datetime is assumed to be Tashkent time already."""
    if value.tzinfo is None:
        return value
    return value.astimezone(TASHKENT).replace(tzinfo=None)


def parse_datetime(value) -> dt.datetime | None:
    """T2. Any supported timestamp -> NAIVE datetime in Tashkent local time (UTC+5). None if empty."""
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        return to_tashkent(value)
    if isinstance(value, int) and not isinstance(value, bool):
        value = str(value)
    if not isinstance(value, str):
        raise ValueError(f"not a datetime: {value!r}")

    s = _strip(value)
    if not s:
        return None

    if _EPOCH_RE.fullmatch(s):  # Unix epoch seconds, UTC
        return _EPOCH + dt.timedelta(seconds=int(s), hours=5)

    m = _ISO_RE.fullmatch(s)
    if m:
        naive = _build(m)
        if m["tz"]:
            return to_tashkent(naive.replace(tzinfo=_offset(m["tz"])))
        return naive

    m = _DMY_RE.fullmatch(s) or _MDY_RE.fullmatch(s)
    if m:
        return _build(m)

    raise ValueError(f"not a datetime: {value!r}")


_DATE_RES = (
    re.compile(r"(?P<y>\d{4})-(?P<m>\d{2})-(?P<d>\d{2})", re.ASCII),
    re.compile(r"(?P<d>\d{2})\.(?P<m>\d{2})\.(?P<y>\d{4})", re.ASCII),
    re.compile(r"(?P<m>\d{2})/(?P<d>\d{2})/(?P<y>\d{4})", re.ASCII),
)


def parse_date(value) -> dt.date | None:
    """T2. YYYY-MM-DD, DD.MM.YYYY or MM/DD/YYYY -> date. None if empty."""
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        raise ValueError(f"not a date: {value!r}")
    if isinstance(value, dt.date):
        return value
    if not isinstance(value, str):
        raise ValueError(f"not a date: {value!r}")

    s = _strip(value)
    if not s:
        return None
    for rx in _DATE_RES:
        m = rx.fullmatch(s)
        if m:
            return dt.date(int(m["y"]), int(m["m"]), int(m["d"]))  # ValueError if impossible
    raise ValueError(f"not a date: {value!r}")


# ------------------------------------------------------- T3: weight, phone

_WEIGHT_RE = re.compile(r"(?P<num>-?\d+(?:[.,]\d+)?)\s*(?P<unit>kg|g)?", re.IGNORECASE | re.ASCII)


def parse_weight(value) -> float | None:
    """T3. '1.5', '1,5', '2.25 kg', '1500g' -> kilograms rounded to 3 decimals. None if empty."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError(f"not a weight: {value!r}")
    if isinstance(value, (int, float, Decimal)):  # a bare number means kilograms
        kg = Decimal(str(value))
        if not kg.is_finite():
            raise ValueError(f"not a weight: {value!r}")
        return float(kg.quantize(_GRAM, rounding=ROUND_HALF_UP))
    if not isinstance(value, str):
        raise ValueError(f"not a weight: {value!r}")

    s = _strip(value)
    if not s:
        return None
    m = _WEIGHT_RE.fullmatch(s)
    if not m:
        raise ValueError(f"not a weight: {value!r}")

    kg = Decimal(m["num"].replace(",", "."))
    if (m["unit"] or "kg").lower() == "g":
        kg = kg / 1000
    return float(kg.quantize(_GRAM, rounding=ROUND_HALF_UP))


def normalize_phone(value) -> str | None:
    """T3. Any Uzbek phone spelling -> '+998XXXXXXXXX', or None if it isn't a valid Uzbek number."""
    if value is None:
        return None
    digits = "".join(ch for ch in str(value) if ch in "0123456789")
    if len(digits) == 12 and digits.startswith("998"):
        return "+" + digits
    if len(digits) == 9:
        return "+998" + digits
    if len(digits) == 10 and digits.startswith("8"):
        return "+998" + digits[1:]
    return None
