# ShipFast dataset and business rules

The grader applies **exactly** these rules, on a different (hidden) dataset. When a value doesn't
follow a rule, the rule says what to do: return `None`, raise `ValueError`, or reject the row.
Never guess.

**Time zone.** ShipFast reports in **Tashkent time (UTC+5, no daylight saving)**. Every datetime
your code returns is a **naive** `datetime` (no `tzinfo`) in Tashkent local time.

## 1. `data/shipments.csv`

One row per **version** of a shipment. When a shipment changes, the source system appends a new
row instead of updating the old one. All columns are text.

| Column | Meaning | Examples of what you'll find |
|---|---|---|
| `shipment_id` | ShipFast id | `SF-000123`; sometimes empty |
| `customer_phone` | customer's phone | `+998 90 123 45 67`, `90-123-45-67`, `8 90 123-45-67`, `n/a` |
| `carrier_code` | carrier (see carriers.json) | `SWF`, `swf`, ` ORZ ` |
| `origin_city`, `dest_city` | cities | `Tashkent`, `toshkent`, `ТАШКЕНТ`, `  Bukhara ` |
| `created_at` | when the shipment was created | 6 formats, see §5 |
| `promised_date` | the date the carrier promised delivery | 3 formats; may be empty |
| `weight_kg` | parcel weight | `1.5`, `1,5`, `2.25 kg`, `1500g`, `0.7KG` |
| `cost` | delivery price, in `currency` | `125 000`, `1,250.50`, `1.250,50`, `$12.50`, `98 000 so'm` |
| `currency` | `UZS`, `USD` or `KZT` | sometimes lower case or with spaces |
| `status` | shipment status | `Delivered`, ` in transit `, `IN-TRANSIT`, `Canceled` |
| `updated_at` | when this version was written | always `YYYY-MM-DD HH:MM:SS`, Tashkent time, always valid |

**Statuses.** Normalise with: trim, lower-case, replace `-` and spaces with `_`, and spell
`canceled` as `cancelled`. The valid statuses are: `created`, `in_transit`, `delivered`,
`cancelled`, `lost`. Anything else is invalid.

## 2. `data/carriers.json` and `data/cities.json`

- `carriers.json` is `{"generated_at": …, "carriers": [ … ]}`. Each carrier has `code`, `name`,
  `active`, a nested `contact` and a list of `service_levels`. A carrier code is valid if it is in
  this list, after trimming and upper-casing. Inactive carriers are still valid.
- `cities.json` maps each **canonical** city name to a list of aliases. A city is matched by
  **trimming and case-folding** (`str.casefold()`) and comparing with the canonical name and with
  every alias. The result is always the canonical name. Anything else is an unknown city.

## 3. `data/events/*.jsonl`: tracking events

One file per day. Each line should be one JSON object:

```json
{"event_id": "E01675902", "shipment_id": "SF-016759", "type": "delivered", "ts": "2026-11-11T04:16:56+05:00"}
```

- `type` is one of `picked_up`, `in_transit`, `out_for_delivery`, `failed_attempt`, `delivered`.
- `ts` always has a time zone: `Z`, `+05:00`, or `+03:00` (some devices run on Moscow time).
  Convert it to naive Tashkent time.
- The files contain problems. **Skip** blank lines without counting them. These are **bad lines**:
  - a line that isn't valid JSON (for example, a truncated line);
  - JSON that isn't an object;
  - an object missing any of the 4 fields, or with an empty one;
  - an object whose `ts` can't be parsed.
- The same event can be sent twice, also in different files. An `event_id` is unique: keep the
  **first** occurrence, reading files in **file-name order** and lines from top to bottom.
- Events can refer to shipment ids that don't exist in the shipments file. That is normal.

## 4. The partner API (`mock_api/server.py`)

Every request needs the header `X-API-Key: <key>`. Without it the API answers 401.

| Endpoint | Answer |
|---|---|
| `GET /rates?date=YYYY-MM-DD` | `{"date", "base": "USD", "rates": {"UZS": 12791.3, "KZT": 512.9, …}}`: units of each currency for 1 USD. **404** when no rates were published that day (Sundays and public holidays) |
| `GET /customers?page=N` | `{"items": [...], "page": N, "next_page": N+1 or null}`. Pages start at 1 |

Like real APIs, it sometimes fails: 503, 500, 429 (with a `Retry-After` header in seconds), or an
answer slower than your timeout. Asking again later works.

## 5. Parsing rules

### Money (`cost`)
- **Empty:** `None`, `""`, whitespace, `-`, `n/a`, `na`, `null`, `none` (case-insensitive) mean
  "no value": return `None`.
- **Removed before parsing:** whitespace (including the non-breaking spaces U+00A0, U+202F and
  U+2009), `$`, and the tokens `so'm`, `som`, `UZS`, `USD`, `KZT` (case-insensitive).
- **Sign:** a leading `-` makes the amount negative.
- **Separators:**
  - Both `.` and `,` present: the one that comes **last** is the decimal separator, and the other
    is the thousands separator.
  - Only one kind, **once**, followed by **1–2 digits**: decimal separator (`12,50`, `12,5`).
  - Only one kind, followed by exactly 3 digits, or appearing **more than once**: thousands
    separator (`125,000`, `1.250.000`).
- **Thousands grouping:** the first group has 1–3 digits and every later group exactly 3.
- **The result** is a `Decimal` with exactly 2 decimal places. Anything else, including more than
  2 decimals, raises `ValueError`.
- **Non-string inputs:** `int` and `Decimal` are accepted.

### Datetimes (`created_at`, event `ts`)

| Input | Meaning |
|---|---|
| empty / `None` | `None` |
| `YYYY-MM-DD HH:MM[:SS]` or with `T` | Tashkent local time |
| `DD.MM.YYYY HH:MM[:SS]` | Tashkent local time |
| `MM/DD/YYYY HH:MM[:SS]` | Tashkent local time (this export comes from a US system) |
| ending in `Z`, or with an offset like `+03:00` | convert to Tashkent time |
| 9–11 digits | Unix epoch **seconds** (UTC): convert to Tashkent time |
| anything else, including impossible dates such as `31.11.2026` | `ValueError` |

Surrounding spaces are ignored. A date without a time is not a valid datetime.

### Dates (`promised_date`)
`YYYY-MM-DD`, `DD.MM.YYYY` or `MM/DD/YYYY`. Empty means `None`. Anything else raises `ValueError`.

### Weight (`weight_kg`)
A number with `.` or `,` as the decimal separator, optionally followed by a unit, `kg` or `g`
(case-insensitive, optional space). No unit means kg. Return kilograms rounded to 3 decimals.
Empty means `None`. Anything else raises `ValueError`.

### Phone (`customer_phone`)
Keep the digits only. Then:
- 12 digits starting with `998`: `+` + digits;
- 9 digits: `+998` + digits;
- 10 digits starting with `8` (old format): `+998` + the last 9 digits;
- anything else: `None`. An invalid phone never rejects a row.
