import json
import random
import time
from urllib.parse import quote_plus
from playwright.sync_api import sync_playwright
from src.browser import create_context
from src.config import AppConfig, load_config


def walk_listings(node, found: dict[str, dict]) -> None:
    if isinstance(node, dict):
        if "marketplace_listing_title" in node and "listing_price" in node and "id" in node:
            found[str(node["id"])] = node
        for value in node.values():
            walk_listings(value, found)
    elif isinstance(node, list):
        for item in node:
            walk_listings(item, found)


def parse_payload_text(text: str, found: dict[str, dict]) -> None:
    cleaned = text.strip()
    if cleaned.startswith("for (;;);"):
        cleaned = cleaned[9:]
    for line in cleaned.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            walk_listings(json.loads(line), found)
        except json.JSONDecodeError:
            continue


def collect_all(
    cfg: AppConfig,
    cities: list[str] | None = None,
    queries: list[str] | None = None,
    dump_debug: bool = False,
) -> dict[str, dict]:
    target_cities = cities or cfg.search.cities
    target_queries = queries or cfg.search.queries
    collected: dict[str, dict] = {}

    if not cfg.paths.state_file.exists():
        print(f"[warn] {cfg.paths.state_file} not found; running unauthenticated.")

    if dump_debug:
        cfg.paths.debug_dir.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        browser, context = create_context(p, cfg.paths.state_file, headless=True)
        page = context.new_page()

        def handle_response(resp) -> None:
            if "/api/graphql/" in resp.url and resp.status == 200:
                try:
                    parse_payload_text(resp.text(), collected)
                except Exception:
                    pass

        page.on("response", handle_response)

        for city in target_cities:
            for query in target_queries:
                before = len(collected)
                url = (
                    f"https://www.facebook.com/marketplace/{city}/search/"
                    f"?query={quote_plus(query)}&sortBy=price_ascend&exact=false"
                )
                try:
                    page.goto(url, wait_until="domcontentloaded", timeout=30000)
                    time.sleep(random.uniform(cfg.search.min_delay_sec, cfg.search.max_delay_sec))

                    for blob in page.locator('script[type="application/json"]').all_inner_texts():
                        if "marketplace_listing_title" in blob:
                            parse_payload_text(blob, collected)

                    for _ in range(cfg.search.scrolls_per_query):
                        page.mouse.wheel(0, 2200)
                        time.sleep(random.uniform(1.8, 3.2))

                    print(f"[{city}] '{query}' -> +{len(collected) - before} unique (total: {len(collected)})")
                except Exception as exc:
                    print(f"[warn] {city} / {query}: {exc}")

                time.sleep(random.uniform(cfg.search.min_delay_sec, cfg.search.max_delay_sec))

        browser.close()

    if dump_debug:
        out_path = cfg.paths.debug_dir / "last_raw_listings.json"
        out_path.write_text(json.dumps(collected, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"Dumped raw payload to {out_path}")

    return collected


if __name__ == "__main__":
    cfg = load_config()
    raw = collect_all(cfg, cities=["berlin"], queries=["toyota gt86"], dump_debug=True)
    print(f"Collected {len(raw)} raw listings.")