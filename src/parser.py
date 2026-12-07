from dataclasses import dataclass
import json
import re
import requests
from src.config import FilterConfig, load_config

MODEL_PATTERN = re.compile(r"\b(gt\s?86|brz|fr-?s|zn6|zc6)\b", re.IGNORECASE)
CURRENCY_CODE_PATTERN = re.compile(
    r"\b(EUR|PLN|GBP|CHF|CZK|SEK|DKK|NOK|HUF|RON|BGN)\b",
    re.IGNORECASE,
)

SYMBOL_TO_CURRENCY = (
    ("€", "EUR"),
    ("£", "GBP"),
    ("zł", "PLN"),
    ("Kč", "CZK"),
    ("Ft", "HUF"),
    ("kr", "SEK"),
)

FALLBACK_FX_TO_EUR = {
    "EUR": 1.0,
    "PLN": 0.23,
    "GBP": 1.18,
    "CHF": 1.06,
    "CZK": 0.04,
    "SEK": 0.088,
    "DKK": 0.134,
    "NOK": 0.085,
    "HUF": 0.0025,
    "RON": 0.20,
    "BGN": 0.51,
}


@dataclass(frozen=True)
class Listing:
    id: str
    title: str
    price_eur: float
    raw_price: float
    currency: str
    location: str
    mileage: str
    url: str


def fetch_fx_rates() -> dict[str, float]:
    rates = dict(FALLBACK_FX_TO_EUR)
    try:
        resp = requests.get("https://api.frankfurter.app/latest?from=EUR", timeout=10)
        resp.raise_for_status()
        for currency, per_eur in resp.json().get("rates", {}).items():
            if per_eur:
                rates[currency] = 1.0 / float(per_eur)
    except Exception:
        pass
    return rates


def build_junk_pattern(keywords: list[str]) -> re.Pattern:
    escaped = [re.escape(k) for k in keywords]
    return re.compile(r"\b(" + "|".join(escaped) + r")\b", re.IGNORECASE)


def detect_currency(price_obj: dict) -> str:
    explicit = price_obj.get("currency")
    if explicit:
        return str(explicit).upper()

    formatted = str(price_obj.get("formatted_amount", ""))
    match = CURRENCY_CODE_PATTERN.search(formatted)
    if match:
        return match.group(1).upper()

    for symbol, code in SYMBOL_TO_CURRENCY:
        if symbol in formatted:
            return code

    return "EUR"


def normalize_listing(
    raw: dict,
    fx_to_eur: dict[str, float],
    filters: FilterConfig,
    junk_pattern: re.Pattern,
) -> Listing | None:
    title = str(raw.get("marketplace_listing_title", "")).strip()
    if not title or not MODEL_PATTERN.search(title) or junk_pattern.search(title):
        return None

    price_obj = raw.get("listing_price") or {}
    try:
        raw_price = float(price_obj.get("amount", 0))
    except (TypeError, ValueError):
        return None

    currency = detect_currency(price_obj)
    rate = fx_to_eur.get(currency)
    if not rate:
        return None

    price_eur = round(raw_price * rate, 2)
    if not (filters.min_eur <= price_eur <= filters.max_eur):
        return None

    loc_obj = (raw.get("location") or {}).get("reverse_geocode") or {}
    location = ", ".join(filter(None, [loc_obj.get("city"), loc_obj.get("state")])) or "Unknown"

    subtitles = raw.get("custom_sub_titles_with_rendering_flags") or []
    mileage = " | ".join(s.get("subtitle", "") for s in subtitles if s.get("subtitle"))

    lid = str(raw["id"])
    return Listing(
        id=lid,
        title=title,
        price_eur=price_eur,
        raw_price=raw_price,
        currency=currency,
        location=location,
        mileage=mileage,
        url=f"https://www.facebook.com/marketplace/item/{lid}/",
    )


def normalize_batch(raw_listings: dict[str, dict], filters: FilterConfig) -> list[Listing]:
    fx_to_eur = fetch_fx_rates()
    junk_pattern = build_junk_pattern(filters.junk_keywords)
    results = []
    for raw in raw_listings.values():
        item = normalize_listing(raw, fx_to_eur, filters, junk_pattern)
        if item is not None:
            results.append(item)
    return sorted(results, key=lambda x: x.price_eur)


if __name__ == "__main__":
    cfg = load_config()
    raw_path = cfg.paths.debug_dir / "last_raw_listings.json"
    raw = json.loads(raw_path.read_text(encoding="utf-8"))
    parsed = normalize_batch(raw, cfg.filters)
    print(f"Raw: {len(raw)} -> Valid: {len(parsed)}")
    for d in parsed:
        print(f"€{d.price_eur:,.0f} ({d.raw_price:,.0f} {d.currency}) | {d.title} | {d.location} | {d.mileage}\n  {d.url}")