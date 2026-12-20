# Week 2 tasks · 100 points

Write your code in `shipfast/`. The stubs fix the module names, function names and arguments:
**don't rename anything**. The rules referred to here are in `DATASET.md`.

| Task | Function(s) | Module | Points |
|---|---|---|---|
| T1 | `parse_amount` | `parsing.py` | 8 |
| T2 | `parse_datetime`, `parse_date` | `parsing.py` | 10 |
| T3 | `normalize_phone`, `parse_weight` | `parsing.py` | 4 |
| T4 | `clean_shipments` | `cleaning.py` | 16 |
| T5 | `read_events` | `events.py` | 10 |
| T6 | `delivery_metrics` | `events.py` | 10 |
| T7 | `ApiClient` | `api.py` | 14 |
| T8 | `carrier_report` | `report.py` | 10 |
| T9 | `load_shipments` | `load.py` | 10 |
| T10 | the pipeline: `python -m shipfast.main` | `main.py` | 8 |

---

## T1–T3 · Parsing (22 points)

Implement the five functions in `parsing.py` exactly as described in DATASET.md §5.

- `parse_amount(value) -> Decimal | None`
- `parse_datetime(value) -> datetime | None`: **naive** Tashkent time
- `parse_date(value) -> date | None`
- `parse_weight(value) -> float | None`: kilograms, rounded to 3 decimals
- `normalize_phone(value) -> str | None`

Each one returns a value, returns `None` for an empty input, or raises `ValueError`. It never
returns a guess. Tip: write a small test for every example in DATASET.md first.

## T4 · `clean_shipments(raw, carriers, cities) -> (clean, rejects)` (16 points)

`raw` is the DataFrame from `read_shipments()` (already written for you): every value is a
string. Row number `n` is the n-th data row of `raw`, counting from 1.

**Step 1: missing id.** A row whose `shipment_id` is empty after trimming is rejected with
reason `MISSING_ID`.

**Step 2: keep the latest version.** For each `shipment_id` (trimmed), keep only the row with
the greatest `updated_at`. If two rows have the same `updated_at`, the **later row** in the file
wins. Older versions are dropped silently: they are not rejects.

**Step 3: validate the kept row.** Check in this order and reject with the **first** reason that
applies:

| Order | Reason | When |
|---|---|---|
| 1 | `BAD_DATE` | `created_at` is empty or can't be parsed, or `promised_date` can't be parsed (empty is fine) |
| 2 | `BAD_WEIGHT` | the weight is empty, can't be parsed, or is ≤ 0 |
| 3 | `BAD_COST` | the cost is empty, can't be parsed, or is ≤ 0 |
| 4 | `UNKNOWN_CARRIER` | the carrier code isn't in carriers.json |
| 5 | `UNKNOWN_CITY` | the origin or destination city is unknown |
| 6 | `BAD_STATUS` | the status isn't valid after normalisation |

If the latest version of a shipment is invalid, the shipment is rejected, even if an older version
was valid.

**Return** two DataFrames:
- **`clean`**, sorted by `shipment_id`, with exactly these columns:
  - `shipment_id`
  - `customer_phone`: normalised, or `None`
  - `carrier_code`: upper case
  - `origin_city`, `dest_city`: canonical names
  - `created_at`: datetime
  - `promised_date`: date, or `None`
  - `weight_kg`: float
  - `cost`: Decimal
  - `currency`: trimmed, upper case
  - `status`: normalised
  - `updated_at`: datetime
- **`rejects`**, sorted by `row`, with columns `row` (int), `shipment_id` (trimmed; `""` for
  `MISSING_ID`) and `reason`.

## T5 · `read_events(folder) -> (events, stats)` (10 points)

Read every `*.jsonl` file in `folder` (ignore other files), following DATASET.md §3.

- **`events`**: a DataFrame with columns `event_id`, `shipment_id`, `type`, `ts`. `ts` is a naive
  Tashkent datetime. Sort by `ts`, then `event_id`.
- **`stats`**: a dict with exactly these keys:

| Key | Meaning |
|---|---|
| `files` | number of `.jsonl` files read |
| `lines` | non-blank lines read |
| `bad_lines` | bad lines, as defined in §3 |
| `duplicates` | valid lines dropped because their `event_id` was already seen |
| `events` | rows in `events` |

## T6 · `delivery_metrics(clean, events) -> DataFrame` (10 points)

One row for **every** shipment in `clean`, sorted by `shipment_id`. Columns:
- **`delivered_at`**: the **earliest** `delivered` event of that shipment whose `ts` is **not
  before** `created_at`. Events before creation come from broken device clocks: ignore them.
  - If the shipment's status is `cancelled`, `delivered_at` is `None` whatever the events say.
  - The events, not the status, decide delivery. A shipment still marked `in_transit` with a
    `delivered` event *is* delivered.
- **`transit_hours`**: hours from `created_at` to `delivered_at`, rounded to 2 decimals, or `None`.
- **`on_time`**: `True` if the date of `delivered_at` ≤ `promised_date`, otherwise `False`.
  `None` if either is missing.

## T7 · `ApiClient` (14 points)

A client for the partner API built on `requests`. Keep the constructor arguments:
`ApiClient(base_url, api_key, timeout=2.0, max_retries=4, backoff=0.5, sleep=time.sleep)`.

**`get_json(path, params=None)`**
1. Send `GET base_url + path` with the header `X-API-Key` and the given `timeout`.
2. **200:** return the parsed JSON.
3. **Retry** on 429, 500, 502, 503 and 504, on a timeout and on a connection error.
   - Before retry number `k` (k = 0, 1, 2, …) wait `backoff * 2**k` seconds.
   - If the response has a `Retry-After` header (in seconds), wait that long instead.
   - **Always wait with `self.sleep(seconds)`**, never with `time.sleep`. The tests replace it.
4. After `max_retries` retries (so `max_retries + 1` requests in total), raise `ApiError`.
5. **Any other status** (401, 404, …): raise `ApiError(status)` **at once, without retrying**.
6. `ApiError.status` is the last HTTP status, or `None` if the last attempt was a timeout or a
   connection error.

**`get_rates(day)`**
- Returns the `rates` dict for `day`.
- **404 fallback:** if the API answers 404, try the previous day, going back at most 7 days. If
  none has rates, raise `ApiError`.
- **Cache:** asking for the same day twice must not send a second request.

**`get_rate(day, currency)`** returns the rate as a float. `USD` is always `1.0`, with no request.

**`get_all_customers()`** returns the list of all customers, following `next_page` until it is
`null`.

## T8 · `carrier_report(clean, metrics, carriers, get_rate) -> DataFrame` (10 points)

One row for **every carrier in carriers.json**, including carriers with no shipments, sorted by
`carrier_code`. **Cancelled shipments are excluded from every column.**

| Column | Value |
|---|---|
| `carrier_code`, `carrier_name` | from carriers.json |
| `shipments` | number of shipments |
| `delivered` | shipments with a `delivered_at` |
| `on_time_rate` | on-time shipments ÷ shipments whose `on_time` is not `None`, rounded to 4 decimals. `None` if there are none |
| `avg_transit_hours` | mean `transit_hours` of delivered shipments, rounded to 2 decimals. `None` if there are none |
| `revenue_usd` | sum of `cost ÷ get_rate(created_at.date(), currency)`, rounded to 2 decimals. `0.0` if there are none |

`get_rate` is a function. In the pipeline you pass `ApiClient.get_rate`. The tests pass their
own.

## T9 · `load_shipments(clean, dsn)` (10 points)

Load the clean shipments into PostgreSQL (`dsn` is a connection string).

1. Run the `DDL` given in `load.py`. It creates the schema and the table if they don't exist yet.
2. **Upsert** by `shipment_id`:
   - a new id is inserted;
   - an existing id is updated **only if the incoming `updated_at` is newer** than the stored one.
3. Running the load twice with the same data changes nothing and never creates duplicates.

Tip: `INSERT … ON CONFLICT (shipment_id) DO UPDATE … WHERE …`.

## T10 · The pipeline (8 points)

```bash
python -m shipfast.main --data DATA_DIR --out OUT_DIR --api-url URL --api-key KEY [--dsn DSN]
```

**What it does:**
1. Read the reference data and the shipments, and clean them (T4).
2. Read the events (T5) and compute the delivery metrics (T6).
3. Build the carrier report with rates from the API (T7, T8).
4. Download all customers (T7).
5. If `--dsn` is given, load the clean shipments (T9).

**What it writes to `OUT_DIR`** (create the folder if needed):

| File | Content and format |
|---|---|
| `clean_shipments.csv` | the T4 columns. Datetimes as `YYYY-MM-DD HH:MM:SS`, dates as `YYYY-MM-DD`, `weight_kg` with 3 decimals, `cost` with 2 decimals, empty for `None` |
| `rejects.csv` | `row,shipment_id,reason` |
| `delivery_metrics.csv` | the T6 columns. `transit_hours` with 2 decimals, `on_time` as `true`/`false`, empty for `None` |
| `carrier_report.csv` | the T8 columns. Rates with 4 decimals, hours and revenue with 2, empty for `None` |
| `summary.json` | see below |

`summary.json` contains:

```json
{"rows_read": 35680, "clean": 28068, "rejected": 1970,
 "rejects_by_reason": {"BAD_COST": 257, "...": 0},
 "events": { the T5 stats },
 "customers": 2500}
```

`rejects_by_reason` lists only the reasons that occur. The program must exit with code 0.

**Check yourself:** on the public data, your `summary.json` must show exactly the numbers above.
