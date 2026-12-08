# fb-marketplace-gt86-scraper

Async Playwright scraper and SQLite price-drop tracker for Toyota GT86, Subaru BRZ, and Scion FR-S (ZN6/ZC6) listings across Europe.

* **No brittle DOM selectors:** Intercepts GraphQL responses and extracts SSR JSON blobs inside the browser.
* **Fast EU-wide scans:** Uses concurrent Playwright tabs, blocks images/media/fonts/telemetry, and exits scrolling early when feeds run dry.
* **Noise filtering & FX normalization:** Strips parts, engines, and wanted ads across multiple languages and converts European currencies to EUR via live Frankfurter v2 rates.
* **Price-drop tracking:** Deduplicates listings in SQLite (`data/deals.db`), flagging new deals and price reductions under the configured EUR cap.

## Structure

```text
src/
├── config.py      # YAML config loader
├── browser.py     # Interactive login, session check, async/sync context builders
├── collector.py   # Concurrent Playwright worker pool and JSON extractor
├── parser.py      # Model/junk filtering, currency detection, and EUR conversion
├── storage.py     # SQLite persistence and price-drop tracking
└── main.py        # CLI entrypoint
config.yaml        # Hub cities, queries, concurrency, price range, and junk keywords
```

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
```

Authenticate once in a headed browser (log in with a secondary account, accept cookies, set your Marketplace radius to **500 km**, then press Enter):

```bash
python3 -m src.main auth
```

## Usage

```bash
# Verify saved session
python3 -m src.main auth --verify

# Scan a single city and dump raw JSON to debug/
python3 -m src.main scan --city warsaw --debug

# Scan all configured European hubs
python3 -m src.main scan

# Show the 20 cheapest stored listings within max_eur
python3 -m src.main top --limit 20
```

## Notes

* Edit `config.yaml` to tune `cities`, `concurrency` (keep at 2–3 to avoid rate limits), `min_eur` / `max_eur`, or `junk_keywords`.
* UK cities are excluded by default to avoid right-hand-drive listings skewing mainland LHD floor prices.
* Run from a residential IP; cloud/datacenter IPs trigger Facebook checkpoints quickly.
* If scans start returning `0` listings, re-authenticate with `python3 -m src.main auth`.