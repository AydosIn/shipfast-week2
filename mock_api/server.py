"""
ShipFast mock API (standard library only). It behaves like a real, slightly unreliable partner API.

    python mock_api/server.py                 # http://localhost:8000, API key: dev-key
    python mock_api/server.py --port 9000 --key my-key

Endpoints (all need the header  X-API-Key: <key>; otherwise 401):
    GET /rates?date=YYYY-MM-DD   exchange rates for that day: {"date", "base": "USD", "rates": {...}}
                                 404 when there are no rates for that day (Sundays and public holidays)
    GET /customers?page=N        {"items": [...], "page": N, "next_page": N+1 or null}   (N starts at 1)

Like a real API it sometimes fails. The FIRST request for some dates/pages gets a 503, a 429 with a
Retry-After header, a 500, or an answer that takes several seconds. Asking again works.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import pathlib
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

HOLIDAYS = {dt.date(2026, 11, 18), dt.date(2026, 12, 8)}
BASE = {"USD": 1.0, "UZS": 12780.0, "KZT": 512.4, "EUR": 0.93, "RUB": 101.2}
PAGE_SIZE = 50


def rate_for(day: dt.date, currency: str) -> float:
    """Deterministic: the same date always gives the same rate."""
    wobble = 1 + 0.012 * math.sin(day.toordinal() / 3.0) + 0.004 * math.cos(day.toordinal() * 1.7)
    return round(BASE[currency] * (1 if currency == "USD" else wobble), 4)


class State:
    def __init__(self, customers: list, key: str, flaky: bool, slow_seconds: float):
        self.customers, self.key, self.flaky, self.slow_seconds = customers, key, flaky, slow_seconds
        self.seen: dict[str, int] = {}
        self.lock = threading.Lock()
        self.log: list[tuple[str, int]] = []          # (path, status) for every request

    def hit(self, path: str) -> int:
        with self.lock:
            self.seen[path] = self.seen.get(path, 0) + 1
            return self.seen[path]


def make_handler(state: State):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):                    # quiet
            pass

        def send(self, status: int, body, headers: dict | None = None):
            raw = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            try:
                self.wfile.write(raw)
            except (BrokenPipeError, ConnectionResetError):
                pass
            state.log.append((self.path, status))

        def do_GET(self):
            url = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            if self.headers.get("X-API-Key") != state.key:
                return self.send(401, {"error": "missing or invalid X-API-Key"})
            n = state.hit(self.path)
            if url.path == "/rates":
                try:
                    day = dt.date.fromisoformat(q.get("date", ""))
                except ValueError:
                    return self.send(400, {"error": "date must be YYYY-MM-DD"})
                if state.flaky and n == 1:
                    mode = day.toordinal() % 5
                    if mode == 0:
                        return self.send(503, {"error": "service unavailable"})
                    if mode == 1:
                        return self.send(429, {"error": "too many requests"}, {"Retry-After": "1"})
                if day.weekday() == 6 or day in HOLIDAYS:
                    return self.send(404, {"error": f"no rates published for {day}"})
                return self.send(200, {"date": day.isoformat(), "base": "USD",
                                       "rates": {c: rate_for(day, c) for c in BASE}})
            if url.path == "/customers":
                try:
                    page = int(q.get("page", "1"))
                    assert page >= 1
                except (ValueError, AssertionError):
                    return self.send(400, {"error": "page must be a positive integer"})
                if state.flaky and n == 1:
                    if page == 2:
                        return self.send(500, {"error": "internal server error"})
                    if page == 3:
                        time.sleep(state.slow_seconds)          # slower than any sensible timeout
                items = state.customers[(page - 1) * PAGE_SIZE: page * PAGE_SIZE]
                more = page * PAGE_SIZE < len(state.customers)
                return self.send(200, {"items": items, "page": page, "next_page": page + 1 if more else None})
            return self.send(404, {"error": "not found"})
    return Handler


def make_server(port: int = 8000, key: str = "dev-key", customers_path: str | None = None,
                flaky: bool = True, slow_seconds: float = 5.0):
    path = pathlib.Path(customers_path) if customers_path else pathlib.Path(__file__).with_name("customers.json")
    state = State(json.loads(path.read_text()), key, flaky, slow_seconds)
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(state))
    srv.daemon_threads = True
    srv.state = state
    return srv


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--key", default="dev-key")
    ap.add_argument("--customers", default=None)
    ap.add_argument("--no-failures", action="store_true", help="never fail (useful while debugging)")
    a = ap.parse_args()
    s = make_server(a.port, a.key, a.customers, flaky=not a.no_failures)
    print(f"ShipFast mock API on http://localhost:{a.port}  (X-API-Key: {a.key})  Ctrl+C to stop")
    try:
        s.serve_forever()
    except KeyboardInterrupt:
        pass
