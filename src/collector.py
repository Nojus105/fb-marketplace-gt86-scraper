import asyncio
import json
import random
import re
from urllib.parse import quote_plus
from playwright.async_api import async_playwright
from src.browser import create_async_context
from src.config import AppConfig, load_config
from src.parser import fetch_fx_rates

BLOCKED_RESOURCE_TYPES = {"image", "media", "font"}
BLOCKED_URL_PARTS = ("/ajax/bz", "/logging_client_events", "facebook.com/tr/")

CITY_CURRENCY = {
    "warsaw": "PLN",
    "krakow": "PLN",
    "gdansk": "PLN",
    "wroclaw": "PLN",
    "poznan": "PLN",
    "prague": "CZK",
    "brno": "CZK",
    "stockholm": "SEK",
    "gothenburg": "SEK",
    "malmo": "SEK",
    "copenhagen": "DKK",
    "oslo": "NOK",
    "bucharest": "RON",
    "cluj": "RON",
    "budapest": "HUF",
    "zurich": "CHF",
    "geneva": "CHF",
    "belgrade": "RSD",
    "london": "GBP",
    "manchester": "GBP",
    "birmingham": "GBP",
}

RADIUS_TEXT_PATTERN = re.compile(r"Within\s+(\d+)\s*(km|mi)", re.IGNORECASE)

SSR_EXTRACT_JS = """() =>
    Array.from(document.querySelectorAll('script[type="application/json"]'))
        .map(s => s.textContent || '')
        .filter(t => t.includes('marketplace_listing_title'))
"""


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


def _local_min_price(city: str, min_eur: float, fx_to_eur: dict[str, float]) -> int:
    currency = CITY_CURRENCY.get(city.lower(), "EUR")
    rate = fx_to_eur.get(currency, 1.0)
    # 20% buffer below min_eur avoids dropping borderline deals on FX drift
    raw_local = (min_eur * 0.8) / rate
    return max(0, int(raw_local // 100) * 100)


async def _read_radius_km(page) -> tuple[float | None, str]:
    try:
        badge = page.locator("text=/Within\\s+\\d+\\s*(km|mi)/i").first
        text = (await badge.inner_text(timeout=2000)).strip()
        match = RADIUS_TEXT_PATTERN.search(text)
        if not match:
            return None, text
        value = float(match.group(1))
        if match.group(2).lower() == "mi":
            value *= 1.609
        return value, text
    except Exception:
        return None, ""


async def _ensure_radius(page, target_km: int) -> bool:
    current_km, label = await _read_radius_km(page)
    if current_km is None:
        return False

    if current_km >= target_km * 0.9:
        print(f"[radius] Active search radius: {label}")
        return False

    print(f"[radius] Detected '{label}', attempting to set {target_km} km...")
    try:
        await page.locator("text=/Within\\s+\\d+\\s*(km|mi)/i").first.click(timeout=2000)
        dialog = page.locator('[role="dialog"]').last
        await dialog.wait_for(state="visible", timeout=3000)

        combobox = dialog.locator('[role="combobox"]').last
        await combobox.click(timeout=2000)
        option = page.locator(f'[role="option"]:has-text("{target_km}")').first
        await option.click(timeout=2000)

        apply_btn = dialog.locator('[role="button"]:has-text("Apply")').first
        await apply_btn.click(timeout=2000)
        await asyncio.sleep(1.5)

        updated_km, updated_label = await _read_radius_km(page)
        if updated_km and updated_km >= target_km * 0.9:
            print(f"[radius] Updated search radius to: {updated_label}")
            return True
    except Exception:
        pass

    print(
        f"[warn] Facebook kept '{label}' (target: {target_km} km). "
        "Run `python3 -m src.main auth` and set radius to 500 km manually if results look sparse."
    )
    return False


async def _scrape_query(
    page,
    city: str,
    query: str,
    cfg: AppConfig,
    fx_to_eur: dict[str, float],
    check_radius: bool = False,
) -> dict[str, dict]:
    local_found: dict[str, dict] = {}
    new_items_event = asyncio.Event()

    async def handle_response(resp) -> None:
        if "/api/graphql/" in resp.url and resp.status == 200:
            try:
                text = await resp.text()
                if "marketplace_listing_title" in text:
                    before_count = len(local_found)
                    parse_payload_text(text, local_found)
                    if len(local_found) > before_count:
                        new_items_event.set()
            except Exception:
                pass

    page.on("response", handle_response)
    min_price = _local_min_price(city, cfg.filters.min_eur, fx_to_eur)
    url = (
        f"https://www.facebook.com/marketplace/{city}/search/"
        f"?query={quote_plus(query)}&minPrice={min_price}&exact=false"
    )

    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=25000)

        try:
            await page.locator('a[href*="/marketplace/item/"]').first.wait_for(
                state="attached", timeout=4000
            )
        except Exception:
            pass

        if check_radius:
            radius_changed = await _ensure_radius(page, cfg.search.radius_km)
            if radius_changed:
                local_found.clear()
                await page.goto(url, wait_until="domcontentloaded", timeout=25000)
                try:
                    await page.locator('a[href*="/marketplace/item/"]').first.wait_for(
                        state="attached", timeout=4000
                    )
                except Exception:
                    pass

        blobs = await page.evaluate(SSR_EXTRACT_JS)
        for blob in blobs:
            parse_payload_text(blob, local_found)

        if len(local_found) < 5:
            new_items_event.clear()
            try:
                await asyncio.wait_for(new_items_event.wait(), timeout=2.5)
            except asyncio.TimeoutError:
                pass

        if local_found:
            # Brief settle wait so React binds its infinite-scroll observer before scrolling
            await asyncio.sleep(0.4)
            for _ in range(cfg.search.scrolls_per_query):
                new_items_event.clear()
                await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                await page.mouse.wheel(0, 1200)
                try:
                    await asyncio.wait_for(new_items_event.wait(), timeout=2.2)
                except asyncio.TimeoutError:
                    # Single retry nudge in case hydration lagged on the first scroll
                    await page.mouse.wheel(0, 1800)
                    try:
                        await asyncio.wait_for(new_items_event.wait(), timeout=1.5)
                    except asyncio.TimeoutError:
                        break
    except Exception as exc:
        print(f"[warn] {city} / {query}: {exc}")
    finally:
        page.remove_listener("response", handle_response)

    return local_found


async def _collect_all_async(
    cfg: AppConfig,
    cities: list[str] | None = None,
    queries: list[str] | None = None,
    fx_to_eur: dict[str, float] | None = None,
    dump_debug: bool = False,
) -> dict[str, dict]:
    target_cities = cities or cfg.search.cities
    target_queries = queries or cfg.search.queries
    rates = fx_to_eur or fetch_fx_rates()
    collected: dict[str, dict] = {}

    if not cfg.paths.state_file.exists():
        print(f"[warn] {cfg.paths.state_file} not found; running unauthenticated.")

    if dump_debug:
        cfg.paths.debug_dir.mkdir(parents=True, exist_ok=True)

    worker_count = max(1, min(cfg.search.concurrency, len(target_queries)))

    async def route_filter(route) -> None:
        req = route.request
        if req.resource_type in BLOCKED_RESOURCE_TYPES or any(p in req.url for p in BLOCKED_URL_PARTS):
            await route.abort()
        else:
            await route.continue_()

    async with async_playwright() as p:
        browser, context = await create_async_context(p, cfg.paths.state_file, headless=True)
        await context.route("**/*", route_filter)
        pages = [await context.new_page() for _ in range(worker_count)]
        radius_checked = False

        try:
            for city in target_cities:
                start_idx = 0
                if not radius_checked and target_queries:
                    first_q = target_queries[0]
                    first_found = await _scrape_query(
                        pages[0], city, first_q, cfg, rates, check_radius=True
                    )
                    added = sum(1 for lid in first_found if lid not in collected)
                    collected.update(first_found)
                    print(
                        f"[{city}] '{first_q}' -> {len(first_found)} fetched "
                        f"(+{added} new, total: {len(collected)})"
                    )
                    radius_checked = True
                    start_idx = 1

                remaining = target_queries[start_idx:]
                for i in range(0, len(remaining), worker_count):
                    batch = remaining[i : i + worker_count]
                    results = await asyncio.gather(*[
                        _scrape_query(pages[idx], city, q, cfg, rates)
                        for idx, q in enumerate(batch)
                    ])
                    for q, local_found in zip(batch, results):
                        added = sum(1 for lid in local_found if lid not in collected)
                        collected.update(local_found)
                        print(
                            f"[{city}] '{q}' -> {len(local_found)} fetched "
                            f"(+{added} new, total: {len(collected)})"
                        )
                await asyncio.sleep(random.uniform(cfg.search.min_delay_sec, cfg.search.max_delay_sec))
        finally:
            for page in pages:
                await page.close()
            await browser.close()

    if dump_debug:
        out_path = cfg.paths.debug_dir / "last_raw_listings.json"
        out_path.write_text(json.dumps(collected, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"Dumped raw payload to {out_path}")

    return collected


def collect_all(
    cfg: AppConfig,
    cities: list[str] | None = None,
    queries: list[str] | None = None,
    fx_to_eur: dict[str, float] | None = None,
    dump_debug: bool = False,
) -> dict[str, dict]:
    return asyncio.run(
        _collect_all_async(cfg, cities=cities, queries=queries, fx_to_eur=fx_to_eur, dump_debug=dump_debug)
    )


if __name__ == "__main__":
    cfg = load_config()
    raw = collect_all(cfg, cities=["vilnius"], queries=["subaru brz"], dump_debug=True)
    print(f"Collected {len(raw)} raw listings.")