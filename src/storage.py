from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from src.parser import Listing


def init_db(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("""
        CREATE TABLE IF NOT EXISTS listings (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            price_eur REAL NOT NULL,
            raw_price REAL NOT NULL,
            currency TEXT NOT NULL,
            location TEXT NOT NULL,
            mileage TEXT NOT NULL,
            url TEXT NOT NULL,
            first_seen TEXT NOT NULL,
            last_seen TEXT NOT NULL,
            missed_scans INTEGER NOT NULL DEFAULT 0
        )
    """)

    # Migrate existing DBs created before missed_scans was added
    cols = {row["name"] for row in conn.execute("PRAGMA table_info(listings)")}
    if "missed_scans" not in cols:
        conn.execute("ALTER TABLE listings ADD COLUMN missed_scans INTEGER NOT NULL DEFAULT 0")

    conn.commit()
    return conn


def upsert_listings(conn: sqlite3.Connection, listings: list[Listing]) -> list[tuple[str, Listing]]:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    changes: list[tuple[str, Listing]] = []

    for item in listings:
        row = conn.execute("SELECT price_eur FROM listings WHERE id = ?", (item.id,)).fetchone()
        if row is None:
            conn.execute(
                """INSERT INTO listings
                   (id, title, price_eur, raw_price, currency, location, mileage, url, first_seen, last_seen, missed_scans)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)""",
                (
                    item.id, item.title, item.price_eur, item.raw_price,
                    item.currency, item.location, item.mileage, item.url, now, now,
                ),
            )
            changes.append(("NEW", item))
        else:
            old_price = float(row["price_eur"])
            conn.execute(
                """UPDATE listings
                   SET title = ?, price_eur = ?, raw_price = ?, currency = ?,
                       location = ?, mileage = ?, last_seen = ?, missed_scans = 0
                   WHERE id = ?""",
                (
                    item.title, item.price_eur, item.raw_price, item.currency,
                    item.location, item.mileage, now, item.id,
                ),
            )
            if item.price_eur < old_price:
                diff = old_price - item.price_eur
                changes.append((f"DROP -{diff:.0f}€", item))

    conn.commit()
    return changes


def mark_missed_scans(conn: sqlite3.Connection, seen_ids: set[str]) -> int:
    if not seen_ids:
        return 0
    placeholders = ",".join("?" for _ in seen_ids)
    cur = conn.execute(
        f"UPDATE listings SET missed_scans = missed_scans + 1 WHERE id NOT IN ({placeholders})",
        tuple(seen_ids),
    )
    conn.commit()
    return cur.rowcount


def get_top_deals(
    conn: sqlite3.Connection,
    limit: int = 15,
    max_eur: float | None = None,
    include_inactive: bool = False,
) -> list[sqlite3.Row]:
    clauses = []
    params: list = []

    if not include_inactive:
        clauses.append("missed_scans < 2")
    if max_eur is not None:
        clauses.append("price_eur <= ?")
        params.append(max_eur)

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(limit)

    return conn.execute(
        f"SELECT price_eur, raw_price, currency, title, location, mileage, url, missed_scans "
        f"FROM listings {where} ORDER BY price_eur ASC LIMIT ?",
        tuple(params),
    ).fetchall()