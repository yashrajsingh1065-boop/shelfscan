"""Persistence, with price history.

A catalogue snapshot answers "what is on sale today". The interesting questions
are all longitudinal: when did that price drop, how long did full price hold,
which sizes sold out first and in what order. Those need history, and history
has to be recorded at write time — you cannot reconstruct it later.

So products upsert in place, while every observed price change appends a row to
`price_history`. Re-running a scrape is therefore idempotent for the catalogue
and additive for the timeline.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from datetime import date
from decimal import Decimal
from pathlib import Path

from .model import Product

SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
    brand        TEXT NOT NULL,
    handle       TEXT NOT NULL,
    title        TEXT,
    url          TEXT,
    price        TEXT,
    compare_at   TEXT,
    currency     TEXT,
    category     TEXT,
    colour       TEXT,
    material     TEXT,
    available    INTEGER,
    sizes        TEXT,
    size_avail   REAL,
    image        TEXT,
    first_seen   TEXT,
    last_seen    TEXT,
    PRIMARY KEY (brand, handle)
);

CREATE TABLE IF NOT EXISTS price_history (
    brand      TEXT NOT NULL,
    handle     TEXT NOT NULL,
    observed   TEXT NOT NULL,
    price      TEXT,
    compare_at TEXT,
    available  INTEGER,
    PRIMARY KEY (brand, handle, observed)
);

CREATE TABLE IF NOT EXISTS runs (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    brand     TEXT,
    started   TEXT,
    finished  TEXT,
    found     INTEGER,
    note      TEXT
);

CREATE INDEX IF NOT EXISTS idx_products_cat ON products(category);
CREATE INDEX IF NOT EXISTS idx_products_brand ON products(brand);
CREATE INDEX IF NOT EXISTS idx_hist_key ON price_history(brand, handle);
"""


def _txt(value: Decimal | None) -> str | None:
    return None if value is None else str(value)


class Store:
    def __init__(self, path: str | Path = "shelfscan.db") -> None:
        self.path = str(path)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> Store:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- writing -----------------------------------------------------------

    def upsert(self, products: Iterable[Product], *, observed: date | None = None) -> int:
        """Write products, appending a history row wherever the price moved."""
        stamp = (observed or date.today()).isoformat()
        n = 0
        cur = self.conn.cursor()
        for p in products:
            existing = cur.execute(
                "SELECT price, compare_at, available, first_seen FROM products "
                "WHERE brand=? AND handle=?", (p.brand, p.handle)
            ).fetchone()

            price, compare = _txt(p.price), _txt(p.compare_at)
            first_seen = existing["first_seen"] if existing else stamp

            changed = (
                existing is None
                or existing["price"] != price
                or existing["compare_at"] != compare
                or bool(existing["available"]) != p.available
            )

            cur.execute(
                """INSERT INTO products
                   (brand, handle, title, url, price, compare_at, currency,
                    category, colour, material, available, sizes, size_avail,
                    image, first_seen, last_seen)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(brand, handle) DO UPDATE SET
                     title=excluded.title, url=excluded.url,
                     price=excluded.price, compare_at=excluded.compare_at,
                     currency=excluded.currency, category=excluded.category,
                     colour=excluded.colour, material=excluded.material,
                     available=excluded.available, sizes=excluded.sizes,
                     size_avail=excluded.size_avail, image=excluded.image,
                     last_seen=excluded.last_seen""",
                (p.brand, p.handle, p.title, p.url, price, compare, p.currency,
                 p.category, p.colour, p.material, int(p.available),
                 ",".join(p.sizes()), p.size_availability(),
                 p.images[0] if p.images else None, first_seen, stamp),
            )

            if changed:
                cur.execute(
                    """INSERT OR REPLACE INTO price_history
                       (brand, handle, observed, price, compare_at, available)
                       VALUES (?,?,?,?,?,?)""",
                    (p.brand, p.handle, stamp, price, compare, int(p.available)),
                )
            n += 1
        self.conn.commit()
        return n

    def record_run(self, brand: str, started: str, finished: str,
                   found: int, note: str = "") -> None:
        self.conn.execute(
            "INSERT INTO runs (brand, started, finished, found, note) "
            "VALUES (?,?,?,?,?)", (brand, started, finished, found, note))
        self.conn.commit()

    # -- reading -----------------------------------------------------------

    def count(self, brand: str | None = None) -> int:
        if brand:
            row = self.conn.execute(
                "SELECT COUNT(*) c FROM products WHERE brand=?", (brand,)).fetchone()
        else:
            row = self.conn.execute("SELECT COUNT(*) c FROM products").fetchone()
        return int(row["c"])

    def products(self, brand: str | None = None,
                 category: str | None = None) -> list[sqlite3.Row]:
        sql = "SELECT * FROM products WHERE 1=1"
        args: list[object] = []
        if brand:
            sql += " AND brand=?"
            args.append(brand)
        if category:
            sql += " AND category=?"
            args.append(category)
        return self.conn.execute(sql, args).fetchall()

    def history(self, brand: str, handle: str) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM price_history WHERE brand=? AND handle=? "
            "ORDER BY observed", (brand, handle)).fetchall()

    def markdown_events(self) -> list[sqlite3.Row]:
        """Every observed price cut, newest first.

        The join is the point: a single snapshot cannot tell a permanently cheap
        product from one that was discounted this morning.
        """
        return self.conn.execute("""
            SELECT h.brand, h.handle, p.title, p.category,
                   prev.price AS was, h.price AS now, h.observed
            FROM price_history h
            JOIN products p ON p.brand=h.brand AND p.handle=h.handle
            JOIN price_history prev
              ON prev.brand=h.brand AND prev.handle=h.handle
             AND prev.observed = (
                   SELECT MAX(observed) FROM price_history x
                   WHERE x.brand=h.brand AND x.handle=h.handle
                     AND x.observed < h.observed)
            WHERE CAST(h.price AS REAL) < CAST(prev.price AS REAL)
            ORDER BY h.observed DESC
        """).fetchall()
