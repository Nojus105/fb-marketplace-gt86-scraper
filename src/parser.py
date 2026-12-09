from collections import Counter
from dataclasses import dataclass
import json
import re
import requests
from src.config import FilterConfig, load_config

MODEL_PATTERN = re.compile(
    r"\b(gt[\s-]?86|gr[\s-]?86|toyota[\s-]+86|brz|fr[\s-]?s|zn6|zc6)\b",
    re.IGNORECASE,
)

STANDALONE_PART_PREFIX = re.compile(
    r"^\s*(silnik|variklis|engine|motor|moteur|skrzynia|gearbox|transmission|"
    r"buda|karoseria|rolling\s+shell|shell|bumper|zderzak|exhaust|wydech|"
    r"auspuff|coilover\w*|wheels?|rims?|felgi)\b",
    re.IGNORECASE,
)

CURRENCY_CODE_PATTERN = re.compile(
    r"(?<![A-Za-z])("
    r"EUR|PLN|GBP|CHF|CZK|SEK|DKK|NOK|ISK|HUF|RON|BGN|"
    r"RSD|BAM|UAH|TRY|ALL|MKD|MDL|USD"
    r")(?![A-Za-z])",
    re.IGNORECASE,
)

SYMBOL_TO_CURRENCY = (
    ("€", "EUR"),
    ("£", "GBP"),
    ("zł", "PLN"),
    ("zl", "PLN"),
    ("kč", "CZK"),
    ("kc", "CZK"),
    ("fr.", "CHF"),
    ("ft", "HUF"),
    ("лв", "BGN"),
    ("₴", "UAH"),
    ("₺", "TRY"),
    ("дин", "RSD"),
    ("ден", "MKD"),
    ("lek", "ALL"),
    ("$", "USD"),
)

COUNTRY_TO_CURRENCY = {
    "PL": "PLN", "GB": "GBP", "UK": "GBP", "CH": "CHF", "LI": "CHF",
    "CZ": "CZK", "SE": "SEK", "DK": "DKK", "NO": "NOK", "IS": "ISK",
    "HU": "HUF", "RO": "RON", "BG": "EUR", "RS": "RSD", "BA": "BAM",
    "UA": "UAH", "TR": "TRY", "AL": "ALL", "MK": "MKD", "MD": "MDL",
    "DE": "EUR", "FR": "EUR", "IT": "EUR", "ES": "EUR", "NL": "EUR",
    "BE": "EUR", "AT": "EUR", "LT": "EUR", "LV": "EUR", "EE": "EUR",
    "FI": "EUR", "IE": "EUR", "PT": "EUR", "GR": "EUR", "SK": "EUR",
    "SI": "EUR", "HR": "EUR", "LU": "EUR", "MT": "EUR", "CY": "EUR",
}

FALLBACK_FX_TO_EUR = {
    "EUR": 1.0,
    "PLN": 0.225,
    "GBP": 1.20,
    "CHF": 1.07,
    "CZK": 0.041,
    "SEK": 0.088,
    "DKK": 0.134,
    "NOK": 0.085,
    "ISK": 0.0067,
    "HUF": 0.0025,
    "RON": 0.20,
    "BGN": 0.5113,
    "RSD": 0.0085,
    "BAM": 0.5113,
    "UAH": 0.022,
    "TRY": 0.025,
    "ALL": 0.010,
    "MKD": 0.016,
    "MDL": 0.052,
    "USD": 0.92,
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
        resp = requests.get("https://api.frankfurter.dev/v2/rates?base=EUR", timeout=10)
        resp.raise_for_status()
        for row in resp.json():
            quote = str(row.get("quote", "")).upper()
            per_eur = row.get("rate")
            if quote and per_eur:
                rates[quote] = 1.0 / float(per_eur)
        return rates
    except Exception:
        pass

    try:
        resp = requests.get("https://api.frankfurter.dev/v1/latest?base=EUR", timeout=10)
        resp.raise_for_status()
        for currency, per_eur in resp.json().get("rates", {}).items():
            if per_eur:
                rates[currency.upper()] = 1.0 / float(per_eur)
        return rates
    except Exception as exc:
        print(f"[warn] Live FX fetch failed ({exc}); using fallback rates.")
        return rates


def build_junk_pattern(keywords: list[str]) -> re.Pattern:
    escaped = [re.escape(k) for k in keywords]
    return re.compile(r"\b(" + "|".join(escaped) + r")\b", re.IGNORECASE)


def _disambiguate_kr(country_code: str, loc_text: str) -> str:
    if country_code == "DK" or any(w in loc_text for w in ("denmark", "danmark", "copenhagen", "københavn", "aarhus", "odense", "aalborg")):
        return "DKK"
    if country_code == "NO" or any(w in loc_text for w in ("norway", "norge", "oslo", "bergen", "trondheim", "stavanger")):
        return "NOK"
    if country_code == "IS" or any(w in loc_text for w in ("iceland", "ísland", "reykjavik", "reykjavík")):
        return "ISK"
    return "SEK"


def detect_currency(price_obj: dict, raw: dict) -> str | None:
    explicit = price_obj.get("currency")
    if explicit:
        return str(explicit).upper()

    formatted = str(price_obj.get("formatted_amount", "")).strip()
    formatted_lower = formatted.lower()

    match = CURRENCY_CODE_PATTERN.search(formatted)
    if match:
        return match.group(1).upper()

    for symbol, code in SYMBOL_TO_CURRENCY:
        if symbol in formatted_lower:
            return code

    loc_obj = (raw.get("location") or {}).get("reverse_geocode") or {}
    country_code = str(loc_obj.get("country_alpha_two") or "").upper()
    loc_text = " ".join(str(loc_obj.get(k) or "") for k in ("city", "state", "country")).lower()

    if re.search(r"(?<![a-z])kr\.?(?![a-z])", formatted_lower):
        return _disambiguate_kr(country_code, loc_text)

    if re.search(r"(?<![a-z])lei(?![a-z])", formatted_lower):
        if country_code == "MD" or any(w in loc_text for w in ("moldova", "chisinau", "chișinău")):
            return "MDL"
        return "RON"

    if re.search(r"(?<![a-z])km(?![a-z])", formatted_lower):
        return "BAM"

    if re.search(r"(?<![a-z])tl(?![a-z])", formatted_lower):
        return "TRY"

    if country_code in COUNTRY_TO_CURRENCY:
        return COUNTRY_TO_CURRENCY[country_code]

    if formatted and not re.search(r"[^\d\s.,']", formatted):
        return "EUR"

    return None


def normalize_listing(
    raw: dict,
    fx_to_eur: dict[str, float],
    filters: FilterConfig,
    junk_pattern: re.Pattern,
    stats: Counter | None = None,
) -> Listing | None:
    def drop(reason: str) -> None:
        if stats is not None:
            stats[reason] += 1
        return None

    title = str(raw.get("marketplace_listing_title", "")).strip()
    if not title or not MODEL_PATTERN.search(title):
        return drop("model_miss")
    if junk_pattern.search(title) or STANDALONE_PART_PREFIX.search(title):
        return drop("junk_keyword")

    price_obj = raw.get("listing_price") or {}
    try:
        raw_price = float(str(price_obj.get("amount", 0)).replace(",", "").replace(" ", ""))
    except (TypeError, ValueError):
        return drop("bad_price")

    currency = detect_currency(price_obj, raw)
    if not currency:
        return drop("unknown_currency")

    rate = fx_to_eur.get(currency)
    if not rate:
        return drop(f"no_fx_{currency}")

    price_eur = round(raw_price * rate, 2)
    if price_eur < filters.min_eur:
        return drop("below_min_eur")
    if price_eur > filters.max_eur:
        return drop("above_max_eur")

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


def normalize_batch(
    raw_listings: dict[str, dict],
    filters: FilterConfig,
    fx_to_eur: dict[str, float] | None = None,
) -> list[Listing]:
    rates = fx_to_eur or fetch_fx_rates()
    junk_pattern = build_junk_pattern(filters.junk_keywords)
    stats: Counter = Counter()
    results = []
    for raw in raw_listings.values():
        item = normalize_listing(raw, rates, filters, junk_pattern, stats)
        if item is not None:
            results.append(item)

    if stats:
        summary = ", ".join(f"{k}={v}" for k, v in stats.most_common())
        print(f"Filter drops ({sum(stats.values())}/{len(raw_listings)}): {summary}")

    return sorted(results, key=lambda x: x.price_eur)


if __name__ == "__main__":
    cfg = load_config()
    raw_path = cfg.paths.debug_dir / "last_raw_listings.json"
    raw = json.loads(raw_path.read_text(encoding="utf-8"))
    parsed = normalize_batch(raw, cfg.filters)
    print(f"Raw: {len(raw)} -> Valid: {len(parsed)}")
    for d in parsed:
        print(f"€{d.price_eur:,.0f} ({d.raw_price:,.0f} {d.currency}) | {d.title} | {d.location} | {d.mileage}\n  {d.url}")