**GitHub repository:** https://github.com/AydosIn/shipfast-week2

# Week 2 — Python for Data Engineering · ShipFast Logistics

**Deadline: Sunday 20 December 2026, 23:59 (Tashkent time).** Submit on Datacademy.uz.

## The story

**ShipFast** is a delivery aggregator in Uzbekistan and Kazakhstan. It doesn't own trucks: five
partner carriers move the parcels, and ShipFast collects their data. Every morning the operations
team asks the same questions:
- Which carrier delivers on time?
- How long does delivery really take?
- How much revenue did each carrier bring, in US dollars?

Nobody can answer them, because the data is a mess:
- the shipment export mixes date formats, money formats and spellings;
- the tracking devices send events in three time zones and sometimes send broken lines;
- the exchange-rate API is unreliable.

You are the new data engineer. This week you build the Python pipeline that turns that mess into
answers.

## What you'll practise

| Topic | Where |
|---|---|
| Parsing real-world strings (money, dates, phones, weights) with clear rules and no guessing | T1–T3 |
| pandas: cleaning, de-duplicating, joining, aggregating | T4, T6, T8 |
| Reading many JSON-lines files and handling broken records | T5 |
| Time zones | T2, T5, T6 |
| Calling a REST API with `requests`: timeouts, retries, `Retry-After`, pagination, caching | T7 |
| Loading data into PostgreSQL so that a re-run never creates duplicates | T9 |
| Turning functions into a command-line pipeline | T10 |
| Project structure, virtual environments, Git | the whole week |

## What's in this folder

```
README.md          this file: setup, timeline, submission
DATASET.md         the data and the BUSINESS RULES (read it carefully: the grader follows it exactly)
TASKS.md           the 10 tasks, their functions and their points
data/              shipments.csv, carriers.json, cities.json, events/*.jsonl
mock_api/          the partner API (run it locally) + customers.json
shipfast/          YOUR CODE: fill in the functions (don't rename anything)
tests/             a few public examples; add your own tests here
requirements.txt   pandas, requests, psycopg, pytest
docker-compose.yml optional local PostgreSQL for T9
```

## Setup (15 minutes)

You need Python 3.11 or newer.

```bash
cd ShipFast_Week2
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
pytest -q                          # the public examples fail until you write the code
```

Start the partner API in a second terminal and keep it running:

```bash
python mock_api/server.py          # http://localhost:8000, API key: dev-key
curl -H "X-API-Key: dev-key" "http://localhost:8000/rates?date=2026-11-03"
```

For T9 you need PostgreSQL. Use your installation from week 1, or run `docker compose up -d`
(DSN `postgresql://shipfast:shipfast@localhost:5433/shipfast`).

Run the whole pipeline (T10):

```bash
python -m shipfast.main --data data --out out --api-url http://localhost:8000 --api-key dev-key
```

## Suggested plan

| Day | Work |
|---|---|
| Mon | setup; read DATASET.md; T1–T3 |
| Tue | T4 (the biggest task) |
| Wed | T5, T6 |
| Thu | T7 |
| Fri | T8, T9 · Q&A session: bring your questions |
| Sat–Sun | T10, your own tests, README, final check, submit |

## How you are graded

Your code is graded **automatically** by hidden tests, out of 100 points (the points of each task
are in TASKS.md).
- The hidden tests run your functions on a **different dataset** with the same rules. Code that
  only works on the data you see will fail. Write to the rules in DATASET.md, not to the data.
- Every task is tested with correct inputs, so a bug in one task doesn't cost you the others.
- A function that raises `NotImplementedError` scores 0 for that task. Submit what you have:
  partial work earns partial points.

## How to submit

1. **ZIP your project folder** (the one with `shipfast/`) and upload it to Datacademy.uz. Don't
   include `data/`, `.venv/` or `out/`.
2. Push the same code to a **public GitHub repository** with at least 5 meaningful commits, and put
   the link at the top of your `README.md`. The mentor reviews the history: commit as you go,
   not once at the end.

## Rules

- **Don't rename** modules, functions or arguments in `shipfast/`. The grader imports them.
- Libraries: the standard library, plus pandas, requests and psycopg (already in `requirements.txt`).
- AI tools are allowed for learning and help. You must be able to explain every line in the defense.
- Questions: ask in the discussion group. Answers are shared with everyone.

## Solution notes

- `pytest -q` runs 130+ tests written from DATASET.md/TASKS.md (T9 runs only when
  `SHIPFAST_TEST_DSN` points to a PostgreSQL database).
- On the public data the pipeline reproduces the reference `summary.json` exactly
  (35680 rows read, 28068 clean, 1970 rejected, 2500 customers).
- Parsing never guesses: every format in DATASET.md §5 is matched by an explicit regular expression,
  anything else raises `ValueError`. Money is handled as `Decimal` end to end.
- Columns that may hold `None` (`customer_phone`, `promised_date`, `delivered_at`, `transit_hours`,
  `on_time`, `on_time_rate`, `avg_transit_hours`) use the `object` dtype so `None` stays `None` in both
  pandas 2.x and 3.x.
- `ApiClient` calls `requests.get` and waits only through `self.sleep`; rates are cached per day, also for
  the days visited by the 404 fallback.
- `load_shipments` uses `INSERT … ON CONFLICT (shipment_id) DO UPDATE … WHERE stored.updated_at <
  EXCLUDED.updated_at`, so a re-run changes nothing and older data never wins.
