# fb-marketplace-gt86-scraper

Playwright-based Facebook Marketplace scraper and price-drop tracker for Toyota GT86, Subaru BRZ, and Scion FR-S (ZN6/ZC6) listings across Europe.

* **No brittle DOM selectors:** Intercepts GraphQL responses and SSR JSON blobs directly.
* **EU-wide coverage:** Loops over a configurable grid of European hub cities.
* **Noise filtering & FX normalization:** Strips parts/wanted ads across multiple languages and converts local currencies to EUR using live ECB rates.
* **Price-drop tracking:** Deduplicates listings in SQLite (`data/deals.db`) and flags new cars and price drops.

## Structure

```text
src/
├── config.py      # YAML config loader
├── browser.py     # Interactive login and session verification
├── collector.py   # Multi-city Playwright runner and JSON extractor
├── parser.py      # Model/junk filtering and EUR conversion
├── storage.py     # SQLite persistence and price-drop tracking
└── main.py        # CLI entrypoint
config.yaml        # Cities, queries, price range, and junk keywords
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

# Scan all configured European cities
python3 -m src.main scan

# Show the 20 cheapest stored listings
python3 -m src.main top --limit 20
```

## Notes

* Edit `config.yaml` to change cities, price bounds (`min_eur` / `max_eur`), delays, or `junk_keywords`.
* UK cities are excluded by default to avoid right-hand-drive listings skewing mainland floor prices.
* Run from a residential IP; cloud/datacenter IPs trigger Facebook checkpoints quickly.
* If scans start returning `0` listings, re-authenticate with `python3 -m src.main auth`.