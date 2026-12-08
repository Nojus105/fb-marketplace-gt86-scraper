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
            last_seen TEXT NOT NULL
        )
    """)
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
                   (id, title, price_eur, raw_price, currency, location, mileage, url, first_seen, last_seen)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    item.id, item.title, item.price_eur, item.raw_price,
                    item.currency, item.location, item.mileage, item.url, now, now,
                ),
            )
            changes.append(("NEW", item))
        else:
            old_price = float(row["price_eur"])
            conn.execute(
                "UPDATE listings SET price_eur = ?, raw_price = ?, currency = ?, last_seen = ? WHERE id = ?",
                (item.price_eur, item.raw_price, item.currency, now, item.id),
            )
            if item.price_eur < old_price:
                diff = old_price - item.price_eur
                changes.append((f"DROP -{diff:.0f}€", item))

    conn.commit()
    return changes


def get_top_deals(
    conn: sqlite3.Connection,
    limit: int = 15,
    max_eur: float | None = None,
) -> list[sqlite3.Row]:
    if max_eur is not None:
        return conn.execute(
            "SELECT price_eur, raw_price, currency, title, location, mileage, url "
            "FROM listings WHERE price_eur <= ? ORDER BY price_eur ASC LIMIT ?",
            (max_eur, limit),
        ).fetchall()
    return conn.execute(
        "SELECT price_eur, raw_price, currency, title, location, mileage, url "
        "FROM listings ORDER BY price_eur ASC LIMIT ?",
        (limit,),
    ).fetchall()