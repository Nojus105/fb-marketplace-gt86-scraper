import argparse
from src.browser import interactive_login, verify_session
from src.collector import collect_all
from src.config import load_config
from src.parser import fetch_fx_rates, normalize_batch
from src.storage import get_top_deals, init_db, mark_missed_scans, upsert_listings


def cmd_auth(args, cfg) -> None:
    if not args.verify:
        interactive_login(cfg.paths.state_file)
        print(f"Saved session to {cfg.paths.state_file}")

    valid = verify_session(cfg.paths.state_file)
    print(f"Session valid: {valid}")


def cmd_scan(args, cfg) -> None:
    cities = [args.city] if args.city else None
    fx_to_eur = fetch_fx_rates()
    raw = collect_all(cfg, cities=cities, fx_to_eur=fx_to_eur, dump_debug=args.debug)
    listings = normalize_batch(raw, cfg.filters, fx_to_eur=fx_to_eur)

    conn = init_db(cfg.paths.db_path)
    changes = upsert_listings(conn, listings)
    if not args.city and listings:
        mark_missed_scans(conn, {d.id for d in listings})
    conn.close()

    print(f"\nValid listings: {len(listings)} | New or price drops: {len(changes)}\n")
    for tag, d in changes:
        print(
            f"[{tag}] €{d.price_eur:,.0f} ({d.raw_price:,.0f} {d.currency}) | "
            f"{d.title} | {d.mileage} | {d.location}\n  {d.url}"
        )


def cmd_top(args, cfg) -> None:
    conn = init_db(cfg.paths.db_path)
    rows = get_top_deals(
        conn,
        limit=args.limit,
        max_eur=cfg.filters.max_eur,
        include_inactive=args.all,
    )
    conn.close()

    if not rows:
        print("No active listings stored yet. Run `python3 -m src.main scan` first.")
        return

    for row in rows:
        stale = " [STALE]" if row["missed_scans"] >= 2 else ""
        print(
            f"€{row['price_eur']:,.0f} ({row['raw_price']:,.0f} {row['currency']}){stale} | "
            f"{row['title']} | {row['location']} | {row['mileage']}\n  {row['url']}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(prog="fb-marketplace-gt86-scraper")
    parser.add_argument("--config", default="config.yaml")
    sub = parser.add_subparsers(dest="command", required=True)

    p_auth = sub.add_parser("auth")
    p_auth.add_argument("--verify", action="store_true", help="Only verify the existing session")

    p_scan = sub.add_parser("scan")
    p_scan.add_argument("--city", help="Scan a single city slug instead of the full config list")
    p_scan.add_argument("--debug", action="store_true", help="Dump raw listings JSON to debug/")

    p_top = sub.add_parser("top")
    p_top.add_argument("--limit", type=int, default=15)
    p_top.add_argument("--all", action="store_true", help="Include listings missed in 2+ full scans")

    args = parser.parse_args()
    cfg = load_config(args.config)

    if args.command == "auth":
        cmd_auth(args, cfg)
    elif args.command == "scan":
        cmd_scan(args, cfg)
    elif args.command == "top":
        cmd_top(args, cfg)


if __name__ == "__main__":
    main()