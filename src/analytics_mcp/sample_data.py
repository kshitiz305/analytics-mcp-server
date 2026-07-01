"""Deterministic sample-data generator (a small e-commerce dataset).

Kept in the package (not just the CLI script) so tests can build a throwaway
database without shelling out. The RNG is seeded, so the data — and therefore
every example/answer in the README — is stable across runs.
"""

from __future__ import annotations

import random
import sqlite3
from pathlib import Path
from typing import Dict

CATEGORIES = ["Electronics", "Books", "Home", "Toys", "Sports", "Beauty", "Grocery"]
COUNTRIES = ["USA", "India", "UK", "Germany", "Canada", "Australia", "Brazil", "Japan"]
STATUSES = ["completed", "shipped", "processing", "cancelled", "returned"]
_STATUS_WEIGHTS = [50, 20, 15, 10, 5]

_FIRST = [
    "Alex", "Sam", "Jordan", "Taylor", "Morgan", "Riya", "Arjun", "Wei", "Maria",
    "Liam", "Noah", "Emma", "Olivia", "Aditya", "Sofia", "Chen", "Ivan", "Fatima",
    "Hiro", "Lucas",
]
_LAST = [
    "Gupta", "Smith", "Kumar", "Lee", "Garcia", "Muller", "Silva", "Tanaka",
    "Khan", "Brown", "Wang", "Rossi", "Novak", "Ali", "Nguyen",
]
_ADJ = ["Pro", "Max", "Mini", "Ultra", "Eco", "Smart", "Classic", "Prime"]
_NOUN = [
    "Widget", "Gadget", "Gizmo", "Blender", "Headphones", "Notebook", "Bottle",
    "Lamp", "Backpack", "Camera",
]

_SCHEMA = """
CREATE TABLE customers (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    email       TEXT NOT NULL UNIQUE,
    country     TEXT NOT NULL,
    signup_date TEXT NOT NULL
);
CREATE TABLE products (
    id       INTEGER PRIMARY KEY,
    name     TEXT NOT NULL,
    category TEXT NOT NULL,
    price    REAL NOT NULL
);
CREATE TABLE orders (
    id          INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL,
    order_date  TEXT NOT NULL,
    status      TEXT NOT NULL,
    FOREIGN KEY (customer_id) REFERENCES customers(id)
);
CREATE TABLE order_items (
    id         INTEGER PRIMARY KEY,
    order_id   INTEGER NOT NULL,
    product_id INTEGER NOT NULL,
    quantity   INTEGER NOT NULL,
    unit_price REAL NOT NULL,
    FOREIGN KEY (order_id) REFERENCES orders(id),
    FOREIGN KEY (product_id) REFERENCES products(id)
);
"""


def build_database(
    db_path,
    seed: int = 42,
    n_customers: int = 200,
    n_products: int = 40,
    n_orders: int = 800,
) -> Dict[str, int]:
    """Create a fresh SQLite database populated with deterministic sample data.

    Args:
        db_path: Where to write the database (overwritten if it exists).
        seed: RNG seed controlling the generated data.
        n_customers: Number of customer rows.
        n_products: Number of product rows.
        n_orders: Number of order rows (each with 1-5 line items).

    Returns:
        A dict of ``{table_name: row_count}``.
    """
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()

    rng = random.Random(seed)
    con = sqlite3.connect(str(db_path))
    try:
        cur = con.cursor()
        cur.executescript(_SCHEMA)

        customers = []
        for i in range(1, n_customers + 1):
            fn, ln = rng.choice(_FIRST), rng.choice(_LAST)
            signup = f"{rng.randint(2021, 2025):04d}-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}"
            customers.append((i, f"{fn} {ln}", f"{fn.lower()}.{ln.lower()}{i}@example.com",
                              rng.choice(COUNTRIES), signup))
        cur.executemany("INSERT INTO customers VALUES (?, ?, ?, ?, ?)", customers)

        products = []
        for i in range(1, n_products + 1):
            products.append((i, f"{rng.choice(_ADJ)} {rng.choice(_NOUN)} {i}",
                             rng.choice(CATEGORIES), round(rng.uniform(5, 500), 2)))
        cur.executemany("INSERT INTO products VALUES (?, ?, ?, ?)", products)

        orders, items, item_id = [], [], 1
        for oid in range(1, n_orders + 1):
            cid = rng.randint(1, n_customers)
            odate = f"{rng.randint(2023, 2025):04d}-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}"
            status = rng.choices(STATUSES, weights=_STATUS_WEIGHTS)[0]
            orders.append((oid, cid, odate, status))
            for _ in range(rng.randint(1, 5)):
                pid = rng.randint(1, n_products)
                items.append((item_id, oid, pid, rng.randint(1, 4), products[pid - 1][3]))
                item_id += 1
        cur.executemany("INSERT INTO orders VALUES (?, ?, ?, ?)", orders)
        cur.executemany("INSERT INTO order_items VALUES (?, ?, ?, ?, ?)", items)
        con.commit()

        return {
            "customers": len(customers),
            "products": len(products),
            "orders": len(orders),
            "order_items": len(items),
        }
    finally:
        con.close()
