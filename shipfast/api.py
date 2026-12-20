"""T7: client for the ShipFast partner API (mock_api/server.py)."""
from __future__ import annotations

import datetime as dt
import time

import requests  # noqa: F401

RETRY_STATUSES = {429, 500, 502, 503, 504}
MAX_DAYS_BACK = 7


class ApiError(Exception):
    """Raised for API failures. `status` is the HTTP status code, or None for a timeout/connection error."""

    def __init__(self, status, message=""):
        super().__init__(f"API error {status}: {message}")
        self.status = status


def _retry_after(response):
    """The Retry-After header in seconds, or None if absent or not a number of seconds."""
    headers = getattr(response, "headers", None) or {}
    value = None
    try:
        value = headers.get("Retry-After")
    except AttributeError:
        pass
    if value is None:  # plain dicts are case-sensitive
        try:
            for k, v in headers.items():
                if str(k).lower() == "retry-after":
                    value = v
                    break
        except AttributeError:
            return None
    if value is None:
        return None
    try:
        seconds = float(str(value).strip())
    except ValueError:
        return None
    if seconds != seconds or seconds < 0:  # NaN or negative
        return None
    return seconds


def _as_date(day) -> dt.date:
    if isinstance(day, dt.datetime):
        return day.date()
    if isinstance(day, dt.date):
        return day
    if isinstance(day, str):
        return dt.date.fromisoformat(day.strip())
    if hasattr(day, "date"):  # e.g. pandas.Timestamp
        return day.date()
    raise TypeError(f"not a date: {day!r}")


class ApiClient:
    def __init__(self, base_url, api_key, timeout=2.0, max_retries=4, backoff=0.5, sleep=time.sleep):
        """Keep every argument. Always wait with self.sleep (never time.sleep directly): tests replace it."""
        self.base_url = base_url
        self.api_key = api_key
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff = backoff
        self.sleep = sleep
        self._rates_cache: dict[dt.date, dict] = {}

    def _url(self, path: str) -> str:
        base = str(self.base_url)
        if base.endswith("/") and path.startswith("/"):
            return base + path[1:]
        if not base.endswith("/") and path and not path.startswith("/"):
            return base + "/" + path
        return base + path

    def get_json(self, path, params=None):
        """GET base_url + path with retries. Returns the parsed JSON body."""
        url = self._url(path)
        headers = {"X-API-Key": self.api_key}
        attempt = 0
        while True:
            wait = None
            try:
                response = requests.get(url, params=params, headers=headers, timeout=self.timeout)
            except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as exc:
                status = None
                message = f"{type(exc).__name__}: {exc}"
            else:
                status = response.status_code
                if status == 200:
                    try:
                        return response.json()
                    except ValueError as exc:
                        raise ApiError(status, f"invalid JSON from {url}") from exc
                if status not in RETRY_STATUSES:
                    raise ApiError(status, f"GET {url} failed")  # 401, 404, ...: no retry
                message = f"GET {url} answered {status}"
                wait = _retry_after(response)

            if attempt >= self.max_retries:  # max_retries retries = max_retries + 1 requests
                raise ApiError(status, f"{message} (gave up after {attempt} retries)")
            if wait is None:
                wait = self.backoff * 2 ** attempt
            self.sleep(wait)
            attempt += 1

    def get_rates(self, day: dt.date) -> dict:
        """Rates for `day` (or the closest earlier day that has rates, at most 7 days back). Cached."""
        day = _as_date(day)
        if day in self._rates_cache:
            return self._rates_cache[day]
        for back in range(MAX_DAYS_BACK + 1):
            d = day - dt.timedelta(days=back)
            if d in self._rates_cache:
                rates = self._rates_cache[d]
            else:
                try:
                    body = self.get_json("/rates", params={"date": d.isoformat()})
                except ApiError as exc:
                    if exc.status == 404:  # no rates published that day: try the day before
                        continue
                    raise
                rates = body["rates"]
                self._rates_cache[d] = rates
            self._rates_cache[day] = rates
            return rates
        raise ApiError(404, f"no rates for {day} or the {MAX_DAYS_BACK} days before")

    def get_rate(self, day: dt.date, currency: str) -> float:
        """Units of `currency` per 1 USD on `day`. USD is always 1.0 (no request)."""
        code = str(currency).strip().upper()
        if code == "USD":
            return 1.0
        rates = self.get_rates(day)
        if code not in rates:
            raise ApiError(None, f"no {code} rate for {day}")
        return float(rates[code])

    def get_all_customers(self) -> list:
        """Every customer, following next_page until it is null."""
        customers: list = []
        page = 1
        while page is not None:
            body = self.get_json("/customers", params={"page": page})
            customers.extend(body.get("items") or [])
            page = body.get("next_page")
        return customers
